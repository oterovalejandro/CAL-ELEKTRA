"""Añade las sondas de corriente y sus JIG a una biblioteca anterior a la versión 0.21, o pasa una de 0.21 a 0.22
(docs/22_sondas_de_corriente_y_jig.md).

    python tools/anadir_sondas.py <biblioteca>

Copia de la biblioteca de ejemplo las categorías «jig» y «sonda_corriente», la plantilla de setup de una sonda dentro
de su JIG (``sonda_corriente_jig``) y las plantillas de los certificados (``informes/certificado_sonda_corriente.docx``
e ``informes/certificado_jig.docx``), y añade «jig» al DUT de la plantilla de setup de 2 puertos (``camino_rf_2p_s``),
con la que se calibra el JIG. Los grupos (las sondas, por JIG de referencia y conector), los modelos, el JIG del
inventario, los setups y las plantillas de ensayo se crean luego en el programa. Copia antes cada fichero que cambia en
``<biblioteca>/copia_antes_de_0.21/``.

Con una biblioteca de 0.21 (copias en ``<biblioteca>/copia_antes_de_0.22/``): las categorías y las plantillas de los
certificados de 0.22; en los modelos y los EUT de sondas, la relación V/I con sus frecuencias de corte pasa a su
fórmula de f y se quitan los campos que salen de la hoja de datos; las plantillas de ensayo pierden el factor (siempre
V/I) y los modelos y los EUT de JIG, el campo «norma».
"""

from __future__ import annotations

import sys
from pathlib import Path

from calelektra.catalog.library import Library
from calelektra.catalog.migration import migrate_current_probes


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1])
    done = migrate_current_probes(root)
    if not done:
        print("La biblioteca ya tiene las sondas de corriente y sus JIG de 0.22: no hay nada que cambiar.")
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
