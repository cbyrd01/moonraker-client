"""WebSocketTransport against a real server on loopback: closes, drops and rejections."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from http import HTTPStatus

import pytest
import pytest_asyncio
from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.http11 import Request, Response

from moonraker_client import (
    AsyncMoonrakerClient,
    MoonrakerAuthError,
    MoonrakerConnectionError,
)
from moonraker_client._transport import WebSocketTransport


class FakeMoonraker:
    """Answers every JSON-RPC request with "ok"; can close, drop or reject connections."""

    def __init__(self) -> None:
        self.opened = 0
        self.reject_with: HTTPStatus | None = None
        self._server: Server | None = None
        self._connections: set[ServerConnection] = set()

    @property
    def open_connections(self) -> int:
        return len(self._connections)

    async def notify(self, method: str, *params: object) -> None:
        for connection in list(self._connections):
            await connection.send(
                json.dumps({"jsonrpc": "2.0", "method": method, "params": list(params)})
            )

    async def start(self) -> None:
        self._server = await serve(
            self._handle, "127.0.0.1", 0, process_request=self._process_request
        )

    async def stop(self) -> None:
        assert self._server is not None
        self._server.close()
        await self._server.wait_closed()

    @property
    def url(self) -> str:
        assert self._server is not None
        port = next(iter(self._server.sockets)).getsockname()[1]
        return f"ws://127.0.0.1:{port}/websocket"

    async def close_clients(self, code: int, reason: str) -> None:
        for connection in list(self._connections):
            await connection.close(code, reason)

    def drop_clients(self) -> None:
        for connection in list(self._connections):
            connection.transport.abort()

    def _process_request(self, connection: ServerConnection, request: Request) -> Response | None:
        if self.reject_with is not None:
            return connection.respond(self.reject_with, "rejected")
        return None

    async def _handle(self, connection: ServerConnection) -> None:
        self.opened += 1
        self._connections.add(connection)
        try:
            async for raw in connection:
                request = json.loads(raw)
                await connection.send(
                    json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": "ok"})
                )
        finally:
            self._connections.discard(connection)


async def wait_for(condition: object, timeout: float = 3.0) -> None:
    """Poll a zero-argument callable until it returns True."""
    assert callable(condition)
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        assert asyncio.get_running_loop().time() < deadline, "condition not met in time"
        await asyncio.sleep(0.01)


@pytest_asyncio.fixture
async def server() -> AsyncIterator[FakeMoonraker]:
    fake = FakeMoonraker()
    await fake.start()
    yield fake
    await fake.stop()


def make_transport(url: str, reconnect: bool = True) -> WebSocketTransport:
    return WebSocketTransport(url, reconnect=reconnect, max_reconnect_delay=0.05)


async def test_reconnects_after_clean_close(server: FakeMoonraker) -> None:
    """Moonraker closes with 1001 when it shuts down; the client must come back."""
    ws = make_transport(server.url)
    await ws.connect()
    await server.close_clients(1001, "Server Shutdown")
    await wait_for(lambda: server.opened == 2 and ws.is_connected)
    assert await ws.send_jsonrpc("printer.info") == "ok"
    await ws.disconnect()


async def test_clean_close_without_reconnect_ends_the_connection(server: FakeMoonraker) -> None:
    ws = make_transport(server.url, reconnect=False)
    await ws.connect()
    await server.close_clients(1001, "Server Shutdown")
    await wait_for(lambda: not ws.is_connected)
    assert ws.connection_lost_reason is None
    await ws.disconnect()


async def test_dropped_connection_reconnects_with_one_listener(server: FakeMoonraker) -> None:
    ws = make_transport(server.url)
    await ws.connect()
    server.drop_clients()
    await wait_for(lambda: server.opened == 2 and ws.is_connected)
    assert await ws.send_jsonrpc("printer.info") == "ok"
    assert ws.connection_lost_reason is None
    assert ws._listener_task is not None
    assert not ws._listener_task.done()
    await ws.disconnect()


async def test_rejected_reconnect_gives_up_with_auth_error(server: FakeMoonraker) -> None:
    ws = make_transport(server.url)
    await ws.connect()
    server.reject_with = HTTPStatus.UNAUTHORIZED
    server.drop_clients()
    await wait_for(lambda: ws.connection_lost_reason is not None)
    assert isinstance(ws.connection_lost_reason, MoonrakerAuthError)
    assert not ws.is_connected
    await ws.disconnect()


@pytest.mark.parametrize("status", [HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN])
async def test_connect_raises_auth_error_when_rejected(
    server: FakeMoonraker, status: HTTPStatus
) -> None:
    server.reject_with = status
    with pytest.raises(MoonrakerAuthError) as caught:
        await make_transport(server.url).connect()
    assert caught.value.status_code == status


async def test_connect_raises_connection_error_on_server_error(server: FakeMoonraker) -> None:
    server.reject_with = HTTPStatus.BAD_GATEWAY
    with pytest.raises(MoonrakerConnectionError):
        await make_transport(server.url).connect()


async def test_connecting_while_reconnecting_leaves_one_connection(
    server: FakeMoonraker,
) -> None:
    """The transport that was waiting to reconnect must not live on beside the new one."""
    client = AsyncMoonrakerClient(server.url.replace("ws://", "http://").replace("/websocket", ""))
    received: list[object] = []
    await client.connect_websocket()
    assert client._ws is not None
    client._ws._max_reconnect_delay = 0.05
    client.on("notify_gcode_response", received.append)

    await server.close_clients(1001, "Server Shutdown")
    await wait_for(lambda: not client.websocket_connected)
    await client.connect_websocket()
    await asyncio.sleep(0.2)  # longer than the old transport's reconnect delay

    assert server.open_connections == 1
    await server.notify("notify_gcode_response", "ok")
    await wait_for(lambda: received == [["ok"]])

    await client.close()
    await wait_for(lambda: server.open_connections == 0)
