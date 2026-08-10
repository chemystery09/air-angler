# Academic Paper Research Library — Requirements v1

**Status:** capture, extraction, indexing, organization, and the organization dashboard are built and working against real papers from all four target publishers. The Q&A harness (§3.7) and the Jobs/Audit dashboard views (FR-11.4/11.5) are not built. See §8 for implementation findings that refine these requirements, and `paper-library-requirements-v2.md` for the proposed next version.

**Environment:** Claude Code (local scripts/files)
**Scale target:** 300+ papers, ongoing, many concurrent projects
**Q&A priority:** (1) precise citation on every answer, (2) cross-paper synthesis, (3) single-paper deep-dive
**Capture interface:** Firefox extension — one click fully downloads, extracts, and indexes a paper
**Embeddings:** local model (offline, one-time cost per paper, no ongoing API dependency)

---

## 1. Purpose & Goals

Build a local, file-based system that lets Claude Code acquire, store, organize, and query a growing personal library of academic papers, such that Claude can answer questions about the corpus with **verifiable, page-level citations**, support **synthesis across many papers**, and support **deep-dive analysis of individual papers** — all while letting papers be organized flexibly into projects and subtopics that can change over time without disturbing the underlying files.

## 2. Scope

**In scope (v1):** acquisition, local storage, metadata, project/subtopic organization, text extraction, search & retrieval, citation-first Q&A harness.

**Out of scope (v1, but shouldn't be architecturally precluded):** multi-user sync/collaboration, mobile/remote access, non-paper document types (books, slides). *(Revised: a lightweight local web dashboard is now in scope — see §3.11 — served by the same local listener behind the browser extension, not a separate app.)*

---

## 3. Functional Requirements

### 3.1 Acquisition
- **FR-1.1** Given an identifier (DOI, arXiv ID, PubMed ID) or a direct URL, download the paper's PDF and any available supplementary materials (SI PDFs, datasets, code, appendices).
- **FR-1.2** Support common sources: arXiv, bioRxiv/medRxiv, PubMed Central, and open-access discovery via Crossref/Semantic Scholar metadata; for anything paywalled, acquisition happens through the browser extension using the user's existing institutional/subscription access (see FR-9.7) rather than an unauthenticated server-side fetch.
- **FR-1.3** Auto-fetch bibliographic metadata (title, authors, year, venue, DOI, abstract, citation count) at acquisition time.
- **FR-1.4** For any paper added by DOI/URL outside the browser (i.e. no authenticated session available) that turns out to be paywalled, fall back to flagging it and prompting a browser capture instead of failing silently.
- **FR-1.5** Deduplicate on DOI/arXiv ID before storing — re-adding an existing paper updates/links rather than duplicates.
- **FR-1.6** Support one-click capture from the browser (see §3.9) as a first-class acquisition path, equivalent in outcome to a DOI/URL submitted any other way.

### 3.2 Local Storage & File Layout
- **FR-2.1** One directory per paper, keyed by a stable internal `paper_id` (not by mutable title/author strings).
- **FR-2.2** Each paper directory contains: the original PDF, extracted full text (with page anchors), supplementary files, and a metadata sidecar file.
- **FR-2.3** Everything stored as plain files (PDF, text, YAML/JSON) — no opaque DB-only storage — for durability, portability, and greppability.

### 3.3 Organization (Projects / Subtopics / Tags)
- **FR-3.1** A paper can belong to **multiple projects and multiple subtopics simultaneously** (many-to-many) — a single physical folder location must not force single-membership.
- **FR-3.2** Organization is **metadata-driven**, not folder-driven. Physical folder "views" (e.g. symlinks) can be generated for convenience but are never the source of truth.
- **FR-3.3** Support a hierarchy — Project → Subtopic → Papers — plus free-form orthogonal tags (e.g. `key-paper`, `to-read`, `methods`).
- **FR-3.4** Projects/subtopics can be renamed, merged, or restructured without moving or duplicating underlying paper files.

### 3.4 Metadata Schema
- **FR-4.1** Per-paper record: `paper_id`, title, authors, year, venue, DOI, arXiv ID, abstract, source URL, date added, file paths, project(s), subtopic(s), tags, user notes, read-status.
- **FR-4.2** A central queryable index aggregates all paper metadata for fast lookup. The index is a **rebuildable cache**; the per-paper sidecar files are the source of truth.

### 3.5 Text Extraction & Preprocessing
- **FR-5.1** Extract full text from each PDF (and key supplementary PDFs) with **page-number anchors preserved**, so any passage can be traced to an exact page.
- **FR-5.2** Extract figures and tables as standalone image files (cropped from the page), linked from the sidecar metadata by page and figure/table number, so Claude can view them directly rather than working from a text-only location flag.
- **FR-5.3** Flag extraction failures (e.g. scanned/image-only PDFs) for an OCR fallback pass.

### 3.6 Search & Retrieval
- **FR-6.1** Full-text keyword search across the whole corpus or a scoped subset (project/subtopic/tag/paper-set).
- **FR-6.2** Semantic/similarity search for concept-level queries, same scoping options.
- **FR-6.3** Retrieval results must carry paper + page/section granularity, not just "this paper is relevant" — precision here is what makes citation possible downstream.

### 3.7 Q&A Harness (in priority order)
- **FR-7.1 [P0 — Citation]** Every factual claim in an answer must cite the specific paper and location (page, and section/figure where identifiable). No unsourced claims presented as fact.
- **FR-7.2 [P0 — Citation]** Citations must be verifiable against the actual extracted text — not model-guessed page numbers. Support a "show me the source passage" check.
- **FR-7.3 [P1 — Synthesis]** Support cross-paper questions ("what do these papers say about X", "where do they agree/disagree"), scoped to a project, subtopic, or an ad hoc paper set.
- **FR-7.4 [P2 — Deep dive]** Support single-paper questions (methodology, results, limitations) using full-document context.
- **FR-7.5** Every query should be explicitly scopable ("all papers" / "this project" / "this subtopic" / "these N papers") so synthesis answers aren't diluted by irrelevant corpus content.

### 3.8 Provenance & Versioning
- **FR-8.1** Track when each paper was added; if a newer version appears (e.g. arXiv v2), retain version history instead of silent overwrite.
- **FR-8.2** Keep user annotations/notes distinguishable from extracted source text, so answers never blur "what the paper says" with "what you noted."

### 3.9 Browser Capture Extension
- **FR-9.1** A Firefox (WebExtension) plugin adds a capture action to the toolbar/context menu, active once the user has opened a paper's PDF in the browser through **ordinary navigation** (an inline viewer on the abstract page, or a dedicated PDF tab) — never triggered from a bare DOI/URL the human hasn't actually viewed. Clicking it triggers **immediate, fully automatic** processing of that already-loaded document: capture → metadata fetch → text extraction → indexing, with no further action required.
- **FR-9.2** The extension detects the paper identifier from the page (DOI meta tag, arXiv ID in the URL, PMID, or the PDF's own metadata) and falls back to the raw page URL if no identifier is found.
- **FR-9.3** The extension gives immediate feedback in the browser (success / already-in-library / failed-to-identify-paper / processing-error) — a click should never leave the user unsure whether it worked.
- **FR-9.4** The extension persists the PDF bytes **already present in the tab** — it does not independently query the publisher's server for anything the user hasn't already retrieved through normal browsing. It uploads those bytes plus detected metadata to a small **local listener process** (localhost only, not exposed to the network), which runs the same storage/extraction/indexing pipeline used everywhere else in this system.
- **FR-9.5** Newly captured papers land unfiled (no project/subtopic) by default and are easy to triage later ("what's unfiled?" / "file my last 5 captures into project X") — capture optimizes for frictionless collection, not for correct filing in the moment.
- **FR-9.6** The listener is started manually at the beginning of a research session (e.g. one command via Claude Code), not an always-on background service. If the extension is clicked while the listener isn't running, it must show a clear, immediate "listener not running" error rather than failing silently or hanging.
- **FR-9.7** Because capture only ever persists a copy of something the user already viewed — never an independent fetch — this applies uniformly to open-access and paywalled papers alike; there is no separate "paywalled" code path.

### 3.10 Supported Publisher Platforms
- **FR-10.1** v1 targets one-click capture for four publisher platforms: **Wiley Online Library** (incl. Angewandte Chemie / Wiley-VCH), the **Science family** (Science, Science Advances, Immunology, Robotics, Signaling, Translational Medicine — AAAS), the **Nature family** (Springer Nature), and the **ACS family** (JACS and other ACS journals). Each has a different page structure for locating the PDF, so identifier/PDF-URL detection (FR-9.2) needs a publisher-specific rule per platform.
- **FR-10.2 [ToS posture]** Capture only acts on a document the user has already opened through ordinary browsing (FR-9.1/9.4) — the extension never independently requests content from the publisher, so the only network activity is whatever your own reading already triggered. This is a materially stronger position than an extension-initiated background fetch and stays close to a manual "Save As," which every one of these four publishers' terms explicitly permits for personal research use. It's still one document per click, never a loop through a reading list — reflexively capturing dozens of tabs in one sitting starts to look more like the systematic downloading these terms do prohibit, even though each individual capture is low-risk.
- **FR-10.3** Springer Nature (Nature family) is the outlier: their terms explicitly permit automated TDM downloading and offer a supported developer API, so it's the one platform where a true bulk path would carry little additional risk if ever wanted later.

### 3.11 Local Dashboard Interface
- **FR-11.1** A local web dashboard, served by the same local listener process behind the browser extension (localhost only), renders the Project → Subtopic hierarchy plus Tags and Unfiled as an expandable tree, reading from `organization/projects.yaml` and `catalog.db`.
- **FR-11.2** The tree is editable: create/rename/merge/delete a project or subtopic; add or remove a paper's membership in any project/subtopic without moving underlying files (multi-select + "add to..." action, or drag-and-drop); bulk-tag multiple papers at once.
- **FR-11.3** The paper list for a selected node shows key metadata at a glance (title, authors, year, rating, read status) without opening the paper. Since organization is many-to-many, a paper's card indicates when it also belongs to other projects/subtopics rather than implying that node is its only home.
- **FR-11.4** A Jobs view shows pending, running, completed, and failed agentic actions in near-real time — action type, target scope, status, elapsed time — with the ability to cancel a queued job or retry a failed one. **Routine and complex jobs are separate views (sub-tabs), not one filterable stream** — routine actions (single-paper summarize/categorize) will vastly outnumber complex ones (multi-paper synthesis/extraction) once the library is active, and burying the rarer, higher-stakes complex jobs in that volume defeats the point of being able to watch them.
- **FR-11.5** An Audit log view lists every agentic action ever run, searchable by paper, project, action type, and date, with each entry expandable to show the full request and full response (see §3.12). Same split as Jobs: **separate Routine and Complex sub-tabs**, so reviewing what a complex extraction actually asked and got back doesn't require scrolling past a day's worth of routine summaries.
- **FR-11.6** A job and its audit entry are the same record at different points in time: a running job is a live, incomplete audit entry; on completion it becomes the permanent record. A retry creates a new linked entry — it never overwrites the original.

### 3.12 Audit Log
- **FR-12.1** Every agentic action — "routine" (single-paper summarize, categorize) and "complex" (multi-paper synthesis, cross-paper extraction) alike — produces exactly one audit entry containing: timestamp, action type, a routine/complex tag (this tag is what drives the separate views in FR-11.4/11.5, not just a filter), scope (paper_id(s) or project/subtopic), the full exact request sent to the model (prompt plus which retrieved chunks/pages were included as context), the full raw response, any structured output extracted from it, status (success/failure/partial), and duration. Routine actions get no less logging rigor than complex ones — "it's just a summary" is not a reason to skip the request/response record.
- **FR-12.1a** Classification rule (needs to be unambiguous, since every action now lands in exactly one sub-tab): **scope of 1 paper = routine; scope of 2+ papers = complex.** This is a simple, mechanical rule rather than a judgment call about how hard the task is — a one-paper "extract every characterization technique" is routine by this rule, a fourteen-paper "summarize" is complex. Proposed default; flag if you'd rather key it off action type (e.g. summarize/categorize always routine, extract/synthesize always complex) instead of scope size.
- **FR-12.2** The audit log is append-only; entries are never edited or deleted. A retried action creates a new entry linked to the original attempt, not an overwrite.
- **FR-12.3** The log itself (e.g. one JSONL file per day/month) is the durable source of truth, separately indexed into SQLite for fast filtering and search in the dashboard — consistent with the "index is a rebuildable cache, the log/sidecars are truth" pattern used everywhere else in this system.
- **FR-12.4** Every Q&A harness answer (§3.7) also produces an audit entry — this is the same mechanism that backs the citation-verification requirement (FR-7.2), not a separate system.

---

## 4. Non-Functional Requirements
- **NFR-1 Scale:** comfortable at 300+ papers now; should not require redesign at 1000+.
- **NFR-2 Performance:** keyword/metadata search near-instant; semantic search across the full corpus in seconds.
- **NFR-3 Durability:** all data in plain files + a rebuildable index; no lock-in to a vector DB/service that could disappear.
- **NFR-4 Incrementality:** adding one paper never requires reprocessing the whole corpus.
- **NFR-5 Transparency:** retrieval is inspectable — you can see exactly which chunks/pages fed an answer, since citation trust depends on this.
- **NFR-6 Local-first:** runs entirely via Claude Code from local files; no required cloud service beyond acquisition APIs and Claude itself.
- **NFR-7 Capture availability:** the local listener behind the browser extension must be running at the moment of a click (manual start, per FR-9.6) — a failed capture should surface immediately, not silently.
- **NFR-8 Publisher ToS compliance:** the capture mechanism must stay within what each publisher's terms actually permit for an authorized individual user — single, human-triggered downloads, not automation that could read as scraping/crawling (see FR-10.2). This is a design constraint on the tool, not just a legal footnote.

---

## 5. Proposed Technical Architecture (for discussion)

### 5.1 Directory layout (sketch)
```
library/
  papers/
    <paper_id>/
      source.pdf
      supplementary/
      extracted.md         # full text w/ page anchors
      meta.yaml             # sidecar metadata
  index/
    catalog.db              # SQLite: metadata + FTS5 full-text + embeddings + jobs table
  audit/
    2026-08.jsonl            # append-only log, one entry per agentic action (source of truth)
  organization/
    projects.yaml           # project/subtopic definitions, paper_id memberships
  intake/                    # drop zone for manually supplied PDFs
```

### 5.2 Metadata store: SQLite
Single-file, zero-config, supports FTS5 for fast full-text search and can hold embeddings in a table (brute-force cosine similarity is entirely tractable at 300–1000 papers, no dedicated vector DB needed). The DB is rebuilt from the `meta.yaml` sidecars — it's a cache, not the source of truth.

**Embeddings:** generated locally with a small sentence-embedding model (e.g. `sentence-transformers`) at ingest time — one-time cost per paper, fully offline, no per-query API cost or network dependency.

### 5.3 Citation-first retrieval strategy
Hybrid retrieval: SQLite FTS5 for keyword recall + local embedding similarity for semantic recall, merged/re-ranked. Every retrieved chunk carries `(paper_id, page_number, section)`, and the model is instructed to cite that metadata explicitly. Optionally, a verification pass re-checks the cited page for the claimed content before the answer is finalized, to catch citation drift.

**Extraction library:** `PyMuPDF` (fitz) — it handles text extraction with position/page data and can render pages or crop regions to images from the same pass, so one library covers both FR-5.1 (text + page anchors) and FR-5.2 (figure/table images) without stitching together two tools. Figures land in `library/papers/<paper_id>/figures/`, referenced from `meta.yaml`.

### 5.4 Claude Code's role
Claude Code scripts handle acquisition (API calls + download), extraction (PDF → text), indexing (populate SQLite), and the Q&A harness (retrieve → build cited prompt → answer → optionally verify). Day-to-day *organization* (moving papers between projects/subtopics, tagging, triaging unfiled captures) is handled conversationally with Claude Code, which reads/writes `organization/projects.yaml` — no separate CLI is planned for v1 (see §6).

### 5.5 Local capture listener
A small local HTTP server (localhost-only, e.g. a minimal Python/Flask or Node process) sits behind the Firefox extension and runs the *same* acquisition pipeline used elsewhere — the extension is a trigger, not a second implementation. It writes new papers straight into `library/papers/` and updates `catalog.db`, so a paper captured from the browser is indistinguishable from one added any other way. It's started manually per session (FR-9.6), not run as a background service. This same process also serves the local dashboard (§3.11) — one localhost server, two jobs, rather than a separate app to install and keep running.

---

## 6. Open Decisions

**Resolved:**
- ~~Embeddings~~ → local model (§5.2).
- ~~Primary capture interface~~ → Firefox extension, fully automatic on click (§3.9).
- ~~Local listener uptime~~ → manual start per research session (FR-9.6).
- ~~Figures/tables~~ → extracted as images, not just text flags (FR-5.2).
- ~~Day-to-day organization interface~~ → conversational only, no separate CLI (§5.4).
- ~~Paywalled papers~~ → handled through the browser extension's authenticated session, not automated OA discovery (FR-1.2, FR-9.7).
- ~~PDF extraction library~~ → PyMuPDF, for both text+anchors and figure images (§5.3).

**Resolved during implementation:**
- ~~Notes/annotations~~ → implemented as proposed: structured fields (`rating` 1–5, one-line `key_finding`, `read_status`) plus free-text `notes`, all in `meta.yaml` and indexed into `catalog.db`.
- ~~Per-publisher PDF viewer handling~~ → resolved per publisher, see §8 below. Not the blob-vs-cache problem originally anticipated; the real issues were URL shape and request principal.
- ~~Organization interface~~ → **revised.** §5.4 said conversational only, no UI. A local dashboard (§3.11) was built and is now the primary way to browse and edit organization; the conversational path still works and edits the same file. Neither is authoritative over the other — `projects.yaml` is.

---

## 8. Implementation notes (added after the v1 build)

Findings from building §3.9/§3.10 against live publisher pages. These are recorded because each one cost a debugging cycle and none were predictable from the spec.

### 8.1 Per-publisher PDF acquisition (refines FR-9.2, FR-10.1)
- **Wiley** (incl. Angewandte): the on-page "PDF" button opens an in-page PDF.js viewer, and *both* the `citation_pdf_url` meta tag and the obvious `/doi/pdf/<doi>` path return that viewer page, not file bytes — capturing them saved the article's HTML. The real download endpoint is `/doi/pdfdirect/<doi>?download=true`.
- **ACS**: real article URLs do not reliably contain `/doi/` (e.g. `/jacsat/article/147/3/2756/…`), so page-matching must key off the `citation_*` meta tags rather than URL shape.
- **Nature, Science**: `citation_pdf_url` is accurate and usable as-is.
- **Generalized safeguard:** captured bytes are validated for a `%PDF` magic number before anything is stored, so a paywall or viewer page fails loudly at capture time instead of silently entering the library as a corrupt "PDF".

### 8.2 Supplementary materials (refines FR-1.1)
SI links are not uniform and cannot be found by file extension alone:
- ACS SI is served from `/article-supplement/<id>/pdf/<name>/` — a trailing slash, no extension at all.
- Some ACS datasets are Figshare-hosted (`ndownloader.figstatic.com/files/<id>`) — no extension anywhere; the filename and type only arrive in the response `Content-Type`.
- Wiley SI carries the real filename in a `?file=` query parameter, not the URL path.
- Detection therefore uses a known-host/path list *plus* extension matching, and filenames fall back through query params → path segments → content-type.

### 8.3 Browser request principal (new constraint, affects FR-9.4)
Firefox runs content scripts with the **extension's** principal, so even a same-origin `fetch()` carries an `Origin: moz-extension://…` header. Science's and Wiley's SI endpoints reject that with HTTP 403, while the byte-identical request from the page's own context succeeds. Consequences for any future capture work:
- **Same-origin** files must be fetched with the page's own principal (via `window.wrappedJSObject` in Firefox), not from the content script or the background script.
- **Cross-origin** files (Nature's `media.springernature.com`, Figshare) are the opposite case: the page's CORS policy blocks them, so they *must* go through the background script, which has host permissions.
- Neither approach works for both. The split is inherent, not an implementation shortcut.

### 8.4 Citation precision (refines FR-6.3, FR-7.1/7.2)
A citation of "(paper, page N)" is ambiguous once supplementary documents are indexed — page 3 of the article and page 3 of the SI are different places. Chunks and figures therefore carry a **`source_document`** (paper-dir-relative path), making the citation unit `(paper_id, source_document, page_number)`. Documents with no page model (`.docx`) carry a null page and are cited by document.

### 8.5 Index rebuild semantics (refines FR-4.2, FR-12.3)
- `catalog.db` stores a fingerprint of `schema.sql`; a schema change triggers a full rebuild automatically. Without this, edits to the schema silently did nothing to an existing database.
- FTS5 virtual tables are not reached by `ON DELETE CASCADE` and must be cleared explicitly, or stale rows accumulate on every rebuild.
- SQLite treats NULLs as distinct in a PRIMARY KEY, so `(paper, project, NULL)` project-level memberships do not dedupe on their own — reachable in practice by merging two projects (FR-3.4). Enforced with a partial unique index.

### 8.6 Dashboard persistence (refines FR-11.2)
Organization edits autosave (debounced, coalesced). Because that means the source-of-truth file is written constantly:
- `projects.yaml` is written atomically (temp file + rename), so a crash mid-write cannot truncate it.
- Saves carry a revision fingerprint; a mismatch returns HTTP 409 instead of overwriting, so two open dashboard tabs cannot silently clobber each other.
- Only the organization tables are reindexed on save, never the chunk/embedding tables — a full rebuild takes ~20s and organization edits don't change chunk text.

## 7. Success Criteria
- A new paper (given DOI/URL) is searchable in the corpus in under a minute.
- Every synthesized answer cites paper + page per distinct claim, and each citation is spot-verifiable in under 10 seconds.
- Reorganizing projects/subtopics never moves or duplicates underlying files.
- The system's full state lives on disk — a fresh Claude Code session can pick it up with no hidden state.
