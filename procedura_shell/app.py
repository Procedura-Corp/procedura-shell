from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import shlex
import signal
import time
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlparse

from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout

from .config import DEFAULT_MODE, load_saved_state, load_saved_token, save_token
from .models import AppState
from .render import Renderer
from .session import ShellSession
from .util import parse_lattice_url, pretty_json, short_json


class ProceduraShellApp:
    def __init__(self, state: AppState, *, timeout: float = 10.0, pretty: bool = True) -> None:
        self.state = state
        self.renderer = Renderer(pretty=pretty)
        self.session = PromptSession()
        self.transport = ShellSession(state, self.handle_frame, self.renderer.status, timeout=timeout)
        self.current_prompt = "> "

    async def handle_frame(self, raw: str) -> None:
        try:
            msg = json.loads(raw)
        except Exception:
            self.renderer.emit(str(raw), color_name="plain")
            return

        msg_id = str(msg.get("id") or msg.get("job_id") or "")
        result = msg.get("result") if isinstance(msg.get("result"), dict) else {}

        if isinstance(result, dict):
            token = result.get("session_token")
            expires = result.get("expires") if isinstance(result.get("expires"), int) else None
            if isinstance(token, str) and token.strip() and token != self.state.token:
                self.renderer.status("session token received; reconnecting authenticated ctl")
                await self.transport.upgrade_with_token(token.strip(), expires=expires)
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
            return

        anchor = msg.get("anchor")
        if isinstance(anchor, list):
            self.state.anchor = anchor

        if msg.get("type") == "text" and msg.get("job_id") == "story":
            self.renderer.story_text(str(msg.get("content") or ""), level=str(msg.get("level") or "story"))
            return

        if all(k in msg for k in ("level", "caller", "message")):
            self.renderer.log_line(str(msg.get("level") or "INFO"), str(msg.get("caller") or "?"), str(msg.get("message") or ""))
            return

        prefix = f"[{str(msg.get('status') or 'frame').lower()}]"
        status = str(msg.get("status") or "")

        if status in {"finished", "error"}:
            self.state.jobs.pop(msg_id, None)

        if status == "running":
            progress = msg.get("progress") or msg.get("message") or short_json(msg)
            self.renderer.running(prefix, str(progress))
            return

        if status == "started":
            self.renderer.started(prefix, msg.get("job_id"), msg.get("command") or msg.get("cmd"))
            return

        if status in {"finished", "ok"} and "result" in msg:
            self.renderer.finished(prefix, msg_id, str(msg.get("command") or msg.get("cmd") or ""), msg.get("result"))
            return

        if status == "error":
            error_msg = msg.get("message") or msg.get("error") or short_json(msg)
            self.renderer.errored(prefix, msg_id, str(error_msg), msg.get("result"))
            return

        self.renderer.emit(pretty_json(msg), color_name="plain")

    async def send_command_line(self, line: str, *, force_mode: Optional[str] = None) -> None:
        parts = shlex.split(line)
        if not parts:
            return
        cmd = parts[0]
        args = parts[1:]
        mode = force_mode or DEFAULT_MODE
        await self.transport.send_payload({"id": self.transport.make_id(), "cmd": cmd, "args": args, "mode": mode})

    async def local_command(self, line: str) -> bool:
        bare = line.strip()
        if bare in {"quit", "exit"}:
            self.state.quitting = True
            return True
        if not line.startswith(":"):
            return False
        parts = shlex.split(line)
        cmd = parts[0][1:]
        args = parts[1:]

        if cmd in {"q", "quit", "exit"}:
            self.state.quitting = True
            return True
        if cmd == "help":
            self.renderer.help()
            return True
        if cmd == "auth":
            masked = None
            if self.state.token:
                tok = self.state.token
                masked = tok[:4] + "…" + tok[-4:] if len(tok) > 8 else tok
            self.renderer.emit_json({
                "auth": self.state.auth,
                "agent": self.state.agent,
                "token": masked,
                "token_saved": __import__('pathlib').Path.home().joinpath('.config', 'procedura_shell', 'token').exists(),
                "token_expires": self.state.token_expires,
                "swapping": self.state.swapping,
            })
            return True
        if cmd == "save-token":
            if not args:
                self.renderer.emit("usage: :save-token TOKEN", color_name="error")
                return True
            self.state.token = args[0]
            save_token(args[0])
            self.transport.persist_state()
            self.renderer.emit("saved token", color_name="info")
            return True
        if cmd in {"clear-token", "logout"}:
            self.state.token = None
            self.state.token_expires = None
            self.state.auth = "guest"
            save_token(None)
            self.transport.persist_state()
            self.renderer.emit("cleared token", color_name="info")
            if self.state.connected:
                await self.transport.reconnect_guest()
            return True
        if cmd == "hello":
            await self.transport.send_payload({"id": self.transport.make_id(), "cmd": "__hello", "mode": "async"}, record=False)
            return True
        if cmd == "keepalive":
            await self.transport.send_payload({"id": self.transport.make_id(), "cmd": "__keepalive", "args": [], "mode": "async"}, record=False)
            return True
        if cmd == "status":
            self.renderer.emit_json({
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
                "jobs": {k: {"command": v.command, "mode": v.mode, "age_s": round(time.time() - v.sent_at, 2)} for k, v in self.state.jobs.items()},
            })
            return True
        if cmd == "anchor":
            self.renderer.emit_json({"anchor": self.state.anchor})
            return True
        if cmd == "async":
            if not args:
                self.renderer.emit("usage: :async <cmd ...>", color_name="error")
                return True
            await self.send_command_line(" ".join(shlex.quote(a) for a in args), force_mode="async")
            return True
        if cmd == "sync":
            if not args:
                self.renderer.emit("usage: :sync <cmd ...>", color_name="error")
                return True
            await self.send_command_line(" ".join(shlex.quote(a) for a in args), force_mode="sync")
            return True
        if cmd == "raw":
            if not args:
                self.renderer.emit("usage: :raw '{...json...}'", color_name="error")
                return True
            payload = json.loads(" ".join(args))
            if not isinstance(payload, dict):
                raise ValueError(":raw expects a JSON object")
            await self.transport.send_payload(payload, record=False)
            return True
        self.renderer.emit(f"unknown local command: :{cmd}", color_name="error")
        return True

    async def run(self) -> int:
        await self.transport.connect()
        self.renderer.welcome()

        with patch_stdout(raw=True):
            while not self.state.quitting:
                try:
                    line = await self.session.prompt_async(self.current_prompt)
                except EOFError:
                    self.state.quitting = True
                    break
                except KeyboardInterrupt:
                    self.renderer.emit("")
                    self.state.quitting = True
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    handled = await self.local_command(line)
                    if handled:
                        continue
                    await self.send_command_line(line)
                except Exception as exc:
                    if "not connected" in str(exc).lower() and self.transport.ws_is_open():
                        self.renderer.emit("error: transport handoff in progress; try again", color_name="warning")
                    else:
                        self.renderer.emit(f"error: {exc}", color_name="error")
        await self.transport.close()
        return 0




def resolve_ctl_target(target: str) -> str:
    raw = (target or '').strip()
    if not raw:
        raise ValueError('missing target; pass a quoted browser URL with ?ctl=... or a raw ws/wss ctl URL')

    parsed = urlparse(raw)
    if parsed.scheme in {'ws', 'wss'}:
        return raw

    if parsed.scheme in {'http', 'https'}:
        qs = parse_qs(parsed.query or '')
        ctl = (qs.get('ctl') or [None])[0]
        if ctl:
            ctl = unquote(str(ctl)).strip()
            ctl_parsed = urlparse(ctl)
            if ctl_parsed.scheme in {'ws', 'wss'}:
                return ctl
            raise ValueError(f'invalid ctl target in URL: {ctl!r}; expected ws:// or wss://')

        path = parsed.path or '/'
        if '/sn/' in path or path.endswith('/sn') or 'slug=' in (parsed.query or ''):
            raise ValueError(
                'browser URL is missing the ctl websocket parameter. '
                'If you pasted a shell URL containing &ctl=..., quote it so Bash does not split on &: '
                'procedura_shell "https://.../sn/?slug=...&ctl=wss%3A%2F%2F..." '
                'or pass the raw websocket URL directly, e.g. procedura_shell wss://host:33000/'
            )

    raise ValueError(
        'target must be either a raw ws/wss ctl URL or a quoted browser URL containing ?ctl=...'
    )

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Prototype CLI for the Procedura shell ctl websocket")
    p.add_argument("target", help="Full browser URL with ?ctl=... or raw ws/wss ctl URL")
    p.add_argument("--token", help="Session token to use as websocket subprotocol")
    p.add_argument("--no-saved-token", action="store_true", help="Ignore saved token from ~/.config/procedura_shell/token")
    p.add_argument("--compact", action="store_true", help="Use compact JSON output")
    p.add_argument("--timeout", type=float, default=10.0, help="Connect timeout in seconds")
    return p


async def async_main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    ctl_url = resolve_ctl_target(args.target)
    lattice_url = parse_lattice_url(ctl_url)
    saved = load_saved_state()
    token = args.token
    if not token and not args.no_saved_token:
        token = load_saved_token() or (saved.get("token") if isinstance(saved.get("token"), str) else None)
    saved_auth = "guest" if args.no_saved_token else str(saved.get("auth") or "guest")
    saved_agent = "unknown" if args.no_saved_token else str(saved.get("agent") or "unknown")
    state = AppState(
        ctl_url=ctl_url,
        lattice_url=str(saved.get("lattice_url") or lattice_url),
        token=token,
        auth=saved_auth,
        agent=saved_agent,
        token_expires=int(saved["expires"]) if isinstance(saved.get("expires"), int) else None,
        world_root=str(saved.get("world_root")) if isinstance(saved.get("world_root"), str) else None,
    )
    app = ProceduraShellApp(state, timeout=args.timeout, pretty=not args.compact)
    return await app.run()


def main(argv: Optional[list[str]] = None) -> int:
    import sys
    argv = sys.argv[1:] if argv is None else argv
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def _handle_signal(*_: Any) -> None:
        for task in asyncio.all_tasks(loop):
            task.cancel()

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError, RuntimeError, ValueError, NameError):
            loop.add_signal_handler(sig, _handle_signal)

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
