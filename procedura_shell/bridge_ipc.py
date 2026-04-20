from __future__ import annotations

import asyncio
import json
import sys
from typing import Any, AsyncIterator


async def stdin_message_stream() -> AsyncIterator[dict[str, Any]]:
    loop = asyncio.get_running_loop()

    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if line == "":
            break

        line = line.strip()
        if not line:
            continue

        try:
            payload = json.loads(line)
        except Exception:
            continue

        if isinstance(payload, dict):
            yield payload
