from __future__ import annotations

import json
import pathlib
import time
from typing import Any, Optional

APP_NAME = "procedura_shell"
CONFIG_DIR = pathlib.Path.home() / ".config" / APP_NAME
TOKEN_PATH = CONFIG_DIR / "token"
STATE_PATH = CONFIG_DIR / "state.json"
KEEPALIVE_SECS = 25.0
DEFAULT_MODE = "sync"


def load_saved_token() -> Optional[str]:
    try:
        tok = TOKEN_PATH.read_text(encoding="utf-8").strip()
        return tok or None
    except FileNotFoundError:
        return None


def save_token(token: Optional[str]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if token:
        TOKEN_PATH.write_text(token.strip() + "\n", encoding="utf-8")
    else:
        try:
            TOKEN_PATH.unlink()
        except FileNotFoundError:
            pass


def load_saved_state() -> dict[str, Any]:
    try:
        raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception:
        return {}


def save_state_snapshot(*, token: Optional[str], auth: str, agent: str, lattice_url: str, world_root: Optional[str], expires: Optional[int]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "token": token,
        "auth": auth,
        "agent": agent,
        "lattice_url": lattice_url,
        "world_root": world_root,
        "expires": expires,
        "saved_at": int(time.time()),
    }
    STATE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
