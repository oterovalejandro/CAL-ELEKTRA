"""Crea la plantilla de Word del certificado de calibración de una LISN (docs/25).

    python tools/plantilla_certificado_lisn.py [biblioteca]

Parte de ``informes/certificado_antena.docx`` de la biblioteca (portada, control de cambios, equipos, requisitos,
«Método de calibración», «Criterios de aceptación», condiciones, comentarios, figuras numeradas y tablas en vertical
con su número delante del título y la línea de debajo) y escribe ``informes/certificado_lisn.docx``:

* los requisitos en una frase: la LISN de su norma y su red, línea a línea respecto a tierra, con las magnitudes
  medidas (``{{ magnitudes_lisn }}``) en el rango;
* «Método de calibración:» ``{{ metodo_texto }}`` (impedancia, factor de división con su compensación o calculado,
  aislamiento con su referencia) y sus apartados (``parametros``: norma y red, medidas, puerto receptor, accesorios);
* «Criterios de aceptación:» ``{{ criterios_titulo }}`` y los ``criterios`` (impedancia nominal, tolerancia,
  aislamiento, factor de división), o la frase de una LISN sin tolerancias;
* una tabla por línea (y estado del borne de red) con la impedancia: frecuencia, |Z| con su incertidumbre y sus
  límites, la fase con la suya y sus límites (``{%p for t in tablas_impedancia %}``);
* si se midieron, una tabla por línea con el factor de división de tensión (su incertidumbre y el nominal de la red)
  y el aislamiento (su incertidumbre y FD + A) (``{%p for t in tablas_division %}``);
* el número de cada tabla sale del contexto (``{{ t.numero }}``): depende de las líneas de la LISN;
* el resultado final: PASA / FALLA con tolerancias, «CALIBRADA» sin ellas (lo decide el programa).
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

sys.path.insert(0, str(Path(__file__).resolve().parent))
from plantilla_certificado_atenuador import bottom_border, cell_texts, keep_columns, set_text  # noqa: E402
from plantilla_certificado_sonda import _alternative, _rows, _table_font, _widths  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
IMPEDANCE_HEADERS = ["Frecuencia", "|Z| (Ω)", "Incertidumbre |Z| (Ω)", "Límites |Z| (Ω)", "Fase (°)", "Incertidumbre fase (°)", "Límites fase (°)"]
IMPEDANCE_CELLS = ["{{ r.f }}", "{{ r.z }}", "{{ r.uz }}", "{{ r.limz }}", "{{ r.fase }}", "{{ r.ufase }}", "{{ r.limfase }}"]
IMPEDANCE_WIDTHS = [14, 12, 14, 18, 11, 13, 18]
DIVISION_HEADERS = [
    "Frecuencia",
    "Factor de división (dB)",
    "Incertidumbre (dB)",
    "Nominal de la red (dB)",
    "Aislamiento (dB)",
    "Incertidumbre (dB)",
    "FD + A (dB)",
]
DIVISION_CELLS = ["{{ r.f }}", "{{ r.fdt }}", "{{ r.ufdt }}", "{{ r.fdtnom }}", "{{ r.aisl }}", "{{ r.uaisl }}", "{{ r.limaisl }}"]
DIVISION_WIDTHS = [14, 15, 14, 15, 14, 14, 14]
DIVISION_ONLY = [0, 1, 2, 3]  # frecuencia, factor de división, U y el nominal de la red


def _requirements(document) -> None:
    for paragraph in document.paragraphs:
        if "{{ tipo_antena }}" in paragraph.text:
            set_text(
                paragraph,
                "Calibración de la LISN ({{ norma }}, {{ red }}) línea a línea respecto a tierra ({{ lineas }}): "
                "{{ magnitudes_lisn }}, en el rango de frecuencias de {{ rango.inicio }} a {{ rango.fin }}.",
            )
            return


def _paragraph(model, text: str):
    element = copy.deepcopy(model._p)
    for simple in list(element.iter(qn("w:fldSimple"))):
        simple.getparent().remove(simple)
    paragraph = Paragraph(element, model._parent)
    set_text(paragraph, text)
    return element


def _caption(model, loop: str):
    """«Tabla {{ t.numero }}. {{ t.titulo }}.»: the number of the context, not a field (it depends on the lines)."""
    element = copy.deepcopy(model._p)
    for simple in list(element.iter(qn("w:fldSimple"))):  # the field SEQ goes: its number is a text of the context
        run = simple.makeelement(qn("w:r"), {})
        text = run.makeelement(qn("w:t"), {})
        text.text = "{{ t.numero }}"
        run.append(text)
        simple.addprevious(run)
        simple.getparent().remove(simple)
    paragraph = Paragraph(element, model._parent)
    runs = paragraph.runs
    start = next(index for index, run in enumerate(runs) if run.text.startswith("Factor"))
    runs[start].text = "{{ t.titulo }}"
    for run in runs[start + 1 : -1]:
        run.text = ""
    runs[-1].text = "."
    return element


def build(library: Path) -> Path:
    document = Document(str(library / "informes" / "certificado_antena.docx"))
    _requirements(document)
    body = document.element.body
    caption = next(p for p in document.paragraphs if "Factor de antena de la antena calibrada" in p.text)
    if_p = next(p for p in document.paragraphs if p.text.strip() == "{%p if especificacion %}")
    else_p = next(p for p in document.paragraphs if p.text.strip() == "{%p else %}")
    endif_p = next(p for p in document.paragraphs if p.text.strip() == "{%p endif %}" and p._p.getprevious() is not None and p._p.getprevious().tag == qn("w:tbl"))
    impedance, other = document.tables[2], document.tables[3]
    # the impedance of each line: 7 columns as the table of the factor of the antenna
    _widths(impedance, IMPEDANCE_WIDTHS)
    cell_texts(impedance, 0, IMPEDANCE_HEADERS)
    _rows(impedance, IMPEDANCE_CELLS, "t.filas")
    _table_font(impedance)
    bottom_border(impedance)
    # the division factor and the isolation of each line: a copy of it
    division_tbl = copy.deepcopy(impedance._tbl)
    division = Table(division_tbl, impedance._parent)
    keep_columns(division, list(range(7)))
    _widths(division, DIVISION_WIDTHS)
    cell_texts(division, 0, DIVISION_HEADERS)
    _rows(division, DIVISION_CELLS, "t.filas")
    _table_font(division)
    bottom_border(division)
    # {%p for t in tablas_impedancia %} caption table {%p endfor %} {%p for t in tablas_division %} caption table {%p endfor %}
    anchor = caption._p
    division_caption = _caption(caption, "tablas_division")
    sequence = [
        _paragraph(caption, "{%p for t in tablas_impedancia %}"),
        _caption(caption, "tablas_impedancia"),
        impedance._tbl,
        _paragraph(caption, "{%p endfor %}"),
        _paragraph(caption, "{%p for t in tablas_division %}"),
        division_caption,
        division_tbl,
        _paragraph(caption, "{%p endfor %}"),
    ]
    for element in sequence:
        if element.getparent() is not None:
            element.getparent().remove(element)
        anchor.addprevious(element)
    # without the isolation (MIL-STD-461G, ECSS): the factor of division alone, without its columns
    _alternative(Paragraph(division_caption, caption._parent), division, "t.aislamiento", DIVISION_ONLY)
    for paragraph in (caption, if_p, else_p, endif_p):
        paragraph._p.getparent().remove(paragraph._p)
    other._tbl.getparent().remove(other._tbl)
    assert body.find(qn("w:sectPr")) is not None
    target = library / "informes" / "certificado_lisn.docx"
    document.save(str(target))
    return target


def main() -> int:
    library = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "biblioteca_ejemplo"
    print(build(library))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
