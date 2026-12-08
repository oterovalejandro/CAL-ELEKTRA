"""The LaTeX compiler of CAL-ELEKTRA (0.22, docs/23): formulas of the laboratory compiled into a tree that is
evaluated with numpy, written as an equation of Word (Office Math) for the certificates, as normalized LaTeX for the
preview of the forms (matplotlib) and as plain text; and its field in the forms (``LatexEdit``)."""

from __future__ import annotations

import re

import numpy as np
import pytest
from lxml import etree
from PySide6.QtWidgets import QApplication

from calelektra.core.latex import (
    LatexError,
    latex_number,
    office_math,
    parse_latex,
    render_png,
)
from calelektra.gui.latex_input import LatexEdit

LE1737 = "0.1 \\cdot \\frac{f}{\\sqrt{f^{2}+1^{2}}} \\cdot \\frac{1}{\\sqrt{1+\\left(\\frac{f}{20\\cdot10^{6}}\\right)^{2}}}"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_a_formula_of_the_laboratory():
    equation = parse_latex(LE1737)
    assert equation.variables == {"f"} and equation.name is None
    f = np.array([1.0, 1e3, 20e6])
    assert np.allclose(equation.evaluate(f=f), 0.1 * f / np.sqrt(f**2 + 1) / np.sqrt(1 + (f / 20e6) ** 2))
    assert equation.evaluate(f=20e6) == pytest.approx(0.1 / np.sqrt(2), rel=1e-6)
    assert equation.text() == "0.1·f/√(f²+1²)·1/√(1+(f/(20·10⁶))²)"
    # what the preview draws: the same formula, normalized (it compiles to the same tree)
    assert np.allclose(parse_latex(equation.latex()).evaluate(f=f), equation.evaluate(f=f))


@pytest.mark.parametrize(
    ("source", "value"),
    [
        ("0,5", 0.5),
        ("0{,}5", 0.5),  # the decimal comma of LaTeX in Spanish
        ("$V/I = 0{,}5$", 0.5),  # with $…$ and a name before the «=»: the name is not evaluated
        ("2\\pi f", 4 * np.pi),  # juxtaposition is a product
        ("20\\log(10)", 20.0),  # \log is base 10, as in electronics
        ("\\log_{2}{8}", 3.0),
        ("\\ln(\\mathrm{e})", 1.0),
        ("\\exp(0) + \\sin(\\pi/2)", 2.0),
        ("f^2", 4.0),
        ("\\sqrt[3]{27}", 3.0),
        ("\\left|-3\\right|", 3.0),
        ("\\frac12", 0.5),
        ("2 \\times 3 \\div 4", 1.5),
        ("-f^{2}", -4.0),
        ("\\dfrac{1}{\\sqrt{1+\\left(\\frac{f}{2}\\right)^{2}}}", 1 / np.sqrt(2)),
        ("10^{-3}", 1e-3),
    ],
)
def test_what_it_evaluates(source, value):
    assert parse_latex(source).evaluate(f=2.0) == pytest.approx(value)


@pytest.mark.parametrize(
    ("source", "message", "position"),
    [
        ("\\frac{1}{", "termina antes de tiempo", 9),
        ("\\foo{x}", "comando desconocido «\\foo»", 0),
        ("(1+2", "falta «)»", 4),
        ("1 = 2 = 3", "solo puede haber un «=»", 6),
        ("", "la fórmula está vacía", 0),
        ("f^", "falta el argumento", 2),
        ("x}", "no se esperaba «}»", 1),
    ],
)
def test_errors_say_where(source, message, position):
    with pytest.raises(LatexError, match=re.escape(message)) as error:
        parse_latex(source)
    assert error.value.position == position


def test_names_units_and_variables():
    # a name and a unit: upright text, shown but never evaluated
    equation = parse_latex("\\mathrm{IL}\\,(\\mathrm{dB}) = 20\\cdot\\log_{10}\\left(\\frac{\\mathrm{V/I}}{2\\cdot 50}\\right)")
    assert equation.text() == "IL(dB) = 20·log₁₀((V/I)/(2·50))"
    with pytest.raises(LatexError, match="es texto"):
        equation.evaluate()
    # variables of one letter, with a subscript; a missing one says which ones the formula may use
    assert parse_latex("f_{c} + a b").variables == {"f_c", "a", "b"}
    assert parse_latex("f_{c} + a b").evaluate(f_c=1.0, a=2.0, b=3.0) == 7.0
    with pytest.raises(LatexError, match="la fórmula no admite variables"):
        parse_latex("2f").evaluate()
    with pytest.raises(LatexError, match="solo puede usar «x»"):
        parse_latex("2f").evaluate(x=1.0)


def test_numbers_as_latex():
    assert [latex_number(value) for value in (20e6, 0.1, 1, 2.5e-3, 150e3)] == ["20\\cdot10^{6}", "0.1", "1", "0.0025", "150\\cdot10^{3}"]
    assert parse_latex(latex_number(20e6)).evaluate() == 20e6


def test_the_equation_of_word():
    """Office Math as the equations of the reports of the laboratory: Cambria Math, fractions, radicals without
    degree, superscripts, names upright."""
    xml = str(office_math("\\mathrm{V/I} = " + LE1737))
    root = etree.fromstring(f'<w:p xmlns:w="{W}" xmlns:m="{M}">{xml}</w:p>')  # well formed, in the namespaces of Word
    assert root[0].tag == f"{{{M}}}oMathPara" and root[0][0].tag == f"{{{M}}}oMath"
    assert len(root.findall(f".//{{{M}}}f")) == 3 and len(root.findall(f".//{{{M}}}rad")) == 2 and root.findall(f".//{{{M}}}sSup")
    assert all(degree.get(f"{{{M}}}val") == "1" for degree in root.iter(f"{{{M}}}degHide"))
    first = root.find(f".//{{{M}}}r")
    assert first.find(f"{{{M}}}t").text == "V/I" and first.find(f"{{{M}}}rPr/{{{M}}}sty").get(f"{{{M}}}val") == "p"
    assert {fonts.get(f"{{{W}}}ascii") for fonts in root.iter(f"{{{W}}}rFonts")} == {"Cambria Math"}
    inline = str(office_math("f^{2}", display=False))
    assert inline.startswith("<m:oMath>") and "oMathPara" not in inline
    # the name of an equation that has none
    assert "<m:t>V/I</m:t>" in parse_latex("0.5").omml(name="\\mathrm{V/I}")


def test_the_preview():
    png = render_png(parse_latex(LE1737).latex())
    assert png.startswith(b"\x89PNG") and len(png) > 1000


def test_the_field_of_the_forms(qapp):
    edit = LatexEdit(("f",), describe=lambda equation: f"V/I a 20 MHz: {equation.evaluate(f=20e6):.4g} V/A")
    assert edit.equation() is None and edit.error() is None and "se verá aquí" in edit.preview.text()
    edit.set_text(LE1737)
    assert edit.error() is None and edit.equation().variables == {"f"} and not edit.preview.pixmap().isNull()
    assert edit.status.text() == "V/I a 20 MHz: 0.07071 V/A"
    # an error: what and where (the tooltip of the field, the cursor on demand)
    edit.set_text("0.1 \\cdot \\frac{f}{")
    assert edit.equation() is None and "termina antes de tiempo" in edit.error() and edit.preview.pixmap().isNull()
    assert edit.edit.toolTip() == "Error en el carácter 20"  # its end: the denominator is missing
    edit.move_cursor_to_error()
    assert edit.edit.textCursor().position() == 19
    # a variable it may not use
    edit.set_text("2 x")
    assert "variable desconocida x" in edit.error()
    # the palette: a command at the cursor, the cursor in its first argument
    edit.set_text("")
    edit.insert("\\frac{}{}")
    assert edit.edit.toPlainText() == "\\frac{}{}" and edit.edit.textCursor().position() == 6
    edit.edit.insertPlainText("f")
    edit.compile()
    assert edit.text() == "\\frac{f}{}" and edit.error()  # the denominator is still missing
    edit.set_text("\\frac{f}{2}")
    assert edit.equation().evaluate(f=4.0) == 2.0 and edit.status.text().startswith("V/I a 20 MHz")
