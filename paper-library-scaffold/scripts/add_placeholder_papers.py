#!/usr/bin/env python3
"""Add (or remove) clearly-marked placeholder papers for trying out the dashboard.

These are synthetic records, not real papers: every one has `doi: null` so
nothing here can be mistaken for a real bibliographic entry, a paper_id
prefixed `placeholder-`, and a notes field saying so. They exist only to give
the organization tree something to look at before the library fills up.

Usage:
    python3 scripts/add_placeholder_papers.py            # create them
    python3 scripts/add_placeholder_papers.py --remove   # delete them all

Nothing else in the system special-cases these -- they're ordinary papers
with no PDF, so they index and file exactly like a real capture would.
Re-run rebuild_index.py afterwards (or let the dashboard do it).
"""
from __future__ import annotations

import argparse
import datetime
import pathlib
import shutil
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAPERS_DIR = ROOT / "library" / "papers"
PREFIX = "placeholder-"

PLACEHOLDERS = [
    {
        "slug": "interfacial-water",
        "title": "Interfacial water structure at the air-droplet boundary",
        "authors": ["Placeholder, A.", "Example, B."],
        "year": 2024,
        "venue": "Journal of Placeholder Chemistry",
        "read_status": "read",
        "rating": 4,
        "key_finding": "Hydrogen-bond network at the droplet surface differs sharply from bulk water.",
    },
    {
        "slug": "co2-reduction-tio2",
        "title": "Photocatalytic CO2 reduction on modified TiO2 surfaces",
        "authors": ["Placeholder, C."],
        "year": 2023,
        "venue": "Journal of Placeholder Catalysis",
        "read_status": "read",
        "rating": 3,
        "key_finding": "Surface modification shifts product selectivity toward CO.",
    },
    {
        "slug": "h2o2-microdroplets",
        "title": "Kinetics of spontaneous H2O2 formation in water microdroplets",
        "authors": ["Placeholder, D.", "Example, E."],
        "year": 2025,
        "venue": "Journal of Placeholder Physical Chemistry",
        "read_status": "unread",
        "rating": None,
        "key_finding": None,
    },
    {
        "slug": "single-atom-n2",
        "title": "Single-atom catalysts for ambient nitrogen reduction",
        "authors": ["Placeholder, F."],
        "year": 2024,
        "venue": "Placeholder Catalysis Letters",
        "read_status": "unread",
        "rating": 5,
        "key_finding": "Isolated metal sites outperform nanoparticles at low overpotential.",
    },
    {
        "slug": "cn-coupling-photocat",
        "title": "Visible-light-driven C-N coupling with heterogeneous photocatalysts",
        "authors": ["Placeholder, G.", "Example, H."],
        "year": 2026,
        "venue": "Journal of Placeholder Synthesis",
        "read_status": "unread",
        "rating": None,
        "key_finding": None,
    },
    {
        "slug": "2d-heterojunctions",
        "title": "Charge separation dynamics in 2D semiconductor heterojunctions",
        "authors": ["Placeholder, I."],
        "year": 2023,
        "venue": "Placeholder Materials",
        "read_status": "read",
        "rating": 4,
        "key_finding": "Type-II band alignment extends carrier lifetime by an order of magnitude.",
    },
    {
        "slug": "ms-reactive-intermediates",
        "title": "Mass spectrometry of reactive intermediates in sprayed droplets",
        "authors": ["Placeholder, J.", "Example, K."],
        "year": 2025,
        "venue": "Journal of Placeholder Spectrometry",
        "read_status": "unread",
        "rating": None,
        "key_finding": None,
    },
    {
        "slug": "field-effects-interfaces",
        "title": "Electric field effects on reaction rates at aqueous interfaces",
        "authors": ["Placeholder, L."],
        "year": 2024,
        "venue": "Journal of Placeholder Chemistry",
        "read_status": "unread",
        "rating": 2,
        "key_finding": "Rate enhancement scales with interfacial field strength.",
    },
]


def create() -> int:
    PAPERS_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    made = 0
    for spec in PLACEHOLDERS:
        paper_id = f"{PREFIX}{spec['slug']}"
        paper_dir = PAPERS_DIR / paper_id
        if paper_dir.exists():
            print(f"  exists, skipping: {paper_id}")
            continue
        paper_dir.mkdir(parents=True)
        (paper_dir / "figures").mkdir()
        (paper_dir / "supplementary").mkdir()
        meta = {
            "paper_id": paper_id,
            "title": spec["title"],
            "authors": spec["authors"],
            "year": spec["year"],
            "venue": spec["venue"],
            "doi": None,
            "arxiv_id": None,
            "pmid": None,
            "abstract": None,
            "source_url": None,
            "publisher": "other",
            "date_added": now,
            "read_status": spec["read_status"],
            "rating": spec["rating"],
            "key_finding": spec["key_finding"],
            "notes": "PLACEHOLDER — synthetic record for dashboard testing, not a real paper.",
            "version": 1,
            "files": {
                "pdf": None,
                "extracted_text": None,
                "figures_dir": "figures/",
                "supplementary_dir": "supplementary/",
            },
        }
        (paper_dir / "meta.yaml").write_text(yaml.safe_dump(meta, sort_keys=False, allow_unicode=True))
        made += 1
        print(f"  created {paper_id}")
    return made


def remove() -> int:
    if not PAPERS_DIR.exists():
        return 0
    removed = 0
    for paper_dir in sorted(PAPERS_DIR.iterdir()):
        if paper_dir.is_dir() and paper_dir.name.startswith(PREFIX):
            shutil.rmtree(paper_dir)
            removed += 1
            print(f"  removed {paper_dir.name}")
    return removed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remove", action="store_true", help="delete all placeholder-* papers")
    args = parser.parse_args()

    if args.remove:
        n = remove()
        print(f"Removed {n} placeholder paper(s). Re-run scripts/rebuild_index.py.")
    else:
        n = create()
        print(f"Created {n} placeholder paper(s). Re-run scripts/rebuild_index.py.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
