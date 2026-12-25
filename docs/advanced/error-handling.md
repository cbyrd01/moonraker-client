# Error Handling

## Exception Hierarchy

```
MoonrakerError (base)
  MoonrakerConnectionError    # Cannot connect to server
    WebSocketConnectionError  # Also a ConnectionError
  MoonrakerTimeoutError       # Request timed out
    WebSocketTimeoutError     # Also a TimeoutError
  JsonRpcError                # Moonraker answered a WebSocket request with an error
  MoonrakerAPIError           # Server returned an error response
    MoonrakerAuthError        # 401/403 authentication errors
```

## Handling Errors

```python
from moonraker_client import (
    MoonrakerClient,
    MoonrakerAPIError,
    MoonrakerAuthError,
    MoonrakerConnectionError,
    MoonrakerTimeoutError,
    MoonrakerError,
)

try:
    with MoonrakerClient("http://printer:7125") as client:
        client.printer_info()
except MoonrakerConnectionError:
    print("Cannot connect to printer")
except MoonrakerTimeoutError:
    print("Request timed out")
except MoonrakerAuthError as e:
    print(f"Authentication failed: {e.message} (HTTP {e.status_code})")
except MoonrakerAPIError as e:
    print(f"API error: {e.message} (HTTP {e.status_code}, code={e.error_code})")
except MoonrakerError as e:
    print(f"Unexpected error: {e}")
```

## API Error Details

`MoonrakerAPIError` includes:

- `status_code` - HTTP status code (400, 404, 500, etc.)
- `error_code` - Moonraker-specific error code from the response body
- `message` - Human-readable error description. Moonraker after v0.11.0 sends only the standard phrase of the status, such as "Bad Request", and the reason in a traceback. The client then takes the reason from there

## WebSocket Errors

JSON-RPC errors over WebSocket raise `JsonRpcError`:

```python
from moonraker_client import JsonRpcError

try:
    result = await client.send_jsonrpc("invalid.method")
except JsonRpcError as e:
    print(f"JSON-RPC error {e.code}: {e.message}")
```

It is a `MoonrakerError`, so put `except JsonRpcError` before `except MoonrakerError`. It is not a
`MoonrakerAPIError`: it has `code`, `message` and `data`, and no HTTP status. A refused key also
arrives as a `JsonRpcError`.

Connection failures and timeouts on the WebSocket raise `WebSocketConnectionError` and
`WebSocketTimeoutError`, both in `moonraker_client.exceptions`.

## Helpers

A helper raises the `MoonrakerError` of a request that fails. `False`, `{}` and `None` are answers
from the printer. Three helpers handle some errors themselves:

| Helper | Behaviour |
| --- | --- |
| `get_printer_status()` | While Klipper isn't ready it can refuse the query for temperatures and the print job. Those fields are then empty, and `state_message` says why. |
| `wait_for_temps()` | Keeps waiting after a dropped connection or an error from Klipper. If the last request before the timeout failed, that error is raised. A refused key is raised at once. |
| `restart_firmware()` | Sends the restart once and raises if that fails. Then waits like `wait_for_temps()`. |

After a timeout or a lost connection the request may still have run. Check the printer's state
before sending a command again.
