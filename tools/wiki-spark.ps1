<#
.SYNOPSIS
Spracuje HTML profily SingerBio a lokálne archívy Wikipédie pomocou Apache Spark.
.EXAMPLE
.\tools\wiki-spark.ps1 -PagesPerShard 200
#>
[CmdletBinding()]
param(
    [ValidateRange(1, 64)][int]$Threads = 8,
    [ValidateRange(0, 2147483647)][int]$PagesPerShard = 0,
    [string]$Output
)
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $Output) {
    $Output = if ($PagesPerShard) { "output/consult3-full-outer-first-$PagesPerShard" } else { 'output/consult3-full-outer' }
}
if ([System.IO.Path]::IsPathRooted($Output) -or ($Output -split '[\\/]') -contains '..') {
    throw 'Zadaj výstup ako relatívny priečinok v projekte VINF.'
}
if (Test-Path -LiteralPath (Join-Path $project $Output)) {
    throw "Výstup už existuje: $Output. Na nový výpočet zadaj iný priečinok cez -Output."
}
$job = @('-m', 'singerbio.spark_join', '--master', "local[$Threads]", '--output', $Output.Replace('\','/'))
if ($PagesPerShard) { $job += @('--pages-per-shard', "$PagesPerShard") }
$paths = 'PYTHONPATH=/work:/opt/spark/python:/opt/spark/python/lib/py4j-0.10.9.9-src.zip'
$settings = 'PYSPARK_SUBMIT_ARGS=--driver-memory 1500m --conf spark.sql.shuffle.partitions=16 --conf spark.ui.enabled=false --conf spark.sql.warehouse.dir=/tmp/warehouse pyspark-shell'
docker run --rm --mount "type=bind,source=$project,target=/work" -w /work -e $paths -e $settings --entrypoint python3 apache/spark:4.0.1-python3 @job
if ($LASTEXITCODE -ne 0) { throw "Spark skončil s kódom $LASTEXITCODE." }
