"""Acquisition pipeline: resolve metadata, dedupe, persist a captured paper.

Per FR-9.4/FR-9.7, this module never independently fetches a PDF from a
publisher -- it only persists PDF bytes the caller already has (downloaded
from an open-access source, or captured from an already-open browser tab).
Metadata lookup (Crossref, by DOI) is the one network call this module makes.
"""
from __future__ import annotations

import datetime
import pathlib
import re
import unicodedata
from dataclasses import dataclass, field

import requests
import yaml

CROSSREF_API = "https://api.crossref.org/works/{doi}"


class MetadataFetchError(RuntimeError):
    """Raised when a DOI can't be resolved to metadata."""


@dataclass
class PaperMetadata:
    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    pmid: str | None = None
    abstract: str | None = None


@dataclass
class CaptureResult:
    status: str  # "captured" | "duplicate" | "failed"
    paper_id: str | None = None
    reason: str | None = None
    supplementary_saved: int = 0


def looks_like_pdf(data: bytes) -> bool:
    return data[:4] == b"%PDF"


def _safe_filename(name: str, fallback: str) -> str:
    """Basename only, no path separators -- caller-supplied filenames must
    never be used to write outside paper_dir/supplementary/."""
    name = pathlib.PurePosixPath(name.replace("\\", "/")).name
    name = re.sub(r"[\x00-\x1f]", "", name).strip()
    return name or fallback


def normalize_doi(doi: str) -> str:
    doi = doi.strip()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi, flags=re.IGNORECASE)
    return doi


def fetch_crossref_metadata(
    doi: str, *, contact_email: str | None = None, session: requests.Session | None = None
) -> PaperMetadata:
    doi = normalize_doi(doi)
    headers = {}
    if contact_email:
        headers["User-Agent"] = f"paper-library-scaffold/0.1 (mailto:{contact_email})"
    http = session or requests
    resp = http.get(CROSSREF_API.format(doi=doi), headers=headers, timeout=15)
    if resp.status_code == 404:
        raise MetadataFetchError(f"DOI not found in Crossref: {doi}")
    resp.raise_for_status()
    msg = resp.json()["message"]

    authors = []
    for a in msg.get("author", []):
        given, family = a.get("given", ""), a.get("family", "")
        name = f"{family}, {given}".strip(", ") if family else a.get("name", "")
        if name:
            authors.append(name)

    year = None
    for date_key in ("published-print", "published-online", "issued"):
        parts = msg.get(date_key, {}).get("date-parts")
        if parts and parts[0] and parts[0][0]:
            year = parts[0][0]
            break

    container = msg.get("container-title")
    venue = container[0] if container else None

    title_list = msg.get("title") or []
    title = title_list[0] if title_list else doi

    abstract = msg.get("abstract")
    if abstract:
        abstract = re.sub(r"<[^>]+>", "", abstract).strip()

    return PaperMetadata(
        title=title, authors=authors, year=year, venue=venue, doi=doi, abstract=abstract
    )


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text or "paper"


def make_paper_id(metadata: PaperMetadata, library_root: pathlib.Path) -> str:
    first_author_last = metadata.authors[0].split(",")[0] if metadata.authors else "unknown"
    base = slugify(f"{first_author_last}-{metadata.year or 'nd'}")
    papers_dir = library_root / "papers"
    existing = {p.name for p in papers_dir.iterdir()} if papers_dir.exists() else set()
    candidate, n = base, 2
    while candidate in existing:
        candidate = f"{base}-{n}"
        n += 1
    return candidate


def find_existing_paper_by_doi(library_root: pathlib.Path, doi: str) -> str | None:
    doi_norm = normalize_doi(doi).lower()
    papers_dir = library_root / "papers"
    if not papers_dir.exists():
        return None
    for paper_dir in papers_dir.iterdir():
        meta_path = paper_dir / "meta.yaml"
        if not meta_path.exists():
            continue
        data = yaml.safe_load(meta_path.read_text()) or {}
        existing_doi = data.get("doi")
        if existing_doi and normalize_doi(str(existing_doi)).lower() == doi_norm:
            return paper_dir.name
    return None


def capture_paper(
    library_root: pathlib.Path,
    *,
    pdf_bytes: bytes,
    doi: str | None = None,
    source_url: str | None = None,
    publisher: str = "other",
    fallback_title: str | None = None,
    contact_email: str | None = None,
    supplementary: list[tuple[str, bytes]] | None = None,
) -> CaptureResult:
    """Persist a captured paper: dedupe, assign paper_id, write source.pdf + meta.yaml.

    Lands unfiled -- no project/subtopic membership is written here (FR-9.5);
    that's a separate step against organization/projects.yaml.

    `supplementary` is a list of (filename, bytes) for any SI/datasets/code
    the caller found alongside the main PDF (FR-1.1). Best-effort: a bad file
    there doesn't fail the whole capture, since the main document is what
    matters most.
    """
    library_root = pathlib.Path(library_root)
    (library_root / "papers").mkdir(parents=True, exist_ok=True)

    if not looks_like_pdf(pdf_bytes):
        return CaptureResult(
            status="failed",
            reason=(
                "downloaded content is not a valid PDF (missing %PDF header) -- "
                "likely a paywall/login interstitial was captured instead of the "
                "actual document"
            ),
        )

    if doi:
        existing = find_existing_paper_by_doi(library_root, doi)
        if existing:
            return CaptureResult(status="duplicate", paper_id=existing)
        try:
            metadata = fetch_crossref_metadata(doi, contact_email=contact_email)
        except (MetadataFetchError, requests.RequestException) as e:
            return CaptureResult(status="failed", reason=str(e))
    else:
        metadata = PaperMetadata(title=fallback_title or source_url or "Untitled capture")

    paper_id = make_paper_id(metadata, library_root)
    paper_dir = library_root / "papers" / paper_id
    paper_dir.mkdir(parents=True)
    supplementary_dir = paper_dir / "supplementary"
    supplementary_dir.mkdir(exist_ok=True)
    (paper_dir / "figures").mkdir(exist_ok=True)
    (paper_dir / "source.pdf").write_bytes(pdf_bytes)

    saved_supplementary: list[str] = []
    for i, (filename, file_bytes) in enumerate(supplementary or []):
        if not file_bytes:
            continue
        safe_name = _safe_filename(filename, fallback=f"supplementary-{i + 1}")
        # Guard against collisions after sanitization (e.g. two files that
        # both sanitize down to the same basename).
        candidate, n = safe_name, 2
        while (supplementary_dir / candidate).exists():
            stem = pathlib.PurePosixPath(safe_name).stem
            suffix = pathlib.PurePosixPath(safe_name).suffix
            candidate = f"{stem}-{n}{suffix}"
            n += 1
        (supplementary_dir / candidate).write_bytes(file_bytes)
        saved_supplementary.append(candidate)

    meta = {
        "paper_id": paper_id,
        "title": metadata.title,
        "authors": metadata.authors,
        "year": metadata.year,
        "venue": metadata.venue,
        "doi": metadata.doi,
        "arxiv_id": metadata.arxiv_id,
        "pmid": metadata.pmid,
        "abstract": metadata.abstract,
        "source_url": source_url,
        "publisher": publisher,
        "date_added": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "read_status": "unread",
        "rating": None,
        "key_finding": None,
        "notes": "",
        "version": 1,
        "files": {
            "pdf": "source.pdf",
            "extracted_text": "extracted.md",
            "figures_dir": "figures/",
            "supplementary_dir": "supplementary/",
        },
        "supplementary_files": saved_supplementary,
    }
    (paper_dir / "meta.yaml").write_text(yaml.safe_dump(meta, sort_keys=False, allow_unicode=True))

    return CaptureResult(status="captured", paper_id=paper_id, supplementary_saved=len(saved_supplementary))
