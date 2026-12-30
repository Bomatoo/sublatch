from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import sys

from platformdirs import user_cache_path, user_config_path
import tomli_w

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


@dataclass
class AppConfig:
    languages: list[str] = field(default_factory=lambda: ["en"])
    hearing_impaired: bool = False
    keep_backup: bool = False
    min_sync_score: float = 0.0
    piecewise: bool = False
    providers: list[str] = field(default_factory=list)
    opensubtitlescom_username: str = ""
    opensubtitlescom_password: str = ""
    subdl_api_key: str = ""

    def provider_configs(self) -> dict[str, dict[str, str]]:
        configs: dict[str, dict[str, str]] = {}
        if self.opensubtitlescom_username and self.opensubtitlescom_password:
            configs["opensubtitlescom"] = {
                "username": self.opensubtitlescom_username,
                "password": self.opensubtitlescom_password,
            }
        return configs

    def resolved_subdl_api_key(self) -> str:
        return self.subdl_api_key.strip() or os.environ.get("SUBDL_API_KEY", "").strip()


def get_config_path() -> Path:
    return user_config_path("sublatch", appauthor=False) / "config.toml"


def get_cache_dir() -> Path:
    cache_dir = user_cache_path("sublatch", appauthor=False)
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


def load_config(path: Path | None = None) -> AppConfig:
    cfg_path = path or get_config_path()
    if not cfg_path.exists():
        return AppConfig()

    with cfg_path.open("rb") as f:
        raw = tomllib.load(f)

    general = raw.get("general", {})
    sync = raw.get("sync", {})
    providers = raw.get("providers", {})
    oscom = providers.get("opensubtitlescom", {})
    subdl = providers.get("subdl", {})

    return AppConfig(
        languages=list(general.get("languages", ["en"])),
        hearing_impaired=bool(general.get("hearing_impaired", False)),
        keep_backup=bool(sync.get("keep_backup", False)),
        min_sync_score=float(sync.get("min_sync_score", 0.0)),
        piecewise=bool(sync.get("piecewise", False)),
        providers=list(providers.get("enabled", [])),
        opensubtitlescom_username=str(oscom.get("username", "")),
        opensubtitlescom_password=str(oscom.get("password", "")),
        subdl_api_key=str(subdl.get("api_key", "")),
    )


def write_default_config(overwrite: bool = False, path: Path | None = None) -> Path:
    cfg_path = path or get_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    if cfg_path.exists() and not overwrite:
        return cfg_path

    data = {
        "general": {
            "languages": ["en"],
            "hearing_impaired": False,
        },
        "sync": {
            "keep_backup": False,
            "min_sync_score": 0.0,
            "piecewise": False,
        },
        "providers": {
            "enabled": [],
            "opensubtitlescom": {
                "username": "",
                "password": "",
            },
            "subdl": {
                "api_key": "",
            },
        },
    }
    with cfg_path.open("wb") as f:
        tomli_w.dump(data, f)
    return cfg_path
