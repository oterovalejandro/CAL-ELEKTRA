"""Widgets of the forms of a coaxial cable (``docs/19_cable_coaxial.md``).

* ``DelayVelocityLink``: the nominal delay and the velocity of propagation of a group, one written and the
  other calculated (τ = 3.3356 ns/m · 100 / v).
* ``AttenuationSpecEditor``: the specification of the attenuation of a group, by formula or by a table of
  bands, in dB per a reference length, with its chart.
* ``CableNominalCard``: what the specification gives for a cable of a length (attenuation and τ₀).
* ``CableTolerancesEditor``: the acceptance criteria of a template (or the own ones of an EUT): insertion
  loss in dB or dB/ud, VSWR in %, group delay in ns or ns/ud.
"""

from __future__ import annotations

import html
import math
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.fields import FieldError, FieldSpec, coerce
from calelektra.core.bands import BandValues
from calelektra.core.frequency import FrequencyRange
from calelektra.core.units import format_frequency
from calelektra.gui import style
from calelektra.gui.bands_dialog import BandsTable
from calelektra.gui.field_form import FieldForm
from calelektra.procedures.cable_specs import (
    FREQUENCY_UNITS,
    LENGTH_UNITS,
    SPEC_KINDS,
    VSWR_TOLERANCE_ON,
    CableSpecification,
    cable_delay,
    cable_specification,
    delay_of_velocity,
    per_length,
)
from calelektra.procedures.model import CableTolerances

DELAY_KEY, VELOCITY_KEY = "retardo_ns_m", "velocidad_propagacion_pct"
SPEC_KEYS = ("tipo_especificacion", "longitud_normalizacion_k", "k1_atenuacion", "k2_atenuacion", "unidad_frecuencia_k", "atenuacion_bandas")
MUTED = "#5b6b80"


def _number(text: str) -> float | None:
    text = text.strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _text(value: Any) -> str:
    return "" if value is None else f"{float(value):g}".replace(".", ",")


class Segmented(QWidget):
    """A choice of a few options as joined buttons («Por fórmula | Por tabla de bandas», «dB | dB/m»)."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], parent: QWidget | None = None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for key, text in options:
            button = QPushButton(text)
            button.setCheckable(True)
            button.setObjectName("segment")
            button.setStyleSheet(
                "QPushButton#segment { padding: 4px 12px; border: 1px solid #c8d1dc; background: #ffffff; color: #5b6b80; "
                f"border-radius: 0; }} QPushButton#segment:checked {{ background: {style.PRIMARY.name()}; color: #ffffff; }}"
            )
            self.group.addButton(button)
            self.buttons[key] = button
            layout.addWidget(button)
            button.toggled.connect(lambda on, k=key: on and self.changed.emit(k))
        layout.addStretch(1)
        next(iter(self.buttons.values())).setChecked(True)

    def value(self) -> str:
        return next(key for key, button in self.buttons.items() if button.isChecked())

    def set_value(self, key: str | None) -> None:
        if key in self.buttons:
            self.buttons[key].setChecked(True)

    def set_text(self, key: str, text: str) -> None:
        self.buttons[key].setText(text)


class DelayVelocityLink(QObject):
    """The nominal delay and the velocity of propagation of a form: the one written gives the other.

    The one calculated is shown in grey italics and is not saved (``drop_computed``); both stay as they are when
    they come from the YAML until one of them is edited.
    """

    def __init__(self, form: FieldForm):
        super().__init__(form)
        self.delay = form.editors.get(DELAY_KEY)
        self.velocity = form.editors.get(VELOCITY_KEY)
        if self.delay is None or self.velocity is None:
            return
        self.delay.edit.textEdited.connect(lambda _t: self._written(DELAY_KEY))
        self.velocity.edit.textEdited.connect(lambda _t: self._written(VELOCITY_KEY))
        if self.delay.raw() is not None and self.velocity.raw() is None:
            self._written(DELAY_KEY)
        elif self.velocity.raw() is not None and self.delay.raw() is None:
            self._written(VELOCITY_KEY)

    @property
    def active(self) -> bool:
        return self.delay is not None and self.velocity is not None

    def _written(self, key: str) -> None:
        source, target = (self.delay, self.velocity) if key == DELAY_KEY else (self.velocity, self.delay)
        assert source is not None and target is not None
        value = _number(source.edit.text())
        source.set_computed(False)
        if value is None or value <= 0:
            target.edit.setText("")
            target.set_computed(False)
            return
        # τ = 1 / (v·c) both ways: ns/m ↔ % of c
        other = delay_of_velocity(value) if key == VELOCITY_KEY else 100 * delay_of_velocity(100) / value
        target.edit.setText(f"{other:.4g}".replace(".", ","))
        name = "la velocidad de propagación" if key == VELOCITY_KEY else "el retardo nominal"
        target.set_computed(True, f"Calculado de {name}; escriba aquí para darlo usted")

    def computed_key(self) -> str | None:
        if not self.active:
            return None
        assert self.delay is not None and self.velocity is not None
        if self.delay.computed:
            return DELAY_KEY
        if self.velocity.computed:
            return VELOCITY_KEY
        return None

    def drop_computed(self, values: dict[str, Any]) -> dict[str, Any]:
        key = self.computed_key()
        return {k: v for k, v in values.items() if k != key}


class AttenuationSpecEditor(QWidget):
    """The specification of the attenuation of a group: by formula or by a table of bands, per a reference length."""

    changed = Signal()

    def __init__(self, specs: dict[str, FieldSpec], parent: QWidget | None = None):
        super().__init__(parent)
        self.specs = specs
        self.range: FrequencyRange | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        left = QWidget()
        form = QFormLayout(left)
        form.setContentsMargins(0, 0, 0, 0)
        self.mode = Segmented([(key, text[0].upper() + text[1:]) for key, text in SPEC_KINDS.items()])
        self.length = QComboBox()
        for option in specs["longitud_normalizacion_k"].options or list(LENGTH_UNITS):
            self.length.addItem(f"dB por {option}", option)
        self.k1, self.k2 = QLineEdit(), QLineEdit()
        self.k1.setPlaceholderText("dB por la longitud de referencia, término en √f")
        self.k2.setPlaceholderText("dB por la longitud de referencia, término en f")
        self.frequency_unit = QComboBox()
        for option in specs["unidad_frecuencia_k"].options or list(FREQUENCY_UNITS):
            self.frequency_unit.addItem(option, option)
        self.frequency_unit.setCurrentIndex(max(self.frequency_unit.findData("GHz"), 0))
        self.formula = QLabel()
        self.formula.setStyleSheet(f"color: {style.PRIMARY.name()}; font-family: monospace;")
        self.formula.setWordWrap(True)
        self.formula_box = QWidget()
        formula_form = QFormLayout(self.formula_box)
        formula_form.setContentsMargins(0, 0, 0, 0)
        formula_form.addRow("K1 (término en √f)", self.k1)
        formula_form.addRow("K2 (término en f)", self.k2)
        formula_form.addRow("Unidad de f", self.frequency_unit)
        formula_form.addRow("", self.formula)
        self.table = BandsTable(specs["atenuacion_bandas"], None, value_title="Atenuación máx. (dB/m)")
        self.table.setMinimumHeight(170)
        self.problem = QLabel()
        self.problem.setWordWrap(True)
        self.problem.setStyleSheet(f"color: {style.ERROR.name()};")
        form.addRow("Se da", self.mode)
        form.addRow("Por unidad de longitud", self.length)
        form.addRow(self.formula_box)
        form.addRow(self.table)
        form.addRow(self.problem)
        self.plot = pg.PlotWidget(background="w")
        self.plot.setMinimumSize(320, 240)
        self.plot.showGrid(x=True, y=True, alpha=0.25)
        self.plot.setLabel("bottom", "Frecuencia (GHz)")
        self.plot.setMenuEnabled(False)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.getAxis("left").enableAutoSIPrefix(False)  # dB/m as they are, not «×0.001»
        self.plot.getAxis("bottom").enableAutoSIPrefix(False)
        layout.addWidget(left, 3)
        layout.addWidget(self.plot, 2)
        self.mode.changed.connect(lambda _k: self._mode_changed())
        for edit in (self.k1, self.k2):
            edit.textEdited.connect(lambda _t: self._update())
        self.length.currentIndexChanged.connect(lambda _i: self._update())
        self.frequency_unit.currentIndexChanged.connect(lambda _i: self._update())
        self.table.changed.connect(self._update)
        self._mode_changed()

    # ── values ─────────────────────────────────────────────────────────────
    def set_values(self, values: dict[str, Any]) -> None:
        kind = values.get("tipo_especificacion")
        if kind not in SPEC_KINDS:
            kind = "tabla" if values.get("atenuacion_bandas") is not None and values.get("k1_atenuacion") is None and values.get("k2_atenuacion") is None else "formula"
        self.mode.set_value(kind)
        self.length.setCurrentIndex(max(self.length.findData(values.get("longitud_normalizacion_k") or "1 m"), 0))
        self.k1.setText(_text(values.get("k1_atenuacion")))
        self.k2.setText(_text(values.get("k2_atenuacion")))
        if values.get("unidad_frecuencia_k"):
            self.frequency_unit.setCurrentIndex(max(self.frequency_unit.findData(values["unidad_frecuencia_k"]), 0))
        bands = values.get("atenuacion_bandas")
        try:
            self.table.load(BandValues.parse(bands) if bands is not None else None)
        except ValueError:
            self.table.load(None)
        self._mode_changed()

    def set_range(self, frequency_range: FrequencyRange | None) -> None:
        self.range = frequency_range
        self._update()

    def values(self) -> dict[str, Any]:
        """The fields of the specification (``FieldError`` if they are not valid); empty, without specification."""
        kind = self.mode.value()
        if kind == "tabla":
            bands = self.table.bands()
            if bands is None:
                return {}
            return {"tipo_especificacion": "tabla", "longitud_normalizacion_k": self.length.currentData(), "atenuacion_bandas": bands.to_yaml()}
        k1, k2 = self.k1.text().strip(), self.k2.text().strip()
        if not k1 and not k2:
            return {}
        values: dict[str, Any] = {"tipo_especificacion": "formula", "longitud_normalizacion_k": self.length.currentData(), "unidad_frecuencia_k": self.frequency_unit.currentData()}
        for key, text in (("k1_atenuacion", k1), ("k2_atenuacion", k2)):
            if text:
                values[key] = coerce(self.specs[key], text)
        return values

    def specification(self, length_m: float = 1.0) -> CableSpecification | None:
        """The specification for a cable of ``length_m`` (``None`` if it is not complete or valid)."""
        try:
            values = self.values()
        except FieldError:
            return None
        if not values:
            return None
        spec = cable_specification({**values, "longitud_m": length_m}, 0.0, None, None)
        return spec if spec is not None and spec.has_attenuation else None

    # ── view ───────────────────────────────────────────────────────────────
    def _mode_changed(self) -> None:
        table = self.mode.value() == "tabla"
        self.formula_box.setVisible(not table)
        self.table.setVisible(table)
        self._update()

    def _update(self) -> None:
        unit = per_length(self.length.currentData())
        self.table.set_value_title(f"Atenuación máx. (dB/{unit})")
        self.problem.setText("")
        try:
            self.values()
        except FieldError as exc:
            self.problem.setText(str(exc))
        reference = LENGTH_UNITS.get(self.length.currentData() or "1 m", 1.0)
        spec = self.specification(reference)  # the attenuation of one reference length: dB per «ud»
        if self.mode.value() == "formula":
            self.formula.setText(
                f"A = {self.k1.text() or '0'}·√f + {self.k2.text() or '0'}·f  dB/{unit}, f en {self.frequency_unit.currentData()}"
            )
        self.plot.clear()
        self.plot.setLabel("left", f"Atenuación (dB/{unit})")
        if spec is None:
            return
        top = self.range.stop if self.range is not None and self.range.stop > 0 else (max(spec.attenuation_bands.limits, default=18e9) if spec.uses_table and spec.attenuation_bands else 18e9)
        f = np.linspace(0.0, top, 601)
        values = spec.nominal_attenuation(f)
        keep = np.isfinite(values)
        pen = pg.mkPen(style.ACCENT.name(), width=2)
        self.plot.plot(f[keep] / 1e9, values[keep], pen=pen, fillLevel=0, brush=pg.mkBrush(43, 123, 185, 30))
        self.changed.emit()


class CableNominalCard(QWidget):
    """The nominal values of a cable of a length: attenuation at 1 GHz and at the top of its range, and τ₀."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.text)

    def update_values(self, fields: dict[str, Any], frequency_range: FrequencyRange | None = None) -> None:
        length = fields.get("longitud_m")
        try:
            length = float(length) if length is not None else None
        except (TypeError, ValueError):
            length = None
        if length is None or length <= 0:
            self.text.setText(f"<span style='color:{MUTED}'>Con la longitud del cable se ven aquí su atenuación y su retardo nominales.</span>")
            return
        rows = []
        spec = cable_specification({**fields, "longitud_m": length}, 0.0, None, None)
        if spec is not None and spec.has_attenuation:
            top = frequency_range.stop if frequency_range is not None and frequency_range.stop > 0 else 18e9
            for f in (1e9, top) if top > 1e9 else (top,):
                value = float(spec.nominal_attenuation(np.array([f]))[0])
                if math.isfinite(value):
                    rows.append((f"Atenuación nominal a {format_frequency(f)}", f"{value:.3f} dB"))
        else:
            rows.append(("Atenuación nominal", "— (el grupo no tiene especificación de atenuación)"))
        delay = cable_delay({**fields, "longitud_m": length})
        if delay is not None:
            rows.append(("Retardo nominal τ₀", f"{delay.nominal_ns:.3f} ns ({delay.per_metre_ns:.4g} ns/m × {length:g} m)"))
        bend = fields.get("radio_curvatura_dinamico_mm")
        if bend is not None:
            rows.append(("Radio de curvatura al conectarlo", f"{float(bend):g} mm"))
        self.text.setText("".join(f"<b>{html.escape(k)}:</b> {html.escape(v)}<br>" for k, v in rows))


def _spin(minimum: float, maximum: float, decimals: int, suffix: str, empty: str) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(minimum, maximum)
    spin.setDecimals(decimals)
    spin.setSingleStep(0.1)
    spin.setSuffix(suffix)
    spin.setSpecialValueText(empty)
    spin.setValue(spin.minimum())  # the minimum (special text): no tolerance
    return spin


class CableTolerancesEditor(QWidget):
    """The acceptance criteria of a coaxial cable on its specification («ud»: its reference length)."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None, empty: str = "— (sin tolerancia)"):
        super().__init__(parent)
        self.length_unit = "1 m"
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.form = form
        self.il_tolerance = _spin(-0.001, 100.0, 3, "", empty)
        self.il_tolerance.setToolTip("Pérdidas de inserción máximas = atenuación nominal A(f) + esta tolerancia")
        self.il_unit = Segmented([("dB", "dB"), ("dB/ud", "dB/m")])
        self.vswr_tolerance = _spin(-0.1, 1000.0, 1, " %", empty)
        self.vswr_tolerance.setToolTip("VSWR máximo = VSWR del cable ensamblado (suma lineal de las reflexiones de sus conectores) · (1 + tolerancia)")
        self.vswr_on = QComboBox()
        for key, text in VSWR_TOLERANCE_ON.items():
            self.vswr_on.addItem(text[0].upper() + text[1:], key)
        self.vswr_on.setToolTip("Sobre el VSWR del cable ensamblado (lo habitual del laboratorio) o sobre el de cada conector, antes de sumar las reflexiones")
        self.delay_tolerance = _spin(-0.001, 1000.0, 3, "", empty)
        self.delay_tolerance.setToolTip("Retardo de grupo admitido: el nominal τ₀ (retardo por metro × longitud) ± esta tolerancia, punto a punto")
        self.delay_unit = Segmented([("ns", "ns"), ("ns/ud", "ns/m")])
        il_row = QHBoxLayout()
        il_row.addWidget(self.il_tolerance, 1)
        il_row.addWidget(self.il_unit)
        delay_row = QHBoxLayout()
        delay_row.addWidget(self.delay_tolerance, 1)
        delay_row.addWidget(self.delay_unit)
        self.il_label = QLabel("Pérdida de inserción: +")
        self.vswr_label = QLabel("VSWR: +")
        self.vswr_on_label = QLabel("Tolerancia del VSWR")
        self.delay_label = QLabel("Retardo de grupo: ±")
        form.addRow(self.il_label, il_row)
        form.addRow(self.vswr_label, self.vswr_tolerance)
        form.addRow(self.vswr_on_label, self.vswr_on)
        form.addRow(self.delay_label, delay_row)
        self.formulas = QLabel()
        self.formulas.setWordWrap(True)
        self.formulas.setStyleSheet(f"color: {MUTED}; font-family: monospace;")
        form.addRow(self.formulas)
        for spin in (self.il_tolerance, self.vswr_tolerance, self.delay_tolerance):
            spin.valueChanged.connect(self._changed)
        for segmented in (self.il_unit, self.delay_unit):
            segmented.changed.connect(lambda _k: self._changed())
        self.vswr_on.currentIndexChanged.connect(lambda _i: self._changed())
        self._changed()

    def set_length_unit(self, unit: str | None) -> None:
        """«ud»: the reference length of the specification of the cable (the metre without one)."""
        self.length_unit = unit if unit in LENGTH_UNITS else "1 m"
        self.il_unit.set_text("dB/ud", f"dB/{per_length(self.length_unit)}")
        self.delay_unit.set_text("ns/ud", f"ns/{per_length(self.length_unit)}")
        self._changed()

    def set_reflection(self, shown: bool) -> None:
        """The VSWR rows only where the reflection is measured (not in a transmission test)."""
        for widget in (self.vswr_tolerance, self.vswr_on):
            self.form.setRowVisible(widget, shown)

    @staticmethod
    def _value(spin: QDoubleSpinBox) -> float | None:
        return spin.value() if spin.value() > spin.minimum() else None

    def load(self, tolerances: CableTolerances | dict | None) -> None:
        if isinstance(tolerances, dict):
            tolerances = CableTolerances.model_validate(tolerances)
        tolerances = tolerances or CableTolerances()
        for spin, value in (
            (self.il_tolerance, tolerances.insertion_loss_db),
            (self.vswr_tolerance, tolerances.vswr_pct),
            (self.delay_tolerance, tolerances.group_delay),
        ):
            spin.setValue(spin.minimum() if value is None else value)
        self.il_unit.set_value(tolerances.insertion_loss_unit)
        self.delay_unit.set_value(tolerances.group_delay_unit)
        self.vswr_on.setCurrentIndex(max(self.vswr_on.findData(tolerances.vswr_on), 0))
        self._changed()

    def values(self) -> dict[str, Any]:
        """The tolerances given, in the keys of the YAML (``tolerancias_cable``), without the defaults of the units."""
        values: dict[str, Any] = {}
        il, vswr, delay = (self._value(spin) for spin in (self.il_tolerance, self.vswr_tolerance, self.delay_tolerance))
        if il is not None:
            values["perdidas_insercion_db"] = il
            if self.il_unit.value() != "dB":
                values["perdidas_insercion_unidad"] = self.il_unit.value()
        if vswr is not None:
            values["vswr_pct"] = vswr
        if delay is not None:
            values["retardo_grupo"] = delay
            if self.delay_unit.value() != "ns":
                values["retardo_grupo_unidad"] = self.delay_unit.value()
        return values

    def _changed(self, *_args: Any) -> None:
        unit = per_length(self.length_unit)
        il, delay = self._value(self.il_tolerance), self._value(self.delay_tolerance)
        lines = []
        if il is not None:
            lines.append(f"IL máx(f) = (A(f) + {il:g} dB/{unit})·L" if self.il_unit.value() == "dB/ud" else f"IL máx(f) = A(f)·L + {il:g} dB")
        if delay is not None:
            tolerance = f"{delay:g} ns/{unit} · L" if self.delay_unit.value() == "ns/ud" else f"{delay:g} ns"
            lines.append(f"|τ(f) − τ₀| ≤ {tolerance}, τ₀ = retardo nominal · L")
        self.formulas.setText("\n".join(lines))
        self.formulas.setVisible(bool(lines))
        self.changed.emit()
