# Contributing

## Development Setup

```bash
git clone https://github.com/cbyrd01/moonraker-client.git
cd moonraker-client
mise install              # uv, gitleaks and zizmor, pinned in mise.toml
uv sync                   # .venv with the locked dependencies
scripts/install-hooks.sh  # secret scan before each commit
```

Without mise, install uv yourself; `uv sync` is all the tests need.

## Running Tests

```bash
# Unit tests (no server needed)
uv run pytest tests/unit/

# Functional tests (requires a live Moonraker server)
MOONRAKER_URL=http://your-printer:7125 uv run pytest tests/functional/ --functional

# All tests
MOONRAKER_URL=http://your-printer:7125 uv run pytest tests/ --functional

# Debian 11 with its own Python 3.9 and pip (needs Docker)
scripts/test-debian11.sh
```

## Code Quality

```bash
# Lint
uv run ruff check src tests

# Format
uv run ruff format src tests

# Type check
uv run mypy
```

mypy no longer supports 3.9 as a target, so it checks against 3.10. The unit tests and ruff's `target-version` cover 3.9.

## Dependencies

`uv.lock` is committed. uv and Dependabot skip releases less than three days old. To update by hand:

```bash
uv lock --upgrade
mise upgrade --bump
mise lock
```

Python 3.9 resolves to the last release of each dependency that supports it. Newer Pythons get the current one.

## The OpenAPI spec

`openapi/openapi.yaml` is generated from Moonraker's own API docs, in the `third_party/moonraker` submodule. The submodule is pinned to a Moonraker release tag, currently `v0.11.0`.

The Python client in `src/moonraker_client/api/` was first generated from the spec and has been maintained by hand since. `tests/unit/test_spec_coverage.py` compares the two.

To move to another Moonraker release:

```bash
git submodule update --init
git -C third_party/moonraker fetch --tags
git -C third_party/moonraker checkout v0.11.0
tools/update_openapi.sh
git diff openapi/openapi.yaml
uv run pytest tests/unit/test_spec_coverage.py
```

The test fails for each new operation until it has a method or an entry in `NOT_COVERED`. It does not compare parameters, so read the spec diff for those. CI fails when the committed spec does not match the submodule.

### Viewing the API docs

`openapi/index.html` is a static Redoc viewer that renders `openapi/openapi.yaml`. To browse:

```bash
python -m http.server --directory openapi 8080
# visit http://localhost:8080/
```

No build step — Redoc loads from CDN.

## Project Structure

```
src/moonraker_client/
  __init__.py          # Public exports
  client.py            # MoonrakerClient, AsyncMoonrakerClient
  _base.py             # Response unwrapping, error mapping
  _transport.py        # HTTP + WebSocket transport
  _jsonrpc.py          # JSON-RPC 2.0 protocol
  auth.py              # Authentication handlers
  exceptions.py        # Exception hierarchy
  helpers.py           # High-level convenience functions
  models/              # Dataclass models from API schemas
  api/                 # Endpoint mixins (one per API category)
```

## Architecture

- **Mixin pattern**: Each `api/*.py` defines sync + async mixin classes. The client inherits all mixins.
- **Response unwrapping**: Moonraker wraps responses in `{"result": ...}`. The client unwraps automatically.
- **WebSocket**: Optional async-only WebSocket with JSON-RPC request/response matching and notification dispatch.
