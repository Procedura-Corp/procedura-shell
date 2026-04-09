from __future__ import annotations

import sys
from typing import Any

from .colors import level_code, paint, paint_lines
from .util import pretty_json, short_json


class Renderer:
    def __init__(self, *, pretty: bool = True) -> None:
        self.pretty = pretty

    def emit(self, text: str = "", *, color_name: str | None = None, color_code: str | None = None) -> None:
        code = color_code or level_code(color_name)
        print(paint_lines(text, code), flush=True)

    def emit_json(self, obj: Any, *, color_name: str | None = None, color_code: str | None = None) -> None:
        text = pretty_json(obj) if self.pretty else short_json(obj)
        self.emit(text, color_name=color_name, color_code=color_code)

    def status(self, text: str) -> None:
        self.emit(f"[{__import__('time').strftime('%H:%M:%S')}] {text}", color_name="info")

    def welcome(self) -> None:
        self.emit(
            "\n".join([
                "Procedura Shell",
                "",
                "Connect with either:",
                "  procedura_shell 'https://.../sn/?slug=...&ctl=wss%3A%2F%2Fhost%3A33000%2F'",
                "  procedura_shell wss://host:33000/",
                "",
                "Important: quote browser URLs that contain &ctl=... so Bash does not split them.",
                "",
                "Usage:",
                "  - Type an agent command and press Enter to send it as mode=sync.",
                "  - Use :async <cmd ...> to run a command in async mode.",
                "  - Use :status to inspect ctl/auth/anchor state.",
                "  - Use :auth to inspect token/session state.",
                "  - Use :logout to clear the saved token and reconnect as guest.",
                "  - Use :help for local commands.",
                "  - Use :quit, quit, exit, Ctrl+C, or Ctrl+D to leave.",
            ]),
            color_name="info",
        )

    def help(self) -> None:
        self.emit(
            "\n".join([
                "Local commands:",
                "  :help                 show this help",
                "  :quit                 exit",
                "  :auth                 show auth/token state",
                "  :save-token TOKEN     save token locally",
                "  :clear-token          remove saved token and reconnect guest",
                "  :logout               alias for :clear-token",
                "  :hello                send __hello",
                "  :keepalive            send __keepalive",
                "  :status               show session status",
                "  :async <cmd ...>      send command as mode=async",
                "  :sync <cmd ...>       send command as mode=sync",
                "  :raw <json>           send raw frame",
                "  :anchor               show last known anchor",
            ]),
            color_name="plain",
        )

    def hello(self, agent: str, auth: str) -> None:
        self.status(f"hello agent={agent} auth={auth}")

    def story_text(self, text: str, level: str | None = None) -> None:
        code = level_code(level or "story")
        self.emit(f"[story:text] {text}", color_code=code)

    def log_line(self, level: str, caller: str, message: str) -> None:
        self.emit(f"[{level.lower()}] {caller}: {message}", color_name=level.lower())

    def running(self, prefix: str, progress: str) -> None:
        self.emit(f"{prefix} {progress}", color_name="running")

    def started(self, prefix: str, job_id: Any, cmd: Any) -> None:
        self.emit(f"{prefix} job_id={job_id} cmd={cmd}", color_name="running")

    def finished(self, prefix: str, msg_id: str, cmd: str, result: Any) -> None:
        header = f"{prefix} id={msg_id} cmd={cmd}"
        body = pretty_json(result) if self.pretty else short_json(result)
        self.emit(header + "\n" + body, color_name="finished")

    def errored(self, prefix: str, msg_id: str, error_msg: str, result: Any | None = None) -> None:
        parts = [f"{prefix} id={msg_id} {error_msg}"]
        if result is not None:
            parts.append(pretty_json(result) if self.pretty else short_json(result))
        self.emit("\n".join(parts), color_name="error")

