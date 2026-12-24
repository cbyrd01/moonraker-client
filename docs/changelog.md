# Changelog

## 0.3.0 (unreleased)

**Breaking changes**

- Helpers raise a `MoonrakerError` when a request fails:
  - `get_temperatures()` returned `{}`, `is_printing()` returned `False` and `get_print_progress()` returned `None`. So did their async versions.
  - `get_printer_status()` left out temperatures and the print job. It still does while Klipper isn't ready, for example after a config error.
  - `wait_for_temps()` and `restart_firmware()` returned `False`. They still wait out a dropped connection, raise a refused key at once, and raise the last error if the printer can't be reached when the time is up.

  What to change: wrap these calls in `try` / `except MoonrakerError` where a script should carry on. See [Error handling](advanced/error-handling.md#helpers).
- `JsonRpcError` is a `MoonrakerError`. `except JsonRpcError` works as before. What to change: if a `try` has both, put `except JsonRpcError` before `except MoonrakerError`.
- Moonraker v0.9.0 is the oldest supported version, v0.8.0 before. `check_server_version()` logs a warning and returns `False` below it. What to change: update Moonraker, or ignore the result; the client doesn't refuse older versions.

**Other changes**

- New methods for Spoolman (`server_spoolman_status()`, `server_spoolman_get_spool_id()`, `server_spoolman_set_spool_id()`, `server_spoolman_proxy()`) and `server_notifiers_list()`.
- The OpenAPI spec follows Moonraker v0.11.0.
- `PrinterStatus` has `print_state`. Klipper keeps the file name and duration of the last print after it ends, and this tells whether it is printing, paused, complete, cancelled or failed.
- Fixed requests that Moonraker refused or misread:
  - `power_device_set()` failed on every call.
  - `wled_on()`, `wled_off()`, `wled_toggle()` and `wled_status()` never reached the strip. `wled_on()` with a preset or brightness uses `/machine/wled/strip`.
  - `wled_status()` and `sensors_info()` without a name return all strips or sensors, as documented. They used to fail.
  - `access_login()` without `source` and `server_logs_rollover()` without `application` failed on every call.
  - `server_database_backup()` without `filename` wrote to a file literally named `sqldb-backup-{timespec}.db`, overwriting the previous backup.
- Errors have their reason again with Moonraker after v0.11.0, which sends "Bad Request" and puts the reason in a traceback. Some errors of v0.11.0 have one now too, such as "Invalid API Key". An error response without a message no longer ends up in the exception as a whole.
- `files_download()` and `files_delete()` quote the file name. `#` and `?` used to cut it short, so a delete could hit a different file.
- `files_klippy_log()` and `files_moonraker_log()` return the log as `bytes`. They used to fail on every log.
- An answer that isn't JSON, a redirect or an invalid URL raises a `MoonrakerError`. `files_download()` used to return the body of a redirect as the file.
- WebSocket calls:
  - A call that is waiting when the connection drops fails at once with `WebSocketConnectionError`. It used to wait for the request timeout, or end in `CancelledError` after `disconnect_websocket()`.
  - Notification handlers can make calls. A handler that did so used to block the connection until the request timed out.
  - Connection failures and timeouts are `MoonrakerError`s, and still `ConnectionError` or `TimeoutError`.
  - Answers over 1 MiB work. They used to close the connection.
  - The API key is no longer sent to another host when the server redirects the WebSocket.
  - Connecting twice at once, or disconnecting while connecting, no longer leaves a connection open.
- `restart_firmware()` sends the restart once. It used to send up to three after a timeout, interrupting the restart that was under way.
- `wait_for_temps()` works for any heater, such as `extruder1` or `heater_generic chamber`. It used to wait for the timeout unless the heater was `extruder` or `heater_bed`.
- `GcodeMetadata` has `gcode_end_byte` (Moonraker's docs misspell it as `gcode_int_byte`, which stays and is always `None`) and `parsing_errors`, which Moonraker sends since v0.11.0-11.
- The docs list the calls that need Moonraker v0.10.0.
- The conformance tests in `openapi/tests` run only against the printer in `MOONRAKER_TEST_URL`. They stop and restart the printer, and had a fixed address. The WebSocket tests no longer fail when a notification arrives before the answer.
- Corrected the coverage claim: the client covers 117 of the 152 documented REST operations, not all of them.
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
