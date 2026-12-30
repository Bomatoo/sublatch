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
