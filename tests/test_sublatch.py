from pathlib import Path

from typer.testing import CliRunner

from sublatch import __version__
from sublatch.cli import app
from sublatch.config import load_config, write_default_config
from sublatch.installers import install_mpv_plugin
from sublatch.pipeline import collect_videos, find_existing_subtitles
from sublatch.probe import MediaProbe, SubtitleStreamInfo, _parse_fps
from sublatch.syncer import _parse_metrics, sync_subtitle

SAMPLE_SRT = "1\n00:00:01,000 --> 00:00:03,000\nHello world\n"
runner = CliRunner()


def test_parse_fps() -> None:
    assert _parse_fps("24000/1001") == 23.976
    assert _parse_fps("24/1") == 24.0
    assert _parse_fps("0/0") is None
    assert _parse_fps(None) is None


def test_usable_text_subs_ignores_pgs_and_forced() -> None:
    bitmap_only = MediaProbe(
        fps=24.0,
        subtitle_streams=[
            SubtitleStreamInfo(
                index=2, codec="hdmv_pgs_subtitle", language="de", forced=False, is_text=False
            ),
            SubtitleStreamInfo(
                index=3, codec="subrip", language="en", forced=True, is_text=True
            ),
        ],
    )
    assert not bitmap_only.has_usable_text_subs

    usable = MediaProbe(
        fps=24.0,
        subtitle_streams=[
            SubtitleStreamInfo(
                index=2, codec="subrip", language="en", forced=False, is_text=True
            ),
        ],
    )
    assert usable.has_usable_text_subs


def test_parse_ffsubsync_metrics() -> None:
    sample = """
    INFO score: 190207.000
    INFO offset seconds: 7.680
    INFO framerate scale factor: 1.000
    """
    score, offset, scale = _parse_metrics(sample)
    assert score == 190207.0
    assert offset == 7.68
    assert scale == 1.0


def test_config_roundtrip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    write_default_config(overwrite=True, path=cfg_path)
    loaded = load_config(path=cfg_path)
    assert loaded.languages == ["en"]
    assert loaded.hearing_impaired is False


def test_collect_videos_and_existing_subs(tmp_path: Path) -> None:
    movie = tmp_path / "movie.mkv"
    movie.write_bytes(b"")
    srt = tmp_path / "movie.en.srt"
    srt.write_text(SAMPLE_SRT, encoding="utf-8")
    (tmp_path / "notes.txt").write_text("ignore", encoding="utf-8")
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "clip.mp4").write_bytes(b"")

    found = collect_videos(tmp_path)
    assert [p.name for p in found] == ["movie.mkv", "clip.mp4"]
    assert find_existing_subtitles(movie, ["en"]) == [srt]


def test_sync_missing_ffmpeg_returns_actionable_error(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("sublatch.syncer.shutil.which", lambda _: None)
    video = tmp_path / "movie.mkv"
    srt = tmp_path / "movie.en.srt"
    video.write_bytes(b"")
    srt.write_text(SAMPLE_SRT, encoding="utf-8")

    res = sync_subtitle(video, srt, MediaProbe())
    assert not res.success
    assert res.error and "ffmpeg" in res.error.lower()


def test_sync_falls_back_to_webrtc_and_strips_bom(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("sublatch.syncer.shutil.which", lambda _: "/usr/bin/ffmpeg")
    calls: list[str] = []

    def fake_run(video_path, srt_path, out_path, vad, piecewise):
        calls.append(vad)
        if vad == "subs_then_webrtc":
            return 0, (
                "INFO score: -12.0\nINFO offset seconds: 55.0\n"
                "INFO framerate scale factor: 1.0"
            )
        out_path.write_bytes(b"\xef\xbb\xbf" + SAMPLE_SRT.encode("utf-8"))
        return 0, (
            "INFO score: 95000.0\nINFO offset seconds: 2.500\n"
            "INFO framerate scale factor: 1.0"
        )

    monkeypatch.setattr("sublatch.syncer._run_ffsubsync", fake_run)

    video = tmp_path / "movie.mkv"
    srt = tmp_path / "movie.en.srt"
    video.write_bytes(b"")
    srt.write_text(SAMPLE_SRT, encoding="utf-8")

    probe = MediaProbe(
        fps=24.0,
        subtitle_streams=[
            SubtitleStreamInfo(index=2, codec="subrip", language="de", forced=False, is_text=True)
        ],
    )
    res = sync_subtitle(video, srt, probe, keep_backup=True)

    assert calls == ["subs_then_webrtc", "webrtc"]
    assert res.success
    assert res.vad_used == "webrtc"
    assert res.offset_seconds == 2.5
    assert res.backup_path and res.backup_path.exists()
    assert not srt.read_bytes().startswith(b"\xef\xbb\xbf")


def test_sync_keeps_backup_on_low_confidence_score(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("sublatch.syncer.shutil.which", lambda _: "/usr/bin/ffmpeg")

    def fake_run(video_path, srt_path, out_path, vad, piecewise):
        out_path.write_text(SAMPLE_SRT, encoding="utf-8")
        return 0, "INFO score: 10.0\nINFO offset seconds: 0.5\nINFO framerate scale factor: 1.0"

    monkeypatch.setattr("sublatch.syncer._run_ffsubsync", fake_run)

    video = tmp_path / "movie.mkv"
    srt = tmp_path / "movie.en.srt"
    video.write_bytes(b"")
    srt.write_text(SAMPLE_SRT, encoding="utf-8")

    res = sync_subtitle(video, srt, MediaProbe(), keep_backup=False, min_sync_score=500.0)
    assert res.success
    assert res.backup_path and res.backup_path.exists()


def test_install_mpv_plugin_writes_clean_files(tmp_path: Path) -> None:
    lua_path, conf_path = install_mpv_plugin(mpv_dir=tmp_path, languages="en,ar")
    assert lua_path.exists()
    assert conf_path.exists()
    conf = conf_path.read_text(encoding="utf-8")
    assert "languages=en,ar" in conf
    assert "keybind=Alt+s" in conf
    assert "resync_keybind=Alt+r" in conf
    assert "\\" not in conf


def test_cli_version() -> None:
    res = runner.invoke(app, ["--version"])
    assert res.exit_code == 0
    assert __version__ in res.stdout


def test_cli_dry_run(tmp_path: Path) -> None:
    (tmp_path / "film.mkv").write_bytes(b"")
    res = runner.invoke(app, ["sync", str(tmp_path), "--dry-run"])
    assert res.exit_code == 0
    assert "film.mkv" in res.stdout
    assert "Fetch (en) + Sync" in res.stdout


def test_cli_resync_dry_run(tmp_path: Path) -> None:
    (tmp_path / "film.mkv").write_bytes(b"")
    (tmp_path / "film.en.srt").write_text(SAMPLE_SRT, encoding="utf-8")
    res = runner.invoke(app, ["sync", str(tmp_path), "--resync", "--dry-run"])
    assert res.exit_code == 0
    assert "Re-sync film.en.srt" in res.stdout


def test_config_subdl_env_fallback(tmp_path: Path, monkeypatch) -> None:
    from sublatch.config import load_config, write_default_config

    cfg_path = write_default_config(path=tmp_path / "config.toml")
    monkeypatch.setenv("SUBDL_API_KEY", "env-secret-key")
    cfg = load_config(cfg_path)
    assert cfg.subdl_api_key == ""
    assert cfg.resolved_subdl_api_key() == "env-secret-key"

    cfg.subdl_api_key = "file-secret-key"
    assert cfg.resolved_subdl_api_key() == "file-secret-key"


def test_subdl_rank_and_extract_zip() -> None:
    import io
    import zipfile
    from sublatch.subdl import extract_subtitle_to_srt, rank_subdl_candidates

    candidates = [
        {"url": "/subtitle/1.zip", "release_name": "Example.Film.2023.720p.WEBRip", "hi": True},
        {
            "url": "/subtitle/2.zip",
            "release_name": "Example.Film.2023.1080p.BluRay-DiN",
            "hi": False,
        },
        {"url": "/subtitle/3.zip", "release_name": "Other.Release.480p", "hi": False},
    ]
    ranked = rank_subdl_candidates(
        candidates,
        video_stem="Example.Film.2023.1080p.BluRay-DiN",
        hearing_impaired=False,
    )
    assert ranked[0]["url"] == "/subtitle/2.zip"
    assert ranked[-1]["url"] == "/subtitle/1.zip"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("__MACOSX/._junk.srt", "ignore")
        zf.writestr("notes.txt", "readme")
        zf.writestr(
            "Show.S01E01.srt",
            "1\n00:00:01,000 --> 00:00:02,000\nWrong ep\n",
        )
        zf.writestr(
            "Show.S01E02.1080p.srt",
            "1\n00:00:01,000 --> 00:00:02,000\nRight ep\n",
        )

    srt = extract_subtitle_to_srt(
        buf.getvalue(),
        video_stem="Show.S01E02.1080p.BluRay",
        lang_code="en",
        season=1,
        episode=2,
    )
    assert srt is not None
    assert "Right ep" in srt


def test_subdl_arabic_cp1256_decoding() -> None:
    from sublatch.subdl import extract_subtitle_to_srt

    arabic_srt = "1\n00:00:01,000 --> 00:00:03,000\n\u0645\u0631\u062d\u0628\u0627\n"
    raw = arabic_srt.encode("cp1256")
    decoded = extract_subtitle_to_srt(raw, video_stem="Film.2023", lang_code="ar")
    assert decoded is not None
    assert "\u0645\u0631\u062d\u0628\u0627" in decoded


def test_fetcher_falls_back_to_subdl_when_subliminal_misses(tmp_path: Path, monkeypatch) -> None:
    import sublatch.fetcher as fetcher
    from sublatch.config import AppConfig

    class FakeVideo:
        title = "Example Film"
        year = 2023

        def __init__(self) -> None:
            self.subtitle_languages: set[object] = set()

    video_file = tmp_path / "Example.Film.2023.mkv"
    video_file.write_bytes(b"fake")
    fake_video = FakeVideo()

    monkeypatch.setattr(fetcher, "_ensure_cache_configured", lambda: None)
    monkeypatch.setattr(fetcher, "scan_video", lambda _: fake_video)
    monkeypatch.setattr(fetcher, "download_best_subtitles", lambda videos, langs, **kw: {})

    def fake_subdl(video_path: Path, lang_code: str, api_key: str, **kw) -> Path:
        assert api_key == "test-key"
        out = video_path.with_name(f"{video_path.stem}.{lang_code}.srt")
        out.write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n", encoding="utf-8")
        return out

    monkeypatch.setattr(fetcher, "fetch_subdl_subtitle", fake_subdl)

    cfg = AppConfig(subdl_api_key="test-key")
    saved = fetcher.fetch_subtitles(video_file, ["en"], cfg)
    assert saved == [tmp_path / "Example.Film.2023.en.srt"]


def test_mpv_lua_contains_persistent_overlay() -> None:
    from importlib import resources

    lua = resources.files("sublatch.data").joinpath("sublatch.lua").read_text(encoding="utf-8")
    assert "create_osd_overlay" in lua
    assert "add_periodic_timer" in lua
    assert r"[^\r\n]+" in lua
    assert r"\\an7" in lua


def test_subliminal_kwargs_match_installed_api() -> None:
    import inspect
    from subliminal import ProviderPool, download_best_subtitles
    from sublatch.config import AppConfig
    from sublatch.fetcher import _build_subliminal_kwargs

    cfg = AppConfig(
        hearing_impaired=True,
        providers=["podnapisi", "subdl"],
        opensubtitlescom_username="u",
        opensubtitlescom_password="p",
    )
    kwargs = _build_subliminal_kwargs(cfg, ["podnapisi"])
    allowed = (
        set(inspect.signature(download_best_subtitles).parameters)
        | set(inspect.signature(ProviderPool.__init__).parameters)
    )
    assert set(kwargs).issubset(allowed)


def test_normalize_video_metadata_ignores_collection_folder() -> None:
    from subliminal import Movie
    from sublatch.fetcher import _min_subliminal_score, _normalize_video_metadata

    col_path = Path(
        "E:/Movies/Mad Max Collection [1979-2024] 1080p BluRay x265/"
        "Furiosa A Mad Max Saga [2024].mkv"
    )
    video = Movie.fromname(str(col_path))
    _normalize_video_metadata(video, col_path)
    assert video.title == "Furiosa A Mad Max Saga"
    assert video.year == 2024
    assert _min_subliminal_score(video) > 60

    generic_path = Path("E:/Movies/Inception (2010)/movie.mkv")
    generic_video = Movie.fromname(str(generic_path))
    _normalize_video_metadata(generic_video, generic_path)
    assert generic_video.title == "Inception"
    assert generic_video.year == 2010
