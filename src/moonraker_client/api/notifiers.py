"""API endpoints for notifiers."""

from __future__ import annotations

from typing import Any


class NotifiersMixin:
    """Synchronous notifier API methods."""

    def server_notifiers_list(self) -> Any:
        """List the configured notifiers.

        JSON-RPC method: server.notifiers.list
        """
        return self._request("GET", "/server/notifiers/list")


class AsyncNotifiersMixin:
    """Asynchronous notifier API methods."""

    async def server_notifiers_list(self) -> Any:
        """List the configured notifiers.

        JSON-RPC method: server.notifiers.list
        """
        return await self._request("GET", "/server/notifiers/list")
