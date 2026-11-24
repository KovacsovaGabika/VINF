# WRAPPER POSTUPU PILOT -> OVERENIE -> POKRAČOVANIE ZBERU.
# Všetky cesty odvodzuje z vlastného priečinka, takže zostávajú v tejto kópii projektu.
# Overenie pilotu je trvalo uložené vo frontier.json a pri ďalšom štarte sa neobchádza.
# Na konci sa vypočítajú iba technické štatistiky HTML; extrakcia a index sú oddelené fázy.

param([string]$Contact = 'VINF university course project; local student operator')

$ErrorActionPreference = 'Stop'
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$dataPath = Join-Path $projectRoot 'data'
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
$configPath = Join-Path $projectRoot 'configs/corpus.json'
$frontierPath = Join-Path $dataPath 'frontier.json'
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw 'Create the project .venv and install dependencies first; see README.md.'
}
Set-Location -LiteralPath $projectRoot
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUNBUFFERED = '1'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Text.UTF8Encoding]::new($false)

$pilotVerified = $false
if (Test-Path -LiteralPath $frontierPath -PathType Leaf) {
    $state = Get-Content -LiteralPath $frontierPath -Encoding UTF8 -Raw | ConvertFrom-Json
    $pilotVerified = $state.pilot_verified -eq $true
}
# Bez platného overenia sa najprv zozbiera a overí vzorka najmenej dvadsiatich unikátnych profilov.
if (-not $pilotVerified) {
    Write-Output 'Pilot: download up to 20 unique artist pages using the same recoverable frontier.'
    & $pythonPath -m singerbio --data-dir $dataPath crawl --config $configPath --contact $Contact --max-artists 20
    if ($LASTEXITCODE -ne 0) { throw 'Pilot paused or failed. Inspect the frontier and logs before restarting.' }
    & $pythonPath -m singerbio --data-dir $dataPath verify-pilot --min-artists 20
    if ($LASTEXITCODE -ne 0) { throw 'Pilot verification failed; full collection was not started.' }
}

$collectionConfig = Get-Content -LiteralPath $configPath -Encoding UTF8 -Raw | ConvertFrom-Json
Write-Output "Pilot verified. Continuing the same frontier toward $($collectionConfig.target_bytes) artist HTML bytes."
# Pokračuje v tej istej obnoviteľnej fronte. Nová verzia ani tento komentár nemenia pravidlá
# objavovania zdrojov.
& $pythonPath -m singerbio --data-dir $dataPath crawl --config $configPath --contact $Contact
if ($LASTEXITCODE -ne 0) { throw 'Crawler paused or failed. Inspect the frontier and logs before restarting.' }

# Only local technical statistics follow collection.
# Štatistika po ukončení umožní odlíšiť dosiahnutý cieľ od vyčerpania dostupnej fronty.
& $pythonPath -m singerbio --data-dir $dataPath stats
if ($LASTEXITCODE -ne 0) { throw 'Technical HTML statistics failed.' }
$state = Get-Content -LiteralPath $frontierPath -Encoding UTF8 -Raw | ConvertFrom-Json
Write-Output "Collection finished. Reason: $($state.stop_reason). Technical statistics are saved."
Write-Output 'The frontier is not expanded automatically when available HTML links are exhausted.'
