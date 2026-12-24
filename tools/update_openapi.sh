#!/usr/bin/env bash
# Rebuilds openapi/openapi.yaml from the docs in the moonraker submodule. The Python client is
# maintained by hand; tests/unit/test_spec_coverage.py lists operations that need a method.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [[ ! -d third_party/moonraker/docs/external_api ]]; then
    git submodule update --init third_party/moonraker
fi
uv run python openapi/scripts/generate_openapi.py
