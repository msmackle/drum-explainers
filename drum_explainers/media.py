"""Use a single decoded PCM clock for analysis and both playback formats."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit
import wave


def require(name):
    if not shutil.which(name):
        raise ValueError(f"Install {name} and put it on PATH first.")


def youtube(url, folder):
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or parsed.hostname not in {
        "youtu.be", "youtube.com", "www.youtube.com", "music.youtube.com",
        "m.youtube.com", "www.youtube-nocookie.com",
    }:
        raise ValueError("Provide a YouTube video URL or an existing audio/video file.")
    # Fixed filename in an isolated directory. Do not interpolate titles into paths.
    command = [
        sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist",
        "--max-downloads", "1", "--no-simulate", "--quiet",
        "--match-filters", "!is_live", "-f", "bestaudio/best",
        "-o", "source.%(ext)s", "--print", "after_move:%()j", "--", url,
    ]
    result = subprocess.run(command, cwd=folder, stdout=subprocess.PIPE, text=True)
    # yt-dlp can return 101 when --max-downloads is reached.
    if result.returncode not in (0, 101) or not result.stdout.strip():
        raise ValueError("YouTube download failed. Update yt-dlp or pass a local copy.")
    info = json.loads(result.stdout.strip().splitlines()[-1])
    path = Path(info["filepath"])
    path = (folder / path).resolve()
    if path.parent != folder.resolve() or not path.is_file():
        raise ValueError("Downloader returned an invalid audio path.")
    return path, info.get("title") or "Drum study"


def decode(path, target, start=0, duration=None):
    if not path.is_file():
        raise ValueError(f"Missing input file: {path}")
    command = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(start),
               "-protocol_whitelist", "file,pipe", "-i", os.fspath(path), "-map", "0:a:0"]
    if duration is not None:
        command.extend(["-t", str(duration)])
    subprocess.run(command + ["-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", target],
                   check=True)
    with wave.open(str(target)) as f:
        seconds = f.getnframes() / f.getframerate()
    if seconds < 0.25:
        raise ValueError("The requested excerpt has less than 0.25 seconds of audio.")
    return seconds


def source_audio(source, folder, start, duration):
    if source.startswith(("http://", "https://")):
        path, title = youtube(source, folder)
    else:
        path = Path(source).expanduser().resolve()
        title = path.stem
    pcm = folder / "recording.wav"
    seconds = decode(path, pcm, start, duration)
    return pcm, seconds, title
