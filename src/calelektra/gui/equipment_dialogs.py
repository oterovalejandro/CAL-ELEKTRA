"""Dialogs to create and edit equipment and models; the fields come from the category."""

from __future__ import annotations

import html
import re
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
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
from calelektra.catalog.library import Library, LibraryError
from calelektra.catalog.model import (
    STATUS_NAMES,
    Calibration,
    ConnectionSettings,
    Equipment,
    EquipmentGroup,
    EquipmentModel,
    SParameterData,
)
from calelektra.core.touchstone import TouchstoneError, read_touchstone
from calelektra.gui import style
from calelektra.gui.field_form import FieldForm
from calelektra.gui.kit_standards import KitStandardsEditor, UnitStandardsEditor
from calelektra.gui.template_widgets import SpecEditor
from calelektra.instruments.factory import DRIVERS
from calelektra.kits import CktKit, KitSettings
from calelektra.setups.analysis import CALIBRATION_WARNING_DAYS
from calelektra.uncertainty.engine import UncertaintyCalculationError, UncertaintyEngine

ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$")
KIT_CATEGORY = "kit_calibracion"


def _parse_date(text: str, label: str) -> date | None:
    text = text.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise FieldError(f"«{label}»: fecha no válida «{text}» (use AAAA-MM-DD)") from exc


def _scrolling(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(widget)
    return area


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
        category = self.library.categories.get(self.category.currentData())
        model = self.library.models.get(self.model.currentData())
        if category is None:
            return
        inherited = resolve(category.fields, model.values if model else {})
        self.form = FieldForm(category.fields, "equipo", values, inherited)
        self.fields_layout.addWidget(self.form)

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
        inherited = resolve(category.fields, model.values)
        missing = self.form.missing_required(inherited)
        if missing:
            raise FieldError("Faltan campos obligatorios: " + ", ".join(missing))
        base = self.original.values if self.original else {}
        values = {k: v for k, v in base.items() if k not in category.fields}  # keep unknown keys
        values.update(self.form.values())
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
        elif category.requires_s_parameters:
            raise FieldError(f"La categoría «{category.name}» necesita su fichero de parámetros S (pestaña Datos S)")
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

    def _save(self) -> None:
        try:
            equipment = self.build()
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
        self.resize(860, 820)
        layout = QVBoxLayout(self)
        layout.addWidget(
            style.PageHeader(
                self.windowTitle(),
                "Valores comunes a todas las unidades del modelo y sus especificaciones S (pasa / falla al calibrarlas).",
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
        form.addRow("Categoría", self.category)
        form.addRow("Identificador *", self.id_edit)
        form.addRow("Grupo", self.group)
        form.addRow("Fabricante *", self.manufacturer)
        form.addRow("Modelo *", self.designation)
        form.addRow("Variante", self.variant)
        form.addRow("Estado", self.status)
        form.addRow("Descripción", self.description)
        self.driver_row_label = QLabel("Driver")
        form.addRow(self.driver_row_label, self.driver)
        layout.addWidget(identity)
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
        self.category.currentIndexChanged.connect(self._category_changed)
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
        self.kit_card.setVisible(is_kit)
        self.specs_card.setVisible(not is_kit)  # a kit is not the EUT of a test
        selected = self.group.currentData() or self._initial_group
        self.group.blockSignals(True)
        self.group.clear()
        self.group.addItem("— sin grupo —", None)
        for group in sorted((g for g in self.library.groups.values() if category and g.category == category.id), key=lambda g: g.name):
            self.group.addItem(group.name, group.id)
        self.group.setCurrentIndex(max(self.group.findData(selected), 0))
        self.group.blockSignals(False)
        self._build_fields({})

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
        if self.form is not None:
            self.form.setParent(None)
            self.form.deleteLater()
        category = self.library.categories.get(self.category.currentData())
        self.form = FieldForm(category.fields if category else {}, "modelo", values)
        self.fields_layout.insertWidget(0, self.form)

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
        missing = [
            editor.spec.label
            for editor in self.form.editors.values()
            if editor.spec.required and editor.spec.level == "modelo" and editor.raw() is None
        ]
        if missing:
            raise FieldError("Faltan campos obligatorios: " + ", ".join(missing))
        category_id = self.category.currentData()
        category = self.library.categories[category_id]
        base = self.original.values if self.original else {}
        values = {k: v for k, v in base.items() if k not in category.fields}
        values.update(self.form.values())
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
            variant=self.variant.text().strip() or None,
            status=self.status.text().strip() or None,
            description=self.description.text().strip() or None,
            values=values,
            communication=communication or None,
            s_specifications=s_specifications,
        )
        if self.original is not None:
            model = self.original.model_copy(update=update)
            model.set_source_path(self.original.source_path)
        else:
            model = EquipmentModel(**update)
        return model

    def _save(self) -> None:
        try:
            model = self.build()
            self.library.save_model(model)
        except (FieldError, LibraryError, ValueError, OSError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.saved_id = model.id
        self.accept()


class GroupDialog(QDialog):
    """New group of models of a category or edition of an existing one: what its models and EUT share."""

    def __init__(self, library: Library, group: EquipmentGroup | None = None, category_id: str | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.original = group
        self.saved_id: str | None = None
        self.setWindowTitle(f"Editar grupo «{group.name}»" if group else "Nuevo grupo")
        self.resize(820, 760)
        layout = QVBoxLayout(self)
        layout.addWidget(
            style.PageHeader(
                self.windowTitle(),
                "Lo que comparten sus modelos y sus EUT y afecta al hardware setup y a los criterios de aceptación: los cables "
                "de una familia, las LISN de una norma, los acopladores de un rango y un acoplamiento. Las plantillas de ensayo "
                "se asocian a un grupo.",
            )
        )
        identity = style.Card("Identificación", icon_name="catalogo")
        form = QFormLayout()
        identity.body.addLayout(form)
        self.category = QComboBox()
        for category in sorted(library.categories.values(), key=lambda c: c.name):
            self.category.addItem(category.name, category.id)
        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText("p. ej. sucoflex_118")
        self.name = QLineEdit()
        self.name.setPlaceholderText("p. ej. SUCOFLEX 118")
        self.criterion = QComboBox()
        self.criterion.setEditable(True)
        self.criterion.addItems(["familia", "norma", "rango y acoplamiento", "conector"])
        self.connectors = QLineEdit()
        self.connectors.setPlaceholderText("Familias de conector de sus unidades, separadas por comas: N, 3.5 mm, SMA")
        self.description = QLineEdit()
        form.addRow("Categoría", self.category)
        form.addRow("Identificador *", self.id_edit)
        form.addRow("Nombre *", self.name)
        form.addRow("Agrupa por", self.criterion)
        form.addRow("Conectores", self.connectors)
        form.addRow("Descripción", self.description)
        layout.addWidget(identity)
        self.fields_holder = QWidget()
        self.fields_layout = QVBoxLayout(self.fields_holder)
        layout.addWidget(_scrolling(self.fields_holder), 1)
        buttons = QHBoxLayout()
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
        self.category.currentIndexChanged.connect(lambda _i: self._build_fields({}))
        initial = group.category if group else category_id
        if initial:
            self.category.setCurrentIndex(max(self.category.findData(initial), 0))
        self._build_fields(dict(group.values) if group else {})
        if group is not None:
            self.category.setEnabled(False)
            self.id_edit.setText(group.id)
            self.id_edit.setReadOnly(True)
            self.name.setText(group.name)
            self.criterion.setEditText(group.criterion or "")
            self.connectors.setText(", ".join(group.connectors))
            self.description.setText(group.description or "")

    def _build_fields(self, values: dict) -> None:
        if self.form is not None:
            self.form.setParent(None)
            self.form.deleteLater()
        category = self.library.categories.get(self.category.currentData())
        self.form = FieldForm(category.fields if category else {}, "grupo", values)
        self.fields_layout.insertWidget(0, self.form)

    def build(self) -> EquipmentGroup:
        group_id = self.id_edit.text().strip()
        if not group_id or not ID_PATTERN.match(group_id):
            raise FieldError("Indique un identificador (letras, números, «-», «_» o «.»)")
        if self.original is None and group_id in self.library.groups:
            raise FieldError(f"Ya existe un grupo «{group_id}»")
        if not self.name.text().strip():
            raise FieldError("Indique el nombre del grupo")
        assert self.form is not None
        errors = self.form.errors()
        if errors:
            raise FieldError("Campos no válidos:\n" + "\n".join(errors))
        category = self.library.categories[self.category.currentData()]
        base = self.original.values if self.original else {}
        values = {k: v for k, v in base.items() if k not in category.fields}
        values.update(self.form.values())
        connectors = [c.strip() for c in self.connectors.text().split(",") if c.strip()]
        data = dict(
            id=group_id,
            name=self.name.text().strip(),
            category=category.id,
            criterion=self.criterion.currentText().strip() or None,
            description=self.description.text().strip() or None,
            connectors=connectors,
            values=values,
        )
        try:
            if self.original is not None:
                group = EquipmentGroup.model_validate({**self.original.model_dump(by_alias=False), **data})
                group.set_source_path(self.original.source_path)
            else:
                group = EquipmentGroup.model_validate(data)
        except ValueError as exc:
            raise FieldError(str(exc)) from exc
        return group

    def _save(self) -> None:
        try:
            group = self.build()
            self.library.save_group(group)
        except (FieldError, LibraryError, ValueError, OSError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.saved_id = group.id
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

