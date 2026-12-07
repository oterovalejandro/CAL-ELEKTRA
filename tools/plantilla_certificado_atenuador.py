"""Crea la plantilla de Word del certificado de un atenuador a partir de las del laboratorio (docs/21).

    python tools/plantilla_certificado_atenuador.py [biblioteca]

Toma ``informes/certificado_acoplador.docx`` de la biblioteca (portada, control de cambios,
equipos, requisitos, criterios por bandas, condiciones, comentarios y figuras numeradas) y le
pone las tablas Fwd y Rev de ``informes/certificado_cable.docx``, con la atenuación en lugar de
la pérdida de inserción y el desfase de grupo como caracterización, y la planitud por bandas.
Escribe ``informes/certificado_atenuador.docx`` (por defecto en la biblioteca de ejemplo).
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parents[1]
FWD_HEADERS = [
    "Frecuencia",
    "VSWR. Puerto 1",
    "Incertidumbre VSWR",
    "Límite VSWR",
    "Atenuación Fwd (dB)",
    "Incertidumbre atenuación (dB)",
    "Límite atenuación (dB)",
    "Desfase de grupo (ns), caracterización",
    "Incertidumbre desfase de grupo (ns)",
]
CELLS = {"{{ r.perdida }}": "{{ r.atenuacion }}", "{{ r.u_perdida }}": "{{ r.u_atenuacion }}", "{{ r.limite_perdida }}": "{{ r.limite_atenuacion }}"}
FLATNESS = [
    ("NormalNegrita", "{%p if planitud %}"),
    ("NormalNegrita", "Planitud de la atenuación (variación en cada banda dividida por 2):"),
    (None, "{%p for p in planitud %}"),
    (None, "- {{ p.banda }}: Fwd {{ p.fwd }} (U {{ p.u_fwd }}), Rev {{ p.rev }} (U {{ p.u_rev }}); límite {{ p.limite }}: {{ p.resultado }}."),
    (None, "{%p endfor %}"),
    (None, "{%p endif %}"),
]


def set_text(paragraph, text: str) -> None:
    """The text of a paragraph in its first run (the others emptied): keeps its format."""
    runs = [run for run in paragraph.runs if run.text]
    if not runs:
        paragraph.add_run(text)
        return
    runs[0].text = text
    for run in runs[1:]:
        run.text = ""


def replace_in(paragraph, old: str, new: str) -> bool:
    if old not in paragraph.text:
        return False
    set_text(paragraph, paragraph.text.replace(old, new))
    return True


def build(library: Path) -> Path:
    coupler = Document(str(library / "informes" / "certificado_acoplador.docx"))
    cable = Document(str(library / "informes" / "certificado_cable.docx"))
    # the tables Fwd and Rev of the cable instead of those of the main and secondary lines of the coupler
    for index, source in ((2, cable.tables[2]), (3, cable.tables[3])):
        target = coupler.tables[index]._tbl
        target.addnext(copy.deepcopy(source._tbl))
        target.getparent().remove(target)
    for table, direction, port in ((coupler.tables[2], "Fwd", 1), (coupler.tables[3], "Rev", 2)):
        headers = [header.replace("Fwd", direction).replace("Puerto 1", f"Puerto {port}") for header in FWD_HEADERS]
        for cell, header in zip(table.rows[0].cells, headers):
            set_text(cell.paragraphs[0], header)
            for extra in cell.paragraphs[1:]:
                set_text(extra, "")
        for row in table.rows[1:]:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    for old, new in CELLS.items():
                        replace_in(paragraph, old, new)
    body_paragraphs = coupler.paragraphs
    for paragraph in body_paragraphs:
        replace_in(paragraph, "Resultado de la calibración de la línea primaria.", "Resultado de la calibración Fwd.")
        replace_in(paragraph, "Resultado de la calibración de las líneas secundarias.", "Resultado de la calibración Rev.")
    # the flatness, after the table Rev
    template = next(p for p in body_paragraphs if p.text.strip() == "{{ c }}")
    bold = next(p for p in body_paragraphs if p.text.strip() == "Comentarios:")
    anchor = coupler.tables[3]._tbl
    for style, text in FLATNESS:
        source = bold if style == "NormalNegrita" else template
        element = copy.deepcopy(source._p)
        anchor.addnext(element)
        anchor = element
        from docx.text.paragraph import Paragraph

        paragraph = Paragraph(element, template._parent)
        for run in paragraph.runs:
            for br in run._r.findall("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}br"):
                run._r.remove(br)  # «Comentarios:» starts a page
        set_text(paragraph, text)
    target = library / "informes" / "certificado_atenuador.docx"
    coupler.save(str(target))
    return target


def main() -> int:
    library = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "biblioteca_ejemplo"
    print(f"Plantilla creada: {build(library)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
