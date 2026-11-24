[CmdletBinding()]
param(
    [ValidateSet('female pop singer songwriter', 'British rock band', 'Classical composer opera symphony')]
    [string]$Dopyt,
    [switch]$Prepocitat
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$reports = Join-Path $project 'output/reports'

if ($Prepocitat) {
    $name = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
    $reports = (New-Item -ItemType Directory -Path (Join-Path $project "output/overenie-dopytov/$name")).FullName
    $dockerArgs = @('run', '--rm', '--mount', "type=bind,source=$project,target=/work,readonly",
        '--mount', "type=bind,source=$reports,target=/results", '-w', '/work',
        '-e', 'PYTHONDONTWRITEBYTECODE=1', 'coady/pylucene:10.0.0', 'python', 'tools/compare_lucene.py')
    Write-Host 'Prepocitavam kontrolny index zo SingerBio...'
    docker @dockerArgs --original-fields --output /results/tsv_vs_pylucene_control.json
    if ($LASTEXITCODE -ne 0) { throw 'Porovnanie kontrolneho indexu zlyhalo. Skontroluj, ci bezi Docker Desktop.' }
    Write-Host 'Vyhladavam v celom indexe s Wikipediou...'
    docker @dockerArgs --lucene-index data/full-outer/lucene --output /results/tsv_vs_pylucene_full_outer.json
    if ($LASTEXITCODE -ne 0) { throw 'Porovnanie indexu s Wikipediou zlyhalo.' }
}

$control = Get-Content -LiteralPath (Join-Path $reports 'tsv_vs_pylucene_control.json') -Encoding UTF8 -Raw | ConvertFrom-Json
$full = Get-Content -LiteralPath (Join-Path $reports 'tsv_vs_pylucene_full_outer.json') -Encoding UTF8 -Raw | ConvertFrom-Json
if ($full.artists_tsv_sha256 -ne $control.artists_tsv_sha256) {
    throw 'Reporty pochadzaju z roznych vstupnych profilov.'
}
Write-Host "Reporty: $reports"
Write-Host 'Hviezdicka (*) za menom = profil splnil pravidlo relevantnosti.'
function Format-Hit($hit) {
    if ($hit.relevant) { return "$($hit.name) *" }
    return $hit.name
}
foreach ($query in $full.queries) {
    if ($Dopyt -and $query.query -ne $Dopyt) { continue }
    $comparison = $control.queries | Where-Object query -eq $query.query
    if (-not $comparison) { throw "V kontrolnom reporte chyba dopyt: $($query.query)" }
    $baseline = $query.tsv_smooth
    $original = $comparison.pylucene_bm25
    $wiki = $query.pylucene_bm25
    Write-Host "`n$($query.query)"
    Write-Host $query.criterion
    $table = for ($i = 0; $i -lt 5; $i++) {
        [pscustomobject]@{
            Poradie = $i + 1
            TSV = Format-Hit $baseline.ranking[$i]
            'PyLucene SingerBio' = Format-Hit $original.ranking[$i]
            'PyLucene s wiki' = Format-Hit $wiki.ranking[$i]
        }
    }
    $table | Format-Table -AutoSize -Wrap | Out-Host
    Write-Host ('P@5: TSV {0:0}/5  |  PyLucene SingerBio {1:0}/5  |  PyLucene s wiki {2:0}/5' -f
        ($baseline.precision_at_5 * 5), ($original.precision_at_5 * 5), ($wiki.precision_at_5 * 5))
}
