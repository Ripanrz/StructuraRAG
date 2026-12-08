"""Frozen desktop backend entrypoint for StructuraRAG.

Modes:
  --desktop-server: start the local FastAPI UI/API service.
  --worker: execute the existing PDF conversion CLI in an isolated child process.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="structurarag-backend")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--desktop-server", action="store_true")
    modes.add_argument("--worker", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)

    # PyInstaller re-enters this same one-file executable for an isolated job.
    # Pass the remaining arguments unchanged to the existing tested CLI.
    if args_list and args_list[0] == "--worker":
        from Tools_Formatting.convert_pdf_batch import main as convert_main

        sys.argv = ["convert_pdf_batch.py", *args_list[1:]]
        return int(convert_main())

    args = _parse_args(args_list)
    os.environ["STRUCTURARAG_DESKTOP_RUNTIME"] = "1"
    os.environ.pop("VERCEL", None)
    if args.data_dir:
        args.data_dir.mkdir(parents=True, exist_ok=True)
        os.environ["STRUCTURARAG_WEB_DATA_DIR"] = str(args.data_dir.resolve())

    # Import after environment setup: app.py reads runtime and data paths at
    # import time, so the desktop profile must be in place first.
    import uvicorn
    from webapp.app import app

    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level="warning",
        access_log=False,
        workers=1,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
