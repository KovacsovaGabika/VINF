# Konzultácia 3 · Spojenie SingerBio s Wikipédiou

**Rozsah merania** · prvých najviac 700 stránok každého archívu.

Vo výsledku je **10 riadkov**. Spark overil spojenie pri **3 rôznych wiki článkoch**. Ďalších **4 wiki článkov** zostalo samostatne.

Spark vyberá hudobné osoby a skupiny priamo podľa obsahu wiki článkov. Do výberu sa tak dostane aj interpret s menom, ktoré úplne chýba v dodanom zozname SingerBio. Pri plnom vonkajšom spojení sa článok a profil spoja iba cez overenú dvojicu. Ak dvojica neprejde kontrolou, každý zdroj zachová svoj vlastný riadok.

| Čo sa počítalo | Výsledok |
|---|---:|
| Vstupné archívy | 1 |
| Prečítané XML elementy `<page>` | 700 |
| Vstupné profily SingerBio | 6 |
| Pripojené rôzne wiki články · `matched` | 3 |
| Samostatné profily SingerBio · `singerbio_only` | 3 |
| Samostatné wiki články · `wiki_only` | 4 |
| Všetky rozpoznané wiki články o interpretoch | 7 |
| Výsledné riadky · súčet troch skupín | 10 |

## Ako overujem, že profil a článok patria k sebe

Porovnám normalizované meno s názvom článku. Ak má titul na konci upresnenie v zátvorke, skúšam aj názov bez neho. Wiki opis, úvod alebo infobox musia podporovať správny typ interpreta. Pri osobe kontrolujem rok narodenia a pri skupine rok vzniku. Zhodný rok posilní výber, rozdielne roky vylúčia kandidáta. Pri chýbajúcom roku môžem vybrať jediného vhodného kandidáta. Viac rovnako silných kandidátov alebo spoločný nárok profilov na rovnaké ID zostane bez potvrdenej zhody. Odkaz na Wikipédiu zo SingerBio do porovnania nevstupuje.

| Dôvod rozhodnutia | Počet riadkov |
|---|---:|
| `conflict_or_insufficient` | 1 |
| `matched_name_type_year` | 3 |
| `no_accepted_profile` | 4 |
| `no_candidate` | 2 |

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
| `wiki_genre` | Umožňuje vyhľadať interpretov podľa hudobného štýlu. | 6 |
| `wiki_occupation` | Rozlišuje napríklad speváka, skladateľa a producenta. | 2 |
| `wiki_years_active` | Zachováva obdobia hudobnej činnosti. | 6 |
| `wiki_description` | Poskytuje krátky opis pri vyhľadávaní a kontrole identity. | 7 |

Každé wiki ID vo výsledku sa počíta najviac raz. Prázdne pole znamená, že podporovaný vzor hodnotu nezískal. Tabuľka `joined` obsahuje výsledné riadky, v `candidates` sú stránky s názvovým kľúčom zhodným s niektorým vstupným profilom. V `metrics` sú súhrny, v `archives` počty po archívoch a v `match_reasons` počty podľa výsledku. Wiki interpret s iným umeleckým menom môže zostať samostatným záznamom.
