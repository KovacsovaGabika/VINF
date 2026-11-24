# UNIT TESTY VLASTNÉHO INDEXU A VYHĽADÁVANIA.
# Malý dočasný korpus má ručne známe početnosti, takže sa kontroluje správnosť
# výpočtu, nielen zhoda dvoch volaní tej istej funkcie. tmp_path izoluje súbory testu.
# Overujú sa aj presné filtre, opätovné načítanie a odmietnutie poškodeného indexu.

"""Math, persistence, exact filters, and stale/corrupt-index behavior."""
import hashlib
import json
import math

import pytest

from singerbio.extract import extract_corpus, read_tsv
from singerbio.index import SearchEngine, build_index, idf, indexed_text, matches, tf, tokens


@pytest.fixture
# Fixture pripraví izolované HTML a metadáta, vykoná skutočnú extrakciu a stavbu indexu. Každý
# používajúci test pracuje s vlastným dočasným priečinkom.
def corpus(tmp_path):
    specs = [
        ("alpha", "Alpha", "Person · female · United States · born 1989", "common rare rare", "", "2003", "23", "2"),
        ("beta", "Beta", "Person · male · United States · born 1972", "common ordinary", "", "1988", "38", "8"),
        ("gamma", "Gamma", "Group · United Kingdom · formed 1970", "common ordinary ordinary", "72 Seasons", "1973", "53", "4"),
    ]
    metadata = []
    (tmp_path / "html/artists").mkdir(parents=True)
    for slug, name, profile, biography, album, debut, span, awards in specs:
        body = f'''<html><main><header><h1>{name}</h1><p>{profile}</p><dl>
        <dt>Debut</dt><dd>{debut}</dd><dt>Recording span</dt><dd>{span} years</dd>
        <dt>Awards recorded</dt><dd>{awards}</dd></dl><figure><figcaption>Latest studio album</figcaption><p>{album}</p></figure>
        <a href='/genres/EXCLUDEDGENRE'>EXCLUDEDGENRE</a></header><section id='panel-biography'>
        <section class='prose-bio'><p>{biography}</p><p>EXCLUDEDLATER</p></section></section></main></html>'''.encode()
        digest = hashlib.sha256(body).hexdigest()
        relative = f"html/artists/{digest}.html"
        (tmp_path / relative).write_bytes(body)
        metadata.append({"event": "page", "canonical_url": f"https://singers.beyouth.me/artist/{slug}", "kind": "artist",
                         "path": relative, "sha256": digest, "bytes": len(body), "status": 200, "valid": True,
                         "relevant": True, "encoding": "utf-8", "mime": "text/html"})
    (tmp_path / "crawl_metadata.jsonl").write_text("".join(json.dumps(r) + "\n" for r in metadata), encoding="utf-8")
    extract_corpus(tmp_path)
    build_index(tmp_path)
    return tmp_path


# Porovná TF a obe IDF so samostatne vypočítanými očakávaniami. Overí aj odmietnutie neplatných
# vstupov a Unicode tokenizáciu.
def test_math_against_hand_calculation():
    assert tf(1) == 1
    assert tf(3) == pytest.approx(1 + math.log(3))
    assert idf(10, 2, "classic") == pytest.approx(math.log(5))
    assert idf(10, 2, "smooth") == pytest.approx(math.log(11 / 3) + 1)
    assert idf(10, 10, "classic") == 0
    assert idf(10, 10, "smooth") == 1
    with pytest.raises(ValueError):
        idf(0, 0, "classic")


# Skontroluje konkrétne počty v postings a vocabulary. Odlišuje opakovanie výrazu v jednom dokumente
# od počtu dokumentov s výrazom.
def test_saved_postings_are_raw_tf_and_vocab_is_document_frequency(corpus):
    vocab = {r["term"]: int(r["df"]) for r in read_tsv(corpus / "index/vocabulary.tsv")}
    postings = {(r["term"], r["artist_id"]): int(r["tf"]) for r in read_tsv(corpus / "index/postings.tsv")}
    assert vocab["common"] == 3
    assert vocab["rare"] == 1
    assert postings["rare", "alpha"] == 2
    assert "excludedgenre" not in vocab and "excludedlater" not in vocab


@pytest.mark.parametrize("method", ["classic", "smooth"])
# Spustí reálne vyhľadávanie oboma metódami, presné filtre aj neznáme slová a overí rovnaké správanie
# po načítaní uloženého indexu.
def test_rank_filters_unknown_terms_and_reload(corpus, method):
    engine = SearchEngine(corpus)
    assert engine.search("rare", method=method)[0]["artist_id"] == "alpha"
    assert engine.search("notinvocabulary", method=method) == []
    assert engine.search("rare", filters={"gender": "male"}, method=method) == []
    assert [r["artist_id"] for r in engine.search(filters={"country": "USA", "birth_year": 1989, "debut_year": 2003})] == ["alpha"]
    assert [r["artist_id"] for r in engine.search(filters={"artist_type": "group", "country": "UK", "formation_year": 1970,
                                                            "recording_span": 53, "awards": 4, "latest_album": "72 seasons"})] == ["gamma"]
    assert [r["artist_id"] for r in engine.search(limit=3)] == ["alpha", "beta", "gamma"]
    assert SearchEngine(corpus).search("rare", method=method) == engine.search("rare", method=method)


# Výraz prítomný vo všetkých dokumentoch má classic IDF 0, preto taký samostatný dopyt nesmie vytvoriť
# nenulové skóre.
def test_classic_common_only_query_has_no_weight(corpus):
    assert SearchEngine(corpus).search("common", method="classic") == []
    assert len(SearchEngine(corpus).search("common", method="smooth")) == 3


# Technické identifikátory a nepovolené polia nesmú rozšíriť text, z ktorého vznikajú tokeny a TF-IDF.
def test_metadata_and_unapproved_fields_cannot_enter_index():
    assert indexed_text({"name": "Allowed", "biography": "first", "source_url": "EXCLUDED", "genres": "EXCLUDED"}) == "Allowed\nfirst"
    assert tokens("ＡBC 1989 café_name") == ["abc", "1989", "café", "name"]
    with pytest.raises(ValueError):
        matches({}, {"genres": "pop"})
    assert not matches({"artist_type": "group", "gender": "male"}, {"gender": "male"})
    assert not matches({"birth_year": ""}, {"birth_year": 0})


# Úmyselná zmena zdrojových metadát musí zneplatniť existujúcu extrakciu. Program má požiadať o nové
# explicitné spracovanie.
def test_changed_source_requires_reextraction(corpus):
    with (corpus / "crawl_metadata.jsonl").open("a", encoding="utf-8") as stream:
        stream.write("\n")
    with pytest.raises(ValueError, match="stale"):
        SearchEngine(corpus)


# Zmena uloženého indexového súboru bez zodpovedajúceho hashu musí byť odhalená ešte pri načítaní.
def test_corrupt_index_is_not_silently_used(corpus):
    with (corpus / "index/postings.tsv").open("a", encoding="utf-8") as stream:
        stream.write("tampered\n")
    with pytest.raises(ValueError, match="integrity"):
        SearchEngine(corpus)


# Pre dvojicu malých dokumentov zostaví nezávislé matematické očakávanie normalizovaného skóre.
# Overuje čitateľ aj obe normy, nielen samotné poradie.
def test_cosine_score_with_an_analytic_two_document_example():
    engine = SearchEngine.__new__(SearchEngine)
    engine.total = 2
    engine.postings = {"common": {"a": 1, "b": 1}, "rare": {"a": 1}}
    rare_weight = math.log(3 / 2) + 1
    engine.artists = {
        "a": {"artist_id": "a", "name": "A", "norm_smooth": str(math.sqrt(1 + rare_weight ** 2))},
        "b": {"artist_id": "b", "name": "B", "norm_smooth": "1"},
    }
    assert engine.search("rare")[0]["score"] == pytest.approx(rare_weight / math.sqrt(1 + rare_weight ** 2))
