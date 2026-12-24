"""Compare the client's methods with the operations in openapi/openapi.yaml.

After a spec update, a new operation fails the first test until it gets a method or an
entry in NOT_COVERED.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest
import yaml

from moonraker_client import AsyncMoonrakerClient, MoonrakerClient

SPEC = Path(__file__).parents[2] / "openapi" / "openapi.yaml"
HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}

# Covered without a request that `requested_operations` can find.
COVERED_ELSEWHERE = {
    ("GET", "/printer/objects/query"),  # printer_objects_query() sends the POST form
    ("POST", "/printer/objects/subscribe"),  # subscribe_objects(), over the WebSocket
}

NOT_COVERED = {
    ("POST", "/access/api_key"),
    ("POST", "/access/user"),
    ("DELETE", "/access/user"),
    ("GET", "/api/job"),
    ("GET", "/api/login"),
    ("GET", "/api/printer"),
    ("GET", "/api/printerprofiles"),
    ("GET", "/api/server"),
    ("GET", "/api/settings"),
    ("GET", "/api/version"),
    ("POST", "/api/files/local"),
    ("POST", "/api/printer/command"),
    ("POST", "/connection/register_remote_method"),
    ("POST", "/connection/send_event"),
    ("DELETE", "/debug/database/item"),
    ("POST", "/debug/notifiers/test"),
    ("GET", "/machine/device_power/status"),
    ("GET", "/machine/td1/data"),
    ("POST", "/machine/td1/reboot"),
    ("GET", "/machine/wled/strip"),
    ("GET", "/server/analysis/status"),
    ("POST", "/server/analysis/dump_config"),
    ("POST", "/server/analysis/estimate"),
    ("POST", "/server/analysis/process"),
    ("DELETE", "/server/announcements/feed"),
    ("DELETE", "/server/database/backup"),
    ("POST", "/server/database/item"),
    ("DELETE", "/server/database/item"),
    ("GET", "/server/extensions/list"),
    ("POST", "/server/extensions/request"),
    ("DELETE", "/server/history/job"),
    ("POST", "/server/mqtt/publish"),
    ("POST", "/server/mqtt/subscribe"),
    ("POST", "/server/webcams/item"),
    ("DELETE", "/server/webcams/item"),
}


def spec_operations() -> set[tuple[str, str]]:
    paths = yaml.safe_load(SPEC.read_text(encoding="utf-8"))["paths"]
    return {
        (method.upper(), path)
        for path, item in paths.items()
        for method in item
        if method.upper() in HTTP_METHODS
    }


def requested_operations(client: type) -> set[tuple[str, str]]:
    """Operations that the mixins of ``client`` request."""
    found = set()
    for cls in client.__mro__:
        if not cls.__module__.startswith("moonraker_client.api."):
            continue
        for node in ast.walk(ast.parse(inspect.getsource(cls))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr == "_request":
                method, path = node.args[:2]
                found.add((path_of(method), path_of(path)))
            elif node.func.attr == "_stream_download":
                found.add(("GET", path_of(node.args[0])))
    return found


def path_of(argument: ast.expr) -> str:
    text = ast.unparse(argument)
    if text == "_file_path(root, filename)":
        return "/server/files/{root}/{filename}"
    return text.lstrip("f").strip("'")


@pytest.mark.parametrize("client", [MoonrakerClient, AsyncMoonrakerClient])
def test_every_operation_is_accounted_for(client: type) -> None:
    covered = requested_operations(client) | COVERED_ELSEWHERE
    assert covered | NOT_COVERED == spec_operations()
    assert covered & NOT_COVERED == set()
