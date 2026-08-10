-- catalog.db schema
--
-- This database is a REBUILDABLE CACHE/INDEX, not the source of truth.
-- The source of truth is:
--   - library/papers/<paper_id>/meta.yaml   (per-paper metadata sidecars)
--   - library/organization/projects.yaml    (project/subtopic structure + memberships)
--   - library/audit/*.jsonl                 (append-only audit log)
-- catalog.db can always be deleted and rebuilt from those files (see requirements
-- §3.4 FR-4.2, §3.12 FR-12.3). Never write information here that doesn't also
-- exist in one of those plain-text sources.

PRAGMA foreign_keys = ON;

-- ── Papers ──────────────────────────────────────────────────────────────

CREATE TABLE papers (
    paper_id            TEXT PRIMARY KEY,
    title               TEXT NOT NULL,
    authors             TEXT,               -- JSON array of strings
    year                INTEGER,
    venue               TEXT,
    doi                 TEXT UNIQUE,
    arxiv_id            TEXT UNIQUE,
    pmid                TEXT,
    abstract            TEXT,
    source_url          TEXT,
    publisher           TEXT,               -- wiley / acs / science / nature / arxiv / other
    date_added          TEXT NOT NULL,       -- ISO 8601
    read_status         TEXT NOT NULL DEFAULT 'unread' CHECK (read_status IN ('unread','read')),
    rating              INTEGER CHECK (rating BETWEEN 1 AND 5),
    key_finding         TEXT,                -- one-line structured note (§6 default)
    notes               TEXT,                -- free text
    pdf_path            TEXT,
    extracted_text_path TEXT,
    version             INTEGER NOT NULL DEFAULT 1
);

-- Full-text search over titles/abstracts/body text (FR-6.1)
CREATE VIRTUAL TABLE papers_fts USING fts5(
    paper_id UNINDEXED,
    title,
    abstract,
    full_text
);

-- Page-anchored text chunks — this is what makes citation-precise retrieval
-- possible (FR-5.1, FR-6.3, FR-7.1/7.2). Embeddings are generated locally at
-- ingest time (§5.2) and stored alongside each chunk for semantic search.
--
-- Chunks cover the main article AND its supplementary documents, so a
-- citation is only unambiguous as (paper_id, source_document, page_number):
-- "page 3" of source.pdf and "page 3" of an SI PDF are different places.
-- source_document is a paper-dir-relative path — 'source.pdf' for the
-- article, 'supplementary/<name>.pdf' for SI.
--
-- page_number is nullable because not every source has pages: .docx has no
-- page model until it's rendered, so its chunks carry a NULL page and are
-- cited by document rather than by page.
CREATE TABLE paper_chunks (
    chunk_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id        TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
    source_document TEXT NOT NULL DEFAULT 'source.pdf',
    page_number     INTEGER,
    section         TEXT,
    text            TEXT NOT NULL,
    embedding       BLOB                     -- local sentence-embedding vector
);
CREATE INDEX idx_chunks_paper ON paper_chunks(paper_id);
CREATE INDEX idx_chunks_source ON paper_chunks(paper_id, source_document);

-- Chunk-level keyword search. papers_fts (above) answers "which papers
-- mention X" for recall; this answers "which page of which document", so a
-- keyword hit carries the same citation precision as a semantic hit
-- (FR-6.3). Both feed the hybrid retrieval in §5.3.
CREATE VIRTUAL TABLE chunks_fts USING fts5(
    chunk_id UNINDEXED,
    paper_id UNINDEXED,
    source_document UNINDEXED,
    page_number UNINDEXED,
    text
);

-- Extracted figures/tables as standalone images (FR-5.2), from the article
-- and from supplementary documents alike — same source_document rule as
-- paper_chunks, so an SI figure cites to its own document and page.
CREATE TABLE figures (
    figure_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id        TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
    source_document TEXT NOT NULL DEFAULT 'source.pdf',
    page_number     INTEGER,
    label           TEXT,                    -- e.g. "Figure 3", "Table 2"
    image_path      TEXT NOT NULL
);
CREATE INDEX idx_figures_paper ON figures(paper_id);

-- ── Organization: Projects / Subtopics / Tags (FR-3.1–3.4) ────────────────
-- Many-to-many throughout: a paper can sit in multiple projects, multiple
-- subtopics, and carry multiple tags at once. Rebuilt from projects.yaml.

CREATE TABLE projects (
    project_id  TEXT PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL
);

CREATE TABLE subtopics (
    subtopic_id  TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    UNIQUE (project_id, name)
);

-- subtopic_id is nullable: a paper can belong to a project directly,
-- without being filed into any specific subtopic yet.
CREATE TABLE paper_memberships (
    paper_id     TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
    project_id   TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    subtopic_id  TEXT REFERENCES subtopics(subtopic_id) ON DELETE CASCADE,
    PRIMARY KEY (paper_id, project_id, subtopic_id)
);
CREATE INDEX idx_memberships_paper ON paper_memberships(paper_id);
CREATE INDEX idx_memberships_project ON paper_memberships(project_id);

-- The PRIMARY KEY above does NOT dedupe project-level memberships: SQLite
-- treats NULLs as distinct, so (paper, project, NULL) can be inserted
-- repeatedly. That's reachable in practice -- merging two projects a paper
-- belonged to without a subtopic (FR-3.4) yields exactly that duplicate.
-- This partial unique index covers the NULL case the PK can't.
CREATE UNIQUE INDEX idx_memberships_project_unfiled
    ON paper_memberships(paper_id, project_id)
    WHERE subtopic_id IS NULL;

CREATE TABLE tags (
    tag_id  TEXT PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE
);

CREATE TABLE paper_tags (
    paper_id  TEXT NOT NULL REFERENCES papers(paper_id) ON DELETE CASCADE,
    tag_id    TEXT NOT NULL REFERENCES tags(tag_id) ON DELETE CASCADE,
    PRIMARY KEY (paper_id, tag_id)
);

-- ── Jobs & Audit Log (§3.11, §3.12) ────────────────────────────────────────
-- A job is a live/in-progress record. On completion it becomes its audit
-- entry (FR-11.6) — same row lifecycle, not two separate systems.
-- complexity drives the separate Routine/Complex dashboard views (FR-11.4,
-- FR-11.5), classified mechanically by scope size (FR-12.1a): 1 paper =
-- routine, 2+ papers = complex.

CREATE TABLE jobs (
    job_id           TEXT PRIMARY KEY,
    action_type      TEXT NOT NULL,          -- summarize / categorize / extract / synthesize / qa
    complexity       TEXT NOT NULL CHECK (complexity IN ('routine','complex')),
    scope_paper_ids  TEXT NOT NULL,           -- JSON array of paper_ids
    status           TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed')),
    created_at       TEXT NOT NULL,
    started_at       TEXT,
    completed_at     TEXT,
    request          TEXT,                    -- JSON: prompt + retrieved chunk/page refs
    response          TEXT,                    -- JSON: raw model output
    error            TEXT,
    audit_id         TEXT                     -- set once the job completes and is written to the log
);
CREATE INDEX idx_jobs_status ON jobs(status);
CREATE INDEX idx_jobs_complexity ON jobs(complexity);

-- Indexed view over library/audit/*.jsonl (FR-12.3). The JSONL files are
-- the durable source of truth; this table exists purely so the dashboard
-- can filter/search quickly and can be dropped and rebuilt at any time.
CREATE TABLE audit_log (
    audit_id         TEXT PRIMARY KEY,
    timestamp        TEXT NOT NULL,
    action_type      TEXT NOT NULL,
    complexity       TEXT NOT NULL CHECK (complexity IN ('routine','complex')),
    scope_paper_ids  TEXT NOT NULL,           -- JSON array
    request          TEXT NOT NULL,            -- JSON, exact prompt + context refs sent
    response         TEXT NOT NULL,            -- JSON, full raw model output
    status           TEXT NOT NULL CHECK (status IN ('success','failure','partial')),
    duration_ms      INTEGER,
    retry_of         TEXT REFERENCES audit_log(audit_id),  -- links retries to the original attempt
    source_file      TEXT NOT NULL,            -- which .jsonl file this came from
    source_line      INTEGER NOT NULL          -- line number within that file
);
CREATE INDEX idx_audit_complexity ON audit_log(complexity);
CREATE INDEX idx_audit_timestamp ON audit_log(timestamp);
CREATE INDEX idx_audit_action_type ON audit_log(action_type);
