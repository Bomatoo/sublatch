from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from sublatch.config import AppConfig
from sublatch.fetcher import fetch_subtitles
from sublatch.probe import MediaProbe, probe_video
from sublatch.syncer import SyncResult, sync_subtitle

VIDEO_EXTENSIONS = {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".webm"}


@dataclass
class VideoJobResult:
    video_path: Path
    probe: MediaProbe
    downloaded: list[Path] = field(default_factory=list)
    synced: list[SyncResult] = field(default_factory=list)
    skipped_reason: str | None = None


def collect_videos(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    if target.is_dir():
        return sorted(
            p for p in target.rglob("*")
            if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
        )
    raise FileNotFoundError(f"Path not found: {target}")


def find_existing_subtitles(video_path: Path, languages: list[str]) -> list[Path]:
    found: list[Path] = []
    for lang in languages:
        candidate = video_path.with_name(f"{video_path.stem}.{lang}.srt")
        if candidate.exists():
            found.append(candidate)
    if not found:
        generic = video_path.with_suffix(".srt")
        if generic.exists():
            found.append(generic)
    return found


def process_video(
    video_path: Path,
    languages: list[str],
    config: AppConfig,
    *,
    title_override: str | None = None,
    sync_only_srt: Path | None = None,
    resync: bool = False,
    force: bool = False,
    keep_backup: bool | None = None,
    piecewise: bool | None = None,
) -> VideoJobResult:
    probe = probe_video(video_path)
    result = VideoJobResult(video_path=video_path, probe=probe)

    effective_backup = config.keep_backup if keep_backup is None else keep_backup
    effective_piecewise = config.piecewise if piecewise is None else piecewise

    if sync_only_srt is not None:
        targets = [sync_only_srt]
    elif resync:
        targets = find_existing_subtitles(video_path, languages)
        if not targets:
            result.skipped_reason = "No existing sidecar .srt found to re-sync"
            return result
    else:
        expected = [
            video_path.with_name(f"{video_path.stem}.{lang}.srt")
            for lang in languages
        ]
        if not force and expected and all(p.exists() for p in expected):
            result.skipped_reason = (
                "Matching subtitle(s) already exist (use --resync or --force)"
            )
            return result

        targets = fetch_subtitles(
            video_path,
            languages=languages,
            config=config,
            title_override=title_override,
            force=force,
        )
        result.downloaded = targets

        if not targets:
            result.skipped_reason = "No subtitles found by providers (try --title override)"
            return result

    for srt in targets:
        sync_res = sync_subtitle(
            video_path=video_path,
            srt_path=srt,
            probe=probe,
            keep_backup=effective_backup,
            min_sync_score=config.min_sync_score,
            piecewise=effective_piecewise,
        )
        result.synced.append(sync_res)

    return result
