"""Crea las plantillas de Word de los certificados de una sonda de corriente y de un JIG (docs/22).

    python tools/plantilla_certificado_sonda.py [biblioteca]

Parte de ``informes/certificado_atenuador.docx`` de la biblioteca (portada, control de cambios, equipos,
requisitos, criterios, condiciones, comentarios, figuras numeradas y tablas en vertical con su número delante
del título y la línea de debajo), que a su vez sale de las del laboratorio, y quita la tabla del desfase de
grupo. Así no lleva datos de ningún informe concreto.

* ``informes/certificado_sonda_corriente.docx``: los requisitos en una frase (``{{ requisitos }}``); los
  criterios como los informes de las sondas del laboratorio, con ecuaciones de Word (0.22): «El fabricante
  declara una relación V/I de:» y su fórmula (``{{r ecuacion_v_i }}``, o su valor en la frase), «, que se asocia
  con una pérdida de inserción de:» y ``{{r ecuacion_il }}``; y, por sentido, la pérdida de inserción y el factor
  V/I en lineal y en dB, cada uno con su incertidumbre y sus límites, en Arial 9 y en páginas horizontales (la
  sección de las tablas, con la cabecera ancha de la plantilla). La tabla Rev solo si la plantilla de ensayo la
  pide (``{%p if sentido_rev %}``).
* ``informes/certificado_jig.docx``: VSWR Fwd y Rev de sus puertos, con sus límites, como el informe del JIG del
  laboratorio, y la pérdida de inserción del thru con la suya solo si el modelo la declara (0.22:
  ``{%p if perdida_insercion %}`` la tabla completa ``{%p else %}`` la del VSWR ``{%p endif %}``); tablas en Arial 9.
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.table import Table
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
JIG_VSWR_COLUMNS = [0, 1, 2, 3]  # without a declared insertion loss: the VSWR only, as the certificates of the JIG of the laboratory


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


PROBE_WIDTHS = [8.5, 8, 9.5, 11, 8, 14, 12, 8.5, 9.5, 11]  # % of the width: the windows and the U ± of V/I in one line
ROW_HEIGHT = 290  # twips: 21 rows of Arial 9 (and the header) on one landscape page (369 in the tables of the cables)


def _widths(table, weights: list[float], total: int | None = None) -> None:
    """The columns of a table in proportion to ``weights``, filling the width of the text (``total``, twips)."""
    from plantilla_certificado_atenuador import TEXT_WIDTH

    widths = [round((total or TEXT_WIDTH) * weight / sum(weights)) for weight in weights]
    tbl = table._tbl
    tbl.tblPr.find(qn("w:tblW")).set(qn("w:w"), str(sum(widths)))
    grid = tbl.find(qn("w:tblGrid"))
    for col, width in zip(grid.findall(qn("w:gridCol")), widths):
        col.set(qn("w:w"), str(width))
    for tr in tbl.findall(qn("w:tr")):
        for tc, width in zip(tr.findall(qn("w:tc")), widths):
            tc_w = tc.find(qn("w:tcPr")).find(qn("w:tcW"))
            if tc_w is not None:
                tc_w.set(qn("w:w"), str(width))


def _table_font(table, points: float = 9.0, name: str = "Arial") -> None:
    """The text of a table in ``name`` ``points`` (0.22: Arial 9, as the laboratory asks)."""
    half = str(int(points * 2))
    for tc in table._tbl.iter(qn("w:tc")):
        for run in tc.iter(qn("w:r")):
            properties = run.find(qn("w:rPr"))
            if properties is None:
                properties = run.makeelement(qn("w:rPr"), {})
                run.insert(0, properties)
            fonts = properties.find(qn("w:rFonts"))
            if fonts is None:
                fonts = properties.makeelement(qn("w:rFonts"), {})
                properties.insert(0, fonts)
            for attribute in ("w:ascii", "w:hAnsi", "w:cs"):
                fonts.set(qn(attribute), name)
            for tag in ("w:sz", "w:szCs"):
                size = properties.find(qn(tag))
                if size is None:
                    size = properties.makeelement(qn(tag), {})
                    properties.append(size)
                size.set(qn("w:val"), half)


def _row_height(table, twips: int = ROW_HEIGHT) -> None:
    """The minimum height of the rows of values (not of the header) of a table."""
    for tr in table._tbl.findall(qn("w:tr")):
        properties = tr.find(qn("w:trPr"))
        height = None if properties is None else properties.find(qn("w:trHeight"))
        if height is not None and properties.find(qn("w:tblHeader")) is None:
            height.set(qn("w:val"), str(twips))


def _landscape(document) -> int:
    """The last section of the document (the tables) on landscape pages, with the wide header of the template (that
    of the landscape pages of the certificate of a coupler); returns the width of its text (twips)."""
    section = document.element.body.find(qn("w:sectPr"))
    size, margins = section.find(qn("w:pgSz")), section.find(qn("w:pgMar"))
    width, height = sorted((int(size.get(qn("w:w"))), int(size.get(qn("w:h")))), reverse=True)
    size.set(qn("w:w"), str(width))
    size.set(qn("w:h"), str(height))
    size.set(qn("w:orient"), "landscape")
    wide = next((rel.rId for rel in document.part.rels.values() if rel.reltype.endswith("/header") and rel.target_ref.endswith("header2.xml")), None)
    if wide is not None and section.find(qn("w:headerReference")) is None:
        reference = section.makeelement(qn("w:headerReference"), {qn("w:type"): "default", qn("r:id"): wide})
        section.insert(0, reference)
    return width - int(margins.get(qn("w:left"))) - int(margins.get(qn("w:right")))


def _criteria(document) -> None:
    """The criteria as the reports of the probes of the laboratory: the declared V/I and the insertion loss it gives,
    with their equations of Word (``{{r … }}``, docxtpl puts the Office Math in the paragraph), and the tolerance.
    Instead of the list «- name: lines» of the attenuator (from its ``{%p for c in criterios %}`` to its end)."""
    paragraphs = document.paragraphs
    begin = next(i for i, p in enumerate(paragraphs) if p.text.strip() == "{%p for c in criterios %}")
    end = next(i for i in range(begin + 1, len(paragraphs)) if paragraphs[i].style.name == "Normal Negrita") - 1
    model = paragraphs[begin - 1]  # «{{ criterios_titulo }}»: its style
    lines = [
        ("{%p if declaracion %}", False),
        ("El fabricante declara una relación V/I {{ declaracion }}", False),
        ("{%p if v_i_formula %}", False),
        ("{{r ecuacion_v_i }}", True),
        (", que se asocia con una pérdida de inserción de:", False),
        ("{%p endif %}", False),
        ("{{r ecuacion_il }}", True),
        ("{%p if tolerancia_criterio %}", False),
        ("{{ tolerancia_criterio }}", False),
        ("{%p endif %}", False),
        ("{%p endif %}", False),
    ]
    anchor = paragraphs[end]._p
    for text, equation in lines:
        element = copy.deepcopy(model._p)
        anchor.addnext(element)
        anchor = element
        paragraph = Paragraph(element, model._parent)
        set_text(paragraph, text)
        if equation:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for paragraph in paragraphs[begin : end + 1]:  # the list of the attenuator, out
        paragraph._p.getparent().remove(paragraph._p)


def _conditional(document, caption: Paragraph, table, condition: str) -> None:
    """``{%p if condition %}`` before the caption of a table and ``{%p endif %}`` after the table."""
    begin, end = copy.deepcopy(caption._p), copy.deepcopy(caption._p)
    caption._p.addprevious(begin)
    table._tbl.addnext(end)
    for element, text in ((begin, f"{{%p if {condition} %}}"), (end, "{%p endif %}")):
        for simple in list(element.iter(qn("w:fldSimple"))):
            simple.getparent().remove(simple)
        set_text(Paragraph(element, caption._parent), text)


def _alternative(caption: Paragraph, table, condition: str, columns: list[int]) -> None:
    """The table when ``condition``, else a copy of it with only ``columns`` (of equal width): ``{%p if condition %}``
    table ``{%p else %}`` copy ``{%p endif %}`` after its caption (one caption, one number)."""
    other = copy.deepcopy(table._tbl)
    tags = []
    for text in (f"{{%p if {condition} %}}", "{%p else %}", "{%p endif %}"):
        element = copy.deepcopy(caption._p)
        for simple in list(element.iter(qn("w:fldSimple"))):
            simple.getparent().remove(simple)
        set_text(Paragraph(element, caption._parent), text)
        tags.append(element)
    table._tbl.addprevious(tags[0])
    table._tbl.addnext(tags[1])
    tags[1].addnext(other)
    other.addnext(tags[2])
    reduced = Table(other, table._parent)
    keep_columns(reduced, columns)
    _widths(reduced, [1] * len(columns))


def build_probe(library: Path) -> Path:
    document = Document(str(library / "informes" / "certificado_atenuador.docx"))
    _without_delay(document)
    _requirements(document)
    _criteria(document)
    text_width = _landscape(document)
    for table, direction, loop in ((document.tables[2], "Fwd", "fwd"), (document.tables[3], "Rev", "rev")):
        keep_columns(table, [0, 4, 5, 6, 4, 5, 6, 4, 5, 6])
        _widths(table, PROBE_WIDTHS, text_width)
        cell_texts(table, 0, [header.format(direction=direction) for header in PROBE_HEADERS])
        _rows(table, PROBE_CELLS, loop)
        _table_font(table)
        _row_height(table)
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
        _table_font(table)
        bottom_border(table)
        caption = next(p for p in document.paragraphs if f"Resultado de la calibración {direction}" in p.text)
        _alternative(caption, table, "perdida_insercion", JIG_VSWR_COLUMNS)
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
