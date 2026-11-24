# ZASTAVENIE IBA OVERENÝCH PROCESOV TOHTO KORPUSU.
# Porovnáva PID, čas vytvorenia, príkazový riadok a konkrétnu dátovú cestu.
# Najskôr zastaví wrapper a požiada crawler o uloženie stavu cez STOP.
# Až po čakacej lehote môže ukončiť stále existujúci znovu overený proces.
# Nikdy sa plošne neukončujú všetky Python alebo PowerShell procesy.

$ErrorActionPreference = 'Stop'
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$dataPath = Join-Path $projectRoot 'data'
$runnerPath = Join-Path $PSScriptRoot 'run_corpus.ps1'
$backgroundPath = Join-Path $dataPath 'background_run.json'
$run = $null
if (Test-Path -LiteralPath $backgroundPath -PathType Leaf) {
    $run = Get-Content -LiteralPath $backgroundPath -Encoding UTF8 -Raw | ConvertFrom-Json
}

# Overí, že proces patrí konkrétnemu uloženému wrapperu vrátane dekódovaného príkazu na správny
# run_corpus.ps1.
function Is-ExpectedWrapper($Process) {
    if ($null -eq $run -or $Process.ProcessId -ne [int]$run.pid -or $Process.Name -ine 'powershell.exe') { return $false }
    if ([string]$run.project_directory -ine $projectRoot -or [string]$run.data_directory -ine $dataPath) { return $false }
    if ([string]$Process.CommandLine -ne [string]$run.command_line) { return $false }
    if ($run.creation_date -and $Process.CreationDate.ToUniversalTime().ToString('o') -ne [string]$run.creation_date) { return $false }
    $match = [regex]::Match([string]$Process.CommandLine, '(?i)-EncodedCommand\s+"?(?<encoded>[A-Za-z0-9+/=]+)')
    if (-not $match.Success) { return $false }
    try { $decoded = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String($match.Groups['encoded'].Value)) }
    catch { return $false }
    $quotedRunner = "'" + $runnerPath.Replace("'", "''") + "'"
    return $decoded.StartsWith('& ' + $quotedRunner + ' -Contact ')
}
# Crawler musí mať správny modul, príkaz crawl a presnú absolútnu cestu --data-dir tejto pracovnej
# kópie.
function Is-ExpectedCrawler($Process) {
    if ($Process.Name -notmatch '^python(w)?\.exe$') { return $false }
    $command = [string]$Process.CommandLine
    if ($command -notmatch '(?:^|\s)-m\s+singerbio(?:\s|$)' -or $command -notmatch '(?:^|\s)crawl(?:\s|$)') { return $false }
    $match = [regex]::Match($command, '(?:^|\s)--data-dir(?:\s+|=)(?:"(?<quoted>[^"]+)"|(?<plain>\S+))')
    if (-not $match.Success) { return $false }
    $value = $match.Groups['quoted'].Value
    if (-not $value) { $value = $match.Groups['plain'].Value }
    if (-not [System.IO.Path]::IsPathRooted($value)) { return $false }
    try { return [System.IO.Path]::GetFullPath($value).TrimEnd('\') -ieq $dataPath.TrimEnd('\') }
    catch { return $false }
}
# Tesne pred ukončením znovu načíta proces. Ak PID už patrí inému procesu, ukončenie odmietne.
function Stop-VerifiedProcess($Process) {
    $current = Get-CimInstance Win32_Process -Filter "ProcessId = $($Process.ProcessId)"
    if ($null -eq $current) { return $false }
    if ($current.CreationDate -ne $Process.CreationDate -or $current.CommandLine -ne $Process.CommandLine) {
        throw "PID $($Process.ProcessId) changed identity; refusing to stop it."
    }
    $termination = Invoke-CimMethod -InputObject $current -MethodName Terminate -Arguments @{ Reason = [uint32]0 }
    if ($termination.ReturnValue -ne 0 -and $null -ne (Get-CimInstance Win32_Process -Filter "ProcessId = $($Process.ProcessId)")) {
        throw "Termination failed for verified PID $($Process.ProcessId): $($termination.ReturnValue)."
    }
    Write-Output "Stopped verified $($current.Name) PID $($current.ProcessId)."
    return $true
}

# A denied inventory must fail; never fall back to broad Python or PowerShell termination.
$processes = @(Get-CimInstance Win32_Process)
$wrappers = @($processes | Where-Object { Is-ExpectedWrapper $_ })
$crawlers = @($processes | Where-Object { Is-ExpectedCrawler $_ })
if ($wrappers.Count -eq 0 -and $crawlers.Count -eq 0) {
    Write-Output "No verified collection process is running for $dataPath. Files unchanged."
    exit 0
}
foreach ($wrapper in $wrappers) { Stop-VerifiedProcess $wrapper | Out-Null }
New-Item -ItemType Directory -Force -Path $dataPath | Out-Null
[System.IO.File]::WriteAllText((Join-Path $dataPath 'STOP'), 'manual_stop', [Text.UTF8Encoding]::new($false))

# Allow checkpointing first; a blocked network read may require a verified force stop.
# Dá crawlerovi čas reagovať na STOP a uložiť kontrolný bod. Čakanie prebieha po krátkych krokoch.
$deadline = (Get-Date).AddSeconds(12)
do {
    $processes = @(Get-CimInstance Win32_Process)
    $crawlers = @($processes | Where-Object { Is-ExpectedCrawler $_ })
    if ($crawlers.Count -eq 0) { break }
    Start-Sleep -Milliseconds 500
} while ((Get-Date) -lt $deadline)
$byId = @{}
foreach ($process in $processes) { $byId[[int]$process.ProcessId] = $process }
function Process-Depth($Process) {
    $depth = 0; $parentId = [int]$Process.ParentProcessId
    while ($byId.ContainsKey($parentId) -and $depth -lt 32) {
        $depth += 1; $parentId = [int]$byId[$parentId].ParentProcessId
    }
    return $depth
}
foreach ($crawler in @($crawlers | Sort-Object @{ Expression = { Process-Depth $_ }; Descending = $true })) {
    Stop-VerifiedProcess $crawler | Out-Null
}
# Až po potvrdení, že zodpovedajúci proces skončil, možno frontier označiť ako zastavený.
$remaining = @(Get-CimInstance Win32_Process | Where-Object { (Is-ExpectedCrawler $_) -or (Is-ExpectedWrapper $_) })
if ($remaining.Count -gt 0) { throw 'A matching process remains; frontier was not marked as stopped.' }
$frontierPath = Join-Path $dataPath 'frontier.json'
if (Test-Path -LiteralPath $frontierPath -PathType Leaf) {
    $state = Get-Content -LiteralPath $frontierPath -Encoding UTF8 -Raw | ConvertFrom-Json
    $state | Add-Member -NotePropertyName running -NotePropertyValue $false -Force
    $state | Add-Member -NotePropertyName stop_reason -NotePropertyValue 'manual_stop' -Force
    $state | Add-Member -NotePropertyName updated_at -NotePropertyValue ((Get-Date).ToUniversalTime().ToString('o')) -Force
    $temporaryPath = Join-Path $dataPath 'frontier.stop.tmp'
    [System.IO.File]::WriteAllText($temporaryPath, ($state | ConvertTo-Json -Depth 100), [Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $temporaryPath -Destination $frontierPath -Force
}
Write-Output 'Collection stopped. HTML, metadata, pending URLs and the HTTP timer are preserved.'
