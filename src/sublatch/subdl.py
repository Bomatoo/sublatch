from __future__ import annotations

import io
import json
from pathlib import Path
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import zipfile

from babelfish import Language
import pysubs2

SUBDL_API_URL = "https://api.subdl.com/api/v1/subtitles"
SUBDL_DL_BASE = "https://dl.subdl.com"
USER_AGENT = "sublatch/0.2.0 (+https://github.com/Bomatoo/sublatch)"

_SUBDL_LANG_OVERRIDES = {
    "pt-br": "BR_PT",
    "zh-cn": "ZH",
    "zh-tw": "ZH_BG",
    "zh": "ZH",
}
_EXT_PRIORITY = {".srt": 3, ".ass": 2, ".ssa": 2, ".vtt": 1}


def to_subdl_language(code: str) -> str:
    cleaned = code.strip().lower().replace("_", "-")
    if cleaned in _SUBDL_LANG_OVERRIDES:
        return _SUBDL_LANG_OVERRIDES[cleaned]
    try:
        lang = Language.fromietf(cleaned)
        if getattr(lang, "alpha2", None):
            return str(lang.alpha2).upper()
    except Exception:
        pass
    return cleaned.split("-")[0].upper()


def _tokenize(text: str) -> set[str]:
    return {tok for tok in re.findall(r"[a-z0-9]+", text.lower()) if len(tok) >= 2}


def _episode_patterns(season: int | None, episode: int | None) -> list[re.Pattern[str]]:
    if season is None or episode is None:
        return []
    return [
        re.compile(rf"s0*{season}e0*{episode}\b", re.IGNORECASE),
        re.compile(rf"\b0*{season}x0*{episode}\b", re.IGNORECASE),
    ]


def rank_subdl_candidates(
    candidates: list[dict[str, Any]],
    video_stem: str,
    hearing_impaired: bool = False,
    season: int | None = None,
    episode: int | None = None,
) -> list[dict[str, Any]]:
    video_tokens = _tokenize(video_stem)
    group = video_stem.rsplit("-", 1)[-1].lower() if "-" in video_stem else ""

    scored: list[tuple[int, dict[str, Any]]] = []
    for item in candidates:
        url = item.get("url") or item.get("download_url")
        if not url:
            continue

        item_season = item.get("season")
        item_episode = item.get("episode")
        if season is not None and item_season not in (None, "", 0, season):
            continue
        if episode is not None and item_episode not in (None, "", 0, episode):
            continue

        cand_text = f"{item.get('release_name', '')} {item.get('name', '')}"
        cand_tokens = _tokenize(cand_text)
        score = len(video_tokens & cand_tokens) * 10

        if group and len(group) >= 2 and group in cand_text.lower():
            score += 5

        is_hi = bool(item.get("hi", False))
        if is_hi and not hearing_impaired:
            score -= 100
        elif is_hi and hearing_impaired:
            score += 5

        scored.append((score, item))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored]


def _decode_text(raw: bytes, lang_code: str) -> str:
    low = lang_code.lower()
    if low.startswith(("ar", "fa", "ur")):
        encodings = ("utf-8-sig", "utf-8", "cp1256", "cp1252", "latin-1")
    elif low.startswith("ja"):
        encodings = ("utf-8-sig", "utf-8", "shift_jis", "cp932", "latin-1")
    else:
        encodings = ("utf-8-sig", "utf-8", "cp1252", "latin-1")

    for enc in encodings:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def extract_subtitle_to_srt(
    payload: bytes,
    video_stem: str,
    lang_code: str,
    season: int | None = None,
    episode: int | None = None,
) -> str | None:
    raw_bytes: bytes | None = None
    ext = ".srt"

    buf = io.BytesIO(payload)
    if zipfile.is_zipfile(buf):
        buf.seek(0)
        video_tokens = _tokenize(video_stem)
        ep_pats = _episode_patterns(season, episode)
        best_score = -10**9
        best_member: str | None = None

        with zipfile.ZipFile(buf) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                member = info.filename
                low = member.lower()
                if "__macosx" in low or Path(member).name.startswith("._"):
                    continue
                suffix = Path(member).suffix.lower()
                if suffix not in _EXT_PRIORITY:
                    continue

                score = _EXT_PRIORITY[suffix] * 10
                score += len(video_tokens & _tokenize(Path(member).stem)) * 5
                if ep_pats and any(p.search(member) for p in ep_pats):
                    score += 50

                if score > best_score:
                    best_score = score
                    best_member = member
                    ext = suffix

            if best_member is None:
                return None
            raw_bytes = zf.read(best_member)
    else:
        raw_bytes = payload

    if not raw_bytes:
        return None

    decoded = _decode_text(raw_bytes, lang_code).lstrip("\ufeff")
    if ext == ".srt" and "-->" in decoded:
        return decoded

    try:
        subs = pysubs2.SSAFile.from_string(decoded)
        return subs.to_string("srt")
    except Exception:
        return decoded if "-->" in decoded else None


def _http_get(url: str, timeout: float = 20.0) -> bytes:
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, */*"})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_subdl_subtitle(
    video_path: Path,
    lang_code: str,
    api_key: str,
    title: str | None = None,
    year: int | None = None,
    season: int | None = None,
    episode: int | None = None,
    hearing_impaired: bool = False,
) -> Path | None:
    if not api_key:
        return None

    subdl_lang = to_subdl_language(lang_code)
    media_type = "tv" if season is not None else "movie"

    queries: list[dict[str, Any]] = []
    if title:
        q: dict[str, Any] = {
            "api_key": api_key,
            "film_name": title,
            "languages": subdl_lang,
            "type": media_type,
            "subs_per_page": 20,
        }
        if year:
            q["year"] = year
        if season is not None:
            q["season_number"] = season
        if episode is not None:
            q["episode_number"] = episode
        queries.append(q)

    queries.append(
        {
            "api_key": api_key,
            "file_name": video_path.name,
            "languages": subdl_lang,
            "type": media_type,
            "subs_per_page": 20,
        }
    )

    candidates: list[dict[str, Any]] = []
    for params in queries:
        url = f"{SUBDL_API_URL}?{urlencode(params)}"
        try:
            body = _http_get(url)
            data = json.loads(body.decode("utf-8", errors="replace"))
        except (HTTPError, URLError, TimeoutError, ValueError):
            continue

        raw_subs = data.get("subtitles") or data.get("data") or []
        if isinstance(raw_subs, list) and raw_subs:
            candidates = raw_subs
            break

    ranked = rank_subdl_candidates(
        candidates,
        video_stem=video_path.stem,
        hearing_impaired=hearing_impaired,
        season=season,
        episode=episode,
    )

    for cand in ranked[:5]:
        raw_url = str(cand.get("url") or cand.get("download_url") or "")
        if not raw_url:
            continue
        dl_url = raw_url if raw_url.startswith("http") else f"{SUBDL_DL_BASE}{raw_url}"
        try:
            payload = _http_get(dl_url, timeout=30.0)
        except (HTTPError, URLError, TimeoutError):
            continue

        srt_text = extract_subtitle_to_srt(
            payload,
            video_stem=video_path.stem,
            lang_code=lang_code,
            season=season,
            episode=episode,
        )
        if srt_text:
            out_path = video_path.with_name(f"{video_path.stem}.{lang_code}.srt")
            out_path.write_text(srt_text, encoding="utf-8", newline="\n")
            return out_path

    return None
