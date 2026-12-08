# StructuraRAG RAG chunk schema v2

## Output files

A successful PDF conversion produces:
- `<source>.docx`: primary human-review output.
- `<source>.txt`: DSL with page and structural markers.
- `<source>.chunks.jsonl`: one JSON object per retrieval chunk.
- `<source>.manifest.json`: source hash and document-level chunking audit.
- `batch-report.jsonl`: per-file conversion status.

## Chunk identity

Every JSONL record includes:
- `chunk_id`: source-derived document ID plus a zero-padded sequence.
- `document_id`: first 12 characters of the source PDF SHA-256.
- `schema_version`: currently `2.0`.
- `chunking_strategy`: `structure-aware-legal-v2`.
- `content`: heading breadcrumb plus body text.

## Provenance and structure

`metadata` includes:
- `source_file` and `source_pages`;
- `heading_path`: the active observed `@h0`–`@h5` hierarchy;
- `legal_path`: explicit Pasal, Ayat, and numbered/lettered unit breadcrumbs;
- `block_types`: paragraph/table;
- `paragraph_ids` and `paragraph_parts`;
- `table_parts`: table ID and continuation part numbers;
- `image_anchors`: filenames/details are metadata, not fabricated text;
- `sequence`, `char_count`, `target_chars`, and `within_target`;
- `oversized_atomic_units`: legal paragraphs or table rows retained whole when they exceed the target.

## Boundary policy

1. Preserve page provenance and observed heading hierarchy.
2. Keep distinct Pasal/Ayat/item units in separate legal paths.
3. Prefer whole paragraphs. Join PDF line-wraps within a paragraph before chunking.
4. Split oversized prose at sentence boundaries, then word boundaries.
5. Never split a table row. Oversized rows are kept intact and flagged.
6. Do not invent image descriptions or table cells.
7. The target is measured in characters, not tokenizer tokens. Exceeding it for an atomic legal/table unit is intentional and recorded rather than silently damaging structure.

## Example

```json
{
  "chunk_id": "a3e31d5c8b21-00001",
  "document_id": "a3e31d5c8b21",
  "schema_version": "2.0",
  "chunking_strategy": "structure-aware-legal-v2",
  "content": "Peraturan > BAB I > Pasal 1\n\nKetentuan ...",
  "metadata": {
    "source_file": "regulation.pdf",
    "source_pages": [1, 2],
    "heading_path": [{"level": 0, "text": "Peraturan"}, {"level": 1, "text": "BAB I"}],
    "legal_path": [{"unit": "pasal", "label": "Pasal 1"}],
    "block_types": ["paragraph"],
    "paragraph_ids": ["a3e31d5c8b21-p000001"],
    "paragraph_parts": [],
    "image_anchors": [],
    "sequence": 1,
    "table_parts": [],
    "oversized_atomic_units": [],
    "char_count": 1234,
    "target_chars": 3500,
    "within_target": true
  }
}
```

This format supplies deterministic structural/provenance metadata for a downstream embedding and indexing layer. It does not itself generate embeddings, vectors, semantic relevance scores, or retrieval results.
