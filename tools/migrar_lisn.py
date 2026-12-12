"""Pasa las LISN de una biblioteca anterior a 0.24 (docs/25_lisn.md §8).

    python tools/migrar_lisn.py <biblioteca>

Copia de la biblioteca de ejemplo la categoría «lisn» (agrupada por norma, con la toma del EUT, el puerto receptor y
su atenuador interno y la curva de impedancia), los grupos de CISPR 16-1-2, MIL-STD-461G y ECSS-E-ST-20-07C y la
plantilla de setup de dos caminos «lisn_2p»; pone cada modelo de LISN en el grupo de la norma de su red (las redes
anteriores a 0.24 son de CISPR 16-1-2: «red_nominal» pasa a su nuevo identificador; el rango y la red de su grupo
anterior pasan al modelo), sus EUT también, y las plantillas de ensayo de LISN de un puerto pasan al algoritmo
«vna_lisn» (la impedancia de cada línea). Copia antes cada fichero que cambia en ``<biblioteca>/copia_antes_de_0.24/``.
"""

from __future__ import annotations

import sys
from pathlib import Path

from calelektra.catalog.library import Library
from calelektra.catalog.migration import migrate_lisn


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1])
    done = migrate_lisn(root)
    if not done:
        print("Las LISN de la biblioteca ya son de 0.24: no hay nada que cambiar.")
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
