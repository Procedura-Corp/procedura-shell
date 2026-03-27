from __future__ import annotations

import json
import time
import urllib.parse
from typing import Any


def now_ts() -> str:
    return time.strftime("%H:%M:%S")


def short_json(obj: Any) -> str:
    try:
        return json.dumps(obj, ensure_ascii=False, sort_keys=True)
    except Exception:
        return repr(obj)


def pretty_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)


def parse_ctl_url(source: str) -> str:
    source = source.strip()
    if source.startswith(("ws://", "wss://")):
        return source

    parsed = urllib.parse.urlparse(source)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"Not a URL: {source}")

    qs = urllib.parse.parse_qs(parsed.query)
    ctl = (qs.get("ctl") or [None])[0]
    if ctl:
        return ctl

    if parsed.scheme in {"http", "https"}:
        ws_scheme = "wss" if parsed.scheme == "https" else "ws"
        path = parsed.path.rstrip("/") or "/"
        return urllib.parse.urlunparse((ws_scheme, parsed.netloc, path, "", "", ""))

    raise ValueError("Could not derive ctl URL from input")


def parse_lattice_url(ctl_url: str) -> str:
    parsed = urllib.parse.urlparse(ctl_url)
    path = parsed.path.rstrip("/") + "/ws"
    return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, path, "", "", ""))
