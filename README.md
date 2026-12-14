# Drum explainers

Turn one YouTube video or local recording into a drum lesson. The overhead kit, scrolling position on a two-bar score and suggested sticking follow the same stroke times. The default run covers the full recording. Use media you have permission to download and include in the outputs.

## Install

Use Python 3.10 or newer and FFmpeg with libx264, AAC and libmp3lame. For YouTube, install Deno on your PATH for [yt-dlp's JavaScript support](https://github.com/yt-dlp/yt-dlp/wiki/EJS). On macOS with Homebrew, run the following from this checkout.

```sh
brew install python ffmpeg deno
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install .
drum-explain --help
```

On Linux, install Python, venv support, FFmpeg and Deno using your preferred package manager and run the same commands starting with `python3 -m venv`. For development use `python -m pip install -e .`. The equivalent module entry point is `python -m drum_explainers`.

## Make a lesson

```sh
drum-explain "https://www.youtube.com/watch?v=WWsNTvtTxAQ" \
  --title "Head Down" --artist "Soundgarden" --drummer "Matt Cameron" \
  --kit-image kit.jpg --out lessons/head-down
```

Omit `--kit-image` for a standard right-handed layout. The image can be a JPEG, PNG or WebP. Use a clear shot from the player's side when possible. The two AI modes interpret the photo as positions for seven voices on a new overhead diagram. Extra cymbals and multiple toms of the same kind share a voice. The photo stays out of the rendered files.

| Output | Use |
| --- | --- |
| `lesson.mp4` | H.264 video with the recording, animated hits, beat counts, two bars of notation and practice chapters. Defaults to 1080p at 40 fps. |
| `player.html` | Open directly in a recent browser. The score images and MP3 are embedded. Choose ¼× to 1.25× playback, jump to a bar, loop one to eight bars or drill the suggested bar at half speed. |
| `score.pdf` | Print the vector score. Each page has up to eight bars, a notation key, suggested limbs and a practice tip. |
| `lesson.json` | Review beat boundaries, hits, sticking, kit coordinates and coaching before another render. |

Use **Space** to play or pause and **← / →** to step through strokes. The **Listen** menu can mix a synthesized guide into the recording or play just the guide for hands, feet, snare and toms, or uncertain notes. The click follows the beat map. The guide is generated from detected hits, so compare it against the recording by ear. For the MP4, adjust speed in your video player.

### Choose an account

- `--ai auto` (default) uses `OPENAI_API_KEY` if set, otherwise the local Codex CLI. A provider error stops the run. There is no automatic retry on another account.
- `--ai api` uses your own [OpenAI API key](https://platform.openai.com/api-keys) from the environment with the Responses API. The default model is `gpt-4.1-mini`. Standard API charges apply. Keep the key out of command arguments, files and source control.
- `--ai codex` reuses an existing [Codex CLI](https://developers.openai.com/codex/cli/) sign-in. If needed, install a recent CLI, run `codex login` and choose ChatGPT. Check with `codex login status`. Browser sign-in alone is insufficient. The workflow delegates authentication to `codex exec` in an ephemeral read-only session and excludes API keys from that subprocess.
- `--ai off` uses local practice tips and the standard kit. Skip the photo and edit the kit positions in JSON if needed. This mode works offline with a local file.

Use `--model` to override the selected provider's model. Choose one that supports structured output and, for a photo, image input. AI receives eight-bar summaries including voice counts, the target bar's sequence of instruments and a draft tip, in batches of up to 24 sections. Only the first request includes the resized kit photo. Audio processing and rendering stay local. YouTube input requires network access on each run, including a re-render.

### Check a passage first

```sh
drum-explain take.wav --ai off --start 45 --duration 20 \
  --height 720 --fps 24 --out lessons/preview
```

Select one video per invocation. The downloader ignores playlists and uses a temporary directory. If YouTube asks for sign-in or refuses the download, try `python -m pip install -U 'yt-dlp[default]'` or supply a local audio/video file. A time range limits analysis and rendering. The downloader may still retrieve the whole source. Give each run its own output directory or use `--force` to replace the named outputs.

## Refine a transcription

Treat the result as a practice transcription. A full mix can mask quiet strokes, introduce false bass or cymbal hits, or confuse the snare and toms. **Blue notes** flag some uncertain classifications. Check the other notes too. Hand assignments are suggestions inferred from reach and timing. The kick defaults to RF. You can mark a pedal hi-hat LF manually.

1. Start with an aligned drum stem if available. FFmpeg extracts the same time range from both sources. The original mix remains in both playback files.
2. Check the pulse and first downbeat. Automatic tempo tracking can pick half or double time. Use `--bpm 120` to lock the quarter note, `--offset 0.32` to place the first downbeat 320 ms into the excerpt and `--meter 3` for 3/4. The default is 4/4. A comma-separated cycle such as `--meter 4,4,3,3,4,3` repeats in quarter-note units. A lead-in may appear as a pickup bar.
3. Try raising `--sensitivity` for missing taps or lowering it for bleed. The range is 0.5 to 2 and the default is 0.9. Run `--analyze-only` to skip encoding while checking results.

```sh
drum-explain mix.wav --drum-stem drums.wav --sensitivity 1.1 \
  --start 15 --duration 120 --ai off --analyze-only --out lessons/review

# Edit lessons/review/lesson.json, then render with the same source.
drum-explain mix.wav --lesson lessons/review/lesson.json --out lessons/final
```

The second command reads the saved excerpt start and length. It skips detection and all AI calls. Keep an original copy of your edits. One entry in `hits` might look like this.

```json
{"time": 1.243, "voice": "snare", "velocity": 39, "limb": "L", "review": false}
```

- `time` is in seconds from the start of the excerpt. Keep hits sorted. Use separate entries at the same time for unisons.
- `voice` is `kick`, `snare`, `rack`, `floor`, `hat`, `ride` or `crash`. Velocity ranges from 1 to 127. Limbs are `L`, `R`, `LF` and `RF`. The `review` flag controls blue noteheads.
- Each `kit` entry is an [x, y] percentage from the player's perspective. X increases to the right (11–89) and Y towards the stool (17–83). Keep the centres separated.
- Each row of `bars` contains the beat starts followed by the end time. Adjacent rows share an endpoint. Keep one to seven quarter beats per row. `sections` contains one title, tip and practice target for each group of eight bars, with bar numbers starting at 1.

The analyzer measures changes in nine frequency bands at two time resolutions. Separate onset passes look for shells, low frequencies and metal attacks. The score chooses a subdivision per beat, including triplets and sextuplets. A slightly early strike can start a visual count or loop while the click retains its original time. The staff groups near-unisons within 23 ms and fits at most eight distinct positions per beat. Very dense rolls may share noteheads. The kit animation and guide use the full hit timeline.

## Tests

```sh
python -m unittest discover -s tests -v
```

The suite generates a short drum pattern, checks close snare strokes and descending toms, edits and re-renders the score and decodes the resulting video. It uses real FFmpeg and ffprobe with simulated YouTube and OpenAI responses. No account or external recording is required.
