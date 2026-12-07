"""Lleva los acopladores direccionales de una biblioteca a la versión 0.17 (especificación por bandas de frecuencia,
tolerancias propias de cada equipo).

    python tools/migrar_acopladores.py <biblioteca>

La categoría «acoplador» de la biblioteca de ejemplo sustituye a la de la biblioteca y cada modelo de acoplador sin
grupo pasa a uno («Acopladores <fabricante>»). Copia antes cada fichero que cambia en
``<biblioteca>/copia_antes_de_0.17/``. Ver docs/20_acopladores_y_limitaciones.md §9.
"""

from __future__ import annotations

import sys
from pathlib import Path

from calelektra.catalog.library import Library
from calelektra.catalog.migration import COUPLER_BACKUP_FOLDER, migrate_coupler_category


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1])
    done = migrate_coupler_category(root)
    if not done:
        print("Los acopladores de la biblioteca ya son los de esta versión: no hay nada que migrar.")
        return 0
    print(f"Migrada ({len(done)} cambios; los originales, en {root / COUPLER_BACKUP_FOLDER}):")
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
