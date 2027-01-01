from __future__ import annotations

import os
import sys
from pathlib import Path


def data_dir() -> Path:
    configured = os.environ.get("HIGHNET_DATA_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "HighNet"
    base = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))).expanduser()
    return base / "highnet"


def config_dir() -> Path:
    configured = os.environ.get("XDG_CONFIG_HOME")
    if not configured and sys.platform == "darwin":
        return data_dir() / "config"
    base = Path(configured).expanduser() if configured else Path.home() / ".config"
    return base / "highnet"


def qcow2_path() -> Path:
    configured = os.environ.get("HIGHNET_QCOW2_PATH")
    return Path(configured).expanduser().resolve() if configured else data_dir() / "compute.qcow2"


def ensure_directories() -> None:
    data_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
    config_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
