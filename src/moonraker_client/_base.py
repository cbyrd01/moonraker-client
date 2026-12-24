"""Shared request logic and response unwrapping for Moonraker client."""

from __future__ import annotations

import re
from http.client import responses
from typing import Any

import httpx

from moonraker_client.exceptions import (
    MoonrakerAPIError,
    MoonrakerAuthError,
    MoonrakerConnectionError,
    MoonrakerTimeoutError,
)

# The line of a traceback that names one of Moonraker's own exceptions.
_MOONRAKER_ERROR = re.compile(r"^moonraker\.[\w.]+Error: ", re.MULTILINE)
# What Python puts between the exceptions of a chain.
_NEXT_EXCEPTION = re.compile(r"^(The above exception was|During handling of the above)", re.M)


def _error_details(response: httpx.Response) -> tuple[str, int | None]:
    """Get the message and Moonraker's code from an error response."""
    try:
        error = response.json()["error"]
        message, code, trace = (error.get(key) for key in ("message", "code", "traceback"))
    except Exception:
        return response.text, None
    phrase = responses.get(response.status_code, "Unknown")
    if not isinstance(message, str):
        message = phrase
    # Tornado says "Unknown" if the reason doesn't fit in the status line.
    if message in (phrase, "Unknown"):
        message = _reason_from_traceback(trace) or message
    return message, code


def _reason_from_traceback(trace: Any) -> str | None:
    """Get the text of the last Moonraker exception in a traceback.

    Moonraker after v0.11.0 sends the reason of an error only there. The message is the
    standard phrase of the status, such as "Bad Request".
    """
    if not isinstance(trace, str):
        return None
    reason = _NEXT_EXCEPTION.split(_MOONRAKER_ERROR.split(trace)[-1])[0].strip()
    if not _MOONRAKER_ERROR.search(trace) or "Traceback (most recent call last)" in reason:
        return None
    return reason or None


def unwrap_response(response: httpx.Response) -> Any:
    """Extract the result from a Moonraker API response.

    Moonraker wraps successful responses in {"result": ...} and errors in
    {"error": {"code": N, "message": "..."}}.

    Args:
        response: The httpx response to process.

    Returns:
        The unwrapped result data.

    Raises:
        MoonrakerAuthError: On 401 or 403 responses.
        MoonrakerAPIError: On other error responses, redirects and answers that are not JSON.
    """
    if response.status_code >= 400:
        message, code = _error_details(response)
        error_class = (
            MoonrakerAuthError if response.status_code in (401, 403) else MoonrakerAPIError
        )
        raise error_class(message, status_code=response.status_code, error_code=code)

    if response.status_code == 204:
        return None

    if not response.is_success:
        target = response.headers.get("location", "an unknown location")
        raise MoonrakerAPIError(
            message=f"Unexpected redirect to {target}",
            status_code=response.status_code,
        )

    try:
        body = response.json()
    except ValueError as exc:
        content_type = response.headers.get("content-type", "no content type")
        raise MoonrakerAPIError(
            message=f"The answer is not JSON ({content_type}). Is this a Moonraker server?",
            status_code=response.status_code,
        ) from exc

    # Moonraker wraps results in {"result": ...}
    if isinstance(body, dict) and "result" in body:
        return body["result"]

    return body


def handle_request_error(exc: Exception) -> None:
    """Convert httpx exceptions to moonraker_client exceptions.

    Args:
        exc: The httpx exception to convert.

    Raises:
        MoonrakerConnectionError: On connection failures.
        MoonrakerTimeoutError: On timeouts.
        MoonrakerError: On other transport errors.
    """
    if isinstance(exc, httpx.ConnectError):
        raise MoonrakerConnectionError(f"Failed to connect: {exc}") from exc
    if isinstance(exc, httpx.TimeoutException):
        raise MoonrakerTimeoutError(f"Request timed out: {exc}") from exc
    raise MoonrakerConnectionError(f"Request failed: {exc}") from exc
