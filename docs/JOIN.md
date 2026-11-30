# Konzultácia 3 · Spojenie SingerBio s Wikipédiou

**Rozsah merania** · celý obsah dodaných archívov.

Vo výsledku je **183 140 riadkov**. Spark overil spojenie pri **10 003 rôznych wiki článkoch**. Ďalších **171 815 wiki článkov** zostalo samostatne.

Spark vyberá hudobné osoby a skupiny priamo podľa obsahu wiki článkov. Do výberu sa tak dostane aj interpret s menom, ktoré úplne chýba v dodanom zozname SingerBio. Pri plnom vonkajšom spojení sa článok a profil spoja iba cez overenú dvojicu. Ak dvojica neprejde kontrolou, každý zdroj zachová svoj vlastný riadok.

| Čo sa počítalo | Výsledok |
|---|---:|
| Vstupné archívy | 19 |
| Prečítané XML elementy `<page>` | 66 273 166 |
| Vstupné profily SingerBio | 11 325 |
| Pripojené rôzne wiki články · `matched` | 10 003 |
| Samostatné profily SingerBio · `singerbio_only` | 1 322 |
| Samostatné wiki články · `wiki_only` | 171 815 |
| Všetky rozpoznané wiki články o interpretoch | 181 818 |
| Výsledné riadky · súčet troch skupín | 183 140 |

## Ako overujem, že profil a článok patria k sebe

Porovnám normalizované meno s názvom článku. Ak má titul na konci upresnenie v zátvorke, skúšam aj názov bez neho. Wiki opis, úvod alebo infobox musia podporovať správny typ interpreta. Pri osobe kontrolujem rok narodenia a pri skupine rok vzniku. Zhodný rok posilní výber, rozdielne roky vylúčia kandidáta. Pri chýbajúcom roku môžem vybrať jediného vhodného kandidáta. Viac rovnako silných kandidátov alebo spoločný nárok profilov na rovnaké ID zostane bez potvrdenej zhody. Odkaz na Wikipédiu zo SingerBio do porovnania nevstupuje.

| Dôvod rozhodnutia | Počet riadkov |
|---|---:|
| `ambiguous` | 102 |
| `conflict_or_insufficient` | 515 |
| `matched_name_type` | 1 999 |
| `matched_name_type_year` | 8 004 |
| `no_accepted_profile` | 171 815 |
| `no_candidate` | 703 |
| `shared_wiki_page` | 2 |

## Ukážka priamo z TSV

| Pôvod riadka | Meno SingerBio | Wiki titul | Wiki ID | Rok SingerBio | Rok wiki | Dôvod |
|---|---|---|---:|---:|---:|---|
| matched | The Alan Parsons Project | The Alan Parsons Project | 1307 | 1975 | 1975 | matched_name_type_year |
| singerbio_only | ABBA | — | — | 1970 | — | conflict_or_insufficient |
| wiki_only | — | ABBA | 880 | — | 1972 | no_accepted_profile |
| wiki_only | — | Analog Brothers | 875 | — | — | no_accepted_profile |

## Wiki údaje použiteľné pri vyhľadávaní

| Wiki atribút | Význam | Články s hodnotou |
|---|---|---:|
| `wiki_genre` | Umožňuje vyhľadať interpretov podľa hudobného štýlu. | 104 394 |
| `wiki_occupation` | Rozlišuje napríklad speváka, skladateľa a producenta. | 90 143 |
| `wiki_years_active` | Zachováva obdobia hudobnej činnosti. | 106 260 |
| `wiki_description` | Poskytuje krátky opis pri vyhľadávaní a kontrole identity. | 157 798 |
| `wiki_instruments` | Hudobné nástroje a spev uvedené v infoboxe. | 47 979 |
| `wiki_father_name` | Meno otca výslovne označeného v infoboxe. | 1 654 |
| `wiki_mother_name` | Meno matky výslovne označenej v infoboxe. | 1 120 |
| `wiki_partners` | Manželia, manželky a partneri s dostupnými údajmi o vzťahu. | 14 512 |
| `wiki_birth_name` | Rodné meno interpreta uvedené v infoboxe. | 54 232 |

Každé wiki ID vo výsledku sa počíta najviac raz. Prázdne pole znamená, že podporovaný vzor hodnotu nezískal. Tabuľka `joined` obsahuje výsledné riadky, v `candidates` sú stránky s názvovým kľúčom zhodným s niektorým vstupným profilom. V `metrics` sú súhrny, v `archives` počty po archívoch a v `match_reasons` počty podľa výsledku. Wiki interpret s iným umeleckým menom môže zostať samostatným záznamom.
