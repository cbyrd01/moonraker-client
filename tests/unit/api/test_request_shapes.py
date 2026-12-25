"""Requests whose shape Moonraker is strict about, checked on both clients.

The expected shapes come from Moonraker's source, v0.8.0 to v0.11.0-28.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from moonraker_client import AsyncMoonrakerClient, MoonrakerClient

URL = "http://localhost:7125"
Call = Callable[..., Any]


@pytest.fixture(params=["sync", "async"])
def call(request: pytest.FixtureRequest) -> Call:
    """Call a client method by name, on the sync or the async client."""

    def call_sync(name: str, *args: Any, **kwargs: Any) -> Any:
        with MoonrakerClient(URL) as client:
            return getattr(client, name)(*args, **kwargs)

    def call_async(name: str, *args: Any, **kwargs: Any) -> Any:
        async def run() -> Any:
            async with AsyncMoonrakerClient(URL) as client:
                return await getattr(client, name)(*args, **kwargs)

        # Not asyncio.run(), which unsets the event loop that other tests rely on in 3.9.
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(run())
        finally:
            loop.close()

    return call_sync if request.param == "sync" else call_async


def sent(httpx_mock: HTTPXMock) -> tuple[str, str, Any]:
    """Method, raw path with query, and JSON body of the one request that was sent."""
    (request,) = httpx_mock.get_requests()
    return request.method, request.url.raw_path.decode(), json.loads(request.content or b"null")


@pytest.mark.parametrize("action", ["on", "off", "toggle"])
def test_power_device_set(call: Call, httpx_mock: HTTPXMock, action: str) -> None:
    httpx_mock.add_response(json={"result": {"printer": "on"}})
    assert call("power_device_set", "printer", action) == {"printer": "on"}
    assert sent(httpx_mock) == (
        "POST",
        "/machine/device_power/device",
        {"device": "printer", "action": action},
    )


@pytest.mark.parametrize("action", ["on", "off", "toggle"])
def test_wled_names_the_strip_as_a_key(call: Call, httpx_mock: HTTPXMock, action: str) -> None:
    httpx_mock.add_response(json={"result": {"lights": {"status": "on"}}})
    call(f"wled_{action}", "lights")
    assert sent(httpx_mock) == ("POST", f"/machine/wled/{action}", {"lights": None})


@pytest.mark.parametrize(
    "options", [{"preset": 3}, {"brightness": 200}, {"preset": 3, "brightness": 200}]
)
def test_wled_on_with_options_uses_the_strip_endpoint(
    call: Call, httpx_mock: HTTPXMock, options: dict[str, int]
) -> None:
    """/machine/wled/on takes strip names only."""
    httpx_mock.add_response(json={"result": {"lights": {"status": "on"}}})
    call("wled_on", "lights", **options)
    assert sent(httpx_mock) == (
        "POST",
        "/machine/wled/strip",
        {"strip": "lights", "action": "on", **options},
    )


def test_wled_status_of_one_strip(call: Call, httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json={"result": {"lights": {"status": "on"}}})
    assert call("wled_status", "lights") == {"lights": {"status": "on"}}
    assert sent(httpx_mock) == ("GET", "/machine/wled/status?lights=", None)


def test_wled_status_of_all_strips(call: Call, httpx_mock: HTTPXMock) -> None:
    """/machine/wled/status refuses a request without a name."""
    httpx_mock.add_response(json={"result": {"strips": {"lights": {"status": "on"}}}})
    assert call("wled_status") == {"lights": {"status": "on"}}
    assert sent(httpx_mock) == ("GET", "/machine/wled/strips", None)


def test_sensors_info_of_all_sensors(call: Call, httpx_mock: HTTPXMock) -> None:
    """/server/sensors/info requires a name."""
    httpx_mock.add_response(json={"result": {"sensors": {"room": {"type": "mqtt"}}}})
    assert call("sensors_info") == {"room": {"type": "mqtt"}}
    assert sent(httpx_mock) == ("GET", "/server/sensors/list", None)


def test_login_leaves_the_source_to_the_server(call: Call, httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json={"result": {}})
    call("access_login", "user", "secret")
    assert sent(httpx_mock)[2] == {"username": "user", "password": "secret"}


@pytest.mark.parametrize("method", ["server_logs_rollover", "server_database_backup"])
def test_optional_names_are_left_out(call: Call, httpx_mock: HTTPXMock, method: str) -> None:
    httpx_mock.add_response(json={"result": {}})
    call(method)
    assert sent(httpx_mock)[2] in (None, {})


NAME = "50% [pla] #2?.gcode"
QUOTED = "/server/files/gcodes/sub/50%25%20%5Bpla%5D%20%232%3F.gcode"


def test_delete_quotes_the_name(call: Call, httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json={"result": {}})
    call("files_delete", "gcodes", f"sub/{NAME}")
    assert sent(httpx_mock) == ("DELETE", QUOTED, None)


def test_download_quotes_the_name(call: Call, httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(content=b"G28\n")
    assert call("files_download", "gcodes", f"sub/{NAME}") == b"G28\n"
    assert sent(httpx_mock) == ("GET", QUOTED, None)


@pytest.mark.parametrize("log", ["klippy", "moonraker"])
def test_logs_are_returned_as_bytes(call: Call, httpx_mock: HTTPXMock, log: str) -> None:
    httpx_mock.add_response(content=b"Start printer at ...\n")
    assert call(f"files_{log}_log") == b"Start printer at ...\n"
    assert sent(httpx_mock) == ("GET", f"/server/files/{log}.log", None)
