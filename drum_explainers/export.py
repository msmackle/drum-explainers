"""Bundle the offline player and stream frames to FFmpeg."""

import base64
import io
import json
import math
from pathlib import Path
import subprocess

from PIL import Image

from .score import prepare, write_pdf
from .view import Stage


def image_url(im):
    raw = io.BytesIO()
    im.save(raw, format="PNG", compress_level=3)
    return "data:image/png;base64," + base64.b64encode(raw.getvalue()).decode()


def player(path, stage, pcm):
    mp3 = path.with_suffix(".mp3")
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", pcm, "-codec:a",
                    "libmp3lame", "-b:a", "256k", mp3], check=True)
    data = {**stage.lesson, "xy": stage.xy, "background": image_url(stage.bg),
            "cues": [bar["beats"] for bar in stage.bars],
            "cards": [image_url(im) for im in stage.cards],
            "score": [image_url(stage.score(i)) for i in range(len(stage.bars)+1)],
            "columns": [[[col["time"], col["x"]] for col in bar["columns"]]
                        for bar in stage.bars]}
    html = Path(__file__).with_name("player.html").read_text(encoding="utf-8")
    safe = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    audio = base64.b64encode(mp3.read_bytes()).decode("ascii")
    path.write_text(html.replace("__AUDIO__", audio).replace("__LESSON__", safe),
                    encoding="utf-8")


def metadata(path, stage):
    lesson = stage.lesson
    lines = [";FFMETADATA1"]
    sections = lesson["sections"]
    times = [stage.bars[sec["start"]-1]["beats"][0] for sec in sections] + [lesson["duration"]]
    for section, a, b in zip(sections, times, times[1:]):
        title = "".join(("\\" if ch in "=;#\\" else "") + ch for ch in section["title"])
        lines.extend(["[CHAPTER]", "TIMEBASE=1/1000", f"START={round(a*1000)}",
                      f"END={round(b*1000)}", f"title={section['start']:03} - {title}"])
    path.write_text("\n".join(lines)+"\n", encoding="utf-8")


def video(path, stage, pcm, fps, height):
    chapters = path.with_suffix(".ffmeta")
    metadata(chapters, stage)
    size = (height*16//9, height)
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{size[0]}x{height}", "-r", str(fps), "-i", "pipe:0", "-i", pcm,
        "-f", "ffmetadata", "-i", chapters, "-map", "0:v", "-map", "1:a",
        "-map_chapters", "2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-pix_fmt", "yuv420p", "-g", str(fps*2), "-c:a", "aac", "-b:a", "256k",
        "-movflags", "+faststart", path,
    ]
    seconds = stage.lesson["duration"]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as ffmpeg:
        for i in range(math.ceil(seconds*fps)):
            frame = stage.frame(min((i+.5)/fps, seconds-1e-7))
            if frame.size != size:
                frame = frame.resize(size, Image.Resampling.BILINEAR)
            ffmpeg.stdin.write(frame.tobytes())
            if i % (fps*30) == 0:
                print(f"Video {i//fps} / {seconds:.1f} s", flush=True)
        ffmpeg.stdin.close()
        if ffmpeg.wait():
            raise ValueError("Video encoding failed. Check the FFmpeg error above.")


def render(folder, lesson, pcm, fps, height):
    bars = prepare(lesson)
    stage = Stage(lesson, bars)
    write_pdf(folder / "score.pdf", lesson, bars)
    player(folder / "player.html", stage, pcm)
    video(folder / "lesson.mp4", stage, pcm, fps, height)
