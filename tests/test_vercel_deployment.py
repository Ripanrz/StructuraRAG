from __future__ import annotations

import importlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from starlette.requests import Request

app_module = importlib.import_module("webapp.app")

ROOT = Path(__file__).resolve().parents[1]


class VercelDeploymentContractTests(unittest.TestCase):
    def test_vercel_entrypoint_exports_fastapi_app(self) -> None:
        entrypoint = (ROOT / "index.py").read_text(encoding="utf-8")
        self.assertIn("from webapp.app import app", entrypoint)

    def test_vercel_app_routes_and_bundled_files_exist(self) -> None:
        routes = {route.path for route in app_module.app.routes}
        self.assertIn("/", routes)
        self.assertIn("/api/health", routes)
        self.assertIn("/api/convert", routes)
        self.assertIn("/api/convert-blob", routes)
        self.assertIn("/api/jobs/{job_id}/download-bundle", routes)
        self.assertTrue((ROOT / "Tools_Formatting" / "convert_pdf_batch.py").is_file())
        self.assertTrue((ROOT / "webapp" / "static" / "index.html").is_file())
        self.assertTrue((ROOT / "webapp" / "static" / "logo.svg").is_file())

    def test_vercel_config_uses_string_globs_and_bundles_runtime_files(self) -> None:
        config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
        function = config["functions"]["index.py"]
        self.assertEqual(function["maxDuration"], 300)

        includes = function["includeFiles"]
        excludes = function["excludeFiles"]
        self.assertIsInstance(includes, str)
        self.assertIsInstance(excludes, str)
        self.assertIn("Tools_Formatting/**", includes)
        self.assertIn("webapp/static/**", includes)
        self.assertEqual(config["buildCommand"], "npm run build:vercel")
        self.assertIn("tests/**", excludes)
        self.assertIn("docs/**", excludes)

    def test_root_requirements_are_flat_and_cover_vercel_runtime(self) -> None:
        lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        active_lines = [
            line.partition("#")[0].strip()
            for line in lines
            if line.partition("#")[0].strip()
        ]
        self.assertFalse(
            any(line.startswith(("-r ", "--requirement")) for line in active_lines),
            "Vercel root requirements must not rely on nested -r includes.",
        )

        packages = {
            line.split("[", 1)[0].split(">=", 1)[0].split("==", 1)[0].lower()
            for line in active_lines
        }
        self.assertTrue(
            {"fastapi", "python-multipart", "pymupdf", "python-docx", "vercel"}.issubset(packages)
        )

    def test_vercel_blob_conversion_route_and_health_report_100_mib(self) -> None:
        routes = {route.path for route in app_module.app.routes}
        self.assertIn("/api/convert-blob", routes)
        self.assertEqual(app_module.VERCEL_BLOB_MAX_UPLOAD_BYTES, 100 * 1024 * 1024)

        with patch.object(app_module, "IS_VERCEL", True):
            with patch.dict(
                os.environ,
                {
                    "BLOB_READ_WRITE_TOKEN": "test-private-token",
                    "STRUCTURARAG_ACCESS_PASSWORD": "test-password",
                },
                clear=False,
            ):
                request = Request({
                    "type": "http",
                    "method": "GET",
                    "path": "/api/health",
                    "headers": [(b"x-vercel-oidc-token", b"test-oidc-token")],
                    "scheme": "https",
                    "server": ("structurarag.vercel.app", 443),
                    "client": ("127.0.0.1", 12345),
                    "query_string": b"",
                })
                health = app_module.health(request)
        self.assertTrue(health["blob_upload_available"])
        self.assertEqual(health["max_upload_bytes"], 100 * 1024 * 1024)

    def test_vercel_blob_mode_requires_private_store_and_password(self) -> None:
        with patch.object(app_module, "IS_VERCEL", True):
            with patch.dict(
                os.environ,
                {
                    "BLOB_READ_WRITE_TOKEN": "test-private-token",
                    "STRUCTURARAG_ACCESS_PASSWORD": "",
                },
                clear=False,
            ):
                health = app_module.health()
        self.assertFalse(health["blob_upload_available"])
        self.assertEqual(health["max_upload_bytes"], 4 * 1024 * 1024)

    def test_private_blob_input_path_rejects_traversal_and_non_pdf(self) -> None:
        valid = "structurarag-input/session-id/source.pdf"
        self.assertEqual(app_module._validate_private_input_path(valid), valid)
        for pathname in (
            "../structurarag-input/source.pdf",
            "structurarag-output/source.pdf",
            "structurarag-input/../source.pdf",
            "structurarag-input/source.docx",
            "structurarag-input\\\\source.pdf",
            "structurarag-input/source.pdf?download=1",
        ):
            with self.subTest(pathname=pathname):
                with self.assertRaises(Exception):
                    app_module._validate_private_input_path(pathname)

    def test_private_blob_routes_are_pdf_only_authenticated_and_signed(self) -> None:
        upload = (ROOT / "api" / "structurarag-blob-upload.ts").read_text(encoding="utf-8")
        download = (ROOT / "api" / "structurarag-blob-download.ts").read_text(encoding="utf-8")
        security = (ROOT / "lib" / "structurarag-blob-security.ts").read_text(encoding="utf-8")
        browser = (ROOT / "webapp" / "static" / "blob-upload-client.ts").read_text(encoding="utf-8")
        self.assertIn("100 * 1024 * 1024", upload)
        self.assertIn('"application/pdf", "application/octet-stream"', upload)
        self.assertIn("maximumSizeInBytes: MAX_PDF_BYTES", upload)
        self.assertIn("requireBlobAccess", upload)
        self.assertIn("requireBlobAccess", download)
        self.assertIn('operations: ["get"]', download)
        self.assertIn("validUntil", download)
        self.assertIn("timingSafeEqual", security)
        self.assertIn('access: "private"', browser)
        self.assertIn("multipart:", browser)

    def test_browser_direct_upload_has_small_request_fallback(self) -> None:
        html = (ROOT / "webapp" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("StructuraRAGBlobUpload.uploadPdf", html)
        self.assertIn("/api/convert-blob", html)
        self.assertIn("/api/structurarag-blob-download", html)
        self.assertIn("/api/convert", html)
        self.assertIn("blob_upload_available", html)

    def test_rag_bundle_disk_writer_contains_expected_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            (output / "example.docx").write_bytes(b"docx-bytes")
            (output / "example.txt").write_text("@PAGE 1\n", encoding="utf-8")
            (output / "example.chunks.jsonl").write_text('{"chunk_id":"x"}\n', encoding="utf-8")
            (output / "example.manifest.json").write_text('{"pages":1}', encoding="utf-8")
            destination = output / "example.structurarag.zip"
            app_module._build_rag_artifact_bundle_file(output, "example.docx", destination)
            self.assertTrue(destination.is_file())
            with zipfile.ZipFile(destination) as archive:
                self.assertEqual(
                    set(archive.namelist()),
                    {
                        "example.docx",
                        "example.txt",
                        "example.chunks.jsonl",
                        "example.manifest.json",
                    },
                )
                self.assertIsNone(archive.testzip())

    def test_vercel_host_allowlist_includes_production_and_custom_domains(self) -> None:
        with patch.dict(
            os.environ,
            {
                "VERCEL_URL": "structurarag-preview-123.vercel.app",
                "VERCEL_BRANCH_URL": "structurarag-git-main-ripan.vercel.app",
                "VERCEL_PROJECT_PRODUCTION_URL": "structurarag.vercel.app",
                "STRUCTURARAG_ALLOWED_HOSTS": "custom.example.com,https://documents.example.org",
            },
            clear=True,
        ):
            self.assertEqual(
                app_module._allowed_vercel_hosts(),
                {
                    "structurarag-preview-123.vercel.app",
                    "structurarag-git-main-ripan.vercel.app",
                    "structurarag.vercel.app",
                    "custom.example.com",
                    "documents.example.org",
                },
            )

    def test_vercel_converter_imports_tempfile_workspace_dependency(self) -> None:
        self.assertTrue(hasattr(app_module, "tempfile"))
        self.assertTrue(hasattr(app_module.tempfile, "TemporaryDirectory"))

    def test_converter_failure_diagnostics_explain_missing_output(self) -> None:
        detail = app_module._converter_failure_detail(
            returncode=0,
            report={},
            stderr="",
            stdout="",
            output_exists=False,
        )
        self.assertIn("exit code 0", detail)
        self.assertIn("DOCX tidak ditemukan", detail)

    def test_converter_failure_diagnostics_preserve_stderr(self) -> None:
        detail = app_module._converter_failure_detail(
            returncode=1,
            report={},
            stderr="PyMuPDF failed during extraction",
            stdout="",
            output_exists=False,
        )
        self.assertEqual(detail, "PyMuPDF failed during extraction")

    def test_vercel_local_model_requires_https_endpoint(self) -> None:
        with patch.object(app_module, "IS_VERCEL", True):
            with patch.dict(os.environ, {"STRUCTURARAG_LOCAL_AI_BASE_URL": "http://localhost:11434/v1"}):
                self.assertFalse(app_module._local_ai_configured())
            with patch.dict(os.environ, {"STRUCTURARAG_LOCAL_AI_BASE_URL": "https://models.example.com/v1"}):
                self.assertTrue(app_module._local_ai_configured())

    def test_local_runtime_defaults_to_ollama_endpoint(self) -> None:
        with patch.object(app_module, "IS_VERCEL", False):
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("STRUCTURARAG_LOCAL_AI_BASE_URL", None)
                self.assertEqual(
                    app_module._local_ai_base_url(),
                    "http://127.0.0.1:11434/v1",
                )

    def test_rag_artifact_bundle_contains_docx_and_all_sidecars(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            (output / "example.docx").write_bytes(b"docx-bytes")
            (output / "example.txt").write_text("@PAGE 1\\n", encoding="utf-8")
            (output / "example.chunks.jsonl").write_text('{"chunk_id":"x"}\\n', encoding="utf-8")
            (output / "example.manifest.json").write_text('{"pages":1}', encoding="utf-8")
            payload = app_module._build_rag_artifact_bundle(output, "example.docx")
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                self.assertEqual(
                    set(archive.namelist()),
                    {
                        "example.docx",
                        "example.txt",
                        "example.chunks.jsonl",
                        "example.manifest.json",
                    },
                )
                self.assertIsNone(archive.testzip())

    def test_rag_artifact_bundle_rejects_path_traversal_and_missing_sidecars(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            with self.assertRaisesRegex(ValueError, "tidak valid"):
                app_module._build_rag_artifact_bundle(output, "../outside.docx")
            (output / "example.docx").write_bytes(b"docx-bytes")
            with self.assertRaises(FileNotFoundError):
                app_module._build_rag_artifact_bundle(output, "example.docx")

    def test_frontend_exposes_optional_rag_bundle_and_local_download(self) -> None:
        html = (ROOT / "webapp" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('value="rag_bundle"', html)
        self.assertIn("/download-bundle", html)
        self.assertIn("RAG chunks JSONL", html)


if __name__ == "__main__":
    unittest.main()
