"""Crea la plantilla de Word del certificado de un atenuador a partir de las del laboratorio (docs/21).

    python tools/plantilla_certificado_atenuador.py [biblioteca]

Toma ``informes/certificado_acoplador.docx`` de la biblioteca (portada, control de cambios, equipos,
requisitos, criterios por bandas, condiciones, comentarios y figuras numeradas) y le pone las tablas Fwd y
Rev de ``informes/certificado_cable.docx`` con la atenuación en lugar de la pérdida de inserción y sin el
desfase de grupo, que va en una tabla aparte solo si la plantilla de ensayo pide su caracterización
(``{%p if caracterizacion_retardo %}``). Las tablas van en vertical (0.20), con su número delante del título
y con la línea de debajo de la última fila. Escribe ``informes/certificado_atenuador.docx`` (por defecto en la
biblioteca de ejemplo).
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).resolve().parents[1]
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TEXT_WIDTH = 10466  # twips: A4 vertical (11906) with the margins of the tables (720 + 720)
HEADERS = [
    "Frecuencia",
    "VSWR. Puerto {port}",
    "Incertidumbre VSWR",
    "Límite VSWR",
    "Atenuación {direction} (dB)",
    "Incertidumbre atenuación (dB)",
    "Límite atenuación (dB)",
]
CELLS = {"{{ r.perdida }}": "{{ r.atenuacion }}", "{{ r.u_perdida }}": "{{ r.u_atenuacion }}", "{{ r.limite_perdida }}": "{{ r.limite_atenuacion }}"}
DELAY_HEADERS = [
    "Frecuencia",
    "Desfase de grupo Fwd (ns)",
    "Incertidumbre desfase de grupo Fwd (ns)",
    "Desfase de grupo Rev (ns)",
    "Incertidumbre desfase de grupo Rev (ns)",
]
DELAY_CELLS = ["{{ r.frecuencia }}", "{{ r.fwd }}", "{{ r.u_fwd }}", "{{ r.rev }}", "{{ r.u_rev }}"]


def set_text(paragraph: Paragraph, text: str) -> None:
    """The text of a paragraph in its first run (the others emptied): keeps its format."""
    runs = [run for run in paragraph.runs if run.text]
    if not runs:
        paragraph.add_run(text)
        return
    runs[0].text = text
    for run in runs[1:]:
        run.text = ""


def replace_in_runs(paragraph: Paragraph, old: str, new: str) -> bool:
    """Replace ``old`` inside the runs that hold it, without moving the fields (the number of a caption)."""
    for run in paragraph.runs:
        if old in run.text:
            run.text = run.text.replace(old, new)
            return True
    return False


def keep_columns(table, columns: list[int]) -> None:
    """The table with only ``columns`` (in that order, a column may repeat), widened to the width of the text."""
    tbl = table._tbl
    grid = tbl.find(qn("w:tblGrid"))
    old = [int(col.get(qn("w:w"))) for col in grid.findall(qn("w:gridCol"))]
    widths = [old[index] for index in columns]
    scale = TEXT_WIDTH / sum(widths)
    widths = [round(width * scale) for width in widths]
    for col in list(grid):
        grid.remove(col)
    for width in widths:
        col = grid.makeelement(qn("w:gridCol"), {qn("w:w"): str(width)})
        grid.append(col)
    tbl.tblPr.find(qn("w:tblW")).set(qn("w:w"), str(sum(widths)))
    for tr in tbl.findall(qn("w:tr")):
        cells = tr.findall(qn("w:tc"))
        kept = [copy.deepcopy(cells[index]) for index in columns]
        for tc in cells:
            tr.remove(tc)
        for tc, width in zip(kept, widths):
            tc_w = tc.find(qn("w:tcPr")).find(qn("w:tcW"))
            if tc_w is not None:
                tc_w.set(qn("w:w"), str(width))
                tc_w.set(qn("w:type"), "dxa")
            tr.append(tc)


def bottom_border(table) -> None:
    """A line under each data row: the last one keeps it when docxtpl removes the row of ``{%tr endfor %}``."""
    rows = table._tbl.findall(qn("w:tr"))
    for tr in rows[1:]:
        for tc in tr.findall(qn("w:tc")):
            borders = tc.find(qn("w:tcPr")).find(qn("w:tcBorders"))
            if borders is None:
                continue
            bottom = borders.find(qn("w:bottom"))
            if bottom is None:
                bottom = borders.makeelement(qn("w:bottom"), {})
                borders.append(bottom)
            for key, value in (("val", "single"), ("sz", "4"), ("space", "0"), ("color", "auto")):
                bottom.set(qn(f"w:{key}"), value)


def cell_texts(table, row: int, texts: list[str]) -> None:
    for cell, text in zip(table.rows[row].cells, texts):
        set_text(cell.paragraphs[0], text)
        for extra in cell.paragraphs[1:]:
            set_text(extra, "")


def caption_number(paragraph: Paragraph, number: int) -> None:
    """The cached number of the SEQ field of a caption (Word updates it; LibreOffice shows it)."""
    for simple in paragraph._p.iter(qn("w:fldSimple")):
        for text in simple.iter(qn("w:t")):
            text.text = str(number)


def portrait(document) -> None:
    """The last section (that of the tables) in vertical, with the header of the previous ones."""
    sect = document.element.body.find(qn("w:sectPr"))
    size = sect.find(qn("w:pgSz"))
    size.set(qn("w:w"), "11906")
    size.set(qn("w:h"), "16838")
    if size.get(qn("w:orient")) is not None:
        del size.attrib[qn("w:orient")]
    for reference in sect.findall(qn("w:headerReference")):
        sect.remove(reference)  # that of the landscape pages: the section inherits the header of the previous ones


def build(library: Path) -> Path:
    coupler = Document(str(library / "informes" / "certificado_acoplador.docx"))
    cable = Document(str(library / "informes" / "certificado_cable.docx"))
    # the tables Fwd and Rev of the cable, without the group delay, instead of those of the main and secondary lines
    for index, source in ((2, cable.tables[2]), (3, cable.tables[3])):
        target = coupler.tables[index]._tbl
        target.addnext(copy.deepcopy(source._tbl))
        target.getparent().remove(target)
    for table, direction, port in ((coupler.tables[2], "Fwd", 1), (coupler.tables[3], "Rev", 2)):
        keep_columns(table, [0, 1, 2, 3, 4, 5, 6])
        cell_texts(table, 0, [header.format(direction=direction, port=port) for header in HEADERS])
        for row in table.rows[1:]:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    for old, new in CELLS.items():
                        replace_in_runs(paragraph, old, new) or (old in paragraph.text and set_text(paragraph, paragraph.text.replace(old, new)))
        bottom_border(table)
    captions = {}
    for paragraph in coupler.paragraphs:
        if replace_in_runs(paragraph, " de la línea primaria", " Fwd"):
            captions["fwd"] = paragraph
        if replace_in_runs(paragraph, " de las líneas secundarias", " Rev"):
            captions["rev"] = paragraph
    # the characterization of the group delay: its own table, only when the test template asks for it
    delay = copy.deepcopy(cable.tables[2]._tbl)
    rev_table = coupler.tables[3]._tbl
    begin = copy.deepcopy(captions["rev"]._p)
    caption = copy.deepcopy(captions["rev"]._p)
    end = copy.deepcopy(captions["rev"]._p)
    rev_table.addnext(begin)
    begin.addnext(caption)
    caption.addnext(delay)
    delay.addnext(end)
    parent = captions["rev"]._parent
    for element, text in ((begin, "{%p if caracterizacion_retardo %}"), (end, "{%p endif %}")):
        paragraph = Paragraph(element, parent)
        for simple in list(element.iter(qn("w:fldSimple"))):
            simple.getparent().remove(simple)
        set_text(paragraph, text)
    caption_paragraph = Paragraph(caption, parent)
    replace_in_runs(caption_paragraph, "Resultado de la ", "Caracterización del desfase de grupo")
    replace_in_runs(caption_paragraph, "calibración", "")
    replace_in_runs(caption_paragraph, " Rev", "")
    caption_number(caption_paragraph, 6)
    from docx.table import Table

    delay_table = Table(delay, parent)
    keep_columns(delay_table, [0, 7, 8, 7, 8])
    cell_texts(delay_table, 0, DELAY_HEADERS)
    for row_index, row in enumerate(delay_table.rows[1:], start=1):
        text = "".join(cell.text for cell in row.cells)
        if "{%tr for" in text:
            cell_texts(delay_table, row_index, ["{%tr for r in retardo %}", "", "", "", ""])
        elif "{%tr endfor" in text:
            cell_texts(delay_table, row_index, ["{%tr endfor %}", "", "", "", ""])
        else:
            cell_texts(delay_table, row_index, DELAY_CELLS)
    bottom_border(delay_table)
    portrait(coupler)
    target = library / "informes" / "certificado_atenuador.docx"
    coupler.save(str(target))
    return target


def main() -> int:
    library = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "biblioteca_ejemplo"
    print(f"Plantilla creada: {build(library)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
