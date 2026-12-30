from __future__ import annotations

from pathlib import Path

from babelfish import Language
from subliminal import download_best_subtitles, region, save_subtitles, scan_video

from sublatch.config import AppConfig, get_cache_dir


def _ensure_cache_configured() -> None:
    if not region.is_configured:
        cache_file = get_cache_dir() / "subliminal.dbm"
        region.configure("dogpile.cache.dbm", arguments={"filename": str(cache_file)})


def _parse_languages(codes: list[str]) -> set[Language]:
    langs: set[Language] = set()
    for code in codes:
        cleaned = code.strip()
        if cleaned:
            langs.add(Language.fromietf(cleaned))
    if not langs:
        raise ValueError("At least one valid IETF language code (e.g. 'en', 'ar') is required.")
    return langs


def _matching_srts(video_path: Path) -> list[Path]:
    """Find sidecar .srt files without using glob (safe for filenames with [brackets])."""
    prefix = video_path.stem
    return sorted(
        p for p in video_path.parent.iterdir()
        if p.is_file() and p.suffix.lower() == ".srt" and p.name.startswith(prefix)
    )


def fetch_subtitles(
    video_path: Path,
    languages: list[str],
    config: AppConfig,
    title_override: str | None = None,
    force: bool = False,
) -> list[Path]:
    """Download best subtitles beside video_path and return the saved file paths."""
    _ensure_cache_configured()
    lang_set = _parse_languages(languages)

    video = scan_video(str(video_path))
    if force:
        video.subtitle_languages.clear()

    if title_override:
        if hasattr(video, "title"):
            video.title = title_override
        if hasattr(video, "series"):
            video.series = title_override

    kwargs: dict[str, object] = {
        "hearing_impaired": config.hearing_impaired,
    }
    if config.providers:
        kwargs["providers"] = config.providers
    provider_configs = config.provider_configs()
    if provider_configs:
        kwargs["provider_configs"] = provider_configs

    before_mtimes = {p: p.stat().st_mtime_ns for p in _matching_srts(video_path)}

    best = download_best_subtitles({video}, lang_set, **kwargs)
    subs = best.get(video, [])
    if not subs:
        return []

    save_subtitles(video, subs, encoding="utf-8")

    saved_paths: list[Path] = []
    for p in _matching_srts(video_path):
        prev = before_mtimes.get(p)
        if prev is None or p.stat().st_mtime_ns != prev:
            saved_paths.append(p)

    return saved_paths
