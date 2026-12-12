"""Services: the equipment under calibration (EUT, by their LE reference) and their calibrations (``docs/18``).

The left tree lists the EUT and, under each one, its services (``AAAA_MM``: one per calibration month, the
reference of its document ``LE…_AAAA_MM``); the right side shows the identification of the EUT (the data of the
first page of the report), the service and its tests. From here a test is launched or imported in the service,
repeated with the same configuration, and the service is closed. The EUT never enter the inventory.
"""

from __future__ import annotations

import html
from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.fields import FieldError, resolve
from calelektra.catalog.library import Library, LibraryError
from calelektra.catalog.model import Eut
from calelektra.gui import style
from calelektra.gui.cable_widgets import CableNominalCard, CableTolerancesEditor
from calelektra.antennas.data import AntennaDataError
from calelektra.gui.antenna_factor import SPECIFICATION, AntennaFactorEditor
from calelektra.gui.coupler_spec import CouplerSpecCard, profile_of
from calelektra.gui.equipment_dialogs import (
    ANTENNA_CATEGORY,
    COUPLER_CATEGORY,
    antenna_unit,
    export_specifications_dialog,
    load_antenna_factor,
    load_impedance_curve,
    model_specification,
    range_start,
)
from calelektra.procedures.antenna_spec import CALIBRATED_FIELD as ANTENNA_FACTOR_FIELD
from calelektra.procedures.antenna_spec import REFERENCE_FIELD as ANTENNA_REFERENCE_FIELD
from calelektra.procedures.antenna_spec import SPEC_FIELD as ANTENNA_SPEC_FIELD
from calelektra.procedures.antenna_spec import (
    antenna_calibrations,
    calibration_reference,
    eut_spec_reference,
    load_spec,
    spec_from_calibration,
)
from calelektra.gui.field_form import FieldForm
from calelektra.gui.impedance_curve import ImpedanceCurveEditor
from calelektra.procedures.lisn_spec import REFERENCE_FIELD as LISN_REFERENCE_FIELD
from calelektra.procedures.lisn_spec import SPEC_FIELD as LISN_SPEC_FIELD
from calelektra.procedures.lisn_spec import curve_from_calibration, lisn_calibrations
from calelektra.procedures.lisn_spec import eut_spec_reference as lisn_eut_spec_reference
from calelektra.gui.icons import icon
from calelektra.procedures.specs import VERDICTS
from calelektra.services.model import LE_PATTERN, Service, period_of, valid_reference

CABLE_CATEGORIES = ("cable_coaxial", "cable")
TEST_COLUMNS = ["Ensayo", "Plantilla", "Hardware setup", "Inicio", "Estado", "Veredicto"]


LISN_CATEGORY = "lisn"
EUT_CURVE_NOTE = (
    "Los criterios de aceptación propios de este EUT: una curva de impedancia con sus tolerancias, que manda sobre la de su modelo "
    "y sobre la red nominal de su norma. Por ejemplo, la impedancia de su calibración inicial con la tolerancia admitida («Desde "
    "una calibración del EUT…»). Vacía, se usa la de su modelo o la red de la norma. Se guarda en su carpeta como "
    "especificacion_impedancia.csv (Freq(Hz), Z(ohm), Fase(deg), TolZ(%), TolFase(deg))."
)
GROUPLESS_EUT_CATEGORIES = (COUPLER_CATEGORY, "jig", ANTENNA_CATEGORY)  # an EUT of these may have no group: its model gives its category
EUT_SPEC_NOTE = (
    "Los criterios de aceptación propios de este EUT: un factor de antena con su tolerancia ± (Unc), que mandan sobre los del "
    "modelo. Por ejemplo, el factor de su calibración inicial con la tolerancia admitida («Desde una calibración del EUT…»). "
    "Vacía, se usa la especificación de su modelo. Se guarda en su carpeta como especificacion_factor_antena.afcal "
    "(Freq(Hz), AF(dB) y Unc(dB) separados por tabuladores)."
)


CALIBRATION_NOTES = {
    "antena": (
        "El factor de antena medido en la calibración elegida pasa a ser el de referencia del EUT, con la misma tolerancia ± "
        "en todas sus frecuencias (después se puede cambiar fila a fila)."
    ),
    "lisn": (
        "La impedancia medida en la calibración elegida (la media de sus líneas con el borne de red abierto: |Z| y fase) pasa a "
        "ser la curva de referencia del EUT, con la misma tolerancia ± de |Z| en todas sus frecuencias (después se puede "
        "cambiar fila a fila)."
    ),
}


class CalibrationChoiceDialog(QDialog):
    """One of the calibrations of an EUT (an antenna: its tests with a .afcal; a LISN, 0.24: with its impedance) and the
    tolerance of the new criteria."""

    def __init__(self, found: list, parent: QWidget | None = None, kind: str = "antena"):
        super().__init__(parent)
        self.found = found
        self.setWindowTitle("Especificación desde una calibración del EUT")
        layout = QVBoxLayout(self)
        note = QLabel(CALIBRATION_NOTES[kind])
        note.setWordWrap(True)
        note.setObjectName("pageSubtitle")
        layout.addWidget(note)
        self.list = QListWidget()
        for index, (record, path) in enumerate(found):
            verdict = VERDICTS.get(str(record.verdict), str(record.verdict or "—"))
            item = QListWidgetItem(f"{record.started:%d/%m/%Y %H:%M} · {record.title} · {verdict} · {path.name}")
            item.setData(Qt.ItemDataRole.UserRole, index)
            self.list.addItem(item)
        self.list.setCurrentRow(len(found) - 1)  # the oldest: the initial calibration
        layout.addWidget(self.list, 1)
        form = QFormLayout()
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setRange(0.0, 100.0)
        self.tolerance.setDecimals(2)
        self.tolerance.setSingleStep(0.1)
        self.tolerance.setValue(1.0 if kind == "antena" else 10.0)
        self.tolerance.setSuffix(" dB" if kind == "antena" else " %")
        form.addRow("Tolerancia ±", self.tolerance)
        layout.addLayout(form)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        accept = QPushButton("Usar esta calibración")
        accept.setObjectName("primary")
        accept.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(accept)
        layout.addLayout(buttons)

    def choice(self):
        item = self.list.currentItem()
        return self.found[item.data(Qt.ItemDataRole.UserRole)] if item is not None else None


class EutDialog(QDialog):
    """New EUT or edition of one: the data of the first page of the report, its group and its own values."""

    def __init__(self, library: Library, eut: Eut | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.original = eut
        self.saved_id: str | None = None
        self.setWindowTitle(f"Editar EUT {eut.id}" if eut else "Nuevo EUT")
        self.resize(860, 900)
        layout = QVBoxLayout(self)
        layout.addWidget(
            style.PageHeader(
                self.windowTitle(),
                "Equipo bajo calibración: no entra en el inventario. Se identifica por su referencia LE (la carpeta de su "
                "historial) y con los datos de la portada del informe. Su grupo da las plantillas de ensayo; sus valores "
                "propios (conectores, longitud, valores nominales o tolerancias propias) sustituyen a los del modelo y el grupo.",
            )
        )
        identity = style.Card("Identificación (portada del informe)", icon_name="ensayos")
        form = QFormLayout()
        identity.body.addLayout(form)
        self.reference = QLineEdit()
        self.reference.setPlaceholderText("LEXXXX.NNN")
        self.reference_note = QLabel()
        self.reference_note.setObjectName("pageSubtitle")
        self.name = QLineEdit()
        self.name.setPlaceholderText("Denominación, p. ej. Cable Sucoflex 526s 3.5mm-3.5mm")
        self.manufacturer = QLineEdit()
        self.designation = QLineEdit()
        self.serial = QLineEdit()
        self.group = QComboBox()
        for group in sorted(library.groups.values(), key=lambda g: (g.category, g.name)):
            category = library.categories.get(group.category)
            self.group.addItem(icon("catalogo", style.INDIGO.name()), f"{group.name}  ·  {category.name if category else group.category}", group.id)
        if self._groupless_models():  # a directional coupler may have no group: its model gives its category
            self.group.addItem("— sin grupo (un modelo sin grupo) —", None)
        self.model = QComboBox()
        self.notes = QLineEdit()
        form.addRow("Referencia LE *", self.reference)
        form.addRow("", self.reference_note)
        form.addRow("Denominación *", self.name)
        form.addRow("Fabricante", self.manufacturer)
        form.addRow("Modelo", self.designation)
        form.addRow("Nº de serie", self.serial)
        form.addRow("Grupo *", self.group)
        form.addRow("Modelo del catálogo", self.model)
        form.addRow("Notas", self.notes)
        layout.addWidget(identity)
        self.fields_holder = QWidget()
        self.fields_layout = QVBoxLayout(self.fields_holder)
        self.fields_layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.fields_holder)
        layout.addWidget(scroll, 1)
        self.tolerances_card = style.Card("Tolerancias propias (cables): sustituyen a las de la plantilla", icon_name="veredicto")
        self.tolerances = CableTolerancesEditor(empty="— (las de la plantilla)")
        self.il_tolerance, self.vswr_tolerance = self.tolerances.il_tolerance, self.tolerances.vswr_tolerance
        self.tolerances_card.body.addWidget(self.tolerances)
        self.nominal_card = style.Card("Valores nominales con su longitud", icon_name="veredicto")
        self.nominal = CableNominalCard()
        self.nominal_card.body.addWidget(self.nominal)
        layout.addWidget(self.nominal_card)
        layout.addWidget(self.tolerances_card)
        self.coupler_card = style.Card("Parámetros RF y tolerancias", icon_name="veredicto")
        self.coupler_spec: CouplerSpecCard | None = None
        self.fields_layout.addWidget(self.coupler_card)
        # an antenna (0.23.2): its own criteria, a factor with its tolerance (for example from its initial calibration)
        self.afcal_card = style.Card("Especificación del factor de antena (criterios de aceptación)", icon_name="veredicto")
        self.afcal_inherited = QLabel()
        self.afcal_inherited.setWordWrap(True)
        self.afcal_editor = AntennaFactorEditor(SPECIFICATION, note=EUT_SPEC_NOTE)
        from_test = QPushButton(icon("importar", style.PRIMARY.name()), "Desde una calibración del EUT…")
        from_test.setToolTip("El factor de antena medido en una calibración de este EUT (su .afcal), con una tolerancia común")
        from_test.clicked.connect(lambda: self.choose_calibration())
        calibration_row = QHBoxLayout()
        calibration_row.addWidget(from_test)
        calibration_row.addStretch(1)
        self.afcal_card.body.addWidget(self.afcal_inherited)
        self.afcal_card.body.addLayout(calibration_row)
        self.afcal_card.body.addWidget(self.afcal_editor)
        self.fields_layout.addWidget(self.afcal_card)
        self.afcal_card.setVisible(False)
        self._antenna = False
        self._afcal_loaded = False
        # a LISN (0.24): its own impedance curve (for example its initial calibration)
        self.curve_card = style.Card("Curva de impedancia (criterios de aceptación)", icon_name="veredicto")
        self.curve_inherited = QLabel()
        self.curve_inherited.setWordWrap(True)
        self.curve_editor = ImpedanceCurveEditor(note=EUT_CURVE_NOTE)
        curve_from_test = QPushButton(icon("importar", style.PRIMARY.name()), "Desde una calibración del EUT…")
        curve_from_test.setToolTip("La impedancia medida en una calibración de este EUT (la media de sus líneas), con una tolerancia común")
        curve_from_test.clicked.connect(lambda: self.choose_lisn_calibration())
        curve_row = QHBoxLayout()
        curve_row.addWidget(curve_from_test)
        curve_row.addStretch(1)
        self.curve_card.body.addWidget(self.curve_inherited)
        self.curve_card.body.addLayout(curve_row)
        self.curve_card.body.addWidget(self.curve_editor)
        self.fields_layout.addWidget(self.curve_card)
        self.curve_card.setVisible(False)
        self._lisn = False
        self._curve_loaded = False
        buttons = QHBoxLayout()
        self.export_button = QPushButton(icon("exportar", style.PRIMARY.name()), "Exportar especificaciones…")
        self.export_button.setToolTip("Las especificaciones del EUT (las suyas, las de su modelo y su grupo) en un fichero .yaml")
        self.export_button.clicked.connect(lambda: self.export_specifications())
        buttons.addWidget(self.export_button)
        buttons.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Guardar")
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)
        self.form: FieldForm | None = None
        self.inherited: dict = {}
        self.reference.textChanged.connect(self._reference_changed)
        self.group.currentIndexChanged.connect(lambda _i: self._group_changed())
        self.model.currentIndexChanged.connect(lambda _i: self._model_changed())
        if eut is not None:
            self.reference.setText(eut.id)
            self.reference.setReadOnly(True)
            self.name.setText(eut.name or "")
            self.manufacturer.setText(eut.manufacturer or "")
            self.designation.setText(eut.designation or "")
            self.serial.setText(eut.serial_number or "")
            self.notes.setText(eut.notes or "")
            self.group.setCurrentIndex(max(self.group.findData(eut.group_id), 0))
            self.tolerances.load(eut.cable_tolerances or None)
        self._group_changed(eut.model_id if eut else None, dict(eut.values) if eut else {})
        self._reference_changed()

    def _reference_changed(self) -> None:
        text = self.reference.text().strip()
        problem = valid_reference(text) if text else None
        if problem:
            self.reference_note.setText(f"<span style='color:{style.ERROR.name()}'>{html.escape(problem)}</span>")
        elif text and not LE_PATTERN.match(text):
            self.reference_note.setText(f"<span style='color:{style.WARNING.name()}'>No tiene la forma habitual LEXXXX.NNN</span>")
        elif text and self.original is None and (text in self.library.euts or text in self.library.equipment):
            self.reference_note.setText(f"<span style='color:{style.ERROR.name()}'>Ya existe «{html.escape(text)}»</span>")
        else:
            self.reference_note.setText("La escribe el operador; es la carpeta del EUT y el inicio de la referencia de sus documentos")

    def _groupless_models(self) -> list:
        """Models without group of the categories that do not require one and that are calibrated as EUT: directional
        couplers, JIG and antennas (0.23)."""
        return [
            model
            for model in sorted(self.library.models.values(), key=lambda m: m.display_name)
            if (not model.group_id or model.group_id not in self.library.groups)
            and (category := self.library.categories.get(model.category)) is not None
            and not category.group_required
            and category.id in GROUPLESS_EUT_CATEGORIES
        ]

    def _category(self):
        """The category of the EUT: that of its group or, without group, that of its model."""
        group = self.library.groups.get(self.group.currentData() or "")
        if group is not None:
            return self.library.categories.get(group.category)
        model = self.library.models.get(self.model.currentData() or "")
        return self.library.categories.get(model.category) if model is not None else None

    def _group_changed(self, model_id: str | None = None, values: dict | None = None) -> None:
        group = self.library.groups.get(self.group.currentData() or "")
        wanted = model_id if model_id is not None else self.model.currentData()
        self.model.blockSignals(True)
        self.model.clear()
        if group is not None:
            self.model.addItem("— ninguno (el grupo da sus valores) —", None)
            for model in self.library.models_of_group(group.id):
                self.model.addItem(model.display_name, model.id)
        else:
            self.model.addItem("— elija el modelo —", None)
            for model in self._groupless_models():
                self.model.addItem(model.display_name, model.id)
        self.model.setCurrentIndex(max(self.model.findData(wanted), 0) if wanted else 0)
        self.model.blockSignals(False)
        category = self._category()
        cable = category is not None and category.id in CABLE_CATEGORIES
        self.tolerances_card.setVisible(cable)
        self.nominal_card.setVisible(cable)
        self._build_fields(values if values is not None else (self.form.values() if self.form is not None and not self.form.errors() else {}))

    def _model_changed(self) -> None:
        model = self.library.models.get(self.model.currentData() or "")
        if model is not None:
            if not self.manufacturer.text().strip():
                self.manufacturer.setText(model.manufacturer)
            if not self.designation.text().strip():
                self.designation.setText(model.designation)
        category = self._category()  # without group, the model gives the category
        cable = category is not None and category.id in CABLE_CATEGORIES
        self.tolerances_card.setVisible(cable)
        self.nominal_card.setVisible(cable)
        self._build_fields(self.form.values() if self.form is not None and not self.form.errors() else {})  # what it inherits

    def _build_fields(self, values: dict) -> None:
        if self.form is not None:
            self.form.setParent(None)
            self.form.deleteLater()
        group = self.library.groups.get(self.group.currentData() or "")
        category = self._category()
        model = self.library.models.get(self.model.currentData() or "")
        specs = category.fields if category else {}
        self.inherited = resolve(specs, model.values if model else {}, None, group.values if group else {})  # its model, its group
        profile = profile_of(category.id if category is not None else None)  # a coupler or an attenuator: by bands
        coupler = profile is not None
        keys = [key for key in specs if key not in profile.table_keys] if profile else None
        self._antenna = category is not None and category.id == ANTENNA_CATEGORY
        if self._antenna:  # the .afcal are not paths to type: its own criteria go in their card (0.23.2)
            keys = [key for key in (keys if keys is not None else specs) if key not in (ANTENNA_SPEC_FIELD, ANTENNA_FACTOR_FIELD, ANTENNA_REFERENCE_FIELD)]
            self._show_antenna_spec(values)
        self.afcal_card.setVisible(self._antenna)
        self._lisn = category is not None and category.id == LISN_CATEGORY
        if self._lisn:  # its own impedance curve in its card (0.24)
            keys = [key for key in (keys if keys is not None else specs) if key not in (LISN_SPEC_FIELD, LISN_REFERENCE_FIELD)]
            self._show_lisn_curve()
        self.curve_card.setVisible(self._lisn)
        # its own values: those of the cable first; what its group gives, folded (own nominal values, optional)
        self.form = FieldForm(specs, "eut", values, self.inherited, keys=keys, collapsed=("Hoja de datos", "Más datos de la hoja", "Especificación"))
        self.form.changed.connect(self._update_nominal)
        self.fields_layout.insertWidget(0, self.form)
        # a coupler: the RF parameters of its model and, if wanted, its own tolerances (kept on a change of model)
        if self.coupler_spec is not None:
            try:
                kept = {k: v for k, v in self.coupler_spec.values().items() if v is not None}
            except FieldError:
                kept = {}
            values = {**kept, **{k: v for k, v in values.items() if v is not None}}
            self.coupler_spec.setParent(None)
            self.coupler_spec.deleteLater()
            self.coupler_spec = None
        self.coupler_card.setVisible(coupler)
        if profile:
            self.coupler_spec = CouplerSpecCard({key: specs[key] for key in profile.table_keys if key in specs}, profile=profile)
            span = self.inherited.get("rango_frecuencia")
            self.coupler_spec.load(model_specification(model, group, profile.table_keys), values, range_start(span.value) if span else None)
            self.coupler_card.body.addWidget(self.coupler_spec)
        self.tolerances.set_length_unit(self.inherited["longitud_normalizacion_k"].value if "longitud_normalizacion_k" in self.inherited else None)
        self._update_nominal()

    def _update_nominal(self) -> None:
        """Attenuation and τ₀ of the cable with its length (what the group and the model give, and its own values)."""
        if self.form is None:
            return
        fields = {key: resolved.value for key, resolved in self.inherited.items()}
        for key, editor in self.form.editors.items():
            try:
                if editor.raw() is not None:
                    fields[key] = editor.value()
            except FieldError:
                pass
        fields = {key: value.to_yaml() if hasattr(value, "to_yaml") else value for key, value in fields.items()}
        nominal = self.inherited.get("rango_frecuencia")
        self.nominal.update_values(fields, nominal.value if nominal is not None else None)

    def build(self) -> Eut:
        reference = self.reference.text().strip()
        problem = valid_reference(reference)
        if problem:
            raise FieldError(problem)
        if not self.name.text().strip():
            raise FieldError("Indique la denominación del EUT")
        group_id = self.group.currentData()
        if not group_id and not self.model.currentData():
            raise FieldError("Elija el grupo del EUT o, si no tiene grupo, su modelo del catálogo")
        assert self.form is not None
        errors = self.form.errors()
        if errors:
            raise FieldError("Campos no válidos:\n" + "\n".join(errors))
        missing = self.form.missing_required(self.inherited)
        if missing:
            raise FieldError("Faltan campos obligatorios que no dan ni el modelo ni el grupo: " + ", ".join(missing))
        tolerances = self.tolerances.values()
        if "vswr_pct" in tolerances and self.tolerances.vswr_on.currentData() != "cable":
            tolerances["vswr_sobre"] = self.tolerances.vswr_on.currentData()
        data = {
            "referencia": reference,
            "denominacion": self.name.text().strip(),
            "fabricante": self.manufacturer.text().strip() or None,
            "modelo": self.designation.text().strip() or None,
            "numero_serie": self.serial.text().strip() or None,
            "grupo": group_id,
            "modelo_catalogo": self.model.currentData(),
            "notas": self.notes.text().strip() or None,
            "campos": self._field_values(),
            "tolerancias_cable": (tolerances or None) if not self.tolerances_card.isHidden() else None,
        }
        if self.original is not None:
            data["especificaciones_s"] = [s.model_dump(by_alias=True) for s in self.original.s_specifications]
        try:
            eut = Eut.model_validate({key: value for key, value in data.items() if value is not None})
        except ValueError as exc:
            raise FieldError(str(exc)) from exc
        if self.original is not None:
            eut.set_source_path(self.original.source_path)
        return eut

    def _field_values(self) -> dict:
        """Its own values: those of the form and, for a coupler, its own tolerances."""
        assert self.form is not None
        values = self.form.values()
        if self.coupler_spec is not None and self.coupler_card.isVisibleTo(self):
            try:
                own = self.coupler_spec.values()
            except FieldError as exc:
                raise FieldError(f"Tolerancias propias: {exc}") from exc
            values = {k: v for k, v in values.items() if k not in self.coupler_spec.profile.table_keys} | {k: v for k, v in own.items() if v is not None}
        if self.original is not None and self.original.values.get(ANTENNA_FACTOR_FIELD):  # written in its YAML: kept
            values.setdefault(ANTENNA_FACTOR_FIELD, self.original.values[ANTENNA_FACTOR_FIELD])
        if self._antenna:  # its own criteria: servicios/<LE>/especificacion_factor_antena.afcal (0.23.2)
            for key in (ANTENNA_SPEC_FIELD, ANTENNA_REFERENCE_FIELD):
                values.pop(key, None)
            try:
                own = self.afcal_editor.values()
            except FieldError as exc:
                raise FieldError(f"Especificación del factor de antena: {exc}") from exc
            if own is not None:
                values[ANTENNA_SPEC_FIELD] = eut_spec_reference(self.library, self.reference.text().strip())
                if self.afcal_editor.reference():
                    values[ANTENNA_REFERENCE_FIELD] = self.afcal_editor.reference()
        if self._lisn:  # its own curve: servicios/<LE>/especificacion_impedancia.csv (0.24)
            for key in (LISN_SPEC_FIELD, LISN_REFERENCE_FIELD):
                values.pop(key, None)
            try:
                own = self.curve_editor.values()
            except FieldError as exc:
                raise FieldError(f"Curva de impedancia: {exc}") from exc
            if own is not None:
                values[LISN_SPEC_FIELD] = lisn_eut_spec_reference(self.library, self.reference.text().strip())
                if self.curve_editor.reference():
                    values[LISN_REFERENCE_FIELD] = self.curve_editor.reference()
        return values

    # ── a LISN: its own impedance curve (0.24) ─────────────────────────────
    def _show_lisn_curve(self) -> None:
        if not self._curve_loaded and self.original is not None:
            load_impedance_curve(self.curve_editor, self.library, self.original.values.get(LISN_SPEC_FIELD))
            self.curve_editor.set_reference(self.original.values.get(LISN_REFERENCE_FIELD))
        self._curve_loaded = True
        resolved = self.inherited.get(LISN_SPEC_FIELD)
        network = self.inherited.get("red_nominal")
        if resolved is not None and resolved.value:
            text = f"Sin curva propia se usa la de su {'modelo' if resolved.source == 'modelo' else 'grupo'} ({Path(str(resolved.value)).name})."
        elif network is not None and network.value:
            from calelektra.lisn.networks import NETWORK_NAMES

            text = f"Sin curva propia se usa la red nominal de su norma: {NETWORK_NAMES.get(str(network.value), network.value)}."
        else:
            text = "Sin curva propia se usa la red nominal de la norma de su grupo."
        self.curve_inherited.setText(text)

    def choose_lisn_calibration(self) -> bool:
        """The curve from one of the calibrations of the LISN (its impedance) with a common tolerance."""
        found = lisn_calibrations(self.library, self.reference.text().strip())
        if not found:
            QMessageBox.information(self, self.windowTitle(), "El EUT no tiene calibraciones de LISN con su impedancia.")
            return False
        dialog = CalibrationChoiceDialog(found, self, kind="lisn")
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.choice() is None:
            return False
        record, path = dialog.choice()
        self.use_lisn_calibration(record, path, dialog.tolerance.value())
        return True

    def use_lisn_calibration(self, record, path: Path, tolerance_pct: float) -> None:
        from calelektra.lisn.data import ImpedanceCurve

        f, z, phase, tz, tp = curve_from_calibration(path, tolerance_pct)
        self.curve_editor.load_curve(ImpedanceCurve(f, z, phase, tz, tp))
        reference = calibration_reference(record)
        self.curve_editor.set_reference(reference[:1].upper() + reference[1:])

    # ── an antenna: its own criteria (0.23.2) ──────────────────────────────
    def _show_antenna_spec(self, values: dict) -> None:
        """Its own specification in the card (loaded once) and what its model gives, above."""
        kind = self.inherited["tipo"].value if "tipo" in self.inherited else None
        self.afcal_editor.set_unit(antenna_unit(kind))
        if not self._afcal_loaded and self.original is not None:
            load_antenna_factor(self.afcal_editor, self.library, self.original.values.get(ANTENNA_SPEC_FIELD))
            self.afcal_editor.set_reference(self.original.values.get(ANTENNA_REFERENCE_FIELD))
        self._afcal_loaded = True
        resolved = self.inherited.get(ANTENNA_SPEC_FIELD)
        text = "Su modelo no tiene especificación del factor de antena: sin una propia, se calibra sin límites (CALIBRADA)."
        if resolved is not None and resolved.value:
            try:
                model = load_spec(self.library.root / str(resolved.value), self.model.currentData(), 0.0, antenna_unit(kind))
                text = f"Sin especificación propia se usa la de su modelo. {model.describe()}."
            except AntennaDataError as exc:
                text = f"La especificación de su modelo no se puede leer: {exc}"
        self.afcal_inherited.setText(text)

    def choose_calibration(self) -> bool:
        """The criteria from one of the calibrations of the EUT (its .afcal) with a common tolerance."""
        found = antenna_calibrations(self.library, self.reference.text().strip())
        if not found:
            QMessageBox.information(self, self.windowTitle(), "El EUT no tiene calibraciones de antena con su factor de antena (.afcal).")
            return False
        dialog = CalibrationChoiceDialog(found, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.choice() is None:
            return False
        record, path = dialog.choice()
        self.use_calibration(record, path, dialog.tolerance.value())
        return True

    def use_calibration(self, record, path: Path, tolerance_db: float) -> None:
        """The factor of ``record`` (its .afcal at ``path``) as the criteria of the EUT, ± ``tolerance_db``."""
        self.afcal_editor.load_values(*spec_from_calibration(path, tolerance_db))
        reference = calibration_reference(record)
        self.afcal_editor.set_reference(reference[:1].upper() + reference[1:])

    def export_specifications(self, path: str | Path | None = None) -> Path | None:
        """The specifications of the EUT as they are in the form, to a .yaml file."""
        try:
            eut = self.build()
        except (FieldError, ValueError) as exc:
            QMessageBox.warning(self, "Exportar especificaciones", str(exc))
            return None
        return export_specifications_dialog(self, self.library, eut, path)

    def _save(self) -> None:
        try:
            eut = self.build()
            if self._antenna and eut.values.get(ANTENNA_SPEC_FIELD):  # its own criteria, in its folder
                self.afcal_editor.save_afcal(self.library.root / eut.values[ANTENNA_SPEC_FIELD])
            if self._lisn and eut.values.get(LISN_SPEC_FIELD):  # its own curve, in its folder (0.24)
                self.curve_editor.save_csv(self.library.root / eut.values[LISN_SPEC_FIELD])
            self.library.save_eut(eut)
        except (FieldError, LibraryError, OSError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.saved_id = eut.id
        self.accept()


class NewServiceDialog(QDialog):
    """The service of an EUT in a month: the one that exists or a new one."""

    def __init__(self, library: Library, eut: Eut, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.eut = eut
        self.setWindowTitle(f"Nuevo servicio de {eut.id}")
        layout = QVBoxLayout(self)
        note = QLabel(
            "Un servicio es la calibración del EUT en un mes: su referencia de documento es la LE del EUT y el año y el mes "
            "(LE…_AAAA_MM). Una segunda calibración en el mismo mes va a la misma carpeta y emite otra versión del informe."
        )
        note.setWordWrap(True)
        note.setObjectName("pageSubtitle")
        form = QFormLayout()
        self.day = QDateEdit(QDate.currentDate())
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("dd/MM/yyyy")
        self.reference = QLabel()
        form.addRow("Fecha de apertura", self.day)
        form.addRow("Referencia del documento", self.reference)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.accept_button = QPushButton(icon("nuevo", "#ffffff"), "Abrir servicio")
        self.accept_button.setObjectName("primary")
        self.accept_button.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.accept_button)
        layout.addWidget(note)
        layout.addLayout(form)
        layout.addLayout(buttons)
        self.day.dateChanged.connect(lambda _d: self._update())
        self._update()

    def chosen_day(self) -> date:
        return self.day.date().toPython()

    def _update(self) -> None:
        reference = f"{self.eut.id}_{period_of(self.chosen_day())}"
        existing = self.library.services.get(reference)
        exists = existing is not None
        note = ""
        if existing is not None:
            note = " — ya existe y está cerrado: se abre otra vez (otra versión del informe)" if existing.status == "cerrado" else " — ya existe: se abrirá ese servicio"
        self.reference.setText(f"<b>{html.escape(reference)}</b>" + note)
        self.accept_button.setText("Abrir el existente" if exists else "Abrir servicio")


class ServicesView(QWidget):
    """The EUT and their services: identification, history, tests, launch, import, repetition and closing."""

    launch_test = Signal(str)  # reference of the service: launch a test in it
    import_test = Signal(str)  # reference of the service: import measurement files in it
    open_test = Signal(object)  # folder of a test
    repeat_test = Signal(object)  # folder of a test: repeat it with the same configuration
    services_changed = Signal()
    title = "Servicios"

    def __init__(self, library: Library, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 10)
        layout.addWidget(
            style.PageHeader(
                "Servicios",
                "Los equipos bajo calibración (EUT), por su referencia LE, y sus calibraciones: un servicio por mes, con la "
                "referencia de su documento (LE…_AAAA_MM), sus ensayos y su informe. Los EUT no entran en el inventario.",
            )
        )
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por referencia LE, denominación, modelo o nº de serie")
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["EUT y servicios", "Estado"])
        self.tree.setMinimumWidth(360)
        self.tree.currentItemChanged.connect(lambda *_: self._selected())
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self.search)
        left_layout.addWidget(self.tree, 1)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(4, 0, 4, 4)
        self.eut_card = style.Card("EUT", icon_name="cable")
        self.eut_text = QLabel()
        self.eut_text.setWordWrap(True)
        self.eut_text.setTextFormat(Qt.TextFormat.RichText)
        self.eut_card.body.addWidget(self.eut_text)
        self.service_card = style.Card("Servicio", icon_name="ensayos")
        self.service_text = QLabel()
        self.service_text.setWordWrap(True)
        self.service_text.setTextFormat(Qt.TextFormat.RichText)
        self.tests = style.make_table(TEST_COLUMNS, stretch_column=1)
        self.tests.setMinimumHeight(180)
        self.tests.doubleClicked.connect(lambda _i: self._open())
        self.tests.itemSelectionChanged.connect(self._update_actions)
        self.service_card.body.addWidget(self.service_text)
        self.service_card.body.addWidget(self.tests, 1)
        right_layout.addWidget(self.eut_card)
        right_layout.addWidget(self.service_card, 1)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)

        def action(name: str, text: str, slot, color=style.PRIMARY) -> QAction:
            item = QAction(icon(name, color.name()), text, self)
            item.triggered.connect(slot)
            return item

        self.action_new_eut = action("nuevo", "Nuevo\nEUT", lambda: self.new_eut())
        self.action_edit_eut = action("editar", "Editar\nEUT", lambda: self.edit_eut())
        self.action_new_service = action("ensayos", "Nuevo\nservicio", lambda: self.new_service(), style.SERVICE)
        self.action_launch = action("ejecutar", "Lanzar\nensayo", lambda: self._emit_service(self.launch_test), style.OK)
        self.action_import = action("importar", "Importar\nmedidas", lambda: self._emit_service(self.import_test))
        self.action_open = action("abrir", "Abrir\nensayo", lambda: self._open())
        self.action_repeat = action("recargar", "Repetir\nensayo", lambda: self._repeat())
        self.action_repeat.setToolTip("Repetir el ensayo seleccionado con la misma configuración (plantilla y hardware setup guardados)")
        self.action_close = action("ok", "Cerrar\nservicio", lambda: self.close_service())
        self.action_folder = action("carpeta", "Abrir\ncarpeta", lambda: self._open_folder())
        self.search.textChanged.connect(lambda _t: self.reload())
        self.reload()

    def ribbon_actions(self) -> list[QAction | None]:
        return [
            self.action_new_eut,
            self.action_edit_eut,
            None,
            self.action_new_service,
            self.action_launch,
            self.action_import,
            None,
            self.action_open,
            self.action_repeat,
            self.action_close,
            None,
            self.action_folder,
        ]

    def set_library(self, library: Library) -> None:
        self.library = library
        self.reload()

    # ── content ────────────────────────────────────────────────────────────
    def reload(self, select: tuple[str, str] | None = None) -> None:
        current = select or self._current()
        wanted = self.search.text().strip().lower()
        self.tree.blockSignals(True)
        self.tree.clear()
        for eut in sorted(self.library.euts.values(), key=lambda e: e.id):
            text = " ".join(str(v or "") for v in (eut.id, eut.name, eut.manufacturer, eut.designation, eut.serial_number)).lower()
            if wanted and wanted not in text:
                continue
            group = self.library.group_of(eut)
            item = QTreeWidgetItem([f"{eut.id}  ·  {eut.name or ''}", group.name if group else ""])
            item.setIcon(0, icon("cable", style.SERVICE.name(), 16))
            item.setData(0, Qt.ItemDataRole.UserRole, ("eut", eut.id))
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
            self.tree.addTopLevelItem(item)
            for service in self.library.services_of(eut.id):
                child = QTreeWidgetItem([f"{service.month}  ·  {service.reference}", service.status_name])
                child.setIcon(0, icon("ensayos", (style.OK if service.status == "cerrado" else style.SERVICE).name(), 16))
                child.setData(0, Qt.ItemDataRole.UserRole, ("servicio", service.reference))
                item.addChild(child)
        self.tree.expandAll()
        self.tree.resizeColumnToContents(0)
        self.tree.blockSignals(False)
        if current:
            self.select(current)
        if self.tree.currentItem() is None and self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self._selected()

    def _current(self) -> tuple[str, str] | None:
        item = self.tree.currentItem()
        return tuple(item.data(0, Qt.ItemDataRole.UserRole)) if item else None

    def select(self, key: tuple[str, str]) -> None:
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            item = stack.pop(0)
            if tuple(item.data(0, Qt.ItemDataRole.UserRole)) == tuple(key):
                self.tree.setCurrentItem(item)
                return
            stack.extend(item.child(j) for j in range(item.childCount()))

    def current_eut(self) -> Eut | None:
        current = self._current()
        if not current:
            return None
        if current[0] == "eut":
            return self.library.euts.get(current[1])
        service = self.library.services.get(current[1])
        return self.library.euts.get(service.eut) if service else None

    def current_service(self) -> Service | None:
        current = self._current()
        if not current:
            return None
        if current[0] == "servicio":
            return self.library.services.get(current[1])
        services = self.library.services_of(current[1])
        return services[0] if services else None

    def _selected(self) -> None:
        eut, service = self.current_eut(), self.current_service()
        self._show_eut(eut)
        self._show_service(service)
        self._update_actions()

    def _show_eut(self, eut: Eut | None) -> None:
        if eut is None:
            self.eut_card.set_title("EUT")
            self.eut_text.setText("No hay EUT. Cree uno con «Nuevo EUT»: su referencia LE, su identificación y su grupo.")
            return
        self.eut_card.set_title(f"EUT {eut.id}")
        group = self.library.group_of(eut)
        model = self.library.model_of(eut)
        twin = self.library.inventory_twin(eut)
        rows = [
            ("Denominación", eut.name or "—"),
            ("Fabricante · modelo", " · ".join(part for part in (eut.manufacturer, eut.designation) if part) or "—"),
            ("Nº de serie", eut.serial_number or "—"),
            ("Grupo", group.name if group else (eut.group_id or "— sin grupo (el de su modelo) —")),
            ("Modelo del catálogo", model.display_name if model else "—"),
        ]
        own = ", ".join(f"{key} = {value}" for key, value in eut.values.items())
        if own:
            rows.append(("Valores propios", own))
        if eut.cable_tolerances:
            rows.append(("Tolerancias propias", ", ".join(f"{k} = {v}" for k, v in eut.cable_tolerances.items())))
        if twin is not None:
            rows.append(("Equipo propio", f"«{twin.id}» del inventario: al cerrar un servicio se actualiza su calibración"))
        if eut.notes:
            rows.append(("Notas", eut.notes))
        if eut.group_id:
            templates = self.library.templates_using(group_id=eut.group_id)
            rows.append(("Plantillas de su grupo", ", ".join(templates) or "ninguna"))
        else:
            rows.append(("Plantillas", "sin grupo: las plantillas de ensayo de su algoritmo que no son de un grupo"))
        self.eut_text.setText("".join(f"<b>{html.escape(k)}:</b> {html.escape(str(v))}<br>" for k, v in rows))

    def _show_service(self, service: Service | None) -> None:
        self.tests.setRowCount(0)
        if service is None:
            self.service_card.set_title("Servicio")
            self.service_text.setText("Sin servicios: «Nuevo servicio» abre la calibración del EUT en un mes.")
            return
        self.service_card.set_title(f"Servicio {service.reference}")
        lines = [f"<b>Estado:</b> {html.escape(service.status_name)}"]
        if service.opened:
            lines.append(f"<b>Apertura:</b> {service.opened:%d/%m/%Y}" + (f" · <b>cierre:</b> {service.closed:%d/%m/%Y}" if service.closed else ""))
        cover = service.cover
        if cover:
            lines.append(
                "<b>Portada:</b> "
                + html.escape(" · ".join(str(cover.get(key) or "—") for key in ("referencia", "referencia_documento", "denominacion", "fabricante", "modelo", "numero_serie")))
            )
        if service.reports:
            items = ", ".join(f"v{r.version} ({r.issued:%d/%m/%Y}: {Path(r.file).name})" for r in sorted(service.reports, key=lambda r: r.version))
            lines.append(f"<b>Informes:</b> {html.escape(items)}")
        self.service_text.setText("<br>".join(lines))
        for record in self.library.tests_of_service(service):
            row = self.tests.rowCount()
            self.tests.insertRow(row)
            setup = record.setup.get("nombre", record.setup.get("id", "—"))
            values = [
                record.title,
                str(record.procedure.get("nombre", "—")),
                str(setup),
                f"{record.started:%d/%m/%Y %H:%M}",
                record.status_name + (" · importado" if record.imported else ""),
                VERDICTS.get(record.verdict or "", record.verdict or "—"),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, str(record.folder))
                if column == 5:
                    item.setForeground(style.VERDICT_COLORS.get(record.verdict or "", style.NEUTRAL))
                self.tests.setItem(row, column, item)
        self.tests.resizeColumnsToContents()

    def _selected_test(self) -> str | None:
        items = self.tests.selectedItems()
        return items[0].data(Qt.ItemDataRole.UserRole) if items else None

    def _update_actions(self) -> None:
        eut, service = self.current_eut(), self.current_service()
        has_test = self._selected_test() is not None
        open_service = service is not None and service.status != "cerrado"
        self.action_edit_eut.setEnabled(eut is not None)
        self.action_new_service.setEnabled(eut is not None)
        self.action_launch.setEnabled(open_service)
        self.action_import.setEnabled(open_service)
        self.action_open.setEnabled(has_test)
        self.action_repeat.setEnabled(has_test and open_service)
        self.action_close.setEnabled(open_service)
        self.action_folder.setEnabled(service is not None or eut is not None)

    # ── actions ────────────────────────────────────────────────────────────
    def new_eut(self) -> str | None:
        dialog = EutDialog(self.library, parent=self)
        if dialog.exec() and dialog.saved_id:
            self._changed(("eut", dialog.saved_id))
            return dialog.saved_id
        return None

    def edit_eut(self) -> None:
        eut = self.current_eut()
        if eut is None:
            return
        dialog = EutDialog(self.library, eut, parent=self)
        if dialog.exec() and dialog.saved_id:
            self._changed(("eut", dialog.saved_id))

    def new_service(self, day: date | None = None) -> Service | None:
        eut = self.current_eut()
        if eut is None:
            return None
        if day is None:
            dialog = NewServiceDialog(self.library, eut, self)
            if not dialog.exec():
                return None
            day = dialog.chosen_day()
        try:
            service = self.library.open_service(eut, day)
        except (LibraryError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Nuevo servicio", str(exc))
            return None
        self._changed(("servicio", service.reference))
        return service

    def close_service(self, confirm: bool = True) -> Service | None:
        service = self.current_service()
        if service is None or service.status == "cerrado":
            return None
        if confirm:
            answer = QMessageBox.question(self, "Cerrar servicio", f"¿Cerrar el servicio {service.reference}? Queda en el historial del EUT.")
            if answer != QMessageBox.StandardButton.Yes:
                return None
        twin = self.library.close_service(service)
        if twin is not None and confirm:
            QMessageBox.information(self, "Cerrar servicio", f"El equipo «{twin.id}» del inventario tiene su nueva calibración ({service.reference}).")
        self._changed(("servicio", service.reference))
        return service

    def _emit_service(self, signal) -> None:
        service = self.current_service()
        if service is not None:
            signal.emit(service.reference)

    def _open(self) -> None:
        folder = self._selected_test()
        if folder:
            self.open_test.emit(folder)

    def _repeat(self) -> None:
        folder = self._selected_test()
        if folder:
            self.repeat_test.emit(folder)

    def _open_folder(self) -> None:
        service, eut = self.current_service(), self.current_eut()
        folder = service.folder if service is not None and self._current() and self._current()[0] == "servicio" else (eut.folder if eut else None)
        if folder is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _changed(self, select: tuple[str, str]) -> None:
        self.library.reload()
        self.reload(select)
        self.services_changed.emit()

    def show_service(self, reference: str) -> None:
        self.reload(("servicio", reference))
