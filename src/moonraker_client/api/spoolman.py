"""API endpoints for Spoolman."""

from __future__ import annotations

from typing import Any


class SpoolmanMixin:
    """Synchronous Spoolman API methods."""

    def server_spoolman_status(self) -> Any:
        """Get the status of Moonraker's Spoolman connection.

        JSON-RPC method: server.spoolman.status
        """
        return self._request("GET", "/server/spoolman/status")

    def server_spoolman_get_spool_id(self) -> Any:
        """Get the ID of the active spool.

        JSON-RPC method: server.spoolman.get_spool_id
        """
        return self._request("GET", "/server/spoolman/spool_id")

    def server_spoolman_set_spool_id(self, spool_id: int | None) -> Any:
        """Set the active spool, which Moonraker reports filament usage against.

        Args:
            spool_id: The spool's ID. None clears the active spool and stops tracking.

        JSON-RPC method: server.spoolman.post_spool_id
        """
        # Moonraker clears the spool when the argument is absent, and rejects a null.
        body = {} if spool_id is None else {"spool_id": spool_id}
        return self._request("POST", "/server/spoolman/spool_id", json=body)

    def server_spoolman_proxy(
        self,
        request_method: str,
        path: str,
        use_v2_response: bool = False,
        query: str | None = None,
        body: dict[str, Any] | None = None,
    ) -> Any:
        """Send a request to the Spoolman server through Moonraker.

        See Spoolman's API: https://donkie.github.io/Spoolman/

        Args:
            request_method: The HTTP method of the Spoolman request.
            path: The Spoolman path with its version, such as ``/v1/spool``.
            use_v2_response: Return Spoolman's errors in the result, so they can be told apart
                from Moonraker's. Moonraker deprecates the version 1 response, its default.
            query: Query string for the Spoolman request.
            body: JSON body for the Spoolman request.

        JSON-RPC method: server.spoolman.proxy
        """
        request: dict[str, Any] = {
            "request_method": request_method,
            "path": path,
            "use_v2_response": use_v2_response,
        }
        if query is not None:
            request["query"] = query
        if body is not None:
            request["body"] = body
        return self._request("POST", "/server/spoolman/proxy", json=request)


class AsyncSpoolmanMixin:
    """Asynchronous Spoolman API methods."""

    async def server_spoolman_status(self) -> Any:
        """Get the status of Moonraker's Spoolman connection.

        JSON-RPC method: server.spoolman.status
        """
        return await self._request("GET", "/server/spoolman/status")

    async def server_spoolman_get_spool_id(self) -> Any:
        """Get the ID of the active spool.

        JSON-RPC method: server.spoolman.get_spool_id
        """
        return await self._request("GET", "/server/spoolman/spool_id")

    async def server_spoolman_set_spool_id(self, spool_id: int | None) -> Any:
        """Set the active spool, which Moonraker reports filament usage against.

        Args:
            spool_id: The spool's ID. None clears the active spool and stops tracking.

        JSON-RPC method: server.spoolman.post_spool_id
        """
        # Moonraker clears the spool when the argument is absent, and rejects a null.
        body = {} if spool_id is None else {"spool_id": spool_id}
        return await self._request("POST", "/server/spoolman/spool_id", json=body)

    async def server_spoolman_proxy(
        self,
        request_method: str,
        path: str,
        use_v2_response: bool = False,
        query: str | None = None,
        body: dict[str, Any] | None = None,
    ) -> Any:
        """Send a request to the Spoolman server through Moonraker.

        See Spoolman's API: https://donkie.github.io/Spoolman/

        Args:
            request_method: The HTTP method of the Spoolman request.
            path: The Spoolman path with its version, such as ``/v1/spool``.
            use_v2_response: Return Spoolman's errors in the result, so they can be told apart
                from Moonraker's. Moonraker deprecates the version 1 response, its default.
            query: Query string for the Spoolman request.
            body: JSON body for the Spoolman request.

        JSON-RPC method: server.spoolman.proxy
        """
        request: dict[str, Any] = {
            "request_method": request_method,
            "path": path,
            "use_v2_response": use_v2_response,
        }
        if query is not None:
            request["query"] = query
        if body is not None:
            request["body"] = body
        return await self._request("POST", "/server/spoolman/proxy", json=request)
