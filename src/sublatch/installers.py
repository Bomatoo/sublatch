from __future__ import annotations

from importlib import resources
import os
from pathlib import Path
import shutil
import sys

CONTEXT_EXTENSIONS = [".mkv", ".mp4", ".avi", ".mov"]
MENU_KEY_NAME = "SublatchFetchSync"
MENU_LABEL = "Fetch && Sync Subtitles (sublatch)"


def default_mpv_config_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", str(Path.home()))) / "mpv"
    return Path.home() / ".config" / "mpv"


def resolve_sublatch_command() -> str:
    candidate_name = "sublatch.exe" if sys.platform == "win32" else "sublatch"
    candidate = Path(sys.executable).parent / candidate_name
    if candidate.exists():
        return str(candidate)
    exe = shutil.which("sublatch")
    if exe:
        return exe
    return "sublatch"


def install_mpv_plugin(
    mpv_dir: Path | None = None,
    languages: str = "en",
    keybind: str = "Alt+s",
    resync_keybind: str = "Alt+r",
) -> tuple[Path, Path]:
    base = mpv_dir or default_mpv_config_dir()
    scripts_dir = base / "scripts"
    opts_dir = base / "script-opts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    opts_dir.mkdir(parents=True, exist_ok=True)

    lua_dest = scripts_dir / "sublatch.lua"
    lua_src = resources.files("sublatch.data").joinpath("sublatch.lua").read_text(encoding="utf-8")
    lua_dest.write_text(lua_src, encoding="utf-8")

    binary_path = resolve_sublatch_command().replace("\\", "/")
    conf_dest = opts_dir / "sublatch.conf"
    conf_dest.write_text(
        f"binary={binary_path}\n"
        f"languages={languages}\n"
        f"keybind={keybind}\n"
        f"resync_keybind={resync_keybind}\n",
        encoding="utf-8",
    )
    return lua_dest, conf_dest


def install_windows_context_menu() -> list[str]:
    if sys.platform != "win32":
        raise RuntimeError("Windows Explorer context menu is only supported on Windows.")

    import winreg

    exe = resolve_sublatch_command()
    command = f'cmd.exe /c ""{exe}" sync "%1" & pause"'
    registered: list[str] = []

    targets = [
        rf"Software\Classes\SystemFileAssociations\{ext}\shell\{MENU_KEY_NAME}"
        for ext in CONTEXT_EXTENSIONS
    ]
    targets.append(rf"Software\Classes\Directory\shell\{MENU_KEY_NAME}")

    for key_path in targets:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, MENU_LABEL)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{key_path}\command") as cmd_key:
            winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, command)
        registered.append(key_path)

    return registered


def uninstall_windows_context_menu() -> int:
    if sys.platform != "win32":
        raise RuntimeError("Windows Explorer context menu is only supported on Windows.")

    import winreg

    targets = [
        rf"Software\Classes\SystemFileAssociations\{ext}\shell\{MENU_KEY_NAME}"
        for ext in CONTEXT_EXTENSIONS
    ]
    targets.append(rf"Software\Classes\Directory\shell\{MENU_KEY_NAME}")

    removed = 0
    for key_path in targets:
        for sub in (rf"{key_path}\command", key_path):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
                removed += 1
            except FileNotFoundError:
                pass
    return removed
