"""Where the helper keeps its settings: the Gmail address in a small JSON file under the user's config
folder, the app password only in the system keychain (via `keyring`). The password is never written to a
file."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

SERVICE = "roleferret-mail"


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "roleferret-mail"


def config_path() -> Path:
    return config_dir() / "config.json"


def load_config() -> Dict[str, Any]:
    try:
        with open(config_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(data: Dict[str, Any]) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def delete_config() -> bool:
    try:
        config_path().unlink()
    except FileNotFoundError:
        return False
    try:
        config_dir().rmdir()  # only if empty
    except OSError:
        pass
    return True


def _keyring():
    import keyring  # imported lazily so parsing and tests never touch the keychain

    return keyring


def get_password(address: str) -> Optional[str]:
    return _keyring().get_password(SERVICE, address)


def set_password(address: str, password: str) -> None:
    _keyring().set_password(SERVICE, address, password)


def delete_password(address: str) -> bool:
    kr = _keyring()
    try:
        kr.delete_password(SERVICE, address)
        return True
    except kr.errors.PasswordDeleteError:
        return False
