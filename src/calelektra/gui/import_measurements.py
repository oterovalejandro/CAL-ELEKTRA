"""Import of measurement files: the dialog that chooses the test template and the files (``docs/17``).

Like the launch of a test: the folder, the template (only those of a cable, a directional coupler, an
impedance —LISN— or a current probe), the name and the operator; then one Touchstone file per measurement of
the template (the EUT, or each pair of ports of a coupler, assigned by the names of their ports in the file
names; a current probe, and optionally its JIG without probe) and the time of the measurement (that of the
files, or the one the operator gives). The check shows what the import will do with them before creating the
test (``procedures/importing.py``).
"""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDateTime, QSettings
from PySide6.QtWidgets import (
    QCheckBox,
    QDateTimeEdit,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidgetItem,
    QWidget,
)

from calelektra.catalog.library import Library
from calelektra.core.issues import Issue, Severity
from calelektra.core.touchstone import TouchstoneError
from calelektra.gui import style
from calelektra.gui.icons import icon
from calelektra.gui.test_common import SETTINGS
from calelektra.gui.test_window import LaunchTestDialog
from calelektra.procedures.importing import (
    FILE_PATTERNS,
    IMPORT_ALGORITHMS,
    JIG_FILE,
    OPTIONAL_FILES,
    TIME_ORIGINS,
    MeasurementFile,
    assign_files,
    file_issues,
    import_names,
    measurement_times,
    read_measurement_file,
)
from calelektra.procedures.model import ProcedureTemplate

FILE_FILTER = f"Touchstone ({' '.join(FILE_PATTERNS)});;Todos los ficheros (*)"
COLUMNS = ["Medida", "Fichero", "Contenido", "Fecha del fichero"]


class ImportMeasurementsDialog(LaunchTestDialog):
    """Import measurement files with a test template: the import creates the test and post-processes them."""

    TITLE = "Importar medidas"
    HEADER = (
        "Elija la carpeta, la plantilla de ensayo y los ficheros de medida (Touchstone). La plantilla da el hardware setup "
        "(VNA, calibración y caminos), el EUT y sus especificaciones: el ensayo se registra y se postprocesa como una "
        "medida (incertidumbre, pasa / falla, resultados y certificado), con los ficheros guardados en él."
    )
    ACCEPT = ("importar", "Importar medidas")
    EMPTY = "La biblioteca no tiene plantillas de ensayo de cable, acoplador direccional, impedancia (LISN) o sonda de corriente."

    def __init__(
        self,
        library: Library,
        procedure_id: str | None = None,
        folder: Path | None = None,
        parent: QWidget | None = None,
        files: dict[str, Path] | None = None,
        measured: datetime | None = None,
        service: str | None = None,
    ):
        super().__init__(library, procedure_id, folder, parent, service)
        self.automatic.setChecked(False)
        self.automatic.setVisible(False)
        self.diagram.setMinimumHeight(150)
        self.resize(1280, 900)
        if measured is not None:
            self.from_files.setChecked(False)
            self.when.setDateTime(QDateTime(measured))
        if files:
            for name, path in files.items():
                self._set_file(name, Path(path))
            self._files_changed()

    # ── hooks of the launch dialog ─────────────────────────────────────────
    def _admits(self, procedure: ProcedureTemplate) -> bool:
        return procedure.algorithm in IMPORT_ALGORITHMS

    def _extend_form(self, form: QFormLayout) -> None:
        self.from_files = QCheckBox("La de los ficheros")
        self.from_files.setChecked(True)
        self.from_files.setToolTip("El comentario de fecha de los ficheros (R&S «Created», Keysight «Date») o, si no lo tienen, su fecha de modificación")
        self.when = QDateTimeEdit()
        self.when.setDisplayFormat("dd/MM/yyyy HH:mm:ss")
        self.when.setCalendarPopup(True)
        self.when.setDateTime(QDateTime.currentDateTime())
        self.when.setEnabled(False)
        self.when_origin = QLabel()
        self.when_origin.setObjectName("pageSubtitle")
        row = QHBoxLayout()
        row.addWidget(self.when, 1)
        row.addWidget(self.from_files)
        form.addRow("Hora de la medida", row)
        form.addRow("", self.when_origin)
        self.from_files.toggled.connect(self._time_mode_changed)
        self.when.dateTimeChanged.connect(lambda _value: self._time_changed())

    def _extend_right(self, splitter: QSplitter) -> None:
        self.files: dict[str, MeasurementFile] = {}
        self.read_errors: dict[str, str] = {}
        self.chosen: dict[str, Path] = {}
        self._file_issues: list[Issue] = []
        self._measurement_names: list[str] = []
        card = style.Card("Ficheros de medida", icon_name="importar")
        hint = QLabel(
            "Un fichero por medida: el del EUT (.s2p de un cable, .s1p de una impedancia), uno por par de puertos de un acoplador "
            "(.s2p, asignados por los nombres de sus puertos: «…_In-Out.s2p») o, en una sonda de corriente, el .s2p de la sonda "
            "en su JIG y, opcional, el del JIG sin sonda («…_jig.s2p»). Doble clic en una fila para elegir su fichero."
        )
        hint.setWordWrap(True)
        hint.setObjectName("pageSubtitle")
        self.table = style.make_table(COLUMNS, stretch_column=2)
        self.table.setMinimumHeight(150)  # the three pairs of a coupler, at least
        self.table.doubleClicked.connect(lambda index: self.choose_file(index.row()))
        buttons = QHBoxLayout()
        self.add_button = QPushButton(icon("importar", style.PRIMARY.name()), "Añadir ficheros…")
        self.add_button.setToolTip("Elegir uno o varios ficheros: se asignan a las medidas por su nombre")
        self.add_button.clicked.connect(lambda: self.add_files())
        self.choose_button = QPushButton(icon("abrir", style.PRIMARY.name()), "Elegir fichero…")
        self.choose_button.clicked.connect(lambda: self.choose_file(self.table.currentRow()))
        self.remove_button = QPushButton(icon("eliminar", style.ERROR.name()), "Quitar")
        self.remove_button.clicked.connect(self.remove_file)
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.choose_button)
        buttons.addWidget(self.remove_button)
        buttons.addStretch(1)
        card.body.addWidget(hint)
        card.body.addWidget(self.table, 1)
        card.body.addLayout(buttons)
        splitter.addWidget(card)

    def _day(self):
        """The equipment calibrations are checked on the day of the measurement."""
        return self.measured_start().date()

    def _plan_changed(self) -> None:
        names = import_names(self.plan) if self.plan is not None else []
        if names != self._measurement_names:  # another template: other measurements
            self._measurement_names = names
            kept = {name: path for name, path in self.chosen.items() if name in names}
            self.chosen, self.files, self.read_errors = {}, {}, {}
            for name, path in kept.items():
                self._set_file(name, path)
        self._check_files()
        self._fill_table()

    def _issues(self) -> list:
        return super()._issues() + self._file_issues

    def _problem(self) -> str | None:
        if self.plan is None:
            return None
        for name in self._measurement_names:
            if name in self.read_errors:
                return f"{self._title(name)}: {self.read_errors[name]}"
        errors = [i.message for i in self._file_issues if i.severity is Severity.ERROR]
        if errors:
            return f"{len(errors)} error(es): {errors[0]}"
        return None

    def _ready_text(self, folder: Path) -> str:
        return f"Las medidas se importarán en un ensayo nuevo de {folder}"

    # ── files ──────────────────────────────────────────────────────────────
    @staticmethod
    def _title(name: str) -> str:
        if name == JIG_FILE:
            return "JIG sin sonda (opcional)"
        return "Medida del EUT" if name == "DUT" else f"Par {name.replace('-', ' – ')}"

    def _set_file(self, name: str, path: Path) -> None:
        self.chosen[name] = path
        self.files.pop(name, None)
        self.read_errors.pop(name, None)
        try:
            self.files[name] = read_measurement_file(path)
        except TouchstoneError as exc:
            self.read_errors[name] = str(exc)

    def _start_folder(self) -> str:
        if self.chosen:
            return str(next(iter(self.chosen.values())).parent)
        return str(QSettings(*SETTINGS).value("carpeta_importacion", str(Path.home())))

    def _remember_folder(self, path: Path) -> None:
        QSettings(*SETTINGS).setValue("carpeta_importacion", str(path.parent))

    def add_files(self, paths: list[str | Path] | None = None) -> dict[str, Path]:
        """Choose files (or give them): assigned to the measurements by their names; returns what was assigned."""
        if paths is None:
            chosen, _ = QFileDialog.getOpenFileNames(self, "Ficheros de medida", self._start_folder(), FILE_FILTER)
            paths = list(chosen)
        if not paths or not self._measurement_names:
            return {}
        paths = [Path(p) for p in paths]
        self._remember_folder(paths[0])
        assigned = assign_files(self._measurement_names, paths)
        if not assigned and len(paths) == 1:  # a pair with a name that does not say it: the selected row (or the first without a file)
            row = self.table.currentRow()
            target = self._measurement_names[row] if 0 <= row < len(self._measurement_names) else None
            target = target or next((n for n in self._measurement_names if n not in self.chosen), None)
            if target is not None:
                assigned = {target: paths[0]}
        for name, path in assigned.items():
            self._set_file(name, path)
        self._files_changed()
        return assigned

    def choose_file(self, row: int, path: str | Path | None = None) -> None:
        """The file of the measurement of a row."""
        if not 0 <= row < len(self._measurement_names):
            return
        name = self._measurement_names[row]
        if path is None:
            chosen, _ = QFileDialog.getOpenFileName(self, f"Fichero de la medida: {self._title(name)}", self._start_folder(), FILE_FILTER)
            if not chosen:
                return
            path = chosen
        self._remember_folder(Path(path))
        self._set_file(name, Path(path))
        self._files_changed()

    def remove_file(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._measurement_names):
            name = self._measurement_names[row]
            self.chosen.pop(name, None)
            self.files.pop(name, None)
            self.read_errors.pop(name, None)
            self._files_changed()

    def imports(self) -> dict[str, Path]:
        """Measurement name → file (for ``ImportRunner``)."""
        return {name: self.chosen[name] for name in self._measurement_names if name in self.chosen}

    # ── time of the measurement ────────────────────────────────────────────
    def measured(self) -> datetime | None:
        """The start given by the operator (``None``: that of the files)."""
        return None if self.from_files.isChecked() else self.when.dateTime().toPython().replace(microsecond=0)

    def measured_start(self) -> datetime:
        files = getattr(self, "files", {})
        return measurement_times(list(files.values()), self.measured())[0]

    def _time_mode_changed(self, from_files: bool) -> None:
        self.when.setEnabled(not from_files)
        self._time_changed()

    def _time_changed(self) -> None:
        if self.from_files.isChecked():
            self._show_files_time()
        else:
            self.when_origin.setText(TIME_ORIGINS["operador"].capitalize())
        self._procedure_changed()  # the calibrations of the equipment are checked on that day

    def _show_files_time(self) -> None:
        start, end, origin = measurement_times(list(self.files.values()))
        self.when.blockSignals(True)
        self.when.setDateTime(QDateTime(start))
        self.when.blockSignals(False)
        if not self.files:
            self.when_origin.setText("Sin ficheros todavía")
            return
        text = TIME_ORIGINS[origin].capitalize()
        if end != start:
            text += f"; hasta las {end:%H:%M:%S}" + ("" if end.date() == start.date() else f" del {end:%d/%m/%Y}")
        self.when_origin.setText(text)

    # ── refresh ────────────────────────────────────────────────────────────
    def _files_changed(self) -> None:
        if self.from_files.isChecked():
            self._show_files_time()
        self._procedure_changed()

    def _check_files(self) -> None:
        if self.plan is None or not self.plan.measurements or self.plan.vna is None:
            self._file_issues = []
            return
        self._file_issues = file_issues(self.library, self.plan, self.files)

    def _fill_table(self) -> None:
        self.table.setRowCount(0)
        for name in self._measurement_names:
            row = self.table.rowCount()
            self.table.insertRow(row)
            path = self.chosen.get(name)
            file = self.files.get(name)
            if path is None and name in OPTIONAL_FILES:
                cells = [self._title(name), "— sin fichero —", "Opcional: su VSWR y su thru comprueban el JIG antes de la sonda", ""]
                color = style.WARNING
            elif path is None:
                cells = [self._title(name), "— sin fichero —", "Elija el fichero de esta medida", ""]
                color = style.ERROR
            elif name in self.read_errors:
                cells = [self._title(name), path.name, self.read_errors[name], ""]
                color = style.ERROR
            else:
                assert file is not None
                content = file.describe() + (f" · {file.identification}" if file.identification else "")
                when = f"{file.time:%d/%m/%Y %H:%M:%S}" + ("" if file.created is not None else " (modificación)")
                cells = [self._title(name), path.name, content, when]
                color = None
            for column, value in enumerate(cells):
                item = QTableWidgetItem(value)
                if column == 1 and path is not None:
                    item.setToolTip(html.escape(str(path)))
                if color is not None and column in (1, 2):
                    item.setForeground(color)
                if column == 0:
                    name_icon = "ok" if color is None else ("aviso" if color is style.WARNING else "error")
                    item.setIcon(icon(name_icon, (style.OK if color is None else color).name(), 16))
                self.table.setItem(row, column, item)
        self.table.resizeColumnToContents(0)
        self.table.resizeColumnToContents(1)
        has_rows = bool(self._measurement_names)
        self.add_button.setEnabled(has_rows)
        self.choose_button.setEnabled(has_rows)
        self.remove_button.setEnabled(bool(self.chosen))
