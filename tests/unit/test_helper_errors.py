"""Helpers report a failed request. False, {} and None are answers from the printer."""

from __future__ import annotations

import inspect
from typing import Any, Callable
from unittest.mock import AsyncMock, MagicMock

import pytest

from moonraker_client import JsonRpcError, MoonrakerError, helpers
from moonraker_client.exceptions import (
    MoonrakerAPIError,
    MoonrakerAuthError,
    MoonrakerConnectionError,
    MoonrakerTimeoutError,
)

ERRORS = [
    MoonrakerConnectionError("refused"),
    MoonrakerTimeoutError("no answer"),
    MoonrakerAuthError("Unauthorized", status_code=401),
    MoonrakerAPIError("Klippy Host not connected", status_code=503),
]


async def call(name: str, client: Any) -> Any:
    """Call a helper, or its async version, and return its result."""
    result = getattr(helpers, name)(client)
    return await result if inspect.isawaitable(result) else result


def make_client(name: str) -> Any:
    return AsyncMock() if name.startswith("async_") else MagicMock()


QUERIES = ["get_temperatures", "is_printing", "get_print_progress"]
QUERIES += [f"async_{name}" for name in QUERIES]
STATUS = ["get_printer_status", "async_get_printer_status"]


@pytest.mark.parametrize("error", ERRORS, ids=lambda error: type(error).__name__)
@pytest.mark.parametrize("name", QUERIES)
async def test_failed_query_is_raised(name: str, error: MoonrakerError) -> None:
    client = make_client(name)
    client.printer_objects_query.side_effect = error
    with pytest.raises(type(error)):
        await call(name, client)


@pytest.mark.parametrize("error", ERRORS, ids=lambda error: type(error).__name__)
@pytest.mark.parametrize("name", STATUS)
async def test_status_of_a_ready_printer_is_complete_or_raises(
    name: str, error: MoonrakerError
) -> None:
    client = make_client(name)
    client.printer_info.return_value = {"state": "ready"}
    client.server_info.return_value = {}
    client.printer_objects_query.side_effect = error
    with pytest.raises(type(error)):
        await call(name, client)


@pytest.mark.parametrize("name", STATUS)
async def test_status_shows_why_klipper_is_not_ready(name: str) -> None:
    """Klipper can't answer the query after a config error, but it says what is wrong."""
    client = make_client(name)
    client.printer_info.return_value = {"state": "error", "state_message": "Unknown pin PZ9"}
    client.server_info.return_value = {"klippy_state": "error"}
    client.printer_objects_query.side_effect = MoonrakerAPIError("no method", status_code=404)
    status = await call(name, client)
    assert status.state_message == "Unknown pin PZ9"
    assert status.temperatures == {}
    assert status.filename is None


@pytest.mark.parametrize("name", STATUS)
@pytest.mark.parametrize("error", [ERRORS[0], ERRORS[1], ERRORS[2]])
async def test_status_raises_other_errors_in_any_state(name: str, error: MoonrakerError) -> None:
    client = make_client(name)
    client.printer_info.return_value = {"state": "error"}
    client.server_info.return_value = {}
    client.printer_objects_query.side_effect = error
    with pytest.raises(type(error)):
        await call(name, client)


Wait = Callable[[Any], bool]


def wait_for_temps(client: Any) -> bool:
    return helpers.wait_for_temps(client, {"extruder": 200}, timeout=0.05, poll_interval=0.01)


def restart_firmware(client: Any) -> bool:
    return helpers.restart_firmware(client, timeout=0.05, poll_interval=0.01)


def answer_with(client: Any, answers: Any) -> None:
    client.printer_info.side_effect = answers
    client.printer_objects_query.side_effect = answers


READY = {"state": "ready", "status": {"extruder": {"temperature": 200.0}}}
NOT_YET = {"state": "startup", "status": {"extruder": {"temperature": 20.0}}}


@pytest.mark.parametrize("wait", [wait_for_temps, restart_firmware])
class TestWaiting:
    @pytest.mark.parametrize("error", [ERRORS[0], ERRORS[1], ERRORS[3]])
    def test_a_dropped_connection_is_waited_out(self, wait: Wait, error: MoonrakerError) -> None:
        client = MagicMock()
        answer_with(client, [error, NOT_YET, READY])
        assert wait(client) is True

    def test_a_refused_key_is_raised_at_once(self, wait: Wait) -> None:
        client = MagicMock()
        answer_with(client, [ERRORS[2], READY])
        with pytest.raises(MoonrakerAuthError):
            wait(client)

    def test_false_means_that_the_printer_answered(self, wait: Wait) -> None:
        client = MagicMock()
        answer_with(client, lambda *args: NOT_YET)
        assert wait(client) is False

    def test_an_unreachable_printer_is_raised_at_the_end(self, wait: Wait) -> None:
        client = MagicMock()
        answer_with(client, MoonrakerConnectionError("refused"))
        with pytest.raises(MoonrakerConnectionError):
            wait(client)
        assert client.printer_info.call_count + client.printer_objects_query.call_count > 1


def test_json_rpc_error_is_a_moonraker_error() -> None:
    error = JsonRpcError(-32601, "Method not found", {"a": 1})
    assert isinstance(error, MoonrakerError)
    assert (error.code, error.message, error.data) == (-32601, "Method not found", {"a": 1})
    assert str(error) == "JSON-RPC error -32601: Method not found"
