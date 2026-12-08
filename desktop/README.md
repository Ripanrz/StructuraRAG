# StructuraRAG Desktop — Windows x64

Desktop shell: **Tauri 2 / Rust**  
Document-processing engines: **existing Python backends packaged as PyInstaller executables**.

## Combined application model

The Tauri shell starts the current StructuraRAG application as a local sidecar and opens it in the main window.

The user's supplied **StructuraRAG.exe** was inspected as a PyInstaller one-file executable for Python 3.11. The archive contains a separate Document Formatter backend and frontend, including:
- paired DOCX + reference PDF processing;
- native DOCX parsing and structure reconstruction;
- source-order and layout-aware PDF parsing;
- canonical document IR and editable structure nodes;
- table/visual classification and validation;
- manual edits, image insertion, undo/redo, and review reporting;
- DOCX, TXT, JSON, and project-bundle export;
- project import and recovery.

The original formatter executable exposes its own local server and accepts --port and --no-browser. When that executable is supplied to the desktop build, Tauri starts it on an ephemeral loopback port and opens a second **StructuraRAG Formatter** window. This preserves the original V1 runtime and behavior instead of pretending compiled bytecode has been ported into StructuraRAG's Python source.

**The formatter binary is optional at build time and is not stored in this Git repository.** The default GitHub Actions build contains the StructuraRAG window. To produce the combined two-window installer, provide the V1 executable to the local build script or place it at desktop/vendor/StructuraRAG.exe and build with that path. Do not commit the 45 MB executable unless you intentionally choose a binary distribution mechanism.

## Build prerequisites (Windows)

- Windows 10/11 x64
- Python 3.12 x64
- Rust stable + Cargo (MSVC target)
- Node.js 22+ and npm (to install the prebuilt Tauri CLI)
- Microsoft Visual C++ Build Tools (Desktop development with C++)
- Microsoft Edge WebView2 Runtime
- Internet access on first build to download Python/Rust dependencies and Tauri CLI

Tauri uses WebView2 for its Windows application window. The NSIS installer is configured to download the WebView2 bootstrapper when needed.

## Build StructuraRAG Desktop

Open PowerShell at the repository root:

~~~powershell
.\desktop\build-windows.ps1
~~~

The script:
1. installs Python desktop dependencies;
2. generates the Windows icon at src-tauri/icons/icon.ico using only the Python standard library;
3. bundles the FastAPI app, PyMuPDF converter, DOCX writer, static UI, and extraction rules into structurarag-backend.exe;
4. installs Tauri CLI if missing;
5. builds the Tauri Rust application;
6. creates an NSIS setup executable in src-tauri\target\release\bundle\nsis\.

The installer is the recommended artifact. Do not distribute only structurarag-desktop.exe: the application also needs its bundled backend sidecar and other installer resources.

## Build the combined two-window application

Rename a copy of the existing formatter executable to `StructuraRAG.exe`, then pass its full path:

~~~powershell
.\desktop\build-windows.ps1 -StructuraRAGExe "C:\Path\To\App V1 - Portable - Update 6.exe"
~~~

The script adds the V1 EXE to the Tauri bundle at legacy/DocumentFormatterV1.exe. When the app starts:
- **StructuraRAG Desktop** opens in the main window.
- **Document Formatter V1** opens in a second window, using the original V1 server and frontend.

The original EXE is not recompiled, decompiled, or modified. It remains a sidecar process and is terminated when the desktop app exits.

## GitHub Actions build

Workflow: .github/workflows/windows-desktop.yml

Every push to main or feature/tauri-desktop-windows, plus manual dispatch, builds the StructuraRAG Desktop installer on windows-latest and uploads it as an Actions artifact. The public CI build does not contain the private V1 EXE unless you deliberately add that binary to the repository/build environment.

Download from:
**GitHub → Actions → Windows Desktop Build → Artifacts → StructuraRAG-Desktop-Windows-x64**

## Runtime and privacy

- The Python/FastAPI service binds to 127.0.0.1 on an available ephemeral port.
- Local job files and SQLite history are stored under the operating system's per-user Tauri app-data directory.
- The V1 formatter runs on a different available loopback port.
- Neither local service is exposed to the LAN.
- The local app remains protected by the existing request/origin guard.
- The Tauri shell terminates its managed child processes on exit.
- The desktop build does not enable Vercel serverless mode.

## Limitations

- This is a Windows x64 build target, not a Rust rewrite of the Python document engines.
- The Tauri UI uses the current StructuraRAG frontend; V1 remains a second window until its original source project is available for a unified UI.
- The formatter runs from the original PyInstaller executable. If it is not supplied to the build, only StructuraRAG is included.
- AI Lokal still requires a reachable Ollama/OpenAI-compatible endpoint; Rule-Based remains offline.
- OCR still requires a separately packaged/tested Tesseract runtime; this configuration does not claim OCR is bundled.
- Application code is MIT-licensed as shown in the repository. The supplied V1 executable and third-party dependencies retain their respective license terms.

## Troubleshooting

| Symptom | Resolution |
|---|---|
| Rust or Cargo not found | Install Rust stable and reopen PowerShell. |
| MSVC linker missing | Add the Visual Studio C++ Build Tools workload “Desktop development with C++”. |
| PyMuPDF import missing | Re-run the build script; it installs the desktop requirements and includes PyMuPDF in the sidecar. |
| Backend never starts | Check Windows Defender/endpoint protection logs and the Tauri application logs; loopback binding must be available. |
| Formatter window absent | Build with -LegacyFormatterExe and verify the file is a working copy of the original formatter. |
| WebView2 missing | Run the installer with internet access or install the Microsoft Edge WebView2 Runtime. |
