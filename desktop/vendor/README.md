# Optional private build input

Place a copy of the supplied formatter executable here, renamed:

`StructuraRAG.exe`

The executable must support:

~~~powershell
StructuraRAG.exe --port 8765 --no-browser
~~~

The build script bundles this file at `legacy/StructuraRAG.exe` and starts it as the second desktop window. The file is intentionally not committed to this repository.

You can also pass its path explicitly:

~~~powershell
.\desktop\build-windows.ps1 -StructuraRAGExe "C:\Path\To\StructuraRAG.exe"
~~~

Only the packaged filename is normalized. The original executable contents are retained.

