# sublatch

[![CI](https://github.com/Bomatoo/sublatch/actions/workflows/ci.yml/badge.svg)](https://github.com/Bomatoo/sublatch/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/sublatch.svg)](https://pypi.org/project/sublatch/)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)

**Fetch, audio-sync, and load clean UTF-8 subtitles for `mpv` and local media in one shot—no media server required.**


![sublatch mpv demo](https://raw.githubusercontent.com/Bomatoo/sublatch/main/docs/demo.gif)

*Pressing `Alt+s` in `mpv` to fetch, audio-sync, and load subtitles without interrupting playback (trimmed for brevity). Demo footage: Tears of Steel — (CC) Blender Foundation.*

## Why sublatch?

If you watch local movies in `mpv` without running a full Plex/Jellyfin/Bazarr stack, subtitle setup usually breaks in two places:
- Download-only scripts grab subtitles for the wrong framerate or studio intro (e.g., 23.976 fps US subs on a 24.000 fps European Blu-ray), leaving you tapping `z` and `x` mid-movie.
- Manual syncing requires chaining `subliminal`, `ffsubsync`, `PATH` fixes, and Lua config paths by hand.

`sublatch` bridges that gap with a single Python CLI, an async `mpv` plugin, and an optional Windows Explorer right-click menu.

```text
> Example.Film.2023.1080p.BluRay.mkv
  [OK] Synced Example.Film.2023.1080p.BluRay.en.srt (offset +7.680s, scale 1.0000x, score 190207, vad=webrtc)
```

## Features

- **SubDL fallback provider:** Automatically falls back to SubDL when `subliminal` misses (configure `[providers.subdl]` in `config.toml` or set `SUBDL_API_KEY`).
- **One-command fetch + sync:** Downloads top-scoring subtitles with `subliminal` and aligns them with `ffsubsync` (including `--gss` framerate drift correction).
- **Smart reference probing:** Inspects tracks via `ffprobe`—aligns quickly against non-forced embedded text subtitles when present, skips bitmap tracks (PGS/VobSub) and forced-only stubs, and falls back to pure audio VAD (`webrtc`) automatically if a subtitle alignment scores poorly.
- **Clean UTF-8 output:** Re-encodes final `.srt` files to UTF-8 without BOM via `pysubs2` so accented European and Arabic scripts render cleanly.
- **Live async `mpv` plugin:** One command (`sublatch install-mpv`) installs two non-blocking hotkeys with a persistent elapsed-time OSD indicator:
  - **`Alt+s`** — Fetch, sync, and load subtitles while playback continues.
  - **`Alt+r`** — Re-sync the currently active external subtitle in place and hot-reload it.
- **Batch folder mode + `--dry-run`:** Process a whole movie directory safely with a summary report.
- **Windows Explorer integration:** Per-user (`HKCU`, no admin required) right-click menu via `sublatch install-context-menu`.

## Requirements

- **Python 3.10+**
- **`ffmpeg` and `ffprobe`** on your `PATH`:
  - Windows: `winget install Gyan.FFmpeg`
  - macOS: `brew install ffmpeg`
  - Ubuntu/Debian: `sudo apt install ffmpeg`

## Installation

Using `pipx` (recommended—avoids `PATH` issues on Windows):
```bash
pipx install sublatch
```

Using `uv`:
```bash
uv tool install sublatch
```

From a local clone:
```bash
git clone https://github.com/Bomatoo/sublatch.git
cd sublatch
pip install -e ".[dev]"
```

Verify your environment:
```bash
sublatch doctor
```

## Usage

```bash
# Fetch and auto-sync English subtitles for a movie or folder
sublatch movie.mkv
sublatch D:\Movies -l en,ar

# Preview a batch run without downloading or editing files
sublatch D:\Movies --dry-run

# Override foreign titles when providers index under the English title
sublatch Foreign.Title.2023.mkv --title "English Title"

# Re-sync existing sidecar .srt files without re-downloading
sublatch movie.mkv --resync

# Sync a specific .srt file directly
sublatch movie.mkv --sync-only movie.en.srt --keep-backup

# Handle mismatched cuts (e.g., Theatrical vs. Director's Cut)
sublatch movie.mkv --sync-only movie.en.srt --piecewise
```

## Integrations

### mpv Plugin
```bash
sublatch install-mpv
# Optional: customize default language, keybinds, or portable mpv folder
sublatch install-mpv -l en,ar --keybind Alt+s --resync-keybind Alt+r --mpv-dir C:\mpv\portable_config
```

### Windows Explorer Context Menu
```bash
sublatch install-context-menu
# Remove anytime:
sublatch uninstall-context-menu
```

## Configuration

Generate a starter `config.toml`:
```bash
sublatch config-init
```

Run `sublatch doctor` to see your exact config file path. Adding a free [OpenSubtitles.com](https://www.opensubtitles.com/) account dramatically improves hit rates for international films:

```toml
[general]
languages = ["en"]
hearing_impaired = false

[sync]
keep_backup = false
min_sync_score = 0.0
piecewise = false

[providers]
enabled = []

[providers.opensubtitlescom]
username = "your_username"
password = "your_password"
```

## Acknowledgments

`sublatch` stands on the shoulders of excellent open-source projects:
- [subliminal](https://github.com/Diaoul/subliminal) for multi-provider subtitle search and scoring
- [ffsubsync](https://github.com/smacke/ffsubsync) for language-agnostic audio VAD and FFT subtitle alignment
- [pysubs2](https://github.com/tkarabela/pysubs2) for clean subtitle parsing and UTF-8 normalization
- [mpv](https://mpv.io/) for scriptable playback

## License

MIT