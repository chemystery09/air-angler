#!/usr/bin/env python3
"""Local capture listener + dashboard (FR-9.4, §3.11, §5.5).

Localhost-only HTTP server with two jobs, deliberately one process rather
than two apps to install and keep running (§5.5):

1. The capture endpoint behind the Firefox extension. It runs the *same*
   acquisition -> extraction -> indexing pipeline used everywhere else
   (capture_paper, extract_paper, rebuild_index) -- the extension is a
   trigger, not a second implementation.
2. The organization dashboard (§3.11): an editable Project -> Subtopic ->
   Papers tree served at / .

Started manually per research session (FR-9.6); not a background service.
If the extension is clicked while this isn't running, the browser-side fetch
simply fails to connect and the extension surfaces "listener not running"
(FR-9.6) -- nothing on this side needs to detect that case.

Usage:
    python3 listener/server.py [--port 8765]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import os
import pathlib
import sqlite3
import sys
import tempfile

from flask import Flask, abort, jsonify, request, send_file
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from lib import acquisition, extraction  # noqa: E402
import rebuild_index  # noqa: E402

LIBRARY_ROOT = ROOT / "library"

ALLOWED_ORIGIN_PREFIXES = ("moz-extension://", "http://localhost", "http://127.0.0.1")

app = Flask(__name__)


@app.before_request
def restrict_to_loopback():
    # Belt-and-suspenders on top of binding to 127.0.0.1 (NFR-7/FR-9.4: never
    # exposed to the network).
    if request.remote_addr not in ("127.0.0.1", "::1"):
        abort(403)


@app.after_request
def add_cors_headers(response):
    origin = request.headers.get("Origin", "")
    if origin.startswith(ALLOWED_ORIGIN_PREFIXES):
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


# ── Dashboard (§3.11) ──────────────────────────────────────────────────────

DASHBOARD_HTML = pathlib.Path(__file__).resolve().parent / "dashboard.html"
PROJECTS_YAML = LIBRARY_ROOT / "organization" / "projects.yaml"
CATALOG_DB = LIBRARY_ROOT / "index" / "catalog.db"


@app.route("/", methods=["GET"])
def dashboard():
    return send_file(DASHBOARD_HTML)


def _load_papers_from_catalog() -> list[dict]:
    """Paper metadata for the cards (FR-11.3), read from the index."""
    if not CATALOG_DB.exists():
        return []
    conn = sqlite3.connect(CATALOG_DB)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT paper_id, title, authors, year, venue, read_status, rating, doi "
            "FROM papers ORDER BY title"
        ).fetchall()
    finally:
        conn.close()

    import json as _json

    papers = []
    for r in rows:
        try:
            authors = _json.loads(r["authors"] or "[]")
        except ValueError:
            authors = []
        papers.append(
            {
                "paper_id": r["paper_id"],
                "title": r["title"],
                "authors": authors,
                "year": r["year"],
                "venue": r["venue"],
                "read_status": r["read_status"],
                "rating": r["rating"],
                "doi": r["doi"],
            }
        )
    return papers


def _revision_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _current_revision() -> str:
    return _revision_of(PROJECTS_YAML.read_text()) if PROJECTS_YAML.exists() else "empty"


def _write_projects_yaml_atomically(text: str) -> None:
    """Write projects.yaml via temp-file + rename.

    Autosave writes this file on every edit, so a plain write_text() would
    leave a window where a crash truncates the source of truth. os.replace is
    atomic within a filesystem, so a reader either sees the whole old file or
    the whole new one.
    """
    fd, tmp_name = tempfile.mkstemp(dir=str(PROJECTS_YAML.parent), prefix=".projects-", suffix=".tmp")
    tmp_path = pathlib.Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, PROJECTS_YAML)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


@app.route("/api/organization", methods=["GET"])
def get_organization():
    doc = yaml.safe_load(PROJECTS_YAML.read_text()) if PROJECTS_YAML.exists() else {}
    doc = doc or {}
    return jsonify(
        {
            "projects": doc.get("projects") or [],
            "tags": doc.get("tags") or [],
            "memberships": doc.get("memberships") or {},
            "papers": _load_papers_from_catalog(),
            "revision": _current_revision(),
        }
    )


@app.route("/api/organization", methods=["PUT"])
def put_organization():
    """Replace projects.yaml wholesale, then re-index just the org tables.

    The UI edits a local copy of the structure and saves the whole document,
    which keeps this atomic and matches the rule that projects.yaml is the
    source of truth and catalog.db is a derived cache -- the file is written
    first, the index is rebuilt from it second, never the reverse.

    Only index_organization() runs here, not a full rebuild: re-embedding
    every chunk takes ~20s and organization edits don't touch chunk text.

    If the caller supplies `base_revision`, it's checked against the file on
    disk first and a mismatch returns 409 rather than overwriting. With
    autosave firing on every edit, two open dashboard tabs would otherwise
    quietly clobber each other's work.
    """
    payload = request.get_json(silent=True) or {}
    for key in ("projects", "tags", "memberships"):
        if key not in payload:
            return jsonify({"status": "failed", "reason": f"missing '{key}'"}), 400

    base_revision = payload.get("base_revision")
    current = _current_revision()
    if base_revision is not None and base_revision != current:
        return (
            jsonify(
                {
                    "status": "conflict",
                    "reason": "projects.yaml changed underneath this tab",
                    "revision": current,
                }
            ),
            409,
        )

    doc = {
        "projects": payload["projects"],
        "tags": payload["tags"],
        "memberships": payload["memberships"],
    }

    header = (
        "# organization/projects.yaml\n"
        "#\n"
        "# Source of truth for project/subtopic structure, tags, and memberships\n"
        "# (requirements §3.3, §5.1). catalog.db is rebuilt from this file.\n"
        "# Last written by the dashboard (§3.11).\n\n"
    )
    text = header + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    _write_projects_yaml_atomically(text)

    conn = sqlite3.connect(CATALOG_DB)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        known_ids = {r[0] for r in conn.execute("SELECT paper_id FROM papers")}
        rebuild_index.index_organization(conn, known_ids)
        conn.commit()
    except Exception as e:  # noqa: BLE001
        conn.rollback()
        return jsonify({"status": "failed", "reason": f"reindex failed: {e}"}), 500
    finally:
        conn.close()

    return jsonify({"status": "saved", "revision": _revision_of(text)})


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


@app.route("/capture", methods=["POST", "OPTIONS"])
def capture():
    if request.method == "OPTIONS":
        return ("", 204)

    payload = request.get_json(silent=True) or {}

    pdf_b64 = payload.get("pdf_base64")
    if not pdf_b64:
        return jsonify({"status": "failed", "reason": "no PDF bytes provided"}), 400
    try:
        pdf_bytes = base64.b64decode(pdf_b64)
    except (ValueError, TypeError):
        return jsonify({"status": "failed", "reason": "invalid base64 PDF payload"}), 400
    if not pdf_bytes:
        return jsonify({"status": "failed", "reason": "empty PDF payload"}), 400

    doi = payload.get("doi")
    source_url = payload.get("source_url")
    if not doi and not source_url:
        # FR-9.2: URL is the last-resort identifier fallback. Neither present
        # means the extension couldn't identify the paper at all.
        return jsonify({"status": "failed", "reason": "no identifier or URL detected"}), 400

    supplementary = []
    for item in payload.get("supplementary") or []:
        filename = item.get("filename") or "supplementary-file"
        b64 = item.get("base64")
        if not b64:
            continue
        try:
            file_bytes = base64.b64decode(b64)
        except (ValueError, TypeError):
            continue  # best-effort -- a bad SI file never blocks the main capture
        if file_bytes:
            supplementary.append((filename, file_bytes))

    result = acquisition.capture_paper(
        LIBRARY_ROOT,
        pdf_bytes=pdf_bytes,
        doi=doi,
        source_url=source_url,
        publisher=payload.get("publisher", "other"),
        fallback_title=payload.get("fallback_title"),
        contact_email=payload.get("contact_email"),
        supplementary=supplementary,
    )

    if result.status != "captured":
        # "duplicate" -> already-in-library, "failed" -> failed-to-identify-paper (FR-9.3)
        return jsonify({"status": result.status, "paper_id": result.paper_id, "reason": result.reason})

    paper_dir = LIBRARY_ROOT / "papers" / result.paper_id
    try:
        ext_result = extraction.extract_paper(paper_dir)
        supp_ext_results = extraction.extract_supplementary_files(paper_dir)
        extraction.write_extraction_metadata(paper_dir, ext_result, supp_ext_results)
    except Exception as e:
        return (
            jsonify({"status": "processing-error", "paper_id": result.paper_id, "reason": f"extraction failed: {e}"}),
            500,
        )

    try:
        rebuild_index.main()
    except Exception as e:
        return (
            jsonify({"status": "processing-error", "paper_id": result.paper_id, "reason": f"indexing failed: {e}"}),
            500,
        )

    meta = yaml.safe_load((paper_dir / "meta.yaml").read_text()) or {}
    return jsonify(
        {
            "status": "captured",
            "paper_id": result.paper_id,
            "title": meta.get("title"),
            "page_count": ext_result.page_count,
            "figures_extracted": len(ext_result.figures),
            "ocr_needed_pages": ext_result.ocr_needed_pages,
            "supplementary_saved": result.supplementary_saved,
            "supplementary_extracted": sum(1 for s in supp_ext_results if s.extracted_text_path),
        }
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    print(f"Local capture listener on http://127.0.0.1:{args.port} (Ctrl-C to stop)")
    app.run(host="127.0.0.1", port=args.port, debug=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
