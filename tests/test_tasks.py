"""Ending tasks from a task that is itself being cancelled."""

from __future__ import annotations

import asyncio

import pytest

from custom_components.comelit_local.viper.tasks import end_task


async def test_cleanup_of_a_cancelled_task_ends_every_child():
    """A relay stopped with a view open closes its call from a cancelled task; the close must run to its end."""
    ended = []

    async def owner() -> None:
        children = [asyncio.create_task(asyncio.sleep(60)) for _ in range(3)]
        try:
            await asyncio.sleep(60)
        finally:
            for child in children:
                await end_task(child)
                ended.append(child.cancelled())

    task = asyncio.create_task(owner())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ended == [True, True, True]


async def test_a_new_cancellation_of_the_caller_is_raised():
    release = asyncio.Event()

    async def stubborn() -> None:
        try:
            await asyncio.sleep(60)
        finally:
            await release.wait()

    child = asyncio.create_task(stubborn())
    await asyncio.sleep(0)
    caller = asyncio.create_task(end_task(child))
    await asyncio.sleep(0.01)
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await child


async def test_a_failure_of_the_task_is_swallowed():
    async def fails() -> None:
        raise ValueError("boom")

    task = asyncio.create_task(fails())
    await asyncio.sleep(0)
    await end_task(task)
    assert task.done()
