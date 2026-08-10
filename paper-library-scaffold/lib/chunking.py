"""Split page-anchored extracted.md text into retrieval chunks.

Chunks stay within a single page (page anchors from lib.extraction), and are
merged/split by paragraph so each chunk lands in a reasonable size band for
embedding and citation precision (FR-6.3: every retrieved chunk carries
paper + page granularity).
"""
from __future__ import annotations

import re

PAGE_ANCHOR_RE = re.compile(r"<!-- page:(\d+) -->\n\n")
MAX_CHUNK_CHARS = 1200


def _chunk_one_page(page_text: str, page_number: int | None, max_chars: int) -> list[dict]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", page_text) if p.strip()]
    chunks = []
    buf = ""
    for para in paragraphs:
        if buf and len(buf) + len(para) + 2 > max_chars:
            chunks.append({"page_number": page_number, "section": None, "text": buf.strip()})
            buf = para
        else:
            buf = f"{buf}\n\n{para}" if buf else para
    if buf:
        chunks.append({"page_number": page_number, "section": None, "text": buf.strip()})
    return chunks


def chunk_extracted_text(extracted_md: str, max_chars: int = MAX_CHUNK_CHARS) -> list[dict]:
    """Split extracted text into chunks, one page at a time where pages exist.

    Text with no page anchors at all (a .docx supplementary file, say -- a
    .docx has no page model until it's rendered) still gets chunked, with
    page_number None. Returning [] for those would have silently made every
    pageless supplementary document unsearchable.
    """
    parts = PAGE_ANCHOR_RE.split(extracted_md)

    if len(parts) == 1:
        return _chunk_one_page(parts[0], None, max_chars)

    chunks = []
    # parts alternates [preamble, page_num, page_text, page_num, page_text, ...]
    for i in range(1, len(parts), 2):
        page_number = int(parts[i])
        page_text = parts[i + 1] if i + 1 < len(parts) else ""
        chunks.extend(_chunk_one_page(page_text, page_number, max_chars))

    return chunks
