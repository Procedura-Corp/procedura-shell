from __future__ import annotations

import sys

RESET = "\x1b[0m"
CODES = {
    "debug": "90",
    "info": "94",
    "index": "95",
    "warning": "93",
    "error": "91",
    "running": "96",
    "finished": "92",
    "story": "95",
    "plain": "0",
}


def supports_color() -> bool:
    return sys.stdout.isatty()


def paint(text: str, code: str) -> str:
    if not supports_color() or not code:
        return text
    return f"\x1b[{code}m{text}{RESET}"


def paint_lines(text: str, code: str) -> str:
    if not supports_color() or not code:
        return text
    return "\n".join(paint(line, code) for line in text.splitlines())


def level_code(level: str | None) -> str:
    if not level:
        return CODES["plain"]
    return CODES.get(str(level).lower(), CODES["plain"])
