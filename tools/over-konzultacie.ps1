# Spusti z PowerShellu. Kazdy beh vytvori vlastny priecinok pod output/overenie.
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$archive = 'wikipedia/enwiki-2026-10-01-p10p1113635.xml.bz2'
$artists = 'output/consult3-demo/artists.tsv'
$metadata = 'output/consult3-demo/metadata.tsv'
foreach ($inputFile in @($archive, $artists, $metadata)) {
    if (-not (Test-Path -LiteralPath (Join-Path $project $inputFile) -PathType Leaf)) {
        throw "Chyba vstupny subor: $inputFile"
    }
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Na spustenie potrebujes Docker Desktop.' }
$engine = docker info --format '{{.OSType}}'
if ($LASTEXITCODE -ne 0 -or $engine -ne 'linux') { throw 'Spusti Docker Desktop s Linux containers a zopakuj prikaz.' }

$runName = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
$run = (New-Item -ItemType Directory -Path (Join-Path $project "output/overenie/$runName")).FullName
$mounts = @('run', '--rm', '--mount', "type=bind,source=$project,target=/work,readonly",
    '--mount', "type=bind,source=$run,target=/check", '-w', '/work', '-e', 'PYTHONDONTWRITEBYTECODE=1')
$lucene = 'coady/pylucene:10.0.0'

Write-Host "Vysledky tohto behu: $run"
Write-Host '[1/4] Spark spracuje ulozene HTML a prvych 700 stranok jedneho archivu Wikipedie.'
$pythonPath = 'PYTHONPATH=/work:/opt/spark/python:/opt/spark/python/lib/py4j-0.10.9.9-src.zip'
$sparkOptions = 'PYSPARK_SUBMIT_ARGS=--driver-memory 1000m --conf spark.sql.shuffle.partitions=4 --conf spark.ui.enabled=false --conf spark.ui.showConsoleProgress=false --conf spark.sql.warehouse.dir=/tmp/warehouse pyspark-shell'
$job = @('-m', 'singerbio.spark_join', '--artists', $artists, '--metadata', $metadata,
    '--wiki', $archive, '--pages-per-shard', '700', '--master', 'local[2]',
    '--cache', '/tmp/wiki-artist-cache', '--output', '/check/spark')
docker @mounts -e $pythonPath -e $sparkOptions --entrypoint python3 apache/spark:4.0.1-python3 @job
if ($LASTEXITCODE -ne 0) { throw 'Spark nedokoncil spracovanie.' }

Write-Host '[2/4] Kontrola povodnych profilov, kandidatov a rozhodnuti v TSV.'
docker @mounts $lucene python tools/report_join.py --run /check/spark --artists $artists --out /check/JOIN.md
if ($LASTEXITCODE -ne 0) { throw 'Vysledne TSV nesuhlasia so vstupmi alebo s metrikami.' }
function Read-Table($table) {
    Import-Csv -LiteralPath (Join-Path $run "spark/$table/part-00000.tsv") -Delimiter "`t" -Encoding UTF8
}
$stats = Read-Table 'metrics'
$rows = @(Read-Table 'joined')
$paired = @($rows | Where-Object row_origin -eq 'matched')
$sourceOnly = @($rows | Where-Object row_origin -eq 'singerbio_only')
$wikiOnly = @($rows | Where-Object row_origin -eq 'wiki_only')
$ids = @($paired.wiki_page_id | Sort-Object -Unique)
$allWiki = @($rows | Where-Object { $_.wiki_page_id } | Select-Object -ExpandProperty wiki_page_id | Sort-Object -Unique)
if ($stats.pages_scanned -ne '700' -or $paired.Count -ne 3 -or ($ids -join ',') -ne '1307,1331,1425' -or
    $sourceOnly.Count -ne 3 -or $wikiOnly.Count -ne 4 -or $allWiki.Count -ne 7 -or $rows.Count -ne 10) {
    throw 'Ocakavanych je 6 profilov a 7 wiki interpretov. V TSV ma byt 3 matched, 3 singerbio_only a 4 wiki_only.'
}
$band = $paired | Where-Object artist_id -eq 'the-alan-parsons-project'
$abba = $sourceOnly | Where-Object artist_id -eq 'abba'
$wikiAbba = $wikiOnly | Where-Object wiki_page_id -eq '880'
$analog = $wikiOnly | Where-Object wiki_page_id -eq '875'
$candidate = Read-Table 'candidates' | Where-Object name_key -eq 'abba'
if ($band.wiki_page_id -ne '1307' -or $band.formation_year -ne '1975' -or $band.wiki_identity_year -ne '1975' -or
    $band.match_reason -ne 'matched_name_type_year' -or $band.wiki_genre -notmatch 'rock') {
    throw 'The Alan Parsons Project ma mat ID 1307, zhodny rok 1975 a rock vo wiki zanri.'
}
if ($abba.formation_year -ne '1970' -or $candidate.wiki_identity_year -ne '1972' -or
    $abba.match_reason -ne 'conflict_or_insufficient' -or $abba.wiki_page_id -or $abba.wiki_genre -or
    $wikiAbba.wiki_identity_year -ne '1972' -or $wikiAbba.artist_id) {
    throw 'ABBA ma pri rozpore rokov 1970 a 1972 zostat v dvoch riadkoch, jeden z kazdeho zdroja.'
}
if ($analog.wiki_title -ne 'Analog Brothers' -or $analog.wiki_artist_type -ne 'group' -or $analog.artist_id -or $analog.name) {
    throw 'V TSV chyba samostatny clanok Analog Brothers, ID 875, ktory v malej vzorke SingerBio nema profil.'
}
$rows | Sort-Object row_origin, name, wiki_title | Format-Table row_origin, name, wiki_title, wiki_page_id, match_reason -AutoSize | Out-Host
Write-Host 'OK: zo 700 precitanych stranok sa rozpoznalo 7 wiki interpretov. V TSV je 10 riadkov: 3 matched, 3 singerbio_only, 4 wiki_only.'
Write-Host 'OK: ABBA je rozdelena na profil 1970 a wiki clanok 1972. Analog Brothers (ID 875) zostali iba z Wikipedie.'

Write-Host '[3/4] Skuska so spravnym, nespravnym a chybajucim odkazom v HTML.'
$linkTest = 'test_wiki_join.WikiJoinTests.test_changing_removing_or_adding_source_link_cannot_steer_decision'
docker @mounts -e 'PYTHONPATH=/work/tests:/work' $lucene python -m unittest -v $linkTest
if ($LASTEXITCODE -ne 0) { throw 'Test nezavislosti od povodneho odkazu nepresiel.' }

Write-Host '[4/4] Vytvorenie noveho indexu PyLucene a vyhladavanie v nom.'
$app = @($lucene, 'python', '-m', 'singerbio', '--data-dir', '/check')
$build = docker @mounts @app lucene-index --joined /check/spark/joined
if ($LASTEXITCODE -ne 0) { throw 'PyLucene nevytvoril index.' }
$index = ConvertFrom-Json -InputObject ($build -join "`n")
if ($index.documents -ne 10 -or $index.with_wikipedia -ne 7 -or $index.matched_artists -ne 3 -or $index.wiki_only -ne 4) {
    throw 'Index ma obsahovat 10 dokumentov, 7 s wiki udajmi, vratane 4 samostatnych wiki stranok.'
}
function Find-Artist($query) {
    $json = docker @mounts @app lucene-search $query --json
    if ($LASTEXITCODE -ne 0) { throw "Zlyhal dopyt: $query" }
    foreach ($hit in (ConvertFrom-Json -InputObject ($json -join "`n"))) { $hit }
}
$rock = @(Find-Artist 'artist_id:the-alan-parsons-project AND wiki_genre:rock')
$profile = @(Find-Artist 'artist_id:abba')
$disco = @(Find-Artist 'artist_id:abba AND wiki_genre:disco')
if ($rock.Count -ne 1 -or $rock[0].wiki_page_id -ne 1307 -or $rock[0].artist_id -ne $band.artist_id -or
    $profile.Count -ne 1 -or $profile[0].artist_id -ne 'abba' -or $disco.Count -ne 0) {
    throw 'Dopyty nevratili ocakavane vysledky pre The Alan Parsons Project a ABBA.'
}
$standalone = @(Find-Artist 'row_origin:wiki_only AND wiki_page_id:875')
if ($standalone.Count -ne 1 -or $standalone[0].document_id -ne 'wiki:875' -or $standalone[0].wiki_title -ne 'Analog Brothers' -or $standalone[0].artist_id) {
    throw 'Index musi umoznit najst samotny wiki clanok Analog Brothers.'
}
Write-Host 'OK: v indexe sa daju vyhladat spojeny profil The Alan Parsons Project aj samostatny wiki clanok Analog Brothers.'
Write-Host "OVERENIE PRESLO. Tabulky: $run\spark   Report: $run\JOIN.md"
