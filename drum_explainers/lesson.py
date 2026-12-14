"""Editable lesson format, phrase summaries and practice sticking."""

from bisect import bisect_right
from collections import Counter
import math

# Percentage positions from the player's perspective. Y increases towards the stool.
DEFAULT_KIT = {
    "crash": [21, 24], "ride": [75, 25], "hat": [15, 65], "rack": [41, 26],
    "kick": [54, 55], "snare": [35, 68], "floor": [76, 70],
}
NAMES = {"kick": "Kick", "snare": "Snare", "hat": "Hi-hat", "rack": "Rack tom",
         "floor": "Floor tom", "crash": "Crash", "ride": "Ride"}
SHELLS = {"snare", "rack", "floor"}


def text(value, limit=80):
    return " ".join(str(value).split())[:limit]


def check_kit(kit):
    if not isinstance(kit, dict) or set(kit) != set(DEFAULT_KIT):
        raise ValueError("Layout must include each of the seven kit voices.")
    seen = []
    for pos in kit.values():
        if not isinstance(pos, list) or len(pos) != 2:
            raise ValueError("Kit positions must be [x, y] pairs.")
        x, y = pos
        if not 11 <= x <= 89 or not 17 <= y <= 83:
            raise ValueError("Kit centres must be within 11–89% x and 17–83% y.")
        if any(math.hypot(x-a, (y-b)*.56) < 14 for a, b in seen):
            raise ValueError("Kit centres overlap. Move the pieces farther apart.")
        seen.append(pos)


def sticking(hits, kit):
    """Use the less costly reach. Allow doubles but avoid crossing on unisons."""
    last = {"L": (-1, "snare"), "R": (-1, "ride")}
    for hit in hits:
        name, time = hit["voice"], hit["time"]
        if name == "kick":
            hit["limb"] = "RF"
            continue
        preferred = "L" if name == "snare" else "R"

        def cost(hand):
            then, previous = last[hand]
            distance = math.dist(kit[name], kit[previous]) / 100
            return (hand != preferred) + max(0, .142 - (time-then)) * (13+distance*65)

        hand = min(last, key=cost)
        hit["limb"] = hand
        last[hand] = (time, name)


def measures(beats, seconds, meters):
    # An explicit offset is an anacrusis, not a clock shift applied to the audio.
    starts = list(beats)
    if not starts:
        raise ValueError("Expected at least one beat.")
    if seconds-starts[-1] < .045 and len(starts) > 1:
        starts.pop()
    bars = []
    if starts[0] > .05:
        bars.append([0., starts[0]])
    else:
        starts[0] = 0.
    starts.append(seconds)
    pos = turn = 0
    while pos < len(starts)-1:
        n = meters[turn % len(meters)]
        bars.append(starts[pos:pos+n+1])
        pos += n
        turn += 1
    return bars


def cue_bars(lesson):
    """Start visual counts and loops on slightly anticipated downbeats.

    The original beat map still drives the metronome. Never shift an attack.
    """
    times = [h["time"] for h in lesson["hits"]]
    previous = 0
    cues = []
    for bar in lesson["bars"]:
        row = [previous]
        for beat, stop in zip(bar, bar[1:]):
            previous = stop
            if stop < lesson["bars"][-1][-1]:
                tolerance = min(.028, .09 * (stop-beat))
                j = bisect_right(times, stop-tolerance)
                if j < len(times):
                    previous = min(stop, times[j])
            row.append(previous)
        cues.append(row)
    return cues


def split_hits(lesson, bars=None):
    if bars is None:
        bars = cue_bars(lesson)
    groups = [[] for _ in bars]
    starts = [b[0] for b in bars]
    for hit in lesson["hits"]:
        groups[bisect_right(starts, hit["time"])-1].append(hit)
    return groups


def phrases(lesson):
    groups = split_hits(lesson)
    for i in range(0, len(groups), 8):
        block = groups[i:i+8]
        counts = Counter(h["voice"] for bar in block for h in bar)
        target = max(range(len(block)), key=lambda j: sum(
            (1 + (h["voice"] in SHELLS)) for h in block[j]))
        bar = i+target+1
        pattern = " ".join(h["voice"] for h in block[target])
        if not counts:
            title, tip = "Space", "Count the rests. Listen for a pickup before the next downbeat."
        elif counts["floor"] + counts["rack"] > max(1, sum(counts.values()) * .15):
            title, tip = "Tom movement", "Rehearse the tom changes without cymbals. Add the foot on the second pass."
        elif any(h["voice"] == "snare" and h["velocity"] < 48 for h in block[target]):
            title, tip = "Snare dynamics", "Keep the taps close to the head. Lift only for the stronger strokes."
        elif counts["ride"] + counts["hat"] > 0:
            title, tip = "Timekeeping", "Play the cymbal line alone. Sing the kick rhythm before adding the foot."
        else:
            title, tip = "Coordination", "Speak the count through each rest. Add one limb at a time at half speed."
        yield dict(start=i+1, target=bar, title=title, tip=tip,
                   counts=dict(counts), pattern=pattern[:350])


def validate(lesson, duration):
    if lesson["version"] != 1 or not abs(lesson["duration"] - duration) <= .025:
        raise ValueError("Lesson version or audio duration mismatch. Check the excerpt.")
    check_kit(lesson["kit"])
    bars = lesson["bars"]
    end = 0
    for bar in bars:
        if not 2 <= len(bar) <= 8 or bar[0] != end or not all(
            math.isfinite(b) and b > a for a, b in zip(bar, bar[1:])
        ):
            raise ValueError("Bars must join exactly and have 1–7 positive beats.")
        end = bar[-1]
    if not bars or abs(end-lesson["duration"]) > 1e-5:
        raise ValueError("The bar map must span the entire clip.")
    prev = -1
    for h in lesson["hits"]:
        if not (prev <= h["time"] < end and h["time"] >= 0 and h["voice"] in NAMES
                and 1 <= h["velocity"] <= 127 and h["limb"] in ("L", "R", "LF", "RF")
                and isinstance(h["review"], bool)):
            raise ValueError(f"Invalid or unsorted hit: {h}")
        prev = h["time"]
    next_bar = 1
    for section in lesson["sections"]:
        if not (type(section["start"]) is int and type(section["target"]) is int and
                section["start"] == next_bar <= section["target"] <= min(next_bar+7, len(bars))):
            raise ValueError("Invalid section start or practice bar.")
        next_bar += 8
        section["tip"] = text(section["tip"], 145)
        section["title"] = text(section["title"], 36)
    if next_bar <= len(bars) or next_bar-8 > len(bars):
        raise ValueError("Supply one section per eight bars.")
    for key in ("title", "artist", "drummer"):
        lesson[key] = text(lesson[key])
