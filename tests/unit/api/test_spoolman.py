"""Unit tests for the Spoolman and notifier endpoints."""

from __future__ import annotations

import json

import pytest
from pytest_httpx import HTTPXMock

from moonraker_client import AsyncMoonrakerClient, MoonrakerClient

URL = "http://localhost:7125"


def sent(httpx_mock: HTTPXMock) -> tuple[str, str, object]:
    request = httpx_mock.get_request()
    assert request is not None
    return request.method, request.url.path, json.loads(request.content or b"null")


class TestSpoolman:
    def test_status(self, httpx_mock: HTTPXMock) -> None:
        httpx_mock.add_response(json={"result": {"spoolman_connected": True, "spool_id": 2}})
        with MoonrakerClient(URL) as client:
            assert client.server_spoolman_status()["spool_id"] == 2
        assert sent(httpx_mock) == ("GET", "/server/spoolman/status", None)

    def test_get_spool_id(self, httpx_mock: HTTPXMock) -> None:
        httpx_mock.add_response(json={"result": {"spool_id": 2}})
        with MoonrakerClient(URL) as client:
            assert client.server_spoolman_get_spool_id() == {"spool_id": 2}
        assert sent(httpx_mock) == ("GET", "/server/spoolman/spool_id", None)

    @pytest.mark.parametrize(("spool_id", "body"), [(1, {"spool_id": 1}), (None, {})])
    def test_set_spool_id(
        self, httpx_mock: HTTPXMock, spool_id: int | None, body: dict[str, int]
    ) -> None:
        """Moonraker clears the spool when spool_id is absent. It cannot convert a null."""
        httpx_mock.add_response(json={"result": {"spool_id": spool_id}})
        with MoonrakerClient(URL) as client:
            client.server_spoolman_set_spool_id(spool_id)
        assert sent(httpx_mock) == ("POST", "/server/spoolman/spool_id", body)

    def test_proxy_sends_the_body(self, httpx_mock: HTTPXMock) -> None:
        httpx_mock.add_response(json={"result": {"response": {"id": 2}, "error": None}})
        with MoonrakerClient(URL) as client:
            client.server_spoolman_proxy(
                "POST", "/v1/spool", query="a=1", body={"filament_id": 1}, use_v2_response=True
            )
        assert sent(httpx_mock) == (
            "POST",
            "/server/spoolman/proxy",
            {
                "request_method": "POST",
                "path": "/v1/spool",
                "query": "a=1",
                "body": {"filament_id": 1},
                "use_v2_response": True,
            },
        )

    def test_proxy_leaves_out_what_is_not_given(self, httpx_mock: HTTPXMock) -> None:
        httpx_mock.add_response(json={"result": []})
        with MoonrakerClient(URL) as client:
            client.server_spoolman_proxy("GET", "/v1/spool")
        assert sent(httpx_mock)[2] == {
            "request_method": "GET",
            "path": "/v1/spool",
            "use_v2_response": False,
        }

    async def test_async(self, httpx_mock: HTTPXMock) -> None:
        httpx_mock.add_response(json={"result": {}}, is_reusable=True)
        async with AsyncMoonrakerClient(URL) as client:
            await client.server_spoolman_status()
            await client.server_spoolman_get_spool_id()
            await client.server_spoolman_set_spool_id(None)
            await client.server_spoolman_proxy("POST", "/v1/spool", body={"filament_id": 1})
        requests = httpx_mock.get_requests()
        assert [(r.method, r.url.path) for r in requests] == [
            ("GET", "/server/spoolman/status"),
            ("GET", "/server/spoolman/spool_id"),
            ("POST", "/server/spoolman/spool_id"),
            ("POST", "/server/spoolman/proxy"),
        ]
        assert json.loads(requests[2].content) == {}
        assert json.loads(requests[3].content)["body"] == {"filament_id": 1}


class TestNotifiers:
    def test_list(self, httpx_mock: HTTPXMock) -> None:
        httpx_mock.add_response(json={"result": {"notifiers": [{"name": "print_start"}]}})
        with MoonrakerClient(URL) as client:
            assert client.server_notifiers_list()["notifiers"][0]["name"] == "print_start"
        assert sent(httpx_mock) == ("GET", "/server/notifiers/list", None)

    async def test_async_list(self, httpx_mock: HTTPXMock) -> None:
        httpx_mock.add_response(json={"result": {"notifiers": []}})
        async with AsyncMoonrakerClient(URL) as client:
            assert await client.server_notifiers_list() == {"notifiers": []}
        assert sent(httpx_mock) == ("GET", "/server/notifiers/list", None)
