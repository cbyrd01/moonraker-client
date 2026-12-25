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

### What the live tests do to the printer

`tests/functional/` runs against `MOONRAKER_URL`, with `MOONRAKER_API_KEY` if it is set. Without both `MOONRAKER_URL` and `--functional` they are skipped.

- Heat: `test_helpers.py::TestSetTemperature` sets the hotend to 50 °C and the bed to 40 °C, then both to 0.
- Everything else only reads. Nothing moves, prints, restarts or deletes.

`openapi/tests/` compares a live printer with the spec. It runs against `MOONRAKER_TEST_URL`, a separate variable because these tests change the printer and don't undo everything. Use a test printer.

- Move and print: `test_04_print_lifecycle.py` homes, moves within 50 mm and pauses, resumes and cancels the print. It doesn't heat.
- Emergency stop and restart: `test_17_recoverable_ops.py` sends an emergency stop, two firmware restarts and a Klipper restart.
- Delete or replace data that was there before:
  - `test_05_state_queries.py` empties the job queue.
  - `test_12_history_ops.py` deletes the oldest job and resets the totals.
  - `test_13_database_advanced.py` backs up, compacts and restores the database.
  - `test_14_auth_lifecycle.py` replaces the API key.
- Delete only what they create: files (`03`, `04`, `05`, `15`), a webcam (`11`), database entries (`05`, `13`) and a user (`14`).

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
