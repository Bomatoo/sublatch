from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import shutil
import subprocess

TEXT_SUB_CODECS = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text"}
BITMAP_SUB_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle"}


@dataclass
class SubtitleStreamInfo:
    index: int
    codec: str
    language: str
    forced: bool
    is_text: bool


@dataclass
class MediaProbe:
    fps: float | None = None
    subtitle_streams: list[SubtitleStreamInfo] = field(default_factory=list)

    @property
    def has_usable_text_subs(self) -> bool:
        """True only when a non-forced embedded text subtitle track exists."""
        return any(s.is_text and not s.forced for s in self.subtitle_streams)


def _parse_fps(rate_str: str | None) -> float | None:
    if not rate_str or rate_str == "0/0":
        return None
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        try:
            num, den = float(num_s), float(den_s)
            return round(num / den, 3) if den else None
        except ValueError:
            return None
    try:
        return round(float(rate_str), 3)
    except ValueError:
        return None


def probe_video(video_path: Path) -> MediaProbe:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return MediaProbe()

    cmd = [
        ffprobe,
        "-v", "error",
        "-show_streams",
        "-of", "json",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        return MediaProbe()

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return MediaProbe()

    fps: float | None = None
    subs: list[SubtitleStreamInfo] = []

    for stream in payload.get("streams", []):
        codec_type = stream.get("codec_type")
        if codec_type == "video" and fps is None:
            fps = _parse_fps(stream.get("avg_frame_rate") or stream.get("r_frame_rate"))
        elif codec_type == "subtitle":
            codec = str(stream.get("codec_name", "")).lower()
            tags = stream.get("tags", {}) or {}
            disposition = stream.get("disposition", {}) or {}
            subs.append(
                SubtitleStreamInfo(
                    index=int(stream.get("index", 0)),
                    codec=codec,
                    language=str(tags.get("language", "und")),
                    forced=bool(disposition.get("forced", 0)),
                    is_text=codec in TEXT_SUB_CODECS,
                )
            )

    return MediaProbe(fps=fps, subtitle_streams=subs)
