"""WebSocketTransport against a real server on loopback: closes, drops and rejections."""

from __future__ import annotations

import asyncio
from http import HTTPStatus

import pytest

from moonraker_client import (
    AsyncMoonrakerClient,
    MoonrakerAuthError,
    MoonrakerConnectionError,
)
from tests.unit.websocket_server import FakeMoonraker, make_transport, wait_for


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
