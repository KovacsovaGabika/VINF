# SPUSTENIE CRAWLERA NA POZADÍ PRE TENTO KORPUS.
# Overí vlastné prostredie a existujúce procesy viazané na presnú dátovú cestu.
# Pomocný PowerShell sa spustí so skrytým oknom, oddelenými logmi a uloženou identitou.
# Identita procesu sa neprenáša medzi nezávislými kópiami projektu.

param(
    [string]$Contact = 'VINF university course project; local student operator'
)

$ErrorActionPreference = 'Stop'
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$dataPath = Join-Path $projectRoot 'data'
$runnerPath = Join-Path $PSScriptRoot 'run_corpus.ps1'
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw 'Create the project .venv and install dependencies first; see README.md.'
}

# Read the previous wrapper identity before clearing the operator stop flag.
# Pred spustením sa preverí staršia evidencia wrappera; rovnaké PID nestačí bez zhody príkazového
# riadka.
$backgroundPath = Join-Path $dataPath 'background_run.json'
if (Test-Path -LiteralPath $backgroundPath -PathType Leaf) {
    $previous = Get-Content -LiteralPath $backgroundPath -Encoding UTF8 -Raw | ConvertFrom-Json
    $existing = Get-CimInstance Win32_Process -Filter "ProcessId = $([int]$previous.pid)"
    if ($null -ne $existing -and $existing.Name -ieq 'powershell.exe' -and
        [string]$existing.CommandLine -eq [string]$previous.command_line) {
        throw "The collection wrapper is already running (PID $($existing.ProcessId))."
    }
}

# An orphaned crawler still owns this corpus even when its wrapper has exited.
# Hľadá aj osamotený crawler bez wrappera. Ak už pracuje nad tou istou absolútnou dátovou cestou,
# druhý sa nespustí.
$pythonProcesses = @(Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'")
foreach ($candidateProcess in $pythonProcesses) {
    $candidateCommand = [string]$candidateProcess.CommandLine
    if ($candidateCommand -notmatch '(?:^|\s)-m\s+singerbio(?:\s|$)' -or $candidateCommand -notmatch '(?:^|\s)crawl(?:\s|$)') { continue }
    $dataArgument = [regex]::Match($candidateCommand, '(?:^|\s)--data-dir(?:\s+|=)(?:"(?<quoted>[^"]+)"|(?<plain>\S+))')
    if (-not $dataArgument.Success) { continue }
    $candidateData = $dataArgument.Groups['quoted'].Value
    if (-not $candidateData) { $candidateData = $dataArgument.Groups['plain'].Value }
    if (-not [System.IO.Path]::IsPathRooted($candidateData)) { continue }
    if ([System.IO.Path]::GetFullPath($candidateData).TrimEnd('\') -ieq $dataPath.TrimEnd('\')) {
        throw "The crawler is already running for this corpus (PID $($candidateProcess.ProcessId))."
    }
}

$logPath = Join-Path $dataPath 'logs'
New-Item -ItemType Directory -Force -Path $logPath | Out-Null
$stopPath = Join-Path $dataPath 'STOP'
if (Test-Path -LiteralPath $stopPath -PathType Leaf) { Remove-Item -LiteralPath $stopPath }
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$outputPath = Join-Path $logPath "corpus-$stamp.log"
$errorPath = Join-Path $logPath "corpus-$stamp.errors.log"
function Quote-Literal([string]$Value) { return "'" + $Value.Replace("'", "''") + "'" }
$command = '& ' + (Quote-Literal $runnerPath) + ' -Contact ' + (Quote-Literal $Contact)
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
$launch = @{
    FilePath = 'powershell.exe'; WindowStyle = 'Hidden'; PassThru = $true
    ArgumentList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', $encoded)
    WorkingDirectory = $projectRoot
    RedirectStandardOutput = $outputPath; RedirectStandardError = $errorPath
}
# Spustí iba pripravený wrapper s WindowStyle Hidden. PID a identita sa hneď potom zapíšu pre
# neskoršie bezpečné zastavenie.
$process = Start-Process @launch
$identity = Get-CimInstance Win32_Process -Filter "ProcessId = $($process.Id)"
$run = @{
    pid = $process.Id; started_at = (Get-Date).ToUniversalTime().ToString('o')
    stdout = $outputPath; stderr = $errorPath; mode = 'singerbio_html_links'
    data_directory = $dataPath; project_directory = $projectRoot
    command_line = [string]$identity.CommandLine
    creation_date = if ($null -ne $identity) { $identity.CreationDate.ToUniversalTime().ToString('o') } else { $null }
}
$temporaryPath = Join-Path $dataPath 'background_run.tmp'
[System.IO.File]::WriteAllText($temporaryPath, ($run | ConvertTo-Json -Depth 10), [Text.UTF8Encoding]::new($false))
Move-Item -LiteralPath $temporaryPath -Destination $backgroundPath -Force
Write-Output "Collection wrapper PID $($process.Id). Log: $outputPath"
Write-Output "Corpus: $dataPath. Only SingerBio HTML links are followed."
