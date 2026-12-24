"""HTTP and WebSocket transport layer for the Moonraker client."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx
import websockets
import websockets.exceptions
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as websocket_connect

from moonraker_client._jsonrpc import (
    JsonRpcIdGenerator,
    JsonRpcRequest,
    extract_notification,
    extract_result,
    is_notification,
    is_response,
    parse_jsonrpc_message,
)
from moonraker_client.auth import build_auth
from moonraker_client.exceptions import (
    MoonrakerAuthError,
    MoonrakerConnectionError,
    WebSocketConnectionError,
    WebSocketTimeoutError,
)

logger = logging.getLogger(__name__)

# Method and params of each notification. None ends the queue. Evaluated at import, so 3.9
# needs `Optional`.
_Notifications = asyncio.Queue[Optional[tuple[str, list[Any]]]]


def _is_permanent_ws_error(exc: BaseException) -> bool:
    """Return True if a WebSocket connect exception should *not* be retried.

    Permanent errors are those where retrying will never succeed without
    operator intervention — 4xx handshake failures (auth / bad URL), and
    outright invalid-URI errors. Everything else (5xx, socket reset, DNS
    flap, `ConnectionClosed`) is considered transient and should be
    retried with backoff.
    """
    # websockets >=13 exposes `InvalidStatus` with a `.response.status_code`.
    invalid_status = getattr(websockets.exceptions, "InvalidStatus", None)
    if invalid_status is not None and isinstance(exc, invalid_status):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        return isinstance(status, int) and 400 <= status < 500
    # InvalidURI / InvalidHandshake subclasses that signal a bad target.
    invalid_uri = getattr(websockets.exceptions, "InvalidURI", None)
    return invalid_uri is not None and isinstance(exc, invalid_uri)


def _translate_handshake_error(exc: Exception) -> Exception:
    """Map a rejected WebSocket handshake to the exception HTTP requests raise.

    Anything other than a rejected handshake is returned unchanged.
    """
    if not isinstance(exc, websockets.exceptions.InvalidHandshake):
        return exc
    status = getattr(getattr(exc, "response", None), "status_code", None)
    translated: Exception
    if status in (401, 403):
        translated = MoonrakerAuthError(
            f"WebSocket connection rejected: {exc}", status_code=status
        )
    else:
        translated = MoonrakerConnectionError(f"WebSocket connection rejected: {exc}")
    translated.__cause__ = exc
    return translated


class HttpTransport:
    """Manages the httpx client lifecycle for sync HTTP requests."""

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        token: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._auth = build_auth(api_key=api_key, token=token)
        self._client: httpx.Client | None = None

    @property
    def client(self) -> httpx.Client:
        if self._client is None or self._client.is_closed:
            self._client = httpx.Client(
                base_url=self.base_url,
                auth=self._auth,
                timeout=self.timeout,
            )
        return self._client

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        data: dict[str, Any] | None = None,
        files: Any | None = None,
    ) -> httpx.Response:
        """Send an HTTP request.

        Args:
            method: HTTP method (GET, POST, DELETE, etc.).
            path: URL path relative to base_url.
            params: Query parameters.
            json: JSON body payload.
            data: Form data payload.
            files: File upload payload.

        Returns:
            The httpx.Response object.
        """
        return self.client.request(
            method,
            path,
            params=params,
            json=json,
            data=data,
            files=files,
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""
        if self._client is not None and not self._client.is_closed:
            self._client.close()
            self._client = None


class AsyncHttpTransport:
    """Manages the httpx async client lifecycle for async HTTP requests."""

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        token: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._auth = build_auth(api_key=api_key, token=token)
        self._client: httpx.AsyncClient | None = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                auth=self._auth,
                timeout=self.timeout,
            )
        return self._client

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        data: dict[str, Any] | None = None,
        files: Any | None = None,
    ) -> httpx.Response:
        """Send an async HTTP request."""
        return await self.client.request(
            method,
            path,
            params=params,
            json=json,
            data=data,
            files=files,
        )

    async def close(self) -> None:
        """Close the underlying async HTTP client."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None


class _WebSocketConnect(websocket_connect):
    """Refuses redirects to another host, which would be sent the API key."""

    def process_redirect(self, exc: Exception) -> Exception | str:
        result = super().process_redirect(exc)
        if isinstance(result, str) and urlsplit(result).hostname != urlsplit(self.uri).hostname:
            return exc
        return result


class WebSocketTransport:
    """Manages a WebSocket connection to Moonraker for JSON-RPC communication.

    Handles:
    - Connection lifecycle (connect, disconnect, reconnect with backoff)
    - JSON-RPC request/response matching by ID
    - Notification dispatch to registered handlers

    Errors from user-registered notification handlers are logged, but can
    additionally be surfaced to an optional handler-error callback (see
    ``add_handler_error_callback``) so application code can observe them
    instead of relying on log scraping.

    The reconnect loop distinguishes *retryable* errors (connection closed,
    transient socket errors, 5xx WebSocket handshakes) from *permanent*
    ones (4xx handshakes — auth failures, invalid URL). Permanent errors
    stop the reconnect loop immediately so the owner can surface a clean
    auth-required error instead of reconnecting forever. When the loop
    gives up, ``connection_lost_reason`` holds the triggering exception.
    """

    def __init__(
        self,
        ws_url: str,
        api_key: str | None = None,
        token: str | None = None,
        reconnect: bool = True,
        max_reconnect_delay: float = 60.0,
        request_timeout: float = 30.0,
    ) -> None:
        self.ws_url = ws_url
        self._api_key = api_key
        self._token = token
        self._reconnect = reconnect
        self._max_reconnect_delay = max_reconnect_delay
        self._request_timeout = request_timeout
        self._id_gen = JsonRpcIdGenerator()
        self._connection: ClientConnection | None = None
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._notification_handlers: dict[str, list[Callable[..., Any]]] = {}
        self._listener_task: asyncio.Task[None] | None = None
        self._dispatcher_task: asyncio.Task[None] | None = None
        self._connected = asyncio.Event()
        self._closing = False
        # Optional callbacks invoked when a user-registered notification
        # handler raises. Kept as a list so multiple subscribers can
        # observe independently. Handler-error callbacks are called with
        # (method, exception) and are expected to be non-blocking.
        self._handler_error_callbacks: list[Callable[[str, Exception], None]] = []
        # Set when the reconnect loop gives up (either because the loop
        # hit a permanent error or because reconnect is disabled).
        # The value is the last exception observed, or None if the
        # connection was closed cleanly.
        self.connection_lost_reason: Exception | None = None

    @property
    def is_connected(self) -> bool:
        """Whether the WebSocket is currently connected."""
        return self._connection is not None and self._connected.is_set()

    def on_notification(self, method: str, handler: Callable[..., Any]) -> None:
        """Register a handler for a JSON-RPC notification type.

        Args:
            method: The notification method name (e.g. "notify_status_update").
            handler: Callback function. Will receive the notification params.
        """
        if method not in self._notification_handlers:
            self._notification_handlers[method] = []
        self._notification_handlers[method].append(handler)

    def remove_notification_handler(self, method: str, handler: Callable[..., Any]) -> None:
        """Remove a previously registered notification handler."""
        if method in self._notification_handlers:
            self._notification_handlers[method] = [
                h for h in self._notification_handlers[method] if h is not handler
            ]

    def copy_handlers(self, other: WebSocketTransport) -> None:
        """Take over the notification handlers and error callbacks of another transport."""
        self._notification_handlers = {
            method: list(handlers) for method, handlers in other._notification_handlers.items()
        }
        self._handler_error_callbacks = list(other._handler_error_callbacks)

    def add_handler_error_callback(self, callback: Callable[[str, Exception], None]) -> None:
        """Register a callback invoked when a notification handler raises.

        The callback receives ``(method_name, exception)`` and must not
        block — use it to log, notify, or set a flag. Exceptions raised
        *inside* the callback are themselves logged and swallowed so a
        broken error handler cannot kill the listener loop.
        """
        self._handler_error_callbacks.append(callback)

    def remove_handler_error_callback(self, callback: Callable[[str, Exception], None]) -> None:
        """Unregister a previously added handler-error callback."""
        self._handler_error_callbacks = [
            c for c in self._handler_error_callbacks if c is not callback
        ]

    async def connect(self) -> None:
        """Establish the WebSocket connection and start the message listener.

        Raises:
            MoonrakerAuthError: If the handshake is rejected with 401 or 403. Moonraker itself
                accepts it, and refuses the calls made with wrong credentials.
            MoonrakerConnectionError: If the server can't be reached or refuses the handshake
                for another reason.
            MoonrakerTimeoutError: If the connection isn't established in time.
        """
        self._closing = False
        self.connection_lost_reason = None
        try:
            await self._open()
        except websockets.exceptions.InvalidHandshake as exc:
            raise _translate_handshake_error(exc) from exc
        except (TimeoutError, asyncio.TimeoutError) as exc:
            raise WebSocketTimeoutError(f"Connecting to {self.ws_url} timed out") from exc
        except (OSError, ValueError, websockets.exceptions.WebSocketException) as exc:
            raise WebSocketConnectionError(f"Failed to connect: {exc}") from exc
        if self._closing:
            await self._close_connection()
            raise WebSocketConnectionError("Disconnected while connecting")
        notifications: _Notifications = asyncio.Queue()
        self._listener_task = asyncio.create_task(self._listen(notifications))
        self._dispatcher_task = asyncio.create_task(self._dispatch(notifications))

    async def _open(self) -> None:
        """Open the socket. Errors from ``websockets`` reach the caller unchanged."""
        extra_headers: dict[str, str] = {}
        if self._api_key:
            extra_headers["X-Api-Key"] = self._api_key
        if self._token:
            extra_headers["Authorization"] = f"Bearer {self._token}"

        # Use the asyncio-client API explicitly. The top-level
        # ``websockets.connect`` alias is the legacy client on websockets
        # 13.x (the oldest supported) and the new API
        # on 14+. Importing directly from ``websockets.asyncio.client``
        # gives us the same ``additional_headers`` kwarg across both.
        self._connection = await _WebSocketConnect(
            self.ws_url,
            additional_headers=extra_headers if extra_headers else None,
            max_size=None,  # as over HTTP: file lists and history can pass the 1 MiB default
        )
        self._connected.set()
        logger.info("WebSocket connected to %s", self.ws_url)

    async def disconnect(self) -> None:
        """Close the WebSocket connection."""
        self._closing = True
        self._connected.clear()
        tasks = (self._listener_task, self._dispatcher_task)
        self._listener_task = self._dispatcher_task = None
        for task in tasks:
            # A notification handler that disconnects runs in the dispatcher, which then
            # ends by itself.
            if task is not None and task is not asyncio.current_task():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        await self._close_connection()
        self._fail_pending()
        self._id_gen.reset()
        logger.info("WebSocket disconnected")

    async def _close_connection(self) -> None:
        self._connected.clear()
        connection, self._connection = self._connection, None
        if connection is not None:
            await connection.close()

    def _fail_pending(self) -> None:
        """End the calls that are waiting for an answer that can no longer arrive."""
        for future in self._pending.values():
            if not future.done():
                future.set_exception(
                    WebSocketConnectionError(
                        "The WebSocket closed before the answer arrived. "
                        "The server may still have run the request."
                    )
                )
        self._pending.clear()

    async def send_jsonrpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        """Send a JSON-RPC request and wait for the response.

        Args:
            method: The JSON-RPC method name.
            params: Optional parameters dict.

        Returns:
            The result from the JSON-RPC response.

        Raises:
            WebSocketConnectionError: If not connected, or if the connection ends before the
                answer arrives. The server may still have run the request then.
            WebSocketTimeoutError: If no answer arrives in time.
            JsonRpcError: If the server returns an error.
        """
        if not self.is_connected or self._connection is None:
            raise WebSocketConnectionError("WebSocket is not connected")

        request_id = self._id_gen.next()
        request = JsonRpcRequest(method=method, params=params, id=request_id)

        loop = asyncio.get_running_loop()
        future: asyncio.Future[Any] = loop.create_future()
        self._pending[request_id] = future

        try:
            await self._connection.send(request.to_json())
            return await asyncio.wait_for(future, timeout=self._request_timeout)
        except asyncio.TimeoutError as exc:
            raise WebSocketTimeoutError(
                f"JSON-RPC request {method} (id={request_id}) timed out"
            ) from exc
        except websockets.ConnectionClosed as exc:
            raise WebSocketConnectionError(f"The WebSocket closed while sending {method}") from exc
        finally:
            self._pending.pop(request_id, None)
            if future.done() and not future.cancelled():
                future.exception()  # mark as seen, in case send() failed first

    async def _listen(self, notifications: _Notifications) -> None:
        """Background task: read messages until the connection is given up."""
        try:
            await self._read_and_reconnect(notifications)
        finally:
            self._connected.clear()
            self._fail_pending()
            notifications.put_nowait(None)

    async def _read_and_reconnect(self, notifications: _Notifications) -> None:
        """Read messages, and reconnect when the connection ends."""
        reconnect_delay = min(1.0, self._max_reconnect_delay)
        while self._connection is not None:
            lost_reason: Exception | None = None
            try:
                # The iterator ends without an exception when the server closes
                # cleanly (1000 or 1001, which Moonraker sends when it shuts down).
                async for raw_message in self._connection:
                    reconnect_delay = min(1.0, self._max_reconnect_delay)
                    self._handle_message(raw_message, notifications)
            except websockets.ConnectionClosed as exc:
                lost_reason = exc
            except Exception as exc:
                logger.exception("Unexpected error in WebSocket listener")
                self.connection_lost_reason = exc
                return

            self._connected.clear()
            self._fail_pending()
            if self._closing:
                return
            if not self._reconnect:
                self.connection_lost_reason = lost_reason
                return
            while not self._closing:
                logger.info("WebSocket disconnected, reconnecting in %.1fs...", reconnect_delay)
                await asyncio.sleep(reconnect_delay)
                reconnect_delay = min(reconnect_delay * 2, self._max_reconnect_delay)
                try:
                    await self._open()
                    break
                except Exception as exc:
                    if _is_permanent_ws_error(exc):
                        logger.error(
                            "WebSocket reconnection hit a permanent error (%s); giving up", exc
                        )
                        self.connection_lost_reason = _translate_handshake_error(exc)
                        return
                    logger.warning("Reconnection failed (%s); retrying...", exc)

    def _handle_message(self, raw_message: str | bytes, notifications: _Notifications) -> None:
        """Resolve the pending request, or queue the notification, for one message."""
        try:
            message = parse_jsonrpc_message(raw_message)
        except Exception:
            logger.warning("Failed to parse WebSocket message: %r", raw_message[:200])
            return
        if not isinstance(message, dict):
            logger.warning("Ignored a WebSocket message: %r", raw_message[:200])
            return

        if is_response(message):
            future = self._pending.pop(message["id"], None)
            if future is not None and not future.done():
                try:
                    future.set_result(extract_result(message))
                except Exception as exc:
                    future.set_exception(exc)
        elif is_notification(message):
            notifications.put_nowait(extract_notification(message))

    async def _dispatch(self, notifications: _Notifications) -> None:
        """Background task: run the notification handlers, one at a time and in order.

        Apart from the listener, so that a handler can make calls and wait for the answers.
        """
        while not self._closing:
            notification = await notifications.get()
            if notification is None:
                return
            method, params = notification
            for handler in list(self._notification_handlers.get(method, [])):
                try:
                    result = handler(params)
                    if asyncio.iscoroutine(result):
                        await result
                except Exception as exc:
                    logger.exception("Error in notification handler for %s", method)
                    self._notify_handler_error(method, exc)

    def _notify_handler_error(self, method: str, exc: Exception) -> None:
        """Dispatch a notification-handler exception to any registered observers.

        Errors raised *by* the observer itself are logged and swallowed so
        a broken error callback cannot kill the listener loop.
        """
        for callback in self._handler_error_callbacks:
            try:
                callback(method, exc)
            except Exception:
                logger.exception("Handler-error callback raised while reporting %s", method)
