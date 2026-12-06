# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A single-user, offline-first local library ("Propagenza Library") for a 3D-print shop's listing assets: STL models, photos and listing identity for **Physical objects** and **Digital downloads**. The question it should answer: *"Someone wants Modern Vase 3. Where is everything I need to make it?"* `README.md` is the architecture and feature plan. Most of it, including file revisions, mold calculators, website handoff prompts, MCP lookups, printer submission and backups, is **not built yet**. Check the code before you assume a feature exists. The README's "Decision sequence" holds the acceptance checks for later milestones.

**`docs/decisions.md` overrides the README** wherever they differ. It holds the owner's interview answers, for example: no revision history (a new STL replaces the old one, which goes to the Trash), no printer sending, calculators that use the owner's `forma` engine, and an "Update site" prompt per item. It also lists the agreed build order.

## Running

```bash
./Launch.command                 # creates .venv, installs app/requirements.txt when it changes, starts the server, opens the browser
.venv/bin/python -m app.server --no-browser --port 8766 --library /tmp/some-library   # disposable library for testing
PROPAGENZA_SLICER=BambuStudio ./Launch.command   # "Open in default slicer" uses this app instead of the .stl file association
PROPAGENZA_WHEELHOUSE=/path/to/wheels ./Launch.command   # offline install from local wheels
```

The server listens only on `127.0.0.1:8765`. It takes an exclusive `fcntl` lock on `<library>/.lock`, so a second server can't open the same library. When the server for that library is already running, the launcher just reopens the browser. There is no linter or build step.

## Tests

```bash
.venv/bin/python -m pip install -r requirements-dev.txt   # once: pytest + httpx (dev only; app/requirements.txt stays runtime-only)
.venv/bin/python -m pytest                                 # whole suite, ~3 s
.venv/bin/python -m pytest tests/test_catalog.py -k search # one area
```

`tests/test_catalog.py` covers the business rules in `Catalog` (numbering, idempotent imports, Both/counterpart, photos and duplicates, cover rules, search ranking, crash reconcile). `tests/test_server.py` covers the HTTP layer with FastAPI's `TestClient` (request guard, JSON `detail` errors, library lock). Every test builds its own library under pytest's `tmp_path`; never point a test at `local/`. `TestClient` must use `base_url="http://127.0.0.1:<port>"` or the Host guard returns 403. Shared helpers (`stl_bytes`, `photo_bytes`, the `shop` fixture) are in `tests/conftest.py`. The frontend is plain ES modules served as-is, with Three.js vendored under `app/static/vendor/` and loaded through an import map, so nothing is fetched from a CDN.

Use a separate `--library` directory for experiments. `local/` holds the owner's real catalog and files, and git ignores it (`/local/` must stay in `.gitignore`).

## Architecture

- `app/server.py`: FastAPI routes and macOS actions (`/usr/bin/open`, `open -R`, `open -a $PROPAGENZA_SLICER`). It is a thin layer: all reads and writes go through `Catalog`. A `CatalogError(message, status)` becomes a JSON `{"detail": ...}` response, and the UI shows `detail` to the owner. Write those messages as plain instructions for the owner.
- **Request guard middleware.** It rejects a request whose `Host` is not `127.0.0.1:<port>`/`localhost:<port>`. A non-GET request must also carry `X-Propagenza-Request: library` and a same-origin (or absent) `Origin`. `app/static/library.js`'s fetch helper adds that header, and any new client (e.g. curl or a future MCP server talking over HTTP) must send it too. Uploads are capped at 512 MB.
- `app/catalog.py`: the storage layer and all business rules. SQLite at `<library>/catalog.sqlite` in WAL mode, with `foreign_keys` on. Use `Catalog.write()` (a `BEGIN IMMEDIATE` transaction) for every change and `Catalog.read()` for queries.
- `app/schema.sql`: `PRAGMA user_version = 1`. `initialize()` applies it to an empty DB and refuses any other version. A schema change needs a version bump plus a migration path in `initialize()`.

### Data model
`collections` (one level of nesting; `highest_number` per collection) → `designs` (one per imported STL; `name = "<Collection> <number>"`, stable ID) → `listings` (at most one `physical` and one `digital` per design, each with its own title/SKU/aliases/cover) and `files` (roles `model`, `raw`, `ready`; the model belongs to the design, photos to a listing). `activity` is written **in the same transaction** as each change (`Catalog.log`).

### Invariants to preserve
- **Collection numbering.** The import reserves `highest_number + 1` inside the write transaction. The client sends `expected_number`, and a mismatch is a 409, so the filename the owner previewed is the one saved. Deleted numbers leave gaps and are never reused.
- **Idempotent imports.** Each import sends a client-generated `import_key`. A retry with the same key and the same `import_signature` (collection, kind, original name, sha256) returns the existing listing. The same key with different inputs is a 409.
- **Verified copies.** `stage()` streams the upload to `staging/<id>.part`, fsyncs it and re-hashes it. `save_file()` writes a JSON journal naming the destination, then hard-links (`os.link`) the staged file into place under a non-colliding name (`name-2.ext`, …) and inserts the `files` row. On startup, `reconcile()` removes linked copies that never got a catalog row, along with leftover staging files. Keep this order: copy, verify, link, commit.
- **Paths.** Store paths relative to the library root, and resolve them with `Catalog.path()`, which rejects anything outside the root. The layout is `projects/models/<slug>-<design_id>/<Collection N>.stl` and `projects/<project-slug>/<slug>-<listing_id>/photos/{raw,ready}/`.
- **Photo duplicates.** These are exact matches on SHA-256 and size, confirmed by re-hashing the file on disk. A match in the same listing and role returns `already present`. Matches elsewhere still save, and the response reports them in `matches`.
- **Preview rule.** Only physical listings take a cover, chosen from their own `ready` photos. The digital preview always shows the STL render.
- **Search** (`Catalog.search`) ranks results in Python over title, design name, SKU, comma/newline-separated aliases and the original filename. An exact title ranks first, then an exact field, then a phrase match (numbers are not matched by prefix: "vase 3" ≠ "vase 31"), then a match on all tokens. Comparison uses casefolded NFC text.

### Frontend
`app/static/index.html`, `library.js` (all UI state and API calls) and `model-viewer.js` (Three.js STL viewer) make up the interface. `library.css` follows the visual style in `docs/sunny-card-theatre.md`: sun yellow `#ffdb5b`, charcoal `#202020`, DM Sans, 16px control radius and 24px panel radius. Keep new UI within those tokens.
