"""One engraving for the paper score, MP4 and interactive player."""

from bisect import bisect_right
from io import BytesIO
from itertools import combinations
from math import ceil

import pypdfium2
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

from .lesson import SHELLS, cue_bars, split_hits

INK, DIM, RUST, TEAL, BLUE = "#161e24", "#526169", "#b44217", "#006b5c", "#0064b8"
PAPER = "#f6f3ea"
# Distances from the top line, in half spaces.
POSITION = {"crash": -3, "ride": -2, "hat": -1, "rack": 1, "snare": 3,
            "floor": 5, "kick": 7}
WIDTH, HEIGHT = 960, 352


def clock(seconds):
    return f"{int(seconds)//60}:{int(seconds)%60:02d}"


def quantize(notes, start, end):
    """Find a compact subdivision for this beat without moving audio attacks."""
    chords = []
    for h in notes:
        if not chords or h["time"] - chords[-1][0]["time"] > .023:
            chords.append([])
        chords[-1].append(h)
    # Very slow counts may need more than eight slots. Keep every attack in
    # the timeline and group only the closest neighbours on the paper staff.
    while len(chords) > 8:
        j = min(range(1, len(chords)), key=lambda i:
                chords[i][0]["time"] - chords[i-1][-1]["time"])
        chords[j-1].extend(chords.pop(j))
    offsets = [(g[0]["time"] - start)/(end-start) for g in chords]
    best = float("inf")
    for n, penalty in [(1, 0), (2, .002), (3, .004), (4, .009), (6, .017), (8, .028)]:
        for slots in combinations(range(n), len(chords)):
            error = sum((v-u/n)**2 for v, u in zip(offsets, slots)) + penalty
            if error < best:
                best, grid, choice = error, n, slots
    groups = dict(zip(choice, chords))
    groups.setdefault(0, [])
    # Split dotted spans into a stroke followed by explicit rests.
    boundaries = sorted(groups) + [grid]
    for a, b in zip(boundaries, boundaries[1:]):
        while a < b:
            size = max(s for s in (1, 2, 4, 8) if s <= b-a and s <= grid)
            if a not in groups:
                groups[a] = []
            a += size
    return grid, groups


def prepare(lesson):
    """Use denser spacing in busy beats. Provide cursor anchors even on rests."""
    result = []
    cues = cue_bars(lesson)
    for index, (times, hits) in enumerate(zip(cues, split_hits(lesson, cues))):
        beats = [[] for _ in times[:-1]]
        for hit in hits:
            beats[bisect_right(times, hit["time"])-1].append(hit)
        rhythms = [quantize(group, a, b) for group, a, b in zip(beats, times, times[1:])]
        weights = [1 + .68 * (len(groups)-1) for _, groups in rhythms]
        left = 140
        columns = []
        for number, ((grid, notes), weight) in enumerate(zip(rhythms, weights)):
            width = weight * 779/sum(weights)
            units = sorted(notes)
            for slot, stop in zip(units, units[1:] + [grid]):
                x = left + width * (.45*units.index(slot)/len(units) + .55*slot/grid)
                t = times[number] + (times[number+1]-times[number])*slot/grid
                columns.append({"x": round(x, 2), "beat": number, "grid": grid,
                                "slot": slot, "units": stop-slot, "hits": notes[slot],
                                "time": notes[slot][0]["time"] if notes[slot] else t})
            left += width
        for col, following in zip(columns, columns[1:] + [{"x": 933}]):
            col["space"] = following["x"] - col["x"]
        # A late note can lie just beyond a subdivided rest in a very loose fill.
        for j, col in enumerate(columns):
            if j and col["time"] <= columns[j-1]["time"]:
                col["time"] = columns[j-1]["time"] + .0001
        result.append(dict(number=index+1, beats=times, grid=lesson["bars"][index], columns=columns))
    return result


def label(c, x, y, value, size, color=INK, font="Helvetica-Bold", align="left", width=None):
    value = str(value).encode("cp1252", "replace").decode("cp1252")
    if width:
        size = min(size, width / max(.01, c.stringWidth(value, font, 1)))
    c.setFillColor(HexColor(color))
    c.setFont(font, size)
    method = {"left": c.drawString, "right": c.drawRightString, "center": c.drawCentredString}
    method[align](x, y, value)


def line(c, x1, y1, x2, y2, weight=2, color=INK):
    c.setStrokeColor(HexColor(color))
    c.setLineWidth(weight)
    c.line(x1, y1, x2, y2)


def head(c, x, hit):
    voice = hit["voice"]
    y = 204 - POSITION[voice]*10
    color = BLUE if hit["review"] else INK
    if voice in ("ride", "crash", "hat"):
        if voice != "hat":
            line(c, x-14, 224, x+14, 224, 1.4)
        line(c, x-7, y-7, x+7, y+7, 3, color)
        line(c, x-7, y+7, x+7, y-7, 3, color)
        if voice == "crash":
            c.circle(x, y, 12)
    else:
        soft = voice in SHELLS and hit["velocity"] < 48
        c.saveState()
        c.translate(x, y)
        c.rotate(21)
        c.setFillColor(HexColor(color))
        c.scale(.8 if soft else 1, .8 if soft else 1)
        c.ellipse(-10, -7, 10, 7, fill=1, stroke=0)
        c.restoreState()
        if soft:
            for delta, symbol in [(-12, "("), (12, ")")]:
                label(c, x+delta, y-6, symbol, 19, color, align="center")
    return y


def rest(c, x, flags):
    if not flags:
        path = c.beginPath()
        path.moveTo(x-6, 185)
        path.lineTo(x+5, 172)
        path.lineTo(x-4, 161)
        path.lineTo(x+6, 151)
        path.curveTo(x-6, 156, x-10, 151, x-2, 143)
        c.setStrokeColor(HexColor(INK))
        c.setLineWidth(4)
        c.drawPath(path)
    else:
        for i in range(flags):
            y = 173 + i*10
            c.setFillColor(HexColor(INK))
            c.circle(x-4+i*3, y, 4.5, fill=1, stroke=0)
            line(c, x-4+i*3, y-3, x+6+i*3, y, 2)
        line(c, x+6+(flags-1)*3, y, x-3, 150, 2.8)


def beams(c, stems):
    for i, (x, depth) in enumerate(stems):
        for n in range(depth):
            y = 268-9*n
            if i+1 < len(stems) and stems[i+1][1] > n:
                line(c, x-1, y, stems[i+1][0]+1, y, 6)
            elif not i or stems[i-1][1] <= n:
                if len(stems) == 1:
                    c.setLineWidth(4)
                    c.bezier(x, y, x+4, y-8, x+15, y-12, x+11, y-26)
                else:
                    line(c, x, y, x+(-13 if i else 13), y, 6)


COUNTS = {1: [""], 2: ["", "&"], 3: ["", "tri", "let"], 4: ["", "e", "&", "a"],
          6: ["", "ta", "la", "&", "ta", "la"], 8: ["", ".", "e", ".", "&", ".", "a", "."]}


def staff(c, bar):
    beats = bar["beats"]
    label(c, 26, 315, f"BAR  {bar['number']:03d}     /     {clock(beats[0])}", 22, RUST)
    grid_times = bar["grid"]
    bpm = round(60*(len(beats)-1)/(grid_times[-1]-grid_times[0]))
    label(c, 932, 315, f"{bpm} BPM", 21, DIM, "Courier-Bold", "right")
    line(c, 26, 302, 934, 302, 1, "#c8ceca")
    for i in range(5):
        line(c, 26, 204-20*i, 934, 204-20*i, 1.35, DIM)
    for x in (26, 934):
        line(c, x, 124, x, 204)
    for x in (49, 60):
        line(c, x, 144, x, 184, 7)
    for i, v in enumerate((len(beats)-1, 4)):
        label(c, 91, 168-i*39, v, 43, INK, "Times-Bold", "center")
    for y, name in [(73, "HANDS"), (47, "FEET"), (16, "COUNT")]:
        label(c, 26, y, name, 18, DIM, "Courier")
    for beat in range(len(beats)-1):
        cols = [g for g in bar["columns"] if g["beat"] == beat]
        grid = cols[0]["grid"]
        if grid in (3, 6):
            x1, x2 = cols[0]["x"]-9, cols[-1]["x"]+16
            middle = (x1+x2)/2
            label(c, middle, 279, grid, 19, align="center")
            for x, end in [(x1, middle-10), (x2, middle+10)]:
                line(c, x, 280, x, 286, 1.6)
                line(c, x, 286, end, 286, 1.6)
        stems = []
        for col in cols:
            x, hits, slot = col["x"], col["hits"], col["slot"]
            flags = (grid // col["units"]).bit_length() - 1
            if not hits or not flags:
                beams(c, stems)
                stems = []
            if not hits:
                rest(c, x, flags)
            else:
                low = min(head(c, x, h) for h in hits)
                line(c, x+7, low, x+7, 268, 2.6)
                if flags:
                    stems.append((x+7, flags))
                if any(h["velocity"] >= 105 for h in hits):
                    label(c, x, 99, ">", 22, align="center")
                # Separate hands from feet so common cymbal + kick unisons
                # stay legible even in sextuplets.
                for y, foot in [(73, False), (47, True)]:
                    limbs = sorted({h["limb"] for h in hits if h["limb"].endswith("F") == foot})
                    if limbs:
                        color = INK if len(limbs) > 1 else (TEAL if limbs[0][0] == "L" else RUST)
                        label(c, x, y, "+".join(limbs), 20, color, align="center",
                              width=min(36, .85 * col["space"]))
            count = COUNTS[grid][slot] if slot else beat+1
            label(c, x, 16, count, 19 if slot else 23, DIM if slot else INK, align="center")
        beams(c, stems)


def raster(bar):
    buf = BytesIO()
    page = Canvas(buf, pagesize=(WIDTH, HEIGHT))
    page.setFillColor(HexColor(PAPER))
    page.rect(0, 0, WIDTH, HEIGHT, fill=1, stroke=0)
    staff(page, bar)
    page.save()
    with pypdfium2.PdfDocument(buf.getvalue()) as doc:
        return doc[0].render(scale=1).to_pil().convert("RGB")


def write_pdf(path, lesson, bars):
    c = Canvas(str(path), pagesize=(612, 792))
    c.setTitle(lesson["title"] + " / Drum study")
    for first in range(0, len(bars), 8):
        section = lesson["sections"][first//8]
        name = section["title"]
        ref = f"b{first+1}"
        c.bookmarkPage(ref)
        c.addOutlineEntry(f"{first+1}  /  {name}", ref)
        label(c, 35, 753, "DRUM STUDY     /     " + lesson["artist"].upper(), 9, RUST, width=390)
        label(c, 577, 753, f"{first//8+1:02d}    /    {ceil(len(bars)/8):02d}", 10, DIM,
              "Courier-Bold", "right")
        label(c, 35, 720, lesson["title"], 26, width=365)
        label(c, 577, 721, lesson["drummer"], 13, DIM, align="right", width=165)
        line(c, 35, 704, 577, 704, 1)
        label(c, 35, 686, "Blue: check by ear      ( )  Soft tap      >  Accent      L / R  Hands      LF / RF  Feet", 10, BLUE)
        label(c, 35, 670, "Spaces from top: rack, snare, floor, kick.    Crosses from top: circled crash, ride, hi-hat.", 10,
              DIM, "Helvetica")
        for i, bar in enumerate(bars[first:first+8]):
            c.saveState()
            c.translate(27 + 274*(i % 2), 541 - 127*(i//2))
            c.scale(.285, .285)
            staff(c, bar)
            c.restoreState()
        line(c, 35, 142, 577, 142, .6, DIM)
        label(c, 35, 117, f"BAR {section['target']}    /    {name}", 13, TEAL, width=540)
        lines = [""]
        for word in section["tip"].split():
            candidate = (lines[-1] + " " + word).strip()
            if c.stringWidth(candidate, "Helvetica", 11) > 535:
                lines.append(word)
            else:
                lines[-1] = candidate
        for j, row in enumerate(lines[:3]):
            label(c, 35, 97-15*j, row, 11, INK, "Helvetica", width=540)
        label(c, 35, 48, "Practice transcription. Timing, instrument choices and sticking are estimates.",
              9, DIM, "Helvetica")
        label(c, 577, 48, clock(bars[first]["beats"][0]), 10, RUST, "Courier", "right")
        c.showPage()
    c.save()
