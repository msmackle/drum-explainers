"""Two-resolution onset detection. All times are seconds since the clip start."""

import numpy as np
from scipy import fft, ndimage, signal
from scipy.io import wavfile

RATE = 22050
HOP = 110
HZ = RATE / HOP
# Low fundamentals, shell resonance, snare wires, stick attack and metal wash.
BANDS = [(38, 98), (98, 155), (155, 188), (188, 245), (245, 430), (430, 1550),
         (1550, 3550), (3550, 6800), (6800, 10000)]


def envelopes(path):
    rate, audio = wavfile.read(path, mmap=True)
    assert rate == 44100
    # Stream overlapping blocks. RMS across channels retains off-centre attacks.
    # When the kit is clearly panned, attenuate centred lead instruments
    # using channel ratios in each time-frequency cell. Mono stays untouched.
    high = np.diff(audio[:RATE*60].astype(np.float32), n=2, axis=0)
    power = np.sqrt(np.mean(high**2, axis=0)) + .01
    side = int(power.argmax()) if power.max() > 1.75 * power.min() else None
    env = np.empty((len(BANDS), (len(audio) + 2 * HOP - 1) // (2 * HOP)), np.float32)
    for start in range(0, env.shape[1], 2048):
        end = min(start + 2048, env.shape[1])
        first, last = (start * HOP - 1024) * 2, (end * HOP + 1024) * 2
        x = audio[max(0, first):last].astype(np.float32) / 32768
        x = np.pad(x, ((max(0, -first), max(0, last - len(audio))), (0, 0)))
        x = signal.resample_poly(x, 1, 2, axis=0)
        for width, bins in [(1536, range(5)), (512, range(5, 9))]:
            offset = 1024 - width // 2
            windows = np.lib.stride_tricks.sliding_window_view(x[offset:], width, axis=0)
            frames = windows[::HOP][:end-start] * np.hanning(width).astype(np.float32)
            spectrum = np.abs(fft.rfft(frames, axis=2)) / width
            if side is not None:
                ratio = spectrum[:, 1-side] / (spectrum[:, side] + 1e-7)
                spectrum = (spectrum[:, side] / (1 + (ratio / .58)**4))[:, None, :]
            freq = fft.rfftfreq(width, 1 / RATE)
            for k in bins:
                low, high = BANDS[k]
                band = spectrum[:, :, (freq >= low) & (freq < high)]
                env[k, start:end] = np.sqrt(np.mean(band ** 2, axis=(1, 2)))
    return env


def pulse(env, seconds, bpm=None, offset=None):
    """Follow changes of tempo around the dominant local pulse, or lock to a grid."""
    if bpm is not None:
        return np.arange(offset or 0, seconds, 60 / bpm)
    x = env - ndimage.uniform_filter1d(env, 40)
    x = np.maximum(x, 0)
    lag = np.arange(round(HZ * 60 / 246), round(HZ * 60 / 64))
    corr = signal.correlate(x, x, method="fft")[len(x)-1:]
    if not x.any() or len(corr) <= lag[-1]:
        return np.arange(offset or 0, seconds, 0.5)
    # Include harmonics so triplet subdivisions don't dominate the count.
    score = corr[lag].copy()
    for factor, weight in [(2, .42), (3, .19), (4, .12)]:
        score += weight * np.interp(lag * factor, np.arange(len(corr)), corr, right=0)
    period = lag[np.argmax(score * np.exp(-.36 * np.log(lag / 90) ** 2))]
    smooth = ndimage.gaussian_filter1d(x, 2.2)
    smooth /= ndimage.uniform_filter1d(smooth, 600) + .001
    phase = np.arange(min(len(x), period))
    first = round(offset * HZ) if offset is not None else int(phase[np.argmax([
        smooth[i:period*18:period].sum() for i in phase
    ])])
    # Dynamic program balances onset strength with continuity of neighbouring beats.
    best = np.full(len(x), -np.inf)
    back = np.full(len(x), -1)
    pace = np.full(len(x), float(period))
    first = min(first, len(x)-1)
    best[first] = 0
    steps = np.arange(round(period*.81), round(period*1.19)+1)
    for i in range(first + steps[0], len(x)):
        prev = i - steps[steps <= i - first]
        delta = i - prev
        values = (best[prev] - .8 * ((delta-pace[prev]) / (.04*period))**2
                  - .25 * ((delta-period) / (.1*period))**2)
        j = np.argmax(values)
        if np.isfinite(values[j]):
            best[i] = values[j] + min(4, smooth[i]) + .15
            back[i] = prev[j]
            pace[i] = .83 * pace[prev[j]] + .17 * delta[j]
    end = int(np.argmax(best))
    beats = []
    while end >= 0:
        beats.append(end / HZ)
        end = back[end]
    beats.reverse()
    while beats[-1] + period/HZ < seconds - .01:
        beats.append(beats[-1] + period/HZ)
    return np.array(beats)


def attacks(env, seconds, sensitivity):
    # Normalize separately to retain soft strokes in a quiet section and after a crash.
    base = np.percentile(env, 97, axis=1, keepdims=True)
    floor = max(float(base.max()) * .0008, 1e-6)
    scale = np.maximum(ndimage.uniform_filter1d(env, 400), base * .15) + floor
    z = np.log1p(env / scale)
    rise = np.maximum(0, z - np.pad(z, ((0, 0), (4, 0)))[:, :-4])
    shell = rise[1:4].max(axis=0)
    wires = rise[4:7].mean(axis=0)
    metal = .3 * rise[7] + .7 * rise[8]
    full = .75*rise[0] + shell + wires + metal
    candidates = {}
    # The independent shell pass preserves taps masked by a louder cymbal onset.
    for energy, threshold, distance in [
        (full, .65, 7), (shell + .62*wires, .38, 7),
        (rise[0], .40, 10), (metal, .30, 8)
    ]:
        padded = np.pad(energy, 1)
        peaks = signal.find_peaks(padded, height=threshold/sensitivity,
                                  prominence=threshold*.51/sensitivity, distance=distance)[0] - 1
        for i in peaks:
            candidates[i] = max(float(energy[i]/threshold), candidates.get(i, 0))
    clusters = []
    for i in sorted(candidates):
        if not clusters or i - clusters[-1][0] > 5:
            clusters.append([])
        clusters[-1].append(i)
    hits = []
    for group in clusters:
        i = max(group, key=lambda q: full[q])
        region = slice(max(0, i-3), i+5)
        r = rise[:, region].max(axis=1)
        level = env[:, region].max(axis=1)
        snap = r[4:7].mean()
        hiss = .3 * r[7] + .7 * r[8]
        body = max(r[1:4])
        time = round(max(0, (i-1.25)/HZ), 5)
        if time >= seconds:
            continue
        voices = []
        kick = r[0] > max(.34/sensitivity, .53*body) and level[0] > .43*level[1:4].max()
        if kick:
            voices.append(("kick", r[0], r[0] < .6))
        if body + .62*snap > .415/sensitivity and body > .2:
            # Suppress kick overtones unless a second strong attack is present.
            strongest = np.argmax(level[1:4] * r[1:4]) + 1
            if r[1] > .34 and level[1] > max(level[2]*.94, level[3]*.91, level[0]*.68):
                voice = "floor"
            elif strongest == 2 and level[2] > level[3]*1.84 and r[2] > .24:
                voice = "rack"
            else:
                voice = "snare"
            if not kick or (snap > .48 and level[strongest] > level[0]*1.19):
                voices.append((voice, .78*body+.22*snap, body < .49 or snap < .16))
        if hiss > max(.26/sensitivity, .63*snap) and r[8] > .18:
            tail = z[7:, i+7:i+21]
            sustain = float(tail.mean()) if tail.size else 0
            cym = "crash" if sustain > 1.05 and hiss > 1.05 else (
                "ride" if sustain > .54 else "hat")
            voices.append((cym, hiss, hiss < .5 or snap > hiss))
        for voice, power, review in voices:
            hits.append(dict(time=time, voice=voice, review=bool(review),
                             velocity=int(np.clip(96 * power, 20, 124))))
    return hits, full


def analyze(path, seconds, bpm=None, offset=None, sensitivity=1):
    hits, flux = attacks(envelopes(path), seconds, sensitivity)
    beats = pulse(flux, seconds, bpm, offset)
    # Keep a pickup interval for the audio before beat one.
    if not len(beats):
        raise ValueError("The first beat must be inside the selected audio.")
    return hits, beats.tolist()
