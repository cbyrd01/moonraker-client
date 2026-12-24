"""Fixtures for the unit tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest_asyncio

from tests.unit.websocket_server import FakeMoonraker


@pytest_asyncio.fixture
async def server() -> AsyncIterator[FakeMoonraker]:
    fake = FakeMoonraker()
    await fake.start()
    yield fake
    await fake.stop()
