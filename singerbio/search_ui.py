"""Interactive terminal search over one open PyLucene index."""
import re
import sys

from .search_fields import FIELDS, query_for
from .search_view import SearchView


PAGE_SIZE = 5
FIELD_BY_NUMBER = {str(number): field for number, field in enumerate(FIELDS, 1)}


class ResultPages:
    def __init__(self, engine, query, ranges):
        self.engine = engine
        self.query = query
        self.ranges = ranges
        self.cursors = [None]
        self.hits = []
        self.next_cursor = None

    def show(self, view):
        self.hits, self.next_cursor = self.engine.search_page(
            self.query, PAGE_SIZE, ranges=self.ranges, after=self.cursors[-1])
        offset = (len(self.cursors) - 1) * PAGE_SIZE
        view.results(self.hits, has_more=self.next_cursor is not None, offset=offset)
        if self.hits:
            actions = [f"Detail: /{offset + 1} až /{offset + len(self.hits)}" if len(self.hits) > 1
                       else f"Detail: /{offset + 1}"]
            if self.next_cursor is not None:
                actions.append("/dalej")
            if offset:
                actions.append("/spat")
            view.line("  ·  ".join(actions))

    def navigate(self, command, view):
        if command == "/dalej":
            if self.next_cursor is None:
                view.line("Si na poslednej strane.")
                return
            self.cursors.append(self.next_cursor)
        elif len(self.cursors) > 1:
            self.cursors.pop()
        else:
            view.line("Si na prvej strane.")
            return
        self.show(view)

    def detail(self, rank, view):
        index = rank - 1 - (len(self.cursors) - 1) * PAGE_SIZE
        if 0 <= index < len(self.hits):
            view.detail(self.hits[index])
        else:
            view.line("Vyber číslo výsledku z aktuálnej strany.")


def _read(prompt, source, output):
    if source is sys.stdin and output is sys.stdout and source.isatty() and output.isatty():
        value = input(prompt + " › ").strip()
    else:
        line = source.readline()
        if line == "":
            raise EOFError
        value = line.strip()
    if value.casefold() == "/koniec":
        raise EOFError
    return value


def _guide(view):
    view.heading("Postup vyhľadávania")
    view.line("Každý vstup potvrď klávesom Enter. Počas hľadania si môžeš zmeniť pole cez /pole.")
    view.line("Meno interpreta: 1 → Queen")
    view.line("Voľný text: 2 → jazz piano. Po spustení môžeš napísať aj rovno jazz piano.")
    view.line("Vlastný dopyt Lucene: 11 → genre:jazz AND instruments:piano.")
    view.line("Hudobný nástroj: 3 → guitar")
    view.line("Názvy nástrojov, žánre a texty v profiloch sú prevažne v angličtine.")
    view.line("/1  Detail výsledku   ·   /dalej a /spat  Listovanie   ·   /koniec  Koniec")


def run_ui(engine, input_stream=None, output_stream=None):
    source = sys.stdin if input_stream is None else input_stream
    output = sys.stdout if output_stream is None else output_stream
    view = SearchView(output)
    if source is sys.stdin and source.isatty():
        try:
            import readline  # Enable line editing and session history in the Docker terminal.
        except ImportError:
            pass

    selected = None
    pages = None
    choosing = False
    view.home(engine.document_count, FIELDS)
    try:
        while True:
            prompt = selected[1] if selected else "Číslo poľa alebo voľný text"
            if choosing:
                prompt = "Číslo poľa"
            value = _read(prompt, source, output)
            command = value.casefold()
            if command == "/pomoc":
                if selected and selected[0] == "lucene" and not choosing:
                    view.lucene_help()
                else:
                    _guide(view)
                continue
            if command == "/pole":
                view.field_menu(FIELDS, active=selected[0] if selected else None)
                view.line("Zadaj číslo poľa. Prázdny Enter ponechá pôvodný výber.")
                choosing = True
                continue
            if (choosing or selected is None) and value in FIELD_BY_NUMBER:
                selected = FIELD_BY_NUMBER[value]
                field, label, sample = selected
                if field == "lucene":
                    view.lucene_help()
                else:
                    view.line(f"{label} · napríklad {sample}. Na zmenu poľa zadaj /pole.")
                if field == "text":
                    view.line("Vyhľadajú sa profily obsahujúce všetky zadané slová.")
                choosing = False
                pages = None
                continue
            if choosing:
                if not value or command == "/spat":
                    choosing = False
                else:
                    view.line(f"Vyber číslo poľa od 1 do {len(FIELDS)}.")
                continue
            if not value:
                continue
            if command in {"/dalej", "/spat"} or re.fullmatch(r"/[0-9]{1,9}", command):
                if not pages or not pages.hits:
                    view.line("Najprv zadaj hľadaný výraz.")
                elif command in {"/dalej", "/spat"}:
                    pages.navigate(command, view)
                else:
                    pages.detail(int(command[1:]), view)
                continue
            field = selected[0] if selected else "text"
            if value.startswith("/") and field != "lucene":
                view.line("Ovládanie zobrazíš cez /pomoc.")
                continue
            pages = None
            try:
                query, ranges = query_for(field, value)
                pages = ResultPages(engine, query, ranges)
                pages.show(view)
            except ValueError as error:
                pages = None
                if field == "lucene":
                    view.line("Neplatný dopyt Lucene. Skontroluj úvodzovky, zátvorky a operátory.")
                else:
                    view.line(str(error))
    except (EOFError, KeyboardInterrupt):
        pass
    view.line("Vyhľadávač je zatvorený.")
    return 0
