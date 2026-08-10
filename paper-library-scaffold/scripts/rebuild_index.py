#!/usr/bin/env python3
"""Rebuild library/index/catalog.db from the plain-file sources of truth.

Walks:
  - library/papers/<paper_id>/meta.yaml   -> papers, papers_fts, paper_chunks, figures
  - library/organization/projects.yaml    -> projects, subtopics, tags, paper_memberships
  - library/audit/*.jsonl                 -> audit_log

catalog.db is a rebuildable cache (NFR-3): every table is fully repopulated
from these sources each run. Chunk embeddings are cached on disk by text hash
(library/index/embeddings_cache.npz) so re-running after adding one paper
doesn't re-embed the rest of the corpus (NFR-4).

Usage:
    python3 scripts/rebuild_index.py
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml

from lib import chunking, embeddings

DB_PATH = ROOT / "library" / "index" / "catalog.db"
SCHEMA_PATH = ROOT / "schema.sql"
PAPERS_DIR = ROOT / "library" / "papers"
PROJECTS_YAML = ROOT / "library" / "organization" / "projects.yaml"
AUDIT_DIR = ROOT / "library" / "audit"
EMBED_CACHE = ROOT / "library" / "index" / "embeddings_cache.npz"
PROJECT_TIMESTAMPS = ROOT / "library" / "index" / ".project_timestamps.json"


def _schema_fingerprint(schema_sql: str) -> int:
    # PRAGMA user_version is a plain 32-bit signed int, so take a stable
    # slice of the hash. Storing it there avoids adding a bookkeeping table
    # that isn't part of schema.sql itself.
    return int(hashlib.sha256(schema_sql.encode()).hexdigest()[:7], 16)


def ensure_db() -> sqlite3.Connection:
    """Open catalog.db, recreating it from scratch if schema.sql has changed.

    catalog.db is a rebuildable cache, so a schema edit should just take
    effect on the next rebuild rather than silently leaving a stale database
    in place (the old behaviour: schema.sql was only applied when the file
    didn't exist yet, so edits to it appeared to do nothing).
    """
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    schema_sql = SCHEMA_PATH.read_text()
    fingerprint = _schema_fingerprint(schema_sql)

    if DB_PATH.exists():
        probe = sqlite3.connect(DB_PATH)
        try:
            existing = probe.execute("PRAGMA user_version").fetchone()[0]
        finally:
            probe.close()
        if existing != fingerprint:
            print(f"schema.sql changed (v{existing} -> v{fingerprint}), rebuilding {DB_PATH.name}")
            DB_PATH.unlink()

    is_new = not DB_PATH.exists()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    if is_new:
        conn.executescript(schema_sql)
        conn.execute(f"PRAGMA user_version = {fingerprint}")
        conn.commit()
    return conn


def load_papers() -> list[dict]:
    papers = []
    if not PAPERS_DIR.exists():
        return papers
    for paper_dir in sorted(PAPERS_DIR.iterdir()):
        meta_path = paper_dir / "meta.yaml"
        if not paper_dir.is_dir() or not meta_path.exists():
            continue
        meta = yaml.safe_load(meta_path.read_text()) or {}
        meta["_dir"] = paper_dir
        papers.append(meta)
    return papers


def index_paper(conn: sqlite3.Connection, meta: dict) -> None:
    paper_id = meta["paper_id"]
    paper_dir: pathlib.Path = meta["_dir"]

    # Cascade-deletes paper_chunks/figures/paper_memberships/paper_tags for this
    # paper. The FTS tables are virtual, so no cascade reaches them -- they have
    # to be cleared explicitly or stale rows accumulate on every rebuild.
    conn.execute("DELETE FROM papers WHERE paper_id = ?", (paper_id,))
    conn.execute("DELETE FROM papers_fts WHERE paper_id = ?", (paper_id,))
    conn.execute("DELETE FROM chunks_fts WHERE paper_id = ?", (paper_id,))

    extracted_path = paper_dir / "extracted.md"
    full_text = extracted_path.read_text() if extracted_path.exists() else ""
    pdf_path = paper_dir / "source.pdf"

    conn.execute(
        """INSERT INTO papers (paper_id, title, authors, year, venue, doi, arxiv_id, pmid,
               abstract, source_url, publisher, date_added, read_status, rating,
               key_finding, notes, pdf_path, extracted_text_path, version)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            paper_id,
            meta.get("title"),
            json.dumps(meta.get("authors") or []),
            meta.get("year"),
            meta.get("venue"),
            meta.get("doi"),
            meta.get("arxiv_id"),
            meta.get("pmid"),
            meta.get("abstract"),
            meta.get("source_url"),
            meta.get("publisher"),
            meta.get("date_added"),
            meta.get("read_status", "unread"),
            meta.get("rating"),
            meta.get("key_finding"),
            meta.get("notes"),
            str(pdf_path.relative_to(ROOT)) if pdf_path.exists() else None,
            (meta.get("files") or {}).get("extracted_text"),
            meta.get("version", 1),
        ),
    )

    # Supplementary text counts as body text for paper-level keyword recall --
    # SI is often where the methods detail lives, so a term that appears only
    # there still has to surface the paper (FR-6.1).
    supplementary_docs: list[tuple[str, str]] = []  # (source_document, text)
    for supp in meta.get("supplementary_extraction") or []:
        text_path = supp.get("extracted_text_path")
        if not text_path:
            continue
        supp_file = paper_dir / text_path
        if supp_file.exists():
            supplementary_docs.append((f"supplementary/{supp['filename']}", supp_file.read_text()))

    conn.execute(
        "INSERT INTO papers_fts (paper_id, title, abstract, full_text) VALUES (?,?,?,?)",
        (
            paper_id,
            meta.get("title") or "",
            meta.get("abstract") or "",
            "\n\n".join([full_text] + [t for _, t in supplementary_docs]),
        ),
    )

    # Chunk the article and each supplementary document, tagging every chunk
    # with which document it came from -- (paper_id, source_document,
    # page_number) is what makes a citation unambiguous (FR-7.1/7.2).
    for source_document, doc_text in [("source.pdf", full_text)] + supplementary_docs:
        if not doc_text.strip():
            continue
        chunks = chunking.chunk_extracted_text(doc_text)
        if not chunks:
            continue
        vectors = embeddings.embed_chunks([c["text"] for c in chunks], EMBED_CACHE)
        for chunk, vec in zip(chunks, vectors):
            cursor = conn.execute(
                "INSERT INTO paper_chunks (paper_id, source_document, page_number, section, text, embedding) "
                "VALUES (?,?,?,?,?,?)",
                (
                    paper_id,
                    source_document,
                    chunk["page_number"],
                    chunk["section"],
                    chunk["text"],
                    vec.tobytes(),
                ),
            )
            conn.execute(
                "INSERT INTO chunks_fts (chunk_id, paper_id, source_document, page_number, text) "
                "VALUES (?,?,?,?,?)",
                (cursor.lastrowid, paper_id, source_document, chunk["page_number"], chunk["text"]),
            )

    for fig in meta.get("figures") or []:
        conn.execute(
            "INSERT INTO figures (paper_id, source_document, page_number, label, image_path) "
            "VALUES (?,?,?,?,?)",
            (paper_id, "source.pdf", fig.get("page_number"), fig.get("label"), fig.get("image_path")),
        )

    for supp in meta.get("supplementary_extraction") or []:
        source_document = f"supplementary/{supp['filename']}"
        for fig in supp.get("figures") or []:
            conn.execute(
                "INSERT INTO figures (paper_id, source_document, page_number, label, image_path) "
                "VALUES (?,?,?,?,?)",
                (paper_id, source_document, fig.get("page_number"), fig.get("label"), fig.get("image_path")),
            )


def remove_stale_papers(conn: sqlite3.Connection, known_ids: set[str]) -> int:
    existing_ids = {row[0] for row in conn.execute("SELECT paper_id FROM papers")}
    stale = existing_ids - known_ids
    for paper_id in stale:
        conn.execute("DELETE FROM papers WHERE paper_id = ?", (paper_id,))
        conn.execute("DELETE FROM papers_fts WHERE paper_id = ?", (paper_id,))
        conn.execute("DELETE FROM chunks_fts WHERE paper_id = ?", (paper_id,))
    return len(stale)


def _load_project_timestamps() -> dict:
    if PROJECT_TIMESTAMPS.exists():
        return json.loads(PROJECT_TIMESTAMPS.read_text())
    return {}


def _save_project_timestamps(ts: dict) -> None:
    PROJECT_TIMESTAMPS.parent.mkdir(parents=True, exist_ok=True)
    PROJECT_TIMESTAMPS.write_text(json.dumps(ts, indent=2, sort_keys=True))


def index_organization(conn: sqlite3.Connection, known_paper_ids: set[str]) -> None:
    conn.execute("DELETE FROM paper_memberships")
    conn.execute("DELETE FROM paper_tags")
    conn.execute("DELETE FROM subtopics")
    conn.execute("DELETE FROM projects")
    conn.execute("DELETE FROM tags")

    if not PROJECTS_YAML.exists():
        return
    data = yaml.safe_load(PROJECTS_YAML.read_text()) or {}

    import datetime

    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    timestamps = _load_project_timestamps()

    for project in data.get("projects") or []:
        project_id = project["id"]
        created_at = timestamps.setdefault(project_id, now)
        conn.execute(
            "INSERT INTO projects (project_id, name, created_at) VALUES (?,?,?)",
            (project_id, project["name"], created_at),
        )
        for subtopic in project.get("subtopics") or []:
            conn.execute(
                "INSERT INTO subtopics (subtopic_id, project_id, name) VALUES (?,?,?)",
                (subtopic["id"], project_id, subtopic["name"]),
            )
    _save_project_timestamps(timestamps)

    for tag_name in data.get("tags") or []:
        conn.execute("INSERT OR IGNORE INTO tags (tag_id, name) VALUES (?,?)", (tag_name, tag_name))

    for paper_id, membership in (data.get("memberships") or {}).items():
        if paper_id not in known_paper_ids:
            print(f"  warning: projects.yaml references unknown paper_id {paper_id!r}, skipping")
            continue
        # Collapse duplicates before inserting. projects.yaml can legitimately
        # name the same (project, subtopic) pair twice -- most often after a
        # merge (FR-3.4) folds two projects a paper belonged to into one --
        # and INSERT OR IGNORE alone won't dedupe the subtopic_id IS NULL
        # rows, since SQLite treats NULLs as distinct in the primary key.
        seen_memberships: set[tuple[str, str | None]] = set()
        for proj_entry in membership.get("projects") or []:
            project_id = proj_entry["project"]
            subtopic_ids = proj_entry.get("subtopics") or [None]
            for subtopic_id in subtopic_ids:
                if (project_id, subtopic_id) in seen_memberships:
                    continue
                seen_memberships.add((project_id, subtopic_id))
                conn.execute(
                    "INSERT OR IGNORE INTO paper_memberships (paper_id, project_id, subtopic_id) "
                    "VALUES (?,?,?)",
                    (paper_id, project_id, subtopic_id),
                )
        for tag_name in membership.get("tags") or []:
            conn.execute(
                "INSERT OR IGNORE INTO tags (tag_id, name) VALUES (?,?)", (tag_name, tag_name)
            )
            conn.execute(
                "INSERT OR IGNORE INTO paper_tags (paper_id, tag_id) VALUES (?,?)",
                (paper_id, tag_name),
            )


def index_audit(conn: sqlite3.Connection) -> int:
    conn.execute("DELETE FROM audit_log")
    if not AUDIT_DIR.exists():
        return 0

    count = 0
    for jsonl_path in sorted(AUDIT_DIR.glob("*.jsonl")):
        with jsonl_path.open() as f:
            for line_no, line in enumerate(f, start=1):
                line = line.strip()
                if not line:
                    continue
                entry = json.loads(line)
                conn.execute(
                    """INSERT INTO audit_log (audit_id, timestamp, action_type, complexity,
                           scope_paper_ids, request, response, status, duration_ms, retry_of,
                           source_file, source_line)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        entry["audit_id"],
                        entry["timestamp"],
                        entry["action_type"],
                        entry["complexity"],
                        json.dumps(entry.get("scope_paper_ids") or []),
                        json.dumps(entry.get("request")),
                        json.dumps(entry.get("response")),
                        entry["status"],
                        entry.get("duration_ms"),
                        entry.get("retry_of"),
                        jsonl_path.name,
                        line_no,
                    ),
                )
                count += 1
    return count


def main() -> int:
    conn = ensure_db()
    try:
        papers = load_papers()
        known_ids = {m["paper_id"] for m in papers}

        for meta in papers:
            index_paper(conn, meta)
        removed = remove_stale_papers(conn, known_ids)

        index_organization(conn, known_ids)
        audit_count = index_audit(conn)

        conn.commit()
    finally:
        conn.close()

    print(
        f"Indexed {len(papers)} paper(s), removed {removed} stale, "
        f"{audit_count} audit entr{'y' if audit_count == 1 else 'ies'} -> {DB_PATH}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
