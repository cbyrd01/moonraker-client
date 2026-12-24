"""Answers that do not come from Moonraker, and URLs that cannot be requested."""

from __future__ import annotations

import pytest
from pytest_httpx import HTTPXMock

from moonraker_client import (
    AsyncMoonrakerClient,
    MoonrakerAPIError,
    MoonrakerClient,
    MoonrakerConnectionError,
)

URL = "http://localhost:7125"


def test_html_page(httpx_mock: HTTPXMock) -> None:
    """Another web server on this address, such as the one that serves Mainsail."""
    httpx_mock.add_response(html="<html>Mainsail</html>")
    with MoonrakerClient(URL) as client, pytest.raises(MoonrakerAPIError) as caught:
        client.printer_info()
    assert caught.value.status_code == 200
    assert "text/html" in str(caught.value)


def test_redirect_names_the_target(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(status_code=301, headers={"Location": "https://printer.test/x"})
    with MoonrakerClient(URL) as client, pytest.raises(MoonrakerAPIError) as caught:
        client.printer_info()
    assert caught.value.status_code == 301
    assert "https://printer.test/x" in str(caught.value)


def test_download_does_not_return_the_body_of_a_redirect(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        status_code=302, headers={"Location": "/login"}, content=b"<html>Found</html>"
    )
    with MoonrakerClient(URL) as client, pytest.raises(MoonrakerAPIError):
        client.files_download("gcodes", "a.gcode")


async def test_async_download_does_not_return_the_body_of_a_redirect(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(status_code=302, headers={"Location": "/login"})
    async with AsyncMoonrakerClient(URL) as client:
        with pytest.raises(MoonrakerAPIError):
            await client.files_download("gcodes", "a.gcode")


@pytest.mark.parametrize("url", ["http://printer:port", "http://[::1"])
async def test_invalid_url(url: str) -> None:
    with MoonrakerClient(url) as client, pytest.raises(MoonrakerConnectionError):
        client.printer_info()
    async with AsyncMoonrakerClient(url) as async_client:
        with pytest.raises(MoonrakerConnectionError):
            await async_client.printer_info()
