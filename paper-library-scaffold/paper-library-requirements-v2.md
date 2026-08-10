# Academic Paper Research Library — Requirements v2 (draft)

**Status:** draft for discussion. Nothing here is built.

**Relationship to v1:** this document lists **only what changes**. Everything in
`paper-library-requirements.md` still holds unless contradicted here — same
plain-files-are-truth architecture, same `library/` layout, same
`catalog.db`-as-rebuildable-cache rule, same capture flow, same citation-first
Q&A priorities. v1 §8 (implementation notes) is the empirical basis for much of
what follows; that section is worth reading first.

**What prompted v2:** the v1 dashboard works and is good enough to use daily,
but it's a localhost web page served by a manually-started Python process. That
has a hard floor on how good it can feel, and the interesting question is
whether the interface should live somewhere else entirely.

---

## 1. Headline change: where the interface lives

**The v1 situation.** The dashboard is HTML served by the capture listener on
`127.0.0.1:8765` (v1 §3.11, §5.5). It only exists while the listener is running,
which is a manual per-session start (FR-9.6). If the listener isn't up, there is
no UI at all — not even a read-only view of what's in the library.

**The v2 question.** Three candidate architectures, to be decided before any
implementation:

### Option A — Separate desktop app (Electron/Tauri, or native)
- **DR-1.A1** The app owns its own window, menu bar, and lifecycle; it is not tied to a browser tab.
- **DR-1.A2** The app may start the capture listener itself, or embed the pipeline in-process, removing the manual-start requirement (supersedes FR-9.6).
- **Pros:** best affordances (real drag-and-drop, keyboard shortcuts, file dialogs, OS notifications); can hold state and show a read-only view with the backend down; no port/CORS concerns.
- **Cons:** heaviest to build and package; Tauri needs Rust, Electron ships a browser; another thing to install and update; duplicates work the browser already does well.

### Option B — In-browser, hosted by the extension
- **DR-1.B1** The organization UI is an extension page (sidebar or dedicated tab) rather than a page served over HTTP.
- **DR-1.B2** The UI reads and writes through the listener as it does today, but its *code* ships with the extension, so it loads even when the listener is down.
- **DR-1.B3** With the listener down, the UI must show the last-known organization state read-only, clearly marked stale, and must refuse edits rather than queueing them into a state that can't be reconciled with `projects.yaml`.
- **Pros:** one thing to install (already installing the extension); capture and organization live in the same surface, so "capture → triage" is one context; no second process for the UI itself.
- **Cons:** extension storage becomes a second place state can live, in tension with the plain-files-are-truth rule; extension review/signing friction; sidebar real estate is cramped for a tree + paper list; still needs the listener for any actual write.

### Option C — Keep the localhost page, invest in it
- **DR-1.C1** Same architecture as v1, with the listener optionally installed as a user-level service so it's reliably up.
- **Pros:** cheapest by a wide margin; the v1 code is already this; zero new install story.
- **Cons:** doesn't address the "no listener, no UI" problem except by making the listener always-on, which contradicts the deliberate v1 decision that it start manually (FR-9.6, NFR-7).

**Open decision D-1 — this is the one to settle first.** Recommendation: **Option B**,
on the grounds that capture and triage are the same activity in practice (a
paper is captured unfiled and needs filing shortly after), and the extension is
already installed. Option A is the better product if this library becomes a
daily-driver tool for more than one person; Option C is right if the honest
answer is that v1's UI is already sufficient and effort is better spent on the
Q&A harness.

**DR-1.4 (applies to whichever option wins):** the interface must remain a
*view over `projects.yaml` and `catalog.db`*, never an independent store. Any
UI-local state is a cache that can be discarded without data loss. This is the
one constraint v2 does not relax.

---

## 2. Changes to the dashboard itself (refines v1 §3.11)

Independent of where it's hosted:

- **DR-2.1** Jobs and Audit views (v1 FR-11.4/11.5) remain specified but unbuilt; they are blocked on the Q&A harness existing, since there are no agentic jobs to display until then. They should be built *with* the harness, not before it.
- **DR-2.2 [new]** Undo. v1 has per-action autosave and a global Revert-to-last-save, which is too coarse once autosave is on — "undo that one drag" is the actual need. Requires an action-level undo stack, not a document-level snapshot.
- **DR-2.3 [new]** Search within the dashboard. v1 filters the paper list by title/author/tag only. The corpus is now fully indexed for both keyword and semantic search including supplementary text (v1 §8.4), and none of that is reachable from the UI.
- **DR-2.4 [new]** Paper detail view: open a paper to see its abstract, figures (article and SI), extracted text, notes, rating, and every project/subtopic it belongs to — with the figure images actually rendered. v1 shows only a one-line card.
- **DR-2.5 [new]** Editing paper-level metadata (rating, read status, key finding, notes) from the UI. These fields exist in `meta.yaml` and are indexed, but the dashboard can only edit *organization*, so they're currently editable only by hand or conversationally. Note this writes to `meta.yaml`, a different source-of-truth file than `projects.yaml` — the write path is not the same one the organization editor uses.
- **DR-2.6 [revised]** Project/subtopic **ids** are currently immutable (renaming changes only the display name, because memberships reference ids). v2 should support true id renaming with automatic membership rewriting, or drop user-visible ids entirely in favour of stable opaque ids.

---

## 3. Changes to capture (refines v1 §3.9/§3.10)

- **DR-3.1 [new]** Package and sign the extension. v1 runs as a temporary add-on, which Firefox unloads on every restart — it must be re-loaded via `about:debugging` each session. This is the single biggest day-to-day friction in v1.
- **DR-3.2 [revised]** Publisher support becomes a declared adapter contract rather than inline rules: for each platform, how to detect an article page, how to derive the real PDF URL, how to find supplementary links, and which fetch principal each requires (v1 §8.1–8.3). Adding a fifth publisher should mean adding an adapter plus fixtures, touching no shared logic.
- **DR-3.3 [new]** A capture self-test: given a saved copy of an article page's DOM, assert the adapter finds the right identifier, PDF URL, and SI links. v1's tests cover the pure URL logic well but every real bug was found by hand in a live browser, one round-trip at a time.
- **DR-3.4 [new]** Re-capture / update an existing paper (v1 FR-8.1 specifies version history but nothing implements it). Needs a defined behaviour for "this paper is already in the library and the PDF has changed".
- **DR-3.5 [open]** Non-Firefox support. Everything in v1 §8.3 about request principals is Firefox-specific; Chrome's content-script fetch semantics differ. Out of scope unless there's a reason to want it.

---

## 4. Changes to extraction and indexing (refines v1 §3.5, §3.6)

- **DR-4.1 [new]** OCR fallback. v1 FR-5.3 requires flagging image-only pages and does so (`ocr_needed_pages` in `meta.yaml`), but nothing ever acts on the flag. v2 should actually run OCR on those pages.
- **DR-4.2 [new]** Extract tables as structured data, not just cropped images. Supplementary material is largely tables, and a cropped PNG of a table can be shown but not queried.
- **DR-4.3 [new]** Handle the supplementary formats v1 deliberately skips: `.xlsx`/`.csv` are captured and stored but not extracted or indexed, so a dataset in the SI is invisible to search.
- **DR-4.4 [revised]** Chunking is currently fixed-size within page boundaries with no section awareness — `paper_chunks.section` exists in the schema and is always NULL. Either populate it (section-aware chunking) or drop the column.
- **DR-4.5 [new]** Incremental reindex. `rebuild_index.py` re-walks every paper on every run; the embedding cache makes this survivable (~20s at 12 papers) but it scales linearly and will not hold at NFR-1's 1000+ papers. Needs per-paper change detection.

---

## 5. Explicitly unchanged from v1

Called out because they were re-examined during the v1 build and survived:

- Plain files are the source of truth; `catalog.db` is a rebuildable cache (v1 NFR-3, §5.2). This held up well and caught real bugs.
- One directory per paper, keyed by stable internal `paper_id` (FR-2.1).
- Many-to-many organization, metadata-driven rather than folder-driven (FR-3.1/3.2). Verified in v1 to survive rename and merge with zero file changes.
- Local embeddings, no cloud vector service (§5.2).
- Capture only persists documents the user has already opened; no independent publisher fetches for the *article* (FR-9.4/9.7, FR-10.2, NFR-8).
- Citation-first Q&A priorities, and citations verifiable against extracted text (FR-7.1/7.2).

**One tension worth naming:** v1 FR-9.4 says the extension never independently
requests content from the publisher, but supplementary files *are* fetched on
the user's behalf — the user clicked capture, not the SI link. This is a single
human-triggered action fetching that document's own attachments, so it stays
within the FR-10.2 posture, but v2 should state it explicitly rather than
leaving it implied.

---

## 6. Open decisions for v2

1. **D-1 — Where the interface lives** (§1). Blocks most of §2. Recommendation: Option B, with Option C as the do-less answer.
2. **D-2 — Build order.** The Q&A harness (v1 §3.7) is the last unbuilt piece of v1's core purpose, and DR-2.1/DR-2.3 depend on it. Does v2 start there, or with the interface change?
3. **D-3 — Scale target.** v1 targets 300+ papers, no redesign at 1000+ (NFR-1). Still right? DR-4.5 matters a lot more at 1000 than at 100.
4. **D-4 — Multi-device.** v1 explicitly scopes out sync (§2). If the library is meant to be usable from more than one machine, that changes the storage model and should be decided before, not after, the interface work.
