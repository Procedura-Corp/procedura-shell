from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class PendingCommand:
    command: str
    mode: str
    sent_at: float = field(default_factory=time.time)


@dataclass
class AppState:
    ctl_url: str
    lattice_url: str
    token: Optional[str] = None
    auth: str = "guest"
    agent: str = "unknown"
    anchor: Optional[list[int]] = None
    jobs: dict[str, PendingCommand] = field(default_factory=dict)
    connected: bool = False
    quitting: bool = False
    swapping: bool = False
    token_expires: Optional[int] = None
    world_root: Optional[str] = None
