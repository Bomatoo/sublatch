from __future__ import annotations

import shutil
import sys

from rich.console import Console
from rich.table import Table

from sublatch.config import get_config_path, load_config
from sublatch.installers import default_mpv_config_dir, resolve_sublatch_command


def run_doctor(console: Console) -> bool:
    table = Table(title="sublatch doctor")
    table.add_column("Check", style="bold")
    table.add_column("Status")
    table.add_column("Details")

    all_ok = True

    def add(name: str, ok: bool, detail: str, required: bool = True) -> None:
        nonlocal all_ok
        if ok:
            status = "[green]OK[/green]"
        elif required:
            status = "[red]MISSING[/red]"
            all_ok = False
        else:
            status = "[yellow]INFO[/yellow]"
        table.add_row(name, status, detail)

    add("Python", sys.version_info >= (3, 10), sys.version.split()[0])

    for binary, required in [("ffmpeg", True), ("ffprobe", True), ("mpv", False)]:
        found = shutil.which(binary)
        add(binary, found is not None, found or "Not found on PATH", required=required)

    on_path = shutil.which("sublatch")
    resolved = resolve_sublatch_command()
    if on_path:
        add("sublatch", True, on_path, required=False)
    else:
        add("sublatch", False, f"Not on PATH (active env: {resolved})", required=False)

    cfg_path = get_config_path()
    cfg = load_config(cfg_path)
    configured: list[str] = []
    if cfg.provider_configs():
        configured.append("OpenSubtitles.com")
    if cfg.subdl_api_key.strip():
        configured.append("SubDL")
    elif cfg.resolved_subdl_api_key():
        configured.append("SubDL via env")
    creds_note = f"{' + '.join(configured)} configured" if configured else "no credentials set"
    add(
        "Config file",
        cfg_path.exists(),
        f"{cfg_path} ({creds_note})" if cfg_path.exists() else f"{cfg_path} (run config-init)",
        required=False,
    )

    mpv_base = default_mpv_config_dir()
    lua_path = mpv_base / "scripts" / "sublatch.lua"
    add("mpv plugin", lua_path.exists(), str(lua_path), required=False)

    console.print(table)
    return all_ok
