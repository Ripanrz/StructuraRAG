# Optional private build input

Place a copy of the original formatter executable here under this exact filename:

StructuraRAG.exe

The file must still support:

~~~powershell
StructuraRAG.exe --port 8765 --no-browser
~~~

The executable contents remain those of the existing formatter application; only its packaged filename is changed. Do not commit this binary to Git.

Alternatively:

~~~powershell
.\desktop\build-windows.ps1 -StructuraRAGExe "C:\Path\To\StructuraRAG.exe"
~~~
