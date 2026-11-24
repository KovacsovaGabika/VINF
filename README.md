# SingerBio · konzultácie 3 a 4

SingerBio spája uložené profily hudobných interpretov s článkami anglickej Wikipédie. Spark vytvorí samostatnú tabuľku pre každý zdroj, overí zhodné identity a použije plné vonkajšie spojenie. Do výsledného TSV a vyhľadávania v PyLucene sa tak dostanú aj hudobníci a skupiny objavení iba na Wikipédii.

[Scenár konzultácie](docs/SCENAR_KONZULTACIE.md) · [Ťahák na tlač](output/pdf/Tahak_na_konzultacie.pdf) · [Text k odovzdaniu](docs/Text_na_konzultacie_3_a_4.md) · [Word](docs/Text_na_konzultacie_3_a_4_full_outer.docx) · [DokuWiki verzia](docs/Text_na_konzultacie_3_a_4_DokuWiki.txt)

## Ako si sama overím výsledok

Celý výsledok Sparku je v [tabuľke joined so 183 140 riadkami](output/consult3-full-outer/joined/part-00000.tsv). Ak chceš po naklonovaní vyhľadávať nad týmito výsledkami, spusti Docker Desktop a v PowerShelli v priečinku projektu zostav index. Potom môžeš rovno vyhľadať napríklad skupinu Queen. Na tieto dva príkazy stačí obsah repozitára.

```powershell
docker run --rm -v "${PWD}:/work" -w /work coady/pylucene:10.0.0 python -m singerbio --data-dir data/full-outer lucene-index --joined output/consult3-full-outer/joined
docker run --rm -v "${PWD}:/work:ro" -w /work coady/pylucene:10.0.0 python -m singerbio --data-dir data/full-outer lucene-search 'artist_id:queen' --limit 1
```

### Ako zopakovať aj spracovanie v Sparku

Po naklonovaní projektu si v jeho koreňovom priečinku vytvor priečinok `wikipedia`. Stiahni doň [prvý archív anglickej Wikipédie z 1. októbra 2026 (2,69 GB)](https://dumps.wikimedia.org/other/mediawiki_content_current/enwiki/2026-10-01/xml/bzip2/enwiki-2026-10-01-p10p1113635.xml.bz2). Skript ho číta priamo zo súboru `wikipedia/enwiki-2026-10-01-p10p1113635.xml.bz2`.

Spusti Docker Desktop a v PowerShelli otvor priečinok projektu. Príklad počíta s priečinkom `VINF` na pracovnej ploche. Skript načíta šesť uložených HTML profilov a prvých 700 stránok archívu. Vypíše cestu k svojmu priečinku v `output/overenie`, kde nájdeš report `JOIN.md`, päť tabuliek v `spark` a index v `lucene`.

```powershell
cd "$env:USERPROFILE\Desktop\VINF"
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\over-konzultacie.ps1
```

| Čo v ukážke sledujem | Čo vyjde |
|---|---|
| Zhodné meno, typ a rok | The Alan Parsons Project má rok 1975 v oboch zdrojoch. Výsledný riadok má wiki ID 1307 a v poli `wiki_genre` aj rock. |
| Zachovanie článku bez pôvodného profilu | Analog Brothers má wiki ID 875, typ `group` a pôvod `wiki_only`. Jeho názov chýba aj v úplnom zozname mien SingerBio. |
| Rozpor v roku vzniku | SingerBio uvádza pri ABBA rok 1970, wiki článok 880 uvádza 1972. Uložia sa dva samostatné riadky. |
| Výsledné počty | Zo 6 profilov a 7 hudobných článkov vzniknú 3 páry. TSV má 10 riadkov a index 10 dokumentov. |
| Nezávislosť od zdrojového odkazu | Test mení alebo odstráni odkaz v ukážkovom HTML a overí rovnaký výber článku. |

Otvor si [ukážkové výsledné TSV](output/consult3-full-outer-demo/joined/part-00000.tsv). V PowerShelli si môžeš zobraziť len stĺpce potrebné na kontrolu:

```powershell
$riadky = Import-Csv .\output\consult3-full-outer-demo\joined\part-00000.tsv -Delimiter "`t" -Encoding UTF8
$riadky | Format-Table row_origin,name,wiki_title,formation_year,wiki_identity_year,wiki_page_id
$riadky | Group-Object row_origin | Select-Object Name,Count
```

## Ako vzniká spojenie

1. Zoznam ID v `data/extracted/artists.tsv` a metadáta určia, ktoré uložené HTML z prvého odovzdania sa spracujú. Spark overí SHA-256 a zavolá pôvodný regexový extraktor pre každý profil. [Extrakcia HTML](singerbio/extract.py)
2. Pracovníci prejdú jednotlivé komprimované archívy. V hlavnom mennom priestore Wiki vyberú články o hudobných osobách a skupinách podľa dôkazov z ich vlastného obsahu. Pri výbere môžu objaviť aj úplne nové mená. Hotové časti ukladajú do verziovanej vyrovnávacej pamäte. [Výber článkov](singerbio/wiki_candidates.py) · [MediaWiki XML](singerbio/wiki.py)
3. Pri hľadaní párov program porovná meno profilu s titulkom článku aj s variantom bez záverečnej zátvorky. Overí typ a dostupný rok narodenia alebo vzniku. Rozdielne známe roky vyradia kandidáta. Nejednoznačné zhody zostanú samostatné. URL z profilu SingerBio pri rozhodovaní nepoužíva. [Overenie identity](singerbio/identity.py)
4. Profil nesie wiki ID až po prijatí zhody. Spark robí `full_outer` podľa tohto ID proti všetkým rozpoznaným wiki interpretom. V riadku s pôvodom `wiki_only` zostávajú stĺpce SingerBio prázdne. V riadku `singerbio_only` zostávajú prázdne wiki polia. [Spark join a metriky](singerbio/spark_join.py)

`wiki_only` znamená, že sa pre článok v danom behu nepodarilo overiť partnera. Príčinou môže byť chýbajúci profil, rozdielne umelecké meno alebo rozpor pri overení. Výber wiki interpretov závisí od pokrytia anglických regexových pravidiel.

## Čo sa ukladá a ako skontrolujem počty

V dokončenom úplnom behu je **183 140 riadkov**. Tvorí ich **10 003 overených párov**, **1 322 samostatných profilov SingerBio** a **171 815 samostatných wiki článkov**. Všetkých 181 818 rozpoznaných wiki ID a všetkých 11 325 zdrojových profilov je vo výsledku zastúpených práve raz. [Metriky úplného behu](output/consult3-full-outer/metrics/part-00000.tsv)

Každá tabuľka má hlavičku, kódovanie UTF-8 a súbor `part-00000.tsv` so stĺpcami oddelenými tabulátorom. Výstup za celý dump je v `output/consult3-full-outer`. Samostatná ukážka 6 profilov je v `output/consult3-full-outer-demo`. Predchádzajúci beh s ľavým spojením je uložený v `output/consult3`.

| Tabuľka | Čo obsahuje |
|---|---|
| `joined` | Každý profil zo SingerBio a každé rozpoznané wiki ID práve raz. Overený pár zaberá jeden spoločný riadok. |
| `candidates` | Hudobné články s menom, ktoré zodpovedá niektorému vstupnému profilu, spolu s typom, rokom a dôkazom. |
| `metrics` | Počty vstupných stránok, článkov o interpretoch, pripojených rôznych wiki ID, samostatných riadkov a výstupných riadkov. |
| `match_reasons` | Počet riadkov podľa dôvodu rozhodnutia. |
| `archives` | Počet prečítaných stránok a počet rozpoznaných interpretov pre každý archív. |

```powershell
Import-Csv .\output\consult3-full-outer\metrics\part-00000.tsv -Delimiter "`t" -Encoding UTF8 | Format-List
```

Na otázku „Koľko unikátnych wiki článkov ste pripojili k profilom?“ odpovedá `unique_wiki_pages`. Všetky rozpoznané wiki ID vrátane samostatných článkov počíta `wiki_artist_pages`. `output_rows` sa musí rovnať súčtu `artists + wiki_artist_pages - matched_artists`. [Report spojenia](docs/JOIN.md)

## Výpočet nad všetkými archívmi

Vstupy sú v priečinku `wikipedia` pod koreňom VINF. Úplný beh prečíta 19 archívov s celkovou veľkosťou 46,6 GB. Spark v tomto projekte beží lokálne vo viacerých vláknach. Prepínač `-Output` umožňuje nový beh do iného priečinka. Výsledok sa zverejní po zápise všetkých tabuliek.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\wiki-spark.ps1 -Threads 8
python tools/report_join.py --run output/consult3-full-outer --out docs/JOIN.md
docker run --rm -v "${PWD}:/work" -w /work coady/pylucene:10.0.0 python -m singerbio --data-dir data/full-outer lucene-index --joined output/consult3-full-outer/joined
```

## Vyhľadávanie a hodnotenie

Tento dopyt zobrazí článok Analog Brothers z nového indexu vrátane pôvodu a wiki údajov.

```powershell
docker run --rm -v "${PWD}:/work:ro" -w /work coady/pylucene:10.0.0 python -m singerbio --data-dir data/full-outer lucene-search 'row_origin:wiki_only AND wiki_page_id:875' --limit 1 --json
```

Pri bežnom vyhľadávaní sú prístupné všetky tri druhy riadkov. Pre porovnanie s pôvodným TSV indexom sa do oboch rebríčkov vyberajú iba profily SingerBio. [Polia a dopyty](docs/LUCENE.md) · [Pôvodný a nový index](docs/POROVNANIE.md)
