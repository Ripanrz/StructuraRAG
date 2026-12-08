from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import desktop_entry  # noqa: E402
from webapp import app as app_module  # noqa: E402


class DesktopPackagingTests(unittest.TestCase):
    def test_desktop_entry_accepts_server_and_worker_modes(self) -> None:
        server = desktop_entry._parse_args([
            "--desktop-server", "--host", "127.0.0.1", "--port", "8765",
            "--data-dir", str(ROOT / "temp-data"),
        ])
        self.assertTrue(server.desktop_server)
        self.assertFalse(server.worker)
        self.assertEqual(server.port, 8765)
        worker = desktop_entry._parse_args(["--worker"])
        self.assertTrue(worker.worker)
        self.assertFalse(worker.desktop_server)

    def test_frozen_backend_uses_same_executable_for_cli_worker(self) -> None:
        with patch.object(app_module.sys, "frozen", True, create=True):
            with patch.dict("os.environ", {"STRUCTURARAG_DESKTOP_RUNTIME": "1"}):
                self.assertEqual(
                    app_module._converter_command_prefix(),
                    [sys.executable, "--worker"],
                )

    def test_pyinstaller_spec_bundles_ui_and_extraction_rules(self) -> None:
        spec = (ROOT / "desktop" / "structurarag-backend.spec").read_text(encoding="utf-8")
        self.assertIn("webapp/static", spec)
        self.assertIn("Tools_Formatting/gold_standard_rules.md", spec)
        self.assertIn("Tools_Formatting.convert_pdf_batch", spec)
        self.assertIn("name=\"structurarag-backend\"", spec)

    def test_icon_builder_creates_valid_windows_ico_with_standard_library(self) -> None:
        import struct
        import tempfile
        from tools.build_desktop_icon import build_icon

        with tempfile.TemporaryDirectory() as temporary:
            icon_path = Path(temporary) / "icon.ico"
            payload = build_icon(icon_path)
            self.assertTrue(icon_path.is_file())
            self.assertEqual(payload[:6], struct.pack("<HHH", 0, 1, 1))
            width, height, _colors, _reserved, planes, bpp, size, offset = struct.unpack(
                "<BBBBHHII", payload[6:22]
            )
            self.assertEqual((width, height), (0, 0))
            self.assertEqual((planes, bpp), (1, 32))
            self.assertEqual(offset, 22)
            self.assertEqual(size, len(payload) - offset)
            dib_width, dib_height = struct.unpack("<ii", payload[22 + 4:22 + 12])
            self.assertEqual((dib_width, dib_height), (256, 512))

    def test_tauri_config_declares_windows_installer_and_sidecar(self) -> None:
        config = json.loads((ROOT / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
        self.assertEqual(config["bundle"]["targets"], ["nsis"])
        self.assertIn("binaries/structurarag-backend", config["bundle"]["externalBin"])
        self.assertEqual(config["bundle"]["icon"], ["icons/icon.ico"])
        self.assertEqual(config["app"]["windows"], [])
        self.assertEqual(
            config["bundle"]["windows"]["webviewInstallMode"]["type"],
            "downloadBootstrapper",
        )

    def test_rust_shell_keeps_both_services_loopback_only_and_formatter_is_optional(self) -> None:
        rust = (ROOT / "src-tauri" / "src" / "main.rs").read_text(encoding="utf-8")
        self.assertIn('"127.0.0.1"', rust)
        self.assertIn("structurarag-backend", rust)
        self.assertIn("StructuraRAG.exe", rust)
        self.assertIn('"--no-browser"', rust)
        self.assertIn("StructuraRAG Formatter", rust)
        self.assertIn("RunEvent::Exit", rust)

    def test_windows_build_script_accepts_optional_structurarag_formatter_binary(self) -> None:
        script = (ROOT / "desktop" / "build-windows.ps1").read_text(encoding="utf-8")
        self.assertIn("[string]$StructuraRAGExe", script)
        self.assertIn("tauri.formatter.conf.json", script)
        self.assertIn("tauri build", script)
        self.assertIn("npm install --global @tauri-apps/cli@2", script)
        workflow = (ROOT / ".github" / "workflows" / "windows-desktop.yml").read_text(encoding="utf-8")
        self.assertIn("runs-on: windows-latest", workflow)
        self.assertIn("actions/setup-node@v7", workflow)
        self.assertIn("npm install --global @tauri-apps/cli@2", workflow)
        self.assertIn("actions/upload-artifact@v6", workflow)
        self.assertIn("bundle/nsis/*.exe", workflow)

    def test_private_formatter_executable_is_not_committed_by_default(self) -> None:
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("desktop/vendor/*.exe", ignore)
        self.assertIn("src-tauri/resources/*.exe", ignore)


if __name__ == "__main__":
    unittest.main()
