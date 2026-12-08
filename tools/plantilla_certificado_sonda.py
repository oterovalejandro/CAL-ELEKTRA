"""Crea las plantillas de Word de los certificados de una sonda de corriente y de un JIG (docs/22).

    python tools/plantilla_certificado_sonda.py [biblioteca]

Parte de ``informes/certificado_atenuador.docx`` de la biblioteca (portada, control de cambios, equipos,
requisitos, criterios, condiciones, comentarios, figuras numeradas y tablas en vertical con su número delante
del título y la línea de debajo), que a su vez sale de las del laboratorio, y quita la tabla del desfase de
grupo. Así no lleva datos de ningún informe concreto.

* ``informes/certificado_sonda_corriente.docx``: los requisitos en una frase (``{{ requisitos }}``) y, por
  sentido, la pérdida de inserción y el factor (``{{ factor.nombre }}``: V/I o I/V) en lineal y en dB, cada uno
  con su incertidumbre y sus límites, como los informes de las sondas del laboratorio (que dan el factor solo
  en lineal). La tabla Rev solo si la plantilla de ensayo la pide (``{%p if sentido_rev %}``).
* ``informes/certificado_jig.docx``: VSWR Fwd y Rev de sus puertos y la pérdida de inserción, con sus
  límites, como el informe del JIG del laboratorio.
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

sys.path.insert(0, str(Path(__file__).resolve().parent))
from plantilla_certificado_atenuador import bottom_border, cell_texts, keep_columns, set_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PROBE_HEADERS = [
    "Frecuencia",
    "Pérdida de inserción {direction} (dB)",
    "Incertidumbre pérdida de inserción (dB)",
    "Límites pérdida de inserción (dB)",
    "{{{{ factor.nombre }}}} ({{{{ factor.unidad }}}})",
    "Incertidumbre ({{{{ factor.unidad }}}})",
    "Límites ({{{{ factor.unidad }}}})",
    "{{{{ factor.nombre }}}} ({{{{ factor.unidad_db }}}})",
    "Incertidumbre ({{{{ factor.unidad_db }}}})",
    "Límites ({{{{ factor.unidad_db }}}})",
]
PROBE_CELLS = [
    "{{ r.frecuencia }}", "{{ r.perdida }}", "{{ r.u_perdida }}", "{{ r.limite_perdida }}", "{{ r.factor }}", "{{ r.u_factor }}",
    "{{ r.limite_factor }}", "{{ r.factor_db }}", "{{ r.u_factor_db }}", "{{ r.limite_factor_db }}",
]  # fmt: skip
JIG_HEADERS = [
    "Frecuencia",
    "VSWR. Puerto {port}",
    "Incertidumbre VSWR",
    "Límite VSWR",
    "Pérdida de inserción {direction} (dB)",
    "Incertidumbre pérdida de inserción (dB)",
    "Límite pérdida de inserción (dB)",
]
JIG_CELLS = ["{{ r.frecuencia }}", "{{ r.vswr }}", "{{ r.u_vswr }}", "{{ r.limite_vswr }}", "{{ r.perdida }}", "{{ r.u_perdida }}", "{{ r.limite_perdida }}"]


def _without_delay(document) -> None:
    """Remove the characterization of the group delay of the attenuator: from ``{%p if caracterizacion_retardo %}`` to
    its ``{%p endif %}``, the caption and the table between them."""
    body = document.element.body
    begin = next(p for p in document.paragraphs if "caracterizacion_retardo" in p.text)._p
    element = begin
    while element is not None:
        following = element.getnext()
        is_end = element.tag == qn("w:p") and "{%p endif %}" in "".join(t.text or "" for t in element.iter(qn("w:t")))
        body.remove(element)
        if is_end:
            break
        element = following


def _requirements(document) -> None:
    for paragraph in document.paragraphs:
        if "{{ magnitudes }}" in paragraph.text:
            set_text(paragraph, "{{ requisitos }}")
            return


def _rows(table, cells: list[str], loop: str) -> None:
    for index, row in enumerate(table.rows[1:], start=1):
        text = "".join(cell.text for cell in row.cells)
        if "{%tr for" in text:
            cell_texts(table, index, [f"{{%tr for r in {loop} %}}"] + [""] * (len(cells) - 1))
        elif "{%tr endfor" in text:
            cell_texts(table, index, ["{%tr endfor %}"] + [""] * (len(cells) - 1))
        else:
            cell_texts(table, index, cells)


PROBE_WIDTHS = [8, 8.5, 9.5, 12, 8.5, 11, 12, 8.5, 9.5, 12.5]  # % of the width: the windows of the limits in one line


def _widths(table, weights: list[float]) -> None:
    """The columns of a table in proportion to ``weights``, filling the width of the text."""
    from plantilla_certificado_atenuador import TEXT_WIDTH

    widths = [round(TEXT_WIDTH * weight / sum(weights)) for weight in weights]
    tbl = table._tbl
    grid = tbl.find(qn("w:tblGrid"))
    for col, width in zip(grid.findall(qn("w:gridCol")), widths):
        col.set(qn("w:w"), str(width))
    for tr in tbl.findall(qn("w:tr")):
        for tc, width in zip(tr.findall(qn("w:tc")), widths):
            tc_w = tc.find(qn("w:tcPr")).find(qn("w:tcW"))
            if tc_w is not None:
                tc_w.set(qn("w:w"), str(width))


def _small(table, points: float = 7.0) -> None:
    """The text of a wide table in ``points``: ten columns in the width of the page."""
    half = str(int(points * 2))
    for tc in table._tbl.iter(qn("w:tc")):
        for run in tc.iter(qn("w:r")):
            properties = run.find(qn("w:rPr"))
            if properties is None:
                properties = run.makeelement(qn("w:rPr"), {})
                run.insert(0, properties)
            for tag in ("w:sz", "w:szCs"):
                size = properties.find(qn(tag))
                if size is None:
                    size = properties.makeelement(qn(tag), {})
                    properties.append(size)
                size.set(qn("w:val"), half)


def _conditional(document, caption: Paragraph, table, condition: str) -> None:
    """``{%p if condition %}`` before the caption of a table and ``{%p endif %}`` after the table."""
    begin, end = copy.deepcopy(caption._p), copy.deepcopy(caption._p)
    caption._p.addprevious(begin)
    table._tbl.addnext(end)
    for element, text in ((begin, f"{{%p if {condition} %}}"), (end, "{%p endif %}")):
        for simple in list(element.iter(qn("w:fldSimple"))):
            simple.getparent().remove(simple)
        set_text(Paragraph(element, caption._parent), text)


def build_probe(library: Path) -> Path:
    document = Document(str(library / "informes" / "certificado_atenuador.docx"))
    _without_delay(document)
    _requirements(document)
    for table, direction, loop in ((document.tables[2], "Fwd", "fwd"), (document.tables[3], "Rev", "rev")):
        keep_columns(table, [0, 4, 5, 6, 4, 5, 6, 4, 5, 6])
        _widths(table, PROBE_WIDTHS)
        cell_texts(table, 0, [header.format(direction=direction) for header in PROBE_HEADERS])
        _rows(table, PROBE_CELLS, loop)
        _small(table)
        bottom_border(table)
    caption = next(p for p in document.paragraphs if "Resultado de la calibración Rev" in p.text)
    _conditional(document, caption, document.tables[3], "sentido_rev")
    target = library / "informes" / "certificado_sonda_corriente.docx"
    document.save(str(target))
    return target


def build_jig(library: Path) -> Path:
    document = Document(str(library / "informes" / "certificado_atenuador.docx"))
    _without_delay(document)
    _requirements(document)
    for table, direction, port, loop in ((document.tables[2], "Fwd", 1, "fwd"), (document.tables[3], "Rev", 2, "rev")):
        cell_texts(table, 0, [header.format(direction=direction, port=port) for header in JIG_HEADERS])
        _rows(table, JIG_CELLS, loop)
        bottom_border(table)
    target = library / "informes" / "certificado_jig.docx"
    document.save(str(target))
    return target


def main() -> int:
    library = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "biblioteca_ejemplo"
    for path in (build_probe(library), build_jig(library)):
        print(f"Plantilla creada: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
