# SingerBio · Čo povedať a čo ukázať na konzultácii

> „Chcem vyhľadávať aj interpretov, ktorých nájdem len vo Wikipédii. Každý zdroj preto spracujem samostatne. Overené dvojice spojím a oba druhy samostatných záznamov si ponechám.“

Po naklonovaní projektu si najprv ulož prvý archív Wikipédie do priečinka `wikipedia`. [Odkaz na archív a postup v README](../README.md#ako-si-sama-overím-výsledok)

V PowerShelli otvor VINF. So spusteným Docker Desktopom si môžeš sama zopakovať ukážku na šiestich uložených profiloch a prvých 700 stránkach jedného archívu enwiki. Skript vypíše priečinok behu aj presnú cestu k reportu. [Ťahák na vytlačenie](../output/pdf/Tahak_na_konzultacie.pdf)

```powershell
cd "$env:USERPROFILE\Desktop\VINF"
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\over-konzultacie.ps1
```

## Konzultácia 3 · Od dvoch zdrojov k plnému spojeniu

### 1. Ako som rozšírila pôvodný kód a čo robí Spark

**Povedz.** „Mala som funkciu, ktorá pomocou regulárnych výrazov vyberie z jedného uloženého HTML meno, typ, rok a ďalšie údaje. Spark rozdelí prácu na časti a na jednotlivé profily použije tú istú funkciu. V malej ukážke beží na jednom počítači v režime `local[2]`. Môže naraz vykonávať dve úlohy.“

**Ukáž.** V `read_profile` vidíš načítanie HTML, kontrolu SHA-256 a volanie `extract_artist`. V tom istom súbore vyhľadaj `.map(read_profile)`. Každý výsledný riadok na strane SingerBio má vlastné `artist_id`. [Spark úloha](../singerbio/spark_join.py) · [HTML extraktor](../singerbio/extract.py)

### 2. Ako vyberám články aj pre mená, ktoré chýbajú v SingerBio

**Povedz.** „Na vstupe mám komprimované archívy MediaWiki XML. Každú stránku posudzujem podľa jej vlastného obsahu. Krátky opis, úvod článku, upresnenie v názve alebo podporované polia infoboxu môžu doložiť, že ide o hudobnú osobu alebo skupinu. Tak získam aj článok o skupine Analog Brothers, hoci v šiestich vstupných profiloch jej meno chýba.“

**Ukáž.** Funkcia `wiki_pages` po blokoch ohraničuje elementy `<page>`. Pre článok získame jeho názov, ID stránky a text revízie. Presmerovania a rozlišovacie stránky sa vynechajú. REGEX pre `Short description` vyberie z wiki šablóny ABBA hodnotu `Swedish pop group`. Funkcia `wiki_evidence` hľadá dôkaz, že výraz sa vzťahuje priamo na predmet článku. Ide o výber podľa podporovaných vzorov, preto počet zachytených článkov vyjadruje pokrytie tejto metódy. [Čítanie XML a wikitextu](../singerbio/wiki.py) · [Výber článkov](../singerbio/wiki_candidates.py) · [Dôkazy o identite](../singerbio/identity.py)

### 3. Kedy spojím dva záznamy a prečo používam full outer join

**Povedz.** „Názov a meno normalizujem. Pri wiki titulku s koncovou zátvorkou skúšam aj tvar bez upresnenia. Potom overím hudobný typ. Keď mám rok z oboch zdrojov, porovnám rok narodenia osoby alebo rok vzniku skupiny. Rozdiel kandidáta vylúči. Pri chýbajúcom roku môže prejsť jediný vhodný kandidát. Viac rovnocenných kandidátov alebo viac profilov uchádzajúcich sa o ten istý článok ponechám bez potvrdeného spojenia.“

**Ukáž v kóde.** V `resolve` ukáž výber typu, roku a dôvodu rozhodnutia. V Spark úlohe vyhľadaj `full_outer` a ukáž dve strany výsledného spojenia. Na jednej strane je profil s prípadným overeným wiki ID. Na druhej strane sú články o interpretoch získané nezávisle z dumpu. Spájajú sa podľa overeného wiki ID. [Pravidlá výberu](../singerbio/identity.py) · [Spark spojenie a uloženie TSV](../singerbio/spark_join.py)

**Ako vysvetlím pôvodný odkaz.** „Meno, typ a rok získam zo samotného profilu a článku. Test na rovnakej ukážke HTML zmení cieľ pôvodného wiki odkazu a úplne ho odstráni. Všetky štyri varianty vedú k rovnakému výberu.“ Overovací skript test spúšťa automaticky. [Test nezávislosti od odkazu](../tests/test_wiki_join.py)

### 4. Čo ukážem v skutočnom TSV

Po úspešnom behu otvor `spark/joined/part-00000.tsv` v priečinku, ktorý skript vypísal. Stĺpec `row_origin` prečítaj spolu s `artist_id`, `wiki_page_id` a `match_reason`.

| Príklad zo vzorky | Čo bude v TSV | Čo poviem |
|---|---|---|
| The Alan Parsons Project | `matched`, wiki ID 1307, oba roky 1975 | „Meno a typ skupiny sedia. Rok vzniku sa zhoduje, takže oba zdroje tvoria jeden riadok.“ |
| Analog Brothers | `wiki_only`, wiki ID 875, prázdne `artist_id` | „Článok sa dostal do výsledku aj vtedy, keď sa jeho názov nenachádza v mojich šiestich vstupných profiloch.“ |
| ABBA zo SingerBio | `singerbio_only`, rok 1970, prázdne wiki ID | „Článok s týmto názvom som našla, ale rozdielne roky vylúčili spojenie.“ |
| ABBA z Wikipédie | `wiki_only`, wiki ID 880, rok 1972 | „Plné spojenie ponechalo aj článok ako samostatný riadok. Oba pôvodné údaje si viem skontrolovať.“ |

V PowerShelli po úspešnej novej skúške zobrazíš jej riadky takto. `$beh` sa bude používať aj pri ukážke PyLucene.

```powershell
$beh = Get-ChildItem .\output\overenie -Directory | Sort-Object CreationTime -Descending | Select-Object -First 1
$t = Import-Csv "$($beh.FullName)\spark\joined\part-00000.tsv" -Delimiter "`t" -Encoding UTF8
$t | Sort-Object row_origin, wiki_title | Format-Table row_origin, name, wiki_title, formation_year, wiki_identity_year, wiki_page_id
```

### 5. Ako správne prečítam počty a wiki atribúty

**Odpoveď pre krátku ukážku.** „Zo 700 načítaných XML stránok som rozpoznala 7 wiki článkov o interpretoch. K profilom SingerBio som pripojila **3 rôzne články**. Zachovala som aj **4 wiki články bez prijatej zhody** a **3 samostatné profily**. Vo výsledku je **10 riadkov**. Súčet je 3 + 4 + 3.“

| Otázka | Ktorý stĺpec v `metrics` ukážem |
|---|---|
| Koľko rôznych wiki stránok ste **pripojili** k profilu? | `unique_wiki_pages` |
| Koľko wiki článkov o interpretoch je vo výsledku **celkovo**? | `wiki_artist_pages` |
| Koľko článkov zostalo samostatne? | `wiki_only_pages` |
| Koľko profilov SingerBio zostalo bez prijatej zhody? | `unmatched_artists` |
| Koľko riadkov má výsledné TSV? | `output_rows` |

**Odpoveď pre celé odovzdanie.** „V 19 archívoch Spark prečítal 66 273 166 XML stránok a rozpoznal 181 818 článkov o hudobných interpretoch. K 11 325 vstupným profilom SingerBio som pripojila **10 003 rôznych wiki článkov**. Vo výsledku mám **10 003 spojených záznamov**, **1 322 samostatných profilov SingerBio** a **171 815 samostatných wiki článkov**. Spolu je to **183 140 riadkov**.“

Pri tomto výklade ukáž `unique_wiki_pages = 10003` a `wiki_artist_pages = 181818` vedľa seba. Prvá hodnota odpovedá na otázku o overených spojeniach. Druhá zahŕňa všetky články, ktoré prešli výberom interpretov. V metrikách úplného behu má `scope` hodnotu `all_supplied_archives`. V malej skúške nájdeš `pages_per_shard = 700`. [Metriky zo všetkých 19 archívov](../output/consult3-full-outer/metrics/part-00000.tsv) · [Počty po jednotlivých archívoch](../output/consult3-full-outer/archives/part-00000.tsv)

**Ukáž obohatenie dát.** V spojenom TSV pri The Alan Parsons Project otvor `wiki_genre` a ukáž `progressive rock`. Pole `wiki_occupation` rozlišuje napríklad interpreta a skladateľa, `wiki_years_active` uchováva obdobia pôsobenia a `wiki_description` poskytuje krátky opis. `wiki_title`, `wiki_page_id` a `wiki_url` umožnia dohľadať článok. [Report spojenia](JOIN.md)

## Konzultácia 4 · Od spojených riadkov k vyhľadávaniu

### 1. Ako sa dostane interpret zo Sparku do PyLucene

**Povedz.** „PyLucene prečíta výsledné TSV a z každého riadka vytvorí dokument. Dokument profilu používa vlastné ID zo SingerBio. Wiki článok bez prijatej zhody dostane ID odvodené z čísla stránky, napríklad `wiki:875`. Vrátený záznam mi ukáže, z ktorého zdroja pochádza. Na vzorke mám 10 dokumentov, z ktorých 7 má wiki ID.“

**Ukáž.** V indexovači nájdi `build_lucene` a `document`. Prvý zostaví index, druhý rozhoduje o typoch polí. V CLI ukáž príkazy `lucene-index` a `lucene-search`. [Indexovač](../singerbio/lucene_index.py) · [CLI](../singerbio/console.py)

| Typ poľa | Príklady | Čo tým získam |
|---|---|---|
| Presné pole | `document_id`, `row_origin`, `artist_id`, `wiki_page_id` | Viem vybrať konkrétny záznam alebo iba `wiki_only`. |
| Analyzovaný text | `name`, `biography`, `birth_name`, `instruments`, `genre`, `description` | Hľadám slová a frázy v konkrétnom poli. Spoločné pole `text` slúži na voľnú otázku. |
| Číslo | `birth_year`, `formation_year`, `debut_year`, `awards` | Dokážem vyžadovať presné číselné rozpätie. |
| Uložený záznam | `record` | Po vyhľadaní môžem ukázať celý riadok a jeho pôvod. |

### 2. Živá ukážka na novom indexe zo vzorky

V PowerShelli použi `$beh` nastavený pri ukážke TSV a otvor terminál kontajnera. Priečinok `/check` tu obsahuje nový index zo skúšky.

```powershell
docker run --rm -it -v "${PWD}:/work:ro" -v "$($beh.FullName):/check:ro" -w /work coady/pylucene:10.0.0 bash
```

V tomto termináli spusti jednotlivé príkazy. Ako prvé predveď Analog Brothers, potom prípad ABBA.

```bash
python -m singerbio --data-dir /check lucene-search 'row_origin:wiki_only AND wiki_page_id:875' --json
python -m singerbio --data-dir /check lucene-search 'artist_id:abba OR wiki_page_id:880' --limit 2
python -m singerbio --data-dir /check lucene-search 'genre:"progressive rock"' --limit 2
python -m singerbio --data-dir /check lucene-search 'name:analoq~1 AND wiki_page_id:875' --limit 1
python -m singerbio --data-dir /check lucene-search 'artist_id:queen' --range formation_year 1970 1979 --limit 1
```

**Čo vysvetlím pri každom dopyte.** AND vyžaduje splnenie oboch častí. OR ukáže dva samostatné dokumenty ABBA. Fráza vyžaduje vedľa seba slová *progressive rock*. Fuzzy dovolí jednu zmenu medzi výrazmi *analoq* a *analog*. Rozsah zahŕňa aj hraničný rok vzniku skupiny Queen, 1970. Konzolu zavri príkazom `exit`. [Príkazy a schéma indexu](LUCENE.md)

### 3. Ako porovnám starý a nový index

**Povedz.** „Pôvodný TSV index používa TF-IDF a kosínusovú podobnosť. Nový používa analyzátor Lucene a skóre BM25. Oba vyhľadávače dostanú rovnaké tri textové dopyty. Pôvodné pravidlá relevantnosti vychádzajú z údajov SingerBio. Pri spoločnom porovnaní preto hodnotím pôvodné profily. Wiki-only interpreta ukážem aj samostatným dopytom v novom indexe.“

Pre vyhodnotenie dopytu `British rock band` pôvodné pravidlo vyžaduje skupinu zo Spojeného kráľovstva s výrazom *rock* alebo *metal* v biografii. **P@5** je počet relevantných položiek v prvej pätici vydelený piatimi. Porovnaj mená, poradie a výslednú P@5. Ďalšie dva dopyty sú `female pop singer songwriter` a `Classical composer opera symphony`.

Nad dokončeným indexom plného spojenia vyšlo pri dopyte `British rock band` **3/5** pre pôvodný index a **5/5** pre PyLucene. Pri `female pop singer songwriter` vyšlo **4/5 a 0/5** a pri `Classical composer opera symphony` **4/5 a 4/5**. Porovnávací skript vytlačí výsledky oboch vyhľadávačov. Pri opakovaní nasledujúceho príkazu sa JSON vytvorí dočasne v kontajneri.

```powershell
docker run --rm -v "${PWD}:/work:ro" -w /work coady/pylucene:10.0.0 python tools/compare_lucene.py --lucene-index data/full-outer/lucene --output /tmp/porovnanie.json
```

Nad úplným indexom použije príkaz aplikácie voľbu `--data-dir data/full-outer` pred `lucene-search`. Záznam s pôvodom `wiki_only` vždy posudzuj vzhľadom na zoznam profilov dodaný do príslušného behu. [Porovnanie indexov a podmienky merania](POROVNANIE.md)

### 4. Odkaz na GitHub

Na konzultácii môžem ukázať kód spojenia v Sparku, výsledné TSV a kód indexovania v PyLucene. [Repozitár projektu SingerBio](https://github.com/KovacsovaGabika/VINF)

**Keď mám iba tri minúty.** Otvorím riadok The Alan Parsons Project, potom vyhľadám oba riadky ABBA a nakoniec Analog Brothers. V metrikách ukážem rozdiel medzi tromi pripojenými a siedmimi zachovanými wiki článkami na vzorke. V PyLucene vyhľadám wiki stránku 875 podľa čísla aj pôvodu.
