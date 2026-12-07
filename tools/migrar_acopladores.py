"""Lleva los acopladores direccionales de una biblioteca a la versión 0.18 (especificación por bandas de frecuencia,
tolerancias propias de cada equipo, grupo opcional, puertos libres en las cargas del kit).

    python tools/migrar_acopladores.py <biblioteca>

La categoría «acoplador» y la plantilla de setup «acoplador_4p» de la biblioteca de ejemplo sustituyen a las de la
biblioteca; el acoplamiento nominal de los grupos y los valores de la especificación que daban las plantillas de
ensayo pasan a los modelos, y las plantillas se quedan con sus tolerancias adicionales. Copia antes cada fichero que
cambia en ``<biblioteca>/copia_antes_de_0.18/``. Ver docs/20_acopladores_y_limitaciones.md §9.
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
