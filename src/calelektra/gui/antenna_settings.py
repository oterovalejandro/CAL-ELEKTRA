"""The card «Calibración de antena» of the editor of test templates (0.23, ``docs/24``).

Standard and method, geometry (distance, height, polarization, near field, phase centres), the options of the ECSM,
the TEM cell and the loops, the meters of distance, height and angle (their components of uncertainty: they are not
in the inventory) and the uncertainty budget, row by row.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from calelektra.antennas.budget import ACTS_ON, DISTRIBUTIONS, ROW_KINDS, BudgetRow
from calelektra.antennas.defaults import METHODS, STANDARD_METHODS, STANDARDS, default_budget, default_meters
from calelektra.antennas.instruments import COMPONENT_KINDS, METERS, Meter, MeterComponent
from calelektra.antennas.settings import LOOP_FORMULAS, NEAR_FIELD, PHASE_CENTRE, AntennaSettings, default_distance
from calelektra.gui import style


def _spin(maximum: float, decimals: int, suffix: str, special: str | None = None, step: float = 0.1) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(0.0, maximum)
    box.setDecimals(decimals)
    box.setSingleStep(step)
    box.setSuffix(suffix)
    if special:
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


def _number(text: str) -> float | None:
    try:
        return float(text.replace(",", ".")) if text.strip() else None
    except ValueError:
        return None


def _parameters_text(parameters: dict) -> str:
    return "; ".join(f"{key}={value}" for key, value in parameters.items())


def _parameters(text: str) -> dict:
    values = {}
    for part in text.split(";"):
        key, _, value = part.partition("=")
        if key.strip() and value.strip():
            number = _number(value)
            values[key.strip()] = number if number is not None else value.strip()
    return values


SHORT_KINDS = {
    "valor": "Valor", "vna": "VNA", "desadaptacion": "Desadaptación", "distancia": "Distancia", "altura": "Altura",
    "apuntamiento": "Apuntamiento", "polarizacion": "Polarización", "centro_fase": "Centro de fase", "campo_cercano": "Campo cercano",
    "factor_patron": "F_a de la STA", "capacidad": "C_a", "altura_efectiva": "h_e", "septo": "Septo b",
    "distancia_cuadros": "Distancia L", "diametro_cuadros": "Diámetros", "corriente": "Corriente (S11)",
}  # fmt: skip


class MeterEditor(QWidget):
    """A meter: what it is and the table of its components (name, value, type, k)."""

    changed = Signal()
    COLUMNS = ("Componente", "Valor", "Tipo", "k")

    def __init__(self, unit: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.unit = unit
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        self.description = QLineEdit()
        self.description.setPlaceholderText("Qué es: «Medidor láser de distancia Leica D2»…")
        self.description.textChanged.connect(lambda _t: self.changed.emit())
        layout.addWidget(self.description)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels([f"{c} ({unit})" if c == "Valor" else c for c in self.COLUMNS])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.itemChanged.connect(lambda _i: self._update())
        layout.addWidget(self.table)
        buttons = QHBoxLayout()
        add, remove = QPushButton("Añadir componente"), QPushButton("Quitar")
        add.clicked.connect(lambda: self._add(MeterComponent(nombre="Nueva componente", valor=0.0, tipo="rectangular")))
        remove.clicked.connect(self._remove)
        self.total = QLabel()
        self.total.setObjectName("pageSubtitle")
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch(1)
        buttons.addWidget(self.total)
        layout.addLayout(buttons)

    def _add(self, component: MeterComponent) -> None:
        row = self.table.rowCount()
        self.table.blockSignals(True)
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(component.name))
        self.table.setItem(row, 1, QTableWidgetItem(f"{component.value:g}".replace(".", ",")))
        kind = _combo(COMPONENT_KINDS)
        _select(kind, component.kind)
        kind.currentIndexChanged.connect(lambda _i: self._update())
        self.table.setCellWidget(row, 2, kind)
        self.table.setItem(row, 3, QTableWidgetItem(f"{component.coverage:g}".replace(".", ",")))
        self.table.blockSignals(False)
        self._update()

    def _remove(self) -> None:
        rows = sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            self.table.removeRow(row)
        self._update()

    def load(self, meter: Meter) -> None:
        self.description.blockSignals(True)
        self.description.setText(meter.description)
        self.description.blockSignals(False)
        self.table.setRowCount(0)
        for component in meter.components:
            self._add(component)
        self._update(emit=False)

    def value(self) -> Meter:
        components = []
        for row in range(self.table.rowCount()):
            name = self.table.item(row, 0).text() if self.table.item(row, 0) else ""
            value = _number(self.table.item(row, 1).text() if self.table.item(row, 1) else "") or 0.0
            kind = self.table.cellWidget(row, 2).currentData()
            coverage = _number(self.table.item(row, 3).text() if self.table.item(row, 3) else "") or 2.0
            components.append(MeterComponent(nombre=name, valor=abs(value), tipo=kind, k=coverage if coverage > 0 else 2.0))
        return Meter(descripcion=self.description.text().strip(), componentes=components)

    def _update(self, emit: bool = True) -> None:
        try:
            u = self.value().standard
            self.total.setText(f"u = {u:.4g} {self.unit}".replace(".", ","))
        except (ValueError, AttributeError):
            self.total.setText("")
        if emit:
            self.changed.emit()


class BudgetEditor(QWidget):
    """The rows of the budget: active, source, kind, where it acts, value, distribution, k and parameters."""

    changed = Signal()
    COLUMNS = ("Activa", "Fuente", "Tipo", "Actúa en", "Valor (dB)", "Distribución", "k", "Parámetros")

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.ids: list[str] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.itemChanged.connect(lambda _i: self.changed.emit())
        self.table.setMinimumHeight(260)
        layout.addWidget(self.table)
        buttons = QHBoxLayout()
        self.add_button, self.remove_button, self.reset_button = QPushButton("Añadir fuente"), QPushButton("Quitar"), QPushButton("Por defecto del método")
        self.add_button.setToolTip("Una fuente con un valor del laboratorio (dB y su distribución)")
        self.reset_button.setToolTip("Las filas por defecto del método y del tipo de antena del EUT (antennas/defaults.py)")
        self.add_button.clicked.connect(lambda: self._add(BudgetRow(id=self._new_id(), nombre="Nueva fuente", tipo="valor", actua_en="fa", valor=0.0)))
        self.remove_button.clicked.connect(self._remove)
        for button in (self.add_button, self.remove_button, self.reset_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _new_id(self) -> str:
        index = 1
        while f"fuente_{index}" in self.ids:
            index += 1
        return f"fuente_{index}"

    def _add(self, row: BudgetRow) -> None:
        index = self.table.rowCount()
        self.table.blockSignals(True)
        self.table.insertRow(index)
        self.ids.append(row.id)
        active = QTableWidgetItem()
        active.setFlags(active.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        active.setCheckState(Qt.CheckState.Checked if row.active else Qt.CheckState.Unchecked)
        self.table.setItem(index, 0, active)
        self.table.setItem(index, 1, QTableWidgetItem(row.name))
        kind = QTableWidgetItem(SHORT_KINDS.get(row.kind, row.kind))
        kind.setData(Qt.ItemDataRole.UserRole, row.kind)
        kind.setFlags(kind.flags() & ~Qt.ItemFlag.ItemIsEditable)
        kind.setToolTip(ROW_KINDS.get(row.kind, row.kind) + (": calculada con la medida, los medidores y las antenas" if row.kind != "valor" else ""))
        self.table.setItem(index, 2, kind)
        acts = _combo(ACTS_ON)
        _select(acts, row.acts_on)
        acts.setEnabled(row.kind == "valor")
        acts.currentIndexChanged.connect(lambda _i: self.changed.emit())
        self.table.setCellWidget(index, 3, acts)
        value = "" if row.value is None else f"{row.value:g}".replace(".", ",")
        self.table.setItem(index, 4, QTableWidgetItem(value))
        distribution = _combo(DISTRIBUTIONS)
        _select(distribution, row.distribution)
        distribution.currentIndexChanged.connect(lambda _i: self.changed.emit())
        self.table.setCellWidget(index, 5, distribution)
        self.table.setItem(index, 6, QTableWidgetItem(f"{row.coverage:g}".replace(".", ",")))
        self.table.setItem(index, 7, QTableWidgetItem(_parameters_text(row.parameters)))
        self.table.blockSignals(False)
        self.changed.emit()

    def _remove(self) -> None:
        rows = sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            self.table.removeRow(row)
            del self.ids[row]
        self.changed.emit()

    def load(self, rows: list[BudgetRow]) -> None:
        self.table.setRowCount(0)
        self.ids = []
        for row in rows:
            self._add(row)

    def rows(self) -> list[BudgetRow]:
        rows = []
        for index in range(self.table.rowCount()):
            kind = self.table.item(index, 2).data(Qt.ItemDataRole.UserRole)
            value = _number(self.table.item(index, 4).text() if self.table.item(index, 4) else "")
            coverage = _number(self.table.item(index, 6).text() if self.table.item(index, 6) else "") or 1.0
            rows.append(
                BudgetRow(
                    id=self.ids[index],
                    nombre=self.table.item(index, 1).text(),
                    tipo=kind,
                    actua_en=self.table.cellWidget(index, 3).currentData(),
                    valor=None if value is None else abs(value),
                    distribucion=self.table.cellWidget(index, 5).currentData(),
                    k=coverage if coverage > 0 else 1.0,
                    parametros=_parameters(self.table.item(index, 7).text() if self.table.item(index, 7) else ""),
                    activa=self.table.item(index, 0).checkState() == Qt.CheckState.Checked,
                )
            )
        return rows


class AntennaSettingsCard(style.Card):
    """Settings of the calibration of an antenna (``antena`` of the test template)."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Calibración de antena", icon_name="veredicto", parent=parent)
        self.kind: str | None = None
        self._loading = False
        note = QLabel(
            "El método de la norma, la geometría del montaje y el presupuesto de incertidumbre del factor de antena. Los medidores "
            "de distancia, altura y ángulo no son del inventario: se describen por sus componentes de incertidumbre, que el "
            "presupuesto lleva a dB con la geometría del par y el diagrama de las antenas."
        )
        note.setObjectName("pageSubtitle")
        note.setWordWrap(True)
        self.body.addWidget(note)
        form = QFormLayout()
        self.standard = _combo(STANDARDS)
        self.method = QComboBox()
        self.distance = _spin(100.0, 3, " m", "la de la norma", 0.1)
        self.height = _spin(20.0, 2, " m", "—", 0.1)
        self.polarization = _combo({"V": "Vertical", "H": "Horizontal"})
        self.near_field = _combo(NEAR_FIELD)
        self.phase_centre = _combo(PHASE_CENTRE)
        self.lpda = QCheckBox("Corrección residual de la LPDA a 1 m (ARP958 D.1)")
        self.circular = QCheckBox("Antena circular para campos lineales (+3,01 dB)")
        self.capacitance = _spin(1000.0, 2, " pF", "la de la varilla (ec. 4)", 0.5)
        self.divider = QCheckBox("Antena ficticia con divisor de altura efectiva (G.2.6)")
        self.housing = _spin(2.0, 3, " m", "sin la carcasa", 0.01)
        self.septum = _spin(5.0, 4, " m", "—", 0.01)
        self.loop_formula = _combo(LOOP_FORMULAS)
        self.loop_distance = _spin(10.0, 3, " m", "1 m", 0.01)
        self.flux = QCheckBox("Resultados en dB(pT/µV) (B en lugar de H)")
        self.tolerance = _spin(20.0, 2, " dB", "ninguna", 0.1)  # 0.23.1: on that of the specification of the model
        self.tolerance.setToolTip(
            "Se suma a la tolerancia que declara el fabricante en la especificación del factor de antena del modelo (.afcal): "
            "límites AF ± (Unc + esta). Sin especificación del modelo el ensayo no evalúa pasa / falla."
        )
        self.rows: dict[str, tuple[QLabel, QWidget]] = {}
        for key, label, widget in (
            ("norma", "Norma", self.standard),
            ("metodo", "Método", self.method),
            ("distancia", "Distancia", self.distance),
            ("altura", "Altura de las antenas", self.height),
            ("polarizacion", "Polarización", self.polarization),
            ("campo_cercano", "Campo cercano", self.near_field),
            ("centro_fase", "Centro de fase", self.phase_centre),
            ("lpda", "", self.lpda),
            ("circular", "", self.circular),
            ("capacidad", "Capacidad C_a", self.capacitance),
            ("divisor", "", self.divider),
            ("carcasa", "Altura de la carcasa h_b", self.housing),
            ("septo", "Septo de la celda b", self.septum),
            ("formula", "Campo de los cuadros", self.loop_formula),
            ("distancia_cuadros", "Distancia entre cuadros", self.loop_distance),
            ("flujo", "", self.flux),
            ("tolerancia", "Tolerancia adicional del factor", self.tolerance),
        ):
            caption = QLabel(label)
            form.addRow(caption, widget)
            self.rows[key] = (caption, widget)
        self.body.addLayout(form)
        meters = QTabWidget()
        self.meters: dict[str, MeterEditor] = {}
        for key, (label, unit) in METERS.items():
            editor = MeterEditor(unit)
            editor.changed.connect(self._edited)
            meters.addTab(editor, label)
            self.meters[key] = editor
        self.body.addWidget(QLabel("<b>Medidores</b> (componentes de su incertidumbre)"))
        self.body.addWidget(meters)
        self.body.addWidget(QLabel("<b>Presupuesto de incertidumbre</b> (vacío o por defecto: el del método)"))
        self.budget = BudgetEditor()
        self.budget.changed.connect(self._edited)
        self.budget.reset_button.clicked.connect(self._default_budget)
        self.body.addWidget(self.budget)
        self.standard.currentIndexChanged.connect(self._standard_changed)
        self.method.currentIndexChanged.connect(self._method_changed)
        for widget in (self.polarization, self.near_field, self.phase_centre, self.loop_formula):
            widget.currentIndexChanged.connect(lambda _i: self._edited())
        for widget in (self.distance, self.height, self.capacitance, self.housing, self.septum, self.loop_distance, self.tolerance):
            widget.valueChanged.connect(lambda _v: self._edited())
        for widget in (self.lpda, self.circular, self.divider, self.flux):
            widget.toggled.connect(lambda _on: self._edited())
        self._standard_changed()

    # ── what is shown ──
    def _standard_changed(self) -> None:
        current = self.method.currentData()
        self.method.blockSignals(True)
        self.method.clear()
        for key in STANDARD_METHODS[self.standard.currentData()]:
            self.method.addItem(METHODS[key], key)
        _select(self.method, current)
        self.method.blockSignals(False)
        self._method_changed()

    def _method_changed(self) -> None:
        method, standard = self.method.currentData(), self.standard.currentData()
        radiated = method in ("tam", "sam", "identicas")
        visible = {
            "distancia": radiated, "altura": radiated, "polarizacion": radiated, "campo_cercano": radiated, "centro_fase": radiated,
            "lpda": radiated and standard == "arp958", "circular": radiated, "capacidad": method == "ecsm", "divisor": method == "ecsm",
            "carcasa": method == "ecsm", "septo": method == "celda_tem", "formula": method == "cuadros", "distancia_cuadros": method == "cuadros",
            "flujo": method in ("celda_tem", "cuadros"),
        }  # fmt: skip
        for key, (caption, widget) in self.rows.items():
            shown = visible.get(key, True)
            caption.setVisible(shown)
            widget.setVisible(shown)
        if radiated:
            self.distance.setSpecialValueText(f"la de la norma ({default_distance(standard, method, self.kind):g} m)".replace(".", ","))
        self._edited()

    def set_kind(self, kind: str | None) -> None:
        """The type of antenna of the EUT: the distance and the budget by default depend on it."""
        self.kind = kind
        self._method_changed()

    def _default_budget(self) -> None:
        self.budget.load(default_budget(self.method.currentData(), self.standard.currentData(), self.kind))

    def _edited(self) -> None:
        if not self._loading:
            self.changed.emit()

    # ── load and read ──
    def load(self, settings: AntennaSettings | None) -> None:
        settings = settings or AntennaSettings()
        self._loading = True
        _select(self.standard, settings.standard)
        self._standard_changed()
        _select(self.method, settings.method)
        self._method_changed()
        self.distance.setValue(settings.distance_m or 0.0)
        self.height.setValue(settings.height_m or 0.0)
        _select(self.polarization, settings.polarization)
        _select(self.near_field, settings.near_field)
        _select(self.phase_centre, settings.phase_centre)
        self.lpda.setChecked(settings.lpda_correction)
        self.circular.setChecked(settings.circular_to_linear)
        self.capacitance.setValue(settings.capacitance_pf or 0.0)
        self.divider.setChecked(settings.divider)
        self.housing.setValue(settings.housing_m)
        self.septum.setValue(settings.septum_m or 0.0)
        _select(self.loop_formula, settings.loop_formula)
        self.loop_distance.setValue(settings.loop_distance_m or 0.0)
        self.flux.setChecked(settings.flux_units)
        self.tolerance.setValue(settings.additional_tolerance_db)
        meters = {**default_meters(), **settings.meters}
        for key, editor in self.meters.items():
            editor.load(meters[key])
        self.budget.load(settings.budget)
        self._loading = False

    def values(self) -> AntennaSettings:
        return AntennaSettings(
            norma=self.standard.currentData(),
            metodo=self.method.currentData(),
            distancia_m=self.distance.value() or None,
            altura_m=self.height.value() or None,
            polarizacion=self.polarization.currentData(),
            campo_cercano=self.near_field.currentData(),
            centro_fase=self.phase_centre.currentData(),
            correccion_lpda=self.lpda.isChecked(),
            circular_a_lineal=self.circular.isChecked(),
            capacidad_pf=self.capacitance.value() or None,
            divisor=self.divider.isChecked(),
            altura_carcasa_m=self.housing.value(),
            septo_m=self.septum.value() or None,
            formula_cuadros=self.loop_formula.currentData(),
            distancia_cuadros_m=self.loop_distance.value() or None,
            unidades_b=self.flux.isChecked(),
            tolerancia_adicional_db=self.tolerance.value(),
            medidores={key: editor.value() for key, editor in self.meters.items()},
            presupuesto=self.budget.rows(),
        )
