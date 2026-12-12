"""The card «Calibración de LISN» of the editor of test templates (0.24, ``docs/25``).

The lines to calibrate (each one with respect to ground), the mains terminal in the impedance measurement (open,
short-circuited or both), the voltage division factor (with its compensation of CISPR 16-1-2 A.8, or calculated from
the impedance measurement; a tolerance makes it a criterion), the isolation (that of the standard: CISPR 16-1-2) with
its reference V1, the tolerances where neither the curve, the equipment nor the standard give one (ECSS: those of the
test plan) and the additional ones on top of them. Below, what will be evaluated for the EUT of the template.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QWidget

from calelektra.gui import style
from calelektra.lisn.settings import DIVISION_METHODS, ISOLATION_MODES, LINES, MAINS_STATES, LisnSettings


def _spin(maximum: float, decimals: int, suffix: str, special: str) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(0.0, maximum)
    box.setDecimals(decimals)
    box.setSingleStep(0.5)
    box.setSuffix(suffix)
    box.setSpecialValueText(special)
    return box


def _combo(options: dict[str, str]) -> QComboBox:
    combo = QComboBox()
    for key, text in options.items():
        combo.addItem(text, key)
    return combo


def _select(combo: QComboBox, key) -> None:
    index = combo.findData(key)
    if index >= 0:
        combo.setCurrentIndex(index)


def _value(box: QDoubleSpinBox) -> float | None:
    return box.value() if box.value() > 0 else None


class LisnSettingsCard(style.Card):
    """Settings of the calibration of a LISN (``lisn`` of the test template)."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Calibración de LISN", icon_name="veredicto", parent=parent)
        note = QLabel(
            "Cada línea se calibra por separado con respecto a tierra: su impedancia (módulo y fase) y, con un hardware setup de "
            "dos caminos (PR2 en el puerto receptor), el factor de división de tensión y el aislamiento. La red nominal y sus "
            "tolerancias son las de la norma del grupo, o la curva de impedancia (CSV) del EUT, de su modelo o de su grupo."
        )
        note.setObjectName("pageSubtitle")
        note.setWordWrap(True)
        self.body.addWidget(note)
        form = QFormLayout()
        lines = QWidget()
        row = QHBoxLayout(lines)
        row.setContentsMargins(0, 0, 0, 0)
        self.lines = {line: QCheckBox(line) for line in LINES}
        for box in self.lines.values():
            box.toggled.connect(self._edited)
            row.addWidget(box)
        hint = QLabel("sin marcar: todas las del EUT")
        hint.setObjectName("pageSubtitle")
        row.addWidget(hint)
        row.addStretch(1)
        self.mains = _combo(MAINS_STATES)
        self.division = QCheckBox("Medir el factor de división de tensión (con PR2 en el puerto receptor)")
        self.method = _combo(DIVISION_METHODS)
        self.division_tolerance = _spin(20.0, 2, " dB", "sin tolerancia: caracterización")
        self.division_tolerance.setToolTip("± dB sobre el factor de división nominal de la red (con el atenuador interno); sin ella no entra en el veredicto")
        self.isolation = _combo(ISOLATION_MODES)
        self.reference = QCheckBox("Con la referencia V1 (la fuente, con su adaptador, sobre 50 Ω: PR1 unido a PR2)")
        self.tolerance_pct = _spin(100.0, 1, " %", "—")
        self.tolerance_deg = _spin(90.0, 1, " °", "—")
        for box in (self.tolerance_pct, self.tolerance_deg):
            box.setToolTip("Solo donde ni la curva, ni el equipo, ni la norma dan una tolerancia (ECSS: la del plan de ensayo)")
        self.additional_pct = _spin(100.0, 1, " %", "ninguna")
        self.additional_deg = _spin(90.0, 1, " °", "ninguna")
        for box in (self.additional_pct, self.additional_deg):
            box.setToolTip("Se suma a la tolerancia que se aplique (la de la curva, la del equipo, la de la norma o la de arriba)")
        form.addRow("Líneas", lines)
        form.addRow("Borne de red en la impedancia", self.mains)
        form.addRow("", self.division)
        form.addRow("Factor de división", self.method)
        form.addRow("Tolerancia del factor de división", self.division_tolerance)
        form.addRow("Aislamiento (CISPR 16-1-2 4.8)", self.isolation)
        form.addRow("", self.reference)
        form.addRow("Tolerancia de |Z| (plan de ensayo)", self.tolerance_pct)
        form.addRow("Tolerancia de la fase (plan de ensayo)", self.tolerance_deg)
        form.addRow("Tolerancia adicional de |Z|", self.additional_pct)
        form.addRow("Tolerancia adicional de la fase", self.additional_deg)
        self.body.addLayout(form)
        self.info = QLabel()
        self.info.setObjectName("pageSubtitle")
        self.info.setWordWrap(True)
        self.body.addWidget(self.info)
        for widget in (self.mains, self.method, self.isolation):
            widget.currentIndexChanged.connect(self._edited)
        for widget in (self.division, self.reference):
            widget.toggled.connect(self._edited)
        for widget in (self.division_tolerance, self.tolerance_pct, self.tolerance_deg, self.additional_pct, self.additional_deg):
            widget.valueChanged.connect(self._edited)
        self.load(None)

    def _edited(self, *_args) -> None:
        self.method.setEnabled(self.division.isChecked())
        self.division_tolerance.setEnabled(self.division.isChecked())
        self.reference.setEnabled(self.isolation.currentData() != "no")
        self.changed.emit()

    def load(self, settings: LisnSettings | None) -> None:
        settings = settings or LisnSettings()
        widgets = (*self.lines.values(), self.mains, self.division, self.method, self.division_tolerance, self.isolation, self.reference,
                   self.tolerance_pct, self.tolerance_deg, self.additional_pct, self.additional_deg)  # fmt: skip
        for widget in widgets:
            widget.blockSignals(True)
        for line, box in self.lines.items():
            box.setChecked(line in settings.lines)
        _select(self.mains, settings.mains)
        self.division.setChecked(settings.division.active)
        _select(self.method, settings.division.method)
        self.division_tolerance.setValue(settings.division.tolerance_db or 0.0)
        _select(self.isolation, settings.isolation.mode)
        self.reference.setChecked(settings.isolation.reference)
        self.tolerance_pct.setValue(settings.tolerances.impedance_pct or 0.0)
        self.tolerance_deg.setValue(settings.tolerances.phase_deg or 0.0)
        self.additional_pct.setValue(settings.additional.impedance_pct or 0.0)
        self.additional_deg.setValue(settings.additional.phase_deg or 0.0)
        for widget in widgets:
            widget.blockSignals(False)
        self.method.setEnabled(self.division.isChecked())
        self.division_tolerance.setEnabled(self.division.isChecked())
        self.reference.setEnabled(self.isolation.currentData() != "no")

    def values(self) -> LisnSettings:
        return LisnSettings.model_validate(
            {
                "lineas": [line for line, box in self.lines.items() if box.isChecked()],
                "red": self.mains.currentData(),
                "division": {"activa": self.division.isChecked(), "metodo": self.method.currentData(), "tolerancia_db": _value(self.division_tolerance)},
                "aislamiento": {"medir": self.isolation.currentData(), "referencia": self.reference.isChecked()},
                "tolerancias": {"impedancia_pct": _value(self.tolerance_pct), "fase_deg": _value(self.tolerance_deg)},
                "tolerancias_adicionales": {"impedancia_pct": _value(self.additional_pct), "fase_deg": _value(self.additional_deg)},
            }
        )

    def set_info(self, text: str) -> None:
        self.info.setText(text)


__all__ = ["LisnSettingsCard"]
