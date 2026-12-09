"""The specification of a directional coupler by frequency bands, in one table (``docs/20``).

Each row is a band: from the end of the previous one up to its frequency
«Hasta» (the last may have none: up to any frequency); each column, a value of
the datasheet (minimum and maximum coupling, maximum insertion loss, minimum
directivity…). An empty cell: the manufacturer does not declare that value in
that band. The coupling is given either as its minimum and maximum or as the
nominal coupling ± a tolerance (0.18): the other columns are hidden and not
kept. It is written to the fields of the category (``numero_bandas``):
a column with the same value in every band is a single number; consecutive
bands with the same value are joined.

* The model (``ModelDialog``) edits its specification here.
* A unit of the inventory or an EUT (``CouplerSpecCard``) shows that of its
  model and can have its own tolerances, other than those of the manufacturer:
  then the certificate says so in a comment (``procedures/conformity.py``).

An attenuator (0.19, ``docs/21``) has the same table with its own columns
(``ATTENUATOR``: tolerances − and + of the attenuation, the flatness added to
them, the maximum VSWR): a ``SpecProfile`` per category. Since 0.20 its
attenuation is only the nominal with its tolerances (no minimum and maximum: one
way, without the selector) and the frequency of the nominal attenuation goes in
the card, beside the nominal.

A JIG of calibration of current probes (0.22, ``docs/22``) has it too, without a
nominal value (``JIG``: the maximum VSWR of its ports and, optional, the maximum
insertion loss of its thru). Every new category with values by bands goes here:
a profile and its table.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.fields import FieldError, FieldSpec, coerce
from calelektra.core.bands import BandValues, merge_limits
from calelektra.core.units import UnitError, format_frequency, parse_frequency
from calelektra.gui import style
from calelektra.gui.frequency_input import FrequencyDelegate, install_frequency_completion
from calelektra.gui.icons import icon
from calelektra.procedures.coupler import SPEC_FIELDS

COLUMNS: dict[str, str] = {  # short headings; the whole name of each value is their tooltip
    "acoplamiento_min_db": "Acopl. mín.\n(dB)",
    "acoplamiento_max_db": "Acopl. máx.\n(dB)",
    "tolerancia_acoplamiento_db": "Tol. acopl.\n± (dB)",
    "perdidas_insercion_max_db": "IL máx.\n(dB)",
    "directividad_min_db": "Direct. mín.\n(dB)",
    "aislamiento_min_db": "Aisl. mín.\n(dB)",
    "vswr_linea_principal_max": "VSWR máx.\nlínea principal",
    "vswr_acoplados_max": "VSWR máx.\nlíneas acopladas",
}
NAMES: dict[str, str] = {
    "acoplamiento_min_db": "Acoplamiento mínimo (dB)",
    "acoplamiento_max_db": "Acoplamiento máximo (dB)",
    "tolerancia_acoplamiento_db": "Tolerancia del acoplamiento sobre el nominal, ± (dB)",
    "perdidas_insercion_max_db": "Pérdida de inserción máxima de la línea principal (dB)",
    "directividad_min_db": "Directividad mínima (dB)",
    "aislamiento_min_db": "Aislamiento mínimo (dB); vacío: acoplamiento mínimo + directividad mínima",
    "vswr_linea_principal_max": "VSWR máximo de la línea principal (In, Out)",
    "vswr_acoplados_max": "VSWR máximo de las líneas acopladas (Coupl. Fwd, Coupl. Rev)",
}
SPEC_KEYS = tuple(key for key in COLUMNS if key in SPEC_FIELDS)
NOMINAL = "acoplamiento_nominal_db"
TABLE_KEYS = (NOMINAL, *SPEC_KEYS)  # what the table edits (the forms of the fields leave them out)
COUPLING_MODES = {"minmax": "Mínimo y máximo", "nominal": "Nominal ± tolerancia"}
MODE_KEYS = {"minmax": ("acoplamiento_min_db", "acoplamiento_max_db"), "nominal": ("tolerancia_acoplamiento_db",)}


@dataclass(frozen=True)
class SpecProfile:
    """The table of the specification of a category: its columns, its nominal value and its two ways."""

    category: str
    nominal: str | None  # the key of the nominal value (None: the profile has none, a JIG)
    quantity: str  # «Acoplamiento», «Atenuación»: the label of the way
    nominal_name: str  # «Acoplamiento nominal»
    columns: Mapping[str, str]
    names: Mapping[str, str]
    modes: Mapping[str, str]
    mode_keys: Mapping[str, tuple[str, ...]]
    default_mode: str = "minmax"
    nominal_tip: str = ""
    nominal_frequency: str | None = None  # the key of the frequency of the nominal value (an attenuator)
    own_label: str = "Tolerancias propias de este equipo (distintas de las del fabricante)"
    own_note: str = (
        "Se evalúa con ellas en lugar de las del modelo (y de las de la plantilla de ensayo), y el certificado lo dice en "
        "un comentario: «Para la evaluación del cumplimiento de los criterios de aceptación, en el rango de frecuencia "
        "de …, se ha tenido en cuenta una tolerancia de … sobre el …, distinta a la declarada por el fabricante»."
    )

    @property
    def spec_keys(self) -> tuple[str, ...]:
        return tuple(self.columns)

    @property
    def table_keys(self) -> tuple[str, ...]:
        """What the table edits (the forms of the fields leave them out)."""
        nominal = (self.nominal,) if self.nominal else ()
        return (*nominal, *((self.nominal_frequency,) if self.nominal_frequency else ()), *self.spec_keys)

    @property
    def single_mode(self) -> bool:
        return len(self.modes) == 1

    def mode_of(self, values: Mapping[str, Any]) -> str:
        """«nominal» when the quantity is the nominal with its tolerances (without minimum nor maximum)."""
        if self.single_mode:
            return next(iter(self.modes))
        given = {key for key, value in values.items() if value not in (None, "")}
        if given & set(self.mode_keys["minmax"]):
            return "minmax"
        if given & set(self.mode_keys["nominal"]):
            return "nominal"
        return self.default_mode


COUPLER = SpecProfile(
    "acoplador", NOMINAL, "Acoplamiento", "Acoplamiento nominal", COLUMNS, NAMES, COUPLING_MODES, MODE_KEYS,
    nominal_tip="Acoplamiento nominal del modelo (dB): con la tolerancia, la ventana del acoplamiento",
)
ATTENUATOR = SpecProfile(
    "atenuador",
    "atenuacion_nominal_db",
    "Atenuación",
    "Atenuación nominal",
    {
        "tolerancia_atenuacion_inferior_db": "Tol. −\n(dB)",
        "tolerancia_atenuacion_superior_db": "Tol. +\n(dB)",
        "planitud_max_db": "Planitud ±\n(dB)",
        "vswr_max": "VSWR máx.\n(puertos 1 y 2)",
    },
    {
        "tolerancia_atenuacion_inferior_db": "Tolerancia de la atenuación por debajo de la nominal, − (dB)",
        "tolerancia_atenuacion_superior_db": "Tolerancia de la atenuación por encima de la nominal, + (dB); vacía: la −",
        "planitud_max_db": "Planitud de la banda (la variación de la atenuación dividida por 2, dB): se suma a la tolerancia en su banda",
        "vswr_max": "VSWR máximo de los puertos 1 y 2",
    },
    {"nominal": "Nominal y tolerancias (−, +)"},
    {"minmax": (), "nominal": ("tolerancia_atenuacion_inferior_db", "tolerancia_atenuacion_superior_db")},
    default_mode="nominal",
    nominal_tip="Atenuación nominal del modelo (dB): con sus tolerancias y la planitud, la ventana de la atenuación",
    nominal_frequency="frecuencia_atenuacion_nominal",
)
JIG = SpecProfile(
    "jig",
    None,
    "Límites",
    "",
    {"vswr_max": "VSWR máx.\n(puertos A y B)", "perdidas_insercion_max_db": "IL máx. del thru\n(dB, opcional)"},
    {
        "vswr_max": "VSWR máximo de los puertos A y B del JIG: el ensayo de una sonda lo comprueba antes de colocarla",
        "perdidas_insercion_max_db": "Pérdida de inserción máxima del thru del JIG (dB): opcional, solo para el certificado del JIG",
    },
    {"max": "Valores máximos"},
    {"minmax": (), "nominal": ()},
    default_mode="max",
    own_label="Límites propios de este JIG (distintos de los del fabricante)",
    own_note="Se comprueba con ellos en lugar de con los del modelo: su VSWR en el ensayo de una sonda y, en su propio certificado, también la pérdida de inserción.",
)
ANTENNA = SpecProfile(  # 0.23: what the uncertainty budget needs of an antenna, by bands
    "antena",
    None,
    "Diagrama",
    "",
    {
        "ancho_haz_e_deg": "Haz −3 dB\nplano E (°)",
        "ancho_haz_h_deg": "Haz −3 dB\nplano H (°)",
        "centro_fase_m": "Centro de fase\nΔ (m)",
        "incertidumbre_centro_fase_m": "± posición del\ncentro de fase (m)",
    },
    {
        "ancho_haz_e_deg": "Ancho de haz a −3 dB en el plano E (°): el apuntamiento y la altura se llevan a dB con él",
        "ancho_haz_h_deg": "Ancho de haz a −3 dB en el plano H (°); vacío o 360, omnidireccional (bicónicas, dipolos)",
        "centro_fase_m": "Bocinas: distancia del centro de fase detrás de la apertura (m), para la distancia entre centros de fase",
        "incertidumbre_centro_fase_m": "Semiintervalo de la posición del centro de fase (m, rectangular); vacío, el típico de su tipo",
    },
    {"valores": "Valores por bandas"},
    {"minmax": (), "nominal": ()},
    default_mode="valores",
    own_label="Diagrama y centro de fase propios de esta antena (distintos de los del modelo)",
    own_note="El presupuesto de incertidumbre usa estos valores en lugar de los del modelo.",
)
PROFILES = {profile.category: profile for profile in (COUPLER, ATTENUATOR, JIG, ANTENNA)}


def profile_of(category_id: str | None) -> SpecProfile | None:
    """The table of the specification by bands of a category (None: it has none)."""
    return PROFILES.get(str(category_id))


def coupling_mode(values: Mapping[str, Any], profile: SpecProfile | None = None) -> str:
    """«nominal» when the coupling (the attenuation) is the nominal ± a tolerance (without minimum nor maximum), else «minmax»."""
    return (profile or COUPLER).mode_of(values)


FROM, UP_TO = 0, 1
FIRST_VALUE = 2


def _text(value: float) -> str:
    return f"{value:g}".replace(".", ",") if math.isfinite(value) else ""


def _parse(value: Any) -> BandValues | None:
    if value is None or value == "":
        return None
    try:
        return BandValues.parse(value.to_yaml() if hasattr(value, "to_yaml") else value)
    except ValueError:
        return None


def specification_rows(values: Mapping[str, Any], keys: tuple[str, ...] = SPEC_KEYS) -> list[tuple[float | None, dict[str, float]]]:
    """The bands of the table: the edges of every value; ``(upper or None, key → value or NaN)``."""
    bands = {key: item for key in keys if (item := _parse(values.get(key))) is not None}
    edges = merge_limits(*bands.values())
    open_end = not edges or any(not item.is_single and item.bands[-1][0] is None for item in bands.values())
    uppers: list[float | None] = list(edges) + ([None] if open_end else [])
    rows = []
    for upper in uppers:
        probe = upper if upper is not None else (edges[-1] * 2 if edges else 1.0)
        rows.append((upper, {key: float(item.at([probe])[0]) for key, item in bands.items()}))
    return rows


def same_values(a: Any, b: Any) -> bool:
    """Whether two values by bands give the same value at every frequency up to their last edge."""
    first, second = _parse(a), _parse(b)
    if first is None or second is None:
        return first is None and second is None
    edges = merge_limits(first, second)
    if not edges:
        return math.isclose(first.values[0], second.values[0], rel_tol=1e-9)
    probes = [edges[0] / 2, *edges, *((x + y) / 2 for x, y in zip(edges, edges[1:]))]
    if first.bands[-1][0] is None and second.bands[-1][0] is None:
        probes.append(edges[-1] * 2)
    x, y = first.at(probes), second.at(probes)
    return bool(np.all((np.isnan(x) & np.isnan(y)) | np.isclose(x, y, rtol=1e-9)))


class CouplerSpecTable(QWidget):
    """The bands of the specification of a coupler (or an attenuator): «Desde», «Hasta» and a column per value."""

    changed = Signal()

    def __init__(
        self, specs: Mapping[str, FieldSpec] | None = None, editable: bool = True, parent: QWidget | None = None, profile: SpecProfile = COUPLER,
    ):
        super().__init__(parent)
        self.profile = profile
        self.specs = dict(specs or {})
        self.keys = [key for key in profile.spec_keys if not self.specs or key in self.specs]
        self.editable = editable
        self.start: float | None = None  # the first band starts there (the range of the coupler)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        coupling = QHBoxLayout()
        mode_label = QLabel(f"{profile.quantity}:")
        coupling.addWidget(mode_label)
        self.coupling_mode = QComboBox()
        for key, text in profile.modes.items():
            self.coupling_mode.addItem(text, key)
        self.coupling_mode.setToolTip("O el mínimo y el máximo, o el nominal con su tolerancia: no las dos cosas")
        self.coupling_mode.setEnabled(editable)
        self.coupling_mode.currentIndexChanged.connect(lambda _i: self._mode_changed())
        self.nominal = QLineEdit()
        self.nominal.setPlaceholderText("p. ej. 35")
        self.nominal.setMaximumWidth(90)
        self.nominal.setReadOnly(not editable)
        self.nominal.setToolTip(profile.nominal_tip)
        self.nominal.textEdited.connect(lambda _t: self.changed.emit())
        coupling.addWidget(self.coupling_mode)
        coupling.addSpacing(16)
        nominal_label = QLabel(f"{profile.nominal_name} (dB):" if profile.single_mode else "Nominal (dB):")
        coupling.addWidget(nominal_label)
        coupling.addWidget(self.nominal)
        if profile.nominal is None:  # a JIG: only the values by bands
            nominal_label.setVisible(False)
            self.nominal.setVisible(False)
        self.nominal_frequency: QLineEdit | None = None
        if profile.nominal_frequency:  # an attenuator: the frequency of its nominal attenuation, beside it
            self.nominal_frequency = QLineEdit()
            self.nominal_frequency.setPlaceholderText("p. ej. 10 MHz")
            self.nominal_frequency.setMaximumWidth(120)
            self.nominal_frequency.setReadOnly(not editable)
            self.nominal_frequency.setToolTip("Si la hoja da la atenuación nominal en una frecuencia («nominal a 10 MHz»): informativa")
            install_frequency_completion(self.nominal_frequency)
            self.nominal_frequency.textEdited.connect(lambda _t: self.changed.emit())
            coupling.addSpacing(16)
            coupling.addWidget(QLabel("a la frecuencia:"))
            coupling.addWidget(self.nominal_frequency)
        if profile.single_mode:  # one way: no selector
            mode_label.setVisible(False)
            self.coupling_mode.setVisible(False)
        coupling.addStretch(1)
        layout.addLayout(coupling)
        self.table = QTableWidget(0, FIRST_VALUE + len(self.keys))
        self.table.setHorizontalHeaderLabels(["Desde", "Hasta"] + [profile.columns[key] for key in self.keys])
        for index, key in enumerate(self.keys):
            self.table.horizontalHeaderItem(FIRST_VALUE + index).setToolTip(profile.names[key])
        self.table.setItemDelegateForColumn(UP_TO, FrequencyDelegate(self.table))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setMinimumHeight(44)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(150)
        self.table.cellChanged.connect(self._cell_changed)
        if not editable:
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table, 1)
        self.buttons = QWidget()
        row = QHBoxLayout(self.buttons)
        row.setContentsMargins(0, 0, 0, 0)
        add = QPushButton(icon("nuevo", style.PRIMARY.name()), "Añadir banda")
        add.clicked.connect(lambda: self.add_band())
        remove = QPushButton(icon("eliminar", style.ERROR.name()), "Quitar banda")
        remove.clicked.connect(self.remove_band)
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        self.buttons.setVisible(editable)
        layout.addWidget(self.buttons)
        self.add_band()
        self._mode_changed()

    # ── content ────────────────────────────────────────────────────────────
    @property
    def mode(self) -> str:
        return self.coupling_mode.currentData()

    def set_mode(self, mode: str) -> None:
        self.coupling_mode.setCurrentIndex(max(self.coupling_mode.findData(mode), 0))

    def _mode_changed(self) -> None:
        """Only the columns of the definition of the coupling (the attenuation) chosen."""
        hidden = self.profile.mode_keys["nominal" if self.mode == "minmax" else "minmax"]
        for index, key in enumerate(self.keys):
            self.table.setColumnHidden(FIRST_VALUE + index, key in hidden)
        self.changed.emit()

    def set_start(self, frequency: float | None) -> None:
        self.start = frequency
        self._update_starts()

    def load(self, values: Mapping[str, Any]) -> None:
        self.table.setRowCount(0)
        nominal = values.get(self.profile.nominal) if self.profile.nominal else None
        self.nominal.setText(_text(float(nominal)) if isinstance(nominal, (int, float)) else ("" if nominal is None else str(nominal)))
        if self.nominal_frequency is not None:
            frequency = values.get(self.profile.nominal_frequency)
            if isinstance(frequency, (int, float)):
                frequency = format_frequency(float(frequency))
            self.nominal_frequency.setText("" if frequency is None else str(frequency))
        self.coupling_mode.blockSignals(True)
        self.set_mode(self.profile.mode_of(values))
        self.coupling_mode.blockSignals(False)
        for upper, cells in specification_rows(values, tuple(self.keys)):
            self.add_band(format_frequency(upper) if upper is not None else "", {key: _text(value) for key, value in cells.items()})
        if not self.table.rowCount():
            self.add_band()
        self._mode_changed()

    def add_band(self, upper: str = "", cells: Mapping[str, str] | None = None) -> None:
        self.table.blockSignals(True)
        row = self.table.rowCount()
        self.table.insertRow(row)
        start = QTableWidgetItem()
        start.setFlags(start.flags() & ~Qt.ItemFlag.ItemIsEditable)
        start.setForeground(QColor(style.MUTED))
        self.table.setItem(row, FROM, start)
        self.table.setItem(row, UP_TO, self._item(upper))
        for index, key in enumerate(self.keys):
            self.table.setItem(row, FIRST_VALUE + index, self._item((cells or {}).get(key, "")))
        self.table.blockSignals(False)
        self._update_starts()
        self.changed.emit()

    def _item(self, text: str) -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if not self.editable:
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if not text:
                item.setText("—")
                item.setForeground(QColor(style.MUTED))
        return item

    def remove_band(self) -> None:
        if self.table.rowCount() <= 1:
            return
        row = self.table.currentRow()
        self.table.removeRow(row if row >= 0 else self.table.rowCount() - 1)
        self._update_starts()
        self.changed.emit()

    def _cell_changed(self, _row: int, column: int) -> None:
        if column == UP_TO:
            self._update_starts()
        self.changed.emit()

    def _update_starts(self) -> None:
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            previous = self.table.item(row - 1, UP_TO) if row else None
            text = previous.text().strip() if previous is not None else ""
            first = format_frequency(self.start) if self.start is not None else "inicio"
            self.table.item(row, FROM).setText(text if row else first)
        self.table.blockSignals(False)

    def cell(self, row: int, key: str) -> str:
        item = self.table.item(row, FIRST_VALUE + self.keys.index(key))
        text = item.text().strip() if item is not None else ""
        return "" if text == "—" else text

    def set_cell(self, row: int, key: str, text: str) -> None:
        self.table.item(row, FIRST_VALUE + self.keys.index(key)).setText(text)

    def set_upper(self, row: int, text: str) -> None:
        self.table.item(row, UP_TO).setText(text)

    # ── result ─────────────────────────────────────────────────────────────
    def uppers(self) -> list[float | None]:
        found: list[float | None] = []
        last = self.table.rowCount() - 1
        for row in range(self.table.rowCount()):
            text = self.table.item(row, UP_TO).text().strip()
            if not text:
                if row != last:
                    raise FieldError(f"la banda {row + 1} no dice hasta qué frecuencia llega («Hasta»)")
                found.append(None)
                continue
            try:
                found.append(parse_frequency(text))
            except UnitError as exc:
                raise FieldError(f"banda {row + 1}: {exc}") from exc
        limits = [upper for upper in found if upper is not None]
        if any(b <= a for a, b in zip(limits, limits[1:])):
            raise FieldError("las bandas van en orden de frecuencia creciente («Hasta»)")
        return found

    def nominal_value(self) -> float | None:
        text = self.nominal.text().strip()
        if not text:
            return None
        try:
            value = float(text.replace(",", "."))
        except ValueError as exc:
            raise FieldError(f"{self.profile.nominal_name}: «{text}» no es un número") from exc
        if value < 0:
            raise FieldError(f"{self.profile.nominal_name}: en dB positivos, como el fabricante")
        return value

    def values(self) -> dict[str, Any]:
        """Key → its value for the YAML (a number or bands), ``None`` if its column is empty (``FieldError``).

        The coupling: its minimum and maximum, or the nominal ± the tolerance (the columns of the other way are
        not kept); the nominal coupling is kept in both ways.
        """
        uppers = self.uppers()
        profile = self.profile
        found: dict[str, Any] = {profile.nominal: self.nominal_value()} if profile.nominal else {}
        if self.nominal_frequency is not None:
            text = self.nominal_frequency.text().strip()
            if text:
                try:
                    found[profile.nominal_frequency] = format_frequency(parse_frequency(text), decimal=".")
                except UnitError as exc:
                    raise FieldError(f"Frecuencia de la atenuación nominal: {exc}") from exc
            else:
                found[profile.nominal_frequency] = None
        hidden = profile.mode_keys["nominal" if self.mode == "minmax" else "minmax"]
        for key in self.keys:
            if key in hidden:
                found[key] = None
                continue
            numbers = []
            for row in range(self.table.rowCount()):
                text = self.cell(row, key)
                try:
                    numbers.append(float(text.replace(",", ".")) if text else math.nan)
                except ValueError as exc:
                    raise FieldError(f"«{profile.names[key]}», banda {row + 1}: «{text}» no es un número") from exc
            found[key] = self._column(key, uppers, numbers)
        if profile.nominal and self.mode == "nominal" and any(found.get(key) is not None for key in profile.mode_keys["nominal"]):
            if found[profile.nominal] is None:
                article = "la" if profile.nominal_name.startswith("Atenuación") else "el"
                raise FieldError(f"Con nominal ± tolerancia hace falta {article} {profile.nominal_name[:1].lower() + profile.nominal_name[1:]}")
        return found

    def _column(self, key: str, uppers: list[float | None], numbers: list[float]) -> Any:
        finite = [value for value in numbers if math.isfinite(value)]
        if not finite:
            return None
        if len(finite) == len(numbers) and all(math.isclose(value, finite[0], rel_tol=1e-12) for value in finite):
            value: Any = finite[0]
        else:
            bands: list[tuple[float | None, float]] = []
            for upper, number in zip(uppers, numbers):
                if bands and (bands[-1][1] == number or (math.isnan(bands[-1][1]) and math.isnan(number))):
                    bands[-1] = (upper, number)  # the same value: the band goes on
                else:
                    bands.append((upper, number))
            while bands and math.isnan(bands[-1][1]):
                bands.pop()
            value = BandValues(tuple(bands)).to_yaml()
        spec = self.specs.get(key)
        if spec is not None:
            try:
                coerce(spec, value)
            except FieldError as exc:
                raise FieldError(f"«{spec.label}»: {exc}") from exc
        return value


class CouplerSpecCard(QWidget):
    """The specification of the model of a coupler (to see) and, if wanted, the own tolerances of the equipment."""

    changed = Signal()

    def __init__(self, specs: Mapping[str, FieldSpec], parent: QWidget | None = None, profile: SpecProfile = COUPLER):
        super().__init__(parent)
        self.specs = specs
        self.profile = profile
        self.model_values: dict[str, Any] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.model_title = QLabel("<b>Parámetros RF del modelo</b> (especificación del fabricante)")
        layout.addWidget(self.model_title)
        self.model_table = CouplerSpecTable(specs, editable=False, profile=profile)
        layout.addWidget(self.model_table)
        self.own = QCheckBox(profile.own_label)
        self.own.toggled.connect(self._own_toggled)
        layout.addWidget(self.own)
        self.note = QLabel(profile.own_note)
        self.note.setObjectName("pageSubtitle")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.own_table = CouplerSpecTable(specs, editable=True, profile=profile)
        self.own_table.changed.connect(self.changed)
        layout.addWidget(self.own_table)
        self._own_toggled(False)

    def load(self, model_values: Mapping[str, Any], own_values: Mapping[str, Any], start: float | None = None) -> None:
        """``model_values``: those of the model (or its group); ``own_values``: those of the equipment."""
        keys = self.profile.table_keys
        self.model_values = {key: model_values.get(key) for key in keys}
        self.model_table.load(self.model_values)
        self.model_table.set_start(start)
        self.own_table.set_start(start)
        own = {key: value for key, value in own_values.items() if key in keys and value not in (None, "")}
        self.own.blockSignals(True)
        self.own.setChecked(bool(own))
        self.own.blockSignals(False)
        self.own_table.load({**self.model_values, **own})
        self.own_table.set_mode(self.profile.mode_of(self.model_values))  # the way of the model: the own values only change values
        self.own_table.coupling_mode.setEnabled(False)
        self._own_toggled(bool(own))

    def _own_toggled(self, on: bool) -> None:
        self.own_table.setVisible(on)
        self.note.setVisible(on)
        if on and not any(self._own_cells()):
            self.own_table.load(self.model_values)
        self.changed.emit()

    def _own_cells(self) -> list[str]:
        return [self.own_table.cell(row, key) for row in range(self.own_table.table.rowCount()) for key in self.own_table.keys]

    def values(self) -> dict[str, Any]:
        """The own values of the equipment: those that differ from the model (``None``: that of the model)."""
        if not self.own.isChecked():
            return {key: None for key in self.profile.table_keys}
        written = self.own_table.values()
        return {key: (None if same_values(value, self.model_values.get(key)) else value) for key, value in written.items()}
