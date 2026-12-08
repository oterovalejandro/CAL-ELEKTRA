"""The specification of the model of a current probe: its V/I ratio (0.22, ``docs/22``).

The datasheet gives the V/I ratio (the sensitivity, V/A) as a fixed value («0.01 V/A», as the report LE0562 of the
laboratory) or as a function of the frequency («0.1·f/√(f²+1²)·1/√(1+(f/20·10⁶)²)», as the report LE1737): one or the
other, with the load over which it is given (high impedance: k = 2; 50 Ω: k = 1) and its tolerance (+1/−0 %,
informative). The formula is written in LaTeX (``gui/latex_input.py``), compiled as it is written; the card says
what it gives in the range of the model (V/I and the nominal insertion loss, IL = 20·log10((V/I)/(k·50))).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QStackedWidget, QVBoxLayout, QWidget

from calelektra.catalog.fields import FieldError
from calelektra.core.frequency import FrequencyRange
from calelektra.core.latex import Equation
from calelektra.core.units import format_frequency
from calelektra.gui.latex_input import LatexEdit
from calelektra.procedures.probe import FORMULA_KEY, LOADS, NOMINAL_KEY, ProbeSpecification

CARD_KEYS = (NOMINAL_KEY, FORMULA_KEY, "carga_relacion_v_i", "tolerancia_v_i_inferior_pct", "tolerancia_v_i_superior_pct")
MODES = {"fijo": "Valor fijo", "formula": "Fórmula de la frecuencia f (LaTeX)"}
EXAMPLE = "0.1 \\cdot \\frac{f}{\\sqrt{f^{2}+1^{2}}} \\cdot \\frac{1}{\\sqrt{1+\\left(\\frac{f}{20\\cdot10^{6}}\\right)^{2}}}"


def _number(text: str, name: str) -> float | None:
    text = text.strip().replace(",", ".")
    if not text:
        return None
    try:
        value = float(text)
    except ValueError as exc:
        raise FieldError(f"{name}: «{text}» no es un número") from exc
    if value < 0:
        raise FieldError(f"{name}: no puede ser negativa")
    return value


class ProbeSpecCard(QWidget):
    """The V/I ratio of a current probe: a fixed value or a formula of f, its load and its tolerance."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.span: FrequencyRange | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        self.mode = QComboBox()
        for key, text in MODES.items():
            self.mode.addItem(text, key)
        self.mode.setToolTip("Como la da la hoja de datos: un valor en todo el rango o una función de la frecuencia")
        self.mode.currentIndexChanged.connect(self._mode_changed)
        form.addRow("Relación V/I", self.mode)
        layout.addLayout(form)
        self.stack = QStackedWidget()
        fixed = QWidget()
        fixed_row = QHBoxLayout(fixed)
        fixed_row.setContentsMargins(0, 0, 0, 0)
        self.value = QLineEdit()
        self.value.setPlaceholderText("p. ej. 0,1")
        self.value.setMaximumWidth(120)
        self.value.textChanged.connect(lambda _t: self._changed())
        fixed_row.addWidget(QLabel("V/I ="))
        fixed_row.addWidget(self.value)
        fixed_row.addWidget(QLabel("V/A"))
        fixed_row.addStretch(1)
        self.stack.addWidget(fixed)
        formula = QWidget()
        formula_layout = QVBoxLayout(formula)
        formula_layout.setContentsMargins(0, 0, 0, 0)
        formula_note = QLabel("V/I (V/A) en función de la frecuencia <b>f</b> en Hz, en LaTeX; el certificado la escribe como ecuación.")
        formula_note.setObjectName("pageSubtitle")
        formula_note.setWordWrap(True)
        formula_layout.addWidget(formula_note)
        self.formula = LatexEdit(("f",), f"p. ej. {EXAMPLE}", self._describe)
        self.formula.changed.connect(self._changed)
        formula_layout.addWidget(self.formula)
        self.stack.addWidget(formula)
        layout.addWidget(self.stack)
        details = QFormLayout()
        self.load_box = QComboBox()
        for load, k in LOADS.items():
            self.load_box.addItem(f"{load} (k = {k:g})", load)
        self.load_box.setToolTip("Alta impedancia: la salida de 50 Ω de la sonda se divide entre 2 al cargarla con 50 Ω (Pearson)")
        self.load_box.currentIndexChanged.connect(lambda _i: self._changed())
        details.addRow("Sobre la carga", self.load_box)
        tolerance = QHBoxLayout()
        self.tolerance_high = QLineEdit()
        self.tolerance_high.setPlaceholderText("+ %")
        self.tolerance_high.setMaximumWidth(80)
        self.tolerance_low = QLineEdit()
        self.tolerance_low.setPlaceholderText("− %")
        self.tolerance_low.setMaximumWidth(80)
        for box in (self.tolerance_high, self.tolerance_low):
            box.textChanged.connect(lambda _t: self._changed())
        tolerance.addWidget(QLabel("+"))
        tolerance.addWidget(self.tolerance_high)
        tolerance.addWidget(QLabel("/ −"))
        tolerance.addWidget(self.tolerance_low)
        tolerance.addWidget(QLabel("% (informativa: «+1/−0 %»)"))
        tolerance.addStretch(1)
        details.addRow("Tolerancia del fabricante", tolerance)
        layout.addLayout(details)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setObjectName("pageSubtitle")
        layout.addWidget(self.summary)
        self._mode_changed()

    # ── content ────────────────────────────────────────────────────────────
    @property
    def is_formula(self) -> bool:
        return self.mode.currentData() == "formula"

    def set_range(self, span: FrequencyRange | None) -> None:
        """The range of the model: where the summary shows what the V/I gives."""
        self.span = span
        self.formula.compile()
        self._update_summary()

    def load(self, values: Mapping[str, Any]) -> None:
        formula = str(values.get(FORMULA_KEY) or "").strip()
        nominal = values.get(NOMINAL_KEY)
        self.mode.blockSignals(True)
        self.mode.setCurrentIndex(self.mode.findData("formula" if formula else "fijo"))
        self.mode.blockSignals(False)
        self.value.setText("" if nominal in (None, "") else f"{float(nominal):g}".replace(".", ","))
        self.formula.set_text(formula)
        load = str(values.get("carga_relacion_v_i") or "alta impedancia")
        self.load_box.setCurrentIndex(max(self.load_box.findData(load), 0))
        for box, key in ((self.tolerance_low, "tolerancia_v_i_inferior_pct"), (self.tolerance_high, "tolerancia_v_i_superior_pct")):
            value = values.get(key)
            box.setText("" if value in (None, "") else f"{float(value):g}".replace(".", ","))
        self._mode_changed()

    def values(self) -> dict[str, Any]:
        """The fields of the card for the YAML (``FieldError`` if they are not valid): one way of the V/I, not both."""
        data: dict[str, Any] = {NOMINAL_KEY: None, FORMULA_KEY: None}
        if self.is_formula:
            text = self.formula.text()
            if not text:
                raise FieldError("Relación V/I: escriba la fórmula de f (o elija «Valor fijo»)")
            if self.formula.error():
                raise FieldError(f"Relación V/I: la fórmula no es válida: {self.formula.error()}")
            data[FORMULA_KEY] = text
        else:
            value = _number(self.value.text(), "Relación V/I")
            if value is None or value == 0:
                raise FieldError("Relación V/I: indique su valor (V/A), mayor que 0")
            data[NOMINAL_KEY] = value
        data["carga_relacion_v_i"] = self.load_box.currentData()
        data["tolerancia_v_i_inferior_pct"] = _number(self.tolerance_low.text(), "Tolerancia (−)")
        data["tolerancia_v_i_superior_pct"] = _number(self.tolerance_high.text(), "Tolerancia (+)")
        return data

    # ── what it gives ──────────────────────────────────────────────────────
    def _mode_changed(self) -> None:
        self.stack.setCurrentIndex(1 if self.is_formula else 0)
        self._changed()

    def _changed(self) -> None:
        self._update_summary()
        self.changed.emit()

    def _probe_spec(self) -> ProbeSpecification | None:
        try:
            values = self.values()
        except FieldError:
            return None
        return ProbeSpecification.from_fields(values, 1.0, True, self.span)

    def _points(self) -> np.ndarray:
        if self.span is None:
            return np.array([1e3, 1e6])
        start, stop = max(self.span.start, 1e-3), max(self.span.stop, 2e-3)
        return np.geomspace(start, stop, 3) if stop > start else np.array([start])

    def _describe(self, equation: Equation) -> str:
        """The values of the formula at the start, the middle and the end of the range (or «!» and the problem)."""
        try:
            values = np.asarray(equation.evaluate(f=self._points()), dtype=float)
        except Exception as exc:  # noqa: BLE001 - any error of the formula is shown to the operator
            return f"!{exc}"
        values = np.broadcast_to(values, self._points().shape)
        if not np.all(np.isfinite(values) & (values > 0)):
            return "!La fórmula no da un valor positivo en todo el rango del modelo"
        return "V/I: " + " · ".join(f"{_frequency_text(f)}: {v:.4g} V/A" for f, v in zip(self._points(), values))

    def _update_summary(self) -> None:
        spec = self._probe_spec()
        if spec is None or not spec.has_nominal:
            self.summary.setText("")
            return
        points = self._points()
        il = spec.nominal_il(points)
        if spec.is_formula:
            parts = [f"{_frequency_text(f)}: {value:.2f} dB" for f, value in zip(points, il) if math.isfinite(value)]
            text = f"Pérdida de inserción nominal, IL = 20·log10((V/I)/({spec.k:g}·50)): " + " · ".join(parts)
        else:
            text = f"Pérdida de inserción nominal: IL = 20·log10({spec.nominal:g}/({spec.k:g}·50)) = {spec.flat_il:.2f} dB en todo el rango"
        self.summary.setText(text + (f"<br>{'; '.join(spec.problems)}" if spec.problems else ""))


def _frequency_text(value: float) -> str:
    """With 3 significant digits: «4,47 kHz», the middle of a logarithmic range."""
    return format_frequency(float(f"{value:.3g}"))
