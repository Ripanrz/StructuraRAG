param(
    [Parameter(Mandatory = $false)]
    [string]$LegacyFormatterExe
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$tauriRoot = Join-Path $projectRoot "src-tauri"

function Require-Command([string]$Name) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Perintah '$Name' tidak ditemukan. Install Rust stable, Cargo, Python 3.12, dan Microsoft C++ Build Tools terlebih dahulu."
    }
}

Require-Command "python"
Require-Command "cargo"
Require-Command "rustc"
Require-Command "npm"

$pythonVersion = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($pythonVersion -ne "3.12") {
    throw "Build desktop diuji dengan Python 3.12; versi aktif: $pythonVersion"
}

Push-Location $projectRoot
try {
    & python -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "Gagal memperbarui pip." }

    & python -m pip install -r desktop-requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "Gagal memasang dependency desktop." }

    & python tools/build_desktop_icon.py
    if ($LASTEXITCODE -ne 0) { throw "Gagal membuat ikon aplikasi." }

    & python tools/build_desktop_sidecar.py
    if ($LASTEXITCODE -ne 0) { throw "Gagal membangun backend sidecar." }

    $legacyConfigPath = Join-Path $tauriRoot "tauri.legacy.conf.json"
    $legacyResourceDir = Join-Path $tauriRoot "resources"
    if ($LegacyFormatterExe) {
        $legacySource = (Resolve-Path -LiteralPath $LegacyFormatterExe).Path
        if (-not (Test-Path -LiteralPath $legacySource -PathType Leaf)) {
            throw "File Document Formatter V1 tidak ditemukan: $LegacyFormatterExe"
        }
        New-Item -ItemType Directory -Force -Path $legacyResourceDir | Out-Null
        Copy-Item -LiteralPath $legacySource -Destination (Join-Path $legacyResourceDir "DocumentFormatterV1.exe") -Force
        $legacyConfig = @{
            bundle = @{
                resources = @{
                    "resources/DocumentFormatterV1.exe" = "legacy/DocumentFormatterV1.exe"
                }
            }
        } | ConvertTo-Json -Depth 10
        Set-Content -LiteralPath $legacyConfigPath -Value $legacyConfig -Encoding utf8
        Write-Host "Document Formatter V1 akan dibundel sebagai jendela kedua."
    }
    else {
        Remove-Item -LiteralPath $legacyConfigPath -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath (Join-Path $legacyResourceDir "DocumentFormatterV1.exe") -Force -ErrorAction SilentlyContinue
        Write-Host "Build StructuraRAG saja. Tambahkan -LegacyFormatterExe untuk menggabungkan Document Formatter V1."
    }

    if (-not (Get-Command "tauri" -ErrorAction SilentlyContinue)) {
        & npm install --global @tauri-apps/cli@2
        if ($LASTEXITCODE -ne 0) { throw "Gagal memasang Tauri CLI." }
    }

    Push-Location $tauriRoot
    try {
        if ($LegacyFormatterExe) {
            & tauri build --config tauri.legacy.conf.json
        }
        else {
            & tauri build
        }
        if ($LASTEXITCODE -ne 0) { throw "Tauri build gagal." }
    }
    finally {
        Pop-Location
    }

    $installerDir = Join-Path $tauriRoot "target\release\bundle\nsis"
    $installers = Get-ChildItem -LiteralPath $installerDir -Filter "*.exe" -File
    if (-not $installers) {
        throw "Build selesai tanpa NSIS installer pada $installerDir"
    }
    Write-Host "Installer Windows berhasil dibuat:"
    $installers | ForEach-Object { Write-Host " - $($_.FullName) ($('{0:N1}' -f ($_.Length / 1MB)) MB)" }
}
finally {
    Pop-Location
}
