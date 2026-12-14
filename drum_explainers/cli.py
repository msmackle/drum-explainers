import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from . import analysis, coach, media
from .export import render
from .lesson import DEFAULT_KIT, measures, phrases, sticking, text, validate


def parser():
    p = argparse.ArgumentParser(prog="drum-explain", description="Generate a playable drum study.")
    p.add_argument("source", help="YouTube video URL or local media file")
    p.add_argument("--out", type=Path, default=Path("lessons/study"), help="Output directory")
    p.add_argument("--title", help="Track title (defaults to source title)")
    p.add_argument("--artist", default="")
    p.add_argument("--drummer", default="")
    p.add_argument("--kit-image", type=Path, help="Kit photo to interpret with vision")
    p.add_argument("--ai", choices=("auto", "api", "codex", "off"), default="auto",
                   help="auto prefers OPENAI_API_KEY, then a signed-in Codex CLI")
    p.add_argument("--model", help="Provider model override")
    p.add_argument("--start", type=float, help="Source start in seconds")
    p.add_argument("--duration", type=float, help="Excerpt length in seconds (default full track)")
    p.add_argument("--drum-stem", type=Path, help="Time-aligned local stem for detection only")
    p.add_argument("--bpm", type=float, help="Lock a constant quarter-note tempo")
    p.add_argument("--offset", type=float, help="Seconds from clip start to first downbeat")
    p.add_argument("--meter", help="Quarter beats per bar, or a cycle like 4,4,3,3,4,3")
    p.add_argument("--sensitivity", type=float, default=.9, help="Detection multiplier, 0.5 to 2")
    p.add_argument("--fps", type=int, choices=(24, 30, 40, 60), default=40)
    p.add_argument("--height", type=int, choices=(720, 1080), default=1080)
    p.add_argument("--lesson", type=Path, help="Render edited JSON, skipping analysis and AI")
    p.add_argument("--analyze-only", action="store_true", help="Stop after writing lesson.json")
    p.add_argument("--force", action="store_true", help="Replace existing outputs of the same names")
    return p


def generate(args):
    media.require("ffmpeg")
    if args.lesson:
        lesson = json.loads(args.lesson.read_text(encoding="utf-8"))
        if not isinstance(lesson, dict):
            raise ValueError("Expected a lesson JSON object.")
        if args.start is None:
            args.start = lesson.get("source_start", 0)
        if args.duration is None:
            args.duration = lesson["duration"]
    if args.start is None:
        args.start = 0
    if not math.isfinite(args.start) or args.start < 0:
        raise ValueError("Start must be nonnegative.")
    if args.duration is not None and not .25 <= args.duration < math.inf:
        raise ValueError("Duration must be at least .25 seconds.")
    if args.bpm is not None and not 25 <= args.bpm <= 350:
        raise ValueError("Use 25 to 350 BPM.")
    if not .5 <= args.sensitivity <= 2:
        raise ValueError("Sensitivity must be in [0.5, 2].")
    meters = [int(x) for x in (args.meter or "4").split(",")]
    if not all(1 <= n <= 7 for n in meters):
        raise ValueError("Use 1–7 quarter beats per bar.")
    if args.lesson and any((args.kit_image, args.drum_stem, args.bpm, args.meter,
                            args.offset is not None, args.title, args.artist, args.drummer)):
        raise ValueError("Edit the JSON directly when using --lesson.")
    if args.kit_image and not args.kit_image.is_file():
        raise ValueError("Kit image not found.")
    mode = "off" if args.lesson else coach.provider(args.ai)
    if args.kit_image and mode == "off":
        raise ValueError("Use --ai api or codex to interpret a kit photo.")
    outputs = ["lesson.json"]
    if not args.analyze_only:
        outputs.extend(["lesson.mp4", "player.html", "score.pdf"])
    out = args.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    for name in outputs:
        path = out / name
        if path.exists() and not args.force:
            raise ValueError(f"{path} already exists. Pick another --out or use --force.")
        inputs = [Path(args.source), args.kit_image, args.drum_stem]
        if path.is_dir() or any(item and item.resolve() == path for item in inputs):
            raise ValueError(f"Unsafe output path: {path}")

    with TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        pcm, seconds, title = media.source_audio(args.source, work, args.start, args.duration)
        if not args.lesson:
            if args.offset is not None and not 0 <= args.offset < seconds:
                raise ValueError("Offset must be inside the selected clip.")
            analysis_pcm = pcm
            if args.drum_stem:
                analysis_pcm = work / "stem.wav"
                stem_duration = media.decode(args.drum_stem, analysis_pcm, args.start, args.duration)
                if abs(stem_duration-seconds) > .025:
                    raise ValueError("Drum stem must match the selected audio duration.")
            print(f"Analyzing {seconds:.2f} seconds locally.", flush=True)
            hits, beats = analysis.analyze(analysis_pcm, seconds, args.bpm, args.offset,
                                           args.sensitivity)
            lesson = dict(version=1, title=text(args.title or title), artist=text(args.artist),
                          drummer=text(args.drummer), duration=seconds, kit=DEFAULT_KIT.copy(),
                          bars=measures(beats, seconds, meters), hits=hits)
            lesson["sections"] = list(phrases(lesson))
            print(f"{len(hits)} estimated strokes. Coaching mode: {mode}.", flush=True)
            coach.coach(lesson, mode, args.model, args.kit_image)
            sticking(hits, lesson["kit"])
            for sec in lesson["sections"]:
                del sec["counts"], sec["pattern"]
        lesson["source_start"] = args.start
        validate(lesson, seconds)
        (work / "lesson.json").write_text(json.dumps(lesson, indent=2, allow_nan=False),
                                          encoding="utf-8")
        if not args.analyze_only:
            render(work, lesson, pcm, args.fps, args.height)
        for name in outputs:
            (work / name).replace(out / name)
            print(out / name)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        generate(args)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print(f"drum-explain: {exc}", file=sys.stderr)
        return 1
    return 0
