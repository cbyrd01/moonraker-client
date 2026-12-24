"""The helper that the live WebSocket tests in openapi/tests send their requests with."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

PATH = Path(__file__).parents[2] / "openapi" / "tests" / "websocket_calls.py"
spec = importlib.util.spec_from_file_location("websocket_calls", PATH)
assert spec is not None
assert spec.loader is not None
websocket_calls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(websocket_calls)


class Socket:
    """Hands out the given messages, then stays silent."""

    def __init__(self, *messages: dict[str, Any]) -> None:
        self.messages = [json.dumps(message) for message in messages]
        self.sent: list[dict[str, Any]] = []

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def recv(self) -> str:
        if not self.messages:
            await asyncio.sleep(60)
        return self.messages.pop(0)


async def test_skips_what_arrives_before_the_answer() -> None:
    answer = {"jsonrpc": "2.0", "result": {"status": {}}, "id": 2}
    socket = Socket(
        {"jsonrpc": "2.0", "method": "notify_proc_stat_update", "params": [{}]},
        {"jsonrpc": "2.0", "result": {"connection_id": 1}, "id": 1},
        answer,
    )
    assert await websocket_calls.call(socket, 2, "printer.objects.subscribe", {"a": 1}) == answer
    assert socket.sent == [
        {"jsonrpc": "2.0", "method": "printer.objects.subscribe", "params": {"a": 1}, "id": 2}
    ]


async def test_gives_up_without_an_answer() -> None:
    notification = {"jsonrpc": "2.0", "method": "notify_proc_stat_update", "params": [{}]}
    with pytest.raises(asyncio.TimeoutError):
        await websocket_calls.call(Socket(notification), 2, "server.info", {}, timeout=0.05)
