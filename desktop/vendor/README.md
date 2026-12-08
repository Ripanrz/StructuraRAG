# Optional private build input

Place the user's original executable here when building the combined two-window desktop package:

StructuraRAG.exe

The build script expects a valid PyInstaller executable that supports:

~~~powershell
DocumentFormatterV1.exe --port 8765 --no-browser
~~~

The file is intentionally not committed to this repository. You can also pass its location with:

~~~powershell
.\desktop\build-windows.ps1 -StructuraRAGExe "C:\Path\To\StructuraRAG.exe"
~~~
