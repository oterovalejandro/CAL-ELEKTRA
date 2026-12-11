"""New group of the catalog or edition of one, in steps: identification, data sheet, specification, summary.

A group is what a family shares (``docs/18`` and ``docs/19``): its models and its cables do not ask it again.
For a coaxial cable the steps are those of the proposal approved by the laboratory:

1. Identificación: name, manufacturer, connector families it admits, frequency range.
2. Hoja de datos: type, impedance, nominal delay ⇄ velocity of propagation (one written, the other
   calculated), bend radii; the other data of the sheet folded and optional.
3. Especificación: the attenuation by formula or by a table of bands, per a reference length, with its chart.
4. Resumen.

Another category (a LISN standard, a range of couplers) has no specification step: its data are the fields
that its models share. Editing a group opens the same steps, all reachable.
"""

from __future__ import annotations

import html
import re
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.fields import FieldError, coerce, display
from calelektra.catalog.library import Library, LibraryError
from calelektra.catalog.model import Category, EquipmentGroup
from calelektra.core.connectors import FAMILIES
from calelektra.core.frequency import FrequencyRange
from calelektra.gui import style
from calelektra.gui.cable_widgets import SPEC_KEYS, AttenuationSpecEditor, DelayVelocityLink
from calelektra.gui.field_form import FieldForm
from calelektra.procedures.cable_specs import CableSpecification, cable_specification

ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$")
IDENTITY_BOX = "Identificación"
SPEC_BOX = "Especificación"
MORE_BOX = "Más datos de la hoja"
CRITERIA = ["rango de frecuencia", "conector", "familia", "norma"]


def _scrolling(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(widget)
    return area


def group_keys(category: Category) -> list[str]:
    """The fields a group of the category gives: those of level ``grupo`` when it has them, else those of the models."""
    fields = {key: spec for key, spec in category.fields.items() if spec.in_form}
    if category.group_fields is not None:  # the category says them (an attenuator: none, only its connector)
        return [key for key in category.group_fields if key in fields]
    own = [key for key, spec in fields.items() if spec.level == "grupo"]
    if own:
        return own + [key for key, spec in fields.items() if spec.group == IDENTITY_BOX and spec.allowed_in("grupo") and key not in own]
    return [key for key, spec in fields.items() if spec.allowed_in("grupo")]


def has_specification(category: Category) -> bool:
    return all(key in category.fields for key in ("atenuacion_bandas", "k1_atenuacion", "longitud_normalizacion_k"))


class GroupDialog(QDialog):
    """New group of models of a category or edition of an existing one: what its models and its units share."""

    def __init__(self, library: Library, group: EquipmentGroup | None = None, category_id: str | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.original = group
        self.saved_id: str | None = None
        self.setWindowTitle(f"Editar grupo «{group.name}»" if group else "Nuevo grupo")
        self.resize(940, 780)
        layout = QVBoxLayout(self)
        layout.addWidget(
            style.PageHeader(
                self.windowTitle(),
                "Lo que comparte una familia y no se vuelve a preguntar en sus modelos ni en sus equipos: los cables de una "
                "familia, las LISN de una norma, los acopladores de un rango de frecuencia. Las plantillas de ensayo se "
                "asocian a un grupo.",
            )
        )
        self.steps_bar = QHBoxLayout()
        self.step_buttons: list[QPushButton] = []
        layout.addLayout(self.steps_bar)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        # step 1: identification
        identity_page = QWidget()
        identity_layout = QVBoxLayout(identity_page)
        identity_layout.setContentsMargins(0, 0, 0, 0)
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
        self.manufacturer = QLineEdit()
        self.manufacturer.setPlaceholderText("p. ej. HUBER+SUHNER (lo toman sus modelos)")
        self.criterion = QComboBox()
        self.criterion.setEditable(True)
        self.criterion.addItems(CRITERIA)
        self.description = QLineEdit()
        families = QWidget()
        grid = QGridLayout(families)
        grid.setContentsMargins(0, 0, 0, 0)
        self.family_checks: dict[str, QCheckBox] = {}
        for index, (key, name) in enumerate(FAMILIES.items()):
            check = QCheckBox(name)
            check.setToolTip(key)
            self.family_checks[key] = check
            grid.addWidget(check, index // 4, index % 4)
        families_note = QLabel("Los conectores establecen los hardware setups compatibles; cada modelo elige sus conectores entre estos.")
        families_note.setObjectName("pageSubtitle")
        form.addRow("Categoría", self.category)
        form.addRow("Identificador *", self.id_edit)
        form.addRow("Nombre *", self.name)
        form.addRow("Fabricante", self.manufacturer)
        self.identity_layout = form
        form.addRow("Agrupa por", self.criterion)
        form.addRow("Conectores que admite", families)
        form.addRow("", families_note)
        form.addRow("Descripción", self.description)
        self.identity_fields = QVBoxLayout()
        identity.body.addLayout(self.identity_fields)
        identity_layout.addWidget(identity)
        identity_layout.addStretch(1)
        self.pages.addWidget(_scrolling(identity_page))
        # step 2: data sheet
        self.data_holder = QWidget()
        self.data_layout = QVBoxLayout(self.data_holder)
        self.data_note = QLabel()
        self.data_note.setObjectName("pageSubtitle")
        self.data_note.setWordWrap(True)
        self.data_layout.addWidget(self.data_note)
        self.pages.addWidget(_scrolling(self.data_holder))
        # step 3: specification of the attenuation
        self.spec_holder = QWidget()
        self.spec_layout = QVBoxLayout(self.spec_holder)
        spec_note = QLabel(
            "La atenuación de la familia: por fórmula (A = K1·√f + K2·f) o por una tabla de bandas en escalón, las dos en dB "
            "por una longitud de referencia. Con la longitud de cada cable da sus pérdidas de inserción nominales; las "
            "tolerancias son de la plantilla de ensayo (o propias del EUT)."
        )
        spec_note.setObjectName("pageSubtitle")
        spec_note.setWordWrap(True)
        self.spec_layout.addWidget(spec_note)
        self.spec_editor: AttenuationSpecEditor | None = None
        self.pages.addWidget(self.spec_holder)
        # step 4: summary
        summary_page = QWidget()
        summary_layout = QVBoxLayout(summary_page)
        summary_card = style.Card("Resumen del grupo", icon_name="ok")
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        summary_card.body.addWidget(self.summary)
        summary_layout.addWidget(summary_card)
        summary_layout.addStretch(1)
        self.pages.addWidget(_scrolling(summary_page))
        # navigation
        bottom = QHBoxLayout()
        self.status = QLabel()
        self.status.setWordWrap(True)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.previous_button = QPushButton("Anterior")
        self.previous_button.clicked.connect(lambda: self.go(self.step - 1))
        self.next_button = QPushButton("Siguiente")
        self.next_button.clicked.connect(self._next)
        self.save_button = QPushButton("Guardar grupo")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self._save)
        bottom.addWidget(self.status, 1)
        bottom.addWidget(cancel)
        bottom.addWidget(self.previous_button)
        bottom.addWidget(self.next_button)
        bottom.addWidget(self.save_button)
        layout.addLayout(bottom)

        self.identity_form: FieldForm | None = None
        self.form: FieldForm | None = None
        self.link: DelayVelocityLink | None = None
        self.step = 0
        self.category.currentIndexChanged.connect(lambda _i: self._category_changed({}))
        initial = group.category if group else category_id
        if initial:
            self.category.setCurrentIndex(max(self.category.findData(initial), 0))
        if group is not None:
            self.category.setEnabled(False)
            self.id_edit.setText(group.id)
            self.id_edit.setReadOnly(True)
            self.name.setText(group.name)
            self.manufacturer.setText(group.manufacturer or "")
            self.criterion.setEditText(group.criterion or "")
            for family in group.connectors:
                if family in self.family_checks:
                    self.family_checks[family].setChecked(True)
            self.description.setText(group.description or "")
        self._category_changed(dict(group.values) if group else {})

    # ── steps ──────────────────────────────────────────────────────────────
    @property
    def current_category(self) -> Category | None:
        return self.library.categories.get(self.category.currentData())

    @property
    def has_manufacturer(self) -> bool:
        category = self.current_category
        return category is None or category.group_manufacturer

    @property
    def step_names(self) -> list[str]:
        category = self.current_category
        names = ["Identificación", "Hoja de datos" if category is not None and has_specification(category) else "Datos"]
        if category is not None and has_specification(category):
            names.append("Especificación")
        return names + ["Resumen"]

    def _page_of(self, step: int) -> int:
        """Index of the page of a step (without a specification step, the summary is the fourth page)."""
        return step if step < len(self.step_names) - 1 else 3

    def _category_changed(self, values: dict[str, Any]) -> None:
        category = self.current_category
        # what the groups go by: those of the category (an attenuator: only its connector), or any
        chosen = self.criterion.currentText()
        criteria = list(category.group_criteria) if category is not None and category.group_criteria else CRITERIA
        self.criterion.blockSignals(True)
        self.criterion.clear()
        self.criterion.addItems(criteria)
        self.criterion.setEditable(not (category is not None and category.group_criteria))
        if chosen in criteria or self.criterion.isEditable():
            self.criterion.setEditText(chosen) if self.criterion.isEditable() else self.criterion.setCurrentIndex(criteria.index(chosen))
        self.criterion.blockSignals(False)
        # the groups of antennas are types, not families of a manufacturer: the model has it (0.23.2)
        self.identity_layout.setRowVisible(self.manufacturer, self.has_manufacturer)
        if self.identity_form is not None:
            self.identity_form.setParent(None)
            self.identity_form.deleteLater()
        if self.form is not None:
            self.form.setParent(None)
            self.form.deleteLater()
        if self.spec_editor is not None:
            self.spec_editor.setParent(None)
            self.spec_editor.deleteLater()
            self.spec_editor = None
        specs = category.fields if category is not None else {}
        keys = group_keys(category) if category is not None else []
        identity_keys = [key for key in keys if specs[key].group == IDENTITY_BOX]
        spec_keys = [key for key in keys if specs[key].group == SPEC_BOX] if category is not None and has_specification(category) else []
        data_keys = [key for key in keys if key not in identity_keys and key not in spec_keys]
        self.identity_form = FieldForm(specs, "grupo", values, keys=identity_keys)
        self.identity_fields.addWidget(self.identity_form)
        self.form = FieldForm(specs, "grupo", values, keys=data_keys, collapsed=(MORE_BOX,))
        self.data_layout.insertWidget(1, self.form)
        self.link = DelayVelocityLink(self.form)
        cable = category is not None and has_specification(category)
        self.data_note.setText(
            "Datos de la hoja de la familia: los usa el ensayo (impedancia, retardo nominal) o se recuerdan al operador "
            "(radio de curvatura). El retardo nominal y la velocidad de propagación dependen uno del otro: escriba uno y "
            "el otro se calcula."
            if cable
            else "Los valores comunes a los modelos del grupo; un modelo o un equipo pueden dar los suyos."
        )
        if spec_keys:
            self.spec_editor = AttenuationSpecEditor(specs)
            self.spec_editor.set_values(values)
            self.spec_layout.addWidget(self.spec_editor, 1)
            self.identity_form.changed.connect(self._range_changed)
            self._range_changed()
        self._build_steps()
        self.go(min(self.step, len(self.step_names) - 1))

    def _range_changed(self) -> None:
        if self.spec_editor is None or self.identity_form is None:
            return
        editor = self.identity_form.editors.get("rango_frecuencia")
        try:
            value = editor.value() if editor is not None else None
        except FieldError:
            value = None
        self.spec_editor.set_range(value if isinstance(value, FrequencyRange) else None)

    def _build_steps(self) -> None:
        for button in self.step_buttons:
            button.setParent(None)
            button.deleteLater()
        self.step_buttons = []
        while self.steps_bar.count():
            self.steps_bar.takeAt(0)
        for index, name in enumerate(self.step_names):
            button = QPushButton(f"{index + 1}  {name}")
            button.setCheckable(True)
            button.setObjectName("step")
            button.setStyleSheet(
                "QPushButton#step { border: 1px solid #c8d1dc; border-radius: 13px; padding: 4px 14px; background: #ffffff; color: #5b6b80; }"
                f" QPushButton#step:checked {{ border-color: {style.ACCENT.name()}; color: {style.PRIMARY.name()}; font-weight: 600; }}"
            )
            button.clicked.connect(lambda _c=False, i=index: self.go(i))
            self.step_buttons.append(button)
            self.steps_bar.addWidget(button)
        self.steps_bar.addStretch(1)

    def go(self, step: int) -> None:
        step = max(0, min(step, len(self.step_names) - 1))
        self.step = step
        self.pages.setCurrentIndex(self._page_of(step))
        for index, button in enumerate(self.step_buttons):
            button.setChecked(index == step)
        last = step == len(self.step_names) - 1
        if self.step_names[step] == "Especificación":
            self._range_changed()  # the chart up to the end of the range of step 1
        if last:
            self._fill_summary()
        self.previous_button.setEnabled(step > 0)
        self.next_button.setVisible(not last)
        self.save_button.setVisible(last or self.original is not None)  # an edition can be saved from any step
        self.status.setText(f"Paso {step + 1} de {len(self.step_names)}: {self.step_names[step]}")
        self.status.setStyleSheet("")

    def _next(self) -> None:
        problem = self._problem(self.step)
        if problem:
            self.status.setText(problem)
            self.status.setStyleSheet(f"color: {style.ERROR.name()};")
            return
        self.go(self.step + 1)

    def _problem(self, step: int) -> str | None:
        """What prevents leaving a step (``None``: nothing)."""
        name = self.step_names[step]
        if name == "Identificación":
            group_id = self.id_edit.text().strip()
            if not group_id or not ID_PATTERN.match(group_id):
                return "Indique un identificador (letras, números, «-», «_» o «.»)"
            if self.original is None and group_id in self.library.groups:
                return f"Ya existe un grupo «{group_id}»"
            if not self.name.text().strip():
                return "Indique el nombre del grupo"
            errors = self.identity_form.errors() if self.identity_form is not None else []
            return "Campos no válidos: " + "; ".join(errors) if errors else None
        if name in ("Hoja de datos", "Datos"):
            errors = self.form.errors() if self.form is not None else []
            return "Campos no válidos: " + "; ".join(errors) if errors else None
        if name == "Especificación" and self.spec_editor is not None:
            try:
                self.spec_editor.values()
            except FieldError as exc:
                return f"Especificación: {exc}"
        return None

    # ── result ─────────────────────────────────────────────────────────────
    def connectors(self) -> list[str]:
        """The families checked: those the group had, in their order, then the new ones."""
        checked = [key for key, check in self.family_checks.items() if check.isChecked()]
        before = [key for key in (self.original.connectors if self.original else []) if key in checked]
        return before + [key for key in checked if key not in before]

    def values(self) -> dict[str, Any]:
        """The values of the group: those of its forms, and those it had that they do not show (kept)."""
        assert self.form is not None and self.identity_form is not None
        shown = set(self.form.editors) | set(self.identity_form.editors) | (set(SPEC_KEYS) if self.spec_editor is not None else set())
        base = self.original.values if self.original else {}
        values = {k: v for k, v in base.items() if k not in shown}
        values.update(self.identity_form.values())
        values.update(self.link.drop_computed(self.form.values()) if self.link is not None else self.form.values())
        if self.spec_editor is not None:
            values.update(self.spec_editor.values())
        return values

    def build(self) -> EquipmentGroup:
        for step in range(len(self.step_names)):
            problem = self._problem(step)
            if problem:
                raise FieldError(problem)
        category = self.current_category
        assert category is not None
        data = dict(
            id=self.id_edit.text().strip(),
            name=self.name.text().strip(),
            category=category.id,
            manufacturer=(self.manufacturer.text().strip() or None) if self.has_manufacturer else None,
            criterion=self.criterion.currentText().strip() or None,
            description=self.description.text().strip() or None,
            connectors=self.connectors(),
            values=self.values(),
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

    def specification(self) -> CableSpecification | None:
        if self.spec_editor is None:
            return None
        try:
            values = self.spec_editor.values()
        except FieldError:
            return None
        return cable_specification({**values, "longitud_m": 1.0}, 0.0, None, None) if values else None

    def _fill_summary(self) -> None:
        category = self.current_category
        rows: list[tuple[str, str]] = [
            ("Categoría", category.name if category else "—"),
            ("Nombre", self.name.text().strip() or "—"),
            ("Conectores", ", ".join(FAMILIES.get(key, key) for key in self.connectors()) or "—"),
        ]
        if self.has_manufacturer:
            rows.insert(2, ("Fabricante", self.manufacturer.text().strip() or "—"))
        try:
            values = self.values()
        except FieldError as exc:
            values = {}
            rows.append(("Campos", f"no válidos: {exc}"))
        if category is not None:
            for key, value in values.items():
                spec = category.fields.get(key)
                if spec is None or not spec.in_form or key in SPEC_KEYS:
                    continue
                try:
                    rows.append((spec.label, display(spec, coerce(spec, value))))
                except FieldError:
                    rows.append((spec.label, str(value)))
            if self.link is not None and self.link.computed_key():
                computed = category.fields[self.link.computed_key()]
                rows.append((computed.label, "se calcula (no se guarda)"))
        spec = self.specification()
        if self.spec_editor is not None:
            rows.append(("Atenuación", spec.formula_text().rsplit(", L =", 1)[0] if spec is not None else "sin especificación"))
        self.summary.setText("".join(f"<b>{html.escape(k)}:</b> {html.escape(v)}<br>" for k, v in rows))

    def _save(self) -> None:
        try:
            group = self.build()
            self.library.save_group(group)
        except (FieldError, LibraryError, ValueError, OSError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.saved_id = group.id
        self.accept()
