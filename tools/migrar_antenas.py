"""Pasa las antenas de una biblioteca de 0.23 o 0.23.1 a 0.23.2 (docs/24_calibracion_de_antenas.md §3).

    python tools/migrar_antenas.py <biblioteca>

Copia de la biblioteca de ejemplo la categoría «antena» (las antenas se agrupan por su tipo y el grupo no tiene
fabricante: lo tiene cada modelo), crea un grupo por cada tipo de antena de sus modelos («antenas_<tipo>»), pone cada
modelo en el grupo de su tipo (el tipo pasa al grupo), los EUT y las plantillas de ensayo de antenas en el grupo de su
modelo, y copia la plantilla del certificado de 0.23.2 (con los criterios del EUT o del modelo y sin el presupuesto de
incertidumbre). Copia antes cada fichero que cambia en ``<biblioteca>/copia_antes_de_0.23.2/``.
"""

from __future__ import annotations

import sys
from pathlib import Path

from calelektra.catalog.library import Library
from calelektra.catalog.migration import migrate_antenna_groups


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1])
    done = migrate_antenna_groups(root)
    if not done:
        print("Las antenas de la biblioteca ya son de 0.23.2: no hay nada que cambiar.")
        return 0
    print(f"Cambios ({len(done)}):")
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
