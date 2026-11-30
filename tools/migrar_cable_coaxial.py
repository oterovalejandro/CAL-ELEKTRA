"""Lleva una biblioteca a la categoría «cable coaxial» de 0.15 (``cable`` y ``cable_medida`` pasan a ser una).

    python tools/migrar_cable_coaxial.py <biblioteca>

Copia antes cada fichero que cambia en ``<biblioteca>/copia_antes_de_0.15/``. Ver docs/19_cable_coaxial.md §8.
"""

from __future__ import annotations

import sys
from pathlib import Path

from calelektra.catalog.library import Library
from calelektra.catalog.migration import BACKUP_FOLDER, migrate_cable_categories


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1])
    done = migrate_cable_categories(root)
    if not done:
        print("La biblioteca ya usa «cable coaxial»: no hay nada que migrar.")
        return 0
    print(f"Migrada ({len(done)} cambios; los originales, en {root / BACKUP_FOLDER}):")
    for line in done:
        print(f"  {line}")
    issues = Library.load(root).load_issues
    if issues:
        print("Avisos al cargarla:")
        for issue in issues:
            print(f"  [{issue.severity.name}] {issue.message}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
