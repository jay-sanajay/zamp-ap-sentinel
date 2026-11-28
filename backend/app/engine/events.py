"""In-process pub/sub for SSE. Late subscribers get the full replay, then live events."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from ..database import _json_default

TERMINAL = "complete"
RETAIN_SECONDS = 600


@dataclass
class RunChannel:
    history: list[dict[str, Any]] = field(default_factory=list)
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    done: bool = False


_channels: dict[int, RunChannel] = {}


def to_json(event: dict[str, Any]) -> str:
    return json.dumps(event, default=_json_default)


def open_channel(run_id: int) -> RunChannel:
    return _channels.setdefault(run_id, RunChannel())


def reset_channel(run_id: int) -> RunChannel:
    """Fresh channel for a new run (SQLite can reuse ids after a demo reset)."""
    _channels[run_id] = RunChannel()
    return _channels[run_id]


def clear_all() -> None:
    _channels.clear()


def has_channel(run_id: int) -> bool:
    return run_id in _channels


async def publish(run_id: int, event: dict[str, Any]) -> None:
    ch = open_channel(run_id)
    event = json.loads(to_json({"run_id": run_id, **event}))  # freeze as plain JSON types
    ch.history.append(event)
    for q in list(ch.subscribers):
        q.put_nowait(event)
    if event.get("type") == TERMINAL:
        ch.done = True
        asyncio.get_running_loop().call_later(RETAIN_SECONDS, _channels.pop, run_id, None)


async def subscribe(run_id: int) -> AsyncIterator[dict[str, Any]]:
    ch = open_channel(run_id)
    q: asyncio.Queue = asyncio.Queue()
    replay = list(ch.history)
    ch.subscribers.add(q)
    try:
        for ev in replay:
            yield ev
            if ev.get("type") == TERMINAL:
                return
        while True:
            ev = await q.get()
            if ev in replay:
                continue
            yield ev
            if ev.get("type") == TERMINAL:
                return
    finally:
        ch.subscribers.discard(q)
