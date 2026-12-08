#!/usr/bin/env python3
"""Build the Windows x64 PyInstaller sidecar consumed by Tauri."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = "x86_64-pc-windows-msvc"
SOURCE = ROOT / "dist" / "structurarag-backend.exe"
DEST_DIR = ROOT / "src-tauri" / "binaries"
DEST = DEST_DIR / f"structurarag-backend-{TARGET}.exe"


def main() -> int:
    if os.name != "nt" or platform.machine().lower() not in {"amd64", "x86_64"}:
        print("Build sidecar saat ini hanya mendukung Windows x64.", file=sys.stderr)
        return 2

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller belum terpasang. Jalankan: python -m pip install -r desktop-requirements.txt", file=sys.stderr)
        return 2

    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / "build" / "pyinstaller"),
        str(ROOT / "desktop" / "structurarag-backend.spec"),
    ]
    result = subprocess.run(command, cwd=ROOT, check=False)
    if result.returncode:
        return result.returncode
    if not SOURCE.is_file():
        print(f"Sidecar build tidak ditemukan: {SOURCE}", file=sys.stderr)
        return 1

    DEST_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SOURCE, DEST)
    print(f"Sidecar siap: {DEST}")
    print(f"Ukuran: {DEST.stat().st_size:,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
