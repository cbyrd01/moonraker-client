# OpenAPI

`openapi.yaml` is the OpenAPI 3.1 specification for the Moonraker API. It is generated — do not hand-edit.

## Pipeline

```
third_party/moonraker/docs/external_api/*.md   (submodule, Arksine/moonraker)
        │
        ▼
openapi/scripts/generate_openapi.py
        │
        ▼
openapi/openapi.yaml                           (committed artifact)
```

## Regenerating

```bash
git submodule update --init
tools/update_openapi.sh
```

The Python client is maintained by hand. See `docs/contributing.md` for how a spec change reaches it.

## Contents

- `openapi.yaml` — the spec (OpenAPI 3.1.0)
- `index.html` — Redoc viewer; open directly in a browser to render `openapi.yaml`
- `scripts/` — generator that parses markdown API docs into the spec
- `tests/` — conformance tests that exercise a live Moonraker against the spec (not run by default). They only run against the printer named in `MOONRAKER_TEST_URL`; see [what they do to it](../docs/contributing.md#what-the-live-tests-do-to-the-printer)

## Viewing

```bash
# Serve openapi/ over HTTP and open index.html in a browser
python -m http.server --directory openapi 8080
# then visit http://localhost:8080/
```

`index.html` is a static Redoc viewer — it loads Redoc from CDN and renders `./openapi.yaml`. No build step required.
