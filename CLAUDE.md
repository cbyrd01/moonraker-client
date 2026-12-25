# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

`moonraker-client` is a Python client library for the Moonraker API, providing HTTP and WebSocket interfaces for controlling 3D printers running Klipper firmware. It supports both sync (`MoonrakerClient`) and async (`AsyncMoonrakerClient`) usage.

## Build & Run Commands

```bash
# Setup
mise install && uv sync && scripts/install-hooks.sh

# Unit tests (no server needed)
uv run pytest tests/unit/

# Functional tests (requires a live Moonraker server)
MOONRAKER_URL=http://your-printer:7125 uv run pytest tests/functional/ --functional

# All tests
MOONRAKER_URL=http://your-printer:7125 uv run pytest tests/ --functional

# Lint and format
uv run ruff check src tests
uv run ruff format src tests

# Type check
uv run mypy

# Regenerate the OpenAPI spec
# (requires: `git submodule update --init`)
tools/update_openapi.sh
```

## Architecture

### Package Layout

- `src/moonraker_client/client.py` - Main client classes (`MoonrakerClient`, `AsyncMoonrakerClient`)
- `src/moonraker_client/_base.py` - Response unwrapping (`{"result": ...}` -> data), error mapping
- `src/moonraker_client/_transport.py` - HTTP (httpx) + WebSocket (websockets) transport layer
- `src/moonraker_client/_jsonrpc.py` - JSON-RPC 2.0 protocol handling
- `src/moonraker_client/auth.py` - API key + Bearer JWT auth via httpx auth hooks
- `src/moonraker_client/exceptions.py` - Exception hierarchy (MoonrakerError -> APIError, AuthError, etc.)
- `src/moonraker_client/helpers.py` - High-level convenience functions (sync + async variants: get_temperatures, start_print, etc.)
- `src/moonraker_client/models/` - Dataclass models generated from OpenAPI schemas
- `src/moonraker_client/api/` - Endpoint mixin classes (one per API category). `integrations.py` and `extensions.py` are not part of the clients

### Key Patterns

- **Mixin composition**: Each `api/*.py` defines sync + async mixin classes. The client classes inherit all mixins, giving a flat `client.method()` API.
- **Response unwrapping**: Moonraker wraps all responses in `{"result": ...}`. The `_base.py:unwrap_response()` handles this automatically.
- **Generated spec, hand-written client**: the `third_party/moonraker` submodule, pinned to a release tag, supplies `docs/external_api/*.md`; `tools/update_openapi.sh` builds `openapi/openapi.yaml` from it. `api/*.py` and `models/generated.py` were generated once and are maintained by hand. `tests/unit/test_spec_coverage.py` fails when a spec operation has neither a method nor an entry in `NOT_COVERED`.
- **WebSocket is optional**: HTTP works standalone. WebSocket requires explicit `connect_websocket()` and is async-only.
- **Error handling**: Helpers let a `MoonrakerError` from a failed request through; `docs/advanced/error-handling.md` lists the exceptions. `JsonRpcError` is a `MoonrakerError` too.
- **Async helpers**: Key helpers have async variants prefixed with `async_` (e.g., `async_get_printer_status`, `async_get_temperatures`).

### Dependencies

- `httpx>=0.27` - HTTP client (sync + async)
- `websockets>=13.0` - WebSocket client
- Dev: dependency groups in `pyproject.toml`, locked in `uv.lock` with a 3-day cooldown. `[tool.uv] override-dependencies` drops the httpx pin of `pytest-httpx`.
- Tools: `uv`, `gitleaks` and `zizmor`, pinned in `mise.toml` and `mise.lock`

### Test Structure

- `tests/unit/` - Mock-based unit tests (pytest-httpx mocks)
- `tests/functional/` - Tests against a live Moonraker server (skipped without `MOONRAKER_URL` + `--functional`)
- Functional test server configured via `MOONRAKER_URL` env var

## CI / Release

### Workflows

- `.github/workflows/ci.yml` — runs on every PR and push to `main`. Unit tests on Python 3.9 to 3.15, on 3.9 with the oldest supported dependencies, and on Debian 11 arm64. Lint and mypy run once, on the Python in `.python-version`. A gitleaks scan of the full history and a zizmor audit of the workflows. A check that the committed spec matches the submodule. Functional tests are not run in CI.
- `.github/workflows/release.yml` — triggered on `v*.*.*` tag push (and `workflow_dispatch` for TestPyPI-only dry-runs). Three jobs: `build` (sdist + wheel via `uv build`) → `publish-testpypi` → `publish-pypi`. The PyPI job is gated on a tag ref, so manual dispatch can never reach prod PyPI.

### PyPI Trusted Publishing (OIDC — no API tokens)

Publishing is configured via [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/) — short-lived OIDC credentials minted by GitHub per job. No long-lived API tokens live in the repo or anywhere else.

Configured on both `pypi.org` and `test.pypi.org` (separate accounts) under *Your projects → Publishing*:

| Field | Value |
| --- | --- |
| Project name | `moonraker-client` |
| Owner | `cbyrd01` |
| Repository | `moonraker-client` |
| Workflow | `release.yml` |
| Environment | `pypi` (prod) / `testpypi` (test) |

GitHub environments (*Settings → Environments*):

- `testpypi` — no restrictions.
- `pypi` — required reviewer (cbyrd01); deployment refs restricted to `v*.*.*` tags on branch `main`.

Attestations (PEP 740) are emitted automatically by `pypa/gh-action-pypi-publish`; no separate Sigstore step.

### Cutting a release

1. Bump the version in **both** places (they must match; the build job verifies this):
   - `pyproject.toml` → `[project] version = "X.Y.Z"`
   - `src/moonraker_client/__init__.py` → `__version__ = "X.Y.Z"`
2. Run `uv lock` and date the entry in `docs/changelog.md`. Commit: `release: vX.Y.Z`.
3. Tag and push:
   ```bash
   git tag vX.Y.Z
   git push origin main
   git push origin vX.Y.Z
   ```
4. GitHub Actions runs `build` → `publish-testpypi` automatically.
5. Approve the `pypi` environment deployment in the Actions UI. The `publish-pypi` job will then upload to PyPI.
6. Verify at <https://pypi.org/project/moonraker-client/>.

To smoke-test the release pipeline without cutting a real release, run `release.yml` via *Actions → Release → Run workflow*. This publishes to TestPyPI only; the PyPI job is skipped because there's no tag ref.
