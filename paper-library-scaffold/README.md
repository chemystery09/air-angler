# Paper library scaffold

Local academic paper research library described in
`paper-library-requirements.md`. Capture-to-index is implemented and tested
end to end (browser capture -> local listener -> acquisition -> extraction
-> indexing); the dashboard and Q&A harness are not yet built.

## Layout

```
paper-library-scaffold/
  schema.sql                    # catalog.db schema (source of truth for structure, not data)
  requirements.txt              # Python deps (see note in the file re: CPU-only torch)
  scripts/
    init_db.py                  # creates library/index/catalog.db from schema.sql
    rebuild_index.py            # walks sidecars + projects.yaml + audit log -> catalog.db
  lib/
    acquisition.py              # DOI metadata (Crossref) + dedupe + meta.yaml/source.pdf
    extraction.py                # PyMuPDF: page-anchored extracted.md + figure crops
    chunking.py                  # extracted.md -> page-anchored retrieval chunks
    embeddings.py                # local sentence-transformers, on-disk cache by text hash
  listener/
    server.py                   # localhost-only capture HTTP server (manual start)
  extension/                    # Firefox WebExtension: one-click capture button
    manifest.json
    publishers.js               # Wiley / Science / Nature / ACS detection (unit tested)
    content-script.js
    background.js
    test/publishers.test.js     # node extension/test/publishers.test.js
  library/
    papers/                     # one directory per paper, created at ingest time
    index/
      catalog.db                # rebuildable cache — generated, not source of truth
      embeddings_cache.npz       # chunk-text-hash -> embedding, avoids re-embedding on rebuild
    audit/                      # append-only *.jsonl, one entry per agentic action
    organization/
      projects.yaml             # project/subtopic/tag structure + paper memberships
    intake/                     # drop zone for manually supplied PDFs
  examples/
    meta.yaml.example           # template for each paper's metadata sidecar
```

## The core rule: plain files are truth, the database is a cache

Everything in `library/index/catalog.db` is derived from:

- `library/papers/<paper_id>/meta.yaml` — one sidecar per paper
- `library/organization/projects.yaml` — project/subtopic/tag structure and memberships
- `library/audit/*.jsonl` — the append-only audit log

`catalog.db` can be deleted and rebuilt from those at any time (`python3
scripts/rebuild_index.py`). Never write something to the database that
doesn't also exist in one of those files — that's what keeps the whole
system durable and inspectable (NFR-3, NFR-5).

## Getting started

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install --index-url https://download.pytorch.org/whl/cpu torch
pip install -r requirements.txt

python3 scripts/init_db.py          # creates an empty catalog.db from schema.sql
python3 listener/server.py          # start the local capture listener (manual, per session)
```

Then in Firefox: `about:debugging#/runtime/this-firefox` -> **Load
Temporary Add-on…** -> select `extension/manifest.json`. Open a paper on
Wiley/Science/Nature/ACS and click the toolbar button. See
`extension/README.md` for the full manual test procedure and known
limitations.

## What's here vs. what's next

Built and tested:
- Directory layout + full `catalog.db` schema (§5.1)
- **Acquisition** (`lib/acquisition.py`): Crossref DOI metadata lookup,
  dedupe on DOI, `meta.yaml`/`source.pdf` writing — tested against real
  DOIs (including duplicate and not-found cases)
- **Extraction** (`lib/extraction.py`): PyMuPDF page-anchored text +
  figure/table cropping — tested against a real 15-page PDF (correct page
  anchors, correctly captioned figure crops)
- **Indexing** (`scripts/rebuild_index.py`, `lib/chunking.py`,
  `lib/embeddings.py`): populates every `catalog.db` table from the plain
  files, with a local sentence-transformer + on-disk embedding cache so
  re-running after adding one paper doesn't re-embed the rest (NFR-4) —
  tested against two real captured papers, FTS5 and embeddings verified
- **Local listener** (`listener/server.py`): localhost-only Flask server
  running the same capture -> extract -> index pipeline behind `POST
  /capture` — tested end to end via curl (captured, duplicate,
  missing-identifier, missing-PDF, CORS preflight all verified)
- **Firefox extension** (`extension/`): manifest passes `web-ext lint`
  clean; publisher detection logic for all four v1 platforms
  (Wiley/Science/Nature/ACS) unit-tested under Node (9/9 passing). The
  browser-runtime half (toolbar state, live fetch against a real publisher
  page) has **not** been exercised — no Firefox available in this
  environment — see `extension/README.md` for the manual test procedure to
  run before relying on it day to day.

- **Supplementary files**: captured alongside the main PDF, with text and
  figures extracted from SI PDFs (page-anchored) and `.docx` (paragraphs,
  tables, embedded images) into `supplementary/*.extracted.md` and
  `supplementary/figures/`. Other formats (`.xlsx`, `.csv`, `.zip`) are kept
  as-is, not text-extracted.
- **Organization** (`library/organization/projects.yaml`): projects,
  subtopics, tags, and many-to-many memberships, edited conversationally per
  §5.4 and rebuilt into `catalog.db`. Verified against the real library:
  rename + merge of a project changed zero bytes across all 202 paper files
  (FR-3.4). Regression tests in `tests/test_organization.py`.

- **Supplementary content is searchable and citable**: SI text is chunked,
  embedded, and indexed alongside the article, and SI figures land in the
  `figures` table. Every chunk and figure carries a `source_document`, so a
  citation resolves to *(paper, document, page)* — "page 3 of the SI" is
  distinct from "page 3 of the article". `chunks_fts` gives keyword hits the
  same page-level precision as semantic hits (FR-6.3).
- **Dashboard** (§3.11) — editable Project → Subtopic → Papers tree at
  `http://127.0.0.1:8765/`, served by the same listener as capture.
  Create/rename/delete projects and subtopics, drag papers (single or
  multi-select) onto any node to file them, bulk-tag, and browse/filter all
  papers including an Unfiled bucket. Paper cards show authors/year/venue/
  rating/read-status and flag when a paper also lives elsewhere (FR-11.3).
  Saving writes `projects.yaml` first, then reindexes only the organization
  tables — chunks and embeddings are untouched, so it's instant.

Not yet built:
1. **Jobs / Audit log views** in the dashboard (§3.11 FR-11.4/11.5) — these
   need agentic jobs to exist first, i.e. the Q&A harness.
2. **Q&A harness** — hybrid FTS5 + embedding retrieval, citation-first
   prompting, verification pass (§3.7, §5.3). The retrieval side of this is
   now fully indexed and ready.

## Placeholder papers

`scripts/add_placeholder_papers.py` adds 8 clearly-marked synthetic papers
(`placeholder-*` ids, `doi: null`, a note in `notes`) so the dashboard has
something to show before the library fills up. Remove them with:

```bash
python3 scripts/add_placeholder_papers.py --remove && python3 scripts/rebuild_index.py
```

## Tests

```bash
python3 tests/test_organization.py    # projects/subtopics/tags/memberships
node extension/test/publishers.test.js # publisher DOI/PDF-URL/SI detection
npx web-ext lint --source-dir=extension
```

See `paper-library-requirements.md` for the full requirements each piece
needs to satisfy.
