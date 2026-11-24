# INŠTALÁCIA SAMOSTATNÉHO PROSTREDIA PROJEKTU.
# Parameter Python určuje interpreter 3.12 alebo novší. .venv vzniká v tejto kópii.
# Dočasné súbory inštalácie sa smerujú do .buildtmp; pevné verzie sú v requirements.lock.txt.
# Push-Location/finally obnoví pôvodný pracovný priečinok aj pri chybe.

param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$temporaryPath = Join-Path $projectRoot '.buildtmp'
New-Item -ItemType Directory -Force -Path $temporaryPath | Out-Null
$env:TEMP = $temporaryPath
$env:TMP = $temporaryPath
$env:PYTHONUTF8 = '1'
Push-Location -LiteralPath $projectRoot
try {
    # Vytvorí oddelené prostredie, takže balíky iných projektov neovplyvnia túto aplikáciu.
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Environment creation failed. Use Python >=3.12.' }
    # Nainštaluje overené verzie a tento projekt v editovateľnom režime. Zmena zdrojov sa potom
    # prejaví bez opätovnej inštalácie.
    & ./.venv/Scripts/python.exe -m pip install -r requirements.lock.txt -e .
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
} finally { Pop-Location }
