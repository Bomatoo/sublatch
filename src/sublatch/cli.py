from __future__ import annotations

from pathlib import Path
import sys
from typing import Optional

from rich.console import Console
from rich.table import Table
import typer

from sublatch import __version__
from sublatch.config import load_config, write_default_config
from sublatch.doctor import run_doctor
from sublatch.installers import (
    install_mpv_plugin,
    install_windows_context_menu,
    uninstall_windows_context_menu,
)
from sublatch.pipeline import collect_videos, find_existing_subtitles, process_video

app = typer.Typer(
    name="sublatch",
    help="Fetch, auto-sync, and load clean UTF-8 subtitles for mpv and local media.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()

SUBCOMMANDS = {
    "sync",
    "doctor",
    "config-init",
    "install-mpv",
    "install-context-menu",
    "uninstall-context-menu",
}
ROOT_FLAGS = {"-h", "--help", "--version"}


@app.callback(invoke_without_command=True)
def root_callback(
    version: bool = typer.Option(False, "--version", help="Show version and exit."),
) -> None:
    if version:
        console.print(f"sublatch {__version__}")
        raise typer.Exit()


@app.command()
def sync(
    target: Path = typer.Argument(..., exists=True, help="Video file or folder to process."),
    lang: Optional[str] = typer.Option(
        None, "-l", "--lang", help="Comma-separated IETF language codes (e.g. en,ar)."
    ),
    title: Optional[str] = typer.Option(
        None, "--title", help="Override movie/series title for provider search."
    ),
    sync_only: Optional[Path] = typer.Option(
        None, "--sync-only", exists=True, help="Sync an existing .srt without downloading."
    ),
    resync: bool = typer.Option(
        False, "--resync", help="Re-sync existing sidecar .srt files without re-downloading."
    ),
    force: bool = typer.Option(
        False, "-f", "--force", help="Re-download even if matching subtitles exist."
    ),
    keep_backup: Optional[bool] = typer.Option(
        None, "--keep-backup/--no-backup", help="Keep original .srt as .bak."
    ),
    piecewise: Optional[bool] = typer.Option(
        None, "--piecewise", help="Enable piecewise alignment for mismatched cuts."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Preview videos to process without downloading or modifying files."
    ),
    mpv_output: bool = typer.Option(False, "--mpv-output", hidden=True),
) -> None:
    """Fetch best subtitles and auto-sync them to the video."""
    config = load_config()
    languages = [x.strip() for x in lang.split(",") if x.strip()] if lang else config.languages
    videos = collect_videos(target)

    if not videos:
        console.print(f"[yellow]No video files found in {target}[/yellow]")
        raise typer.Exit(code=1)

    if sync_only and len(videos) > 1:
        console.print("[red]--sync-only requires a single video file, not a directory.[/red]")
        raise typer.Exit(code=2)

    if dry_run:
        table = Table(title=f"sublatch dry-run ({', '.join(languages)})")
        table.add_column("Video", style="cyan")
        table.add_column("Planned Action")
        for video in videos:
            existing = find_existing_subtitles(video, languages)
            if sync_only:
                action = f"Sync {sync_only.name}"
            elif resync:
                action = (
                    f"Re-sync {', '.join(p.name for p in existing)}"
                    if existing
                    else "Skip (no sidecar .srt found)"
                )
            elif existing and not force:
                action = "Skip (subtitle exists)"
            else:
                action = f"Fetch ({', '.join(languages)}) + Sync"
            table.add_row(video.name, action)
        console.print(table)
        return

    had_error = False
    synced_count = 0
    skipped_count = 0
    failed_count = 0

    for video in videos:
        if not mpv_output:
            console.print(f"\n[bold cyan]> {video.name}[/bold cyan]")

        ctx = (
            console.status("Processing subtitles...", spinner="dots")
            if not mpv_output
            else _null_ctx()
        )
        with ctx:
            res = process_video(
                video,
                languages=languages,
                config=config,
                title_override=title,
                sync_only_srt=sync_only,
                resync=resync,
                force=force,
                keep_backup=keep_backup,
                piecewise=piecewise,
            )

        if res.skipped_reason:
            skipped_count += 1
            if mpv_output:
                print(f"SUBLATCH_MSG:{res.skipped_reason}")
            else:
                console.print(f"  [yellow]Skipped:[/yellow] {res.skipped_reason}")
            continue

        for sr in res.synced:
            if sr.success:
                synced_count += 1
                if mpv_output:
                    print(f"SUBLATCH_SRT:{sr.srt_path}")
                else:
                    off = f"{sr.offset_seconds:+.3f}s" if sr.offset_seconds is not None else "n/a"
                    scl = f"{sr.scale_factor:.4f}x" if sr.scale_factor is not None else "n/a"
                    scr = f"{sr.score:.0f}" if sr.score is not None else "n/a"
                    console.print(
                        f"  [green][OK] Synced[/green] {sr.srt_path.name} "
                        f"[dim](offset {off}, scale {scl}, score {scr}, vad={sr.vad_used})[/dim]"
                    )
                    if sr.backup_path:
                        console.print(f"    [dim]Backup kept: {sr.backup_path.name}[/dim]")
            else:
                had_error = True
                failed_count += 1
                if mpv_output:
                    print(sr.error or "sync failed", file=sys.stderr)
                else:
                    console.print(f"  [red][FAIL][/red] {sr.srt_path.name}: {sr.error}")

    if len(videos) > 1 and not mpv_output:
        console.print(
            f"\n[bold]Batch summary:[/bold] "
            f"[green]{synced_count} synced[/green], "
            f"[yellow]{skipped_count} skipped[/yellow], "
            f"[red]{failed_count} failed[/red]"
        )

    if had_error:
        raise typer.Exit(code=1)


@app.command()
def doctor() -> None:
    """Check ffmpeg, ffprobe, PATH, config, and mpv integration."""
    ok = run_doctor(console)
    if not ok:
        raise typer.Exit(code=1)


@app.command("config-init")
def config_init(
    force: bool = typer.Option(False, "--force", help="Overwrite existing config.toml."),
) -> None:
    """Create a starter config.toml."""
    path = write_default_config(overwrite=force)
    console.print(f"[green]Config ready:[/green] {path}")


@app.command("install-mpv")
def install_mpv(
    mpv_dir: Optional[Path] = typer.Option(
        None, "--mpv-dir", help="Custom mpv config directory (for portable builds)."
    ),
    lang: str = typer.Option("en", "-l", "--lang", help="Default language(s) for mpv hotkey."),
    keybind: str = typer.Option(
        "Alt+s", "--keybind", help="mpv fetch+sync keybind (default: Alt+s)."
    ),
    resync_keybind: str = typer.Option(
        "Alt+r", "--resync-keybind", help="mpv re-sync active sub keybind (default: Alt+r)."
    ),
) -> None:
    """Install the async sublatch.lua plugin into mpv."""
    lua_path, conf_path = install_mpv_plugin(
        mpv_dir=mpv_dir,
        languages=lang,
        keybind=keybind,
        resync_keybind=resync_keybind,
    )
    console.print(f"[green]Installed mpv plugin:[/green] {lua_path}")
    console.print(f"[green]Wrote mpv config:[/green]   {conf_path}")
    console.print(
        f"Hotkeys in mpv: [bold]{keybind}[/bold] (fetch & sync), "
        f"[bold]{resync_keybind}[/bold] (re-sync active sub)."
    )


@app.command("install-context-menu")
def install_context_menu() -> None:
    """Add 'Fetch & Sync Subtitles' to the Windows Explorer right-click menu (no admin needed)."""
    keys = install_windows_context_menu()
    console.print(f"[green]Registered {len(keys)} Windows Explorer menu entries.[/green]")


@app.command("uninstall-context-menu")
def uninstall_context_menu() -> None:
    """Remove the Windows Explorer right-click menu entry."""
    count = uninstall_windows_context_menu()
    console.print(f"[green]Removed {count} registry entries.[/green]")


class _null_ctx:
    def __enter__(self):
        return None

    def __exit__(self, *args):
        return False


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) > 1 and sys.argv[1] not in SUBCOMMANDS and sys.argv[1] not in ROOT_FLAGS:
        sys.argv.insert(1, "sync")
    app()
