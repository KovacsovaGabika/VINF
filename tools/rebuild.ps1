# VÝSLOVNÉ OPAKOVANÉ SPRACOVANIE ULOŽENÉHO KORPUSU.
# Poradie je extrakcia -> index -> porovnanie IDF -> štatistika.
# SkipTokens vynechá nové počítanie BPE, ak ho používateľ nepotrebuje.
# Každý nenulový návratový kód preruší ďalšie fázy; nepracuje sa s chybným medzivýsledkom.

param([switch]$SkipTokens)
$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
$env:PYTHONUTF8 = '1'
Push-Location -LiteralPath $projectRoot
try {
    # Overí zdrojové HTML a vyrobí tabuľky povolených údajov. Nesťahuje nové stránky.
    & $pythonPath -m singerbio extract
    if ($LASTEXITCODE -ne 0) { throw 'Extraction failed.' }
    # Po extrakcii vytvorí vlastný invertovaný TSV index a obe normy dokumentov.
    & $pythonPath -m singerbio index
    if ($LASTEXITCODE -ne 0) { throw 'Index build failed.' }
    # Porovná classic a smooth na troch predvolených dopytoch a uloží výsledky.
    & $pythonPath -m singerbio compare
    if ($LASTEXITCODE -ne 0) { throw 'IDF comparison failed.' }
    # Štatistika môže využiť existujúci platný súhrn tokenov; bez tohto prepínača ich prepočíta.
    if ($SkipTokens) { & $pythonPath -m singerbio stats }
    else { & $pythonPath -m singerbio stats --tokens }
    if ($LASTEXITCODE -ne 0) { throw 'Statistics failed.' }
} finally { Pop-Location }
