"""A WebSocket server on loopback that stands in for Moonraker."""

from __future__ import annotations

import asyncio
import json
from http import HTTPStatus

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from moonraker_client._transport import WebSocketTransport


class FakeMoonraker:
    """Answers every JSON-RPC request with "ok"; can close, drop, reject or redirect connections.

    The method "test.silent" gets no answer, and "test.large" one of 2 MiB.
    """

    def __init__(self) -> None:
        self.opened = 0
        self.reject_with: HTTPStatus | None = None
        self.redirect_to: str | None = None
        self.received: list[str] = []
        self.headers: list[Headers] = []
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

    async def send_raw(self, text: str) -> None:
        for connection in list(self._connections):
            await connection.send(text)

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
        self.headers.append(request.headers)
        if self.redirect_to is not None:
            response = connection.respond(HTTPStatus.TEMPORARY_REDIRECT, "")
            response.headers["Location"] = self.redirect_to
            return response
        if self.reject_with is not None:
            return connection.respond(self.reject_with, "rejected")
        return None

    async def _handle(self, connection: ServerConnection) -> None:
        self.opened += 1
        self._connections.add(connection)
        try:
            async for raw in connection:
                request = json.loads(raw)
                self.received.append(request["method"])
                if request["method"] == "test.silent":
                    continue
                result = "x" * 2**21 if request["method"] == "test.large" else "ok"
                await connection.send(
                    json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result})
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


def make_transport(url: str, reconnect: bool = True) -> WebSocketTransport:
    return WebSocketTransport(url, reconnect=reconnect, max_reconnect_delay=0.05)
