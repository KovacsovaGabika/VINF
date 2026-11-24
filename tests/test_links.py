# TESTY URL POLITIKY A HRANÍC NAVIGAČNÝCH SEKCIÍ.
# Krátke HTML príklady obsahujú povolené aj úmyselne nesúvisiace odkazy.
# Testy porovnávajú presný zoznam objavených URL a ich poradie.
# Parametrizované prípady preverujú normalizáciu aj odmietnutie podozrivých ciest.

from singerbio.links import ORIGIN, classify_url, discover_links, normalize_url, valid_page

import pytest


# Obalí dodané testovacie sekcie minimálnou platnou profilovou stránkou.
def artist(body="", profile_links="", lang="en"):
    return f'<html lang="{lang}"><body><main><header><div><h1>Madonna</h1>{profile_links}</div></header>{body}</main></body></html>'


# Obalí testovacie zoznamy minimálnou platnou stránkou žánru.
def genre(body="", lang="en"):
    return f'<html lang="{lang}"><body><main><div><h1>folk music artists</h1>{body}</div></main></body></html>'


# Vytvorí značku odkazu na použitie v malých HTML scenároch.
def a(path, text="Artist"):
    return f'<a href="{path}">{text}</a>'


@pytest.mark.parametrize("source,expected", [
    ("/artist/madonna", ORIGIN + "/artist/madonna"),
    ("/artist/madonna/#bio", ORIGIN + "/artist/madonna"),
    ("http://singers.beyouth.me:80/genres/folk-music#artists", ORIGIN + "/genres/folk-music"),
    ("https://SINGERS.BEYOUTH.ME:443/artist/eminem", ORIGIN + "/artist/eminem"),
    ("//singers.beyouth.me/artist/eminem", ORIGIN + "/artist/eminem"),
    ("/artist/%C3%A9dith-piaf", ORIGIN + "/artist/%C3%A9dith-piaf"),
])
# Povolené varianty URL sa musia zjednotiť na očakávanú kanonickú adresu.
def test_canonical_urls(source, expected):
    assert normalize_url(source, ORIGIN + "/artist/madonna") == expected


@pytest.mark.parametrize("source", [
    "/genres", "/genres/", "/artist", "/artists?tier=1", "/search?q=folk", "/api/artists",
    "/sitemap.xml", "/artist/madonna?q=x", "/genres/jazz?page=2", "/genres/jazz/a",
    "https://www.singers.beyouth.me/artist/madonna", "https://evil.example/artist/madonna",
    "https://user:password@singers.beyouth.me/artist/madonna", "https://singers.beyouth.me:8443/artist/madonna",
    "http://singers.beyouth.me:443/artist/madonna", "https://singers.beyouth.me:80/artist/madonna",
    "ftp://singers.beyouth.me/artist/madonna", "/artist/a%2fb", "/artist/%2e%2e", "/artist/a/../madonna",
    "../genres/jazz", "/artist/a%252fb", "/artist/a%5cb", "/artist/a\\b", "/artist//madonna",
    "/artist/a b", "/artist/madonna\n", "https://singers.beyouth.me./artist/madonna", "javascript:alert(1)",
])
# Nepovolené hosty, cesty, parametre a zakódované obchádzanie cesty musia byť odmietnuté.
def test_rejected_urls(source):
    assert normalize_url(source, ORIGIN + "/artist/madonna") is None
    assert classify_url(source) is None


# Relatívny href sa vyrieši voči základnej URL a správne sa rozlíši artist/genre.
def test_relative_anchor_resolution_and_type():
    assert normalize_url("eminem", ORIGIN + "/artist/madonna") == ORIGIN + "/artist/eminem"
    assert classify_url(ORIGIN + "/artist/madonna") == "artist"
    assert classify_url(ORIGIN + "/genres/folk-music") == "genre"
    assert normalize_url("madonna", "https://evil.example/artist/other") is None


# Z profilu sa vrátia iba dohodnuté sekcie v pôvodnom poradí HTML.
def test_artist_discovery_exact_sections_and_document_order():
    body = f'''
      <article><h2>Biography</h2>{a('/artist/biography-person')}{a('/genres/biography-genre')}</article>
      <aside>
        <div><p>Nearby in Tier 1</p><ul><li>{a('/artist/nearby')}</li></ul></div>
        <div><p>Debuted around 1980</p><p>{a('/artist/not-in-own-list')}</p>
          <ul><li>{a('/artist/celine-dion')}</li><li>{a('/artist/u2')}</li>
          <li>{a('/artist/celine-dion#bio')}</li><li>{a('/genres/debut-genre')}</li></ul>
        </div>
        <div><p>Jump to</p><ul>{a('/artist/jump-artist')}</ul></div>
      </aside>
      <section aria-labelledby="similar-artists">
        <div><h2 id="similar-artists">Similar artists</h2>{a('/artist/not-in-grid')}</div>
        <p>{a('/artist/not-in-description')}</p>
        <div class="mt-5 grid grid-cols-2">{a('/artist/george-michael')}{a('/artist/celine-dion')}
          {a('/genres/similar-genre')}{a('/artist/with-query?q=x')}{a('https://evil.example/artist/foreign')}
        </div>
        <section><h2>Other</h2><div class="grid">{a('/artist/nested-section')}</div></section>
      </section>
      <section><h2>Members</h2><div class="grid">{a('/artist/member')}</div></section>
    '''
    profile = a('/genres/folk-music') + a('/artist/header-person') + a('/genres/jazz') + a('/genres/folk-music#top') + a('/genres')
    page = artist(body, profile)
    assert discover_links(page, ORIGIN + "/artist/madonna") == [
        {"url": ORIGIN + "/genres/folk-music", "section": "profile_genres"},
        {"url": ORIGIN + "/genres/jazz", "section": "profile_genres"},
        {"url": ORIGIN + "/artist/celine-dion", "section": "debuted_around"},
        {"url": ORIGIN + "/artist/u2", "section": "debuted_around"},
        {"url": ORIGIN + "/artist/george-michael", "section": "similar_artists"},
    ]


# Debuted around musí mať správny vlastný úvodný text a zoznam, nie náhodný susedný obsah.
def test_debut_requires_own_first_paragraph_and_own_list():
    body = f'''
      <div><p>Statistics</p><p>Debuted around 1990</p><ul>{a('/artist/wrong-card')}</ul></div>
      <div><p>Debuted around 1990</p><div><ul>{a('/artist/not-own-list')}</ul></div></div>
      <div><p>Debuted around 1990</p><ul>{a('/artist/right-card')}</ul></div>
    '''
    assert discover_links(artist(body), ORIGIN + "/artist/madonna") == [
        {"url": ORIGIN + "/artist/right-card", "section": "debuted_around"}
    ]


# Žánrová stránka poskytne interpretov len z Most famous a More; štatistiky a susedné zoznamy sa
# vynechajú.
def test_genre_only_two_named_lists_excluding_stats_and_neighbours():
    body = f'''
      <nav>{a('/genres')}{a('/genres/country')}</nav>
      <section><h2>Covers from</h2><table><tr><td>{a('/artist/cover')}</td></tr></table></section>
      <section><h2>Leaders</h2><ul>{a('/artist/leader')}</ul></section>
      <h2>Most famous folk music artists</h2><p>Introduction {a('/artist/intro')}</p>
      <div class="grid grid-cols-2">{a('/artist/shakira')}{a('/artist/madonna')}{a('/genres/jazz')}</div>
      <section><h2>More folk music artists</h2>
        <div><div><p>Showing 108 artists {a('/artist/not-grid')}</p></div>
          <div class="grid">{a('/artist/dido')}{a('/artist/shakira')}{a('/artist/norah-jones')}</div>
        </div>
        <section><h2>Unexpected nested section</h2><div class="grid">{a('/artist/nested')}</div></section>
      </section>
      <section><h2>Related genres</h2><div class="grid">{a('/artist/unrelated')}{a('/genres/blues')}</div></section>
    '''
    assert discover_links(genre(body), ORIGIN + "/genres/folk-music") == [
        {"url": ORIGIN + "/artist/shakira", "section": "most_famous_artists"},
        {"url": ORIGIN + "/artist/madonna", "section": "most_famous_artists"},
        {"url": ORIGIN + "/artist/dido", "section": "more_artists"},
        {"url": ORIGIN + "/artist/norah-jones", "section": "more_artists"},
    ]


# Hranica ďalšieho nadpisu zabráni zobratiu vzdialeného nesúvisiaceho zoznamu.
def test_genre_heading_boundary_prevents_broad_fallback():
    page = genre(f'<h2>Most famous folk music artists</h2><p>No grid yet</p><h2>Other artists</h2><ul>{a("/artist/unrelated")}</ul>')
    assert discover_links(page, ORIGIN + "/genres/folk-music") == []


# Zoznam More musí patriť do svojej sekcie.
def test_more_requires_own_section():
    page = genre(f'<h2>More folk music artists</h2><div class="grid">{a("/artist/not-owned")}</div>')
    assert discover_links(page, ORIGIN + "/genres/folk-music") == []


# Nadpis zoznamu musí odkazovať na názov aktuálneho žánru.
def test_genre_list_heading_must_match_current_genre_title():
    body = f'<h2>Most famous rock music artists</h2><div class="grid">{a("/artist/rock")}</div>'
    body += f'<section><h2>More rock music artists</h2><div class="grid">{a("/artist/more-rock")}</div></section>'
    assert discover_links(genre(body), ORIGIN + "/genres/folk-music") == []


# Povolená mriežka nesmie automaticky povoliť odkazy v cudzej vnorenej sekcii.
def test_nested_sections_inside_allowed_grid_do_not_extend_scope():
    body = f'<section aria-labelledby="similar-artists"><h2 id="similar-artists">Similar artists</h2><div class="grid">{a("/artist/good")}<section><h2>Members</h2>{a("/artist/nested")}</section></div></section>'
    assert discover_links(artist(body), ORIGIN + "/artist/madonna") == [{"url": ORIGIN + "/artist/good", "section": "similar_artists"}]


# Similar artists musí mať správne atribúty sekcie aj nadpis.
def test_similar_requires_both_accessible_section_and_correct_heading():
    body = f'<section><h2 id="similar-artists">Similar artists</h2><div class="grid">{a("/artist/wrong")}</div></section>'
    body += f'<section aria-labelledby="similar-artists"><h2 id="similar-artists">Nearby artists</h2><div class="grid">{a("/artist/wrong-two")}</div></section>'
    assert discover_links(artist(body), ORIGIN + "/artist/madonna") == []


# Platný profil bez voliteľných sekcií odkazov zostáva platný, ale nič nové neobjaví.
def test_missing_sections_is_valid_with_zero_links():
    assert valid_page(artist(), ORIGIN + "/artist/madonna")
    assert discover_links(artist(), ORIGIN + "/artist/madonna") == []
    assert valid_page(genre(), ORIGIN + "/genres/folk-music")
    assert discover_links(genre(), ORIGIN + "/genres/folk-music") == []


@pytest.mark.parametrize("page,url", [
    (artist(lang="sk"), ORIGIN + "/artist/madonna"),
    (genre(lang="de"), ORIGIN + "/genres/folk-music"),
    ('<html lang="en"><body><h1>Madonna</h1></body></html>', ORIGIN + "/artist/madonna"),
    ('<html lang="en"><main><h1>Madonna</h1></main></html>', ORIGIN + "/artist/madonna"),
    ('<html lang="en"><main><header><h1>Page not found</h1></header></main></html>', ORIGIN + "/artist/madonna"),
    ('<html lang="en"><main><h1>Service unavailable</h1></main></html>', ORIGIN + "/genres/jazz"),
    (artist(), ORIGIN + "/search?q=madonna"),
])
# Chybová alebo neplatná stránka nesmie naplniť frontu odkazmi.
def test_invalid_pages_never_yield_links(page, url):
    assert not valid_page(page, url)
    assert discover_links(page, url) == []


# Podporujú sa regionálne anglické lang hodnoty a nepárové HTML značky bez narušenia stromu.
def test_english_regional_lang_and_void_elements_work():
    page = artist('<div><p>Debuted around 1990</p><ul><li><img src="photo.jpg"><br>' + a('/artist/eminem') + '</li></ul></div>', lang="en-US")
    assert valid_page(page, ORIGIN + "/artist/madonna")
    assert discover_links(page, ORIGIN + "/artist/madonna") == [{"url": ORIGIN + "/artist/eminem", "section": "debuted_around"}]
