from __future__ import annotations

import inspect
from pathlib import Path

from babelfish import Language
from subliminal import download_best_subtitles, region, save_subtitles, scan_video

from sublatch.config import AppConfig, get_cache_dir
from sublatch.subdl import fetch_subdl_subtitle


def _ensure_cache_configured() -> None:
    if not region.is_configured:
        cache_file = get_cache_dir() / "subliminal.dbm"
        region.configure("dogpile.cache.dbm", arguments={"filename": str(cache_file)})


def _parse_languages(codes: list[str]) -> list[tuple[str, Language]]:
    parsed: list[tuple[str, Language]] = []
    for code in codes:
        cleaned = code.strip()
        if cleaned:
            parsed.append((cleaned, Language.fromietf(cleaned)))
    if not parsed:
        raise ValueError("At least one valid IETF language code (e.g. 'en', 'ar') is required.")
    return parsed


def _matching_srts(video_path: Path) -> list[Path]:
    """Find sidecar .srt files without using glob (safe for filenames with [brackets])."""
    prefix = video_path.stem
    return sorted(
        p for p in video_path.parent.iterdir()
        if p.is_file() and p.suffix.lower() == ".srt" and p.name.startswith(prefix)
    )


def _build_subliminal_kwargs(
    config: AppConfig,
    subliminal_providers: list[str],
) -> dict[str, object]:
    params = inspect.signature(download_best_subtitles).parameters
    kwargs: dict[str, object] = {}
    if "hearing_impaired" in params:
        kwargs["hearing_impaired"] = config.hearing_impaired
    if subliminal_providers:
        kwargs["providers"] = subliminal_providers
    provider_configs = config.provider_configs()
    if provider_configs:
        kwargs["provider_configs"] = provider_configs
    return kwargs


def fetch_subtitles(
    video_path: Path,
    languages: list[str],
    config: AppConfig,
    title_override: str | None = None,
    force: bool = False,
) -> list[Path]:
    """Download best subtitles beside video_path and return the saved file paths."""
    _ensure_cache_configured()
    parsed_langs = _parse_languages(languages)
    lang_set = {lang for _, lang in parsed_langs}

    video = scan_video(str(video_path))
    if force:
        video.subtitle_languages.clear()

    if title_override:
        if hasattr(video, "title"):
            video.title = title_override
        if hasattr(video, "series"):
            video.series = title_override

    subliminal_providers = [p for p in config.providers if p.lower() != "subdl"]
    run_subliminal = (not config.providers) or bool(subliminal_providers)
    allow_subdl = (not config.providers) or any(p.lower() == "subdl" for p in config.providers)

    saved_paths: list[Path] = []
    satisfied_langs: set[Language] = set(video.subtitle_languages)

    if run_subliminal:
        kwargs = _build_subliminal_kwargs(config, subliminal_providers)

        before_mtimes = {p: p.stat().st_mtime_ns for p in _matching_srts(video_path)}

        best = download_best_subtitles({video}, lang_set, **kwargs)
        subs = best.get(video, [])
        if subs:
            save_subtitles(video, subs, encoding="utf-8")
            for sub in subs:
                if getattr(sub, "language", None):
                    satisfied_langs.add(sub.language)

            for p in _matching_srts(video_path):
                prev = before_mtimes.get(p)
                if prev is None or p.stat().st_mtime_ns != prev:
                    saved_paths.append(p)

    subdl_key = config.resolved_subdl_api_key()
    if allow_subdl and subdl_key:
        title = (
            title_override
            or getattr(video, "series", None)
            or getattr(video, "title", None)
        )
        year = getattr(video, "year", None)
        season = getattr(video, "season", None)
        episode = getattr(video, "episode", None)

        for raw_code, lang_obj in parsed_langs:
            if lang_obj in satisfied_langs:
                continue
            subdl_path = fetch_subdl_subtitle(
                video_path=video_path,
                lang_code=raw_code,
                api_key=subdl_key,
                title=title,
                year=year,
                season=season,
                episode=episode,
                hearing_impaired=config.hearing_impaired,
            )
            if subdl_path is not None and subdl_path not in saved_paths:
                saved_paths.append(subdl_path)

    return saved_paths
