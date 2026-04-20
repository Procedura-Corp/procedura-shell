from __future__ import annotations

import json
import sys
import time
from typing import Any


class BridgeRenderer:
    def __init__(self, *, pretty: bool = True) -> None:
        self.pretty = pretty

    def _emit(self, payload: dict[str, Any]) -> None:
        payload.setdefault("ts", time.time())
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def ready(self, *, pid: int, version: str) -> None:
        self._emit({
            "type": "ready",
            "pid": pid,
            "version": version,
        })

    def append_text(self, text: str, *, level: str = "plain") -> None:
        self._emit({
            "type": "append_text",
            "level": level,
            "text": text,
        })

    def append_block(
        self,
        *,
        title: str,
        text: str,
        level: str = "plain",
        block_kind: str = "text",
    ) -> None:
        self._emit({
            "type": "append_block",
            "title": title,
            "text": text,
            "level": level,
            "block_kind": block_kind,
        })

    def connection_event(self, event: str, message: str = "") -> None:
        self._emit({
            "type": "connection_event",
            "event": event,
            "message": message,
        })

    def session_state(self, payload: dict[str, Any]) -> None:
        out = dict(payload)
        out["type"] = "session_state"
        self._emit(out)

    def sidecar_error(self, message: str, *, fatal: bool = False) -> None:
        self._emit({
            "type": "sidecar_error",
            "message": message,
            "fatal": fatal,
        })

    def command_result(
        self,
        *,
        msg_id: str,
        command: str,
        status: str,
        result: Any | None = None,
        message: str = "",
    ) -> None:
        payload: dict[str, Any] = {
            "type": "command_result",
            "id": msg_id,
            "command": command,
            "status": status,
            "message": message,
        }

        if isinstance(result, dict):
            payload["result"] = result
        elif result is not None:
            payload["payload"] = {"value": result}

        self._emit(payload)

    def format_json(self, obj: Any) -> str:
        if self.pretty:
            return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)
        return json.dumps(obj, ensure_ascii=False, sort_keys=True)

    def status(self, text: str) -> None:
        self.append_text(f"[{time.strftime('%H:%M:%S')}] {text}", level="info")

    def hello(self, agent: str, auth: str) -> None:
        self.status(f"hello agent={agent} auth={auth}")

    def story_text(self, text: str, level: str | None = None) -> None:
        self.append_text(f"[story:text] {text}", level=level or "story")

    def log_line(self, level: str, caller: str, message: str) -> None:
        self.append_text(f"[{level.lower()}] {caller}: {message}", level=level.lower())

    def running(self, prefix: str, progress: str) -> None:
        self.append_text(f"{prefix} {progress}", level="running")

    def started(self, prefix: str, job_id: Any, cmd: Any) -> None:
        self.append_text(f"{prefix} job_id={job_id} cmd={cmd}", level="running")

    def finished(self, prefix: str, msg_id: str, cmd: str, result: Any) -> None:
        header = f"{prefix} id={msg_id} cmd={cmd}"
        body = self.format_json(result)
        self.append_block(title=header, text=body, level="finished", block_kind="json")

    def errored(self, prefix: str, msg_id: str, error_msg: str, result: Any | None = None) -> None:
        header = f"{prefix} id={msg_id} {error_msg}"
        if result is None:
            self.append_text(header, level="error")
            return
        body = self.format_json(result)
        self.append_block(title=header, text=body, level="error", block_kind="json")
