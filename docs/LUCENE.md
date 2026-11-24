# Vyhľadávanie interpretov cez PyLucene

PyLucene vytvorí z každého riadka plného vonkajšieho spojenia jeden dokument. Overená dvojica má v jednom dokumente profil aj wiki údaje. Samostatný profil je vyhľadateľný podľa údajov zo SingerBio. Samostatný wiki článok je vyhľadateľný podľa titulku, žánru, opisu či wiki ID. Pri dvoch rovnomenných záznamoch s rozpornými rokmi môže vyhľadávanie vrátiť dva samostatné výsledky. Ich pôvod ukáže pole `row_origin`.

## Spustenie z Windows

V PowerShelli otvor priečinok VINF a spusti kontajner s PyLucene 10.0.0. Docker Desktop musí bežať v režime Linux containers. Zdieľaný priečinok uchová vytvorený index na disku.

```powershell
cd "$env:USERPROFILE\Desktop\VINF"
docker run --rm -it -v "${PWD}:/work" -w /work coady/pylucene:10.0.0 /bin/bash
```

Po dokončení celého výpočtu Sparku zostavíš index z nového TSV a prehľadáš ho v rovnakom priečinku s dátami. Pre skúšobný beh nahraď cestu za `--joined` cestou k jeho vlastnému priečinku `spark/joined` a vyber samostatný `--data-dir`.

```bash
python -m singerbio --data-dir data/full-outer lucene-index --joined output/consult3-full-outer/joined
python -m singerbio --data-dir data/full-outer lucene-search 'row_origin:wiki_only' --limit 5 --json
```

Indexovač prijíma adresár s časťami `part-*.tsv` alebo jeden TSV súbor s hlavičkou. Vo výstupe `documents` počíta všetky dokumenty, `matched_artists` overené dvojice, `wiki_only` samostatné wiki články a `with_wikipedia` všetky dokumenty s wiki ID. Nový predvolený index nájdeš v `data/full-outer/lucene`. Po jeho úspešnom vytvorení ho príkaz `lucene-search` otvára automaticky. Dovtedy otvára existujúci index predošlého ľavého spojenia v `data/lucene`. Ten môžeš kedykoľvek zvoliť príkazom `python -m singerbio --data-dir data lucene-search` s vlastným dopytom.

## Polia jedného dokumentu

| Pole | Typ a dôvod |
|---|---|
| `document_id`, `artist_id`, `wiki_page_id` | `StringField` s presnou zhodou. Dokument s profilom používa ako `document_id` pôvodné `artist_id`. Pri samostatnom wiki článku má `document_id` tvar `wiki:880`, `artist_id` zostáva prázdne a `wiki_page_id` je číslo stránky. |
| `row_origin`, `wiki_artist_type` | `StringField`. Prvé pole rozlišuje `matched`, `singerbio_only` a `wiki_only`. Druhé umožňuje vybrať osoby alebo skupiny podľa dôkazu zo samotnej Wikipédie. |
| `artist_type`, `gender` | `StringField`. Ide o jednotlivé kategórie. Pri dopyte použi uložený zápis, napríklad `group` alebo `female`. |
| `name`, `latest_album`, `country` | `TextField` umožňuje hľadať slovo aj viacslovný názov. Názvy albumov a krajín možno vyhľadávať ako frázu. |
| `biography` | `TextField`. Prvý odsek zo SingerBio umožňuje vyhľadávať podľa profesie, štýlu alebo okolností kariéry. |
| `birth_year`, `formation_year`, `debut_year`, `recording_span`, `awards` | `IntPoint`. Rozsah porovnáva celé čísla. Chýbajúca hodnota sa do číselného poľa nezapíše. |
| `wiki_title`, `wiki_description` | `TextField`. Názov článku a jeho stručný opis rozširujú dostupné pomenovania a výrazy. |
| `wiki_genre`, `wiki_occupation`, `wiki_years_active` | `TextField`. Umožňuje obmedziť dopyt na žáner, profesiu či textový zápis obdobia činnosti z Wikipédie. Obdobie môže obsahovať viac intervalov alebo slovo „present“. |
| `text` | Spoločný `TextField` obsahuje všetky pôvodné obsahové hodnoty a päť wiki textových polí. Je predvoleným cieľom voľného dopytu. Na hľadanie frázy v konkrétnom atribúte uveď názov tohto atribútu. |
| `record` | `StoredField` uchováva celý spojený riadok. Vďaka tomu `--json` ukáže okrem výsledných wiki atribútov aj `candidate_count`, `match_reason`, zdroj dôkazu `wiki_music_evidence` a prípadný `wiki_identity_year`. Tieto údaje vysvetľujú párovanie. |

Textové polia spracúva `StandardAnalyzer`. Pri vyhľadávaní boduje Lucene štandardnou funkciou BM25, ktorá zohľadňuje vzácnosť termínu, dĺžku poľa aj počet výskytov s klesajúcim prírastkom. Číselný filter iba rozhodne, či dokument prejde. Skóre oboch indexov má rôznu mierku, preto pri porovnávaní sleduj poradie a prekryv prvých výsledkov.

## Dopyty na predvedenie

Tieto príkazy spusti v tom istom termináli kontajnera. Prepínač `--json` zobrazí aj obsah polí konkrétneho výsledku.

```bash
python -m singerbio --data-dir data/full-outer lucene-search '(rock OR metal) AND wiki_artist_type:group' --limit 5
python -m singerbio --data-dir data/full-outer lucene-search 'wiki_genre:"progressive rock"' --limit 5
python -m singerbio --data-dir data/full-outer lucene-search 'name:beatls~1' --limit 5
python -m singerbio --data-dir data/full-outer lucene-search 'singer' --born-from 1980 --born-to 1989 --limit 5
python -m singerbio --data-dir data/full-outer lucene-search 'artist_type:group' --range formation_year 1970 1979 --limit 5
python -m singerbio --data-dir data/full-outer lucene-search 'artist_id:daft-punk' --json
```

`AND` vyžaduje obe podmienky, `OR` aspoň jednu. Úvodzovky vyžadujú poradie a susednosť analyzovaných slov. `~1` povoľuje jednu editáciu, takže preklep „beatls“ môže nájsť „beatles“. Číselné hranice sú vrátane oboch koncov. Viac prepínačov `--range` v jednom dopyte sa kombinuje podmienkou AND.

Implementáciu možno overiť v tom istom kontajneri. Test pokrýva aj prerušiteľnú prestavbu indexu. Ak vstup obsahuje duplicitné ID, aplikácia odmietne zmenu a zachová predošlý potvrdený index.

```bash
python -W ignore::DeprecationWarning -m unittest discover -s tests -p 'test_lucene.py' -v
```

Použitá verzia a referenčná dokumentácia sú dostupné na stránkach [Apache PyLucene](https://lucene.apache.org/pylucene/), [Lucene 10 Query Parser](https://lucene.apache.org/core/10_0_0/queryparser/org/apache/lucene/queryparser/classic/package-summary.html) a [autora kontajnera](https://hub.docker.com/r/coady/pylucene/tags).
