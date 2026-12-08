# StructuraRAG Desktop — Windows x64

Desktop shell: **Tauri 2 / Rust**  
Document-processing engines: **existing Python backends packaged as PyInstaller executables**.

## Combined application model

The Tauri shell starts the StructuraRAG FastAPI/PDF engine as a local sidecar and opens it in the main window.

The supplied formatter executable was audited as a PyInstaller one-file application for Python 3.11. It contains a separate Document Formatter backend and frontend, including paired DOCX/reference-PDF processing, document-structure editing, validation, and project/export flows.

For the combined build, make a copy of that formatter executable and name the copy **StructuraRAG.exe**. The build script bundles that file under legacy/StructuraRAG.exe; Tauri starts its original local server and opens a second **StructuraRAG Formatter** window. This is a filename/product-label convention only: the contents remain the supplied formatter executable. Its compiled bytecode is not represented as having been ported into the StructuraRAG Python source.

The formatter executable is optional at build time and is not committed to this Git repository. The default GitHub Actions build contains the main StructuraRAG window only. Do not commit the 45 MB formatter binary unless you intentionally choose a binary distribution mechanism.

## Build prerequisites (Windows)

- Windows 10/11 x64
- Python 3.12 x64
- Rust stable + Cargo (MSVC target)
- Node.js 22+ and npm (to install the prebuilt Tauri CLI)
- Microsoft Visual C++ Build Tools (Desktop development with C++)
- Microsoft Edge WebView2 Runtime
- Internet access on first build to download Python/Rust dependencies and Tauri CLI

Tauri uses WebView2 for its Windows application window. The NSIS installer is configured to download the WebView2 bootstrapper when needed.

## Build StructuraRAG Desktop only

Open PowerShell at the repository root:

~~~powershell
.\desktop\build-windows.ps1
~~~

The script generates the Windows icon, bundles the FastAPI app/PyMuPDF converter/DOCX writer/static UI/extraction rules into structurarag-backend.exe, and builds a per-user NSIS installer.

## Build the combined StructuraRAG application

Rename a copy of the supplied formatter executable to StructuraRAG.exe, then pass its path:

~~~powershell
.\desktop\build-windows.ps1 -StructuraRAGExe "C:\Path\To\StructuraRAG.exe"
~~~

The installer will contain:
- **StructuraRAG Desktop**: the main PDF → DOCX/RAG application.
- **StructuraRAG Formatter**: the original formatter app in a second Tauri window.

The original formatter binary is copied into the bundle as legacy/StructuraRAG.exe; it is not decompiled, rewritten, or modified.

## GitHub Actions build

Workflow: .github/workflows/windows-desktop.yml

The default public workflow builds the StructuraRAG-only installer and uploads the NSIS installer as an Actions artifact. It does not contain the private formatter executable. The combined build requires supplying that executable locally.

## Runtime and privacy

- The StructuraRAG and formatter services bind to loopback only.
- StructuraRAG job data is stored under the operating system's per-user Tauri app-data directory.
- The Tauri shell terminates both managed child processes on exit.
- The desktop build does not enable Vercel serverless mode.

## Limitations

- This is a Windows x64 desktop package, not a Rust rewrite of the Python document engines.
- The formatter remains a separate window until its original editable source project is available for a true unified application.
- AI Lokal requires a reachable Ollama/OpenAI-compatible endpoint; Rule-Based remains offline.
- OCR requires a separately packaged/tested Tesseract runtime.
- Third-party and supplied formatter licensing remains subject to their own terms.

## Troubleshooting

| Symptom | Resolution |
|---|---|
| Rust or Cargo not found | Install Rust stable and reopen PowerShell. |
| MSVC linker missing | Add the Visual Studio C++ Build Tools workload “Desktop development with C++”. |
| PyMuPDF import missing | Re-run the build script. |
| Formatter window absent | Build with -StructuraRAGExe and verify the renamed executable supports --port and --no-browser. |
| WebView2 missing | Install the Microsoft Edge WebView2 Runtime. |
