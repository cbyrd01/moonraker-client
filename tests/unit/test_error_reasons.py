"""Moonraker after v0.11.0 sends "Bad Request" and puts the reason in the traceback only."""

from __future__ import annotations

import sys
import traceback
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from moonraker_client import (
    AsyncMoonrakerClient,
    MoonrakerAPIError,
    MoonrakerAuthError,
    MoonrakerClient,
)

URL = "http://localhost:7125"
RANGE = "Requested temperature (9999.0) out of range (0.0:250.0)"


class ServerError(Exception):
    """Stands in for the class in moonraker/utils/exceptions.py. Its name ends up in the text."""

    __module__ = "moonraker.utils.exceptions"


class InvalidCredentialError(ServerError):
    __module__ = "moonraker.utils.exceptions"


class CORSError(ServerError):
    __module__ = "moonraker.utils.exceptions"


class HTTPError(Exception):
    __module__ = "tornado.web"


def format_active_exception() -> str:
    """The expression in write_error() in moonraker/components/application.py."""
    return "\n".join(traceback.format_exception(*sys.exc_info()))


def body(status: int, message: Any, error: Exception, wrapper: Exception | None = None) -> Any:
    """The answer to a request that raised ``error``.

    v0.11.0 raises an HTTPError from it, the ``wrapper``. Later versions don't.
    """
    try:
        try:
            raise error
        except ServerError as exc:
            if wrapper is None:
                raise
            raise wrapper from exc
    except Exception:
        trace = format_active_exception()
    return {"error": {"code": status, "message": message, "traceback": trace}}


def message_for(httpx_mock: HTTPXMock, status: int, answer: Any) -> str:
    httpx_mock.add_response(status_code=status, json=answer)
    with MoonrakerClient(URL) as client, pytest.raises(MoonrakerAPIError) as caught:
        client.gcode_script("M104 S9999")
    assert caught.value.status_code == status
    assert isinstance(str(caught.value), str)
    assert isinstance(caught.value, MoonrakerAuthError) is (status in (401, 403))
    return caught.value.message


@pytest.mark.parametrize(
    ("status", "phrase", "error"),
    [
        (400, "Bad Request", ServerError(RANGE)),
        (404, "Not Found", ServerError("Metadata not available for <a.gcode>")),
        (503, "Service Unavailable", ServerError("Klippy Host not connected")),
        (401, "Unauthorized", InvalidCredentialError("Invalid API Key")),
        (401, "Unauthorized", ServerError("Unauthorized Host domain")),
        (403, "Forbidden", CORSError("Cross Origin Requests Forbidden")),
        (400, "Bad Request", ServerError("Error on 'M104':\n\nsecond line")),
    ],
)
def test_reason_from_the_traceback(
    httpx_mock: HTTPXMock, status: int, phrase: str, error: Exception
) -> None:
    assert message_for(httpx_mock, status, body(status, phrase, error)) == str(error)


async def test_async_client(httpx_mock: HTTPXMock) -> None:
    answer = body(400, "Bad Request", ServerError(RANGE))
    httpx_mock.add_response(status_code=400, json=answer)
    async with AsyncMoonrakerClient(URL) as client:
        with pytest.raises(MoonrakerAPIError) as caught:
            await client.gcode_script("M104 S9999")
    assert caught.value.message == RANGE


def test_download(httpx_mock: HTTPXMock) -> None:
    answer = body(404, "Not Found", ServerError("File does not exist"))
    httpx_mock.add_response(status_code=404, json=answer)
    with MoonrakerClient(URL) as client, pytest.raises(MoonrakerAPIError) as caught:
        client.files_download("gcodes", "a.gcode")
    assert caught.value.message == "File does not exist"


def test_v0_11_0_lost_the_reason_of_some_errors(httpx_mock: HTTPXMock) -> None:
    """It raised HTTPError(status, text) for them. The text is only logged."""
    wrapper = HTTPError("HTTP 401: Unauthorized (Invalid API Key)")
    answer = body(401, "Unauthorized", ServerError("Invalid API Key"), wrapper)
    assert message_for(httpx_mock, 401, answer) == "Invalid API Key"


def test_reason_that_does_not_fit_in_a_status_line(httpx_mock: HTTPXMock) -> None:
    """Tornado replaces a reason with a line break by "Unknown"."""
    reason = "first line\nsecond line"
    answer = body(400, "Unknown", ServerError(reason), HTTPError(f"HTTP 400: {reason}"))
    assert message_for(httpx_mock, 400, answer) == reason


def test_a_message_from_moonraker_stays(httpx_mock: HTTPXMock) -> None:
    answer = body(400, "The message", ServerError("The traceback"), HTTPError("x"))
    assert message_for(httpx_mock, 400, answer) == "The message"


def nested() -> str:
    try:
        raise ServerError("Traceback (most recent call last):\n  File x")
    except ServerError:
        return format_active_exception()


@pytest.mark.parametrize(
    "trace",
    [
        None,
        "",
        42,
        ["moonraker.utils.exceptions.ServerError: list"],
        "not a traceback",
        "moonraker.utils.exceptions.ServerError\n",  # raised without a text
        "moonraker.utils.exceptions.ServerError:  \n",
        '  File "x.py", line 1, in f\n    moonraker.utils.exceptions.ServerError: source\n',
        "Traceback (most recent call last):\n\nKeyError: 'x'\n",
        nested(),
    ],
)
@pytest.mark.parametrize(("status", "phrase"), [(400, "Bad Request"), (401, "Unauthorized")])
def test_unclear_traceback(httpx_mock: HTTPXMock, status: int, phrase: str, trace: Any) -> None:
    answer = {"error": {"code": status, "message": phrase, "traceback": trace}}
    assert message_for(httpx_mock, status, answer) == phrase


@pytest.mark.parametrize("message", [None, 7])
def test_no_message(httpx_mock: HTTPXMock, message: Any) -> None:
    """The whole answer used to become the message, traceback included."""
    answer = body(400, message, KeyError("x"))
    if message is None:
        del answer["error"]["message"]
    assert message_for(httpx_mock, 400, answer) == "Bad Request"


def test_status_without_a_standard_phrase(httpx_mock: HTTPXMock) -> None:
    answer = body(499, "Unknown", ServerError("Reason"))
    assert message_for(httpx_mock, 499, answer) == "Reason"
