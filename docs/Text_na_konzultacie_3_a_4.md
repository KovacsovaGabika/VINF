# Spracovanie a vyhľadávanie interpretov v projekte SingerBio

## Konzultácia 3 – Spracovanie veľkých dát

Termín podľa zadania je 11. 11. 2026. Spojila som dva zdroje o hudobných interpretoch. Vo výsledku chcem zachovať každého interpreta z môjho korpusu SingerBio aj každý wiki článok, ktorý moja extrakcia rozpozná ako článok o hudobnej osobe alebo skupine. Keď viem overiť, že oba zdroje hovoria o tom istom interpretovi, ich údaje uložím do spoločného riadka.

### 1. Rozšírenie pôvodného kódu a Apache Spark

Z prvého odovzdania som použila uložené HTML stránky, zoznam profilov a funkciu `extract_artist`. Vie prečítať jeden profil. Spark rozdelí vstupy medzi pracovné úlohy a aplikuje `read_profile` na každý z nich. Funkcia overí kontrolný súčet súboru a zavolá ten istý extraktor ako v prvom odovzdaní. Výsledkom je tabuľka s menom, typom, rokom a ďalšími údajmi každého interpreta. Na mojom počítači Spark beží lokálne, pri malej skúške v režime `local[2]`. [Spark úloha](../singerbio/spark_join.py)

### 2. Dva samostatné vstupy do spojenia

Zoznam SingerBio určuje, ktoré uložené HTML patria do projektu. Anglický dump z 1. októbra 2026 mám v 19 komprimovaných archívoch XML. Na strane Wikipédie prechádzam stránky aj vtedy, keď ich názov na SingerBio vôbec nepoznám. Pri obsahovom článku skúmam, koho opisuje. Ako dôkaz používam napríklad stručný opis, úvod článku alebo štruktúrované údaje v infoboxe. Zachovám hudobnú osobu alebo skupinu, ktorej typ viem takto doložiť. Presmerovania, rozlišovacie stránky a články o skladbách do tohto zoznamu nepatria. [Výber článkov](../singerbio/wiki_candidates.py)

Príkladom je **Analog Brothers**. V prvých 700 wiki stránkach má článok s ID **875** a opisom *Experimental hip-hop band*. Názov Analog Brothers sa nenachádza ani v pôvodnom zozname 11 325 profilov SingerBio. Vo výsledku nájdem jeho článok cez `wiki_title`, pričom `artist_id` zostane prázdne.

### 3. Práca s HTML, XML a wikitextom pomocou regulárnych výrazov

Zo SingerBio HTML extrahujem meno a údaje z profilu. Komprimované wiki XML čítam po blokoch. Regulárne výrazy určia hranice elementov stránok a vyberú názov, menný priestor, ID stránky a text revízie. Vo wikitexte následne rozpoznám napríklad šablónu `{{Short description|Swedish pop group}}`. Jej hodnota hovorí, že článok opisuje popovú skupinu. Samostatne získavam polia infoboxu vrátane žánru. Rozlišujem ID stránky a ID revízie. [HTML extraktor](../singerbio/html_regex.py) · [XML a wikitext](../singerbio/wiki.py)

### 4. Overenie identity a plné vonkajšie spojenie

Normalizované meno mi poskytne kandidátov. Porovnávam úplný názov článku aj variant bez záverečného spresnenia v zátvorke. Pri každom kandidátovi vyžadujem hudobný dôkaz a správny typ. Pre osobu porovnám rok narodenia, pre skupinu rok vzniku. Rozdielne známe roky kandidáta vyradia. Zhodný rok má prednosť. Ak rok chýba, môže stačiť jediný vhodný kandidát. Rovnako silné zhody a kolízie viacerých profilov o rovnaké wiki ID zostanú bez prijatej dvojice. Odkaz na wiki z pôvodnej stránky SingerBio na rozhodnutie nepoužívam. [Pravidlá overenia](../singerbio/identity.py)

Do ľavej tabuľky pridám ID iba prijatej wiki stránky. Pravá tabuľka obsahuje všetky rozpoznané wiki články o interpretoch. Výsledné spojenie robím cez `wiki_page_id` takto:

```python
source.join(wiki.drop("match_keys"), "wiki_page_id", "full_outer")
```

`full_outer` zachová obidve strany. Výsledok z vlastnej skúšky sa dá čítať podľa stĺpca `row_origin`. [Ukážkové výsledné TSV](../output/consult3-full-outer-demo/joined/part-00000.tsv)

| Čo som našla | Pôvod riadka | Čo ukážem v TSV |
|---|---|---|
| The Alan Parsons Project | `matched` | Skupina má v oboch zdrojoch rok 1975. Jeden riadok obsahuje `artist_id`, wiki ID 1307 aj žánre. |
| Queen v prvých 700 stránkach | `singerbio_only` | Vo vzorke zostane profil Queen s prázdnym wiki ID. Rozsah ukážky je zapísaný v metrikách. |
| Analog Brothers | `wiki_only` | Wiki ID 875, typ `group`, vlastný wiki názov a opis. Polia SingerBio sú prázdne. |
| ABBA | `singerbio_only` a `wiki_only` | SingerBio uvádza 1970, wiki kandidát 1972. Dva riadky zachovajú oba zdroje aj dôvod odmietnutia na pôvodnom profile. |

`wiki_only` znamená „bez overeného partnera v tomto behu“. Pri odlišnom umeleckom mene alebo rozporných rokoch sa ten istý skutočný interpret môže objaviť v dvoch riadkoch. Výsledkom je počet záznamov podľa pravidiel projektu.

### 4a. Koľko unikátnych wiki stránok som pripojila

V opakovateľnej skúške som použila 6 profilov a prvých 700 stránok jedného archívu. Extrakcia rozpoznala **7 rôznych wiki článkov o interpretoch**. Z nich sa k profilu úspešne pripojili **3 rôzne wiki ID**, ďalšie **4** články zostali samostatne. Zo SingerBio zostali **3** samostatné profily. Výsledok má **10 riadkov**, čo sedí aj ako 6 + 7 − 3. [Metriky malej skúšky](../output/consult3-full-outer-demo/metrics/part-00000.tsv)

Na zopakovanie skúšky po naklonovaní projektu treba do priečinka `wikipedia` stiahnuť prvý archív dumpu. [Odkaz na archív a postup v README](../README.md#ako-si-sama-overím-výsledok)

Pri úplnom behu čítam `unique_wiki_pages` pre počet **pripojených** rôznych ID, `wiki_artist_pages` pre **všetky** rozpoznané wiki články a `output_rows` pre počet riadkov po spojení. Rozsah vstupu, počet stránok aj kontrolné súčty počtov sú v reporte za daný beh. [Výsledky úplného spojenia](JOIN.md)

Pri úplnom spracovaní 19 archívov som prečítala 66 273 166 stránok a rozpoznala 181 818 wiki článkov o interpretoch. Z 11 325 profilov SingerBio sa k 10 003 podarilo pripojiť rôzne wiki články. Samostatne zostalo 1 322 profilov SingerBio a 171 815 wiki článkov. V súbore je spolu 183 140 riadkov. Kontrola počtov vychádza ako 11 325 + 181 818 − 10 003 = 183 140.

### 4b. Aké wiki údaje využívam

Konkrétnym príkladom z úplného behu je aj operný spevák Dinh Gilly. Jeho meno v zozname SingerBio chýba. Výsledné TSV ho uchovalo s wiki ID 20557650, typom osoby a opisom „French opera singer“.

| Stĺpec v spojenom TSV | Čo mi umožňuje |
|---|---|
| `wiki_page_id`, `wiki_title` | Určiť konkrétny článok a zobraziť názov aj pri interpretovi iba z Wikipédie. |
| `wiki_artist_type`, `wiki_identity_year`, `wiki_music_evidence` | Vysvetliť typ, porovnaný rok a zdroj dôkazu, napríklad stručný opis a úvod. |
| `wiki_genre`, `wiki_occupation` | Vyhľadávať podľa hudobného štýlu alebo profesie. |
| `wiki_years_active`, `wiki_description` | Zobraziť obdobie činnosti a krátky opis, ak ich extraktor získal. |

## Konzultácia 4 – Lucene index

Termín podľa zadania je 25. 11. 2026.

### 1. Hotové spracovanie a vstup do indexu

Spark publikuje päť tabuliek TSV. `joined` obsahuje riadky zo všetkých troch skupín. `candidates` uchová články posudzované podľa mena niektorého profilu. `metrics`, `match_reasons` a `archives` slúžia na kontrolu počtov. Indexovač číta `joined` a vytvorí jeden dokument pre každý výsledný riadok.

V dokumente je jedno meno, jeden typ a podľa typu rok narodenia alebo rok vzniku. Pri každej z týchto hodnôt má prednosť Wikipédia a pri chýbajúcom údaji sa použije SingerBio. Nové vyhľadávateľné údaje z wiki infoboxu sú hudobné nástroje, meno otca, meno matky, partneri a rodné meno. Pôvodné hodnoty oboch zdrojov zostávajú v tabuľke `joined`.

### 2. Návrh a implementácia indexu PyLucene

V PyLucene som vytvorila lokálny index so skórovaním BM25. Pre riadok so SingerBio profilom je `document_id` rovné pôvodnému `artist_id`. Článok iba z Wikipédie dostane samostatné ID, napríklad `wiki:875`. Vďaka tomu ho môžem vyhľadať a zobraziť aj bez profilu SingerBio. [Implementácia indexu](../singerbio/lucene_index.py)

### 3. Zdôvodnenie jednotlivých polí

| Typ poľa | Príklady a využitie |
|---|---|
| `StringField` | Presné ID, pôvod riadka a typ interpreta. Dopyt `row_origin:wiki_only` vyberie samostatné wiki záznamy. |
| `TextField` | Meno a biografiu môžem prehľadávať aj ako frázu. Polia `genre`, `occupation`, `years_active` a `description` obsahujú údaje z Wikipédie. |
| `IntPoint` | Číselné roky a počty umožňujú filtrovanie rozsahom. |
| `StoredField` | Uložený záznam poskytuje údaje na výpis výsledku aj na vysvetlenie zhody. |

### 4. Použitie indexu v aplikácii

Príkaz `lucene-index` vybuduje index zo spojeného TSV. `lucene-search` spustí používateľský dopyt. V prostredí PyLucene viem vyhľadať práve článok prinášaný druhou stranou spojenia. [Návod ku CLI](LUCENE.md)

```bash
python -m singerbio --data-dir data/full-outer lucene-search 'row_origin:wiki_only AND wiki_page_id:875' --json
```

### 5. Porovnanie starého a nového indexu

Pri rovnakých voľných dopytoch porovnávam pôvodné vyhľadávanie TF-IDF a skórovanie BM25. Pôvodný index obsahuje iba profily SingerBio. Preto pri porovnaní obmedzujem výber výsledkov nového indexu na rovnakú skupinu profilov ešte pred výberom prvej päťky. Hodnota P@5 vyjadruje, koľko z prvých piatich výsledkov spĺňa pravidlo relevantnosti, delené piatimi. Pri bežnom vyhľadávaní sú prístupné aj samostatné wiki články. [Meranie a pravidlá relevantnosti](POROVNANIE.md)

V meraní indexu po plnom spojení som pre dopyt „female pop singer songwriter“ získala 4/5 v pôvodnom TSV indexe a 0/5 v PyLucene. Pre „British rock band“ vyšlo 3/5 a 5/5. Pre „Classical composer opera symphony“ vyšlo 4/5 a 4/5. Každá dvojica porovnáva rovnaký dopyt na profiloch SingerBio podľa toho istého pravidla.

### 6. Typy dopytov

| Typ | Príklad | Čo overujem |
|---|---|---|
| AND | `artist_id:the-alan-parsons-project AND genre:rock` | Jedna prijatá dvojica má pôvodné ID aj zodpovedajúci wiki žáner. |
| OR | `artist_id:abba OR wiki_page_id:880` | Viem nájsť obe samostatné podoby ABBA. |
| Phrase | `genre:"progressive rock"` | Zadané slová nasledujú po sebe. |
| Fuzzy | `name:beetles~1` | Povoľujem jednu úpravu hľadaného slova. |
| Range | `--range formation_year 1970 1979` | Vyberám skupiny s rokom vzniku v určenom intervale vrátane hraníc. |

### 7. GitHub

[Aktuálny kód SingerBio na GitHube](https://github.com/KovacsovaGabika/VINF)
