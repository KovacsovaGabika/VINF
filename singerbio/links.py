# URL A NAVIGÁCIA: z HTML získava iba skutočne prítomné povolené odkazy.
# REGEX rozpozná HTML značky a atribúty, zásobník určí vnorenie sekcií.
# Profily môžu odkazovať na žánre, podobných interpretov a Debuted around.
# Žánrové stránky poskytujú zoznamy Most famous a More. Iné sekcie sa neprechádzajú.
# Neplatná alebo cudzia URL sa odmietne ešte pred sieťovou požiadavkou.

"""Strict URL policy and discovery from the agreed SingerBio HTML sections.

This module reads anchors; it does not extract music attributes or manufacture URLs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import quote, unquote, urljoin, urlsplit

from .html_regex import html_tokens


ORIGIN = "https://singers.beyouth.me"
_HOST = "singers.beyouth.me"
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


# Prevedie relatívny odkaz na jednotnú HTTPS adresu SingerBio. Povoľuje len artist/slug alebo
# genres/slug. Kontroluje host, port, prihlasovacie údaje, query, kódovanie aj zakázané segmenty
# cesty. Pri odmietnutí vráti None.
def normalize_url(url: str, base: str | None = None) -> str | None:
    """Return a canonical artist/genre URL, or reject it before any HTTP request."""
    if not isinstance(url, str) or not url or any(ord(c) <= 32 or ord(c) == 127 for c in url) or "\\" in url:
        return None
    try:
        raw = urlsplit(url)
        # Check before urljoin: joining would otherwise hide dot segments.
        # Segmenty sa overia ešte pred urljoin. Inak by zloženie relatívnej cesty mohlo skryť bodkové
        # segmenty . alebo .. a zakódované oddeľovače.
        for segment in raw.path.split("/"):
            decoded = unquote(segment, errors="strict")
            if decoded in {".", ".."} or any(c in decoded for c in "/\\%"):
                return None
        parts = urlsplit(urljoin(base or ORIGIN + "/", url))
        if parts.scheme not in {"http", "https"} or parts.hostname != _HOST:
            return None
        if parts.username is not None or parts.password is not None or parts.query:
            return None
        if parts.port not in {None, 80 if parts.scheme == "http" else 443}:
            return None
        path = parts.path.removesuffix("/")
        segments = path.split("/")
        if len(segments) != 3 or segments[0] != "" or segments[1] not in {"artist", "genres"}:
            return None
        slug = unquote(segments[2], errors="strict")
        if not slug or not all(c.isalnum() or c in "-_" for c in slug):
            return None
        # Výsledná adresa má vždy jednotný host a HTTPS. Fragment sa do nej neprenáša; rovnaká stránka
        # preto nevytvorí viac položiek len podľa #kotvy.
        return f"{ORIGIN}/{segments[1]}/{quote(slug, safe='-_')}"
    except (ValueError, UnicodeError):
        return None


# Najskôr overí URL cez normalize_url a potom rozlíši profil artist od navigačnej stránky genre.
# Neznáma adresa vráti None.
def classify_url(url: str) -> str | None:
    canonical = normalize_url(url)
    if canonical is None:
        return None
    return "artist" if urlsplit(canonical).path.startswith("/artist/") else "genre"


@dataclass(eq=False, slots=True)
# Jednoduchý uzol nášho technického HTML stromu. Pozná značku, atribúty, rodiča a deti; textové deti
# sú obyčajné reťazce.
class _Node:
    tag: str
    attrs: dict[str, str | None]
    parent: _Node | None = None
    children: list[_Node | str] = field(default_factory=list)

    # Generátor priamych detí, ktoré sú HTML uzlami. Textové reťazce preskočí, čo zjednodušuje
    # navigáciu medzi značkami.
    def nodes(self):
        for child in self.children:
            if isinstance(child, _Node):
                yield child

    # Prejde podstrom do hĺbky vrátane aktuálneho uzla. yield from postupne vracia uzly aj zo
    # vnorených detí.
    def walk(self):
        yield self
        for child in self.nodes():
            yield from child.walk()

    # Spojí textové deti aj text vnorených uzlov a zjednotí medzery. Používa sa najmä na porovnávanie
    # nadpisov sekcií.
    def text(self) -> str:
        chunks = []
        for child in self.children:
            chunks.append(child.text() if isinstance(child, _Node) else child)
        return " ".join("".join(chunks).split())


def _parse(html: str) -> _Node:
    """Reconstruct section and heading boundaries from successive REGEX tokens."""
    root = _Node("document", {})
    stack = [root]
    for token in html_tokens(html):
        if isinstance(token, str):
            stack[-1].children.append(token)
        elif token.closing:
            for index in range(len(stack) - 1, 0, -1):
                if stack[index].tag == token.name:
                    del stack[index:]
                    break
        else:
            node = _Node(token.name, token.attrs, stack[-1])
            stack[-1].children.append(node)
            if token.name not in _VOID and not token.self_closing:
                stack.append(node)
    return root


# Zistí, či odkaz patrí pod povolený rozsah. Pri ceste k rodičovi nesmie prekročiť inú sekciu section;
# tým sa nezahrnú vnorené nesúvisiace zoznamy.
def _within(node: _Node, ancestor: _Node) -> bool:
    while node is not None:
        if node is ancestor:
            return True
        if node.tag == "section":
            return False
        node = node.parent
    return False


# Od rodiča stúpa nahor k najbližšej sekcii section. Pomáha priradiť nadpis ku správnej sekcii.
def _nearest_section(node: _Node) -> _Node | None:
    node = node.parent
    while node is not None:
        if node.tag == "section":
            return node
        node = node.parent
    return None


# Za zoznam považuje ul, ol a div s triedou grid, pretože web používa aj mriežky profilových kariet.
def _is_list(node: _Node) -> bool:
    return node.tag in {"ul", "ol"} or (node.tag == "div" and "grid" in (node.attrs.get("class") or "").split())


# Nájde prvý zoznam alebo grid vo vnorenom obale. Rekurzia sa nezanorí do ďalšej section ani h2, aby
# nevzala cudziu sekciu.
def _first_list(node: _Node) -> _Node | None:
    """Find the first grid/list in a sibling wrapper, never crossing a section."""
    if _is_list(node):
        return node
    for child in node.nodes():
        if child.tag in {"section", "h2"}:
            continue
        found = _first_list(child)
        if found is not None:
            return found
    return None


# Nájde zoznam nasledujúci po nadpise medzi príslušnými súrodencami. boundary určuje hranicu pri
# vnorenom nadpise; ďalšia sekcia alebo nadpis h2 vyhľadávanie zastaví.
def _following_list(heading: _Node, boundary: _Node | None = None) -> _Node | None:
    # Similar artists uses a div containing its h2, followed by a sibling grid.
    branch = heading
    if boundary is not None:
        while branch.parent is not boundary and branch.parent is not None:
            branch = branch.parent
    parent = branch.parent
    if parent is None:
        return None
    after_heading = False
    for sibling in parent.nodes():
        if sibling is branch:
            after_heading = True
            continue
        if not after_heading:
            continue
        if sibling.tag in {"section", "h2"}:
            break
        found = _first_list(sibling)
        if found is not None:
            return found
    return None


# Overí anglický HTML dokument, main a vhodný h1. Pri profile musí byť nadpis v header; pri žánri sa
# očakáva názov končiaci na artists. Známe chybové titulky sa odmietnu.
def _valid_tree(root: _Node, url: str) -> bool:
    kind = classify_url(url)
    if kind is None:
        return False
    html_nodes = [n for n in root.nodes() if n.tag == "html"]
    if not html_nodes or (html_nodes[0].attrs.get("lang") or "").lower().split("-")[0] != "en":
        return False
    mains = [n for n in html_nodes[0].walk() if n.tag == "main"]
    for main in mains:
        headings = [n for n in main.walk() if n.tag == "h1" and n.text()]
        for heading in headings:
            if heading.text().casefold() in {"not found", "page not found", "404", "access denied", "service unavailable"}:
                continue
            if kind == "genre":
                if heading.text().casefold().endswith(" artists"):
                    return True
            else:
                ancestor = heading.parent
                while ancestor is not None and ancestor is not main:
                    if ancestor.tag == "header":
                        return True
                    ancestor = ancestor.parent
    return False


# Jednoduchý verejný obal: rozparsuje HTML a vráti výsledok technickej kontroly štruktúry. Chýbajúca
# voliteľná sekcia odkazov neznamená neplatný profil.
def valid_page(html: str, url: str) -> bool:
    """Accept an English profile/genre page, including one with missing link sections."""
    return _valid_tree(_parse(html), url)


# Vráti zoznam slovníkov url/section v poradí nájdenia v dokumente. Najskôr určí povolené oblasti,
# potom z nich prijme iba odkazy správneho typu bez duplicít.
def discover_links(html: str, url: str) -> list[dict[str, str]]:
    """Return unique permitted anchors in document order, with their actual section."""
    canonical = normalize_url(url)
    if canonical is None:
        return []
    root = _parse(html)
    if not _valid_tree(root, canonical):
        return []
    kind = classify_url(canonical)
    # Každý rozsah je trojica: uzol HTML oblasti, povolený typ cieľa a pomenovanie sekcie do metadát.
    scopes: list[tuple[_Node, str, str]] = []
    for main in (n for n in root.walk() if n.tag == "main"):
        # Z profilov berieme žánre hlavičky a ďalších interpretov len z dohodnutých sekcií.
        if kind == "artist":
            for node in main.walk():
                if node.tag == "header" and any(n.tag == "h1" for n in node.walk()):
                    scopes.append((node, "genre", "profile_genres"))
                elif node.tag == "div":
                    children = list(node.nodes())
                    if children and children[0].tag == "p" and children[0].text().casefold().startswith("debuted around "):
                        scopes.extend((child, "artist", "debuted_around") for child in children if child.tag == "ul")
                elif node.tag == "section" and "similar-artists" in (node.attrs.get("aria-labelledby") or "").split():
                    for heading in node.walk():
                        if heading.tag == "h2" and _nearest_section(heading) is node and heading.attrs.get("id") == "similar-artists" and heading.text().casefold() == "similar artists":
                            grid = _following_list(heading, node)
                            if grid is not None:
                                scopes.append((grid, "artist", "similar_artists"))
        else:
            # Na žánrovej stránke sa hľadajú iba nadpisy Most famous a More zodpovedajúce aktuálnemu
            # názvu žánru.
            genre_title = next((n.text().casefold() for n in main.walk() if n.tag == "h1"), "")
            for heading in (n for n in main.walk() if n.tag == "h2"):
                text = heading.text().casefold()
                if text == "most famous " + genre_title:
                    grid = _following_list(heading)
                    if grid is not None:
                        scopes.append((grid, "artist", "most_famous_artists"))
                elif text == "more " + genre_title:
                    section = _nearest_section(heading)
                    if section is not None:
                        grid = _following_list(heading, section)
                        if grid is not None:
                            scopes.append((grid, "artist", "more_artists"))
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    # Samotné URL sa získavajú z atribútu href skutočných značiek a. Program ich nekonštruuje
    # odhadovaním názvov interpretov.
    for anchor in (n for n in root.walk() if n.tag == "a"):
        target = normalize_url(anchor.attrs.get("href") or "", canonical)
        if target is None or target in seen:
            continue
        target_kind = classify_url(target)
        for scope, allowed_kind, section in scopes:
            # Nestačí správny host a typ URL: odkaz musí ležať aj v konkrétnej povolenej oblasti HTML.
            if target_kind == allowed_kind and _within(anchor, scope):
                # K odkazu sa vráti aj pôvodná sekcia. Crawler podľa toho vie vysvetliť, odkiaľ bola
                # každá URL objavená.
                found.append({"url": target, "section": section})
                seen.add(target)
                break
    return found
