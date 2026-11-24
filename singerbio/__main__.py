# ŠTART python -m singerbio.
# Importuje verejný vstup main a jeho výsledok odovzdá operačnému systému
# ako návratový kód. SystemExit neznamená chybu, ak main vráti 0.

from .cli import main

raise SystemExit(main())
