# Vyhľadávanie interpretov pred pridaním PyLucene a po ňom

V novom indexe je 183 140 dokumentov z plného vonkajšieho spojenia. Tabuľka „Meranie po plnom vonkajšom spojení“ obsahuje výsledky jeho porovnania s pôvodným vyhľadávaním. Vyhľadávacia aplikácia v ňom bežne prehľadáva všetky dokumenty vrátane samostatných článkov Wikipédie. Pri hodnotení P@5 skript vyberá z oboch indexov iba profily SingerBio, ku ktorým existujú pôvodné pravidlá relevantnosti. Filter sa uplatní ešte pred výberom prvej pätice. Skóre BM25 pritom vychádza zo štatistík celého prehľadávaného indexu.

Pri dopyte `British rock band` vrátil pôvodný index medzi prvými piatimi aj Johna Steela a Tonyho Hicksa. Obaja sú hudobníci, kým dopyt hľadá skupiny. PyLucene nad tými istými zdrojovými profilmi vrátil päť skupín, ktoré splnili dohodnuté kritérium. Rozdiel sa teda prejavil už pri zmene analyzátora a skórovania.

## Ako sa meralo

Každý z 11 325 profilov SingerBio tvorí jeden dokument. Skript porovnal všetky identifikátory aj hodnoty pôvodných polí v oboch indexoch. Do každého poslal tri rovnaké voľné textové dopyty z konzultácie 2b. TSV používa kosínusovú podobnosť a hladké IDF, PyLucene 10.0.0 používa `StandardAnalyzer` a BM25. „Spoločné“ je počet rovnakých interpretov medzi prvými piatimi bez ohľadu na ich poradie.

**P@5** je podiel profilov v prvej pätici, ktoré prešli pôvodným pravidlom relevantnosti. Pravidlo vyhodnocuje uložené polia SingerBio vrátane prvého odseku biografie. Pre prvý dopyt musí ísť o ženu, ktorej biografia obsahuje slovo *pop* a slovo *singer* alebo *songwriter*. Pre druhý je podmienkou skupina zo Spojeného kráľovstva s výrazom *rock* alebo *metal*. Pri treťom musí biografia obsahovať *composer* a aspoň jeden z výrazov *classical, opera, symphony, symphonic*. V korpuse splnilo tieto podmienky postupne 494, 275 a 517 profilov.

<!-- vysledky-full-outer -->
## Meranie po plnom vonkajšom spojení

Z oboch indexov sa hodnotilo 11 325 profilov SingerBio. K 10 003 z nich Spark pripojil článok z Wikipédie. Index obsahoval aj 171 815 samostatných wiki článkov mimo hodnotenej množiny.

| Dopyt | P@5 TSV | P@5 PyLucene s wiki | Spoločné s TSV |
|---|---:|---:|---:|
| `female pop singer songwriter` | 4/5 | 0/5 | 0/5 |
| `British rock band` | 3/5 | 5/5 | 1/5 |
| `Classical composer opera symphony` | 4/5 | 4/5 | 2/5 |

| Dopyt | Prvé tri výsledky v PyLucene s wiki | Zmeny v prvej pätici po pridaní wiki polí |
|---|---|---|
| `female pop singer songwriter` | Aleyna Tilki, Julie Crochetière, Sonja Herholdt | Nové v prvej pätici (Aleyna Tilki, Julie Crochetière, Sonja Herholdt, Jil Caplan, Stephanie Quayle). |
| `British rock band` | Oysterband, Spider, Vex Red | Nové v prvej pätici (Oysterband, Vex Red, Django Django, Gilgamesh). |
| `Classical composer opera symphony` | Britta Byström, Necil Kazım Akses, Leslie Adams | Nové v prvej pätici (Necil Kazım Akses, Johan de Meij, Ferdinand Hiller). |
<!-- koniec-vysledkov-full-outer -->

<!-- vysledky-spojeneho-indexu -->
## Meranie nad pôvodným ľavým spojením

PyLucene prehľadal všetkých 11 325 profilov. K 10 081 z nich Spark pripojil článok z Wikipédie.

| Dopyt | P@5 TSV | P@5 PyLucene s wiki | Spoločné s TSV |
|---|---:|---:|---:|
| `female pop singer songwriter` | 4/5 | 0/5 | 0/5 |
| `British rock band` | 3/5 | 5/5 | 1/5 |
| `Classical composer opera symphony` | 4/5 | 4/5 | 5/5 |

| Dopyt | Prvé tri výsledky v PyLucene s wiki | Zmeny v prvej pätici po pridaní wiki polí |
|---|---|---|
| `female pop singer songwriter` | Ida Corr, Aleyna Tilki, Kilo Kish | Nové v prvej pätici (Ida Corr, Aleyna Tilki, Kilo Kish, Julia Marcell, Amanda Stott). |
| `British rock band` | Spider, Oysterband, Gilgamesh | Nové v prvej pätici (Oysterband, Gilgamesh). |
| `Classical composer opera symphony` | Britta Byström, Leslie Adams, Nico Muhly | Nové v prvej pätici (Bernard Haitink). |
<!-- koniec-vysledkov-spojeneho-indexu -->

<!-- interpretacia-porovnania -->
Pri dopyte `female pop singer songwriter` získal obohatený index 0/5 podľa pôvodného pravidla. Slovo *pop* toto pravidlo hľadá v prvom odseku pôvodnej biografie SingerBio. Napríklad Ida Corr má vo wiki žánroch *Pop; dance-pop; synth-pop; house; soul; R&B*. V pôvodnom odseku jej slovo *pop* chýba. Vyhľadávač teda využil ďalšiu informáciu, zatiaľ čo hodnotenie zostalo rovnaké.
<!-- /interpretacia-porovnania -->

## Kontrolné meranie na pôvodných poliach

| Dopyt | P@5 TSV | P@5 PyLucene | Spoločné |
|---|---:|---:|---:|
| `female pop singer songwriter` | 4/5 | 5/5 | 2/5 |
| `British rock band` | 3/5 | 5/5 | 2/5 |
| `Classical composer opera symphony` | 4/5 | 5/5 | 4/5 |

Pri prvom dopyte našli obe metódy Jill Barber aj Anu Carolinu. Do prvej pätice TSV sa dostal aj Jimmy Pop, ktorý nesplnil podmienku pohlavia. Pri druhom sa prvé pätice prekrývali v skupinách Spider a The Gun. Pri treťom sa štyria skladatelia zhodovali, ale PyLucene zaradil Williama Waltona tam, kde TSV vrátil Bernarda Haitinka.

## Aký rozdiel vidí používateľ

V kontrolnom indexe sme oba vyhľadávače požiadali aj o tieto výsledky. Tam, kde TSV nemá príslušný operátor, sme použili jeho najbližší bežný textový dopyt. Príklady ukazujú správanie operátora, preto ich nezapočítavame do P@5.

| Potreba | Pôvodné vyhľadávanie | Dopyt v PyLucene a nameraný výsledok |
|---|---|---|
| Vyžadovať oba termíny | `rock opera` pripustí aj jediný termín. Prvý bol Robert Cambert. | `rock AND opera` vyžaduje oba termíny. Prvá bola skupina The Protomen. |
| Povoliť aspoň jeden termín | `soprano contralto` vrátil ako prvých Soprano a Ronnie Gilbert. | `soprano OR contralto` zachoval na prvom mieste Soprano, na druhé zaradil Lidiu Ruslanovu. |
| Nájsť súvislú frázu v biografii | `rock band` zoradil na prvé miesto Birth Control. | `biography:"rock band"` vyžaduje oba susedné termíny v tomto poradí a poli. Prvý bol Ed King. |
| Nájsť interpreta pri preklepe v mene | `beetles` našiel Datsika a Ramones. | `name:beetles~1` našiel The Beatles. Stačila jedna náhrada písmena. |
| Obmedziť výsledky na roky narodenia 1980 až 1989 | Pri dopyte `singer` sa v prvej trojici nachádzali ročníky 1936, 1945 a 1981. TSV podporuje filter na jeden konkrétny rok. | `singer` s prepínačmi `--born-from 1980 --born-to 1989` vrátil profily s rokmi 1981, 1987 a 1984. |

## Zopakovanie

Po vytvorení nového indexu z celého korpusu môžeš porovnanie zopakovať v kontajneri podľa návodu k indexu. Príkaz porovnáva pôvodné SingerBio dáta s profilmi SingerBio v indexe plného spojenia. Výstup uloží zvlášť, aby sa dali porovnať obe merania. [Spustenie PyLucene](LUCENE.md)

```bash
python tools/compare_lucene.py --lucene-index data/full-outer/lucene --output output/reports/tsv_vs_pylucene_full_outer.json
python tools/report_comparison.py --enriched output/reports/tsv_vs_pylucene_full_outer.json
```

Nový report uvádza aj počet všetkých dokumentov v indexe (`lucene_documents`), počet wiki článkov bez prijatého profilu (`wiki_only_documents`) a rozsah hodnotenia (`evaluation_scope`). Historické výsledky sú v `output/reports/tsv_vs_pylucene_control.json` a `output/reports/tsv_vs_pylucene.json`. Pre každý dopyt obsahujú mená, identifikátory, skóre, príznak relevantnosti a poradie. Skóre TF-IDF a BM25 majú rôzne stupnice. Tabuľky preto porovnávajú presnosť a poradia. Súbor troch dopytov je malý a relevantnosť je určená automaticky.
