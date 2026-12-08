from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VercelBlobIntegrationContractTests(unittest.TestCase):
    def test_browser_upload_requires_private_blob_and_static_read_write_token(self) -> None:
        route = (ROOT / "api" / "structurarag-blob-upload.ts").read_text(encoding="utf-8")
        security = (ROOT / "lib" / "structurarag-blob-security.ts").read_text(encoding="utf-8")
        self.assertIn("privateBlobClientUploadConfigured", route)
        self.assertIn("BLOB_READ_WRITE_TOKEN", security)
        self.assertIn('allowedContentTypes: ["application/pdf"]', route)
        self.assertIn("100 * 1024 * 1024", route)
        self.assertIn("pathname.startsWith(INPUT_PREFIX)", route)
        self.assertNotIn("onUploadCompleted", route)

    def test_blob_api_fails_closed_when_vercel_host_is_not_allowlisted(self) -> None:
        security = (ROOT / "lib" / "structurarag-blob-security.ts").read_text(encoding="utf-8")
        self.assertIn("if (!hosts.has(host))", security)
        self.assertIn("requireBlobAccess", security)
        self.assertIn("timingSafeEqual", security)

    def test_python_blob_output_uploads_are_streamed_and_private(self) -> None:
        app = (ROOT / "webapp" / "app.py").read_text(encoding="utf-8")
        start = app.index("async def _upload_private_blob(")
        end = app.index("async def _delete_private_blob", start)
        upload_impl = app[start:end]
        self.assertIn("_file_byte_chunks", upload_impl)
        self.assertIn("multipart_upload_blob", upload_impl)
        self.assertIn('access="private"', upload_impl)
        self.assertNotIn("path.read_bytes()", upload_impl)

    def test_health_does_not_advertise_oidc_only_as_browser_upload_ready(self) -> None:
        app = (ROOT / "webapp" / "app.py").read_text(encoding="utf-8")
        self.assertIn("def _private_blob_client_upload_configured()", app)
        self.assertIn("_private_blob_client_upload_configured()", app)
        self.assertIn("BLOB_READ_WRITE_TOKEN", app)

    def test_frontend_uses_private_direct_upload_and_signed_output_download(self) -> None:
        client = (ROOT / "webapp" / "static" / "blob-upload-client.ts").read_text(encoding="utf-8")
        html = (ROOT / "webapp" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('access: "private"', client)
        self.assertIn('contentType: "application/pdf"', client)
        self.assertIn("/api/convert-blob", html)
        self.assertIn("/api/structurarag-blob-download", html)
        self.assertIn("signed.url", html)

    def test_vercel_build_command_and_python_sdk_are_declared(self) -> None:
        config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
        package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertEqual(config["buildCommand"], "npm run build:vercel")
        self.assertIn("@vercel/blob", package["dependencies"])
        self.assertIn("vercel-blob>=0.6.2,<0.7", requirements)


if __name__ == "__main__":
    unittest.main()
