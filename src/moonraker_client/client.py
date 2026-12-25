"""Main client classes for the Moonraker API.

Provides both sync and async clients that compose API endpoint mixins
into a single flat namespace.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable

# The type aliases below are evaluated at import, so 3.9 needs `Optional` rather than `| None`.
from typing import Any, Optional

import httpx

from moonraker_client._base import handle_request_error, unwrap_response
from moonraker_client._transport import AsyncHttpTransport, HttpTransport, WebSocketTransport
from moonraker_client.api.announcements import AnnouncementsMixin, AsyncAnnouncementsMixin
from moonraker_client.api.auth import AsyncAuthMixin, AuthMixin
from moonraker_client.api.database import AsyncDatabaseMixin, DatabaseMixin
from moonraker_client.api.devices import AsyncDevicesMixin, DevicesMixin
from moonraker_client.api.files import AsyncFilesMixin, FilesMixin
from moonraker_client.api.history import AsyncHistoryMixin, HistoryMixin
from moonraker_client.api.jobs import AsyncJobsMixin, JobsMixin
from moonraker_client.api.machine import AsyncMachineMixin, MachineMixin
from moonraker_client.api.notifiers import AsyncNotifiersMixin, NotifiersMixin
from moonraker_client.api.printer import AsyncPrinterMixin, PrinterMixin
from moonraker_client.api.server import AsyncServerMixin, ServerMixin
from moonraker_client.api.spoolman import AsyncSpoolmanMixin, SpoolmanMixin
from moonraker_client.api.updates import AsyncUpdatesMixin, UpdatesMixin
from moonraker_client.api.webcams import AsyncWebcamsMixin, WebcamsMixin
from moonraker_client.exceptions import WebSocketConnectionError

#: Signature accepted for WebSocket notification handlers passed to
#: :meth:`AsyncMoonrakerClient.on`. Handlers receive the JSON-RPC params as
#: a list: ``[status, eventtime]`` for ``notify_status_update``, ``[line]`` for
#: ``notify_gcode_response``, and an empty list when there are none.
#: Handlers may be sync or async. They run one at a time, in the order in
#: which the notifications arrived, and may make calls themselves.
NotificationHandler = Callable[[Any], Optional[Awaitable[None]]]

#: Signature for file transfer progress callbacks. Invoked with
#: ``(bytes_transferred, total_bytes)`` where ``total_bytes`` is ``None``
#: when the size cannot be determined up front (e.g. a streaming upload
#: from a file-like of unknown length). Called repeatedly as bytes flow
#: through the transport; for uploads the total is known when the source
#: is a file path, and for downloads the total is taken from the
#: ``Content-Length`` header when present.
ProgressCallback = Callable[[int, Optional[int]], None]


class MoonrakerClient(
    PrinterMixin,
    ServerMixin,
    FilesMixin,
    HistoryMixin,
    JobsMixin,
    MachineMixin,
    AuthMixin,
    DatabaseMixin,
    UpdatesMixin,
    DevicesMixin,
    WebcamsMixin,
    AnnouncementsMixin,
    SpoolmanMixin,
    NotifiersMixin,
):
    """Synchronous client for the Moonraker API.

    Usage::

        with MoonrakerClient("http://printer.local:7125") as client:
            info = client.printer_info()
            print(info["state"])

    Args:
        base_url: Base URL of the Moonraker server (e.g. "http://localhost:7125").
        api_key: API key for X-Api-Key header authentication.
        token: JWT token for Bearer authentication.
        timeout: Request timeout in seconds.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        token: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._transport = HttpTransport(
            base_url=base_url,
            api_key=api_key,
            token=token,
            timeout=timeout,
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        data: dict[str, Any] | None = None,
        files: Any | None = None,
    ) -> Any:
        """Send an HTTP request and return the unwrapped result."""
        try:
            response = self._transport.request(
                method, path, params=params, json=json, data=data, files=files
            )
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            handle_request_error(exc)
        return unwrap_response(response)

    def _stream_download(
        self,
        path: str,
        progress: ProgressCallback | None = None,
    ) -> bytes:
        """Download a file from ``path`` and return the raw bytes.

        Unlike :meth:`_request`, the response is not JSON-unwrapped —
        ``files_download`` serves raw binary (gcode, logs, config) and
        must not be parsed as JSON. The download streams through
        ``httpx.Client.stream`` so a ``progress`` callback can observe
        bytes-so-far / total (taken from ``Content-Length`` when
        available) as each chunk arrives.
        """
        try:
            with self._transport.client.stream("GET", path) as response:
                if not response.is_success:
                    # Materialize the body so the error handler in
                    # ``unwrap_response`` can extract a proper error
                    # message — for 4xx/5xx we expect JSON.
                    response.read()
                    unwrap_response(response)
                    return b""  # unreachable — unwrap_response raises
                total_header = response.headers.get("content-length")
                total: int | None = int(total_header) if total_header else None
                received = 0
                if progress is not None:
                    progress(0, total)
                chunks: list[bytes] = []
                for chunk in response.iter_bytes():
                    if not chunk:
                        continue
                    chunks.append(chunk)
                    received += len(chunk)
                    if progress is not None:
                        progress(received, total)
                return b"".join(chunks)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            handle_request_error(exc)
            return b""  # unreachable — handle_request_error raises

    def close(self) -> None:
        """Close the underlying HTTP connection."""
        self._transport.close()

    def __enter__(self) -> MoonrakerClient:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


class AsyncMoonrakerClient(
    AsyncPrinterMixin,
    AsyncServerMixin,
    AsyncFilesMixin,
    AsyncHistoryMixin,
    AsyncJobsMixin,
    AsyncMachineMixin,
    AsyncAuthMixin,
    AsyncDatabaseMixin,
    AsyncUpdatesMixin,
    AsyncDevicesMixin,
    AsyncWebcamsMixin,
    AsyncAnnouncementsMixin,
    AsyncSpoolmanMixin,
    AsyncNotifiersMixin,
):
    """Asynchronous client for the Moonraker API.

    Usage::

        async with AsyncMoonrakerClient("http://printer.local:7125") as client:
            info = await client.printer_info()
            print(info["state"])

    Args:
        base_url: Base URL of the Moonraker server.
        api_key: API key for X-Api-Key header authentication.
        token: JWT token for Bearer authentication.
        timeout: Request timeout in seconds.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        token: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._token = token
        self._timeout = timeout
        self._transport = AsyncHttpTransport(
            base_url=base_url,
            api_key=api_key,
            token=token,
            timeout=timeout,
        )
        self._ws: WebSocketTransport | None = None
        # Created on first use: in Python 3.9 a lock belongs to the loop it is created in.
        self._connect_lock: asyncio.Lock | None = None

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        data: dict[str, Any] | None = None,
        files: Any | None = None,
    ) -> Any:
        """Send an async HTTP request and return the unwrapped result."""
        try:
            response = await self._transport.request(
                method, path, params=params, json=json, data=data, files=files
            )
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            handle_request_error(exc)
        return unwrap_response(response)

    async def _stream_download(
        self,
        path: str,
        progress: ProgressCallback | None = None,
    ) -> bytes:
        """Async version of :meth:`MoonrakerClient._stream_download`.

        Streams the response via ``httpx.AsyncClient.stream`` and calls
        ``progress`` after each chunk. Returns raw bytes.
        """
        try:
            async with self._transport.client.stream("GET", path) as response:
                if not response.is_success:
                    await response.aread()
                    unwrap_response(response)
                    return b""
                total_header = response.headers.get("content-length")
                total: int | None = int(total_header) if total_header else None
                received = 0
                if progress is not None:
                    progress(0, total)
                chunks: list[bytes] = []
                async for chunk in response.aiter_bytes():
                    if not chunk:
                        continue
                    chunks.append(chunk)
                    received += len(chunk)
                    if progress is not None:
                        progress(received, total)
                return b"".join(chunks)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            handle_request_error(exc)
            return b""

    # -- WebSocket methods --

    def _make_ws_url(self) -> str:
        """Convert the HTTP base URL to a WebSocket URL."""
        return re.sub(r"^http", "ws", self._base_url, flags=re.IGNORECASE) + "/websocket"

    async def connect_websocket(self, reconnect: bool = True) -> None:
        """Establish a WebSocket connection to the Moonraker server.

        Does nothing while connected. Handlers registered with :meth:`on` on an earlier
        connection stay registered, unless :meth:`disconnect_websocket` closed it.

        Args:
            reconnect: If True, automatically reconnect on disconnection.
        """
        if self._connect_lock is None:
            self._connect_lock = asyncio.Lock()
        async with self._connect_lock:
            previous = self._ws
            if previous is not None and previous.is_connected:
                return
            self._ws = transport = WebSocketTransport(
                ws_url=self._make_ws_url(),
                api_key=self._api_key,
                token=self._token,
                reconnect=reconnect,
                request_timeout=self._timeout,
            )
            if previous is not None:
                # It may still be trying to reconnect.
                transport.copy_handlers(previous)
                await previous.disconnect()
            await transport.connect()

    async def disconnect_websocket(self) -> None:
        """Close the WebSocket connection."""
        if self._ws is not None:
            await self._ws.disconnect()
            self._ws = None

    @property
    def websocket_connected(self) -> bool:
        """Whether the WebSocket is currently connected."""
        return self._ws is not None and self._ws.is_connected

    async def send_jsonrpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        """Send a JSON-RPC request over the WebSocket.

        Args:
            method: JSON-RPC method name (e.g. "printer.info").
            params: Optional parameters.

        Returns:
            The result from the JSON-RPC response.
        """
        if self._ws is None:
            raise WebSocketConnectionError(
                "WebSocket is not connected. Call connect_websocket() first."
            )
        return await self._ws.send_jsonrpc(method, params)

    async def identify(
        self,
        client_name: str,
        version: str,
        client_type: str = "web",
        url: str = "",
    ) -> dict[str, Any]:
        """Identify this client to Moonraker over WebSocket.

        Should be called after connect_websocket() to register this connection.

        Args:
            client_name: Name of the application (e.g. "my-cli-tool").
            version: Version string.
            client_type: "web", "mobile", "desktop", "display", "bot", "agent" or "other".
                Moonraker accepts one agent per client name.
            url: URL to the client application.

        Returns:
            Connection info from Moonraker.
        """
        result: dict[str, Any] = await self.send_jsonrpc(
            "server.connection.identify",
            {
                "client_name": client_name,
                "version": version,
                "type": client_type,
                "url": url,
            },
        )
        return result

    async def subscribe_objects(self, objects: dict[str, list[str] | None]) -> dict[str, Any]:
        """Subscribe to printer object status updates over WebSocket.

        Args:
            objects: Dict mapping object names to attribute lists (or None for all).
                E.g. {"toolhead": ["position"], "extruder": None}

        Returns:
            Initial status snapshot for the subscribed objects.
        """
        result: dict[str, Any] = await self.send_jsonrpc(
            "printer.objects.subscribe",
            {
                "objects": objects,
            },
        )
        return result

    def on(self, event: str, handler: NotificationHandler) -> None:
        """Register a handler for WebSocket notification events.

        Args:
            event: Notification method name (e.g. "notify_status_update").
            handler: Callable receiving the list of notification params.
                May return ``None`` (sync) or a coroutine (async). The next
                notification waits until it has finished.
        """
        if self._ws is None:
            raise WebSocketConnectionError(
                "WebSocket is not connected. Call connect_websocket() first."
            )
        self._ws.on_notification(event, handler)

    def off(self, event: str, handler: NotificationHandler) -> None:
        """Remove a notification handler.

        Args:
            event: Notification method name.
            handler: The handler previously registered via :meth:`on`.
        """
        if self._ws is not None:
            self._ws.remove_notification_handler(event, handler)

    async def close(self) -> None:
        """Close both HTTP and WebSocket connections."""
        await self.disconnect_websocket()
        await self._transport.close()

    async def __aenter__(self) -> AsyncMoonrakerClient:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()
