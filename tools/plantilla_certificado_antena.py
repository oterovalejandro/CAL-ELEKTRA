"""Crea la plantilla de Word del certificado de calibración de una antena (docs/24).

    python tools/plantilla_certificado_antena.py [biblioteca]

Parte de ``informes/certificado_atenuador.docx`` de la biblioteca (portada, control de cambios, equipos,
requisitos, criterios, condiciones, comentarios, figuras numeradas y tablas en vertical con su número delante del
título y la línea de debajo), quita la tabla del desfase de grupo y escribe ``informes/certificado_antena.docx``:

* los requisitos en una frase: el factor de antena del tipo de antena por el método de la norma, en el rango;
* «Método de calibración:» (una copia del bloque de los criterios): ``{{ metodo_texto }}`` y, por apartados
  (``parametros``), la norma y el método, la geometría (distancia, polarización, campo cercano y centros de
  fase), las antenas del laboratorio, la antena ficticia o la celda TEM y los medidores de distancia, altura y
  ángulo con su incertidumbre típica;
* «Criterios de aceptación:» (0.23.1): ``{{ criterios_titulo }}`` y los ``criterios`` de la especificación del
  factor de antena del fabricante (el .afcal del modelo, su tolerancia y la adicional de la plantilla de ensayo);
  sin especificación, la frase de un modelo sin ella y ningún criterio;
* la tabla del factor de antena: frecuencia, factor ({{ unidad }}), incertidumbre expandida, factor declarado,
  límites, ganancia y VSWR; sin especificación (``{%p if especificacion %}`` … ``{%p else %}`` … ``{%p endif %}``,
  un solo título y un solo número), la misma tabla sin las columnas del factor declarado y los límites;
* sin la tabla del presupuesto de incertidumbre (0.23.2: queda en el registro del ensayo, su CSV y la pestaña
  «Tabla» del programa; la del atenuador «Rev» se quita con su título);
* el resultado final: PASA / FALLA con especificación, «CALIBRADA» sin ella (lo decide el programa).
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

from docx import Document

sys.path.insert(0, str(Path(__file__).resolve().parent))
from plantilla_certificado_atenuador import bottom_border, cell_texts, set_text  # noqa: E402
from plantilla_certificado_sonda import _alternative, _rows, _table_font, _widths, _without_delay  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FACTOR_HEADERS = [
    "Frecuencia",
    "Factor de antena ({{ unidad }})",
    "Incertidumbre expandida (dB)",
    "{{ columna_especificacion }} ({{ unidad }})",
    "Límites ({{ unidad }})",
    "Ganancia realizada (dBi)",
    "VSWR",
]
FACTOR_CELLS = ["{{ r.f }}", "{{ r.af }}", "{{ r.u }}", "{{ r.esp }}", "{{ r.lim }}", "{{ r.g }}", "{{ r.vswr }}"]
FACTOR_WIDTHS = [14, 14, 14, 14, 19, 14, 11]
WITHOUT_SPECIFICATION = [0, 1, 2, 5, 6]  # frecuencia, factor, U, ganancia y VSWR
FACTOR_TITLE = "Factor de antena de la antena calibrada"


def _requirements(document) -> None:
    for paragraph in document.paragraphs:
        if "{{ magnitudes }}" in paragraph.text:
            set_text(
                paragraph,
                "Calibración del factor de antena de una antena {{ tipo_antena }} por el método «{{ metodo }}» de {{ norma }}, "
                "en el rango de frecuencias de {{ rango.inicio }} a {{ rango.fin }}.",
            )
            return


def _method_and_criteria(document) -> None:
    """A copy of the block of the criteria before it, as «Método de calibración» (its lines from ``parametros``);
    the block itself stays as «Criterios de aceptación» (``criterios_titulo`` and ``criterios``)."""
    paragraphs = document.paragraphs
    start = next(i for i, p in enumerate(paragraphs) if p.text.strip() == "Criterios de aceptación:")
    end = next(i for i, p in enumerate(paragraphs) if i > start and p.text.strip() == "Condiciones ambientales:")
    block = [paragraph._p for paragraph in paragraphs[start:end]]
    for element in block:
        block[0].addprevious(copy.deepcopy(element))
    for paragraph in document.paragraphs[start : start + len(block)]:  # the copy
        text = paragraph.text
        if text.strip() == "Criterios de aceptación:":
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


def _without_budget(document) -> None:
    """The second table of the attenuator (Rev) and its caption go: the certificate has no budget (0.23.2)."""
    caption = next(p for p in document.paragraphs if "Resultado de la calibración Rev" in p.text)
    table = document.tables[3]
    caption._p.getparent().remove(caption._p)
    table._tbl.getparent().remove(table._tbl)


def build(library: Path) -> Path:
    document = Document(str(library / "informes" / "certificado_atenuador.docx"))
    _without_delay(document)
    _without_budget(document)
    _requirements(document)
    _method_and_criteria(document)
    factor = document.tables[2]
    _widths(factor, FACTOR_WIDTHS)
    cell_texts(factor, 0, FACTOR_HEADERS)
    _rows(factor, FACTOR_CELLS, "factor")
    _table_font(factor)
    bottom_border(factor)
    caption = next(p for p in document.paragraphs if "Resultado de la calibración Fwd" in p.text)
    _caption_title(caption, FACTOR_TITLE)
    _alternative(caption, factor, "especificacion", WITHOUT_SPECIFICATION)  # without the declared factor and the limits
    target = library / "informes" / "certificado_antena.docx"
    document.save(str(target))
    return target


def main() -> int:
    library = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "biblioteca_ejemplo"
    print(f"Plantilla creada: {build(library)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
