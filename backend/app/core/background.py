"""Fire-and-forget background tasks that outlive the request/response
cycle (e.g. sending a push notification without making the caller's own
HTTP response wait on it). Shared by visitor_service.py (walk-in resend
loop) and notification_service.py (visitor-entered push) — both need the
same GC-safety trick: a bare `asyncio.create_task(...)` with nothing else
referencing it can be garbage-collected mid-run (a documented asyncio
footgun), so this module-level set holds a reference until the task
finishes."""
import asyncio
from collections.abc import Coroutine
from typing import Any

_background_tasks: set[asyncio.Task] = set()


def spawn_background(coro: Coroutine[Any, Any, Any]) -> None:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
