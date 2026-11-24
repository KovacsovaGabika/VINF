# STABILNÝ VSTUP PRE KONZOLU.
# Tento tenký modul sprístupňuje main a parser z console.py.
# Používa ho python -m singerbio aj nainštalovaný príkaz singerbio.
# __all__ určuje mená určené na verejný import; samotné funkcie sú vysvetlené v console.py.

"""Stable public entry point for the English SingerBio 2b CLI."""
from .console import main, parser

__all__ = ["main", "parser"]
