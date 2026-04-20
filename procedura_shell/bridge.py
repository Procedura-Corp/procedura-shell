from __future__ import annotations

import asyncio
import os
import shlex
import signal
import sys
import time
from typing import Any, Optional

from .bridge_ipc import stdin_message_stream
from .bridge_renderer import BridgeRenderer
from .config import DEFAULT_MODE, load_saved_state, load_saved_token, save_token
from .models import AppState
from .session import ShellSession
from .util import pretty_json, short_json


class BridgeApp:
    def __init__(self) -> None:
        self.state: Optional[AppState] = None
        self.renderer = BridgeRenderer(pretty=True)
        self.transport: Optional[ShellSession] = None
        self.timeout = 10.0
        self.pretty = True
        self.initialized = False

    def emit_session_state(self) -> None:
        if self.state is None:
            return

        jobs = []
        for job_id, job in self.state.jobs.items():
            jobs.append({
                "id": job_id,
                "command": job.command,
                "mode": job.mode,
                "age_s": round(time.time() - job.sent_at, 2),
            })

        self.renderer.session_state({
            "connected": self.state.connected,
            "swapping": self.state.swapping,
            "auth": self.state.auth,
            "agent": self.state.agent,
            "anchor": self.state.anchor,
            "token_present": bool(self.state.token),
            "token_expires": self.state.token_expires,
            "ctl_url": self.state.ctl_url,
            "lattice_url": self.state.lattice_url,
            "world_root": self.state.world_root,
            "jobs": jobs,
        })

    async def handle_frame(self, raw: str) -> None:
        import json

        if self.state is None or self.transport is None:
            return

        try:
            msg = json.loads(raw)
        except Exception:
            self.renderer.append_text(str(raw), level="plain")
            return

        msg_id = str(msg.get("id") or msg.get("job_id") or "")
        result = msg.get("result") if isinstance(msg.get("result"), dict) else {}

        anchor_from_result = result.get("anchor") if isinstance(result, dict) else None
        if isinstance(anchor_from_result, list):
            self.state.anchor = anchor_from_result

        if isinstance(result, dict):
            token = result.get("session_token")
            expires = result.get("expires") if isinstance(result.get("expires"), int) else None
            if isinstance(token, str) and token.strip() and token != self.state.token:
                self.renderer.status("session token received; reconnecting authenticated ctl")
                await self.transport.upgrade_with_token(token.strip(), expires=expires)
                self.emit_session_state()
                return

            world_root = result.get("world_root")
            if isinstance(world_root, str) and world_root.strip():
                self.state.world_root = world_root.strip()

            ws_root = result.get("ws_root")
            if isinstance(ws_root, str) and ws_root.strip():
                self.state.lattice_url = ws_root.strip()
                self.transport.persist_state()

        if msg.get("type") == "hello":
            self.state.agent = str(msg.get("agent") or self.state.agent)
            self.state.auth = str(msg.get("auth") or self.state.auth).lower()
            self.state.connected = True
            self.state.swapping = False
            self.transport.hello_event.set()
            if self.state.token and self.state.auth == "guest":
                self.renderer.status("saved token rejected; clearing token")
                self.state.token = None
                self.state.token_expires = None
                save_token(None)
            self.transport.persist_state()
            self.renderer.hello(self.state.agent, self.state.auth)
            self.emit_session_state()
            return

        anchor = msg.get("anchor")
        if isinstance(anchor, list):
            self.state.anchor = anchor

        if msg.get("type") == "text" and msg.get("job_id") == "story":
            self.renderer.story_text(str(msg.get("content") or ""), level=str(msg.get("level") or "story"))
            self.emit_session_state()
            return

        if all(k in msg for k in ("level", "caller", "message")):
            self.renderer.log_line(
                str(msg.get("level") or "INFO"),
                str(msg.get("caller") or "?"),
                str(msg.get("message") or ""),
            )
            self.emit_session_state()
            return

        prefix = f"[{str(msg.get('status') or 'frame').lower()}]"
        status = str(msg.get("status") or "")

        if status in {"finished", "error"}:
            self.state.jobs.pop(msg_id, None)

        if status == "running":
            progress = msg.get("progress") or msg.get("message") or short_json(msg)
            self.renderer.running(prefix, str(progress))
            self.emit_session_state()
            return

        if status == "started":
            self.renderer.started(prefix, msg.get("job_id"), msg.get("command") or msg.get("cmd"))
            self.emit_session_state()
            return

        if status in {"finished", "ok"} and "result" in msg:
            cmd = str(msg.get("command") or msg.get("cmd") or "")
            result_obj = msg.get("result")

            self.renderer.finished(prefix, msg_id, cmd, result_obj)
            self.renderer.command_result(
                msg_id=msg_id,
                command=cmd,
                status=status,
                result=result_obj if isinstance(result_obj, dict) else None,
                message=str(msg.get("message") or ""),
            )
            self.emit_session_state()
            return

        if status == "error":
            cmd = str(msg.get("command") or msg.get("cmd") or "")
            error_msg = msg.get("message") or msg.get("error") or short_json(msg)
            result_obj = msg.get("result")

            self.renderer.errored(prefix, msg_id, str(error_msg), result_obj)
            self.renderer.command_result(
                msg_id=msg_id,
                command=cmd,
                status="error",
                result=result_obj if isinstance(result_obj, dict) else None,
                message=str(error_msg),
            )
            self.emit_session_state()
            return

        text = pretty_json(msg) if self.pretty else short_json(msg)
        self.renderer.append_block(title="[frame]", text=text, level="plain", block_kind="json")
        self.emit_session_state()

    async def initialize(self, payload: dict[str, Any]) -> None:
        ctl_url = str(payload.get("ctl_url") or "").strip()
        if not ctl_url:
            raise ValueError("init requires ctl_url")

        self.pretty = bool(payload.get("pretty", True))
        self.renderer = BridgeRenderer(pretty=self.pretty)

        token = payload.get("token")
        if not isinstance(token, str) or not token.strip():
            saved = load_saved_state()
            token = load_saved_token() or (saved.get("token") if isinstance(saved.get("token"), str) else None)

        saved = load_saved_state()
        self.state = AppState(
            ctl_url=ctl_url,
            lattice_url=str(saved.get("lattice_url") or ""),
            token=token,
            auth=str(saved.get("auth") or "guest"),
            agent=str(saved.get("agent") or "unknown"),
            token_expires=int(saved["expires"]) if isinstance(saved.get("expires"), int) else None,
            world_root=str(saved.get("world_root")) if isinstance(saved.get("world_root"), str) else None,
        )

        self.transport = ShellSession(self.state, self.handle_frame, self.renderer.status, timeout=self.timeout)
        self.renderer.ready(pid=os.getpid(), version="0.1")
        self.renderer.connection_event("connecting", f"connecting ctl={ctl_url}")

        try:
            await self.transport.connect()
        except Exception as exc:
            self.renderer.connection_event("connect_failed", f"{type(exc).__name__}: {exc}")
            raise
        self.initialized = True
        self.emit_session_state()

    async def send_command_line(self, line: str, *, force_mode: Optional[str] = None) -> None:
        if self.transport is None:
            raise RuntimeError("transport not initialized")
        parts = shlex.split(line)
        if not parts:
            return
        cmd = parts[0]
        args = parts[1:]
        mode = force_mode or DEFAULT_MODE
        await self.transport.send_payload(
            {"id": self.transport.make_id(), "cmd": cmd, "args": args, "mode": mode}
        )
        self.emit_session_state()

    async def local_command(self, line: str) -> bool:
        if self.state is None or self.transport is None:
            return False

        bare = line.strip()
        if not line.startswith(":"):
            return False

        parts = shlex.split(line)
        cmd = parts[0][1:]
        args = parts[1:]

        if cmd in {"q", "quit", "exit"}:
            self.state.quitting = True
            return True
        if cmd == "help":
            self.renderer.append_block(
                title="Local commands",
                text="\n".join([
                    ":help",
                    ":quit",
                    ":auth",
                    ":save-token TOKEN",
                    ":clear-token",
                    ":logout",
                    ":hello",
                    ":keepalive",
                    ":status",
                    ":async <cmd ...>",
                    ":sync <cmd ...>",
                    ":raw <json>",
                    ":anchor",
                ]),
                level="plain",
                block_kind="text",
            )
            return True
        if cmd == "auth":
            masked = None
            if self.state.token:
                tok = self.state.token
                masked = tok[:4] + "…" + tok[-4:] if len(tok) > 8 else tok
            self.renderer.append_block(
                title="[auth]",
                text=self.renderer.format_json({
                    "auth": self.state.auth,
                    "agent": self.state.agent,
                    "token": masked,
                    "token_expires": self.state.token_expires,
                    "swapping": self.state.swapping,
                }),
                level="plain",
                block_kind="json",
            )
            return True
        if cmd == "save-token":
            if not args:
                self.renderer.append_text("usage: :save-token TOKEN", level="error")
                return True
            self.state.token = args[0]
            save_token(args[0])
            self.transport.persist_state()
            self.renderer.append_text("saved token", level="info")
            self.emit_session_state()
            return True
        if cmd in {"clear-token", "logout"}:
            self.state.token = None
            self.state.token_expires = None
            self.state.auth = "guest"
            save_token(None)
            self.transport.persist_state()
            self.renderer.append_text("cleared token", level="info")
            if self.state.connected:
                await self.transport.reconnect_guest()
            self.emit_session_state()
            return True
        if cmd == "hello":
            await self.transport.send_payload({"id": self.transport.make_id(), "cmd": "__hello", "mode": "async"}, record=False)
            return True
        if cmd == "keepalive":
            await self.transport.send_payload({"id": self.transport.make_id(), "cmd": "__keepalive", "args": [], "mode": "async"}, record=False)
            return True
        if cmd == "status":
            self.renderer.append_block(
                title="[status]",
                text=self.renderer.format_json({
                    "connected": self.state.connected,
                    "ctl_url": self.state.ctl_url,
                    "lattice_url": self.state.lattice_url,
                    "world_root": self.state.world_root,
                    "agent": self.state.agent,
                    "auth": self.state.auth,
                    "token_present": bool(self.state.token),
                    "token_expires": self.state.token_expires,
                    "swapping": self.state.swapping,
                    "anchor": self.state.anchor,
                    "jobs": {
                        k: {
                            "command": v.command,
                            "mode": v.mode,
                            "age_s": round(time.time() - v.sent_at, 2),
                        }
                        for k, v in self.state.jobs.items()
                    },
                }),
                level="plain",
                block_kind="json",
            )
            return True
        if cmd == "anchor":
            self.renderer.append_block(
                title="[anchor]",
                text=self.renderer.format_json({"anchor": self.state.anchor}),
                level="plain",
                block_kind="json",
            )
            return True
        if cmd == "async":
            if not args:
                self.renderer.append_text("usage: :async <cmd ...>", level="error")
                return True
            await self.send_command_line(" ".join(shlex.quote(a) for a in args), force_mode="async")
            return True
        if cmd == "sync":
            if not args:
                self.renderer.append_text("usage: :sync <cmd ...>", level="error")
                return True
            await self.send_command_line(" ".join(shlex.quote(a) for a in args), force_mode="sync")
            return True
        if cmd == "raw":
            if not args:
                self.renderer.append_text("usage: :raw '{...json...}'", level="error")
                return True
            import json
            payload = json.loads(" ".join(args))
            if not isinstance(payload, dict):
                raise ValueError(":raw expects a JSON object")
            await self.transport.send_payload(payload, record=False)
            return True

        self.renderer.append_text(f"unknown local command: :{cmd}", level="error")
        return True

    async def handle_ipc_message(self, payload: dict[str, Any]) -> bool:
        msg_type = str(payload.get("type") or "")

        if msg_type == "init":
            if not self.initialized:
                await self.initialize(payload)
            return True

        if msg_type == "submit_line":
            if not self.initialized:
                self.renderer.sidecar_error("submit_line before init", fatal=False)
                return True

            line = str(payload.get("line") or "")
            if not line:
                return True

            try:
                handled = await self.local_command(line)
                if not handled:
                    await self.send_command_line(line)
            except Exception as exc:
                self.renderer.append_text(f"error: {exc}", level="error")
            self.emit_session_state()
            return True

        if msg_type == "shutdown":
            if self.transport is not None:
                await self.transport.close()
            return False

        self.renderer.sidecar_error(f"unknown ipc message type: {msg_type}", fatal=False)
        return True


async def async_main(argv: list[str]) -> int:
    app = BridgeApp()

    try:
        async for payload in stdin_message_stream():
            should_continue = await app.handle_ipc_message(payload)
            if not should_continue:
                break
    except asyncio.CancelledError:
        pass
    except Exception as exc:
        app.renderer.sidecar_error(str(exc), fatal=True)
        return 1
    finally:
        if app.transport is not None:
            await app.transport.close()

    return 0


def main(argv: Optional[list[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def _handle_signal(*_: Any) -> None:
        for task in asyncio.all_tasks(loop):
            task.cancel()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _handle_signal)
        except Exception:
            pass

    try:
        return loop.run_until_complete(async_main(argv))
    finally:
        try:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        finally:
            loop.close()


if __name__ == "__main__":
    raise SystemExit(main())
