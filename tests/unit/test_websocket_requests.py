"""What happens to WebSocket calls when connections, handlers or callers misbehave."""

from __future__ import annotations

import asyncio
import socket

import pytest

from moonraker_client import (
    AsyncMoonrakerClient,
    MoonrakerConnectionError,
    MoonrakerError,
    MoonrakerTimeoutError,
)
from moonraker_client._transport import WebSocketTransport
from tests.unit.websocket_server import FakeMoonraker, make_transport, wait_for


def http_url(server: FakeMoonraker) -> str:
    return server.url.replace("ws://", "http://").replace("/websocket", "")


async def call_without_answer(
    ws: WebSocketTransport, server: FakeMoonraker
) -> asyncio.Task[object]:
    task = asyncio.create_task(ws.send_jsonrpc("test.silent"))
    await wait_for(lambda: server.received == ["test.silent"])
    return task


@pytest.mark.parametrize("reconnect", [True, False])
async def test_dropped_connection_fails_the_call(server: FakeMoonraker, reconnect: bool) -> None:
    """No answer can come any more, so waiting for the request timeout is pointless."""
    ws = make_transport(server.url, reconnect=reconnect)
    await ws.connect()
    task = await call_without_answer(ws, server)
    server.drop_clients()
    with pytest.raises(MoonrakerConnectionError, match="may still have run") as caught:
        await asyncio.wait_for(task, 2)
    assert isinstance(caught.value, ConnectionError)
    await ws.disconnect()


async def test_disconnect_fails_the_call(server: FakeMoonraker) -> None:
    """A CancelledError would look like the caller's own task being cancelled."""
    ws = make_transport(server.url)
    await ws.connect()
    task = await call_without_answer(ws, server)
    await ws.disconnect()
    with pytest.raises(MoonrakerConnectionError):
        await asyncio.wait_for(task, 2)


async def test_timeout_and_cancellation_forget_the_request(server: FakeMoonraker) -> None:
    ws = make_transport(server.url)
    await ws.connect()
    task = await call_without_answer(ws, server)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ws._pending == {}

    ws._request_timeout = 0.05
    with pytest.raises(MoonrakerTimeoutError) as caught:
        await ws.send_jsonrpc("test.silent")
    assert isinstance(caught.value, TimeoutError)
    assert ws._pending == {}
    await ws.disconnect()


async def test_call_while_disconnected() -> None:
    client = AsyncMoonrakerClient("http://127.0.0.1:1")
    with pytest.raises(MoonrakerConnectionError) as caught:
        await client.send_jsonrpc("printer.info")
    assert isinstance(caught.value, ConnectionError)
    with pytest.raises(MoonrakerConnectionError):
        await make_transport("ws://127.0.0.1:1").send_jsonrpc("printer.info")


async def test_connection_refused() -> None:
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    async with AsyncMoonrakerClient(f"http://127.0.0.1:{port}") as client:
        with pytest.raises(MoonrakerConnectionError) as caught:
            await client.connect_websocket()
    assert isinstance(caught.value, ConnectionError)


async def test_large_answer(server: FakeMoonraker) -> None:
    """A long file list or print history. HTTP has no limit either."""
    ws = make_transport(server.url)
    await ws.connect()
    assert len(await asyncio.wait_for(ws.send_jsonrpc("test.large"), 3)) == 2**21
    assert server.opened == 1
    await ws.disconnect()


async def test_message_that_is_not_an_object(server: FakeMoonraker) -> None:
    ws = make_transport(server.url)
    await ws.connect()
    await server.send_raw("5")
    assert await asyncio.wait_for(ws.send_jsonrpc("printer.info"), 2) == "ok"
    await ws.disconnect()


async def test_handler_can_make_a_call(server: FakeMoonraker) -> None:
    """The listener used to wait for the handler, which waited for the listener."""
    async with AsyncMoonrakerClient(http_url(server), timeout=2) as client:
        await client.connect_websocket()
        answers: list[object] = []

        async def on_ready(params: list[object]) -> None:
            answers.append(await client.subscribe_objects({"toolhead": None}))

        client.on("notify_klippy_ready", on_ready)
        await server.notify("notify_klippy_ready")
        await wait_for(lambda: answers == ["ok"], timeout=1)


async def test_handlers_run_in_order(server: FakeMoonraker) -> None:
    async with AsyncMoonrakerClient(http_url(server)) as client:
        await client.connect_websocket()
        seen: list[object] = []

        async def slow_at_first(params: list[object]) -> None:
            await asyncio.sleep(0.1 if not seen else 0)
            seen.append(params[0])

        client.on("notify_gcode_response", slow_at_first)
        for number in range(3):
            await server.notify("notify_gcode_response", number)
        await wait_for(lambda: len(seen) == 3)
        assert seen == [0, 1, 2]


async def test_handler_can_disconnect(server: FakeMoonraker) -> None:
    client = AsyncMoonrakerClient(http_url(server))
    await client.connect_websocket()
    finished: list[bool] = []

    async def on_shutdown(params: list[object]) -> None:
        await client.disconnect_websocket()
        finished.append(True)

    client.on("notify_klippy_shutdown", on_shutdown)
    await server.notify("notify_klippy_shutdown")
    await wait_for(lambda: finished == [True] and server.open_connections == 0)
    assert not client.websocket_connected
    await client.close()


async def test_simultaneous_connects_share_one_connection(server: FakeMoonraker) -> None:
    async with AsyncMoonrakerClient(http_url(server)) as client:
        await asyncio.gather(client.connect_websocket(), client.connect_websocket())
        await asyncio.sleep(0.05)
        assert server.open_connections == 1
    await wait_for(lambda: server.open_connections == 0)


async def test_disconnect_while_connecting(server: FakeMoonraker) -> None:
    ws = make_transport(server.url)
    connecting = asyncio.create_task(ws.connect())
    await asyncio.sleep(0)
    await ws.disconnect()
    with pytest.raises(MoonrakerConnectionError):
        await asyncio.wait_for(connecting, 2)
    await wait_for(lambda: server.open_connections == 0)
    assert not ws.is_connected


async def test_api_key_is_not_sent_to_another_host(server: FakeMoonraker) -> None:
    other = FakeMoonraker()
    await other.start()
    server.redirect_to = other.url.replace("127.0.0.1", "localhost")
    ws = WebSocketTransport(server.url, api_key="secret", reconnect=False)
    with pytest.raises(MoonrakerError):
        await ws.connect()
    assert other.headers == []
    await ws.disconnect()
    await other.stop()


async def test_uppercase_scheme(server: FakeMoonraker) -> None:
    async with AsyncMoonrakerClient(http_url(server).replace("http", "HTTP")) as client:
        await client.connect_websocket()
        assert client.websocket_connected
