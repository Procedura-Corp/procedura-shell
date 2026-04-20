from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any, Optional

from websockets import connect as ws_connect
from websockets.exceptions import ConnectionClosed
from websockets.protocol import State

from .config import DEFAULT_MODE, KEEPALIVE_SECS, save_state_snapshot, save_token
from .models import AppState, PendingCommand


class ShellSession:
    def __init__(self, state: AppState, on_frame, on_status, *, timeout: float = 10.0) -> None:
        self.state = state
        self.timeout = timeout
        self.on_frame = on_frame
        self.on_status = on_status
        self.ws: Optional[Any] = None
        self.keepalive_task: Optional[asyncio.Task[None]] = None
        self.recv_task: Optional[asyncio.Task[None]] = None
        self.reconnect_lock = asyncio.Lock()
        self.conn_gen = 0
        self.hello_event: asyncio.Event = asyncio.Event()

    def ws_is_open(self) -> bool:
        ws = self.ws
        if ws is None:
            return False
        closed = getattr(ws, "closed", None)
        if isinstance(closed, bool):
            return not closed
        state = getattr(ws, "state", None)
        return state == State.OPEN

    def persist_state(self) -> None:
        save_state_snapshot(
            token=self.state.token,
            auth=self.state.auth,
            agent=self.state.agent,
            lattice_url=self.state.lattice_url,
            world_root=self.state.world_root,
            expires=self.state.token_expires,
        )

    async def connect(self) -> None:
        if self.ws_is_open():
            return
        kwargs: dict[str, Any] = {
            "open_timeout": self.timeout,
            "close_timeout": self.timeout,
            "ping_interval": None,
            "max_size": None,
        }
        if self.state.token:
            kwargs["subprotocols"] = [self.state.token]
        self.conn_gen += 1
        gen = self.conn_gen
        self.hello_event = asyncio.Event()
        ws = await ws_connect(self.state.ctl_url, **kwargs)
        self.ws = ws
        self.state.connected = True
        if self.recv_task:
            self.recv_task.cancel()
        self.recv_task = asyncio.create_task(self.recv_loop(ws, gen))
        if self.keepalive_task:
            self.keepalive_task.cancel()
        self.keepalive_task = asyncio.create_task(self.keepalive_loop())
        tok_mode = "token" if self.state.token else "guest"
        self.on_status(f"connected ctl={self.state.ctl_url} mode={tok_mode}")
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self.hello_event.wait(), timeout=self.timeout)

    async def close(self) -> None:
        self.state.quitting = True
        if self.keepalive_task:
            self.keepalive_task.cancel()
        if self.recv_task:
            self.recv_task.cancel()
        if self.ws_is_open():
            await self.ws.close(code=1000, reason="procedura_shell exit")
        self.ws = None
        self.state.connected = False
        self.state.swapping = False

    async def keepalive_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(KEEPALIVE_SECS)
                if not self.ws_is_open():
                    return
                await self.send_payload({"id": self.make_id(), "cmd": "__keepalive", "args": [], "mode": "async"}, record=False)
        except asyncio.CancelledError:
            return

    async def recv_loop(self, ws: Any, gen: int) -> None:
        try:
            async for raw in ws:
                await self.on_frame(raw)
        except ConnectionClosed as exc:
            if self.ws is ws and gen == self.conn_gen:
                self.state.connected = False
            if not self.state.quitting and not self.state.swapping:
                self.on_status(f"disconnected code={exc.code} reason={exc.reason!r}")
        except asyncio.CancelledError:
            return
        except Exception as exc:
            if self.ws is ws and gen == self.conn_gen:
                self.state.connected = False
            self.on_status(f"receive loop error: {exc}")
        finally:
            if self.ws is ws and gen == self.conn_gen:
                self.ws = None
                self.state.connected = False

    def make_id(self) -> str:
        import uuid
        return uuid.uuid4().hex[:8]

    async def send_payload(self, payload: dict[str, Any], *, record: bool = True) -> None:
        if not self.ws_is_open():
            raise RuntimeError("not connected")
        await self.ws.send(json.dumps(payload))
        if record and payload.get("id") and payload.get("cmd"):
            self.state.jobs[str(payload["id"])] = PendingCommand(
                command=str(payload["cmd"]),
                mode=str(payload.get("mode") or DEFAULT_MODE),
            )

    async def upgrade_with_token(self, token: str, *, expires: Optional[int] = None) -> None:
        async with self.reconnect_lock:
            old = self.ws
            self.state.token = token
            self.state.token_expires = expires
            save_token(token)
            self.persist_state()
            self.state.swapping = True
            if old is not None:
                with contextlib.suppress(Exception):
                    await old.close(code=1000, reason="switching to authenticated session")
            self.ws = None
            self.state.connected = False
            self.on_status("upgrading ctl session with saved token")
            await self.connect()
            try:
                await asyncio.wait_for(self.hello_event.wait(), timeout=self.timeout)
            except asyncio.TimeoutError:
                self.on_status("authenticated reconnect timed out waiting for hello")

    async def reconnect_guest(self) -> None:
        async with self.reconnect_lock:
            old = self.ws
            self.state.swapping = True
            if old is not None:
                with contextlib.suppress(Exception):
                    await old.close(code=1000, reason="switching to guest session")
            self.ws = None
            self.state.connected = False
            await self.connect()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.hello_event.wait(), timeout=self.timeout)
