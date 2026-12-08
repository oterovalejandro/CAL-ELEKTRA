"""Limitations of use of a calibrated equipment (``procedures/limitations.py``): review, add and apply them to a test.

The dialog lists those of the test, proposes those that would cover its
failures (each failing parameter, the widest range where everything passes)
and adds new ones: a port, a parameter with its whole trace (or in a range)
or a frequency range of use. «Aplicar» keeps them in the test and evaluates it
again: what they leave out is not evaluated and the verdict becomes PASA CON
LIMITACIONES when the rest passes. The certificate lists them and closing the
service passes them to the equipment of the inventory.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.library import Library
from calelektra.core.units import UnitError, format_frequency, parse_frequency
from calelektra.gui import style
from calelektra.gui.frequency_input import install_frequency_completion
from calelektra.gui.icons import icon
from calelektra.gui.test_common import notify
from calelektra.procedures.limitations import (
    KINDS,
    PARAMETERS,
    PORTS,
    UsageLimitation,
    apply_limitations,
    limitation_key,
    limitation_proposals,
    limitations_of,
)
from calelektra.procedures.record import TestRecord
from calelektra.procedures.report import ReportError
from calelektra.procedures.specs import VERDICTS


def limitations_problem(record: TestRecord) -> str | None:
    """Why a test cannot have limitations of use (None if it can)."""
    if record.algorithm not in PARAMETERS:
        return "Las limitaciones de uso son de los ensayos de cables, atenuadores y JIG (2 puertos), de acopladores direccionales y de sondas de corriente"
    if record.folder is None or record.status in ("en_curso",):
        return "El ensayo no ha terminado"
    return None


class LimitationsDialog(QDialog):
    def __init__(self, library: Library, record: TestRecord, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.record = record
        self.algorithm = str(limitation_key(record))  # «atenuador» for an attenuator: its parameters
        self.items: list[UsageLimitation] = limitations_of(record.limitations)
        self.verdict: str | None = None
        self.setWindowTitle("Limitaciones de uso")
        self.resize(760, 620)
        layout = QVBoxLayout(self)
        layout.addWidget(
            style.PageHeader(
                "Limitaciones de uso",
                f"{record.dut_id or 'EUT'} · {record.title} · veredicto {VERDICTS.get(str(record.verdict), record.verdict or '—')}",
            )
        )
        intro = QLabel(
            "Un equipo que no cumple en todo puede quedar apto con limitaciones: un puerto que no se debe usar, un parámetro "
            "(con toda su traza o en un rango) que no se garantiza o un rango de frecuencias de uso. Lo que dejan fuera no se "
            "evalúa: el veredicto pasa a «Pasa con limitaciones» si el resto cumple. El certificado las recoge y, al cerrar el "
            "servicio, pasan al equipo del inventario, donde los setups las tienen en cuenta."
        )
        intro.setWordWrap(True)
        intro.setObjectName("pageSubtitle")
        layout.addWidget(intro)

        current = style.Card("Limitaciones del ensayo", icon_name="aviso")
        self.table = style.make_table(["Tipo", "Limitación", "Motivo"], stretch_column=1)
        self.table.setMinimumHeight(120)
        current.body.addWidget(self.table)
        remove = QPushButton(icon("eliminar", style.ERROR.name()), "Quitar")
        remove.clicked.connect(self.remove_selected)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(remove)
        current.body.addLayout(row)
        layout.addWidget(current)

        proposals_card = style.Card("Propuestas a partir de los fallos", icon_name="veredicto")
        self.proposals = QListWidget()
        self.proposals.setMaximumHeight(130)
        self.proposals.setWordWrap(True)  # the proposals are sentences: wrapped, never cut
        self.proposals.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        proposals_card.body.addWidget(self.proposals)
        self.take_button = QPushButton(icon("nuevo", style.PRIMARY.name()), "Añadir la propuesta")
        self.take_button.clicked.connect(self.take_proposal)
        self.proposals.itemDoubleClicked.connect(lambda _item: self.take_proposal())
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.take_button)
        proposals_card.body.addLayout(row)
        layout.addWidget(proposals_card)

        new = style.Card("Nueva limitación", icon_name="nuevo")
        self.form = form = QFormLayout()
        self.kind = QComboBox()
        for key, name in KINDS.items():
            self.kind.addItem(name, key)
        form.addRow("Tipo", self.kind)
        self.details = QStackedWidget()
        self.port = QComboBox()
        self.port.setEditable(True)
        self.port.addItems(list(PORTS.get(self.algorithm, ())))
        self.details.addWidget(self.port)
        parameter_box = QWidget()
        parameter_layout = QHBoxLayout(parameter_box)
        parameter_layout.setContentsMargins(0, 0, 0, 0)
        self.parameter = QComboBox()
        for key, (name, _ports) in PARAMETERS.get(self.algorithm, {}).items():
            self.parameter.addItem(name, key)
        parameter_layout.addWidget(self.parameter, 1)
        self.details.addWidget(parameter_box)
        self.details.addWidget(QWidget())
        form.addRow("Puerto", self.details)
        span = QHBoxLayout()
        self.start = QLineEdit()
        self.stop = QLineEdit()
        for edit, text in ((self.start, "desde (p. ej. 1 GHz)"), (self.stop, "hasta")):
            edit.setPlaceholderText(text)
            install_frequency_completion(edit)
            span.addWidget(edit)
        self.span_label = QLabel("Rango")
        form.addRow(self.span_label, span)
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("p. ej. conector dañado, no cumple la especificación")
        form.addRow("Motivo", self.reason)
        new.body.addLayout(form)
        add = QPushButton(icon("nuevo", style.PRIMARY.name()), "Añadir")
        add.clicked.connect(self.add_new)
        row = QHBoxLayout()
        self.message = QLabel()
        self.message.setStyleSheet(f"color: {style.ERROR.name()}")
        row.addWidget(self.message, 1)
        row.addWidget(add)
        new.body.addLayout(row)
        layout.addWidget(new)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_button = buttons.addButton("Aplicar y evaluar de nuevo", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.kind.currentIndexChanged.connect(self._kind_changed)
        self._kind_changed()
        self._fill_table()
        self._fill_proposals()

    # ── contents ───────────────────────────────────────────────────────────
    def _kind_changed(self) -> None:
        kind = self.kind.currentData()
        self.details.setCurrentIndex({"puerto": 0, "parametro": 1}.get(kind, 2))
        self.form.setRowVisible(self.details, kind != "rango_frecuencia")
        self.form.labelForField(self.details).setText("Puerto" if kind == "puerto" else "Parámetro")
        self.span_label.setText("Rango de uso" if kind == "rango_frecuencia" else "Rango (opcional)")
        self.form.setRowVisible(self.span_label, kind != "puerto")

    def _fill_table(self) -> None:
        self.table.setRowCount(0)
        for item in self.items:
            row = self.table.rowCount()
            self.table.insertRow(row)
            for column, text in enumerate((KINDS[item.kind], item.short(self.algorithm), item.reason or "")):
                cell = QTableWidgetItem(text)
                cell.setToolTip(item.text(self.algorithm))
                self.table.setItem(row, column, cell)
        self.table.resizeColumnsToContents()

    def _fill_proposals(self) -> None:
        self.proposals.clear()
        try:
            found = limitation_proposals(self.record)
        except (ReportError, OSError, ValueError) as exc:
            self.proposals.addItem(f"No se pueden calcular: {exc}")
            self.proposals.setEnabled(False)
            self.take_button.setEnabled(False)
            return
        if not found:
            self.proposals.addItem("Ningún fallo: no hay propuestas" if self.record.verdict != "FALLA" else "Sin propuestas")
            self.proposals.setEnabled(False)
            self.take_button.setEnabled(False)
            return
        for proposal in found:
            item = QListWidgetItem(icon("aviso", style.WARNING.name()), proposal.text(self.algorithm))
            item.setData(Qt.ItemDataRole.UserRole, proposal)
            self.proposals.addItem(item)
        self.proposals.setCurrentRow(0)

    # ── actions ────────────────────────────────────────────────────────────
    def _add(self, item: UsageLimitation) -> bool:
        problem = item.problem(self.algorithm)
        if problem:
            self.message.setText(problem)
            return False
        if any(existing.model_dump() == item.model_dump() for existing in self.items):
            self.message.setText("Ya está en la lista")
            return False
        self.items.append(item)
        self.message.clear()
        self._fill_table()
        return True

    def take_proposal(self) -> None:
        item = self.proposals.currentItem()
        proposal = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if proposal is not None:
            self._add(proposal.model_copy())

    def add_new(self) -> None:
        kind = self.kind.currentData()
        span = None
        texts = [edit.text().strip() for edit in (self.start, self.stop)]
        if kind != "puerto" and any(texts):
            if not all(texts):
                self.message.setText("El rango necesita el inicio y el fin")
                return
            try:
                low, high = (parse_frequency(text) for text in texts)
            except (UnitError, ValueError) as exc:
                self.message.setText(f"Rango no válido: {exc}")
                return
            if high <= low:
                self.message.setText("El fin del rango debe ser mayor que el inicio")
                return
            span = [format_frequency(low, decimal="."), format_frequency(high, decimal=".")]
        try:
            item = UsageLimitation(
                kind=kind,
                port=self.port.currentText().strip() if kind == "puerto" else None,
                parameter=self.parameter.currentData() if kind == "parametro" else None,
                parameter_name=self.parameter.currentText() if kind == "parametro" else None,
                span=span,
                reason=self.reason.text().strip() or None,
            )
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        if self._add(item):
            self.reason.clear()

    def remove_selected(self) -> None:
        rows = sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            del self.items[row]
        self._fill_table()

    def apply(self) -> None:
        try:
            self.verdict = apply_limitations(self.library, self.record, self.items)
        except (ReportError, OSError, ValueError) as exc:
            notify(self, "Limitaciones de uso", f"No se pudo evaluar el ensayo con las limitaciones: {exc}", warning=True)
            return
        self.accept()


def edit_limitations(parent: QWidget, library: Library, record: TestRecord) -> bool:
    """The dialog of the limitations of a test; True if they were applied (the record changed)."""
    problem = limitations_problem(record)
    if problem:
        notify(parent, "Limitaciones de uso", problem, warning=True)
        return False
    dialog = LimitationsDialog(library, record, parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    verdict = VERDICTS.get(str(dialog.verdict), dialog.verdict or "—")
    notify(parent, "Limitaciones de uso", f"{len(dialog.items)} limitaciones aplicadas. Veredicto del ensayo: {verdict}.")
    return True
