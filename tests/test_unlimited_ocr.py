from __future__ import annotations

import json
import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, ROOT)

from Tools_Formatting.unlimited_ocr import (  # noqa: E402
    UnlimitedOCRError,
    _extract_response_text,
    page_quality_needs_ocr,
    parse_page_image,
)


class UnlimitedOCRTests(unittest.TestCase):
    def test_extracts_openai_compatible_message_text(self):
        self.assertEqual(
            _extract_response_text({"choices": [{"message": {"content": "Page content"}}]}),
            "Page content",
        )

    def test_rejects_response_without_text(self):
        with self.assertRaises(UnlimitedOCRError):
            _extract_response_text({"choices": []})

    def test_quality_flags_sparse_text(self):
        needs, reasons = page_quality_needs_ocr("x y z")
        self.assertTrue(needs)
        self.assertIn("low_text_coverage", reasons)

    def test_quality_does_not_flag_reasonable_native_text(self):
        text = ("The regulation establishes the following provisions and procedures. " * 5)
        self.assertEqual(page_quality_needs_ocr(text), (False, []))

    def test_parse_page_uses_configured_endpoint_and_returns_content(self):
        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def read(self):
                return json.dumps({
                    "choices": [{"message": {"content": "<PAGE>\nRecognized text\n"}}]
                }).encode("utf-8")

        with patch.dict(os.environ, {"STRUCTURARAG_UOCR_BASE_URL": "http://ocr.local/v1"}):
            with patch("urllib.request.urlopen", return_value=FakeResponse()) as mocked:
                result = parse_page_image(b"fake-png", page_number=3)
        self.assertEqual(result, "Recognized text")
        request = mocked.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/v1/chat/completions"))
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "Unlimited-OCR-2")
        self.assertEqual(payload["temperature"], 0)


if __name__ == "__main__":
    unittest.main()
