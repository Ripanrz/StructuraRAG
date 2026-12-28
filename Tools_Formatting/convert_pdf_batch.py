"""Convert regulatory PDFs to the observed DOCX DSL format.

LLM providers:
  openai  - Responses API using OPENAI_API_KEY (or OPENAI_BEARER_TOKEN)
  codex   - codex exec using the locally authenticated Codex CLI

Only the batch page text/layout is sent to the configured model provider.
Images are extracted locally and inserted into DOCX at their DSL anchor.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections import Counter

try:
    from Tools_Formatting.unlimited_ocr import parse_page_image, page_quality_needs_ocr
except ModuleNotFoundError:  # Support direct execution: python Tools_Formatting/convert_pdf_batch.py
    from unlimited_ocr import parse_page_image, page_quality_needs_ocr
from pathlib import Path
from typing import Any

import pymupdf as fitz
from docx import Document
from docx.shared import Inches

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "pdf-e-hukum"
DEFAULT_OUTPUT = ROOT / "docx-e-hukum-generated"
PROFILE_PATH = Path(__file__).with_name("gold_standard_profile.json")
SUMMARY_PATH = Path(__file__).with_name("gold_standard_rules.md")
NOISE_PATTERNS = [
    # Remove only standalone watermark/metadata blocks. A substantive paragraph
    # that merely mentions "E-Hukum" or a registration number must be retained.
    re.compile(r"^\s*e[\s-]?hukum\s*$", re.I),
    re.compile(r"^\s*\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\s+\d{1,2}:\d{2}(?::\d{2})?\s*$"),
    re.compile(r"^\s*diverifikasi\s+oleh(?:\s+.*)?$", re.I),
    re.compile(r"^\s*nomor\s+registrasi(?:\s+.*)?$", re.I),
]
IMAGE_TOKEN_RE = re.compile(r"\[\[IMAGE:([A-Za-z0-9_-]+)\]\]")
TABLE_TOKEN_RE = re.compile(r"@TABLE_(?:START|END)")


def normalized(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\ufffd", "�")
    return "\n".join(re.sub(r"[ \t]+", " ", part).strip() for part in text.splitlines()).strip()


def is_noise(text: str, repeated: set[str]) -> bool:
    cleaned = normalized(text)
    if not cleaned:
        return True
    if cleaned.casefold() in repeated:
        return True
    return any(pattern.fullmatch(cleaned) for pattern in NOISE_PATTERNS)


def repeated_margin_text(pdf: fitz.Document) -> set[str]:
    counts: Counter[str] = Counter()
    for page in pdf:
        height = page.rect.height
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:
                continue
            text = normalized("\n".join(
                " ".join(span.get("text", "") for span in line.get("spans", []))
                for line in block.get("lines", [])
            ))
            y0, y1 = block["bbox"][1], block["bbox"][3]
            if text and len(text) < 180 and (y0 < height * .12 or y1 > height * .88):
                counts[text.casefold()] += 1
    minimum = max(2, (len(pdf) + 3) // 4)
    return {value for value, count in counts.items() if count >= minimum}




def _is_page_background(rect: fitz.Rect, page_rect: fitz.Rect, threshold: float = 0.65) -> bool:
    """Return true for image/drawing regions that cover most of a PDF page."""
    clipped = fitz.Rect(rect) & fitz.Rect(page_rect)
    page_area = max(1.0, page_rect.width * page_rect.height)
    return (clipped.width * clipped.height / page_area) >= threshold


def _is_decorative_cover_asset(rect: fitz.Rect, page_rect: fitz.Rect, page_number: int) -> bool:
    """Filter narrow raster title strips on the cover while retaining real figures."""
    if page_number != 1:
        return False
    clipped = fitz.Rect(rect) & fitz.Rect(page_rect)
    if clipped.is_empty:
        return False
    width_ratio = clipped.width / max(1.0, page_rect.width)
    height_ratio = clipped.height / max(1.0, page_rect.height)
    aspect = clipped.width / max(1.0, clipped.height)
    return width_ratio >= 0.32 and height_ratio <= 0.09 and aspect >= 3.5


def _is_blank_raster(image_bytes: bytes, sample_side: int = 24) -> bool:
    """Detect uniform/empty raster blocks that otherwise render as black rectangles.

    PyMuPDF can expose some masked or unsupported PDF image XObjects as a
    constant-color RGB buffer. Sampling a small grid avoids scanning every pixel.
    """
    try:
        pixmap = fitz.Pixmap(image_bytes)
        channels = pixmap.n - (1 if pixmap.alpha else 0)
        if pixmap.width < 2 or pixmap.height < 2 or channels < 1:
            return True
        samples = pixmap.samples
        stride = pixmap.n
        colors = set()
        for row in range(sample_side):
            y = min(pixmap.height - 1, round(row * (pixmap.height - 1) / max(1, sample_side - 1)))
            for col in range(sample_side):
                x = min(pixmap.width - 1, round(col * (pixmap.width - 1) / max(1, sample_side - 1)))
                offset = (y * pixmap.width + x) * stride
                colors.add(tuple(samples[offset:offset + channels]))
                if len(colors) > 1:
                    return False
        return True
    except Exception:
        # An image that cannot be decoded for inspection should be retained.
        return False


def _reading_order_keyed(events: list[dict[str, Any]], page_width: float) -> list[dict[str, Any]]:
    """Order clearly separated two-column pages column-wise; otherwise use y/x."""
    positioned = []
    for event in events:
        raw = event.get("_bbox")
        if raw:
            positioned.append((event, fitz.Rect(raw)))
    narrow = [
        (event, rect) for event, rect in positioned
        if rect.width < page_width * 0.68 and event.get("kind") in {"text", "table"}
    ]
    centers = sorted((rect.x0 + rect.x1) / 2 for _, rect in narrow)
    split = None
    largest_gap = 0.0
    for left, right in zip(centers, centers[1:]):
        gap = right - left
        if gap > largest_gap:
            largest_gap, split = gap, (left + right) / 2
    if split is not None and largest_gap >= page_width * 0.18:
        left_items = [(event, rect) for event, rect in narrow if (rect.x0 + rect.x1) / 2 < split]
        right_items = [(event, rect) for event, rect in narrow if (rect.x0 + rect.x1) / 2 >= split]
        if len(left_items) >= 2 and len(right_items) >= 2:
            left_edge = max(rect.x1 for _, rect in left_items)
            right_edge = min(rect.x0 for _, rect in right_items)
            if right_edge - left_edge >= page_width * 0.04:
                full_width = [
                    (event, rect) for event, rect in positioned
                    if rect.width >= page_width * 0.68
                ]
                def column_key(item: tuple[dict[str, Any], fitz.Rect]) -> tuple[int, int, float, float]:
                    event, rect = item
                    # Use the bottom edge of full-width blocks as a region boundary.
                    # This keeps section titles between the preceding and following columns.
                    region = sum(1 for _, boundary in full_width if boundary.y1 < rect.y0)
                    column = 2 if rect.width >= page_width * 0.68 else (
                        0 if (rect.x0 + rect.x1) / 2 < split else 1
                    )
                    return (region, column, rect.y0, rect.x0)
                positioned_ids = {id(event) for event, _ in positioned}
                ordered = [event for event, _ in sorted(positioned, key=column_key)]
                ordered.extend(event for event in events if id(event) not in positioned_ids)
                return ordered
    return sorted(events, key=lambda event: (
        event.get("y", 0.0), event.get("x", 0.0), event.get("source_order", 0)
    ))


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Hash a file incrementally so large PDFs are not read into memory at once."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _legal_unit_transition(line: str, current: dict[str, str]) -> dict[str, str] | None:
    """Track explicit Pasal, Ayat and numbered/lettered sub-unit labels."""
    pasal = re.match(r"^(Pasal)\s+(\d+[A-Za-z]?)\b", line, re.I)
    if pasal:
        return {"pasal": f"{pasal.group(1).title()} {pasal.group(2)}"}

    ayat = re.match(r"^(?:Ayat\s*)?(\(\d+\))(?=\s|$)", line, re.I)
    if ayat and (line.startswith("(") or line.lower().startswith("ayat")):
        updated = dict(current)
        updated.pop("butir", None)
        updated["ayat"] = ayat.group(1)
        return updated

    subletter = re.match(r"^\(?([a-z])\)?[.)]\s+\S", line, re.I)
    if subletter:
        updated = dict(current)
        updated["butir"] = f"{subletter.group(1).lower()})"
        return updated

    subnumber = re.match(r"^\(?(\d+)\)?[.)]\s+\S", line)
    if subnumber:
        updated = dict(current)
        updated["butir"] = f"{subnumber.group(1)}."
        return updated

    return None


def _split_rag_paragraph(text: str, budget: int) -> list[tuple[str, str]]:
    """Split oversized prose at sentence/word boundaries, preserving every token."""
    if len(text) <= budget:
        return [(text, "whole_paragraph")]

    sentences = [
        part.strip()
        for part in re.split(r"(?<=[.!?;:])\s+", text)
        if part.strip()
    ] or [text]
    pieces: list[tuple[str, str]] = []
    current = ""

    for sentence in sentences:
        if len(sentence) <= budget:
            candidate = f"{current} {sentence}".strip() if current else sentence
            if len(candidate) <= budget:
                current = candidate
            else:
                if current:
                    pieces.append((current, "sentence_boundary"))
                current = sentence
            continue

        if current:
            pieces.append((current, "sentence_boundary"))
            current = ""

        words = sentence.split()
        group: list[str] = []
        group_chars = 0
        for word in words:
            if len(word) > budget:
                if group:
                    pieces.append((" ".join(group), "word_boundary"))
                    group, group_chars = [], 0
                pieces.append((word, "unbreakable_token"))
                continue
            projected = group_chars + len(word) + (1 if group else 0)
            if group and projected > budget:
                pieces.append((" ".join(group), "word_boundary"))
                group, group_chars = [word], len(word)
            else:
                group.append(word)
                group_chars = projected
        if group:
            current = " ".join(group)

    if current:
        pieces.append((current, "sentence_boundary" if len(sentences) > 1 else "word_boundary"))

    if " ".join(piece for piece, _reason in pieces).split() != text.split():
        raise ValueError("Pemotongan paragraf mengubah atau menghilangkan token sumber.")
    return pieces


def summarize_rag_chunks(chunks: list[dict[str, Any]], target_chars: int) -> dict[str, Any]:
    """Create document-level audit counters for chunk size and preserved source coverage."""
    sizes = [int(chunk.get("metadata", {}).get("content_chars", len(chunk.get("content", "")))) for chunk in chunks]
    pages = sorted({
        int(page)
        for chunk in chunks
        for page in chunk.get("metadata", {}).get("source_pages", [])
    })
    return {
        "schema_version": "2.0",
        "strategy": "structure-aware-legal-v2",
        "target_chars": target_chars,
        "chunk_count": len(chunks),
        "average_chars": round(sum(sizes) / len(sizes), 2) if sizes else 0,
        "max_chars_actual": max(sizes, default=0),
        "chunks_over_target": sum(size > target_chars for size in sizes),
        "paragraph_split_parts": sum(len(c["metadata"].get("paragraph_parts", [])) for c in chunks),
        "table_parts": sum(len(c["metadata"].get("table_parts", [])) for c in chunks),
        "oversized_atomic_units": sum(len(c["metadata"].get("oversized_atomic_units", [])) for c in chunks),
        "pages_covered": pages,
    }


def build_rag_chunks(
    dsl: str, source_name: str, max_chars: int = 3500, document_id: str | None = None
) -> list[dict[str, Any]]:
    """Create deterministic legal-aware chunks while retaining main-branch table provenance."""
    if max_chars < 300:
        raise ValueError("--chunk-max-chars harus minimal 300.")
    document_id = (document_id or hashlib.sha256(source_name.encode("utf-8")).hexdigest())[:12]

    heading_path: dict[int, str] = {}
    legal_path: dict[str, str] = {}
    blocks: list[dict[str, Any]] = []
    page_number = 1
    paragraph_index = 0
    table_index = 0
    paragraph_lines: list[str] = []
    paragraph_page = page_number
    paragraph_pages: list[int] = []
    paragraph_heading: dict[int, str] = {}
    paragraph_legal: dict[str, str] = {}
    table_lines: list[str] | None = None
    table_pages: list[int] = []

    def flush_paragraph() -> None:
        nonlocal paragraph_lines, paragraph_index
        if not paragraph_lines:
            return
        content = " ".join(part.strip() for part in paragraph_lines if part.strip()).strip()
        paragraph_lines = []
        if not content:
            return
        paragraph_index += 1
        blocks.append({
            "content": content,
            "type": "paragraph",
            "page": paragraph_page,
            "pages": sorted(set(paragraph_pages or [paragraph_page])),
            "heading_path": dict(paragraph_heading),
            "legal_path": dict(paragraph_legal),
            "paragraph_id": f"{document_id}-p{paragraph_index:06d}",
            "image_anchor": None,
        })
        paragraph_pages.clear()

    def begin_paragraph() -> None:
        nonlocal paragraph_page, paragraph_heading, paragraph_legal
        if not paragraph_lines:
            paragraph_page = page_number
            paragraph_heading = dict(heading_path)
            paragraph_legal = dict(legal_path)
            paragraph_pages[:] = [page_number]
        elif page_number not in paragraph_pages:
            paragraph_pages.append(page_number)

    for raw_line in dsl.splitlines():
        line = raw_line.strip()
        if not line:
            flush_paragraph()
            continue

        page_match = re.fullmatch(r"@PAGE\s+(\d+)", line)
        if page_match:
            flush_paragraph()
            page_number = int(page_match.group(1))
            if table_lines is not None and page_number not in table_pages:
                table_pages.append(page_number)
            continue

        heading_match = re.match(r"^@h([0-5])\s+(.+)$", line)
        if heading_match:
            flush_paragraph()
            level = int(heading_match.group(1))
            heading_text = heading_match.group(2).strip()
            heading_path = {key: value for key, value in heading_path.items() if key < level}
            heading_path[level] = heading_text
            updated_legal = _legal_unit_transition(heading_text, legal_path)
            if updated_legal is not None:
                legal_path = updated_legal
            elif level <= 2:
                legal_path = {}
            continue

        if line == "@TABLE_START":
            flush_paragraph()
            table_lines = []
            table_pages = [page_number]
            continue
        if line == "@TABLE_END":
            if table_lines:
                table_index += 1
                blocks.append({
                    "content": "TABLE\n" + "\n".join(table_lines),
                    "type": "table",
                    "page": page_number,
                    "pages": list(dict.fromkeys(table_pages or [page_number])),
                    "heading_path": dict(heading_path),
                    "legal_path": dict(legal_path),
                    "table_id": f"{document_id}-t{table_index:05d}",
                    "image_anchor": None,
                })
            table_lines = None
            table_pages = []
            continue
        if table_lines is not None:
            table_lines.append(line)
            continue

        image_match = re.match(r"^@IMAGE\s+\[([^|\]]+)(?:\|([^\]]*))?\]$", line)
        if image_match:
            flush_paragraph()
            blocks.append({
                "content": "",
                "type": "image",
                "page": page_number,
                "pages": [page_number],
                "heading_path": dict(heading_path),
                "legal_path": dict(legal_path),
                "image_anchor": {
                    "filename": image_match.group(1).strip(),
                    "details": (image_match.group(2) or "").strip(),
                },
            })
            continue
        if line.startswith("@"):
            flush_paragraph()
            continue

        updated_legal = _legal_unit_transition(line, legal_path)
        if updated_legal is not None and updated_legal != legal_path:
            flush_paragraph()
            legal_path = updated_legal

        begin_paragraph()
        paragraph_lines.append(line)

    flush_paragraph()
    if table_lines is not None:
        raise ValueError("DSL memiliki @TABLE_START tanpa @TABLE_END.")

    def heading_prefix(path: dict[int, str]) -> str:
        return " > ".join(path[level] for level in sorted(path))

    def body_budget(path: dict[int, str]) -> int:
        prefix = heading_prefix(path)
        return max(1, max_chars - (len(prefix) + 2 if prefix else 0))

    expanded: list[dict[str, Any]] = []
    for block in blocks:
        budget = body_budget(block["heading_path"])
        if block["type"] == "paragraph" and len(block["content"]) > budget:
            parts = _split_rag_paragraph(block["content"], budget)
            for part_number, (piece, reason) in enumerate(parts, start=1):
                expanded.append({
                    **block,
                    "content": piece,
                    "paragraph_part": part_number,
                    "paragraph_part_count": len(parts),
                    "split_reason": reason,
                })
            continue
        if block["type"] != "table":
            expanded.append(block)
            continue

        lines = block["content"].splitlines()
        header = lines[1] if len(lines) > 1 and lines[1].upper().startswith("KOLOM:") else None
        rows = lines[2:] if header else lines[1:]
        table_prefix = "TABLE\n" + ((header + "\n") if header else "")
        row_groups: list[tuple[list[str], list[dict[str, int]]]] = []
        current_rows: list[str] = []
        current_oversized: list[dict[str, int]] = []
        current_size = len(table_prefix)

        for row_index, row in enumerate(rows, start=1):
            row_cost = len(row) + (1 if current_rows else 0)
            if current_rows and current_size + row_cost > budget:
                row_groups.append((current_rows, current_oversized))
                current_rows, current_oversized = [], []
                current_size = len(table_prefix)
                row_cost = len(row)
            current_rows.append(row)
            current_size += row_cost
            if len(row) + len(table_prefix) > budget:
                current_oversized.append({"row": row_index, "chars": len(row)})

        if current_rows or not row_groups:
            row_groups.append((current_rows, current_oversized))

        for part_number, (group_rows, oversized_rows) in enumerate(row_groups, start=1):
            expanded.append({
                **block,
                "content": table_prefix + "\n".join(group_rows),
                "table_part": part_number,
                "table_parts": len(row_groups),
                "oversized_table_rows": oversized_rows,
            })
    blocks = expanded

    chunks: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    current_heading: dict[int, str] | None = None
    current_legal: dict[str, str] | None = None

    def emit() -> None:
        nonlocal current, current_heading, current_legal
        if not current:
            return
        path = current_heading or {}
        legal = current_legal or {}
        headings = [{"level": level, "text": path[level]} for level in sorted(path)]
        legal_units = [{"unit": key, "label": value} for key, value in legal.items()]
        prefix = heading_prefix(path)
        body_blocks = [block for block in current if block["content"] and block["type"] != "image"]
        body = "\n\n".join(block["content"] for block in body_blocks)
        if body:
            content = (prefix + "\n\n" if prefix else "") + body
            pages = sorted({
                page for block in current
                for page in block.get("pages", [block["page"]])
            })
            images = [block["image_anchor"] for block in current if block.get("image_anchor")]
            paragraph_ids = list(dict.fromkeys(
                block["paragraph_id"] for block in current if block.get("paragraph_id")
            ))
            paragraph_parts = [
                {
                    "paragraph_id": block["paragraph_id"],
                    "part": block["paragraph_part"],
                    "total": block["paragraph_part_count"],
                    "reason": block["split_reason"],
                }
                for block in current if block.get("paragraph_part")
            ]
            table_parts = [
                {
                    "table_id": block["table_id"],
                    "part": block["table_part"],
                    "total": block["table_parts"],
                }
                for block in current if block.get("table_id")
            ]
            oversized_atomic = [
                {"type": "table_row", "table_id": block["table_id"], **row}
                for block in current for row in block.get("oversized_table_rows", [])
            ]
            oversized_atomic.extend(
                {
                    "type": "unbreakable_token",
                    "paragraph_id": block["paragraph_id"],
                    "chars": len(block["content"]),
                }
                for block in current if block.get("split_reason") == "unbreakable_token"
            )
            block_types = list(dict.fromkeys(block["type"] for block in current))
            sequence = len(chunks) + 1
            chunks.append({
                "chunk_id": f"{document_id}-{sequence:05d}",
                "document_id": document_id,
                "schema_version": "2.0",
                "chunking_strategy": "structure-aware-legal-v2",
                "content": content,
                "metadata": {
                    "source_file": source_name,
                    "source_pages": pages,
                    "heading_path": headings,
                    "legal_path": legal_units,
                    "block_types": block_types,
                    "paragraph_ids": paragraph_ids,
                    "paragraph_parts": paragraph_parts,
                    "image_anchors": images,
                    "sequence": sequence,
                    "content_chars": len(content),
                    "max_chars": max_chars,
                    "over_budget": len(content) > max_chars,
                    "table_parts": table_parts,
                    "oversized_table_rows": sum(len(block.get("oversized_table_rows", [])) for block in current),
                    "split_paragraphs": len(paragraph_parts),
                    "oversized_atomic_units": oversized_atomic,
                },
            })
        current = []
        current_heading = None
        current_legal = None

    pending_images: list[dict[str, Any]] = []
    for block in blocks:
        path = block["heading_path"]
        legal = block["legal_path"]
        kind = block["type"]

        if kind == "image":
            if current and path == current_heading and legal == current_legal:
                current.append(block)
            else:
                pending_images.append(block)
            continue

        if current and (path != current_heading or legal != current_legal):
            emit()

        if pending_images:
            current_heading = dict(path)
            current_legal = dict(legal)
            current.extend(pending_images)
            pending_images = []

        if kind == "table":
            # An image-only anchor immediately before a table belongs with that
            # table. Do not emit an empty image-only chunk and lose its metadata.
            leading_images = (
                [item for item in current if item["type"] == "image"]
                if current and not any(item["content"] for item in current)
                else []
            )
            if current and not leading_images:
                emit()
            current_heading = dict(path)
            current_legal = dict(legal)
            current = [*leading_images, block]
            emit()
            continue

        if block.get("paragraph_part"):
            emit()
            current_heading = dict(path)
            current_legal = dict(legal)
            current = [block]
            emit()
            continue

        projected = (
            len(heading_prefix(path)) + (2 if path else 0)
            + sum(len(item["content"]) for item in current if item["content"])
            + (2 if any(item["content"] for item in current) else 0)
            + len(block["content"])
        )
        if current and projected > max_chars:
            emit()
        if not current:
            current_heading = dict(path)
            current_legal = dict(legal)
        current.append(block)

    emit()
    return chunks

def extract_page_events(page: fitz.Page, page_number: int, repeated: set[str], images_dir: Path,
                        use_ocr: bool = False, ocr_mode: str = "tesseract",
                        ocr_timeout: int = 600) -> tuple[list[dict[str, Any]], dict[str, Path]]:
    events: list[dict[str, Any]] = []
    image_paths: dict[str, Path] = {}
    tables = page.find_tables().tables
    table_rects = [fitz.Rect(t.bbox) for t in tables]
    for idx, table in enumerate(tables, 1):
        rows = [[normalized(str(cell or "")) for cell in row] for row in table.extract()]
        rows = [row for row in rows if any(row)]
        if rows:
            events.append({
                "y": float(table.bbox[1]), "x": float(table.bbox[0]), "kind": "table",
                "rows": rows, "source_order": idx, "_bbox": tuple(table.bbox),
            })

    image_index = 0
    textpage = None
    native_text = page.get_text().strip()
    native_needs_ocr, quality_reasons = page_quality_needs_ocr(native_text)
    run_tesseract = use_ocr and ocr_mode == "tesseract" and (len(native_text) < 40)
    run_unlimited = use_ocr and ocr_mode == "unlimited" and native_needs_ocr
    if run_tesseract:
        try:
            textpage = page.get_textpage_ocr(language="ind+eng", dpi=300, full=True)
        except Exception as exc:
            raise RuntimeError(f"OCR diminta tetapi gagal pada halaman {page_number}; pastikan Tesseract dan data bahasa ind+eng terpasang: {exc}") from exc
    blocks = page.get_text("dict", textpage=textpage).get("blocks", [])
    for order, block in enumerate(blocks):
        bbox = fitz.Rect(block.get("bbox", (0, 0, 0, 0)))
        if block.get("type") == 0:
            if any(bbox.intersects(rect) for rect in table_rects):
                continue
            text = normalized("\n".join(
                " ".join(span.get("text", "") for span in line.get("spans", []))
                for line in block.get("lines", [])
            ))
            if is_noise(text, repeated):
                continue
            events.append({
                "y": bbox.y0, "x": bbox.x0, "kind": "text", "text": text,
                "source_order": order, "_bbox": tuple(bbox),
            })
        elif block.get("type") == 1 and block.get("image"):
            image_rect = fitz.Rect(bbox)
            image_bytes = block["image"]
            if (
                _is_page_background(image_rect, page.rect)
                or _is_decorative_cover_asset(image_rect, page.rect, page_number)
                or _is_blank_raster(image_bytes)
            ):
                continue
            image_index += 1
            token = f"P{page_number}I{image_index}"
            ext = (block.get("ext") or "png").lower()
            if ext not in {"png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp"}:
                ext = "png"
            filename = f"page_{page_number:04d}_image_{image_index:03d}.{ext}"
            path = images_dir / filename
            path.write_bytes(block["image"])
            image_paths[filename] = path
            events.append({"y": bbox.y0, "x": bbox.x0, "kind": "image", "token": token,
                           "filename": filename, "anchor_y": round(bbox.y0, 1), "source_order": order,
                           "_bbox": (bbox.x0, bbox.y0, bbox.x1, bbox.y1)})

    # Vector diagrams are made from drawing paths rather than image XObjects.
    # Rasterize only substantial clusters and skip table/image regions.
    groups: list[dict[str, Any]] = []
    for drawing in page.get_drawings():
        rect = fitz.Rect(drawing.get("rect", (0, 0, 0, 0)))
        if rect.is_empty or rect.is_infinite:
            continue
        near = rect + (-7, -7, 7, 7)
        matched = [group for group in groups if (group["rect"] + (-7, -7, 7, 7)).intersects(near)]
        if not matched:
            groups.append({"rect": rect, "count": 1})
        else:
            primary = matched[0]
            primary["rect"] |= rect
            primary["count"] += 1
            for extra in matched[1:]:
                primary["rect"] |= extra["rect"]
                primary["count"] += extra["count"]
                groups.remove(extra)
    for group_index, group in enumerate(groups, 1):
        rect = group["rect"] & page.rect
        if _is_page_background(rect, page.rect):
            continue
        if group["count"] < 8 or rect.width < 90 or rect.height < 60:
            continue
        if rect.width * rect.height < page.rect.width * page.rect.height * .01:
            continue
        def overlap_ratio(other: fitz.Rect) -> float:
            intersection = rect & other
            return intersection.width * intersection.height / max(1, rect.width * rect.height)
        if any(overlap_ratio(table_rect) > .55 for table_rect in table_rects):
            continue
        image_rects = [fitz.Rect(event["_bbox"]) for event in events if event["kind"] == "image" and "_bbox" in event]
        if any(overlap_ratio(image_rect) > .75 for image_rect in image_rects):
            continue
        image_index += 1
        token = f"P{page_number}I{image_index}"
        filename = f"page_{page_number:04d}_vector_{group_index:03d}.png"
        path = images_dir / filename
        page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=rect, alpha=False).save(path)
        image_paths[filename] = path
        events.append({"y": rect.y0, "x": rect.x0, "kind": "image", "token": token,
                       "filename": filename, "anchor_y": round(rect.y0, 1), "source_order": len(blocks) + group_index,
                       "_bbox": (rect.x0, rect.y0, rect.x1, rect.y1)})

    events = _reading_order_keyed(events, page.rect.width)
    if native_needs_ocr:
        for event in events:
            event.setdefault("_quality_reasons", quality_reasons)
    if run_unlimited:
        rendered = page.get_pixmap(matrix=fitz.Matrix(300 / 72, 300 / 72), alpha=False)
        try:
            ocr_text = parse_page_image(
                rendered.tobytes("png"), timeout=ocr_timeout, page_number=page_number
            )
            if len(normalized(ocr_text)) < 20:
                raise RuntimeError("OCR returned unusually little text.")
        except Exception as exc:
            if not events:
                raise RuntimeError(f"Unlimited-OCR failed on page {page_number}: {exc}") from exc
            # Keep native blocks/tables if the remote OCR is unavailable.
            for event in events:
                event.setdefault("_ocr_warning", str(exc))
        else:
            events = [{"kind": "text", "text": ocr_text, "y": 0.0, "x": 0.0,
                       "source_order": 0, "_bbox": tuple(page.rect),
                       "_ocr_provider": "unlimited-ocr-2",
                       "_quality_reasons": quality_reasons}]
    return events, image_paths


def events_to_prompt_text(page_events: dict[int, list[dict[str, Any]]]) -> str:
    chunks: list[str] = []
    for page_number, events in page_events.items():
        chunks.append(f"SOURCE PAGE {page_number}")
        if not events:
            chunks.append("(No extractable text/layout objects.)")
        for event in events:
            if event["kind"] == "text":
                chunks.append(f"TEXT y={event['y']:.1f}: {event['text']}")
            elif event["kind"] == "table":
                chunks.append(f"TABLE y={event['y']:.1f} ROWS={json.dumps(event['rows'], ensure_ascii=False)}")
            else:
                chunks.append(f"IMAGE_ANCHOR y={event['y']:.1f}: [[IMAGE:{event['token']}]]")
    return "\n".join(chunks)


def get_format_rules() -> str:
    if SUMMARY_PATH.exists():
        return SUMMARY_PATH.read_text(encoding="utf-8")
    return "Observed format: all content is normal DOCX paragraphs. Use @PAGE n; observed headings @h0 through @h5; table DSL uses @TABLE_START, KOLOM:, pipe-separated data rows, @TABLE_END."


def make_prompt(page_events: dict[int, list[dict[str, Any]]], previous_headings: list[str], use_vision: bool = False) -> str:
    page_ids = list(page_events)
    all_image_tokens = [e["token"] for events in page_events.values() for e in events if e["kind"] == "image"]
    rules = get_format_rules()
    context = "\n".join(previous_headings[-12:]) or "(Belum ada; awal dokumen.)"
    return f"""Anda adalah parser dokumen regulasi untuk menyiapkan chunk RAG. Ubah layout source menjadi DSL berdasarkan format acuan berikut.

ATURAN GOLD STANDARD:
{rules}

KONTEKS HEADING DARI SEGMEN SEBELUMNYA (jangan diulang):
{context}

ATURAN WAJIB:
1. Keluarkan hanya DSL sebagai teks biasa, tanpa markdown fence/komentar.
2. Mulai setiap halaman sumber dengan tepat satu `@PAGE <nomor halaman asli>`; urutan halaman dan isi tidak boleh tertukar.
3. Pertahankan semua isi substantif, angka, istilah, dan urutan baca. Jangan merangkum, mengarang, atau membuang isi selain noise yang jelas (watermark, timestamp, header/footer berulang).
4. Gunakan hanya level heading yang dibuktikan penanda dan konsistensi sibling: h0 judul dokumen; h1 BAB; h2 subbab huruf besar; h3 butir angka; h4/h5 turunan (pada h5 acuan memuat bentuk huruf dan angka). Jangan membuat h6+ karena tidak teramati dalam acuan. Jika satu kelompok sibling bercampur teks tanpa penanda, pertahankan item kelompok itu sebagai paragraf biasa.
5. Tabel: `@TABLE_START`, pertahankan baris kelompok/judul tabel sebelum `KOLOM:` jika ada, header sebagai `KOLOM: A | B`, setiap baris data pipe-separated, lalu `@TABLE_END`. Jangan menghilangkan sel kosong atau menggabungkan kolom berbeda.
6. Setiap token gambar berikut harus dipertahankan persis satu kali dan di urutan vertikal sumber. Letakkan token di antara paragraf sebelum dan sesudah gambar. Jangan mengganti/menerjemahkan token: {', '.join(all_image_tokens) if all_image_tokens else '(tidak ada gambar pada segmen ini)'}.
7. Keluarkan semua halaman yang diminta, termasuk halaman yang hanya berisi gambar/tabel.
8. Pertahankan batas paragraf. Gabungkan line-wrap yang masih merupakan satu paragraf, tetapi berikan satu baris kosong di antara paragraf logis.
9. Jangan menyatukan unit hukum yang berbeda. Pertahankan awal Pasal, Ayat seperti (1)/(2), dan butir seperti a)/1. sebagai batas paragraf yang eksplisit. Jangan mengubah nomor pasal atau ayat.
10. Jangan memindahkan teks dari satu halaman ke halaman lain. Marker @PAGE tetap menandai halaman sumber yang sebenarnya.
{('8. Gunakan juga render visual tiap halaman untuk membaca struktur tabel/diagram dan posisi blok; jangan menimpa teks hasil ekstraksi tanpa bukti visual. ' if use_vision else '')}

INPUT LAYOUT TERURUT:
{events_to_prompt_text(page_events)}

Nomor halaman segmen ini: {', '.join(map(str, page_ids))}
"""


def response_text(payload: dict[str, Any]) -> str:
    if isinstance(payload.get("output_text"), str):
        return payload["output_text"].strip()
    texts = []
    for item in payload.get("output", []):
        for content in item.get("content", []):
            if content.get("type") in {"output_text", "text"}:
                texts.append(content.get("text", ""))
    result = "\n".join(texts).strip()
    if not result:
        raise RuntimeError("Responses API mengembalikan output teks kosong.")
    return result


def openai_response(prompt: str, model: str, base_url: str, page_images: list[bytes] | None = None) -> str:
    token = os.getenv("OPENAI_API_KEY") or os.getenv("OPENAI_BEARER_TOKEN")
    if not token:
        raise RuntimeError("Atur OPENAI_API_KEY (API key) atau OPENAI_BEARER_TOKEN (short-lived bearer token) untuk provider openai.")
    if page_images:
        content: list[dict[str, str]] = [{"type": "input_text", "text": prompt}]
        content.extend({"type": "input_image", "detail": "high",
                        "image_url": "data:image/png;base64," + base64.b64encode(image).decode("ascii")}
                       for image in page_images)
        model_input: Any = [{"role": "user", "content": content}]
    else:
        model_input = prompt
    body = json.dumps({"model": model, "input": model_input, "max_output_tokens": 12000}).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + "/responses", data=body,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1500]
        raise RuntimeError(f"OpenAI API HTTP {exc.code}: {detail}") from exc
    return response_text(result)


def local_ai_response(prompt: str, model: str, base_url: str, api_key: str | None = None,
                     timeout: int = 300) -> str:
    """Call an OpenAI-compatible local/self-hosted chat-completions endpoint."""
    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a careful document-structure parser. Preserve source wording, order, numbers, and all supplied markers exactly."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.0,
        "stream": False,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=body,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1500]
        raise RuntimeError(f"Local AI HTTP {exc.code}: {detail}") from exc
    choices = payload.get("choices", [])
    content = choices[0].get("message", {}).get("content") if choices else None
    if isinstance(content, list):
        content = "\n".join(
            item.get("text", "") for item in content if isinstance(item, dict)
        )
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Local AI endpoint returned empty chat content.")
    return content.strip()


def codex_response(prompt: str, model: str | None, timeout: int) -> str:
    cli = shutil.which(os.getenv("CODEX_CLI", "codex"))
    if not cli:
        raise RuntimeError("Codex CLI tidak ditemukan. Install @openai/codex lalu login dengan `codex login`.")
    with tempfile.TemporaryDirectory(prefix="kms-codex-") as temporary:
        answer = Path(temporary) / "answer.txt"
        command = [cli, "exec", "--json", "--sandbox", "read-only", "--ask-for-approval", "never",
                   "--output-last-message", str(answer)]
        if model:
            command.extend(["--model", model])
        command.append("-")
        use_shell = cli.lower().endswith((".cmd", ".bat"))
        completed = subprocess.run(command, input=prompt, text=True, encoding="utf-8", errors="replace",
                                   capture_output=True, timeout=timeout, check=False, shell=use_shell)
        if completed.returncode != 0:
            raise RuntimeError("Codex CLI gagal: " + (completed.stderr or completed.stdout)[-1500:])
        if not answer.exists() or not answer.read_text(encoding="utf-8").strip():
            raise RuntimeError("Codex CLI tidak menghasilkan final message. Periksa output `codex exec`.")
        return answer.read_text(encoding="utf-8").strip()


def _looks_like_document_title(line: str) -> bool:
    """Conservative title heuristic: short, alphabetic, predominantly uppercase."""
    letters = [char for char in line if char.isalpha()]
    if not letters or len(line) > 180:
        return False
    uppercase_ratio = sum(char.isupper() for char in letters) / len(letters)
    if uppercase_ratio < 0.78:
        return False
    if re.match(r"^(BAB|PASAL|PERATURAN|UNDANG-UNDANG)\b", line, re.I) and line.upper().startswith("BAB "):
        return False
    return True


def _rule_heading(line: str) -> str | None:
    """Return a structural DSL heading tag only for explicit numbering patterns."""
    if re.match(r"^BAB\s+[IVXLCDM0-9]+\b", line, re.I):
        return "@h1"
    if re.match(r"^[A-Z]\.\s+\S", line):
        return "@h2"
    if re.match(r"^\d+(?:\.\d+)*[.)]?\s+\S", line):
        return "@h3"
    if re.match(r"^[a-z][.)]\s+\S", line):
        return "@h4"
    if re.match(r"^(?:[ivxlcdm]+)[.)]\s+\S", line, re.I):
        return "@h5"
    return None


def fallback_page_dsl(page_number: int, events: list[dict[str, Any]]) -> str:
    """Conservative fallback preserving paragraph and legal-unit boundaries."""
    output = [f"@PAGE {page_number}"]
    title_written = False

    def flush_paragraph(parts: list[str]) -> None:
        text = " ".join(part.strip() for part in parts if part.strip()).strip()
        if text:
            output.append(text)
        parts.clear()

    for event in events:
        if event["kind"] == "text":
            paragraph_parts: list[str] = []
            for raw_line in event["text"].splitlines():
                line = raw_line.strip()
                if not line:
                    flush_paragraph(paragraph_parts)
                    continue

                if page_number == 1 and not title_written and _looks_like_document_title(line):
                    flush_paragraph(paragraph_parts)
                    output.append("@h0 " + line)
                    title_written = True
                    continue

                heading = _rule_heading(line)
                if heading:
                    flush_paragraph(paragraph_parts)
                    output.append(heading + " " + line)
                    continue

                if paragraph_parts and re.match(
                    r"^(?:Pasal\s+\d+[A-Za-z]?|(?:Ayat\s*)?\(\d+\)|"
                    r"\d+[.)]\s+\S|[a-z][.)]\s+\S)",
                    line,
                    re.I,
                ):
                    flush_paragraph(paragraph_parts)
                paragraph_parts.append(line)

            flush_paragraph(paragraph_parts)
            # Each extracted PDF text block is treated as a paragraph boundary.
            output.append("")
        elif event["kind"] == "table":
            output.append("@TABLE_START")
            rows = event["rows"]
            if rows:
                output.append("KOLOM: " + " | ".join(rows[0]))
                output.extend(" | ".join(row) for row in rows[1:])
            output.append("@TABLE_END")
            output.append("")
        else:
            output.append(f"@IMAGE [{event['filename']} | page {page_number}, y={event['anchor_y']:.1f}]")
            output.append("")
    return "\n".join(output).rstrip()

def validate_llm_output(text: str, page_events: dict[int, list[dict[str, Any]]]) -> str:
    text = text.strip()
    text = re.sub(r"^```(?:text|dsl|markdown)?\s*|\s*```$", "", text, flags=re.I).strip()
    expected_pages = [f"@PAGE {number}" for number in page_events]
    actual_pages = re.findall(r"^@PAGE\s+\d+\s*$", text, flags=re.M)
    actual_pages = [re.sub(r"\s+", " ", line.strip()) for line in actual_pages]
    if actual_pages != expected_pages:
        raise ValueError(f"Marker halaman tidak sesuai. Diharapkan {expected_pages}; didapat {actual_pages}.")
    expected_tokens = [event["token"] for events in page_events.values() for event in events if event["kind"] == "image"]
    actual_tokens = IMAGE_TOKEN_RE.findall(text)
    if Counter(actual_tokens) != Counter(expected_tokens):
        raise ValueError(f"Marker gambar berubah/hilang/duplikat: expected={expected_tokens}, actual={actual_tokens}")
    if text.count("@TABLE_START") != text.count("@TABLE_END"):
        raise ValueError("Marker tabel tidak berpasangan.")
    if re.search(r"^@h(\d+)", text, re.M) and any(int(n) > 5 for n in re.findall(r"^@h(\d+)", text, re.M)):
        raise ValueError("LLM menghasilkan heading lebih dalam daripada gold standard h5.")
    source_text = " ".join(
        event.get("text", "") if event["kind"] == "text" else
        " ".join(cell for row in event.get("rows", []) for cell in row) if event["kind"] == "table" else ""
        for events in page_events.values() for event in events
    )
    clean_output = IMAGE_TOKEN_RE.sub(" ", text)
    clean_output = re.sub(r"^\s*@PAGE\s+\d+\s*$", " ", clean_output, flags=re.M)
    clean_output = re.sub(r"^\s*@h\d+\s+", "", clean_output, flags=re.M)
    clean_output = re.sub(r"^\s*@TABLE_(?:START|END)\s*$", " ", clean_output, flags=re.M)
    clean_output = re.sub(r"^\s*@IMAGE\s+\[.*?\]\s*$", " ", clean_output, flags=re.M)
    clean_output = re.sub(r"^\s*KOLOM:\s*", "", clean_output, flags=re.M)
    source_counts = Counter(w.casefold() for w in re.findall(r"[\w]+", source_text, flags=re.UNICODE) if len(w) > 1)
    output_counts = Counter(w.casefold() for w in re.findall(r"[\w]+", clean_output, flags=re.UNICODE) if len(w) > 1)
    source_total = sum(source_counts.values())
    coverage = sum(min(count, output_counts[word]) for word, count in source_counts.items()) / source_total if source_total else 1.0
    if coverage < .78:
        raise ValueError(f"Pemeriksaan retensi teks gagal: hanya {coverage:.0%} token sumber dipertahankan (ambang 78%).")

    # Legal references and quantities are especially sensitive to small edits.
    number_pattern = r"(?<!\w)\d+(?:[./-]\d+)*(?!\w)"
    source_numbers = Counter(re.findall(number_pattern, source_text))
    output_numbers = Counter(re.findall(number_pattern, clean_output))
    missing_numbers = {
        number: count - output_numbers[number]
        for number, count in source_numbers.items()
        if output_numbers[number] < count
    }
    if missing_numbers:
        raise ValueError(f"Pemeriksaan preservasi angka gagal: angka/nomor sumber hilang atau berubah {missing_numbers}.")

    return text


def resolve_image_tokens(text: str, events: dict[int, list[dict[str, Any]]]) -> tuple[str, dict[str, dict[str, Any]]]:
    lookup = {event["token"]: event for page in events.values() for event in page if event["kind"] == "image"}
    metadata = {}
    def replace(match: re.Match[str]) -> str:
        event = lookup[match.group(1)]
        filename = event["filename"]
        metadata[filename] = {"token": event["token"], "anchor_y": event["anchor_y"]}
        return f"@IMAGE [{filename} | page {event['token'].split('I')[0][1:]}, y={event['anchor_y']:.1f}]"
    return IMAGE_TOKEN_RE.sub(replace, text), metadata


def write_docx(dsl: str, destination: Path, image_paths: dict[str, Path]) -> None:
    """Render clean Word structure; internal DSL markers remain in the TXT sidecar."""
    document = Document()
    document.core_properties.title = destination.stem.replace("_", " ")
    document.core_properties.subject = "Structured PDF conversion by StructuraRAG"
    lines = dsl.splitlines()
    index = 0
    seen_page = False

    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line:
            continue
        page_match = re.fullmatch(r"@PAGE\s+(\d+)", line)
        if page_match:
            if seen_page:
                document.add_page_break()
            seen_page = True
            continue

        heading_match = re.match(r"^@h([0-5])\s+(.+)$", line)
        if heading_match:
            level = int(heading_match.group(1))
            text = heading_match.group(2).strip()
            style = "Title" if level == 0 else f"Heading {min(level, 5)}"
            document.add_paragraph(text, style=style)
            continue

        if line == "@TABLE_START":
            table_lines: list[str] = []
            while index < len(lines) and lines[index].strip() != "@TABLE_END":
                candidate = lines[index].strip()
                if candidate:
                    table_lines.append(candidate)
                index += 1
            if index < len(lines) and lines[index].strip() == "@TABLE_END":
                index += 1
            parsed_rows: list[tuple[list[str], bool]] = []
            for row_line in table_lines:
                is_header = row_line.upper().startswith("KOLOM:")
                value = row_line.split(":", 1)[1].strip() if is_header else row_line
                parsed_rows.append(([cell.strip() for cell in value.split("|")], is_header))
            column_count = max((len(cells) for cells, _ in parsed_rows), default=0)
            if column_count:
                table = document.add_table(rows=0, cols=column_count)
                table.style = "Table Grid"
                for cells, is_header in parsed_rows:
                    row = table.add_row()
                    for cell_index in range(column_count):
                        value = cells[cell_index] if cell_index < len(cells) else ""
                        row.cells[cell_index].text = value
                        if is_header:
                            for run in row.cells[cell_index].paragraphs[0].runs:
                                run.bold = True
                document.add_paragraph()
            continue

        image_match = re.match(r"^@IMAGE\s+\[([^|\]]+)(?:\|([^\]]*))?\]$", line)
        if image_match:
            filename = image_match.group(1).strip()
            image_path = image_paths.get(filename)
            if image_path and image_path.is_file():
                paragraph = document.add_paragraph()
                paragraph.alignment = 1
                paragraph.add_run().add_picture(str(image_path), width=Inches(5.8))
            continue

        if line.startswith("@"):
            continue
        document.add_paragraph(line)

    document.save(destination)

def convert_one(pdf_path: Path, output_path: Path, args: argparse.Namespace, run_dir: Path) -> dict[str, Any]:
    image_dir = run_dir / (pdf_path.stem + "_images")
    image_dir.mkdir(parents=True, exist_ok=True)
    pdf = fitz.open(pdf_path)
    images: dict[str, Path] = {}
    warnings = (["Provider heuristik aktif: output hanya untuk diagnosis ekstraksi dan tidak dinyatakan memenuhi gold standard."]
                if args.provider == "heuristic" else [])
    output_parts: list[str] = []
    prior_headings: list[str] = []

    try:
        repeated = repeated_margin_text(pdf)
        total_pages = pdf.page_count

        # Extract and process only one model batch at a time. This avoids keeping
        # every page's text blocks, tables, and image payloads in memory.
        for start in range(0, total_pages, args.pages_per_call):
            page_ids = list(range(start + 1, min(start + args.pages_per_call, total_pages) + 1))
            group: dict[int, list[dict[str, Any]]] = {}
            for page_number in page_ids:
                events, extracted = extract_page_events(
                    pdf[page_number - 1], page_number, repeated, image_dir,
                    use_ocr=args.ocr, ocr_mode=args.ocr_engine, ocr_timeout=args.ocr_timeout,
                )
                group[page_number] = events
                images.update(extracted)
                if any(event.get("_ocr_provider") == "unlimited-ocr-2" for event in events):
                    warnings.append(f"Page {page_number}: transcribed with Unlimited-OCR-2 (visual OCR path).")
                for event in events:
                    if event.get("_ocr_warning"):
                        warnings.append(f"Page {page_number}: Unlimited-OCR failed; native extraction retained ({event['_ocr_warning']}).")
                if not any(event["kind"] in {"text", "table"} for event in events):
                    warnings.append(
                        f"Page {page_number} has no extractable text/table; scanned source may need OCR."
                    )

            prompt = make_prompt(group, prior_headings, use_vision=args.vision)
            try:
                if args.provider == "openai":
                    page_images = []
                    if args.vision:
                        for number in page_ids:
                            pix = pdf[number - 1].get_pixmap(
                                matrix=fitz.Matrix(1.4, 1.4), alpha=False
                            )
                            page_images.append(pix.tobytes("png"))
                    raw = openai_response(prompt, args.model, args.base_url, page_images or None)
                elif args.provider == "codex":
                    raw = codex_response(prompt, args.model, args.timeout)
                elif args.provider == "local":
                    local_base_url = os.getenv(
                        "STRUCTURARAG_LOCAL_AI_BASE_URL", "http://127.0.0.1:11434/v1"
                    )
                    local_model = os.getenv(
                        "STRUCTURARAG_LOCAL_AI_MODEL", "qwen2.5:7b-instruct"
                    )
                    local_api_key = os.getenv("STRUCTURARAG_LOCAL_AI_API_KEY")
                    raw = local_ai_response(
                        prompt, local_model, local_base_url, local_api_key, args.timeout
                    )
                else:
                    raw = ""
                converted = validate_llm_output(raw, group) if args.provider != "heuristic" else ""
                if args.provider == "heuristic":
                    converted = "\n\n".join(
                        fallback_page_dsl(number, group[number]) for number in page_ids
                    )
            except Exception as exc:
                if not args.allow_fallback:
                    raise
                warnings.append(
                    f"Pages {page_ids}: LLM failed; low-confidence fallback used ({exc})"
                )
                converted = "\n\n".join(
                    fallback_page_dsl(number, group[number]) for number in page_ids
                )

            converted, _ = resolve_image_tokens(converted, group)
            output_parts.append(converted.strip())
            prior_headings.extend(
                re.findall(r"^@h\d+\s+.+$", converted, flags=re.M)
            )
    finally:
        pdf.close()

    full_dsl = "\n\n".join(output_parts).strip() + "\n"
    if args.provider != "heuristic" and full_dsl.count("@h0 ") != 1:
        raise RuntimeError(
            "Pemeriksaan gold standard gagal: harus ada tepat satu @h0 judul utama; "
            f"ditemukan {full_dsl.count('@h0 ')}."
        )
    if full_dsl.count("@TABLE_START") != full_dsl.count("@TABLE_END"):
        raise RuntimeError("Pemeriksaan akhir gagal: jumlah marker tabel tidak berpasangan.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_docx(full_dsl, output_path, images)
    text_path = output_path.with_suffix(".txt")
    text_path.write_text(full_dsl, encoding="utf-8")

    source_hash = sha256_file(pdf_path)
    chunks = build_rag_chunks(
        full_dsl, pdf_path.name, max_chars=args.chunk_max_chars,
        document_id=source_hash[:12],
    )
    chunks_path = output_path.with_suffix(".chunks.jsonl")
    with chunks_path.open("w", encoding="utf-8") as chunk_file:
        for chunk in chunks:
            chunk_file.write(json.dumps(chunk, ensure_ascii=False) + "\n")

    manifest_path = output_path.with_suffix(".manifest.json")
    chunking_summary = summarize_rag_chunks(chunks, args.chunk_max_chars)
    manifest_path.write_text(json.dumps({
        "source": pdf_path.name,
        "source_sha256": source_hash,
        "output": output_path.name,
        "dsl_output": text_path.name,
        "chunks_output": chunks_path.name,
        "pages": total_pages,
        "images": list(images),
        "chunk_count": len(chunks),
        "chunk_max_chars": args.chunk_max_chars,
        "chunking": chunking_summary,
        "provider": args.provider,
        "warnings": warnings,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    # The image files are only intermediate inputs to DOCX serialization.
    # Remove them once the document has embedded the assets.
    shutil.rmtree(image_dir, ignore_errors=True)
    status = "heuristic" if args.provider == "heuristic" else ("warning" if warnings else "ok")
    return {
        "source": pdf_path.name,
        "output": output_path.name,
        "pages": total_pages,
        "images": len(images),
        "chunks": len(chunks),
        "chunks_output": chunks_path.name,
        "warnings": warnings,
        "status": status,
    }

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Convert one PDF file.")
    parser.add_argument("--input-dir", type=Path, help="Directory containing input PDFs (default: project pdf-e-hukum directory).")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--chunk-max-chars", type=int, default=3500, help="Maximum approximate characters per RAG chunk.")
    parser.add_argument("--provider", choices=("heuristic", "local", "openai", "codex"), default="heuristic")
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", "gpt-4.1"), help="Responses API model or optional Codex CLI model")
    parser.add_argument("--base-url", default=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    parser.add_argument("--pages-per-call", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=300, help="Codex CLI timeout, seconds")
    parser.add_argument("--allow-fallback", action="store_true", help="Explicitly allow low-confidence local extraction when an LLM request fails")
    parser.add_argument("--ocr", action="store_true", help="Enable optional OCR for pages with low native-text quality.")
    parser.add_argument("--ocr-engine", choices=("tesseract", "unlimited"), default=os.getenv("STRUCTURARAG_OCR_ENGINE", "tesseract"), help="OCR backend: local Tesseract or external Unlimited-OCR-2 SGLang endpoint.")
    parser.add_argument("--ocr-timeout", type=int, default=int(os.getenv("STRUCTURARAG_UOCR_TIMEOUT", "600")), help="Unlimited-OCR request timeout in seconds.")
    parser.add_argument("--vision", action="store_true", help="Send rendered page images to OpenAI for visual layout/table interpretation (image tokens may add cost)")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--limit", type=int, help="Process at most N PDFs (for a controlled pilot)")
    args = parser.parse_args()
    if args.pages_per_call < 1:
        parser.error("--pages-per-call must be >= 1")
    if args.ocr_timeout < 1:
        parser.error("--ocr-timeout must be >= 1")
    if args.ocr_engine == "unlimited" and args.ocr and not os.getenv("STRUCTURARAG_UOCR_BASE_URL"):
        parser.error("Set STRUCTURARAG_UOCR_BASE_URL before using --ocr --ocr-engine unlimited.")
    if args.chunk_max_chars < 300:
        parser.error("--chunk-max-chars harus minimal 300.")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit harus bernilai minimal 1.")
    if args.input and args.input_dir:
        parser.error("Gunakan salah satu dari --input atau --input-dir, bukan keduanya.")
    if args.vision and args.provider != "openai":
        parser.error("--vision saat ini hanya tersedia dengan --provider openai")
    if args.provider == "local" and not os.getenv("STRUCTURARAG_LOCAL_AI_BASE_URL"):
        if os.getenv("VERCEL"):
            parser.error("Atur STRUCTURARAG_LOCAL_AI_BASE_URL ke endpoint HTTPS model lokal/self-hosted yang dapat diakses Vercel.")

    if args.input:
        if not args.input.is_file():
            parser.error(f"Input PDF not found: {args.input}")
        if args.input.suffix.lower() != ".pdf":
            parser.error(f"Input must be a PDF file: {args.input}")
        pdfs = [args.input]
    else:
        input_dir = args.input_dir or DEFAULT_INPUT
        if not input_dir.is_dir():
            parser.error(f"Input directory not found: {input_dir}")
        pdfs = sorted(p for p in input_dir.glob("*.pdf") if not p.name.startswith("._"))
    if args.limit:
        pdfs = pdfs[:args.limit]
    if not pdfs:
        location = args.input_dir or DEFAULT_INPUT
        print(f"No PDF files found in {location}", file=sys.stderr)
        return 2
    args.output_dir.mkdir(parents=True, exist_ok=True)
    run_dir = args.output_dir / ".work"
    run_dir.mkdir(exist_ok=True)
    results = []
    skipped = 0
    for index, source in enumerate(pdfs, 1):
        destination = args.output_dir / f"{source.stem}.docx"
        if destination.exists() and not args.overwrite:
            print(f"[{index}/{len(pdfs)}] SKIP (already exists): {destination.name}")
            skipped += 1
            continue
        print(f"[{index}/{len(pdfs)}] Converting {source.name} ...", flush=True)
        try:
            result = convert_one(source, destination, args, run_dir)
            results.append(result)
            print(f"    {result['status'].upper()} pages={result['pages']} images={result['images']} -> {destination.name}")
            for warning in result["warnings"]:
                print("    WARNING:", warning[:500])
        except Exception as exc:
            result = {"source": str(source), "status": "error", "error": str(exc)}
            results.append(result)
            print(f"    ERROR: {exc}", file=sys.stderr)
        with (args.output_dir / "batch-report.jsonl").open("a", encoding="utf-8") as report:
            report.write(json.dumps(result, ensure_ascii=False) + "\n")
    succeeded = sum(r["status"] in {"ok", "warning", "heuristic"} for r in results)
    failed = sum(r["status"] == "error" for r in results)
    print(f"Finished: {succeeded} converted, {skipped} skipped, {failed} failed. Output: {args.output_dir}")
    try:
        run_dir.rmdir()
    except OSError:
        pass
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
