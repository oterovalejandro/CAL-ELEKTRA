"""A formula written in LaTeX, compiled as it is written, with its preview (0.22, ``core/latex.py``, ``docs/23``).

The field takes any formula of the subset of ``parse_latex``: the operator writes it as in Word or in a paper
(``0.1 \\cdot \\frac{f}{\\sqrt{f^{2}+1^{2}}}``), the preview draws what CAL-ELEKTRA understood (the formula written
again from its tree, with the mathtext of matplotlib: no TeX installation) and the line under it says what is wrong
(and where) or, with ``describe``, what the formula gives (its values at some frequencies, for instance). A small
palette inserts the usual commands.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPixmap, QTextCursor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from calelektra.core.latex import Equation, LatexError, parse_latex, render_png
from calelektra.gui import style

SNIPPETS = (  # (button, inserted text, tooltip): the cursor goes to the first «{}» left empty
    ("a/b", "\\frac{}{}", "Fracción: \\frac{numerador}{denominador}"),
    ("√", "\\sqrt{}", "Raíz cuadrada: \\sqrt{x} (o \\sqrt[n]{x})"),
    ("xⁿ", "^{}", "Potencia: x^{n}"),
    ("·", " \\cdot ", "Producto: \\cdot"),
    ("( )", "\\left(  \\right)", "Paréntesis que se ajustan a su contenido: \\left( … \\right)"),
    ("log₁₀", "\\log_{10}\\left(  \\right)", "Logaritmo decimal"),
    ("10ⁿ", "10^{}", "Potencia de 10: 20\\cdot10^{6} es 20 MHz"),
    ("π", "\\pi ", "El número π"),
)


class LatexEdit(QWidget):
    """A LaTeX formula with its preview. ``variables``: the ones it may use (others are an error); ``describe``: a text
    with what the compiled formula gives (or a problem, starting with «!»)."""

    changed = Signal()

    def __init__(
        self,
        variables: tuple[str, ...] = ("f",),
        placeholder: str = "",
        describe: Callable[[Equation], str] | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.variables = variables
        self.describe = describe
        self._equation: Equation | None = None
        self._error: str | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        palette = QHBoxLayout()
        palette.setSpacing(4)
        for label, snippet, tip in SNIPPETS:
            button = QPushButton(label)
            button.setToolTip(tip)
            button.setMaximumWidth(64)
            button.clicked.connect(lambda _checked=False, text=snippet: self.insert(text))
            palette.addWidget(button)
        palette.addStretch(1)
        layout.addLayout(palette)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText(placeholder)
        font = QFont("monospace")
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.edit.setFont(font)
        self.edit.setFixedHeight(64)
        self.edit.setTabChangesFocus(True)
        self.edit.textChanged.connect(self._typed)
        layout.addWidget(self.edit)
        frame = QFrame()
        frame.setObjectName("latexPreview")
        frame.setStyleSheet("QFrame#latexPreview { background: white; border: 1px solid #d5dbe5; border-radius: 6px; }")
        frame_layout = QVBoxLayout(frame)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(56)
        frame_layout.addWidget(self.preview)
        layout.addWidget(frame)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName("pageSubtitle")
        layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.compile)
        self.compile()

    # ── content ────────────────────────────────────────────────────────────
    def text(self) -> str:
        return self.edit.toPlainText().strip()

    def set_text(self, text: str | None) -> None:
        self.edit.blockSignals(True)
        self.edit.setPlainText(text or "")
        self.edit.blockSignals(False)
        self.compile()

    def insert(self, snippet: str) -> None:
        """A command of the palette at the cursor; the cursor in its first empty argument."""
        cursor = self.edit.textCursor()
        position = cursor.position()
        cursor.insertText(snippet)
        hole = snippet.find("{}")
        if hole < 0:
            hole = snippet.find("  ")
            hole = hole + 1 if hole >= 0 else -1
        else:
            hole += 1
        if hole >= 0:
            cursor.setPosition(position + hole)
            self.edit.setTextCursor(cursor)
        self.edit.setFocus()

    def equation(self) -> Equation | None:
        """The compiled formula (None: empty or with an error)."""
        return self._equation

    def error(self) -> str | None:
        return self._error

    # ── compiling ──────────────────────────────────────────────────────────
    def _typed(self) -> None:
        self.timer.start()
        self.changed.emit()

    def compile(self) -> None:
        """Compile what is written: the preview of what was understood, or the error and where."""
        self.timer.stop()
        text = self.text()
        self._equation, self._error = None, None
        if not text:
            self.preview.clear()
            self.preview.setText("<span style='color:#8a94a3'>La fórmula se verá aquí</span>")
            self.status.setText("")
            return
        try:
            equation = parse_latex(text)
            unknown = sorted(equation.variables - set(self.variables))
            if unknown:
                allowed = ", ".join(self.variables)
                raise LatexError(f"variable desconocida {', '.join(unknown)}: la fórmula solo puede usar {allowed}")
        except LatexError as exc:
            self._error = str(exc)
            self.preview.clear()
            self.preview.setText(f"<span style='color:{style.ERROR.name()}'>No se puede compilar</span>")
            self.status.setText(f"<span style='color:{style.ERROR.name()}'>{exc}</span>")
            self._place_cursor_hint(exc.position)
            return
        self._equation = equation
        try:
            pixmap = QPixmap()
            pixmap.loadFromData(render_png(equation.latex(), size=15, dpi=100))
            self.preview.setPixmap(pixmap)
        except (ValueError, RuntimeError) as exc:  # mathtext cannot draw it: the formula is still valid
            self.preview.setText(f"<span style='color:{style.WARNING.name()}'>Sin vista previa: {exc}</span>")
        text_status = self.describe(equation) if self.describe is not None else ""
        if text_status.startswith("!"):
            self.status.setText(f"<span style='color:{style.WARNING.name()}'>{text_status[1:]}</span>")
        else:
            self.status.setText(text_status or f"Se entiende: {equation.text()}")

    def _place_cursor_hint(self, position: int | None) -> None:
        """The tooltip of the field says where it fails."""
        if position is None:
            self.edit.setToolTip("")
            return
        self.edit.setToolTip(f"Error en el carácter {position + 1}")

    def move_cursor_to_error(self) -> None:
        """The cursor where the formula fails (a test, or the button of a form)."""
        try:
            parse_latex(self.text())
        except LatexError as exc:
            if exc.position is not None:
                cursor = self.edit.textCursor()
                cursor.setPosition(min(exc.position, len(self.edit.toPlainText())), QTextCursor.MoveMode.MoveAnchor)
                self.edit.setTextCursor(cursor)
