# Getting Started

## Installation

```bash
pip install moonraker-client
```

For development:

```bash
git clone https://github.com/cbyrd01/moonraker-client.git
cd moonraker-client
mise install              # uv, gitleaks and zizmor, pinned in mise.toml
uv sync                   # .venv with the locked dependencies
scripts/install-hooks.sh  # secret scan before each commit
```

## Requirements

- Python 3.9+
- A running Moonraker instance (typically alongside Klipper on a Raspberry Pi or similar)

## Moonraker versions

The client follows the API of Moonraker v0.11.0 and supports v0.9.0 and newer. `check_server_version()` warns below that.

These calls need v0.10.0. Older versions answer with 404, which raises `MoonrakerAPIError`:

- `machine_update_upgrade()`
- `server_analysis_*()`
- `machine_td1_*()`

Moonraker after v0.11.0 checks the host name in the URL when it trusts a client by its address. It accepts the IP address, `localhost`, the name of the machine with or without `.local`, and names in `cors_domains` or `trusted_clients`. With another name, such as one from the router's DNS, a request without an API key fails with "Unauthorized Host domain" (401).

## First Connection

### Synchronous Client

```python
from moonraker_client import MoonrakerClient

# Connect to your printer
with MoonrakerClient("http://your-printer-ip:7125") as client:
    info = client.printer_info()
    print(f"Printer: {info['hostname']}")
    print(f"State: {info['state']}")
    print(f"Klipper: {info['software_version']}")
```

### Asynchronous Client

```python
import asyncio
from moonraker_client import AsyncMoonrakerClient

async def main():
    async with AsyncMoonrakerClient("http://your-printer-ip:7125") as client:
        info = await client.printer_info()
        print(f"State: {info['state']}")

asyncio.run(main())
```

### With Authentication

```python
# API Key authentication
client = MoonrakerClient(
    "http://your-printer-ip:7125",
    api_key="your-api-key-here"
)

# JWT authentication
client = MoonrakerClient(
    "http://your-printer-ip:7125",
    token="your-jwt-token-here"
)
```

## Using Helper Functions

For common operations, the `helpers` module provides high-level functions:

```python
from moonraker_client import MoonrakerClient
from moonraker_client.helpers import (
    get_printer_status,
    get_temperatures,
    is_printing,
)

with MoonrakerClient("http://your-printer-ip:7125") as client:
    # Get comprehensive status
    status = get_printer_status(client)
    print(f"State: {status.state}")
    print(f"Klippy: {status.klippy_state}")

    # Check temperatures
    temps = get_temperatures(client)
    for name, reading in temps.items():
        print(f"{name}: {reading.current}C / {reading.target}C")

    # Check if printing
    if is_printing(client):
        from moonraker_client.helpers import get_print_progress
        progress = get_print_progress(client)
        if progress:
            print(f"Printing {progress.filename}: {progress.progress_pct}%")
```

## Next Steps

- [Configuration](configuration.md) - Authentication and connection options
- [Printer Control](usage/printer-control.md) - Start prints, send GCode, control the printer
- [WebSocket](advanced/websocket.md) - Real-time monitoring with WebSocket subscriptions
