"""Dialogs to create and edit equipment and models; the fields come from the category."""

from __future__ import annotations

import html
import re
from datetime import date, timedelta
from pathlib import Path

import yaml

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.fields import FieldError, resolve
from calelektra.catalog.library import CABLE_CATEGORY, Library, LibraryError
from calelektra.catalog.specifications import attenuator_values_from_rf, coupler_values_from_rf, export_specifications
from calelektra.catalog.model import (
    STATUS_NAMES,
    Calibration,
    ConnectionSettings,
    Equipment,
    EquipmentGroup,
    EquipmentModel,
    SParameterData,
)
from calelektra.core.connectors import FAMILIES
from calelektra.core.frequency import FrequencyRange
from calelektra.core.units import UnitError
from calelektra.core.touchstone import TouchstoneError, read_touchstone
from calelektra.gui import style
from calelektra.gui.cable_widgets import CableNominalCard
from calelektra.gui.coupler_spec import ANTENNA as ANTENNA_PROFILE
from calelektra.gui.coupler_spec import ATTENUATOR, COUPLER, TABLE_KEYS, CouplerSpecCard, CouplerSpecTable, SpecProfile, profile_of
from calelektra.gui.probe_spec import CARD_KEYS as PROBE_CARD_KEYS, ProbeSpecCard
from calelektra.antennas.data import AntennaDataError
from calelektra.gui.antenna_factor import CALIBRATED, SPECIFICATION, AntennaFactorEditor
from calelektra.procedures.antenna_spec import CALIBRATED_FIELD as ANTENNA_FACTOR_FIELD
from calelektra.procedures.antenna_spec import SPEC_FIELD as ANTENNA_SPEC_FIELD
from calelektra.procedures.antenna_spec import SPEC_FOLDER as ANTENNA_FACTOR_FOLDER
from calelektra.procedures.lisn_spec import REFERENCE_FIELD as LISN_REFERENCE_FIELD
from calelektra.procedures.lisn_spec import SPEC_FIELD as LISN_SPEC_FIELD
from calelektra.procedures.lisn_spec import SPEC_FOLDER as LISN_CURVE_FOLDER
from calelektra.gui.impedance_curve import ImpedanceCurveEditor
from calelektra.procedures.antenna_spec import REFERENCE_FIELD as ANTENNA_REFERENCE_FIELD
from calelektra.procedures.cable_specs import cable_specification
from calelektra.procedures.probe import PROBE_CATEGORY
from calelektra.gui.field_form import FieldForm
from calelektra.gui.group_dialog import (
    GroupDialog,  # noqa: F401  (re-exported: the catalogue opens it from here)
)
from calelektra.gui.icons import icon
from calelektra.gui.kit_standards import KitStandardsEditor, UnitStandardsEditor
from calelektra.gui.template_widgets import SpecEditor
from calelektra.instruments.factory import DRIVERS
from calelektra.kits import CktKit, KitSettings
from calelektra.setups.analysis import CALIBRATION_WARNING_DAYS
from calelektra.uncertainty.engine import UncertaintyCalculationError, UncertaintyEngine

ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$")
KIT_CATEGORY = "kit_calibracion"
COUPLER_CATEGORY = "acoplador"  # its specification by bands, in one table (``gui/coupler_spec.py``)


def _parse_date(text: str, label: str) -> date | None:
    text = text.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise FieldError(f"«{label}»: fecha no válida «{text}» (use AAAA-MM-DD)") from exc


def export_specifications_dialog(parent: QWidget, library: Library, item: Equipment | EquipmentModel, path: str | Path | None = None) -> Path | None:
    """Ask where and write the specifications of a model or an equipment as they are in its form (.yaml)."""
    if path is None:
        suggested = library.root / "especificaciones_exportadas" / f"{item.id}_especificaciones.yaml"
        filename, _ = QFileDialog.getSaveFileName(parent, "Exportar especificaciones", str(suggested), "YAML (*.yaml *.yml)")
        if not filename:
            return None
        path = filename if filename.lower().endswith((".yaml", ".yml")) else f"{filename}.yaml"
    try:
        saved = export_specifications(library, item, path)
    except (ValueError, OSError) as exc:
        QMessageBox.warning(parent, "Exportar especificaciones", str(exc))
        return None
    return saved


def model_specification(model: EquipmentModel | None, group: EquipmentGroup | None, keys: tuple[str, ...] = TABLE_KEYS) -> dict:
    """The specification of a coupler (or of ``keys``: an attenuator) given by its model or, without it, its group."""
    found = {}
    for key in keys:
        value = model.values.get(key) if model is not None else None
        if value is None and group is not None:
            value = group.values.get(key)
        found[key] = value
    return found


def range_start(value) -> float | None:
    """The start of a frequency range of a field (to show where the first band starts)."""
    try:
        return FrequencyRange.parse(value).start if value is not None else None
    except (UnitError, ValueError, TypeError):
        return None


def _scrolling(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(widget)
    return area



ANTENNA_CATEGORY = "antena"
SPEC_TABLE_NOTE = (
    "Una fila por banda: desde el final de la anterior hasta su frecuencia «Hasta» (la última puede no tenerla). "
    "Una celda vacía: el fabricante no da ese valor en esa banda. Los criterios de aceptación son estos, con la "
    "tolerancia que añada la plantilla de ensayo; cada equipo puede tener sus tolerancias propias (Inventario o EUT)."
)
def antenna_unit(kind) -> str:
    """The unit of the factor of an antenna of type ``kind``: dB(S/m) of a loop, dB(1/m) of the others."""
    return "dB(S/m)" if kind == "cuadro" else "dB(1/m)"


LISN_CATEGORY = "lisn"


def load_impedance_curve(editor: ImpedanceCurveEditor, library: Library, reference) -> None:
    """The CSV of a field ``especificacion_impedancia`` in the editor (empty if it is not there or cannot be read)."""
    from calelektra.lisn.data import CurveDataError

    path = library.root / str(reference) if reference else None
    try:
        if path is not None and path.is_file():
            editor.load_file(path)
            return
    except CurveDataError:
        pass
    editor.set_rows([])


def load_antenna_factor(editor: AntennaFactorEditor, library: Library, reference) -> None:
    """The .afcal of a field (relative to the library) in its editor; an error in its state if it cannot be read."""
    editor.load_data(None)
    if not reference:
        return
    try:
        editor.load_file(library.root / str(reference))
    except AntennaDataError as exc:
        editor.state.setText(f"<span style='color:#c0392b'>No se puede leer «{reference}»: {exc}</span>")


ANTENNA_TABLE_NOTE = (
    "Una fila por banda: desde el final de la anterior hasta su frecuencia «Hasta». Lo que usa el presupuesto de "
    "incertidumbre del factor de antena: los anchos de haz a −3 dB (el apuntamiento y la altura llevados a dB), el centro "
    "de fase de una bocina detrás de su apertura y el semiintervalo de su posición. Una celda vacía: el típico de su tipo."
)

class EquipmentDialog(QDialog):
    """New equipment (category → model → own fields) or edition of an existing one."""

    def __init__(
        self,
        library: Library,
        equipment: Equipment | None = None,
        parent: QWidget | None = None,
        copy_of: Equipment | None = None,
        model_id: str | None = None,
    ):
        super().__init__(parent)
        self.library = library
        self.editing = equipment is not None
        self.original = equipment
        source = equipment or copy_of
        self.saved_id: str | None = None
        self.setWindowTitle(f"Editar equipo «{equipment.id}»" if equipment else "Nuevo equipo")
        self.resize(760, 720)
        layout = QVBoxLayout(self)
        header = style.PageHeader(
            self.windowTitle(),
            "Los campos dependen de la categoría. Vacío = se hereda del modelo (se muestra en gris).",
        )
        layout.addWidget(header)

        identity = style.Card("Identificación", icon_name="equipos")
        form = QFormLayout()
        identity.body.addLayout(form)
        self.category = QComboBox()
        for category in sorted(library.categories.values(), key=lambda c: c.name):
            self.category.addItem(category.name, category.id)
        self.model = QComboBox()
        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText("p. ej. CAB-PT-292-03")
        self.reference = QLineEdit()
        self.reference.setPlaceholderText("Nº de inventario del laboratorio, p. ej. LE2333.001")
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Nombre en el inventario y en los certificados, p. ej. Analizador vectorial de redes")
        self.serial = QLineEdit()
        self.status = QComboBox()
        for key, name in STATUS_NAMES.items():
            self.status.addItem(name, key)
        self.location = QLineEdit()
        self.description = QLineEdit()
        form.addRow("Categoría", self.category)
        form.addRow("Modelo", self.model)
        form.addRow("Identificador *", self.id_edit)
        form.addRow("Referencia", self.reference)
        form.addRow("Denominación", self.name_edit)
        form.addRow("Nº de serie", self.serial)
        form.addRow("Estado", self.status)
        form.addRow("Ubicación", self.location)
        form.addRow("Descripción", self.description)
        layout.addWidget(identity)

        self.tabs = QTabWidget()
        self.fields_holder = QWidget()
        self.fields_layout = QVBoxLayout(self.fields_holder)
        self.fields_layout.setContentsMargins(4, 4, 4, 4)
        self.tabs.addTab(_scrolling(self.fields_holder), "Campos")

        calibration = QWidget()
        cal_form = QFormLayout(calibration)
        self.certificate = QLineEdit()
        self.laboratory = QLineEdit()
        self.issued = QLineEdit()
        self.issued.setPlaceholderText("AAAA-MM-DD")
        self.due = QLineEdit()
        self.due.setPlaceholderText("AAAA-MM-DD")
        cal_form.addRow("Certificado", self.certificate)
        cal_form.addRow("Laboratorio", self.laboratory)
        cal_form.addRow("Fecha de calibración", self.issued)
        cal_form.addRow("Próxima calibración", self.due)
        self.uncertainty_file = QLineEdit()
        self.uncertainty_file.setPlaceholderText("Fichero YAML de incertidumbres de la unidad (datasheet y certificado)")
        browse_uncertainty = QPushButton("Examinar…")
        browse_uncertainty.clicked.connect(self._browse_uncertainty_file)
        self.uncertainty_row = QWidget()
        uncertainty_row = QHBoxLayout(self.uncertainty_row)
        uncertainty_row.setContentsMargins(0, 0, 0, 0)
        uncertainty_row.addWidget(self.uncertainty_file, 1)
        uncertainty_row.addWidget(browse_uncertainty)
        self.uncertainty_info = QLabel()
        self.uncertainty_info.setWordWrap(True)
        self.uncertainty_info.setStyleSheet("color: #5b6b80;")
        cal_form.addRow("Incertidumbres", self.uncertainty_row)
        cal_form.addRow(self.uncertainty_info)
        self.calibration_form = cal_form
        self.tabs.addTab(calibration, "Calibración")

        self.unit_standards = UnitStandardsEditor(library, lambda: self.id_edit.text().strip() or "kit", self._unit_folder)
        self.unit_standards.changed.connect(self._update_kit_status)
        self.unit_standards.calibration_source = self._calibration_fields
        self.unit_standards.calibration_entered.connect(self._calibration_entered)
        self.due.textEdited.connect(lambda _t: self._update_kit_status())
        self.issued.textEdited.connect(lambda _t: self._update_kit_status())
        self.standards_tab_index = self.tabs.addTab(self.unit_standards, "Patrones")

        s_data = QWidget()
        s_form = QFormLayout(s_data)
        self.s_file = QLineEdit()
        self.s_file.setPlaceholderText("Fichero .sNp con los parámetros S calibrados")
        browse = QPushButton("Examinar…")
        browse.clicked.connect(self._browse_s_file)
        row = QHBoxLayout()
        row.addWidget(self.s_file, 1)
        row.addWidget(browse)
        self.s_reference = QLineEdit()
        self.s_reference.setPlaceholderText("Certificado o medida de la que proceden los datos")
        self.s_date = QLineEdit()
        self.s_date.setPlaceholderText("AAAA-MM-DD")
        self.s_info = QLabel()
        self.s_info.setStyleSheet("color: #5b6b80;")
        s_form.addRow("Fichero", row)
        s_form.addRow("Referencia", self.s_reference)
        s_form.addRow("Fecha de los datos", self.s_date)
        s_form.addRow(self.s_info)
        self.s_tab_index = self.tabs.addTab(s_data, "Datos S")

        connection = QWidget()
        con_form = QFormLayout(connection)
        self.simulated = QCheckBox("Usar el instrumento simulado (sin hardware)")
        self.resource = QLineEdit()
        self.resource.setPlaceholderText("TCPIP::192.168.0.50::hislip0::INSTR")
        self.timeout = QSpinBox()
        self.timeout.setRange(0, 600_000)
        self.timeout.setSingleStep(1000)
        self.timeout.setSuffix(" ms")
        self.timeout.setSpecialValueText("por defecto")
        self.driver_label = QLabel()
        con_form.addRow(self.simulated)
        con_form.addRow("Recurso VISA", self.resource)
        con_form.addRow("Tiempo de espera", self.timeout)
        con_form.addRow("Driver del modelo", self.driver_label)
        self.connection_tab_index = self.tabs.addTab(connection, "Conexión")

        self.notes = QPlainTextEdit()
        self.tabs.addTab(self.notes, "Notas")
        layout.addWidget(self.tabs, 1)

        buttons = QHBoxLayout()
        self.export_button = QPushButton(icon("exportar", style.PRIMARY.name()), "Exportar especificaciones…")
        self.export_button.setToolTip("Las especificaciones del equipo (las suyas, las de su modelo y su grupo) en un fichero .yaml")
        self.export_button.clicked.connect(lambda: self.export_specifications())
        buttons.addWidget(self.export_button)
        buttons.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Guardar")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

        self.form: FieldForm | None = None
        self.category.currentIndexChanged.connect(self._category_changed)
        self.model.currentIndexChanged.connect(self._model_changed)

        if source is not None:
            model = library.model_of(source)
            if model:
                self.category.setCurrentIndex(max(self.category.findData(model.category), 0))
        elif model_id and model_id in library.models:
            self.category.setCurrentIndex(max(self.category.findData(library.models[model_id].category), 0))
        self._category_changed()
        if source is not None:
            self.model.setCurrentIndex(max(self.model.findData(source.model_id), 0))
            self._load(source, copy=not self.editing)
        elif model_id:
            self.model.setCurrentIndex(max(self.model.findData(model_id), 0))
        if self.editing:
            self.category.setEnabled(False)
            self.id_edit.setReadOnly(True)

    # ── state ──────────────────────────────────────────────────────────────
    def _category_changed(self) -> None:
        category_id = self.category.currentData()
        self.model.blockSignals(True)
        self.model.clear()
        for model in sorted(self.library.models.values(), key=lambda m: m.display_name):
            if model.category == category_id:
                self.model.addItem(model.display_name, model.id)
        self.model.blockSignals(False)
        category = self.library.categories.get(category_id)
        self.tabs.setTabVisible(self.connection_tab_index, bool(category and category.has_connection))
        is_vna = category_id == "vna"  # the uncertainty engine is for VNA S-parameters
        self.calibration_form.setRowVisible(self.uncertainty_row, is_vna)
        self.calibration_form.setRowVisible(self.uncertainty_info, is_vna)
        self.tabs.setTabVisible(self.standards_tab_index, category_id == KIT_CATEGORY)
        self._model_changed()

    def _model_changed(self) -> None:
        current = {}  # what the user already typed survives a change of model
        if self.form is not None:
            for key, editor in self.form.editors.items():
                raw = editor.raw()
                if raw is not None:
                    current[key] = raw
        self._build_fields(current)
        model = self.library.models.get(self.model.currentData())
        self.driver_label.setText(DRIVERS.get(model.driver, model.driver or "—") if model else "—")
        self.unit_standards.load(model if model and model.category == KIT_CATEGORY else None, self.unit_standards.units)
        self._update_kit_status()

    def _unit_folder(self) -> Path:
        if self.original is not None and self.original.source_path:
            return self.original.source_path.parent
        return self.library.root / "catalogo" / "equipos"

    def _calibration_fields(self) -> Calibration:
        """The calibration of the unit as it is in the tab «Calibración» (dates that are not valid: none)."""

        def parsed(edit: QLineEdit, label: str) -> date | None:
            try:
                return _parse_date(edit.text(), label)
            except FieldError:
                return None

        return Calibration(
            certificate=self.certificate.text().strip() or None,
            laboratory=self.laboratory.text().strip() or None,
            issued=parsed(self.issued, "Fecha de calibración"),
            due=parsed(self.due, "Próxima calibración"),
        )

    def _calibration_entered(self, calibration: Calibration | None) -> None:
        """«Calibración del kit…»: its date, certificate and laboratory go to the tab «Calibración»."""
        if calibration is None:
            return
        if calibration.issued:
            self.issued.setText(calibration.issued.isoformat())
        if calibration.certificate:
            self.certificate.setText(calibration.certificate)
        if calibration.laboratory:
            self.laboratory.setText(calibration.laboratory)
        self._update_kit_status()

    def _update_kit_status(self) -> None:
        """Validity of the calibration of the kit and the state of its standards (tab «Patrones»)."""
        model = self.library.models.get(self.model.currentData())
        if model is None or model.category != KIT_CATEGORY:
            return
        try:
            issued = _parse_date(self.issued.text(), "Fecha de calibración")
            due = _parse_date(self.due.text(), "Próxima calibración")
        except FieldError:
            issued = due = None
        today = date.today()
        if due is None:
            text = "<b>Calibración del kit:</b> sin fecha de próxima calibración (pestaña «Calibración»)"
        elif due < today:
            text = f"<b style='color:#c0392b'>Calibración del kit caducada el {due:%d/%m/%Y}</b>: un setup no lo admite"
        elif due <= today + timedelta(days=CALIBRATION_WARNING_DAYS):
            text = f"<b style='color:#d98a00'>La calibración del kit caduca el {due:%d/%m/%Y}</b>"
        else:
            text = f"<b>Calibración del kit:</b> válida hasta el {due:%d/%m/%Y}"
        real = [unit.real_values for unit in self.unit_standards.units.values() if unit.real_values is not None]
        if real:
            dates = sorted({r.calibration_date for r in real if r.calibration_date})
            meet = sum(1 for r in real if r.verdict == "cumple")
            when = " del " + ", ".join(f"{d:%d/%m/%Y}" for d in dates) if dates else ""
            text += f"<br><b>Valores reales{when}:</b> {len(real)} patrones; {meet} cumplen la especificación del fabricante"
        probe = Equipment(id=self.id_edit.text().strip() or "kit", model_id=model.id, calibration=Calibration(issued=issued, due=due),
                          standards=self.unit_standards.units)
        probe.set_source_path(self.original.source_path if self.original else None)
        for issue in self.library.kit_issues(probe):
            color = "#c0392b" if issue.severity.name == "ERROR" else "#d98a00"
            text += f"<br><span style='color:{color}'>• {html.escape(issue.message.split(': ', 1)[-1])}</span>"
        self.unit_standards.set_status(text)

    def _build_fields(self, values: dict) -> None:
        if self.form is not None:
            self.form.setParent(None)
            self.form.deleteLater()
            self.form = None
        if getattr(self, "nominal_card", None) is not None:
            self.nominal_card.setParent(None)
            self.nominal_card.deleteLater()
            self.nominal_card = None
        if getattr(self, "coupler_card", None) is not None:
            self.coupler_card.setParent(None)
            self.coupler_card.deleteLater()
            self.coupler_card = None
        typed: list[tuple[str, str, str]] = []
        if getattr(self, "afcal_card", None) is not None:
            typed = self.afcal_editor.rows()  # what the user already typed survives a change of model
            self.afcal_card.setParent(None)
            self.afcal_card.deleteLater()
            self.afcal_card = None
        category = self.library.categories.get(self.category.currentData())
        model = self.library.models.get(self.model.currentData())
        if category is None:
            return
        group = self.library.group_of(model) if model is not None else None
        inherited = resolve(category.fields, model.values if model else {}, None, group.values if group else None)
        profile = profile_of(category.id)  # a coupler or an attenuator: its specification by bands
        keys = [key for key in category.fields if key not in profile.table_keys] if profile else None
        antenna = category.id == ANTENNA_CATEGORY
        if antenna:  # its calibrated factor goes in its table (0.23.1)
            keys = [key for key in (keys if keys is not None else category.fields) if key not in (ANTENNA_FACTOR_FIELD, ANTENNA_SPEC_FIELD, ANTENNA_REFERENCE_FIELD)]
        self.form = FieldForm(category.fields, "equipo", values, inherited, keys=keys)
        self.fields_layout.addWidget(self.form)
        if antenna:
            self.afcal_card = style.Card("Factor de antena calibrado (certificado)", icon_name="certificado")
            kind = inherited["tipo"].value if "tipo" in inherited else None
            self.afcal_editor = AntennaFactorEditor(CALIBRATED, antenna_unit(kind))
            if values.get(ANTENNA_FACTOR_FIELD) or not typed:
                load_antenna_factor(self.afcal_editor, self.library, values.get(ANTENNA_FACTOR_FIELD))
            else:
                self.afcal_editor.set_rows(typed)
            self.afcal_card.body.addWidget(self.afcal_editor)
        if profile:  # the RF parameters of its model and, if wanted, its own tolerances
            self.coupler_card = style.Card("Parámetros RF y tolerancias", icon_name="veredicto")
            self.coupler_spec = CouplerSpecCard({key: category.fields[key] for key in profile.table_keys if key in category.fields}, profile=profile)
            span = inherited.get("rango_frecuencia")
            self.coupler_spec.load(model_specification(model, group, profile.table_keys), values, range_start(span.value) if span else None)
            self.coupler_card.body.addWidget(self.coupler_spec)
            self.fields_layout.addWidget(self.coupler_card)
        if getattr(self, "afcal_card", None) is not None:
            self.fields_layout.addWidget(self.afcal_card)
        if category.id == CABLE_CATEGORY:  # with its length, its nominal values
            self.nominal_card = style.Card("Valores nominales con esta longitud", icon_name="veredicto")
            self.nominal = CableNominalCard()
            self.nominal_card.body.addWidget(self.nominal)
            self.fields_layout.addWidget(self.nominal_card)
            self.form.changed.connect(lambda: self._update_nominal(inherited))
            self._update_nominal(inherited)

    def _update_nominal(self, inherited: dict) -> None:
        if self.form is None or getattr(self, "nominal_card", None) is None:
            return
        fields = {key: resolved.value for key, resolved in inherited.items()}
        try:
            fields.update({key: editor.value() for key, editor in self.form.editors.items() if editor.raw() is not None})
        except FieldError:
            pass
        fields = {key: value.to_yaml() if hasattr(value, "to_yaml") else value for key, value in fields.items()}
        nominal = inherited.get("rango_frecuencia")
        self.nominal.update_values(fields, nominal.value if nominal is not None else None)

    def _load(self, equipment: Equipment, copy: bool) -> None:
        self.id_edit.setText("" if copy else equipment.id)
        self.reference.setText("" if copy else (equipment.reference or ""))
        self.name_edit.setText(equipment.name or "")
        self.serial.setText("" if copy else (equipment.serial_number or ""))
        self.status.setCurrentIndex(max(self.status.findData(equipment.status), 0))
        self.location.setText(equipment.location or "")
        self.description.setText(equipment.description or "")
        self.notes.setPlainText(equipment.notes or "")
        self._build_fields(dict(equipment.values))
        model = self.library.model_of(equipment)
        self.unit_standards.load(model if model and model.category == KIT_CATEGORY else None, {} if copy else equipment.standards)
        if equipment.calibration and not copy:
            c = equipment.calibration
            self.certificate.setText(c.certificate or "")
            self.laboratory.setText(c.laboratory or "")
            self.issued.setText(c.issued.isoformat() if c.issued else "")
            self.due.setText(c.due.isoformat() if c.due else "")
        if equipment.uncertainty_file and not copy:
            self.uncertainty_file.setText(equipment.uncertainty_file)
            self._describe_uncertainty(equipment)
        if equipment.s_parameters and not copy:
            s = equipment.s_parameters
            self.s_file.setText(s.file)
            self.s_reference.setText(s.reference)
            self.s_date.setText(s.measured_on.isoformat() if s.measured_on else "")
        if equipment.connection:
            self.simulated.setChecked(equipment.connection.simulated)
            self.resource.setText(equipment.connection.resource or "")
            self.timeout.setValue(equipment.connection.timeout_ms or 0)
        self._update_kit_status()

    def _describe_uncertainty(self, equipment: Equipment) -> None:
        try:
            engine = self.library.uncertainty_engine(equipment)
        except UncertaintyCalculationError as exc:
            self.uncertainty_info.setText(f"✖ {exc}")
            return
        due, valid, _warnings = engine.calibration_status()
        state = "" if valid is None else (" · calibración vigente" if valid else " · CALIBRACIÓN VENCIDA")
        serial = f" · nº {engine.serial_number}" if engine.serial_number else ""
        self.uncertainty_info.setText(
            f"{engine.document} · {engine.equipment_manufacturer} {engine.equipment_model}{serial} · "
            f"{len(engine.data.get('uncertainty_sources', []))} fuentes · vence {due or '—'}{state}"
        )

    def _browse_uncertainty_file(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Fichero de incertidumbres del VNA", str(self.library.root), "YAML (*.yaml *.yml)")
        if not filename:
            return
        try:
            UncertaintyEngine(filename)
        except (UncertaintyCalculationError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Incertidumbres", f"El fichero no es válido: {exc}")
            return
        self.uncertainty_file.setText(self.library.copy_uncertainty_file(Path(filename)))
        probe = Equipment(id="_", model_id=self.model.currentData() or "", uncertainty_file=self.uncertainty_file.text())
        probe.set_source_path(self.original.source_path if self.original else None)
        self._describe_uncertainty(probe)

    def _browse_s_file(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Fichero de parámetros S", str(self.library.root), "Touchstone (*.s1p *.s2p *.s3p *.s4p *.S1P *.S2P)"
        )
        if not filename:
            return
        try:
            data = read_touchstone(filename)
        except TouchstoneError as exc:
            QMessageBox.warning(self, "Datos S", f"El fichero no es válido: {exc}")
            return
        self.s_file.setText(self.library.copy_s_parameter_file(Path(filename)))
        self.s_info.setText(f"{data.n_ports} puertos · {len(data.frequencies)} puntos · {data.frequency_range}")
        if not self.s_date.text():
            self.s_date.setText(date.today().isoformat())

    # ── saving ─────────────────────────────────────────────────────────────
    def build(self) -> Equipment:
        equipment_id = self.id_edit.text().strip()
        if not equipment_id or not ID_PATTERN.match(equipment_id):
            raise FieldError("Indique un identificador (letras, números, «-», «_» o «.»)")
        if not self.editing and equipment_id in self.library.equipment:
            raise FieldError(f"Ya existe un equipo «{equipment_id}»")
        model_id = self.model.currentData()
        if model_id is None:
            raise FieldError("Elija un modelo (si no existe, créelo antes en el Catálogo)")
        assert self.form is not None
        errors = self.form.errors()
        if errors:
            raise FieldError("Campos no válidos:\n" + "\n".join(errors))
        category = self.library.categories[self.category.currentData()]
        model = self.library.models[model_id]
        group = self.library.group_of(model)
        inherited = resolve(category.fields, model.values, None, group.values if group else None)
        missing = self.form.missing_required(inherited)
        if missing:
            raise FieldError("Faltan campos obligatorios: " + ", ".join(missing))
        base = self.original.values if self.original else {}
        values = {k: v for k, v in base.items() if k not in self.form.editors}  # keep what the form does not show
        values.update(self.form.values())
        if getattr(self, "coupler_card", None) is not None:
            try:
                own = self.coupler_spec.values()
            except FieldError as exc:
                raise FieldError(f"Tolerancias propias: {exc}") from exc
            values = {k: v for k, v in values.items() if k not in self.coupler_spec.profile.table_keys} | {k: v for k, v in own.items() if v is not None}
        if getattr(self, "afcal_card", None) is not None:  # its calibrated factor: catalogo/factores_antena/<equipo>.afcal
            try:
                calibrated = self.afcal_editor.values()
            except FieldError as exc:
                raise FieldError(f"Factor de antena calibrado: {exc}") from exc
            values.pop(ANTENNA_FACTOR_FIELD, None)
            if calibrated is not None:
                values[ANTENNA_FACTOR_FIELD] = f"{ANTENNA_FACTOR_FOLDER}/{equipment_id}.afcal"
        calibration = None
        if any(edit.text().strip() for edit in (self.certificate, self.laboratory, self.issued, self.due)):
            calibration = Calibration(
                certificate=self.certificate.text().strip() or None,
                laboratory=self.laboratory.text().strip() or None,
                issued=_parse_date(self.issued.text(), "Fecha de calibración"),
                due=_parse_date(self.due.text(), "Próxima calibración"),
            )
        s_parameters = None
        if self.s_file.text().strip():
            s_parameters = SParameterData(
                file=self.s_file.text().strip(),
                reference=self.s_reference.text().strip(),
                measured_on=_parse_date(self.s_date.text(), "Fecha de los datos"),
            )
        connection = None
        if category.has_connection:
            connection = ConnectionSettings(
                simulated=self.simulated.isChecked(),
                resource=self.resource.text().strip() or None,
                timeout_ms=self.timeout.value() or None,
            )
        equipment = Equipment(
            id=equipment_id,
            model_id=model_id,
            reference=self.reference.text().strip() or None,
            name=self.name_edit.text().strip() or None,
            serial_number=self.serial.text().strip() or None,
            status=self.status.currentData(),
            description=self.description.text().strip() or None,
            values=values,
            connection=connection,
            calibration=calibration,
            s_parameters=s_parameters,
            uncertainty_file=(self.uncertainty_file.text().strip() or None) if category.id == "vna" else None,
            location=self.location.text().strip() or None,
            notes=self.notes.toPlainText().strip() or None,
            standards=dict(self.unit_standards.units) if category.id == KIT_CATEGORY else {},
        )
        equipment.set_source_path(self.original.source_path if self.original else None)
        return equipment

    def export_specifications(self, path: str | Path | None = None) -> Path | None:
        """The specifications of the equipment as they are in the form, to a .yaml file."""
        try:
            equipment = self.build()
        except (FieldError, ValueError) as exc:
            QMessageBox.warning(self, "Exportar especificaciones", str(exc))
            return None
        return export_specifications_dialog(self, self.library, equipment, path)

    def _save(self) -> None:
        try:
            equipment = self.build()
            if equipment.values.get(ANTENNA_FACTOR_FIELD) and getattr(self, "afcal_card", None) is not None:
                self.afcal_editor.save_afcal(self.library.root / equipment.values[ANTENNA_FACTOR_FIELD])
            self.library.save_equipment(equipment)
        except (FieldError, LibraryError, ValueError, OSError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.saved_id = equipment.id
        self.accept()


class ModelDialog(QDialog):
    """New model of a category or edition of an existing one (model-level fields)."""

    def __init__(
        self,
        library: Library,
        model: EquipmentModel | None = None,
        category_id: str | None = None,
        parent: QWidget | None = None,
        group_id: str | None = None,
    ):
        super().__init__(parent)
        self.library = library
        self.original = model
        self.saved_id: str | None = None
        self._initial_group = model.group_id if model else group_id
        self.setWindowTitle(f"Editar modelo «{model.display_name}»" if model else "Nuevo modelo")
        self.resize(900, 900)
        layout = QVBoxLayout(self)
        layout.addWidget(
            style.PageHeader(
                self.windowTitle(),
                "Valores comunes a todas las unidades del modelo y su especificación (pasa / falla al calibrarlas).",
            )
        )
        identity = style.Card("Identificación", icon_name="catalogo")
        form = QFormLayout()
        identity.body.addLayout(form)
        self.category = QComboBox()
        for category in sorted(library.categories.values(), key=lambda c: c.name):
            self.category.addItem(category.name, category.id)
        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText("p. ej. rs_znb20")
        self.group = QComboBox()
        self.group.setToolTip("Grupo del catálogo: sus valores son los de todos sus modelos (familia de cable, norma de LISN…)")
        self.manufacturer = QLineEdit()
        self.designation = QLineEdit()
        self.variant = QLineEdit()
        self.status = QLineEdit()
        self.status.setPlaceholderText("p. ej. PENDIENTE de verificar con el datasheet")
        self.description = QLineEdit()
        self.driver = QComboBox()
        self.driver.setEditable(True)
        self.driver.addItem("", None)
        for key, text in DRIVERS.items():
            self.driver.addItem(f"{key} — {text}", key)
        self.group_note = QLabel()
        self.group_note.setObjectName("pageSubtitle")
        self.group_note.setWordWrap(True)
        form.addRow("Categoría", self.category)
        form.addRow("Identificador *", self.id_edit)
        form.addRow("Grupo", self.group)
        form.addRow("", self.group_note)
        form.addRow("Fabricante *", self.manufacturer)
        form.addRow("Modelo *", self.designation)
        form.addRow("Variante", self.variant)
        form.addRow("Estado", self.status)
        form.addRow("Descripción", self.description)
        self.driver_row_label = QLabel("Driver")
        form.addRow(self.driver_row_label, self.driver)
        self.identity_form = form
        layout.addWidget(identity)
        # what the group gives: shown, not asked again
        self.inherited_card = QFrame()
        self.inherited_card.setObjectName("inherited")
        self.inherited_card.setStyleSheet(
            f"QFrame#inherited {{ background: #f3f4fb; border: 1px dashed {style.INDIGO.name()}; border-radius: 8px; }}"
        )
        inherited_layout = QVBoxLayout(self.inherited_card)
        inherited_head = QHBoxLayout()
        self.inherited_title = QLabel()
        self.inherited_title.setStyleSheet(f"color: {style.INDIGO.name()}; font-weight: 600;")
        self.edit_group_button = QPushButton(icon("editar", style.INDIGO.name()), "Editar grupo…")
        self.edit_group_button.clicked.connect(self.edit_group)
        inherited_head.addWidget(self.inherited_title, 1)
        inherited_head.addWidget(self.edit_group_button)
        self.inherited_text = QLabel()
        self.inherited_text.setWordWrap(True)
        self.inherited_text.setTextFormat(Qt.TextFormat.RichText)
        inherited_layout.addLayout(inherited_head)
        inherited_layout.addWidget(self.inherited_text)
        layout.addWidget(self.inherited_card)
        self.fields_holder = QWidget()
        self.fields_layout = QVBoxLayout(self.fields_holder)
        self.specs_card = style.Card("Especificaciones S (pasa / falla)", icon_name="veredicto")
        specs_note = QLabel(
            "Ficheros S2P/S1P con los valores de especificación del modelo. Al calibrar una unidad de este modelo "
            "(EUT de una plantilla de ensayo), la medida se compara con ellos. Se copian en «catalogo/especificaciones». "
            "Un cable también se puede especificar por fórmula (grupo «Especificación por fórmula»: K1, K2 y VSWR de los "
            "conectores); las tolerancias las fija la plantilla de ensayo."
        )
        specs_note.setObjectName("pageSubtitle")
        specs_note.setWordWrap(True)
        self.specs = SpecEditor(resolver=self._spec_path, importer=library.copy_spec_file)
        self.specs.setMinimumHeight(170)
        self.specs_card.body.addWidget(specs_note)
        self.specs_card.body.addWidget(self.specs)
        self.fields_layout.addWidget(self.specs_card)
        self.coupler_card = style.Card("Especificación del fabricante por bandas de frecuencia", icon_name="veredicto")
        coupler_note = QLabel(SPEC_TABLE_NOTE)
        self.coupler_note = coupler_note
        coupler_note.setObjectName("pageSubtitle")
        coupler_note.setWordWrap(True)
        self.coupler_table = CouplerSpecTable()  # rebuilt for the category (a coupler, an attenuator: ``_profile_table``)
        import_row = QHBoxLayout()
        self.import_button = QPushButton(icon("importar", style.PRIMARY.name()), "Importar especificaciones…")
        self.import_button.setToolTip(
            "Un fichero .yaml de especificaciones (el formato de los ficheros del laboratorio: bandas f_mhz con "
            "min / max), también los exportados por CAL-ELEKTRA: llena la tabla"
        )
        self.import_button.clicked.connect(lambda: self.import_specifications())
        import_row.addStretch(1)
        import_row.addWidget(self.import_button)
        self.coupler_card.body.addWidget(coupler_note)
        self.coupler_card.body.addLayout(import_row)
        self.coupler_card.body.addWidget(self.coupler_table)
        self.fields_layout.addWidget(self.coupler_card)
        self.probe_card = style.Card("Relación V/I (especificación del fabricante)", icon_name="veredicto")  # a current probe (0.22)
        self.probe_spec = ProbeSpecCard()
        self.probe_card.body.addWidget(self.probe_spec)
        self.fields_layout.addWidget(self.probe_card)
        self.afcal_card = style.Card("Especificación del factor de antena (fabricante)", icon_name="veredicto")  # an antenna (0.23.1)
        self.afcal_editor = AntennaFactorEditor(SPECIFICATION)
        self.afcal_card.body.addWidget(self.afcal_editor)
        self.fields_layout.addWidget(self.afcal_card)
        self.curve_card = style.Card("Curva de impedancia (especificación del fabricante)", icon_name="veredicto")  # a LISN (0.24)
        self.curve_editor = ImpedanceCurveEditor()
        self.curve_card.body.addWidget(self.curve_editor)
        self.fields_layout.addWidget(self.curve_card)
        self.kit_file: str | None = model.kit_file if model else None
        self.kit_card = style.Card("Patrones del kit", icon_name="catalogo")
        kit_note = QLabel(
            "Cada patrón con su definición: por el modelo de Keysight (línea offset y C0–C3 o L0–L3, el «Agilent model» "
            "de METAS VNA Tools), por datos (.sdatb con su incertidumbre, o .sNp) o sin definición (los adaptadores del "
            "through desconocido), y con sus especificaciones eléctricas (k = 2). Se pueden importar de un fichero de kit "
            "de Keysight (.ckt). Zr, rango y puntos: los campos del grupo «Patrones» y el rango del kit. El nº de serie y "
            "los datos del certificado de cada patrón van en cada unidad del kit (Inventario)."
        )
        kit_note.setObjectName("pageSubtitle")
        kit_note.setWordWrap(True)
        self.kit_editor = KitStandardsEditor(library, lambda: self.id_edit.text().strip() or "kit", self._kit_settings, self._model_folder)
        self.kit_editor.ckt_imported.connect(self._ckt_imported)
        self.kit_card.body.addWidget(kit_note)
        self.kit_card.body.addWidget(self.kit_editor)
        self.fields_layout.addWidget(self.kit_card)
        layout.addWidget(_scrolling(self.fields_holder), 1)
        buttons = QHBoxLayout()
        self.export_button = QPushButton(icon("exportar", style.PRIMARY.name()), "Exportar especificaciones…")
        self.export_button.setToolTip("Las especificaciones del modelo (con lo que da su grupo) en un fichero .yaml")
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
        self.category.currentIndexChanged.connect(self._category_changed)
        self.group.currentIndexChanged.connect(lambda _i: self._group_changed())
        initial = model.category if model else category_id
        if initial:
            self.category.setCurrentIndex(max(self.category.findData(initial), 0))
        self._category_changed()
        if model is not None:
            self.category.setEnabled(False)
            self.id_edit.setText(model.id)
            self.id_edit.setReadOnly(True)
            self.manufacturer.setText(model.manufacturer)
            self.designation.setText(model.designation)
            self.variant.setText(model.variant or "")
            self.status.setText(model.status or "")
            self.description.setText(model.description or "")
            if model.driver:
                index = self.driver.findData(model.driver)
                if index >= 0:
                    self.driver.setCurrentIndex(index)
                else:
                    self.driver.setEditText(model.driver)
            self._build_fields(dict(model.values))
            self.specs.load(model.s_specifications)
            self.kit_editor.load(model.standards)
        self._show_group()

    def _spec_path(self, reference: str) -> Path:
        path = Path(reference)
        if path.is_absolute():
            return path
        base = self.original.source_path.parent if self.original and self.original.source_path else self.library.root / "catalogo" / "modelos"
        return (base / path).resolve()

    def _category_changed(self) -> None:
        category = self.library.categories.get(self.category.currentData())
        visible = bool(category and category.has_connection)
        self.driver.setVisible(visible)
        self.driver_row_label.setVisible(visible)
        ports = len(category.ports) if category is not None and isinstance(category.ports, list) else 2
        self.specs.set_traces(("S11", "S21", "S12", "S22") if ports >= 2 else ("S11",))
        is_kit = bool(category and category.id == KIT_CATEGORY)
        profile = profile_of(category.id if category else None)
        is_probe = bool(category and category.id == PROBE_CATEGORY)
        if profile is not None:
            self._profile_table(profile)
            antenna = profile is ANTENNA_PROFILE
            self.coupler_card.set_title("Diagrama y centro de fase por bandas de frecuencia" if antenna else "Especificación del fabricante por bandas de frecuencia")
            self.coupler_note.setText(ANTENNA_TABLE_NOTE if antenna else SPEC_TABLE_NOTE)
        self.kit_card.setVisible(is_kit)
        # a kit is not the EUT of a test; a coupler, an attenuator or a JIG, by bands; a current probe, its V/I ratio
        self.specs_card.setVisible(not is_kit and profile is None and not is_probe)
        self.coupler_card.setVisible(profile is not None)
        self.probe_card.setVisible(is_probe)
        self.afcal_card.setVisible(bool(category and category.id == ANTENNA_CATEGORY))
        self.curve_card.setVisible(bool(category and category.id == LISN_CATEGORY))
        self.import_button.setVisible(profile in (COUPLER, ATTENUATOR))  # the files of the laboratory: couplers and attenuators
        lisn = bool(category and category.id == LISN_CATEGORY)
        for widget in (self.variant, self.status):  # a coupler, an attenuator, a JIG, a probe or a LISN: its model, without variants nor states
            self.identity_form.setRowVisible(widget, profile is None and not is_probe and not lisn)
        selected = self.group.currentData() or self._initial_group
        self.group.blockSignals(True)
        self.group.clear()
        if not (category and category.group_required):
            self.group.addItem("— sin grupo —", None)
        for group in sorted((g for g in self.library.groups.values() if category and g.category == category.id), key=lambda g: g.name):
            self.group.addItem(group.name, group.id)
        self.group.setCurrentIndex(max(self.group.findData(selected), 0))
        self.group.blockSignals(False)
        self._build_fields({})
        self._show_group()

    def current_group(self) -> EquipmentGroup | None:
        return self.library.groups.get(self.group.currentData() or "")

    def _group_changed(self) -> None:
        values = {}
        if self.form is not None:
            try:
                values = self.form.values()
            except FieldError:
                values = {}
        self._build_fields(values)
        self._show_group()

    def _show_group(self) -> None:
        """What the group gives: in a card, not asked again; the manufacturer of the family, taken."""
        category = self.library.categories.get(self.category.currentData())
        group = self.current_group()
        required = bool(category and category.group_required)
        if required and self.group.count() == 0:
            self.group_note.setText(f"Los modelos de «{category.name}» van en un grupo (su familia): cree primero el grupo en el catálogo.")
        elif required:
            self.group_note.setText("Un modelo de esta categoría va en un grupo: lo que da el grupo no se vuelve a preguntar.")
        else:
            self.group_note.setText("")
        self.group_note.setVisible(bool(self.group_note.text()))
        self.inherited_card.setVisible(group is not None)
        if group is not None and group.manufacturer:
            self.manufacturer.setText(group.manufacturer)
            self.manufacturer.setReadOnly(True)
            self.manufacturer.setToolTip("El del grupo; se cambia en el grupo")
        else:
            self.manufacturer.setReadOnly(False)
            self.manufacturer.setToolTip("")
        if group is None or category is None:
            return
        self.inherited_title.setText(f"Del grupo {group.name} · no se vuelve a preguntar")
        resolved = self.library.model_fields(EquipmentModel(id="_", category=category.id, manufacturer="-", designation="-", group_id=group.id))
        given = {key: field for key, field in resolved.items() if field.value is not None and field.source == "grupo" and field.spec.in_form}
        rows = [("Conectores de la familia", ", ".join(FAMILIES.get(f, f) for f in group.connectors))] if group.connectors else []
        if category.id == CABLE_CATEGORY:  # the essentials of the family, in a few lines
            if "rango_frecuencia" in given:
                rows.append(("Rango", given.pop("rango_frecuencia").text))
            electrical = [given.pop(key).text for key in ("impedancia_nominal_ohm", "retardo_ns_m", "velocidad_propagacion_pct") if key in given]
            if electrical:
                rows.append(("Impedancia · retardo", " · ".join(electrical)))
            spec = cable_specification({key: field.value.to_yaml() if hasattr(field.value, "to_yaml") else field.value for key, field in resolved.items()} | {"longitud_m": 1.0}, 0.0, None, None)
            if spec is not None and spec.has_attenuation:
                rows.append(("Atenuación", spec.formula_text().rsplit(", L =", 1)[0]))
            bends = [given.pop(key).text + suffix for key, suffix in (("radio_curvatura_estatico_mm", " fijo"), ("radio_curvatura_dinamico_mm", " en movimiento")) if key in given]
            if bends:
                rows.append(("Radios de curvatura", " · ".join(bends)))
            others = [field.spec.label for key, field in given.items() if field.spec.group not in ("Especificación",) and key != "tipo_cable"]
            if others:
                rows.append(("Más datos de la hoja", ", ".join(others)))
        else:
            for key, field in given.items():  # a range of the model level: the model can reduce it (0.20)
                reducible = key == "rango_frecuencia" and field.spec.level in ("modelo", "ambos")
                text = field.text
                referenced = self.library.models.get(str(field.value)) if field.spec.model_category else None
                if referenced is not None:  # a model of the catalogue (the reference JIG of probes): its name, not its id
                    text = referenced.display_name
                rows.append((field.spec.label, text + (" (el modelo puede reducirlo, no ampliarlo)" if reducible else "")))
        self.inherited_text.setText(
            "".join(f"<span style='color:#5b6b80'>{html.escape(k)}:</span> {html.escape(v)}<br>" for k, v in rows) or "El grupo no da valores."
        )

    def edit_group(self) -> None:
        """The group, in its own steps; its values come back to this form."""
        group = self.current_group()
        if group is None:
            return
        dialog = GroupDialog(self.library, group, parent=self)
        if dialog.exec() and dialog.saved_id:
            self._group_changed()

    def _model_folder(self) -> Path:
        if self.original is not None and self.original.source_path:
            return self.original.source_path.parent
        return self.library.root / "catalogo" / "modelos"

    def _kit_settings(self) -> KitSettings:
        """Zr, range and points of the kit as they are now in the form."""
        try:
            values = self.form.values() if self.form is not None else {}
        except FieldError:
            values = {}
        probe = EquipmentModel(
            id=self.id_edit.text().strip() or "kit",
            category=self.category.currentData() or KIT_CATEGORY,
            manufacturer=self.manufacturer.text().strip() or "—",
            designation=self.designation.text().strip() or self.id_edit.text().strip() or "kit",
            values=values,
        )
        return self.library.kit_settings(probe)

    def _ckt_imported(self, kit: CktKit, path: Path) -> None:
        """What the .ckt says of the kit fills the empty fields; the .ckt is kept in the library."""
        if not self.designation.text().strip():
            self.designation.setText(kit.label)
        if not self.description.text().strip() and kit.description:
            self.description.setText(kit.description)
        if self.form is not None:
            for key, value in (("familia_conector", kit.family), ("nombre_kit_vna", kit.label)):
                editor = self.form.editors.get(key)
                if editor is not None and value and editor.raw() is None:
                    editor.set_value(value)
        self.kit_file, _digest = self.library.copy_standard_file(path, self.id_edit.text().strip() or kit.label)

    def _build_fields(self, values: dict) -> None:
        """The fields of the model: in a group, without those of the group (shown above) and with the inherited values."""
        if self.form is not None:
            self.form.setParent(None)
            self.form.deleteLater()
        category = self.library.categories.get(self.category.currentData())
        specs = category.fields if category else {}
        group = self.current_group() if hasattr(self, "inherited_card") else None
        keys = [key for key, spec in specs.items() if spec.level != "grupo"] if group is not None else None
        profile = profile_of(category.id if category is not None else None)
        if profile is not None:  # the specification goes in its table
            table_keys = profile.table_keys
            keys = [key for key in (keys if keys is not None else specs) if key not in table_keys]
            self.coupler_table.specs = {key: specs[key] for key in table_keys if key in specs}
            if any(values.get(key) is not None for key in table_keys):  # loading a model (a change of group keeps the table)
                self.coupler_table.load({key: values.get(key) for key in table_keys})
        if category is not None and category.id == ANTENNA_CATEGORY:  # the specification of the factor in its table (0.23.1)
            keys = [key for key in (keys if keys is not None else specs) if key not in (ANTENNA_SPEC_FIELD, ANTENNA_FACTOR_FIELD, ANTENNA_REFERENCE_FIELD)]
            if ANTENNA_SPEC_FIELD in values or ANTENNA_REFERENCE_FIELD in values:  # loading a model (a change of group keeps the table)
                load_antenna_factor(self.afcal_editor, self.library, values.get(ANTENNA_SPEC_FIELD))
                self.afcal_editor.set_reference(values.get(ANTENNA_REFERENCE_FIELD))
        if category is not None and category.id == LISN_CATEGORY:  # the impedance curve in its table (0.24)
            keys = [key for key in (keys if keys is not None else specs) if key not in (LISN_SPEC_FIELD, LISN_REFERENCE_FIELD)]
            if LISN_SPEC_FIELD in values or LISN_REFERENCE_FIELD in values:
                load_impedance_curve(self.curve_editor, self.library, values.get(LISN_SPEC_FIELD))
                self.curve_editor.set_reference(values.get(LISN_REFERENCE_FIELD))
        if category is not None and category.id == PROBE_CATEGORY:  # the V/I ratio goes in its card (0.22)
            keys = [key for key in (keys if keys is not None else specs) if key not in PROBE_CARD_KEYS]
            if any(values.get(key) is not None for key in PROBE_CARD_KEYS):
                self.probe_spec.load(values)
            span = values.get("rango_frecuencia")
            try:
                self.probe_spec.set_range(FrequencyRange.parse(span) if span else None)
            except (UnitError, ValueError):
                self.probe_spec.set_range(None)
        self.inherited = resolve(specs, {}, None, group.values) if group is not None else {}
        self.form = FieldForm(specs, "modelo", values, self.inherited, keys=keys)
        if group is not None:
            for editor in self.form.editors.values():
                editor.limit_families(group.connectors)  # the connectors of the family
        self.fields_layout.insertWidget(0, self.form)
        if category is not None and category.id == ANTENNA_CATEGORY:  # 0.23: what its type uses (0.23.2: that of its group)
            if "tipo" in self.form.editors:
                self.form.editors["tipo"].changed.connect(self._antenna_sections)
            self._antenna_sections()

    def _antenna_sections(self) -> None:
        """An antenna: the dipoles of an LPDA, the rod of a monopole and the loop, only for the types that use them."""
        if self.form is None:
            return
        if "tipo" in self.form.editors:  # a model without group (a library of before 0.23.2)
            kind = self.form.editors["tipo"].raw()
        else:  # its group gives it
            kind = self.inherited["tipo"].value if "tipo" in self.inherited else None
        self.afcal_editor.set_unit(antenna_unit(kind))
        shown = {
            "Centro de fase": True,
            "Varilla": kind == "monopolo",
            "Cuadro": kind == "cuadro",
        }
        lpda = kind in ("log_periodica", "hibrida")
        for box in self.form.findChildren(QGroupBox):
            if box.title() in shown:
                box.setVisible(shown[box.title()])
        for box in self.form.findChildren(QGroupBox):
            if box.title() == "Centro de fase":
                layout = box.layout()
                if isinstance(layout, QFormLayout):
                    for key, editor in self.form.editors.items():
                        if key.startswith("lpda_"):
                            layout.setRowVisible(editor, lpda)

    def build(self) -> EquipmentModel:
        model_id = self.id_edit.text().strip()
        if not model_id or not ID_PATTERN.match(model_id):
            raise FieldError("Indique un identificador (letras, números, «-», «_» o «.»)")
        if self.original is None and model_id in self.library.models:
            raise FieldError(f"Ya existe un modelo «{model_id}»")
        if not self.manufacturer.text().strip() or not self.designation.text().strip():
            raise FieldError("Indique fabricante y modelo")
        assert self.form is not None
        errors = self.form.errors()
        if errors:
            raise FieldError("Campos no válidos:\n" + "\n".join(errors))
        category_id = self.category.currentData()
        category = self.library.categories[category_id]
        if category.group_required and not self.group.currentData():
            raise FieldError(f"Un modelo de «{category.name}» va en un grupo: elija su grupo o créelo en el catálogo")
        missing = [
            editor.spec.label
            for key, editor in self.form.editors.items()
            if editor.spec.required and editor.spec.level in ("grupo", "modelo") and editor.raw() is None
            and not (key in self.inherited and self.inherited[key].value is not None)  # the group gives it
        ]
        if missing:
            raise FieldError("Faltan campos obligatorios: " + ", ".join(missing))
        base = self.original.values if self.original else {}
        values = {k: v for k, v in base.items() if k not in self.form.editors}  # what the form does not show is kept
        values.update(self.form.values())
        group = self.current_group()
        own_range, group_range = values.get("rango_frecuencia"), (group.values.get("rango_frecuencia") if group is not None else None)
        if own_range is not None and group_range is not None:  # a model only reduces the range of its group
            try:
                own, family = FrequencyRange.parse(own_range), FrequencyRange.parse(group_range)
            except (UnitError, ValueError):
                own = family = None
            if own is not None and family is not None and not family.contains(own):
                raise FieldError(f"El rango del modelo ({own}) no puede ser más amplio que el de su grupo «{group.name}» ({family}): solo puede reducirlo")
        profile = profile_of(category_id)
        if profile is not None:
            try:
                bands = self.coupler_table.values()
            except FieldError as exc:
                raise FieldError(f"Especificación del fabricante: {exc}") from exc
            values = {k: v for k, v in values.items() if k not in profile.table_keys} | {k: v for k, v in bands.items() if v is not None}
        if category_id == ANTENNA_CATEGORY:  # the .afcal of the manufacturer: catalogo/factores_antena/<modelo>.afcal (0.23.1)
            try:
                declared = self.afcal_editor.values()
            except FieldError as exc:
                raise FieldError(f"Especificación del factor de antena: {exc}") from exc
            values.pop(ANTENNA_SPEC_FIELD, None)
            values.pop(ANTENNA_REFERENCE_FIELD, None)
            if declared is not None:
                values[ANTENNA_SPEC_FIELD] = f"{ANTENNA_FACTOR_FOLDER}/{model_id}.afcal"
                if self.afcal_editor.reference():
                    values[ANTENNA_REFERENCE_FIELD] = self.afcal_editor.reference()
        if category_id == LISN_CATEGORY:  # the CSV of the manufacturer: catalogo/impedancias_lisn/<modelo>.csv (0.24)
            try:
                declared = self.curve_editor.values()
            except FieldError as exc:
                raise FieldError(f"Curva de impedancia: {exc}") from exc
            values.pop(LISN_SPEC_FIELD, None)
            values.pop(LISN_REFERENCE_FIELD, None)
            if declared is not None:
                values[LISN_SPEC_FIELD] = f"{LISN_CURVE_FOLDER}/{model_id}.csv"
                if self.curve_editor.reference():
                    values[LISN_REFERENCE_FIELD] = self.curve_editor.reference()
        if category_id == PROBE_CATEGORY:  # its V/I ratio: a fixed value or a formula of f (0.22)
            ratio = self.probe_spec.values()
            values = {k: v for k, v in values.items() if k not in PROBE_CARD_KEYS} | {k: v for k, v in ratio.items() if v is not None}
        communication = dict(self.original.communication or {}) if self.original else {}
        driver = self.driver.currentData() if self.driver.currentIndex() > 0 else (self.driver.currentText().split(" — ")[0].strip() or None)
        if category.has_connection:
            if driver:
                communication["driver"] = driver
            else:
                communication.pop("driver", None)
        try:
            s_specifications = self.specs.specs()
        except ValueError as exc:
            raise FieldError(f"Especificaciones S: {exc}") from exc
        standards = self.kit_editor.standards() if category_id == KIT_CATEGORY else (list(self.original.standards) if self.original else [])
        update = dict(
            standards=standards,
            kit_file=self.kit_file if category_id == KIT_CATEGORY else None,
            id=model_id,
            category=category_id,
            group_id=self.group.currentData(),
            manufacturer=self.manufacturer.text().strip(),
            designation=self.designation.text().strip(),
            variant=(self.variant.text().strip() or None) if profile is None and category_id not in (PROBE_CATEGORY, LISN_CATEGORY) else None,
            status=(self.status.text().strip() or None) if profile is None and category_id not in (PROBE_CATEGORY, LISN_CATEGORY) else None,
            description=self.description.text().strip() or None,
            values=values,
            communication=communication or None,
            s_specifications=s_specifications if profile is None and category_id != PROBE_CATEGORY else [],
        )
        if self.original is not None:
            model = self.original.model_copy(update=update)
            model.set_source_path(self.original.source_path)
        else:
            model = EquipmentModel(**update)
        return model

    def _profile_table(self, profile: SpecProfile) -> None:
        """The table of the specification of the category (a coupler or an attenuator), rebuilt when it changes."""
        if self.coupler_table.profile is profile:
            return
        layout = self.coupler_card.body
        index = layout.indexOf(self.coupler_table)
        old = self.coupler_table
        layout.removeWidget(old)
        old.hide()
        old.deleteLater()  # Qt deletes it (it keeps its parent): no second deletion from Python
        self.coupler_table = CouplerSpecTable(profile=profile, parent=self.coupler_card)
        layout.insertWidget(index, self.coupler_table)

    def import_specifications(self, path: str | Path | None = None) -> bool:
        """The specification of a coupler or an attenuator from a .yaml file (in the format of the laboratory, as
        CAL-ELEKTRA exports it, or the ``especificaciones`` of an export before 0.20) into its table and its form."""
        if path is None:
            filename, _ = QFileDialog.getOpenFileName(self, "Importar especificaciones", str(self.library.root), "YAML (*.yaml *.yml)")
            if not filename:
                return False
            path = filename
        try:
            data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("el fichero no es un documento YAML")
            attenuator = self.coupler_table.profile is ATTENUATOR
            if isinstance(data.get("especificaciones"), dict):
                values = data["especificaciones"]
            else:
                values = attenuator_values_from_rf(data) if attenuator else coupler_values_from_rf(data)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            QMessageBox.warning(self, "Importar especificaciones", f"No se puede leer «{Path(path).name}»: {exc}")
            return False
        keys = self.coupler_table.profile.table_keys
        self.coupler_table.load({key: values.get(key) for key in keys})
        for key, value in values.items():  # the range (a model without group) and the data of the datasheet
            editor = self.form.editors.get(key) if self.form is not None and key not in keys else None
            if value is not None and editor is not None:
                editor.set_value(value)
        return True

    def export_specifications(self, path: str | Path | None = None) -> Path | None:
        """The specifications of the model as they are in the form, to a .yaml file."""
        try:
            model = self.build()
        except (FieldError, ValueError) as exc:
            QMessageBox.warning(self, "Exportar especificaciones", str(exc))
            return None
        return export_specifications_dialog(self, self.library, model, path)

    def _save(self) -> None:
        try:
            model = self.build()
            if model.values.get(ANTENNA_SPEC_FIELD) and model.category == ANTENNA_CATEGORY:
                self.afcal_editor.save_afcal(self.library.root / model.values[ANTENNA_SPEC_FIELD])
            if model.values.get(LISN_SPEC_FIELD) and model.category == LISN_CATEGORY:
                self.curve_editor.save_csv(self.library.root / model.values[LISN_SPEC_FIELD])
            self.library.save_model(model)
        except (FieldError, LibraryError, ValueError, OSError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.saved_id = model.id
        self.accept()


def confirm_delete_equipment(library: Library, equipment_id: str, parent: QWidget) -> bool:
    users = library.references_to(equipment_id)
    if users:
        QMessageBox.warning(
            parent,
            "Eliminar equipo",
            f"«{equipment_id}» se usa en los setups: {', '.join(users)}.\nQuítelo de esos setups antes de eliminarlo.",
        )
        return False
    templates = library.templates_using(equipment_id=equipment_id)
    if templates:
        QMessageBox.warning(
            parent,
            "Eliminar equipo",
            f"«{equipment_id}» es el EUT de las plantillas de ensayo: {', '.join(templates)}.\nCámbielas antes de eliminarlo.",
        )
        return False
    answer = QMessageBox.question(
        parent,
        "Eliminar equipo",
        f"¿Eliminar «{equipment_id}» del inventario? Se borrará su fichero YAML (los datos S se conservan).",
    )
    if answer != QMessageBox.StandardButton.Yes:
        return False
    try:
        library.delete_equipment(equipment_id)
    except (LibraryError, OSError) as exc:
        QMessageBox.warning(parent, "Eliminar equipo", str(exc))
        return False
    return True

