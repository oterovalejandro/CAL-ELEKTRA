"""Crea la plantilla de Word del certificado de calibración de una antena (docs/24).

    python tools/plantilla_certificado_antena.py [biblioteca]

Parte de ``informes/certificado_atenuador.docx`` de la biblioteca (portada, control de cambios, equipos,
requisitos, criterios, condiciones, comentarios, figuras numeradas y tablas en vertical con su número delante del
título y la línea de debajo), quita la tabla del desfase de grupo y escribe ``informes/certificado_antena.docx``:

* los requisitos en una frase: el factor de antena del tipo de antena por el método de la norma, en el rango;
* «Método de calibración:» en lugar de los criterios de aceptación: ``{{ metodo_texto }}`` y, por apartados
  (``parametros``), la norma y el método, la geometría (distancia, polarización, campo cercano y centros de
  fase), las antenas del laboratorio, la antena ficticia o la celda TEM y los medidores de distancia, altura y
  ángulo con su incertidumbre típica;
* la tabla del factor de antena: frecuencia, factor ({{ unidad }}), incertidumbre expandida, ganancia y VSWR;
* la tabla del presupuesto de incertidumbre: cada fuente, dónde actúa, su entrada, su coeficiente y su
  contribución a tres frecuencias (``fp.f1``…), con u_c y U al final.
"""

from __future__ import annotations

import sys
from pathlib import Path

from docx import Document

sys.path.insert(0, str(Path(__file__).resolve().parent))
from plantilla_certificado_atenuador import bottom_border, cell_texts, keep_columns, set_text  # noqa: E402
from plantilla_certificado_sonda import _rows, _table_font, _widths, _without_delay  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FACTOR_HEADERS = ["Frecuencia", "Factor de antena ({{ unidad }})", "Incertidumbre expandida (dB)", "Ganancia realizada (dBi)", "VSWR"]
FACTOR_CELLS = ["{{ r.f }}", "{{ r.af }}", "{{ r.u }}", "{{ r.g }}", "{{ r.vswr }}"]
BUDGET_HEADERS = ["Fuente de incertidumbre", "Actúa en", "Entrada", "Coef.", "u_i (dB) a {{ fp.f1 }}", "u_i (dB) a {{ fp.f2 }}", "u_i (dB) a {{ fp.f3 }}"]
BUDGET_CELLS = ["{{ r.fuente }}", "{{ r.actua }}", "{{ r.entrada }}", "{{ r.c }}", "{{ r.u1 }}", "{{ r.u2 }}", "{{ r.u3 }}"]
BUDGET_WIDTHS = [25, 13, 25, 7, 10, 10, 10]


def _method(document) -> None:
    """Requirements in one sentence and «Método de calibración» instead of the acceptance criteria."""
    for paragraph in document.paragraphs:
        text = paragraph.text
        if "{{ magnitudes }}" in text:
            set_text(
                paragraph,
                "Calibración del factor de antena de una antena {{ tipo_antena }} por el método «{{ metodo }}» de {{ norma }}, "
                "en el rango de frecuencias de {{ rango.inicio }} a {{ rango.fin }}.",
            )
        elif text.strip() == "Criterios de aceptación:":
            set_text(paragraph, "Método de calibración:")
        elif "{{ criterios_titulo }}" in text:
            set_text(paragraph, "{{ metodo_texto }}")
        elif "{%p for c in criterios %}" in text:
            set_text(paragraph, "{%p for c in parametros %}")


def _caption_title(paragraph, title: str) -> None:
    """The title of a caption after its number: only its runs change (the field SEQ of the number stays)."""
    runs = paragraph.runs
    start = next(index for index, run in enumerate(runs) if run.text.startswith("Resultado"))
    runs[start].text = title
    for run in runs[start + 1 : -1]:
        run.text = ""
    runs[-1].text = "."


def build(library: Path) -> Path:
    document = Document(str(library / "informes" / "certificado_atenuador.docx"))
    _without_delay(document)
    _method(document)
    factor, budget = document.tables[2], document.tables[3]
    keep_columns(factor, [0, 1, 2, 4, 5])
    cell_texts(factor, 0, FACTOR_HEADERS)
    _rows(factor, FACTOR_CELLS, "factor")
    _table_font(factor)
    bottom_border(factor)
    _widths(budget, BUDGET_WIDTHS)
    cell_texts(budget, 0, BUDGET_HEADERS)
    _rows(budget, BUDGET_CELLS, "presupuesto")
    _table_font(budget, 8.0)
    bottom_border(budget)
    for paragraph in document.paragraphs:
        for direction, title in (("Fwd", "Factor de antena de la antena calibrada"), ("Rev", "Presupuesto de incertidumbre del factor de antena")):
            if f"Resultado de la calibración {direction}" in paragraph.text:
                _caption_title(paragraph, title)
    target = library / "informes" / "certificado_antena.docx"
    document.save(str(target))
    return target


def main() -> int:
    library = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "biblioteca_ejemplo"
    print(f"Plantilla creada: {build(library)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
