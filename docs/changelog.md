# Changelog

## 0.3.0 (unreleased)

- New methods for Spoolman (`server_spoolman_status()`, `server_spoolman_get_spool_id()`, `server_spoolman_set_spool_id()`, `server_spoolman_proxy()`) and `server_notifiers_list()`.
- The OpenAPI spec follows Moonraker v0.11.0.
- Corrected the coverage claim: the client covers 116 of the 152 documented REST operations, not all of them.
- Python 3.9 is the oldest supported version. 3.8 is dropped.
- The `dev` and `codegen` extras are gone. Development uses `uv sync`; see [Contributing](contributing.md).

## 0.2.1 (unreleased)

- The WebSocket client reconnects after a clean close, such as a Moonraker restart. It used to block the event loop at full CPU.
- After a dropped connection, one listener task keeps running. A second one used to start, fail, and set `connection_lost_reason` on a working connection.
- `connect_websocket()` raises `MoonrakerAuthError` when a proxy rejects the handshake with 401 or 403, and `MoonrakerConnectionError` for other rejected handshakes. Both used to surface as `websockets` exceptions. Moonraker itself accepts the handshake and refuses the calls instead.
- Calling `connect_websocket()` while the client is reconnecting replaces the old connection and keeps its handlers. The old one used to stay open beside the new one, with the handlers attached to it.
- `start_print()` raises `FileNotFoundError` only when Moonraker answers 404. Authentication, connection and server errors are no longer reported as a missing file.

## 0.2.0 (2026-04-17)

- Support Python 3.8 and 3.9.

## 0.1.0 (2026-04-08)

Initial release.

- Complete REST API coverage for Moonraker (133+ endpoints, 12 API categories)
- Synchronous and asynchronous client classes
- WebSocket support with JSON-RPC 2.0 and notification subscriptions
- 30 dataclass models generated from the OpenAPI spec
- 15 high-level helper functions for common printer operations
- API key, JWT, and oneshot token authentication
- Full type annotations with PEP 561 py.typed marker
- 155 tests (122 unit + 33 functional)
