"""Task helpers."""

from __future__ import annotations

import asyncio


async def end_task(task: asyncio.Task) -> None:
    """Cancel ``task`` and wait for it, re-raising a cancellation of the caller."""
    task.cancel()
    # Awaiting the task itself cannot tell its cancellation from the caller's, so
    # cleanup running in a cancelled task stopped halfway. ``wait`` raises only
    # for a new cancellation of the caller.
    await asyncio.wait({task})
    if not task.cancelled():
        task.exception()  # mark it as retrieved
