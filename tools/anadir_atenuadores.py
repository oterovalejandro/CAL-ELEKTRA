"""Añade los atenuadores a una biblioteca anterior a la versión 0.19 (docs/21_atenuadores.md).

    python tools/anadir_atenuadores.py <biblioteca>

Copia de la biblioteca de ejemplo la categoría «atenuador» y la plantilla del certificado
(informes/certificado_atenuador.docx), y añade «atenuador» a los caminos de las plantillas de setup de
2 puertos y al DUT de la de reflexión y transmisión: el hardware setup de un atenuador es el de un cable.
Los grupos (uno por conector), los modelos y las plantillas de ensayo se crean luego en el programa.
Copia antes cada fichero que cambia en ``<biblioteca>/copia_antes_de_0.19/``.
"""

from __future__ import annotations

import sys
from pathlib import Path

from calelektra.catalog.library import Library
from calelektra.catalog.migration import migrate_attenuators


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1])
    done = migrate_attenuators(root)
    if not done:
        print("La biblioteca ya tiene los atenuadores: no hay nada que añadir.")
        return 0
    print(f"Añadidos ({len(done)} cambios):")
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
