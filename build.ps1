# Genera dist\minijuegos.exe: un solo archivo que ya trae Python adentro.
# Uso:  powershell -ExecutionPolicy Bypass -File build.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path .venv)) {
    python -m venv .venv
    .\.venv\Scripts\python -m pip install --disable-pip-version-check pyinstaller
}

.\.venv\Scripts\python tools\make_icon.py

.\.venv\Scripts\pyinstaller `
    --noconfirm --clean `
    --onefile --windowed `
    --name minijuegos `
    --icon assets\icon.ico `
    --add-data "assets\icon.png;assets" `
    main.py

if ($LASTEXITCODE -ne 0) { throw "PyInstaller falló" }
Write-Host ""
Write-Host "listo: $PSScriptRoot\dist\minijuegos.exe"
