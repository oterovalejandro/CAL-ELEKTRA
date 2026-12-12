"""Tests (ELEKTRA-like): launch dialog, test window and operator dialogs.

A test is the record of a measurement launched from a test template: the
launch dialog chooses the folder (test explorer) and the template, shows what
the template will do (its hardware setup, frequencies, EUT, specifications)
and checks it; the test window runs it and then shows the record (steps,
chart with the specifications, pass / fail, setup, results and log). Opening
an existing test shows its record; «Repetir» launches the same template again
in the same folder.

The run is done in a worker thread. Operator requests are shown in the GUI
thread through a blocking queued signal, so the run waits for the answer just
like the real measurement waits for the operator.
"""

from __future__ import annotations

import gc
import html
import threading
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.library import Library, LibraryError
from calelektra.core.issues import Issue, Severity
from calelektra.gui import style
from calelektra.gui.certificate_dialog import make_certificate
from calelektra.gui.limitations_dialog import edit_limitations, limitations_problem
from calelektra.gui.icons import icon
from calelektra.gui.illustrations import illustration
from calelektra.gui.plots import ResultPlots
from calelektra.gui.report_tables import ReportTablesView
from calelektra.gui.setup_diagram import SetupDiagramView, connection_picture
from calelektra.gui.test_common import (
    SETTINGS,
    is_logarithmic,
    load_conditions,
    pending_chip,
    plan_html,
    record_coverage_factor,
    record_datasets,
    record_uncertainty,
    save_package,
    setup_rows,
    setup_state,
    show_display_settings,
    template_smoothing,
    show_plan_specifications,
    show_specifications,
    uncertainty_rows,
    verdict_chip,
)
from calelektra.gui.test_folders import TestFolderTree
from calelektra.instruments.factory import is_simulated
from calelektra.procedures.engine import (
    IMPORT_STEPS,
    JIG_ROLE,
    STEPS,
    AutoOperator,
    PlannedMeasurement,
    ProcedureRunner,
    PromptRequest,
    RunListener,
    RunPlan,
    RunResult,
    SetupMatch,
    compatible_setups,
    prepare_run,
    run_steps,
)
from calelektra.procedures.importing import (
    ImportRunner,
    describe_import,
    import_sources,
    measurement_times,
    read_measurement_file,
)
from calelektra.procedures.model import ProcedureTemplate
from calelektra.procedures.record import TestRecord
from calelektra.procedures.repetition import saved_configuration
from calelektra.services.model import Service
from calelektra.setups.model import ConfiguredSetup
from calelektra.procedures.report import certificate_problem
from calelektra.procedures.specs import VERDICTS
from calelektra.setups.connections import method_name


def default_test_name(procedure: ProcedureTemplate, eut_id: str | None = None) -> str:
    return f"{eut_id or procedure.eut_id or procedure.id} {date.today():%Y-%m-%d}"


# ── launch ─────────────────────────────────────────────────────────────────
class LaunchTestDialog(QDialog):
    """Launch a test template in a folder: the run creates the test (the record of the measurement)."""

    TITLE = "Lanzar ensayo"
    HEADER = (
        "Elija el servicio (el EUT y su calibración), la plantilla de ensayo de su grupo y uno de los hardware setups "
        "compatibles, que da las frecuencias. Cada lanzamiento crea un ensayo en el servicio: el registro de la medida. "
        "Sin servicio, el ensayo va a la carpeta elegida con el EUT por defecto de la plantilla."
    )
    ACCEPT = ("ejecutar", "Lanzar ensayo")
    EMPTY = "La biblioteca no tiene plantillas de ensayo."

    def __init__(
        self,
        library: Library,
        procedure_id: str | None = None,
        folder: Path | None = None,
        parent: QWidget | None = None,
        service: str | None = None,
    ):
        super().__init__(parent)
        self.library = library
        self.plan: RunPlan | None = None
        self.matches: list[SetupMatch] = []
        self._name_edited = False
        self.setWindowTitle(self.TITLE)
        self.resize(1280, 800)
        layout = QVBoxLayout(self)
        layout.addWidget(style.PageHeader(self.TITLE, self.HEADER))
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = style.Card("Dónde y qué", icon_name="ensayos")
        folder_title = QLabel("Carpeta del ensayo")
        folder_title.setObjectName("cardTitle")
        self.folders = TestFolderTree(library)
        self.folders.setMinimumHeight(160)
        folder_buttons = QHBoxLayout()
        new_folder = QPushButton(icon("carpeta_nueva", style.PRIMARY.name()), "Nueva carpeta…")
        external = QPushButton(icon("carpeta_externa", style.PRIMARY.name()), "Carpeta externa…")
        new_folder.clicked.connect(self.folders.create_folder)
        external.clicked.connect(self.folders.add_external)
        folder_buttons.addWidget(new_folder)
        folder_buttons.addWidget(external)
        folder_buttons.addStretch(1)
        left.body.addWidget(folder_title)
        left.body.addWidget(self.folders, 1)
        left.body.addLayout(folder_buttons)
        left.body.addWidget(style.separator())
        form = QFormLayout()
        self.service = QComboBox()
        self.service.addItem(icon("carpeta", style.NEUTRAL.name()), "— Sin servicio: en la carpeta elegida —", None)
        for item in sorted(library.services.values(), key=lambda s: s.reference):
            if item.status == "cerrado" and item.reference != service:  # a closed service is opened again from «Servicios»
                continue
            eut = library.euts.get(item.eut)
            text = f"{item.reference} · {eut.name or eut.id if eut else item.eut}"
            self.service.addItem(icon("ensayos", style.SERVICE.name()), text, item.reference)
        self.service.setToolTip("El servicio: la calibración de un EUT (su referencia LE) en un mes; el ensayo va a su carpeta")
        self.procedure = QComboBox()
        self.procedure.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.procedure.setMinimumContentsLength(24)
        self.setup = QComboBox()
        self.setup.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setup.setMinimumContentsLength(24)
        self.setup.setToolTip("Los hardware setups compatibles con la plantilla y el EUT: conectores, algoritmo y rango de ensayo")
        self.name = QLineEdit()
        self.name.setPlaceholderText("Nombre del ensayo")
        self.operator = QLineEdit()
        self.operator.setPlaceholderText("Nombre del operador")
        self.operator.setText(str(QSettings(*SETTINGS).value("operador", "")))
        self.automatic = QCheckBox("Simulación automática (sin diálogos al operador)")
        self.automatic.setToolTip("Solo con el VNA simulado: el banco simulado conecta los estándares y el EUT sin preguntar.")
        form.addRow("Servicio", self.service)
        form.addRow("Plantilla de ensayo", self.procedure)
        form.addRow("Hardware setup", self.setup)
        form.addRow("Nombre del ensayo", self.name)
        form.addRow("Operador", self.operator)
        form.addRow(self.automatic)
        self._extend_form(form)
        left.body.addLayout(form)

        right = QSplitter(Qt.Orientation.Vertical)
        setup_card = style.Card("Hardware setup", icon_name="setups")
        self.diagram = SetupDiagramView()
        self.diagram.setMinimumHeight(220)
        setup_card.body.addWidget(self.diagram, 1)
        check_card = style.Card("Comprobación previa", icon_name="ok")
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.issues = QListWidget()
        self.issues.setWordWrap(True)
        check_card.body.addWidget(self.summary)
        check_card.body.addWidget(self.issues, 1)
        right.addWidget(setup_card)
        self._extend_right(right)
        right.addWidget(check_card)
        right.setSizes([300, 420] if right.count() == 2 else [240, 300, 260])
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([460, 820])
        layout.addWidget(splitter, 1)

        bottom = QHBoxLayout()
        self.status = QLabel()
        self.status.setWordWrap(True)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.accept_button = QPushButton(icon(self.ACCEPT[0], "#ffffff"), self.ACCEPT[1])
        self.accept_button.setObjectName("primary")
        self.accept_button.clicked.connect(self._accept)
        bottom.addWidget(self.status, 1)
        bottom.addWidget(cancel)
        bottom.addWidget(self.accept_button)
        layout.addLayout(bottom)

        if folder is not None:
            self.folders.select_folder(Path(folder))
        if service:
            self.service.setCurrentIndex(max(self.service.findData(service), 0))
        self._fill_procedures(procedure_id)
        self.service.currentIndexChanged.connect(lambda _i: self._service_changed())
        self.procedure.currentIndexChanged.connect(lambda _i: self._procedure_changed())
        self.setup.currentIndexChanged.connect(lambda _i: self._setup_changed())
        self.name.textEdited.connect(self._name_typed)
        self.folders.folder_changed.connect(lambda _f: self._update_status())
        self._service_changed(initial=True)

    def current_procedure(self) -> ProcedureTemplate | None:
        return self.library.procedures.get(self.procedure.currentData())

    def current_service(self) -> Service | None:
        return self.library.services.get(self.service.currentData() or "")

    def current_eut_id(self) -> str | None:
        """The EUT of the service or, without a service, the EUT by default of the template."""
        service = self.current_service()
        if service is not None:
            return service.eut
        procedure = self.current_procedure()
        return procedure.eut_id if procedure is not None else None

    def current_setup_id(self) -> str | None:
        return self.setup.currentData()

    def _fill_procedures(self, wanted: str | None = None) -> None:
        """The templates that the dialog admits; with a service, those of the group of its EUT."""
        current = wanted or self.procedure.currentData()
        service = self.current_service()
        eut = self.library.euts.get(service.eut) if service is not None else None
        group = self.library.group_of(eut) if eut is not None else None
        self.procedure.blockSignals(True)
        self.procedure.clear()
        for procedure in sorted(self.library.procedures.values(), key=lambda p: p.name):
            if self._admits(procedure) and (group is None or procedure.group_id == group.id):
                self.procedure.addItem(icon("procedimientos", style.PRIMARY.name()), procedure.name, procedure.id)
        self.procedure.setCurrentIndex(max(self.procedure.findData(current), 0) if current else 0)
        self.procedure.blockSignals(False)

    def _service_changed(self, initial: bool = False) -> None:
        service = self.current_service()
        self.folders.setEnabled(service is None)
        if not initial:
            self._fill_procedures()
        self._procedure_changed()

    def _fill_setups(self) -> None:
        """The hardware setups compatible with the template and the EUT (the preferred one first)."""
        procedure = self.current_procedure()
        current = self.setup.currentData()
        self.matches = compatible_setups(self.library, procedure, self.current_eut_id(), self._day()) if procedure is not None else []
        self.setup.blockSignals(True)
        self.setup.clear()
        for match in self.matches:
            if not match.compatible:
                continue
            text = match.setup.name + (" (preferido)" if match.preferred else "") + (" — con errores" if match.problems else "")
            color = style.ERROR if match.problems else style.PRIMARY
            self.setup.addItem(icon("setups", color.name()), text, match.setup.id)
        if self.setup.count() == 0:
            self.setup.addItem(icon("error", style.ERROR.name()), "— Ningún hardware setup compatible —", None)
        index = self.setup.findData(current) if current else -1
        if index < 0:
            index = next((i for i in range(self.setup.count()) if self.setup.itemData(i) and not self.setup.itemText(i).endswith("con errores")), 0)
        self.setup.setCurrentIndex(index)
        self.setup.blockSignals(False)

    def _setup_changed(self) -> None:
        self._procedure_changed(refill=False)

    def _day(self) -> date | None:
        """The day the calibrations of the equipment are checked on (today)."""
        return None

    def _incompatible_issues(self) -> list[Issue]:
        """Why the other hardware setups of the algorithm cannot be used with the template and the EUT."""
        return [
            Issue(Severity.INFO, "setup.incompatible", f"No compatible: «{m.setup.name}»: {m.reasons[0]}")
            for m in self.matches
            if not m.compatible and m.reasons
        ]

    # hooks of the dialogs that launch otherwise (import of measurement files)
    def _admits(self, _procedure: ProcedureTemplate) -> bool:
        return True

    def _extend_form(self, _form: QFormLayout) -> None: ...

    def _extend_right(self, _splitter: QSplitter) -> None: ...

    def _plan_changed(self) -> None: ...

    def _issues(self) -> list:
        return (list(self.plan.issues) if self.plan is not None else []) + self._incompatible_issues()

    def _problem(self) -> str | None:
        return None

    def _ready_text(self, folder: Path) -> str:
        return f"El ensayo se guardará en {folder}"

    def _show_issues(self) -> None:
        self.issues.clear()
        issues = self._issues()
        for issue in sorted(issues, key=lambda i: -int(i.severity)):
            self.issues.addItem(QListWidgetItem(style.severity_icon(self, issue.severity), issue.message))
        if not issues and self.plan is not None:
            self.issues.addItem(QListWidgetItem(style.severity_icon(self, None), "Todo listo: hardware setup, EUT y especificaciones compatibles"))

    def current_folder(self) -> Path | None:
        service = self.current_service()
        if service is not None:
            return service.tests_folder
        return self.folders.current_folder()

    def _name_typed(self, _text: str) -> None:
        self._name_edited = True
        self._update_status()

    def _procedure_changed(self, refill: bool = True) -> None:
        procedure = self.current_procedure()
        self.issues.clear()
        if refill:
            self._fill_setups()
        if procedure is None:
            self.plan = None
            self.summary.setText(self.EMPTY if self.service.currentData() is None else "No hay plantillas de ensayo del grupo del EUT del servicio.")
            self.diagram.scene().clear()
            self._plan_changed()
            self._update_status()
            return
        if not self._name_edited:
            self.name.setText(default_test_name(procedure, self.current_eut_id()))
        self.plan = self._prepare(procedure)
        self.summary.setText(plan_html(self.library, self.plan))
        if self.plan.setup is not None and self.plan.template is not None:
            self.diagram.show_setup(self.plan.template, self.plan.setup, self.library, self.plan.analysis, setup_state(self.plan.template))
            QTimer.singleShot(0, self.diagram.fit)
        else:
            self.diagram.scene().clear()
        simulated = self.plan.vna is not None and is_simulated(self.plan.vna, self.library)
        self.automatic.setEnabled(simulated)
        if not simulated:
            self.automatic.setChecked(False)
        self._plan_changed()
        self._show_issues()
        self._update_status()

    def _prepare(self, procedure: ProcedureTemplate) -> RunPlan:
        return prepare_run(self.library, procedure, self._day(), self.current_setup_id(), self.current_eut_id())

    def _update_status(self) -> None:
        folder = self.current_folder()
        problem = None
        if folder is None:
            problem = "Elija la carpeta del ensayo"
        elif not self.name.text().strip():
            problem = "Indique el nombre del ensayo"
        elif self.plan is None:
            problem = "Elija la plantilla de ensayo"
        elif not self.plan.ok:
            errors = [i.message for i in self.plan.issues if i.severity is Severity.ERROR]
            problem = f"{len(errors)} error(es): {errors[0]}"
        else:
            problem = self._problem()
        if problem:
            self.status.setText(f"<span style='color:{style.ERROR.name()}'>✖ {html.escape(problem)}</span>")
            self.accept_button.setEnabled(False)
            return
        warnings = sum(1 for i in self._issues() if i.severity is Severity.WARNING)
        extra = f" ({warnings} avisos)" if warnings else ""
        self.status.setText(f"<span style='color:{style.OK.name()}'>✔ Listo{extra}.</span> {html.escape(self._ready_text(folder))}")
        self.accept_button.setEnabled(True)

    def _accept(self) -> None:
        if self.plan is None or not self.plan.ok or self.current_folder() is None or self._problem():
            return
        QSettings(*SETTINGS).setValue("operador", self.operator.text().strip())
        self.accept()


# ── operator dialogs ───────────────────────────────────────────────────────
TABLE_ALGORITHMS = ("vna_2_puertos", "vna_acoplador", "vna_sonda_corriente", "vna_antena", "vna_lisn")  # those with the tab «Tabla» (the certificate)


class PromptDialog(QDialog):
    """Request to the operator: connect a standard, the EUT… or confirm."""

    def __init__(self, prompt: PromptRequest, parent: QWidget | None = None, picture: QPixmap | None = None):
        super().__init__(parent)
        self.setWindowTitle(prompt.title)
        self.setModal(False)  # «Detener» of the test window stays usable while the operator is asked
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        title = QLabel(prompt.title)
        title.setObjectName("pageTitle")
        title.setWordWrap(True)
        layout.addWidget(title)
        if picture is not None or prompt.image:
            pixmap = picture if picture is not None else illustration(prompt.image)
            ratio = pixmap.devicePixelRatio()
            if pixmap.width() / ratio > 520:  # the drawing of a connection: as wide as the request
                pixmap = pixmap.scaledToWidth(round(520 * ratio), Qt.TransformationMode.SmoothTransformation)
                pixmap.setDevicePixelRatio(ratio)
            label = QLabel()
            label.setPixmap(pixmap)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet("background: #ffffff; border: 1px solid #dde3ea; border-radius: 8px; padding: 8px;")
            layout.addWidget(label)
        message = QLabel(prompt.message)
        message.setWordWrap(True)
        message.setStyleSheet("font-size: 13px;")
        layout.addWidget(message)
        for detail in prompt.details:
            label = QLabel(f"• {detail}")
            label.setWordWrap(True)
            layout.addWidget(label)
        buttons = QHBoxLayout()
        stop = QPushButton(icon("detener", style.ERROR.name()), "Detener ensayo" if prompt.kind == "conectar" else "No")
        stop.setObjectName("danger")
        stop.clicked.connect(self.reject)
        go = QPushButton(icon("ok", "#ffffff"), "Hecho, continuar" if prompt.kind == "conectar" else "Sí, continuar")
        go.setObjectName("primary")
        go.setDefault(True)
        go.clicked.connect(self.accept)
        buttons.addWidget(stop)
        buttons.addStretch(1)
        buttons.addWidget(go)
        layout.addLayout(buttons)


class PromptBridge(QObject):
    """Lives in the GUI thread; the worker asks with ``ask`` and waits until the operator answers.

    The dialog is not modal: the test can be stopped from the window (or the
    menu) while it is open, and ``cancel`` closes it.
    """

    requested = Signal(object)

    def __init__(self, parent_widget: QWidget, picture: Callable[[PromptRequest], QPixmap | None] | None = None):
        super().__init__()
        self.parent_widget = parent_widget
        self.picture = picture  # the drawing of a request, when the window has a better one than the generic
        self.answer = False
        self.dialog: PromptDialog | None = None
        self._answered = threading.Event()
        self._cancelled = threading.Event()
        self.requested.connect(self._show)  # queued: emitted from the worker thread

    def ask(self, prompt: PromptRequest) -> bool:
        """From the worker thread: show the request and wait for the answer (``False`` if the test is stopped)."""
        if self._cancelled.is_set():
            return False
        self._answered.clear()
        self.requested.emit(prompt)
        while not self._answered.wait(0.1):
            if self._cancelled.is_set():
                return False
        return self.answer

    def cancel(self) -> None:
        """The test is stopped: close the request on screen (answer «no»)."""
        self._cancelled.set()
        if self.dialog is not None:
            self.dialog.reject()

    @Slot(object)
    def _show(self, prompt: PromptRequest) -> None:
        if self._cancelled.is_set():
            self._finish(False)
            return
        dialog = PromptDialog(prompt, self.parent_widget, self.picture(prompt) if self.picture is not None else None)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect(lambda result: self._finish(result == QDialog.DialogCode.Accepted))
        self.dialog = dialog
        dialog.show()

    def _finish(self, accepted: bool) -> None:
        self.answer = accepted
        self.dialog = None
        self._answered.set()


class GuiOperator:
    def __init__(self, bridge: PromptBridge):
        self.bridge = bridge

    def request(self, prompt: PromptRequest) -> bool:
        return self.bridge.ask(prompt)  # the worker thread waits until the dialog closes


_RUNNING_WORKERS = 0  # tests running in their threads: Python's cyclic garbage collector waits meanwhile


def _pause_collector() -> None:
    """Before a test runs in its thread (the GUI thread): the pending garbage is collected here, and the automatic
    collection waits until no test runs. A collection started by the thread of a test could destroy Qt objects of the
    GUI (wrappers in reference cycles) out of their thread: a crash. Reference counting still frees the rest."""
    global _RUNNING_WORKERS
    gc.collect()
    _RUNNING_WORKERS += 1
    gc.disable()


def _resume_collector() -> None:
    """When a test ends (in the GUI thread): the automatic collection again, once no test runs."""
    global _RUNNING_WORKERS
    _RUNNING_WORKERS = max(0, _RUNNING_WORKERS - 1)
    if _RUNNING_WORKERS == 0:
        gc.enable()
        gc.collect()


class RunWorker(QObject):
    step = Signal(str, str, str)
    log = Signal(str, str)
    data = Signal(str, object, object)
    uncertainty = Signal(str, object)
    progress = Signal(float, str)
    finished = Signal(object)

    def __init__(self, runner: ProcedureRunner | None):
        super().__init__()
        self.runner = runner

    @Slot()
    def run(self) -> None:
        assert self.runner is not None
        result = self.runner.run()
        self.finished.emit(result)


class _Listener(RunListener):
    def __init__(self, worker: RunWorker):
        self.worker = worker

    def step_changed(self, key: str, status: str, detail: str = "") -> None:
        self.worker.step.emit(key, status, detail)

    def log(self, level: str, message: str) -> None:
        self.worker.log.emit(level, message)

    def data(self, name: str, frequencies, s) -> None:
        self.worker.data.emit(name, frequencies, s)

    def uncertainty(self, name: str, frequencies, traces) -> None:
        self.worker.uncertainty.emit(name, traces)

    def progress(self, fraction: float, text: str = "") -> None:
        self.worker.progress.emit(fraction, text)


LOG_COLORS = {"error": "#c0392b", "aviso": "#d98a00", "operador": "#2b7bb9"}
SPEC_COLUMNS = ["Especificación", "Medida", "Parámetro", "Criterio", "Resultado", "Margen mínimo", "A la frecuencia", "Puntos fuera de especificación"]


# ── test window ────────────────────────────────────────────────────────────
class TestWindow(QWidget):
    """A launch of a test template (and then its record), or an existing test record.

    ``TestWindow(library, procedure, folder, name)`` prepares a launch;
    ``TestWindow(library, procedure, folder, name, imports={…})`` the import of measurement files
    (``procedures/importing.py``); ``TestWindow(library, record=…)`` shows a test already made.
    """

    __test__ = False  # not a pytest test class

    finished = Signal(str)  # folder of the test
    record_changed = Signal(str)  # folder of the test: its record was changed (ambient conditions)

    def __init__(
        self,
        library: Library,
        procedure: ProcedureTemplate | None = None,
        folder: Path | None = None,
        name: str | None = None,
        operator_name: str = "",
        automatic: bool = False,
        record: TestRecord | None = None,
        parent: QWidget | None = None,
        today: date | None = None,
        imports: dict[str, Path] | None = None,
        measured: datetime | None = None,
        setup: ConfiguredSetup | str | None = None,
        eut: str | None = None,
        service: Service | None = None,
    ):
        super().__init__(parent)
        self.library = library
        self.imports = dict(imports) if imports is not None else None  # measurement files to import, instead of measuring
        self.measured = measured  # start of the imported measurements (None: that of the files)
        self.setup_choice = setup  # the hardware setup chosen among the compatible ones (or the copy kept by a test)
        self.eut_choice = eut or (service.eut if service is not None else None)
        self.service = service
        self.notices: list[str] = []  # a repetition: newer versions of its template or its setup
        self.repetition: dict | None = None
        self.procedure = procedure
        self.folder = Path(folder) if folder is not None else (record.folder.parent if record is not None and record.folder else library.tests_folder)
        self.name = name
        self.operator_name = operator_name or (record.operator if record is not None else "") or ""
        self.automatic = automatic
        self.today = today  # date of the checks (calibrations); None: today
        self.record = record
        self.result: RunResult | None = None
        self.thread: QThread | None = None
        self._collector_held = False  # this window keeps the automatic garbage collection waiting (its test runs)
        self.worker: RunWorker | None = None
        self.runner: ProcedureRunner | None = None
        self.bridge: PromptBridge | None = None
        self.running = False
        self.plan: RunPlan | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 8)

        header = QHBoxLayout()
        texts = QVBoxLayout()
        self.title_label = QLabel()
        self.title_label.setObjectName("pageTitle")
        self.subtitle = QLabel()
        self.subtitle.setObjectName("pageSubtitle")
        self.subtitle.setWordWrap(True)
        texts.addWidget(self.title_label)
        texts.addWidget(self.subtitle)
        header.addLayout(texts, 1)
        self.chips = QHBoxLayout()
        self.chips.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        header.addLayout(self.chips)
        self.badge = style.StatusBadge()
        header.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(header)

        controls = QHBoxLayout()
        self.start_button = QPushButton(icon("ejecutar", "#ffffff"), "Iniciar ensayo")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.start)
        self.stop_button = QPushButton(icon("detener", style.ERROR.name()), "Detener")
        self.stop_button.setObjectName("danger")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop)
        self.folder_button = QPushButton(icon("carpeta", style.PRIMARY.name()), "Abrir carpeta")
        self.folder_button.clicked.connect(self.open_folder)
        self.conditions_button = QPushButton(icon("condiciones", style.PRIMARY.name()), "Condiciones ambientales…")
        self.conditions_button.setToolTip(
            "Cargar las condiciones ambientales del ensayo (fichero .xlsx de la sonda TPH) y completar la incertidumbre"
        )
        self.conditions_button.clicked.connect(lambda: self.load_conditions())
        self.save_button = QPushButton(icon("guardar", style.PRIMARY.name()), "Guardar ensayo…")
        self.save_button.setToolTip(
            "Guardar toda la información del ensayo en un .zip: hardware setup, plantilla, horas de inicio y fin, "
            "condiciones ambientales, resultados sin suavizado e incertidumbre"
        )
        self.save_button.clicked.connect(lambda: self.save_package())
        self.certificate_button = QPushButton(icon("certificado", style.PRIMARY.name()), "Certificado…")
        self.certificate_button.setToolTip(
            "Certificado de calibración (.docx) de un cable o un acoplador direccional con la plantilla de Word del "
            "laboratorio: EUT, equipos, condiciones ambientales, criterios de aceptación, gráficas, tablas y limitaciones de uso"
        )
        self.certificate_button.clicked.connect(lambda: self.make_certificate())
        self.limitations_button = QPushButton(icon("aviso", style.PRIMARY.name()), "Limitaciones…")
        self.limitations_button.setToolTip(
            "Limitaciones de uso del equipo calibrado (un puerto, un parámetro con su traza o en un rango, un rango de "
            "frecuencias): lo que dejan fuera no se evalúa y el certificado las recoge"
        )
        self.limitations_button.clicked.connect(lambda: self.edit_limitations())
        self.action_start = QAction(icon("ejecutar", style.OK.name()), "Iniciar", self)
        self.action_start.triggered.connect(self.start)
        self.action_stop = QAction(icon("detener", style.ERROR.name()), "Detener", self)
        self.action_stop.triggered.connect(self.stop)
        self.action_folder = QAction(icon("carpeta", style.PRIMARY.name()), "Abrir\ncarpeta", self)
        self.action_folder.triggered.connect(self.open_folder)
        self.action_conditions = QAction(icon("condiciones", style.PRIMARY.name()), "Condiciones\nambientales", self)
        self.action_conditions.setToolTip(self.conditions_button.toolTip())
        self.action_conditions.triggered.connect(lambda: self.load_conditions())
        self.action_save = QAction(icon("guardar", style.PRIMARY.name()), "Guardar\nensayo", self)
        self.action_save.setToolTip(self.save_button.toolTip())
        self.action_save.triggered.connect(lambda: self.save_package())
        self.action_certificate = QAction(icon("certificado", style.PRIMARY.name()), "Certificado", self)
        self.action_certificate.setToolTip(self.certificate_button.toolTip())
        self.action_certificate.triggered.connect(lambda: self.make_certificate())
        self.action_limitations = QAction(icon("aviso", style.PRIMARY.name()), "Limitaciones\nde uso", self)
        self.action_limitations.setToolTip(self.limitations_button.toolTip())
        self.action_limitations.triggered.connect(lambda: self.edit_limitations())
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress_label = QLabel()
        self.progress_label.setObjectName("pageSubtitle")
        controls.addWidget(self.start_button)
        controls.addWidget(self.stop_button)
        controls.addSpacing(10)
        controls.addWidget(self.progress, 1)
        controls.addWidget(self.progress_label)
        controls.addSpacing(10)
        controls.addWidget(self.conditions_button)
        controls.addWidget(self.save_button)
        controls.addWidget(self.limitations_button)
        controls.addWidget(self.certificate_button)
        controls.addWidget(self.folder_button)
        layout.addLayout(controls)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        steps_card = style.Card("Flujo del ensayo", icon_name="procedimientos")
        self.steps = QListWidget()
        self.steps.setMinimumWidth(330)
        self.steps.setWordWrap(True)
        self.step_items: dict[str, QListWidgetItem] = {}
        self.flow: tuple[str, ...] = ()
        algorithm = record.algorithm if record is not None else (self.procedure.algorithm if self.procedure is not None else None)
        self._set_flow(IMPORT_STEPS if self.importing or (record is not None and record.imported) else run_steps(algorithm))
        steps_card.body.addWidget(self.steps)
        plan_card = style.Card("Plantilla de ensayo", icon_name="info")
        self.plan_label = QLabel()
        self.plan_label.setWordWrap(True)
        self.plan_label.setTextFormat(Qt.TextFormat.RichText)
        self.plan_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        plan_card.body.addWidget(self.plan_label)
        plan_card.body.addStretch(1)
        left_layout.addWidget(steps_card, 3)
        left_layout.addWidget(plan_card, 3)

        self.tabs = QTabWidget()
        self.plots = ResultPlots()  # S-parameters, or RL and TL of a directional coupler
        self.plot = self.plots.s_parameters
        self.spec_table = style.make_table(SPEC_COLUMNS)
        self.diagram = SetupDiagramView()
        self.results = style.make_table(["Resultado", "Valor"], stretch_column=1)
        self.report_tables = ReportTablesView()  # the tables Fwd and Rev of the certificate (2-port tests)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.tabs.addTab(self.plots, icon("grafica", style.PRIMARY.name()), "Gráfica")
        self.tabs.addTab(self.report_tables, icon("tabla", style.PRIMARY.name()), "Tabla")
        self.tabs.addTab(self.spec_table, icon("veredicto", style.PRIMARY.name()), "Pasa / falla")
        self.tabs.addTab(self.diagram, icon("setups", style.PRIMARY.name()), "Hardware setup")
        self.tabs.addTab(self.results, icon("ok", style.PRIMARY.name()), "Resultados")
        self.tabs.addTab(self.log_view, icon("procedimientos", style.PRIMARY.name()), "Registro")
        splitter.addWidget(left)
        splitter.addWidget(self.tabs)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)
        if record is not None:
            self.show_record(record)
        else:
            self.show_launch()

    # ── state ──────────────────────────────────────────────────────────────
    @property
    def importing(self) -> bool:
        """The window imports measurement files (instead of measuring with the VNA)."""
        return self.imports is not None

    def _set_flow(self, keys: tuple[str, ...]) -> None:
        """The steps of the run: those of a measurement or those of an import."""
        if tuple(keys) == self.flow:
            return
        self.flow = tuple(keys)
        self.steps.clear()
        self.step_items = {}
        for key in self.flow:
            item = QListWidgetItem(style.status_icon("pendiente"), STEPS[key])
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.steps.addItem(item)
            self.step_items[key] = item

    @property
    def title(self) -> str:
        if self.record is not None:
            return f"Ensayo: {self.record.title}"
        return f"Ensayo: {self.name or (self.procedure.name if self.procedure else '')}"

    @property
    def test_folder(self) -> str | None:
        return str(self.record.folder) if self.record is not None and self.record.folder else None

    def ribbon_actions(self) -> list[QAction | None]:
        return [
            self.action_start,
            self.action_stop,
            None,
            self.action_conditions,
            self.action_save,
            self.action_limitations,
            self.action_certificate,
            None,
            self.action_folder,
        ]

    @property
    def template_id(self) -> str | None:
        if self.procedure is not None:
            return self.procedure.id
        return self.record.template_id if self.record is not None else None

    def library_changed(self) -> None:
        """The library changed (equipment, setups or templates edited): the window uses their current versions.

        Before a run, the launch is checked again; after a run, «Repetir» launches the current version of the
        template. The record of a test made is not changed: it keeps what was used.
        """
        if self.running:
            return
        self.procedure = self.library.procedures.get(self.template_id or "")
        if self.record is not None:
            self.start_button.setEnabled(self.procedure is not None)
            self._show_diagram()
            self._sync_actions()
        elif self.procedure is not None:
            self.show_launch()
        else:
            self.badge.set_state("Plantilla eliminada", style.ERROR)
            self.start_button.setEnabled(False)
            self._sync_actions()

    def _reset_steps(self) -> None:
        for key, item in self.step_items.items():
            item.setIcon(style.status_icon("pendiente"))
            item.setText(STEPS[key])

    def _launch_day(self) -> date | None:
        """The day of the checks of a launch: an import checks the calibrations on the day of its measurement."""
        if self.today is not None or not self.importing:
            return self.today
        if self.measured is not None:
            return self.measured.date()
        files = []
        for path in (self.imports or {}).values():
            try:
                files.append(read_measurement_file(path))
            except (OSError, ValueError):
                continue
        return measurement_times(files)[0].date() if files else None

    def show_launch(self) -> None:
        """Before the run: what the template will do and its check."""
        assert self.procedure is not None
        self.record = None
        self._set_flow(IMPORT_STEPS if self.importing else run_steps(self.procedure.algorithm))
        self.plan = prepare_run(self.library, self.procedure, self._launch_day(), self.setup_choice, self.eut_choice)
        self.title_label.setText(self.name or self.procedure.name)
        what = f"importación de {len(self.imports or {})} fichero(s) de medida · " if self.importing else ""
        self.subtitle.setText(f"{self.procedure.name} · {what}se guardará en {self.folder}")
        self._set_chips(None)
        notices = "".join(f"<p style='color:{style.WARNING.name()}'><b>⚠ {html.escape(notice)}</b></p>" for notice in self.notices)
        service = f"<b>Servicio:</b> {html.escape(self.service.reference)}<br>" if self.service is not None else ""
        self.plan_label.setText(notices + service + plan_html(self.library, self.plan))
        self._show_diagram()
        self.plots.clear()
        self.plot = self.plots.for_algorithm(self.procedure.algorithm)
        self.results.setRowCount(0)
        self.spec_table.setRowCount(0)
        self._show_tables(self.procedure.algorithm)
        self.log_view.clear()
        self._reset_steps()
        for notice in self.notices:
            self._append_log("aviso", notice)
        for issue in self.plan.issues:
            self._append_log("error" if issue.severity is Severity.ERROR else "aviso", issue.message)
        runnable = self.plan.ok
        ready = "Listo para importar" if self.importing else "Listo para lanzar"
        self.badge.set_state(ready if runnable else "No ejecutable", style.INDIGO if runnable else style.ERROR)
        self.progress.setValue(0)
        self.progress_label.setText("")
        self.start_button.setText("Importar y postprocesar" if self.importing else "Iniciar ensayo")
        self.start_button.setToolTip("")
        self.start_button.setEnabled(runnable)
        self.stop_button.setEnabled(False)
        self.folder_button.setEnabled(self.folder.is_dir())
        self.conditions_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.certificate_button.setEnabled(False)
        self.limitations_button.setEnabled(False)
        self._sync_actions()

    def show_record(self, record: TestRecord) -> None:
        """A test already made: its record and files."""
        self.record = record
        self._set_flow(IMPORT_STEPS if record.imported else run_steps(record.algorithm))
        template = record.launched_template()
        self.title_label.setText(record.title)
        setup_name = record.setup.get("nombre", record.setup.get("id", "—"))
        self.subtitle.setText(
            f"{record.procedure.get('nombre', '—')} · setup {setup_name} · EUT {record.dut_id or '—'} · {record.folder}"
        )
        self._set_chips(record)
        current = self.library.procedures.get(record.template_id or "")
        self.procedure = current
        self.plan = None
        summary = []
        if template is not None:
            summary.append(f"<b>Plantilla</b> (como se lanzó): {html.escape(template.name)} v{html.escape(template.version)}")
        frequencies = record.sweep
        if frequencies:
            summary.append(
                f"<b>Frecuencias</b> (del setup): {html.escape(str(frequencies.get('modo', '')))} {frequencies.get('inicio')} – "
                f"{frequencies.get('fin')}, {frequencies.get('puntos')} puntos"
            )
        if record.dut:
            summary.append(f"<b>EUT:</b> {html.escape(str(record.dut.get('id')))} — {html.escape(str(record.dut.get('modelo', '')))}")
        if record.imported:
            names = ", ".join(str(entry.get("original")) for entry in record.importation.get("ficheros", []))
            summary.append(
                f"<b>Medidas importadas:</b> {html.escape(names)} — calibración y ajustes del barrido declarados por la plantilla; "
                f"hora de la medida {html.escape(str(record.importation.get('hora_medida', '—')))}"
            )
        if record.specifications:
            summary.append("<b>Especificaciones:</b> " + html.escape("; ".join(str(s.get("nombre")) for s in record.specifications)))
        if record.uncertainty:
            k = record_coverage_factor(record)
            summary.append(f"<b>Incertidumbre</b> (k={k:g}): {html.escape(str(record.uncertainty.get('documento', '—')))}")
        self.plan_label.setText("<br>".join(summary))
        self._show_diagram()
        self.log_view.clear()
        self._reset_steps()
        for step in record.steps:
            self._step(step.key, step.status, step.detail)
        self.progress.setValue(1000 if record.status in ("completado", "verificacion_fallida") else self.progress.value())
        self.progress_label.setText(record.status_name)
        self.badge.set_state(record.status_name, style.status_color(record.status))
        self.plots.clear()
        self.plot = self.plots.for_algorithm(record.algorithm)
        for label, frequencies_hz, s in record_datasets(record):
            self.plot.set_data(label, frequencies_hz, s, log_x=is_logarithmic(record))
        for label, bands in record_uncertainty(record).items():
            self.plot.set_uncertainty(label, bands, record_coverage_factor(record))
        show_specifications(self.plot, record)
        show_display_settings(self.plot, record)
        self._show_antenna(record)
        self._show_lisn(record)
        self._fill_results(record)
        self._fill_specs(record)
        self._show_tables(record.algorithm, record)
        log = record.folder / "registro.txt" if record.folder else None
        if log is not None and log.is_file():
            self.log_view.setPlainText(log.read_text(encoding="utf-8", errors="replace"))
        if record.imported:
            self.start_button.setText("Repetir importación")
            self.start_button.setToolTip(
                "Importa otra vez los ficheros del ensayo (sus copias de importados/) con la versión actual de la plantilla: "
                "un ensayo nuevo en la misma carpeta"
            )
        else:
            self.start_button.setText("Repetir ensayo")
            self.start_button.setToolTip("Lanza otra vez la plantilla en la misma carpeta (un ensayo nuevo)")
        self.start_button.setEnabled(current is not None or template is not None)
        self.stop_button.setEnabled(False)
        self.folder_button.setEnabled(record.folder is not None)
        done = record.folder is not None and record.status != "en_curso"
        self.conditions_button.setEnabled(done)
        self.save_button.setEnabled(done)
        self.certificate_button.setEnabled(done and certificate_problem(record) is None)
        self.limitations_button.setEnabled(done and limitations_problem(record) is None)
        self._sync_actions()

    def _set_chips(self, record: TestRecord | None) -> None:
        while self.chips.count():
            widget = self.chips.takeAt(0).widget()
            if widget:
                widget.deleteLater()
        if record is not None:
            simulated = record.simulated
        else:
            simulated = not self.importing and self.plan is not None and self.plan.vna is not None and is_simulated(self.plan.vna, self.library)
        if simulated:
            text = "SIMULADO" if record is not None and record.imported else "SIMULACIÓN" + (" AUTOMÁTICA" if self.automatic else "")
            self.chips.addWidget(style.chip(text, style.SIMULATION), 0, Qt.AlignmentFlag.AlignVCenter)
        if (record.imported if record is not None else self.importing):
            self.chips.addWidget(style.chip("MEDIDA IMPORTADA", style.INDIGO), 0, Qt.AlignmentFlag.AlignVCenter)
        chip = verdict_chip(record.verdict if record is not None else None)
        if chip is not None:
            self.chips.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)
        chip = pending_chip(record)
        if chip is not None:
            self.chips.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)

    def _measurement(self, name: str | None) -> PlannedMeasurement | None:
        if self.plan is None or name is None:
            return None
        return next((measurement for measurement in self.plan.measurements if measurement.name == name), None)

    def prompt_picture(self, prompt: PromptRequest) -> QPixmap | None:
        """For each pair of ports of a coupler: the coupler with its ports on the planes and on the loads. For a current
        probe: its JIG alone between the planes, then the probe inside the JIG (0.21)."""
        if self.procedure is not None and self.procedure.algorithm == "vna_sonda_corriente" and self.plan is not None:
            if prompt.measurement == "JIG" and self.plan.expanded is not None:
                return connection_picture(self.plan.expanded, self.library, "jig", focus=JIG_ROLE)
            measurement = self._measurement(prompt.measurement)
            if measurement is not None and measurement.expanded is not None:
                return connection_picture(measurement.expanded, self.library, "medida")
            return None
        measurement = self._measurement(prompt.measurement)
        if measurement is None or measurement.expanded is None or self.procedure is None or self.procedure.algorithm != "vna_acoplador":
            return None
        return connection_picture(measurement.expanded, self.library)

    def _prompted(self, prompt: PromptRequest) -> None:
        """While the EUT is connected for a measurement, the hardware setup tab shows that connection."""
        plan = self.plan
        if prompt.measurement == "JIG" and plan is not None and plan.template is not None and plan.setup is not None:
            self.diagram.show_setup(plan.template, plan.setup, self.library, plan.analysis, "jig", expanded=plan.expanded)
            return
        measurement = self._measurement(prompt.measurement)
        if measurement is None or measurement.expanded is None or plan is None or plan.template is None or plan.setup is None:
            return
        self.diagram.show_setup(plan.template, plan.setup, self.library, plan.analysis, "medida", expanded=measurement.expanded)

    def _show_diagram(self) -> None:
        plan = self.plan
        if plan is None and self.procedure is not None:
            plan = prepare_run(self.library, self.procedure, self.today, self.setup_choice, self.eut_choice)
        if plan is None or plan.setup is None or plan.template is None:
            self.diagram.scene().clear()
            return
        self.diagram.show_setup(plan.template, plan.setup, self.library, plan.analysis, setup_state(plan.template))
        QTimer.singleShot(0, self.diagram.fit)

    def _sync_actions(self) -> None:
        self.action_start.setText("Repetir" if self.record is not None and not self.running else ("Importar" if self.importing else "Iniciar"))
        self.action_start.setEnabled(self.start_button.isEnabled())
        self.action_stop.setEnabled(self.stop_button.isEnabled())
        self.action_folder.setEnabled(self.folder_button.isEnabled())
        self.action_conditions.setEnabled(self.conditions_button.isEnabled())
        self.action_save.setEnabled(self.save_button.isEnabled())
        self.action_certificate.setEnabled(self.certificate_button.isEnabled())
        self.action_limitations.setEnabled(self.limitations_button.isEnabled())

    # ── actions ────────────────────────────────────────────────────────────
    def start(self) -> None:
        """Launch the template; after a test, repeat it with the same configuration (a new test in the same folder).

        A repetition uses the template and the hardware setup kept by the test, with the same EUT and service; if
        they have a newer version in the library, it says so.
        """
        if self.running:
            return
        if self.record is not None:
            try:
                day = None if self.record.imported else (self.today or date.today())  # imported: the time of its files
                configuration = saved_configuration(self.library, self.record, day)
            except LibraryError as exc:
                QMessageBox.warning(self, "Repetir ensayo", str(exc))
                return
            self.procedure = configuration.procedure
            self.setup_choice, self.eut_choice = configuration.setup, configuration.eut_id
            self.service, self.folder, self.notices = configuration.service, configuration.folder, configuration.notices
            self.repetition = {"ensayo": self.record.id, "avisos": list(self.notices)}
            if self.record.imported:  # the copies of the imported files, with the time of their measurement
                self.imports, self.measured = import_sources(self.record)
            else:
                self.imports, self.measured = None, None
            self.name = f"{self.record.title} (repetición)"
            self.show_launch()
            if self.plan is None or not self.plan.ok:
                return
        assert self.procedure is not None
        self.result = None
        self.plots.clear()
        self.plot = self.plots.for_algorithm(self.procedure.algorithm)
        self.plot.set_smoothing(*template_smoothing(self.procedure))
        if self.plan is not None:
            show_plan_specifications(self.plot, self.plan)  # the specifications while measuring
        self.results.setRowCount(0)
        self.spec_table.setRowCount(0)
        self.log_view.clear()
        self._reset_steps()
        self.bridge = PromptBridge(self, self.prompt_picture)
        self.bridge.requested.connect(self._prompted)
        operator = AutoOperator() if self.automatic else GuiOperator(self.bridge)
        self.worker = RunWorker(None)
        listener = _Listener(self.worker)
        if self.imports is not None:
            self.runner = ImportRunner(
                self.library,
                self.procedure,
                self.imports,
                self.measured,
                listener,
                self.operator_name or None,
                today=self.today,
                folder=self.folder,
                name=self.name or default_test_name(self.procedure, self.eut_choice),
                setup=self.setup_choice,
                eut=self.eut_choice,
                service=self.service,
                repetition=self.repetition,
            )
        else:
            self.runner = ProcedureRunner(
                self.library,
                self.procedure,
                operator,
                listener,
                self.operator_name or None,
                folder=self.folder,
                name=self.name or default_test_name(self.procedure, self.eut_choice),
                today=self.today,
                setup=self.setup_choice,
                eut=self.eut_choice,
                service=self.service,
                repetition=self.repetition,
            )
        self.worker.runner = self.runner
        self.thread = QThread(self)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.step.connect(self._step)
        self.worker.log.connect(self._append_log)
        self.worker.data.connect(self._data)
        self.worker.uncertainty.connect(self._uncertainty)
        self.worker.progress.connect(self._progress)
        self.worker.finished.connect(self._finished)
        self.worker.finished.connect(self.thread.quit, Qt.ConnectionType.DirectConnection)  # thread-safe; not through the GUI queue, which a wait() blocks
        self.running = True
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.conditions_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.certificate_button.setEnabled(False)
        self.limitations_button.setEnabled(False)
        self.badge.set_state("En curso", style.ACCENT)
        self.progress.setValue(0)
        self._sync_actions()
        self._hold_collector()
        self.thread.start()

    def stop(self) -> None:
        if self.runner is not None and self.running:
            self.runner.stop()
            if self.bridge is not None:
                self.bridge.cancel()  # a request to the operator on screen
            self.badge.set_state("Deteniendo…", style.WARNING)
            self.stop_button.setEnabled(False)
            self._sync_actions()

    def wait(self, timeout_ms: int = 30_000) -> None:
        if self.thread is not None:
            self.thread.wait(timeout_ms)
            if self.thread.isFinished():
                self._release_collector()  # the window may close before its «finished» arrives

    def _hold_collector(self) -> None:
        if not self._collector_held:
            self._collector_held = True
            _pause_collector()

    def _release_collector(self) -> None:
        if self._collector_held:
            self._collector_held = False
            _resume_collector()

    def open_folder(self) -> None:
        folder = self.record.folder if self.record is not None and self.record.folder else self.folder
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def load_conditions(self, path: str | Path | None = None) -> bool:
        """Ambient conditions of the test (workbook of the TPH probe): the uncertainty is completed with them."""
        if self.record is None or self.running:
            return False
        if not load_conditions(self, self.library, self.record, path):
            return False
        self.show_record(self.record)
        self._append_log("info", "Condiciones ambientales cargadas" + (": incertidumbre recalculada" if self.record.uncertainty else ""))
        self.record_changed.emit(str(self.record.folder))
        return True

    def save_package(self, path: str | Path | None = None) -> Path | None:
        """All the information of the test in a .zip."""
        if self.record is None or self.running:
            return None
        return save_package(self, self.record, path)

    def make_certificate(self, path: str | Path | None = None) -> Path | None:
        """The calibration certificate of the test (.docx): a cable or a directional coupler."""
        if self.record is None or self.running:
            return None
        before = (dict(self.record.conditions), list(self.record.files), dict(self.record.results.get("certificado") or {}))
        saved = make_certificate(self, self.library, self.record, path)
        if (dict(self.record.conditions), list(self.record.files), dict(self.record.results.get("certificado") or {})) != before:  # certificate or conditions
            self.show_record(self.record)
            self.record_changed.emit(str(self.record.folder))
        return saved

    def edit_limitations(self) -> bool:
        """The limitations of use of the calibrated equipment; the test is evaluated again with them."""
        if self.record is None or self.running:
            return False
        if not edit_limitations(self, self.library, self.record):
            return False
        self.show_record(self.record)
        self._append_log("info", f"Limitaciones de uso aplicadas: {len(self.record.limitations)}")
        self.record_changed.emit(str(self.record.folder))
        return True

    def reload_record(self) -> None:
        """Read the record again (it was changed elsewhere)."""
        if self.record is None or self.record.folder is None or self.running:
            return
        try:
            self.show_record(self.library.load_test(self.record.folder))
        except LibraryError:
            return

    # ── worker signals ─────────────────────────────────────────────────────
    def _step(self, key: str, status: str, detail: str) -> None:
        item = self.step_items.get(key)
        if item is None:
            return
        item.setIcon(style.status_icon(status))
        text = STEPS[key] + (f"\n{detail}" if detail and status != "en_curso" else "")
        item.setText(text)
        item.setToolTip(detail)
        index = self.flow.index(key)
        done = index + (0.5 if status == "en_curso" else 1)
        self.progress.setValue(int(1000 * done / len(self.flow)))
        if status == "en_curso":
            self.progress_label.setText(STEPS[key])
            self.steps.setCurrentItem(item)

    def _append_log(self, level: str, message: str) -> None:
        color = LOG_COLORS.get(level, "#22303f")
        self.log_view.appendHtml(f"<span style='color:#8a94a3'>{datetime.now():%H:%M:%S}</span> <span style='color:{color}'>{html.escape(message)}</span>")

    def _data(self, name: str, frequencies, s) -> None:
        log_x = self.plan is not None and self.plan.frequency_plan is not None and self.plan.frequency_plan.mode == "logaritmico"
        verification = name.startswith("Verificación")
        plot = self.plots.s_parameters if verification else self.plot  # a coupler shows its verification as S-parameters
        plot.set_data(name, frequencies, s, log_x=log_x)
        self.plots.setCurrentWidget(plot)
        if not verification:
            self.tabs.setCurrentWidget(self.plots)

    def _uncertainty(self, name: str, traces) -> None:
        self.plot.set_uncertainty(name, traces, self.procedure.uncertainty.coverage_factor if self.procedure else 2.0)

    def _progress(self, fraction: float, text: str) -> None:
        self.progress_label.setText(text)

    def _finished(self, result: RunResult) -> None:
        self._release_collector()
        self.running = False
        self.result = result
        record = result.record
        self.show_record(record)
        self._show_diagram()  # the setup as defined, after showing the connection of each measurement
        if result.data and result.frequencies is not None:
            self.plot.clear()
            log_x = is_logarithmic(record)
            for data_name, s in result.data.items():
                self.plot.set_data(data_name, result.frequencies, s, log_x=log_x)
            for data_name, traces in result.uncertainty.items():
                self.plot.set_uncertainty(data_name, traces, record_coverage_factor(record))
            show_specifications(self.plot, record)
            show_display_settings(self.plot, record)
            if result.antenna is not None and hasattr(self.plot, "set_antenna"):
                self.plot.set_antenna(result.antenna, log_x)
            if result.lisn is not None and hasattr(self.plot, "set_lisn"):  # a LISN (0.24)
                self.plot.set_lisn(result.lisn, log_x)
        if record.spec_results:
            self.tabs.setCurrentWidget(self.spec_table if record.verdict == "FALLA" else self.plots)
        self.finished.emit(str(record.folder))

    def _show_antenna(self, record: TestRecord) -> None:
        """An antenna (0.23): its factor and its gain, again from the files of the test."""
        if not record.is_antenna or not record.antenna or not hasattr(self.plot, "set_antenna"):
            return
        from calelektra.procedures.antenna import antenna_results_from_record

        try:
            self.plot.set_antenna(antenna_results_from_record(self.library, record), is_logarithmic(record))
        except (ValueError, OSError, KeyError) as exc:
            self.log_view.appendPlainText(f"No se puede mostrar el factor de antena: {exc}")

    def _show_lisn(self, record: TestRecord) -> None:
        """A LISN (0.24): the impedance, the division factor and the isolation of each line, again from its files."""
        if not record.is_lisn or not record.lisn or not hasattr(self.plot, "set_lisn"):
            return
        from calelektra.procedures.lisn import lisn_results_from_record

        try:
            self.plot.set_lisn(lisn_results_from_record(self.library, record), is_logarithmic(record))
        except (ValueError, OSError, KeyError) as exc:
            self.log_view.appendPlainText(f"No se pueden mostrar los resultados de la LISN: {exc}")

    def _fill_specs(self, record: TestRecord) -> None:
        """One row per specification and parameter: result, worst margin and where."""
        self.spec_table.setRowCount(0)
        several = any(entry.get("medida") for entry in record.spec_results)
        self.spec_table.setColumnHidden(1, not several)
        for entry in record.spec_results:
            unit = entry.get("unidad", "dB")
            parameters = entry.get("parametros") or [{"parametro": "—", "resultado": entry.get("resultado"), "margen_minimo": entry.get("margen_minimo")}]
            for parameter in parameters:
                result = parameter.get("resultado") or ""
                margin = parameter.get("margen_minimo")
                evaluated, failed = parameter.get("evaluados"), parameter.get("fallos")
                outside = parameter.get("fuera_de_rango")
                limited = parameter.get("limitados")
                notes = [f"{outside} sin especificación"] if outside else []
                notes += [f"{limited} con limitación de uso"] if limited else []
                points = ("—" if evaluated is None else f"{failed} de {evaluated}") + (f" ({', '.join(notes)})" if notes else "")
                values = [
                    str(entry.get("nombre", "")),
                    str(entry.get("medida", "")),
                    str(parameter.get("parametro", "")),
                    str(entry.get("criterio", "")),
                    VERDICTS.get(result, result or "—"),
                    "—" if margin is None else f"{margin:+.3f} {unit}",
                    str(parameter.get("frecuencia") or "—"),
                    points,
                ]
                row = self.spec_table.rowCount()
                self.spec_table.insertRow(row)
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    if column in (4, 5):
                        item.setForeground(style.VERDICT_COLORS.get(result, style.NEUTRAL))
                    if column == 4:
                        name = {"PASA": "ok", "PASA_CON_LIMITACIONES": "ok", "FALLA": "error", "LIMITADO": "pendiente"}.get(result, "aviso")
                        item.setIcon(icon(name, style.VERDICT_COLORS.get(result, style.WARNING).name()))
                    item.setToolTip("\n".join(entry.get("detalle", [])))
                    self.spec_table.setItem(row, column, item)
        if not record.spec_results:
            self.spec_table.insertRow(0)
            text = "El modelo del EUT no tiene especificaciones S: sin veredicto" if record.verdict == "SIN_ESPECIFICACIONES" else "Sin evaluación"
            self.spec_table.setItem(0, 0, QTableWidgetItem(text))
        self.spec_table.resizeColumnsToContents()
        verdict = record.verdict
        self.tabs.setTabText(
            self.tabs.indexOf(self.spec_table), "Pasa / falla" + (f" — {VERDICTS[verdict].upper()}" if verdict and verdict != "SIN_ESPECIFICACIONES" else "")
        )

    def _show_tables(self, algorithm: str, record: TestRecord | None = None) -> None:
        """Tab «Tabla»: the tables of the certificate, in the tests of cables, attenuators and JIG (Fwd and Rev), of
        couplers and of current probes."""
        self.tabs.setTabVisible(self.tabs.indexOf(self.report_tables), algorithm in TABLE_ALGORITHMS)
        if record is None:
            self.report_tables.clear("Las tablas del certificado aparecen al terminar la medida")
        elif algorithm in TABLE_ALGORITHMS:
            self.report_tables.show_record(self.library, record)

    def _fill_results(self, record: TestRecord) -> None:
        rows: list[tuple[str, str]] = [("Ensayo", f"{record.title} [{record.id}]"), ("Estado", record.status_name)]
        if record.verdict:
            rows.append(("Veredicto", VERDICTS.get(record.verdict, record.verdict)))
        if record.message:
            rows.append(("Mensaje", record.message))
        sweep = record.sweep
        if sweep:
            rows.append(("Barrido", f"{sweep.get('modo', '')} {sweep.get('inicio')} – {sweep.get('fin')}, {sweep.get('puntos')} puntos, IFBW {sweep.get('ifbw')}"))
        rows += setup_rows(record)
        calibration = record.calibration
        if calibration:
            text = method_name(calibration.get("metodo")) + (f" · kit {calibration['kit']}" if calibration.get("kit") else "")
            if calibration.get("through"):
                text += f" · through {calibration['through']}"
            if calibration.get("origen"):
                text += f" ({calibration['origen']})"
            rows.append(("Calibración", text))
        rows += describe_import(record)
        for check in record.verification.get("comprobaciones", []):
            state = "correcto" if check["correcto"] else "FUERA DE TOLERANCIA"
            rows.append((f"Verificación: {check['comprobacion']}", f"{check['valor_db']:g} dB (límite {check['limite_db']:g} dB) — {state}"))

        def flatten(prefix: str, value) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    flatten(f"{prefix} · {key}" if prefix else str(key), item)
            else:
                rows.append((prefix.replace("_", " "), str(value)))

        flatten("", record.results)
        rows += uncertainty_rows(record)
        if record.files:
            rows.append(("Ficheros", ", ".join(record.files)))
        if record.folder is not None:
            rows.append(("Carpeta", str(record.folder)))
        self.results.setRowCount(0)
        for row_name, value in rows:
            row = self.results.rowCount()
            self.results.insertRow(row)
            self.results.setItem(row, 0, QTableWidgetItem(row_name))
            self.results.setItem(row, 1, QTableWidgetItem(value))
        self.results.resizeColumnToContents(0)

    def can_close(self) -> bool:
        if not self.running:
            return True
        answer = QMessageBox.question(self, "Ensayo en curso", "El ensayo está en curso. ¿Detenerlo y cerrar?")
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self.stop()
        self.wait(10_000)
        return True
