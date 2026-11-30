# Spustenie z PowerShellu: .\Vyhladavac.ps1
param()

$ErrorActionPreference = 'Stop'
$codePath = Join-Path $PSScriptRoot 'singerbio'
$indexPath = Join-Path $PSScriptRoot 'data/full-outer/lucene'
if (-not (Test-Path -Path (Join-Path $indexPath 'segments_*') -PathType Leaf)) {
    throw "V priečinku $indexPath chýba index. Postup jeho vytvorenia nájdeš v README.md pri príkaze lucene-index."
}
if (-not (Get-Command docker -CommandType Application -ErrorAction SilentlyContinue)) {
    throw 'Na spustenie vyhľadávača potrebuješ Docker Desktop. Po inštalácii otvor nové okno PowerShellu.'
}

$dockerArgs = @('run', '--rm', '-i')
$useTerminal = -not ($MyInvocation.ExpectingInput -or $MyInvocation.PipelinePosition -lt $MyInvocation.PipelineLength -or
    [Console]::IsInputRedirected -or [Console]::IsOutputRedirected)
if ($useTerminal) {
    $dockerArgs += '-t'
    Write-Host 'Otváram hudobný index…' -ForegroundColor Cyan
}
$dockerArgs += @(
    '--mount', "type=bind,source=$codePath,target=/work/singerbio,readonly",
    '--mount', "type=bind,source=$indexPath,target=/work/data/full-outer/lucene,readonly",
    '-w', '/work', '-e', 'PYTHONUTF8=1', '-e', 'PYTHONDONTWRITEBYTECODE=1',
    'coady/pylucene:10.0.0', 'python', '-m', 'singerbio', '--data-dir', 'data/full-outer', 'lucene-ui'
)

if ($useTerminal) {
    docker @dockerArgs
} else {
    # Windows PowerShell 5.1 číta výstup externých programov v kódovaní konzoly.
    $previousEncoding = [Console]::OutputEncoding
    try {
        $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
        [Console]::OutputEncoding = $OutputEncoding
        if ($MyInvocation.ExpectingInput) {
            $input | docker @dockerArgs
        } else {
            docker @dockerArgs
        }
    } finally {
        [Console]::OutputEncoding = $previousEncoding
    }
}
if ($LASTEXITCODE -eq 125) {
    throw 'Docker nemohol spustiť vyhľadávač. Skontroluj, či beží Docker Desktop v režime Linux containers, a prečítaj si hlásenie vyššie.'
}
if ($LASTEXITCODE -notin 0, 130) {
    throw "Vyhľadávač skončil s kódom $LASTEXITCODE. Podrobnosti nájdeš v hlásení vyššie."
}
