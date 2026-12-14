"""Draw the player's-eye kit and lesson cards. Only the timing overlays move."""

from bisect import bisect_right
from functools import lru_cache
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import reportlab

from .lesson import NAMES
from .score import PAPER, clock, raster

BG, IVORY, GREY = "#11171b", "#faf5ea", "#bfcbd0"
MINT, ORANGE, BLUE = "#74ead0", "#ff995e", "#68baff"


@lru_cache(maxsize=128)
def font(size, bold=True):
    path = Path(reportlab.__file__).parent / "fonts" / ("VeraBd.ttf" if bold else "Vera.ttf")
    return ImageFont.truetype(str(path), size)


def write(d, x, y, msg, size, color=IVORY, anchor="lm", bold=True, width=0):
    msg = str(msg)
    f = font(size, bold)
    if width and f.getlength(msg) > width:
        size = max(12, int(size*width/f.getlength(msg)))
        f = font(size, bold)
        while msg and f.getlength(msg) > width:
            msg = msg[:-2].rstrip() + "…" if len(msg) > 2 else ""
    d.text((x, y), msg, font=f, fill=color, anchor=anchor)


def coordinate_map(kit):
    centres = {k: (round(32+x*10.65), round(24+y*6)) for k, (x, y) in kit.items()}
    result = {}
    for k, point in centres.items():
        dist = min(math.dist(point, p) for key, p in centres.items() if k != key)
        radius = min(int(.48*dist), 145 if k in ("crash", "ride") else 114,
                     point[1]-9, 626-point[1], point[0]-10, 1130-point[0])
        result[k] = [*point, radius]
    return result


def instrument(im, name, x, y, r):
    """Lathed metal, dimples, hoops and tuning lugs at their final kit coordinates."""
    d = ImageDraw.Draw(im)
    cymbal = name in ("hat", "ride", "crash")
    for margin, shade in [(7, "#090e12"), (3, "#75554b"), (1, "#c9ac84")]:
        d.ellipse((x-r-margin, y-r-margin, x+r+margin, y+r+margin), fill=shade)
    v, u = np.mgrid[-r:r+1, -r:r+1] / r
    dist = np.hypot(u, v)
    angle = np.arctan2(v, u)
    rng = np.random.default_rng(r)
    grain = rng.normal(0, .017, size=u.shape)
    if cymbal:
        color = (202, 166, 104) if name != "ride" else (168, 143, 110)
        light = (.86 + .24*np.cos(2*angle+1.3) + .14*np.sin(5*angle)
                 + .048*np.cos(dist*r*2.7) + grain*2)
        light += .18*np.exp(-((dist-.23)/.056)**2) - .21*(dist < .165)
    else:
        color = (229, 220, 203) if name != "kick" else (96, 111, 118)
        light = 1 - .37 * dist**9 - .08*v + grain
    rgb = np.clip(light[:, :, None]*np.array(color), 0, 255).astype("uint8")
    im.paste(Image.fromarray(rgb), (x-r, y-r), Image.fromarray((dist <= 1).astype("uint8")*255))
    if cymbal:
        d.ellipse((x-12, y-12, x+12, y+12), "#141518", "#c6a17b", 3)
    else:
        for a in range(0, 360, 36):
            dx = x + r*math.cos(math.radians(a))
            dy = y + r*math.sin(math.radians(a))
            d.ellipse((dx-6, dy-6, dx+6, dy+6), "#ae9380", "#4a3530", 2)
        d.ellipse((x-r+6, y-r+6, x+r-6, y+r-6), outline="#785444", width=4)
    title = NAMES[name].upper()
    dy = y + round(.64*r)
    width = min(int(r*.83), round(font(19).getlength(title)/2)+12)
    d.rounded_rectangle((x-width, dy-15, x+width, dy+15), 6, BG)
    write(d, x, dy, title, 19, anchor="mm", width=2*width-8)


def backdrop(lesson, xy):
    im = Image.new("RGB", (1920, 722), BG)
    for name, pos in xy.items():
        instrument(im, name, *pos)
    d = ImageDraw.Draw(im)
    d.line((1133, 41, 1133, 686), "#415058", 2)
    write(d, 38, 668, "SUGGESTED", 19, GREY)
    for x, limb, label, col in [(218, "L", "Left", MINT), (366, "R", "Right", ORANGE)]:
        d.ellipse((x-18, 650, x+18, 686), col)
        write(d, x, 668, limb, 21, BG, "mm")
        write(d, x+32, 668, label, 22)
    write(d, 530, 668, "LF / RF   Feet", 21)
    write(d, 756, 668, "Blue notes   Check by ear", 21, BLUE)
    write(d, 1190, 60, lesson["artist"].upper() or "DRUM STUDY", 26, ORANGE, width=665)
    write(d, 1186, 138, lesson["title"], 74, width=666)
    write(d, 1190, 213, lesson["drummer"] or "Drum study", 29, width=495)
    write(d, 1856, 213, clock(lesson["duration"]), 26, BLUE, "rm")
    d.line((1190, 260, 1856, 260), "#415058", 2)
    d.line((1190, 541, 1856, 541), "#415058", 2)
    return im


def card(section):
    im = Image.new("RGB", (690, 266), BG)
    d = ImageDraw.Draw(im)
    write(d, 10, 41, f"PRACTICE    /    BAR   {section['target']:03}", 22, ORANGE)
    write(d, 8, 100, section["title"], 42, width=656)
    for size in range(30, 17, -1):
        lines = [""]
        for word in section["tip"].split():
            addition = (lines[-1] + " " + word).strip()
            if font(size, False).getlength(addition) > 650:
                lines.append(word)
            else:
                lines[-1] = addition
        if len(lines) <= 3:
            break
    for j, row in enumerate(lines[:3]):
        write(d, 10, 156+40*j, row, size, GREY, bold=False, width=650)
    return im


def cursor(columns, now, stop):
    i = max(0, bisect_right(columns, now, key=lambda col: col["time"])-1)
    a = columns[i]
    b = columns[i+1] if i+1 < len(columns) else {"time": stop, "x": 932}
    progress = max(0, min(1, (now-a["time"])/max(.001, b["time"]-a["time"])))
    return a["x"], a["x"] + (b["x"]-a["x"])*progress


class Stage:
    def __init__(self, lesson, bars):
        self.lesson = lesson
        self.bars = bars
        self.xy = coordinate_map(lesson["kit"])
        self.bg = backdrop(lesson, self.xy)
        self.cards = [card(section) for section in lesson["sections"]]
        self.bar_index = None

    @lru_cache(maxsize=3)
    def score(self, i):
        if i < len(self.bars):
            return raster(self.bars[i])
        im = Image.new("RGB", (960, 352), PAPER)
        write(ImageDraw.Draw(im), 480, 173, "END OF TRACK", 32, BG, "mm")
        return im

    def still(self, i):
        im = Image.new("RGB", (1920, 1080), BG)
        im.paste(self.bg)
        im.paste(self.cards[i//8], (1180, 267))
        im.paste(self.score(i), (0, 728))
        im.paste(self.score(i+1), (960, 728))
        return im

    def frame(self, t):
        i = bisect_right(self.bars, t, key=lambda bar: bar["beats"][0])-1
        if i != self.bar_index:
            self.bar_index = i
            self.base = self.still(i)
        im = self.base.copy()
        d = ImageDraw.Draw(im, "RGBA")
        hits = self.lesson["hits"]
        recent = bisect_right(hits, t-.18, key=lambda h: h["time"])
        for hit in hits[recent:bisect_right(hits, t, key=lambda h: h["time"])]:
            x, y, r = self.xy[hit["voice"]]
            age = (t-hit["time"])/.18
            radius = (.4+.52*age)*r
            color = MINT if hit["limb"].startswith("L") else ORANGE
            opacity = f"{round((1-age)*255):02x}"
            d.ellipse((x-radius, y-radius, x+radius, y+radius), outline=color+opacity, width=7)
            d.ellipse((x-31, y-31, x+31, y+31), color+opacity, BG+opacity, 3)
            write(d, x, y, hit["limb"], 26, BG+opacity, "mm")
        bar = self.bars[i]
        beats = bar["beats"]
        meter = len(beats)-1
        beat = bisect_right(beats, t)-1
        write(d, 1190, 585, f"BAR  {i+1:03}    /    {meter}/4", 24)
        write(d, 1856, 585, clock(t), 23, GREY, "rm")
        step = 672 / meter
        for j in range(meter):
            x = 1190 + j*step
            d.rounded_rectangle((x, 618, x+step-8, 680), 6, ORANGE if j==beat else "#293237")
            write(d, x+step/2-4, 649, j+1, 28, BG if j==beat else IVORY, "mm")
        d.rectangle((0, 722, 1920*t/self.lesson["duration"], 727), ORANGE)
        x, pointer = cursor(bar["columns"], t, beats[-1])
        d.rectangle((x-15, 783, x+15, 1077), "#ff7f3440")
        d.line((pointer, 784, pointer, 1068), "#bb451b", 3)
        return im
