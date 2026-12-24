"""High-level convenience functions for common 3D printer operations.

These helpers wrap multiple API calls into single ergonomic functions,
designed to simplify building CLI tools and scripts.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO

from moonraker_client.exceptions import (
    MoonrakerAPIError,
    MoonrakerAuthError,
    MoonrakerError,
)

if TYPE_CHECKING:
    from moonraker_client.client import (
        AsyncMoonrakerClient,
        MoonrakerClient,
        ProgressCallback,
    )

_logger = logging.getLogger(__name__)

#: Oldest Moonraker version that has most of the API this client covers. Some calls
#: need a newer one, see "Moonraker versions" in docs/getting-started.md. ``check_server_version``
#: emits a warning on mismatch so users can spot regressions quickly.
MIN_SUPPORTED_MOONRAKER_VERSION = "0.9.0"


def _parse_version(value: str) -> tuple[int, ...]:
    """Parse a dotted version string into a tuple of ints for comparison.

    Falls back to an empty tuple on unparseable input so callers treat it
    as "unknown" (neither below nor above any threshold).
    """
    if not value:
        return ()
    # Strip any trailing non-numeric suffix (e.g. "0.9.3-42-gabcdef").
    head = value.split("-", 1)[0].lstrip("v")
    parts: list[int] = []
    for seg in head.split("."):
        try:
            parts.append(int(seg))
        except ValueError:
            break
    return tuple(parts)


def check_server_version(client: MoonrakerClient) -> tuple[str, bool]:
    """Fetch the server version and warn if below ``MIN_SUPPORTED_MOONRAKER_VERSION``.

    Returns ``(reported_version, is_supported)``. A tuple is returned
    rather than raising so callers can decide whether to proceed, fail,
    or simply log.
    """
    info = client.server_info()
    reported = str(info.get("moonraker_version", "") or info.get("version", ""))
    observed = _parse_version(reported)
    minimum = _parse_version(MIN_SUPPORTED_MOONRAKER_VERSION)
    if observed and minimum and observed < minimum:
        _logger.warning(
            "Moonraker %s is older than the minimum tested version %s; behavior may be unexpected",
            reported,
            MIN_SUPPORTED_MOONRAKER_VERSION,
        )
        return reported, False
    return reported, True


@dataclass
class PrinterStatus:
    """Combined printer status snapshot."""

    state: str
    state_message: str
    hostname: str
    software_version: str
    filename: str | None
    progress: float
    print_duration: float
    temperatures: dict[str, TemperatureReading]
    klippy_connected: bool
    klippy_state: str
    #: Klipper's print_stats state: "standby", "printing", "paused", "complete", "cancelled" or
    #: "error". ``filename`` and ``print_duration`` stay after a print ends, so check this
    #: before calling it the current print. None if unknown.
    print_state: str | None = None


@dataclass
class TemperatureReading:
    """Temperature reading for a heater."""

    current: float
    target: float
    power: float


@dataclass
class PrintProgress:
    """Current print progress details."""

    filename: str
    progress_pct: float
    elapsed: float
    state: str
    message: str


_HEATER_FIELDS = ["temperature", "target", "power"]
_HEATERS: dict[str, list[str] | None] = {
    "extruder": _HEATER_FIELDS,
    "heater_bed": _HEATER_FIELDS,
}
_PRINT_JOB: dict[str, list[str] | None] = {"print_stats": None, "virtual_sdcard": None}


def _parse_temperatures(status: dict[str, Any]) -> dict[str, TemperatureReading]:
    return {
        name: TemperatureReading(
            current=data.get("temperature", 0.0),
            target=data.get("target", 0.0),
            power=data.get("power", 0.0),
        )
        for name, data in status.items()
        if isinstance(data, dict) and "temperature" in data
    }


def _parse_progress(status: dict[str, Any]) -> PrintProgress | None:
    print_stats = status.get("print_stats", {})
    filename = print_stats.get("filename", "")
    if not filename:
        return None
    return PrintProgress(
        filename=filename,
        progress_pct=round(status.get("virtual_sdcard", {}).get("progress", 0.0) * 100, 1),
        elapsed=print_stats.get("print_duration", 0.0),
        state=print_stats.get("state", "unknown"),
        message=print_stats.get("message", ""),
    )


def _parse_is_printing(status: dict[str, Any]) -> bool:
    state: str = status.get("print_stats", {}).get("state", "")
    return state == "printing"


def _parse_printer_status(
    printer_info: dict[str, Any], server_info: dict[str, Any], status: dict[str, Any]
) -> PrinterStatus:
    print_stats = status.get("print_stats", {})
    return PrinterStatus(
        state=printer_info.get("state", "unknown"),
        state_message=printer_info.get("state_message", ""),
        hostname=printer_info.get("hostname", ""),
        software_version=printer_info.get("software_version", ""),
        filename=print_stats.get("filename") or None,
        progress=status.get("virtual_sdcard", {}).get("progress", 0.0),
        print_duration=print_stats.get("print_duration", 0.0),
        temperatures=_parse_temperatures(status),
        klippy_connected=server_info.get("klippy_connected", False),
        klippy_state=server_info.get("klippy_state", "unknown"),
        print_state=print_stats.get("state"),
    )


def _is_klipper_not_ready(error: MoonrakerAPIError, printer_info: dict[str, Any]) -> bool:
    """Whether a refused query is explained by the state that Klipper reports."""
    return not isinstance(error, MoonrakerAuthError) and printer_info.get("state") != "ready"


def get_printer_status(client: MoonrakerClient) -> PrinterStatus:
    """Get a printer status snapshot.

    Combines printer/info, server/info, and object queries into a single
    status object.

    While Klipper isn't ready, for example after a config error, it can refuse the
    query for temperatures and the print job. Those fields are then empty, and
    ``state`` and ``state_message`` say why.

    Args:
        client: A connected MoonrakerClient.

    Returns:
        PrinterStatus with all relevant info.

    Raises:
        MoonrakerError: If any other request fails.
    """
    printer_info = client.printer_info()
    server_info = client.server_info()
    status: dict[str, Any] = {}
    try:
        status = client.printer_objects_query({**_HEATERS, **_PRINT_JOB}).get("status", {})
    except MoonrakerAPIError as error:
        if not _is_klipper_not_ready(error, printer_info):
            raise
    return _parse_printer_status(printer_info, server_info, status)


def get_temperatures(client: MoonrakerClient) -> dict[str, TemperatureReading]:
    """Get the current temperatures of the first extruder and the bed.

    Args:
        client: A connected MoonrakerClient.

    Returns:
        Dict mapping heater names to TemperatureReading objects. Heaters that the
        printer doesn't have are left out.

    Raises:
        MoonrakerError: If the request fails.
    """
    return _parse_temperatures(client.printer_objects_query(_HEATERS).get("status", {}))


def is_printing(client: MoonrakerClient) -> bool:
    """Check if the printer is currently printing.

    Args:
        client: A connected MoonrakerClient.

    Returns:
        True if a print is in progress. A paused print isn't.

    Raises:
        MoonrakerError: If the request fails. The printer may then be printing.
    """
    return _parse_is_printing(
        client.printer_objects_query({"print_stats": ["state"]}).get("status", {})
    )


def get_print_progress(client: MoonrakerClient) -> PrintProgress | None:
    """Get current print job progress.

    Args:
        client: A connected MoonrakerClient.

    Returns:
        PrintProgress if a file is loaded, None otherwise. Klipper keeps the last file
        after a print ends, so ``state`` can also be "complete", "cancelled" or "error".

    Raises:
        MoonrakerError: If the request fails.
    """
    return _parse_progress(client.printer_objects_query(_PRINT_JOB).get("status", {}))


def start_print(client: MoonrakerClient, filename: str) -> str:
    """Start printing a file after verifying it exists.

    Args:
        client: A connected MoonrakerClient.
        filename: Path to gcode file relative to gcodes root.

    Returns:
        "ok" on success.

    Raises:
        FileNotFoundError: If the file doesn't exist on the printer.
        MoonrakerError: If the check itself fails (authentication, connection, ...).
    """
    try:
        client.files_metadata(filename)
    except MoonrakerAPIError as err:
        if err.status_code != 404:
            raise
        raise FileNotFoundError(f"File not found on printer: {filename}") from err
    return client.print_start(filename)


def upload_and_print(
    client: MoonrakerClient,
    file: str | Path | BinaryIO,
    remote_path: str | None = None,
) -> dict[str, Any]:
    """Upload a gcode file and optionally start printing it.

    Args:
        client: A connected MoonrakerClient.
        file: Local file path or file-like object.
        remote_path: Optional subdirectory on the printer.

    Returns:
        Upload response dict.
    """
    return client.files_upload(file, path=remote_path, start_print=True)


def send_gcode(client: MoonrakerClient, command: str) -> str:
    """Send a GCode command to the printer.

    Args:
        client: A connected MoonrakerClient.
        command: GCode command string. Multiple commands can be
            separated with newlines.

    Returns:
        "ok" on success.
    """
    return client.gcode_script(command)


def set_hotend_temp(client: MoonrakerClient, target: float, tool: int = 0) -> str:
    """Set the hotend temperature.

    Args:
        client: A connected MoonrakerClient.
        target: Target temperature in Celsius.
        tool: Tool index (default 0).

    Returns:
        "ok" on success.
    """
    heater = f"extruder{'' if tool == 0 else tool}"
    return client.gcode_script(f"SET_HEATER_TEMPERATURE HEATER={heater} TARGET={target}")


def set_bed_temp(client: MoonrakerClient, target: float) -> str:
    """Set the heated bed temperature.

    Args:
        client: A connected MoonrakerClient.
        target: Target temperature in Celsius.

    Returns:
        "ok" on success.
    """
    return client.gcode_script(f"SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET={target}")


def wait_for_temps(
    client: MoonrakerClient,
    targets: dict[str, float],
    tolerance: float = 2.0,
    timeout: float = 300.0,
    poll_interval: float = 2.0,
) -> bool:
    """Wait for heaters to reach target temperatures.

    A dropped connection or an error from Klipper doesn't end the wait, because either
    can pass. A refused key does.

    Args:
        client: A connected MoonrakerClient.
        targets: Dict of heater names to target temps. The names are Klipper's object
            names, such as "extruder1" or "heater_generic chamber".
        tolerance: Acceptable deviation in degrees.
        timeout: Maximum wait time in seconds.
        poll_interval: Time between temperature polls.

    Returns:
        True if all targets were reached within the timeout. False if the printer
        answered at the end and they were not.

    Raises:
        MoonrakerAuthError: At once, if Moonraker refuses the request.
        MoonrakerError: After the timeout, if the last request failed.
    """

    def reached() -> bool:
        query: dict[str, list[str] | None] = dict.fromkeys(targets, _HEATER_FIELDS)
        temps = _parse_temperatures(client.printer_objects_query(query).get("status", {}))
        return all(
            name in temps and abs(temps[name].current - target) <= tolerance
            for name, target in targets.items()
        )

    return _wait_until(reached, timeout, poll_interval)


def _wait_until(condition: Callable[[], bool], timeout: float, poll_interval: float) -> bool:
    """Check until the condition holds. See ``wait_for_temps()`` for the errors."""
    end = time.monotonic() + timeout
    while True:
        error: MoonrakerError | None = None
        try:
            if condition():
                return True
        except MoonrakerAuthError:
            raise
        except MoonrakerError as exc:
            error = exc
        if time.monotonic() >= end:
            if error is not None:
                raise error
            return False
        time.sleep(poll_interval)


def list_gcode_files(client: MoonrakerClient, sort_by: str = "modified") -> list[dict[str, Any]]:
    """List gcode files, sorted by the specified field.

    Args:
        client: A connected MoonrakerClient.
        sort_by: Field to sort by ("modified", "size", "path").

    Returns:
        List of file dicts sorted by the requested field.
    """
    files = client.files_list(root="gcodes")
    reverse = sort_by == "modified"  # Most recent first
    return sorted(files, key=lambda f: f.get(sort_by, 0), reverse=reverse)


def upload_gcode(
    client: MoonrakerClient,
    local_path: str | Path,
    remote_path: str | None = None,
    start: bool = False,
    progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Upload a gcode file to the printer.

    Args:
        client: A connected MoonrakerClient.
        local_path: Path to the local gcode file.
        remote_path: Optional subdirectory on the printer.
        start: If True, start printing after upload.
        progress: Optional ``(bytes_sent, total_bytes)`` callback — see
            :class:`moonraker_client.ProgressCallback`.

    Returns:
        Upload response dict with item info.
    """
    return client.files_upload(local_path, path=remote_path, start_print=start, progress=progress)


def get_system_health(client: MoonrakerClient) -> dict[str, Any]:
    """Get a system health summary.

    Combines proc_stats and system_info for a quick health overview.

    Args:
        client: A connected MoonrakerClient.

    Returns:
        Dict with cpu_temp, system_uptime, memory, cpu_usage, etc.
    """
    stats = client.machine_procstats()
    info = client.machine_systeminfo()

    return {
        "cpu_temp": stats.get("cpu_temp"),
        "system_uptime": stats.get("system_uptime"),
        "system_memory": stats.get("system_memory"),
        "system_cpu_usage": stats.get("system_cpu_usage"),
        "websocket_connections": stats.get("websocket_connections"),
        "cpu_info": info.get("system_info", {}).get("cpu_info"),
    }


def restart_firmware(
    client: MoonrakerClient,
    timeout: float = 30.0,
    poll_interval: float = 2.0,
) -> bool:
    """Restart Klipper firmware and wait for it to become ready.

    A connection that drops during the restart is expected and doesn't end the wait. A
    refused key does.

    Args:
        client: A connected MoonrakerClient.
        timeout: Max seconds to wait for ready state.
        poll_interval: Seconds between status checks.

    Returns:
        True if Klipper reached ready state. False if it answered at the end of the
        timeout and was not ready.

    Raises:
        MoonrakerError: If the restart request fails. It is not sent again: after a timeout
            it may have reached the printer. Also after the timeout, if the last status
            check failed.
        MoonrakerAuthError: At once, if Moonraker refuses a request.
    """
    client.firmware_restart()
    time.sleep(poll_interval)
    return _wait_until(
        lambda: bool(client.printer_info().get("state") == "ready"), timeout, poll_interval
    )


# ---------------------------------------------------------------------------
# Async variants of key helpers
# ---------------------------------------------------------------------------


async def async_get_printer_status(client: AsyncMoonrakerClient) -> PrinterStatus:
    """Async version of get_printer_status."""
    printer_info = await client.printer_info()
    server_info = await client.server_info()
    status: dict[str, Any] = {}
    try:
        result = await client.printer_objects_query({**_HEATERS, **_PRINT_JOB})
        status = result.get("status", {})
    except MoonrakerAPIError as error:
        if not _is_klipper_not_ready(error, printer_info):
            raise
    return _parse_printer_status(printer_info, server_info, status)


async def async_get_temperatures(client: AsyncMoonrakerClient) -> dict[str, TemperatureReading]:
    """Async version of get_temperatures."""
    result = await client.printer_objects_query(_HEATERS)
    return _parse_temperatures(result.get("status", {}))


async def async_get_print_progress(client: AsyncMoonrakerClient) -> PrintProgress | None:
    """Async version of get_print_progress."""
    result = await client.printer_objects_query(_PRINT_JOB)
    return _parse_progress(result.get("status", {}))


async def async_is_printing(client: AsyncMoonrakerClient) -> bool:
    """Async version of is_printing."""
    result = await client.printer_objects_query({"print_stats": ["state"]})
    return _parse_is_printing(result.get("status", {}))
