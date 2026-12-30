from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pysubs2

from sublatch.probe import MediaProbe

_SCORE_RE = re.compile(r"score:\s*([-+]?\d+(?:\.\d+)?)", re.IGNORECASE)
_OFFSET_RE = re.compile(r"offset seconds:\s*([-+]?\d+(?:\.\d+)?)", re.IGNORECASE)
_SCALE_RE = re.compile(r"framerate scale factor:\s*([-+]?\d+(?:\.\d+)?)", re.IGNORECASE)


@dataclass
class SyncResult:
    srt_path: Path
    success: bool
    vad_used: str
    offset_seconds: float | None = None
    scale_factor: float | None = None
    score: float | None = None
    backup_path: Path | None = None
    error: str | None = None


def _ffsubsync_base_cmd() -> list[str]:
    exe_name = "ffsubsync.exe" if sys.platform == "win32" else "ffsubsync"
    sibling = Path(sys.executable).parent / exe_name
    if sibling.exists():
        return [str(sibling)]
    found = shutil.which("ffsubsync")
    if found:
        return [found]
    return [sys.executable, "-m", "ffsubsync.ffsubsync"]


def _run_ffsubsync(
    video_path: Path,
    srt_path: Path,
    out_path: Path,
    vad: str,
    piecewise: bool,
) -> tuple[int, str]:
    cmd = [
        *_ffsubsync_base_cmd(),
        str(video_path),
        "-i",
        str(srt_path),
        "-o",
        str(out_path),
        "--gss",
        "--vad",
        vad,
    ]
    if piecewise:
        cmd.append("--split-penalty")

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    combined = f"{proc.stdout}\n{proc.stderr}"
    return proc.returncode, combined


def _parse_metrics(output: str) -> tuple[float | None, float | None, float | None]:
    score_m = _SCORE_RE.findall(output)
    offset_m = _OFFSET_RE.findall(output)
    scale_m = _SCALE_RE.findall(output)

    score = float(score_m[-1]) if score_m else None
    offset = float(offset_m[-1]) if offset_m else None
    scale = float(scale_m[-1]) if scale_m else None
    return score, offset, scale


def _normalize_utf8_no_bom(srt_path: Path) -> None:
    """Re-save as clean UTF-8 without BOM so mpv and legacy players read cleanly."""
    subs = pysubs2.load(str(srt_path))
    subs.save(str(srt_path), encoding="utf-8")


def sync_subtitle(
    video_path: Path,
    srt_path: Path,
    probe: MediaProbe,
    keep_backup: bool = False,
    min_sync_score: float = 0.0,
    piecewise: bool = False,
) -> SyncResult:
    if not shutil.which("ffmpeg"):
        return SyncResult(
            srt_path=srt_path,
            success=False,
            vad_used="none",
            error="ffmpeg not found on PATH. Install ffmpeg (e.g. winget install Gyan.FFmpeg).",
        )

    tmp_out = srt_path.with_suffix(".sublatch.tmp.srt")
    preferred_vad = "subs_then_webrtc" if probe.has_usable_text_subs else "webrtc"

    try:
        rc, output = _run_ffsubsync(video_path, srt_path, tmp_out, preferred_vad, piecewise)
        score, offset, scale = _parse_metrics(output)

        # Fallback to pure audio VAD if embedded-subtitle alignment failed or scored poorly
        if preferred_vad != "webrtc" and (rc != 0 or score is None or score <= 0):
            preferred_vad = "webrtc"
            rc, output = _run_ffsubsync(video_path, srt_path, tmp_out, preferred_vad, piecewise)
            score, offset, scale = _parse_metrics(output)

        if rc != 0 or not tmp_out.exists():
            tail = "\n".join(output.strip().splitlines()[-8:])
            return SyncResult(
                srt_path=srt_path,
                success=False,
                vad_used=preferred_vad,
                error=tail or f"ffsubsync exited with code {rc}",
            )

        _normalize_utf8_no_bom(tmp_out)

        low_confidence = score is not None and score < min_sync_score
        backup_path: Path | None = None
        if keep_backup or low_confidence:
            backup_path = srt_path.with_suffix(srt_path.suffix + ".bak")
            shutil.copy2(srt_path, backup_path)

        tmp_out.replace(srt_path)

        return SyncResult(
            srt_path=srt_path,
            success=True,
            vad_used=preferred_vad,
            offset_seconds=offset,
            scale_factor=scale,
            score=score,
            backup_path=backup_path,
        )
    finally:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
