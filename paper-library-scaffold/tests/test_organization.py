#!/usr/bin/env python3
"""Organization/categorization tests: projects, subtopics, tags, memberships.

Runs rebuild_index against a throwaway library rather than the real one, so
these can be run any time without touching library/. No framework:

    python3 tests/test_organization.py

Papers here deliberately have no extracted.md, which keeps the run fast --
no chunks means the embedding model is never loaded.
"""
from __future__ import annotations

import pathlib
import shutil
import sqlite3
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import yaml  # noqa: E402

import rebuild_index  # noqa: E402

passed = 0
failed = 0


def check(name, fn):
    global passed, failed
    try:
        fn()
        passed += 1
        print(f"ok - {name}")
    except AssertionError as e:
        failed += 1
        print(f"FAIL - {name}\n  {e}")
    except Exception as e:  # noqa: BLE001
        failed += 1
        print(f"ERROR - {name}\n  {type(e).__name__}: {e}")


def build_and_index(paper_ids: list[str], projects_doc: dict) -> tuple[sqlite3.Connection, pathlib.Path]:
    """Create a temp library with the given papers + projects.yaml, index it.

    Returns (connection, temp_library_root).
    """
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="paperlib-orgtest-"))
    papers_dir = tmp / "papers"
    papers_dir.mkdir(parents=True)
    for pid in paper_ids:
        d = papers_dir / pid
        d.mkdir()
        (d / "meta.yaml").write_text(
            yaml.safe_dump({"paper_id": pid, "title": f"Title {pid}", "date_added": "2026-01-01T00:00:00Z"})
        )
    org_dir = tmp / "organization"
    org_dir.mkdir()
    (org_dir / "projects.yaml").write_text(yaml.safe_dump(projects_doc, sort_keys=False))
    (tmp / "audit").mkdir()
    (tmp / "index").mkdir()

    rebuild_index.DB_PATH = tmp / "index" / "catalog.db"
    rebuild_index.PAPERS_DIR = papers_dir
    rebuild_index.PROJECTS_YAML = org_dir / "projects.yaml"
    rebuild_index.AUDIT_DIR = tmp / "audit"
    rebuild_index.EMBED_CACHE = tmp / "index" / "embeddings_cache.npz"
    rebuild_index.PROJECT_TIMESTAMPS = tmp / "index" / ".project_timestamps.json"
    rebuild_index.main()

    conn = sqlite3.connect(rebuild_index.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn, tmp


# --- The merge artifact that motivated the partial unique index -------------
# Merging two projects a paper belonged to at project level (no subtopic)
# yields the same (paper, project, NULL) row twice. SQLite's PRIMARY KEY does
# NOT dedupe that, because it treats NULLs as distinct.
def test_duplicate_project_level_membership_collapses():
    conn, _tmp = build_and_index(
        ["p1"],
        {
            "projects": [{"id": "merged", "name": "Merged", "subtopics": []}],
            "memberships": {
                "p1": {
                    "projects": [
                        {"project": "merged", "subtopics": []},
                        {"project": "merged", "subtopics": []},
                    ]
                }
            },
        },
    )
    n = conn.execute(
        "SELECT COUNT(*) FROM paper_memberships WHERE paper_id='p1' AND subtopic_id IS NULL"
    ).fetchone()[0]
    assert n == 1, f"expected the duplicate project-level membership to collapse to 1 row, got {n}"


def test_duplicate_subtopic_membership_collapses():
    conn, _tmp = build_and_index(
        ["p1"],
        {
            "projects": [{"id": "proj", "name": "Proj", "subtopics": [{"id": "sub", "name": "Sub"}]}],
            "memberships": {
                "p1": {
                    "projects": [
                        {"project": "proj", "subtopics": ["sub", "sub"]},
                        {"project": "proj", "subtopics": ["sub"]},
                    ]
                }
            },
        },
    )
    n = conn.execute("SELECT COUNT(*) FROM paper_memberships WHERE subtopic_id='sub'").fetchone()[0]
    assert n == 1, f"expected 1 row, got {n}"


def test_many_to_many_across_projects_and_subtopics():
    conn, _tmp = build_and_index(
        ["p1"],
        {
            "projects": [
                {"id": "a", "name": "A", "subtopics": [{"id": "a1", "name": "A1"}, {"id": "a2", "name": "A2"}]},
                {"id": "b", "name": "B", "subtopics": [{"id": "b1", "name": "B1"}]},
            ],
            "memberships": {
                "p1": {
                    "projects": [
                        {"project": "a", "subtopics": ["a1", "a2"]},
                        {"project": "b", "subtopics": ["b1"]},
                    ]
                }
            },
        },
    )
    projects = conn.execute(
        "SELECT COUNT(DISTINCT project_id) FROM paper_memberships WHERE paper_id='p1'"
    ).fetchone()[0]
    subs = conn.execute(
        "SELECT COUNT(*) FROM paper_memberships WHERE paper_id='p1' AND subtopic_id IS NOT NULL"
    ).fetchone()[0]
    assert projects == 2, f"expected membership in 2 projects, got {projects}"
    assert subs == 3, f"expected 3 subtopic memberships, got {subs}"


def test_unfiled_paper_has_no_memberships():
    conn, _tmp = build_and_index(
        ["filed", "unfiled"],
        {
            "projects": [{"id": "proj", "name": "Proj", "subtopics": []}],
            "memberships": {"filed": {"projects": [{"project": "proj", "subtopics": []}]}},
        },
    )
    rows = [
        r["paper_id"]
        for r in conn.execute(
            "SELECT p.paper_id FROM papers p LEFT JOIN paper_memberships m USING (paper_id) "
            "WHERE m.paper_id IS NULL"
        )
    ]
    assert rows == ["unfiled"], f"expected exactly ['unfiled'], got {rows}"


def test_membership_for_unknown_paper_is_skipped_not_fatal():
    # projects.yaml can name a paper that isn't in library/papers (e.g. it was
    # deleted). That must warn and skip, never crash the whole rebuild.
    conn, _tmp = build_and_index(
        ["real"],
        {
            "projects": [{"id": "proj", "name": "Proj", "subtopics": []}],
            "memberships": {
                "real": {"projects": [{"project": "proj", "subtopics": []}]},
                "ghost": {"projects": [{"project": "proj", "subtopics": []}]},
            },
        },
    )
    rows = [r["paper_id"] for r in conn.execute("SELECT paper_id FROM paper_memberships")]
    assert rows == ["real"], f"expected only the real paper to be filed, got {rows}"


def test_tag_used_in_membership_is_created_even_if_undeclared():
    conn, _tmp = build_and_index(
        ["p1"],
        {
            "projects": [],
            "tags": ["declared"],
            "memberships": {"p1": {"projects": [], "tags": ["declared", "ad-hoc"]}},
        },
    )
    tags = sorted(r["tag_id"] for r in conn.execute("SELECT tag_id FROM tags"))
    linked = sorted(r["tag_id"] for r in conn.execute("SELECT tag_id FROM paper_tags WHERE paper_id='p1'"))
    assert tags == ["ad-hoc", "declared"], f"got {tags}"
    assert linked == ["ad-hoc", "declared"], f"got {linked}"


def test_restructure_is_fully_rebuilt_not_merged_in():
    # catalog.db is a cache: structure removed from projects.yaml must vanish
    # on the next rebuild rather than lingering.
    doc_before = {
        "projects": [{"id": "old", "name": "Old", "subtopics": [{"id": "olds", "name": "OldSub"}]}],
        "memberships": {"p1": {"projects": [{"project": "old", "subtopics": ["olds"]}]}},
    }
    conn, tmp = build_and_index(["p1"], doc_before)
    assert conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 1
    conn.close()

    doc_after = {
        "projects": [{"id": "new", "name": "New", "subtopics": []}],
        "memberships": {"p1": {"projects": [{"project": "new", "subtopics": []}]}},
    }
    (tmp / "organization" / "projects.yaml").write_text(yaml.safe_dump(doc_after, sort_keys=False))
    rebuild_index.main()

    conn2 = sqlite3.connect(rebuild_index.DB_PATH)
    ids = [r[0] for r in conn2.execute("SELECT project_id FROM projects")]
    subs = conn2.execute("SELECT COUNT(*) FROM subtopics").fetchone()[0]
    memb = [r[0] for r in conn2.execute("SELECT project_id FROM paper_memberships")]
    assert ids == ["new"], f"stale project survived the rebuild: {ids}"
    assert subs == 0, f"stale subtopic survived the rebuild: {subs}"
    assert memb == ["new"], f"stale membership survived the rebuild: {memb}"
    conn2.close()
    shutil.rmtree(tmp, ignore_errors=True)


for fn in [
    test_duplicate_project_level_membership_collapses,
    test_duplicate_subtopic_membership_collapses,
    test_many_to_many_across_projects_and_subtopics,
    test_unfiled_paper_has_no_memberships,
    test_membership_for_unknown_paper_is_skipped_not_fatal,
    test_tag_used_in_membership_is_created_even_if_undeclared,
    test_restructure_is_fully_rebuilt_not_merged_in,
]:
    check(fn.__name__.replace("test_", "").replace("_", " "), fn)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
