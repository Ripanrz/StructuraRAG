"""Unlimited-OCR-2 adapter for StructuraRAG.

The model is served separately through Baidu's SGLang OpenAI-compatible API.
This module deliberately contains no heavyweight model dependencies.
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


class UnlimitedOCRError(RuntimeError):
    """Raised when the configured Unlimited-OCR endpoint cannot parse a page."""


def _image_data_url(image_bytes: bytes, mime_type: str = "image/png") -> str:
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _extract_response_text(payload: dict[str, Any]) -> str:
    choices = payload.get("choices") or []
    if choices:
        message = choices[0].get("message") or {}
        content = message.get("content", "")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            return "\n".join(
                item.get("text", "") for item in content
                if isinstance(item, dict) and item.get("type") in {"text", "output_text"}
            ).strip()
    output = payload.get("output") or []
    parts: list[str] = []
    for item in output:
        for content in item.get("content", []) if isinstance(item, dict) else []:
            if isinstance(content, dict) and content.get("type") in {"text", "output_text"}:
                parts.append(content.get("text", ""))
    if parts:
        return "\n".join(parts).strip()
    raise UnlimitedOCRError("Respons OCR tidak memiliki teks pada choices/message atau output.")


def parse_page_image(
    image_bytes: bytes,
    *,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    timeout: int = 600,
    page_number: int | None = None,
) -> str:
    """Parse one rendered page using an OpenAI-compatible Unlimited-OCR-2 endpoint."""
    endpoint = (base_url or os.getenv("STRUCTURARAG_UOCR_BASE_URL", "")).rstrip("/")
    model_name = model or os.getenv("STRUCTURARAG_UOCR_MODEL", "Unlimited-OCR-2")
    token = api_key if api_key is not None else os.getenv("STRUCTURARAG_UOCR_API_KEY", "")
    if not endpoint:
        raise UnlimitedOCRError(
            "STRUCTURARAG_UOCR_BASE_URL belum diatur. Jalankan SGLang Unlimited-OCR-2 "
            "atau gunakan provider OCR lokal."
        )
    url = endpoint if endpoint.endswith("/chat/completions") else f"{endpoint}/chat/completions"
    prompt = (
        "Transcribe and structurally parse this document page faithfully. "
        "Preserve every word, number, date, identifier, punctuation mark, paragraph, "
        "heading, list item, and table cell. Keep table rows and columns explicit. "
        "Do not summarize, translate, infer missing text, or invent content. "
        "Return only the page content in reading order."
    )
    content = [
        {"type": "image_url", "image_url": {"url": _image_data_url(image_bytes)}},
        {"type": "text", "text": prompt},
    ]
    body = {
        "model": model_name,
        "messages": [{"role": "user", "content": content}],
        "temperature": 0,
        "max_tokens": int(os.getenv("STRUCTURARAG_UOCR_MAX_TOKENS", "12000")),
        "stream": False,
    }
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        label = f" halaman {page_number}" if page_number is not None else ""
        raise UnlimitedOCRError(f"Unlimited-OCR gagal memproses{label}: {exc}") from exc
    text = _extract_response_text(payload)
    text = re.sub(r"^\s*<PAGE>\s*", "", text)
    text = re.sub(r"\s*<PAGE>\s*$", "", text)
    if not text:
        raise UnlimitedOCRError(f"Unlimited-OCR mengembalikan teks kosong untuk halaman {page_number}.")
    return text


def page_quality_needs_ocr(text: str, *, min_chars: int = 80) -> tuple[bool, list[str]]:
    """Conservative signals for likely extraction failure, not a semantic guarantee."""
    compact = re.sub(r"\s+", "", text or "")
    reasons: list[str] = []
    if len(compact) < min_chars:
        reasons.append("low_text_coverage")
    if compact and compact.count("\ufffd") / len(compact) > 0.01:
        reasons.append("replacement_characters")
    words = re.findall(r"[^\W_]+", text or "", flags=re.UNICODE)
    if len(words) >= 20:
        alpha = sum(any(ch.isalpha() for ch in word) for word in words)
        if alpha / len(words) < 0.35:
            reasons.append("low_alphabetic_ratio")
        single = sum(len(word) == 1 for word in words)
        if single / len(words) > 0.55:
            reasons.append("fragmented_text")
    return bool(reasons), reasons
