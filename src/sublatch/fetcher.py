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


def _normalize_video_metadata(
    video: object,
    video_path: Path,
    title_override: str | None = None,
) -> None:
    """Prefer filename title/year over parent collection folders (e.g. 'Series [1979-2024]')."""
    is_episode = hasattr(video, "series")
    raw_year = getattr(video, "year", None)
    year_is_list = isinstance(raw_year, list)

    fn_guess: dict[str, object] = {}
    if not is_episode:
        try:
            from guessit import guessit

            fn_guess = dict(guessit(video_path.name))
        except Exception:
            fn_guess = {}

    fn_title = str(fn_guess.get("title", "")).strip()
    fn_year_raw = fn_guess.get("year")
    fn_year = fn_year_raw if isinstance(fn_year_raw, int) else None

    if not is_episode and fn_guess.get("type") == "movie" and fn_title:
        cur_title = str(getattr(video, "title", "") or "").strip()
        differs = fn_year is not None and (cur_title != fn_title or raw_year != fn_year)
        if year_is_list or differs:
            if hasattr(video, "title"):
                video.title = fn_title
            if fn_year is not None and hasattr(video, "year"):
                video.year = fn_year

    if isinstance(getattr(video, "year", None), list) and hasattr(video, "year"):
        video.year = fn_year

    if title_override:
        if hasattr(video, "title"):
            video.title = title_override
        if hasattr(video, "series"):
            video.series = title_override


def _min_subliminal_score(video: object) -> int:
    """Require at least a title/series match so unrelated releases never win."""
    try:
        from subliminal.score import get_scores

        scores = get_scores(video)
        if hasattr(video, "series"):
            return int(scores.get("series", 0))
        return int(scores.get("title", 0))
    except Exception:
        return 0


def _build_subliminal_kwargs(
    config: AppConfig,
    subliminal_providers: list[str],
    video: object | None = None,
) -> dict[str, object]:
    params = inspect.signature(download_best_subtitles).parameters
    kwargs: dict[str, object] = {}
    if "hearing_impaired" in params:
        kwargs["hearing_impaired"] = config.hearing_impaired
    if video is not None and "min_score" in params:
        min_score = _min_subliminal_score(video)
        if min_score > 0:
            kwargs["min_score"] = min_score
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

    _normalize_video_metadata(video, video_path, title_override=title_override)

    subliminal_providers = [p for p in config.providers if p.lower() != "subdl"]
    run_subliminal = (not config.providers) or bool(subliminal_providers)
    allow_subdl = (not config.providers) or any(p.lower() == "subdl" for p in config.providers)

    saved_paths: list[Path] = []
    satisfied_langs: set[Language] = set(video.subtitle_languages)

    if run_subliminal:
        kwargs = _build_subliminal_kwargs(config, subliminal_providers, video=video)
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
        if not isinstance(year, int):
            year = None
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
