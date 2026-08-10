"""Extraction pipeline: PDF -> page-anchored text (extracted.md) + figure crops.

Uses PyMuPDF for both text extraction and image cropping (per spec 5.3) so a
single library covers FR-5.1 (text + page anchors) and FR-5.2 (figure/table
images) without stitching two tools together.
"""
from __future__ import annotations

import pathlib
import re
from dataclasses import dataclass, field

import docx
import pymupdf
import yaml

MIN_CHARS_PER_PAGE = 30  # below this, a page is treated as image-only (FR-5.3)
MIN_FIGURE_DIM = 50  # px on the page, filters out icons/logos/rules

FIGURE_CAPTION_RE = re.compile(
    r"^(Fig(?:ure)?\.?\s*\d+[a-zA-Z]?|Table\s*\d+[a-zA-Z]?)\b[:.]?", re.IGNORECASE
)


@dataclass
class Figure:
    label: str
    page_number: int | None  # None for formats with no page model (.docx)
    image_path: str  # relative to paper dir, e.g. "figures/p3-figure-1.png"


@dataclass
class ExtractionResult:
    extracted_text_path: str
    page_count: int
    figures: list[Figure] = field(default_factory=list)
    ocr_needed_pages: list[int] = field(default_factory=list)


def extract_paper(paper_dir: pathlib.Path) -> ExtractionResult:
    paper_dir = pathlib.Path(paper_dir)
    pdf_path = paper_dir / "source.pdf"
    figures_dir = paper_dir / "figures"
    figures_dir.mkdir(exist_ok=True)

    doc = pymupdf.open(pdf_path)
    page_count = doc.page_count
    md_parts = []
    ocr_needed: list[int] = []
    figures: list[Figure] = []

    for page_index in range(page_count):
        page = doc[page_index]
        page_number = page_index + 1
        text = page.get_text().strip()

        md_parts.append(f"\n\n<!-- page:{page_number} -->\n\n{text}")
        if len(text) < MIN_CHARS_PER_PAGE:
            ocr_needed.append(page_number)

        figures.extend(_extract_page_figures(page, page_number, figures_dir))

    doc.close()

    extracted_md = "".join(md_parts).strip() + "\n"
    (paper_dir / "extracted.md").write_text(extracted_md)

    return ExtractionResult(
        extracted_text_path="extracted.md",
        page_count=page_count,
        figures=figures,
        ocr_needed_pages=ocr_needed,
    )


@dataclass
class SupplementaryExtraction:
    filename: str
    extracted_text_path: str | None = None  # relative to paper_dir
    page_count: int | None = None  # PDFs only
    ocr_needed_pages: list[int] = field(default_factory=list)  # PDFs only
    figures: list[Figure] = field(default_factory=list)
    error: str | None = None


def _pdf_text_with_page_anchors(pdf_path: pathlib.Path) -> tuple[str, int, list[int]]:
    doc = pymupdf.open(pdf_path)
    page_count = doc.page_count
    md_parts = []
    ocr_needed: list[int] = []
    for page_index in range(page_count):
        text = doc[page_index].get_text().strip()
        md_parts.append(f"\n\n<!-- page:{page_index + 1} -->\n\n{text}")
        if len(text) < MIN_CHARS_PER_PAGE:
            ocr_needed.append(page_index + 1)
    doc.close()
    return "".join(md_parts).strip() + "\n", page_count, ocr_needed


def _pdf_figures(pdf_path: pathlib.Path, figures_dir: pathlib.Path, prefix: str) -> list[Figure]:
    """Crop figures out of a supplementary PDF, reusing the main-paper logic.

    Filenames are prefixed with the SI file's stem so multiple SI PDFs in one
    paper can't collide on `p3-figure-1.png`.
    """
    figures_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf_path)
    figures: list[Figure] = []
    try:
        for page_index in range(doc.page_count):
            for fig in _extract_page_figures(doc[page_index], page_index + 1, figures_dir):
                # _extract_page_figures wrote "figures/<name>"; move it under
                # the SI figures dir with the per-file prefix.
                old_name = pathlib.PurePosixPath(fig.image_path).name
                new_name = f"{prefix}-{old_name}"
                (figures_dir / old_name).rename(figures_dir / new_name)
                figures.append(
                    Figure(
                        label=fig.label,
                        page_number=fig.page_number,
                        image_path=f"supplementary/figures/{new_name}",
                    )
                )
    finally:
        doc.close()
    return figures


def _docx_text(docx_path: pathlib.Path) -> str:
    document = docx.Document(docx_path)
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n\n".join(parts) + "\n"


def _docx_images(docx_path: pathlib.Path, figures_dir: pathlib.Path, prefix: str) -> list[Figure]:
    """Pull embedded images out of a .docx.

    A .docx has no page model (pagination is a rendering-time concern), so
    these carry page_number=None rather than a fabricated page.
    """
    document = docx.Document(docx_path)
    figures_dir.mkdir(parents=True, exist_ok=True)
    figures: list[Figure] = []
    image_rels = [rel for rel in document.part.rels.values() if "image" in rel.reltype]
    # Number by image order, not by relationship-table index -- rel ids are
    # shared with styles/fonts/etc. and would produce gaps like "Image 9".
    for i, rel in enumerate(image_rels, start=1):
        part = rel.target_part
        suffix = pathlib.PurePosixPath(str(part.partname)).suffix or ".png"
        filename = f"{prefix}-image-{i}{suffix}"
        (figures_dir / filename).write_bytes(part.blob)
        figures.append(
            Figure(
                label=f"Image {i}",
                page_number=None,
                image_path=f"supplementary/figures/{filename}",
            )
        )
    return figures


# Only PDF and DOCX get text extraction -- other supplementary formats
# (datasets, spreadsheets, archives) are kept as-is, not text-extractable
# the same way.
def extract_supplementary_files(paper_dir: pathlib.Path) -> list[SupplementaryExtraction]:
    paper_dir = pathlib.Path(paper_dir)
    supp_dir = paper_dir / "supplementary"
    if not supp_dir.exists():
        return []

    results = []
    for file_path in sorted(supp_dir.iterdir()):
        if not file_path.is_file():
            continue
        suffix = file_path.suffix.lower()
        if suffix not in (".pdf", ".docx"):
            continue

        out_path = supp_dir / f"{file_path.stem}.extracted.md"
        si_figures_dir = supp_dir / "figures"
        try:
            if suffix == ".pdf":
                text, page_count, ocr_needed = _pdf_text_with_page_anchors(file_path)
                out_path.write_text(text)
                results.append(
                    SupplementaryExtraction(
                        filename=file_path.name,
                        extracted_text_path=f"supplementary/{out_path.name}",
                        page_count=page_count,
                        ocr_needed_pages=ocr_needed,
                        figures=_pdf_figures(file_path, si_figures_dir, file_path.stem),
                    )
                )
            else:  # .docx
                text = _docx_text(file_path)
                out_path.write_text(text)
                results.append(
                    SupplementaryExtraction(
                        filename=file_path.name,
                        extracted_text_path=f"supplementary/{out_path.name}",
                        figures=_docx_images(file_path, si_figures_dir, file_path.stem),
                    )
                )
        except Exception as e:
            results.append(SupplementaryExtraction(filename=file_path.name, error=str(e)))

    return results


def _extract_page_figures(page, page_number: int, figures_dir: pathlib.Path) -> list[Figure]:
    figures = []
    caption_lines = _find_caption_lines(page)
    seen_labels: set[str] = set()

    for idx, img in enumerate(page.get_images(full=True), start=1):
        xref = img[0]
        rects = page.get_image_rects(xref)
        if not rects:
            continue
        rect = rects[0]
        if rect.width < MIN_FIGURE_DIM or rect.height < MIN_FIGURE_DIM:
            continue

        label = _match_caption(rect, caption_lines) or f"Figure (p{page_number}-{idx})"
        if label in seen_labels:
            label = f"{label} ({idx})"
        seen_labels.add(label)

        safe = re.sub(r"[^a-zA-Z0-9]+", "-", label).strip("-").lower() or str(idx)
        filename = f"p{page_number}-{safe}.png"
        pix = page.get_pixmap(clip=rect, dpi=200)
        pix.save(figures_dir / filename)

        figures.append(Figure(label=label, page_number=page_number, image_path=f"figures/{filename}"))

    return figures


def _find_caption_lines(page) -> list[tuple[str, "pymupdf.Rect"]]:
    lines = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            line_text = "".join(span["text"] for span in line["spans"]).strip()
            if not line_text:
                continue
            if FIGURE_CAPTION_RE.match(line_text):
                lines.append((line_text[:120], pymupdf.Rect(line["bbox"])))
    return lines


def _match_caption(image_rect, caption_lines) -> str | None:
    best, best_dist = None, None
    for text, rect in caption_lines:
        vertical_gap = rect.y0 - image_rect.y1  # caption normally sits below the image
        if vertical_gap < -10 or vertical_gap > 150:
            continue
        horiz_overlap = min(rect.x1, image_rect.x1) - max(rect.x0, image_rect.x0)
        if horiz_overlap < 0:
            continue
        dist = abs(vertical_gap)
        if best_dist is None or dist < best_dist:
            best_dist, best = dist, text
    return best


def write_extraction_metadata(
    paper_dir: pathlib.Path,
    result: ExtractionResult,
    supplementary_results: list[SupplementaryExtraction] | None = None,
) -> None:
    """Merge extraction results into meta.yaml -- figures linked by page/label (FR-5.2)."""
    paper_dir = pathlib.Path(paper_dir)
    meta_path = paper_dir / "meta.yaml"
    meta = yaml.safe_load(meta_path.read_text()) or {}

    meta["figures"] = [
        {"label": f.label, "page_number": f.page_number, "image_path": f.image_path}
        for f in result.figures
    ]
    meta["extraction"] = {
        "page_count": result.page_count,
        "ocr_needed_pages": result.ocr_needed_pages,
    }
    if supplementary_results is not None:
        meta["supplementary_extraction"] = [
            {
                "filename": s.filename,
                "extracted_text_path": s.extracted_text_path,
                "page_count": s.page_count,
                "ocr_needed_pages": s.ocr_needed_pages,
                "figures": [
                    {"label": f.label, "page_number": f.page_number, "image_path": f.image_path}
                    for f in s.figures
                ],
                "error": s.error,
            }
            for s in supplementary_results
        ]

    meta_path.write_text(yaml.safe_dump(meta, sort_keys=False, allow_unicode=True))
