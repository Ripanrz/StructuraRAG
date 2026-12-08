# PyInstaller spec for the Tauri-managed local API/worker sidecar.
# Build on Windows x64 with tools/build_desktop_sidecar.py.
from PyInstaller.utils.hooks import collect_all

datas = [
    ("../webapp/static", "webapp/static"),
    ("../Tools_Formatting/gold_standard_rules.md", "Tools_Formatting"),
]
binaries = []
hiddenimports = [
    "Tools_Formatting.convert_pdf_batch",
    "webapp.app",
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.lifespan.on",
    "multipart",
]

# Collect runtime data and hidden imports for packages that use dynamic imports
# or native resources. PyInstaller deduplicates files during analysis.
for package in ("fastapi", "starlette", "uvicorn", "pydantic", "multipart", "pymupdf", "docx"):
    package_datas, package_binaries, package_hiddenimports = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hiddenimports

a = Analysis(
    ["../desktop_entry.py"],
    pathex=[".."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "PyQt5", "PyQt6", "PySide6", "pytest"],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="structurarag-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)
