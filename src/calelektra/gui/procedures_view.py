"""Test templates (the «test templates» of ELEKTRA): list and editor.

A test template calls a hardware setup (bench and frequency points, shown as
a diagram with the EUT in place) and defines the EUT to calibrate, whose
model gives the S-parameter specifications for pass / fail. It also sets the
source power, the IFBW and averaging of all the traces, the display smoothing
(of all traces or per trace), calibration, verification and export. Launching
it in a folder creates a test, the record of that measurement.
"""

from __future__ import annotations

import html
import re
from types import SimpleNamespace
from typing import Any

import yaml
from pydantic import ValidationError
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.fields import FieldError
from calelektra.catalog.library import Library, LibraryError, validation_message
from calelektra.core.frequency import FrequencyRange
from calelektra.core.networks import SMOOTHING_PCT
from calelektra.core.units import UnitError, format_frequency, parse_frequency
from calelektra.gui import style
from calelektra.gui.antenna_settings import AntennaSettingsCard
from calelektra.gui.lisn_settings import LisnSettingsCard
from calelektra.gui.cable_widgets import CableTolerancesEditor
from calelektra.gui.frequency_input import install_frequency_completion
from calelektra.gui.icons import icon
from calelektra.gui.setup_diagram import SetupDiagramView
from calelektra.gui.template_widgets import SpecEditor, TraceEditor
from calelektra.gui.test_common import equipment_text, plan_html, setup_state
from calelektra.procedures.cable_results import DEFAULT_REPORT_POINTS
from calelektra.procedures.cable_specs import (
    CABLE_FIELDS,
    DELAY_FIELDS,
    bands_text,
    cable_delay,
    cable_specification,
)
from calelektra.procedures.attenuator import (
    ATTENUATOR_CATEGORY,
    DELAY_KEY,
    TOLERANCES as ATTENUATOR_TOLERANCES,
    AttenuatorSpecification,
    attenuator_tolerances,
    delay_characterized,
)
from calelektra.procedures.coupler import COUPLER_FIELDS, TOLERANCES as COUPLER_TOLERANCES, TOLERANCES_KEY, CouplerSpecification, coupler_tolerances
from calelektra.procedures.engine import (
    attenuator_values,
    compatible_setups,
    coupler_values,
    eut_choices,
    jig_values,
    prepare_run,
    probe_specification,
    suitable_setups,
)
from calelektra.procedures.jig import JIG_CATEGORY, jig_tolerances
from calelektra.procedures.probe import REV_KEY as PROBE_REV_KEY
from calelektra.procedures.probe import TOLERANCE_KEY as PROBE_TOLERANCE_KEY, probe_criteria
from calelektra.procedures.importing import IMPORT_ALGORITHMS
from calelektra.procedures.model import (
    ALGORITHMS,
    CALIBRATION_METHODS,
    COUPLER_PORTS,
    DEFAULT_COUPLER_PAIRS,
    DEFAULT_REPORT_TEMPLATE,
    REPORT_TEMPLATES,
    PLANES_NEEDED,
    TRACES,
    ProcedureTemplate,
)
from calelektra.setups.analysis import analyze_setup
from calelektra.setups.paths import default_dut_ports

ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*$")
COUPLER_TOLERANCE_ROWS = {  # the additional tolerances of a template of couplers: label, unit, maximum
    "perdida_insercion_db": ("Pérdida de inserción", "dB", 10.0),
    "acoplamiento_db": ("Acoplamiento", "dB", 10.0),
    "directividad_db": ("Directividad", "dB", 20.0),
    "vswr_pct": ("VSWR", "%", 100.0),
}
ATTENUATOR_TOLERANCE_ROWS = {  # the additional tolerances of a template of attenuators (0.19): label, unit, maximum
    "atenuacion_db": ("Atenuación", "dB", 10.0),
    "vswr_pct": ("VSWR", "%", 100.0),
}
JIG_TOLERANCE_ROWS = {  # the additional tolerances of a template of the calibration of a JIG (0.21)
    "perdida_insercion_db": ("Pérdida de inserción", "dB", 10.0),
    "vswr_pct": ("VSWR", "%", 100.0),
}


class ProcedureEditor(QWidget):
    changed = Signal()
    edit_model = Signal(str)  # model of the EUT: edit its specifications
    open_setup = Signal(str)  # hardware setup: open it (double click on its diagram)

    def __init__(self, library: Library, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.original: ProcedureTemplate | None = None
        self._loading = False
        self.plan = None
        self._check_timer = QTimer(self)
        self._check_timer.setSingleShot(True)
        self._check_timer.setInterval(120)
        self._check_timer.timeout.connect(self.refresh_check)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)

        general = style.Card("General", icon_name="procedimientos")
        form = QFormLayout()
        general.body.addLayout(form)
        self.id_edit = QLineEdit()
        self.name = QLineEdit()
        self.version = QLineEdit()
        self.status = QLineEdit()
        self.description = QPlainTextEdit()
        self.description.setMaximumHeight(64)
        self.algorithm = QComboBox()
        for key, text in ALGORITHMS.items():
            self.algorithm.addItem(text, key)
        form.addRow("Identificador *", self.id_edit)
        form.addRow("Nombre *", self.name)
        form.addRow("Versión", self.version)
        form.addRow("Estado", self.status)
        form.addRow("Descripción", self.description)
        form.addRow("Algoritmo", self.algorithm)
        self.group = QComboBox()
        self.group.setToolTip("Grupo del catálogo de los EUT de la plantilla: una familia de cable, una norma de LISN…")
        form.addRow("Grupo de EUT *", self.group)
        self.range_start = QLineEdit()
        self.range_stop = QLineEdit()
        for edit, text in ((self.range_start, "desde"), (self.range_stop, "hasta")):
            edit.setPlaceholderText(f"{text}: las del setup")
            edit.setToolTip("Rango de ensayo: las frecuencias del hardware setup se reducen a él (nunca se amplían). Vacío: las del setup")
        install_frequency_completion(self.range_start, self.range_stop)
        range_row = QHBoxLayout()
        range_row.addWidget(self.range_start, 1)
        range_row.addWidget(QLabel("–"))
        range_row.addWidget(self.range_stop, 1)
        form.addRow("Rango de ensayo", range_row)

        setup_card = style.Card("Hardware setup preferido", icon_name="setups")
        self.setup = QComboBox()
        self.setup.setToolTip("El setup que se propone al lanzar; se puede elegir cualquiera de los compatibles con el grupo")
        self.compatible_info = QLabel()
        self.compatible_info.setWordWrap(True)
        self.compatible_info.setTextFormat(Qt.TextFormat.RichText)
        self.setup_info = QLabel()
        self.setup_info.setObjectName("pageSubtitle")
        self.setup_info.setWordWrap(True)
        self.diagram = SetupDiagramView()
        self.diagram.setMinimumHeight(230)
        self.diagram.setToolTip("Doble clic: abrir el hardware setup en su propia pestaña")
        self.diagram.double_clicked.connect(self._open_setup)
        setup_card.body.addWidget(self.setup)
        setup_card.body.addWidget(self.compatible_info)
        setup_card.body.addWidget(self.setup_info)
        setup_card.body.addWidget(self.diagram, 1)

        eut_card = style.Card("EUT por defecto (para probar la plantilla)", icon_name="cable")
        self.eut_label = QLabel("EUT")
        self.eut = QComboBox()
        self.eut_info = QLabel()
        self.eut_info.setObjectName("pageSubtitle")
        self.eut_info.setWordWrap(True)
        eut_form = QFormLayout()
        eut_form.addRow(self.eut_label, self.eut)
        self.eut_ports: list[QComboBox] = []
        self.ports_row = QWidget()
        ports_layout = QHBoxLayout(self.ports_row)
        ports_layout.setContentsMargins(0, 0, 0, 0)
        for index in range(2):
            combo = QComboBox()
            combo.setToolTip(f"Puerto del EUT en el plano PR{index + 1} (final del camino de P{index + 1})")
            combo.currentIndexChanged.connect(self._edited)
            self.eut_ports.append(combo)
            ports_layout.addWidget(QLabel(f"PR{index + 1}:"))
            ports_layout.addWidget(combo, 1)
        eut_form.addRow("Puertos del EUT", self.ports_row)
        self.antenna_port = QLabel()  # an antenna (0.23.2): one port, on PR2 in the measurements of the AUC
        self.antenna_port.setWordWrap(True)
        eut_form.addRow("Puerto de la antena", self.antenna_port)
        self.pairs = QListWidget()
        self.pairs.setMaximumHeight(118)
        self.pairs.setToolTip("Pares de puertos del acoplador que se miden: el primero en PR1, el segundo en PR2; los otros dos en las cargas de 50 Ω del kit")
        for first_index, first in enumerate(COUPLER_PORTS):
            for second in COUPLER_PORTS[first_index + 1 :]:
                item = QListWidgetItem(f"{first} (PR1) – {second} (PR2)")
                item.setData(Qt.ItemDataRole.UserRole, (first, second))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if (first, second) in DEFAULT_COUPLER_PAIRS else Qt.CheckState.Unchecked)
                self.pairs.addItem(item)
        self.pairs.itemChanged.connect(lambda _item: self._edited())
        self.pairs_label = QLabel("Pares de puertos")
        eut_form.addRow(self.pairs_label, self.pairs)
        self.eut_form = eut_form
        eut_card.body.addLayout(eut_form)
        eut_card.body.addWidget(self.eut_info)
        specs_title = QLabel("Especificaciones S del modelo del EUT (pasa / falla)")
        specs_title.setObjectName("cardTitle")
        self.specs_title = specs_title
        self.antenna_spec_info = QLabel()  # an antenna (0.23.2): its specification of the factor, not S2P files
        self.antenna_spec_info.setWordWrap(True)
        self.antenna_spec_info.setTextFormat(Qt.TextFormat.RichText)
        self.specs = SpecEditor(resolver=lambda reference: self._eut_spec_path(reference), read_only=True)
        self.specs.setMinimumHeight(120)
        self.edit_specs = QPushButton(icon("editar", style.PRIMARY.name()), "Editar las especificaciones del modelo…")
        self.edit_specs.clicked.connect(self._edit_model)
        eut_card.body.addWidget(specs_title)
        eut_card.body.addWidget(self.antenna_spec_info)
        eut_card.body.addWidget(self.specs)
        eut_card.body.addWidget(self.edit_specs, 0, Qt.AlignmentFlag.AlignLeft)
        # cable by formula: K1, K2 and the VSWR of the connectors come from the model; the tolerances from the template
        self.cable_box = style.Card("Criterios de aceptación del cable coaxial", icon_name="veredicto")
        cable_layout = self.cable_box.body
        self.cable_info = QLabel()
        self.cable_info.setObjectName("pageSubtitle")
        self.cable_info.setWordWrap(True)
        self.cable_tolerances = CableTolerancesEditor()
        self.il_tolerance, self.vswr_tolerance, self.vswr_on = (
            self.cable_tolerances.il_tolerance, self.cable_tolerances.vswr_tolerance, self.cable_tolerances.vswr_on,
        )
        self.cable_tolerances.changed.connect(self._edited)
        cable_note = QLabel("Sobre la especificación del grupo y el modelo del EUT. Un EUT con tolerancias propias las sustituye.")
        cable_note.setObjectName("pageSubtitle")
        cable_note.setWordWrap(True)
        cable_layout.addWidget(cable_note)
        cable_layout.addWidget(self.cable_info)
        cable_layout.addWidget(self.cable_tolerances)

        self.coupler_card = style.Card("Criterios de aceptación del acoplador", icon_name="veredicto")
        coupler_note = QLabel(
            "La especificación es la del fabricante (modelo del EUT o su grupo), o las tolerancias propias del equipo. "
            "La plantilla solo añade tolerancias sobre sus valores extremos, en todas las frecuencias: el acoplamiento "
            "mínimo y máximo (o nominal ± tolerancia), la pérdida de inserción máxima, la directividad mínima y el VSWR "
            "máximo. El aislamiento suma las del acoplamiento y la directividad."
        )
        coupler_note.setObjectName("pageSubtitle")
        coupler_note.setWordWrap(True)
        coupler_form = QFormLayout()
        self.coupler_tolerances: dict[str, QDoubleSpinBox] = {}
        for key, (label, unit, maximum) in COUPLER_TOLERANCE_ROWS.items():
            box = QDoubleSpinBox()
            box.setRange(0.0, maximum)
            box.setDecimals(2)
            box.setSuffix(f" {unit}")
            box.setSpecialValueText("ninguna")
            box.setToolTip(f"Tolerancia adicional sobre {COUPLER_TOLERANCES[key][0]} (valores extremos de la especificación)")
            box.valueChanged.connect(self._edited)
            coupler_form.addRow(label, box)
            self.coupler_tolerances[key] = box
        self._coupler_other: dict[str, Any] = {}  # what the card does not edit: the values that templates gave before 0.18
        self.coupler_info = QLabel()
        self.coupler_info.setWordWrap(True)
        self.coupler_info.setObjectName("pageSubtitle")
        self.coupler_card.body.addWidget(coupler_note)
        self.coupler_card.body.addLayout(coupler_form)
        self.coupler_card.body.addWidget(self.coupler_info)

        # an attenuator (0.19): its specification by bands (model of the EUT), the tolerances of the template on its extremes
        self.attenuator_card = style.Card("Criterios de aceptación del atenuador", icon_name="veredicto")
        attenuator_note = QLabel(
            "La especificación es la del fabricante (modelo del EUT), por bandas de frecuencia, o las tolerancias propias "
            "del equipo: la atenuación nominal con sus tolerancias, más la planitud de cada banda, y el VSWR máximo. La "
            "plantilla solo añade tolerancias sobre sus valores extremos, en todas las frecuencias."
        )
        attenuator_note.setObjectName("pageSubtitle")
        attenuator_note.setWordWrap(True)
        attenuator_form = QFormLayout()
        self.attenuator_tolerances: dict[str, QDoubleSpinBox] = {}
        for key, (label, unit, maximum) in ATTENUATOR_TOLERANCE_ROWS.items():
            box = QDoubleSpinBox()
            box.setRange(0.0, maximum)
            box.setDecimals(2)
            box.setSuffix(f" {unit}")
            box.setSpecialValueText("ninguna")
            box.setToolTip(f"Tolerancia adicional sobre {ATTENUATOR_TOLERANCES[key][0]} (valores extremos de la especificación)")
            box.valueChanged.connect(self._edited)
            attenuator_form.addRow(label, box)
            self.attenuator_tolerances[key] = box
        self.attenuator_delay = QCheckBox("Caracterización del desfase de grupo (opcional, sin criterio de aceptación)")
        self.attenuator_delay.setToolTip(
            "El certificado añade la tabla y la figura del desfase de grupo; los requisitos de calibración no lo nombran"
        )
        self.attenuator_delay.toggled.connect(lambda _on: self._edited())
        attenuator_form.addRow(self.attenuator_delay)
        self.attenuator_info = QLabel()
        self.attenuator_info.setWordWrap(True)
        self.attenuator_info.setObjectName("pageSubtitle")
        self.attenuator_card.body.addWidget(attenuator_note)
        self.attenuator_card.body.addLayout(attenuator_form)
        self.attenuator_card.body.addWidget(self.attenuator_info)
        self.attenuator_card.setVisible(False)  # shown with a group of attenuators (``_show_attenuator_criteria``)

        # a current probe (0.21): the nominal curve of its datasheet ± the tolerance of the template (the factor is V/I, 0.22)
        self.probe_card = style.Card("Criterios de aceptación de la sonda", icon_name="veredicto")
        probe_note = QLabel(
            "La curva nominal es la de la hoja de la sonda (modelo del EUT): la relación V/I sobre su carga (k = 2 sobre alta "
            "impedancia, k = 1 sobre 50 Ω), un valor fijo o una fórmula de f, IL = 20·log10((V/I)/(k·50)). La sonda cumple si su "
            "pérdida de inserción está dentro de la curva nominal ± la tolerancia (la propia de la sonda, si la tiene)."
        )
        probe_note.setObjectName("pageSubtitle")
        probe_note.setWordWrap(True)
        probe_form = QFormLayout()
        self.probe_tolerance = QDoubleSpinBox()
        self.probe_tolerance.setRange(0.0, 20.0)
        self.probe_tolerance.setDecimals(2)
        self.probe_tolerance.setSuffix(" dB")
        self.probe_tolerance.setSpecialValueText("sin tolerancia")
        self.probe_tolerance.setToolTip("± dB con respecto a la pérdida de inserción nominal (p. ej. 2,5 dB)")
        self.probe_tolerance.valueChanged.connect(self._edited)
        probe_form.addRow("Tolerancia (±)", self.probe_tolerance)
        self.probe_rev = QCheckBox("También el sentido Rev (S12)")
        self.probe_rev.setToolTip("Sin él, el certificado da solo Fwd (S21), como los de las sondas Pearson del laboratorio")
        self.probe_rev.toggled.connect(lambda _on: self._edited())
        probe_form.addRow(self.probe_rev)
        self.probe_info = QLabel()
        self.probe_info.setWordWrap(True)
        self.probe_info.setObjectName("pageSubtitle")
        self.probe_card.body.addWidget(probe_note)
        self.probe_card.body.addLayout(probe_form)
        self.probe_card.body.addWidget(self.probe_info)
        self.probe_card.setVisible(False)  # shown with the algorithm of the current probes (``_show_probe_criteria``)

        # a JIG (0.21): its specification by bands (model of the EUT), the tolerances of the template on its extremes
        self.jig_card = style.Card("Criterios de aceptación del JIG", icon_name="veredicto")
        jig_note = QLabel(
            "La especificación es la del fabricante (modelo del EUT) o la propia del JIG: VSWR máximo de sus puertos y "
            "pérdida de inserción máxima de su thru, por bandas. La plantilla solo añade tolerancias sobre ellos."
        )
        jig_note.setObjectName("pageSubtitle")
        jig_note.setWordWrap(True)
        jig_form = QFormLayout()
        self.jig_tolerances: dict[str, QDoubleSpinBox] = {}
        for key, (label, unit, maximum) in JIG_TOLERANCE_ROWS.items():
            box = QDoubleSpinBox()
            box.setRange(0.0, maximum)
            box.setDecimals(2)
            box.setSuffix(f" {unit}")
            box.setSpecialValueText("ninguna")
            box.valueChanged.connect(self._edited)
            jig_form.addRow(label, box)
            self.jig_tolerances[key] = box
        self.jig_info = QLabel()
        self.jig_info.setWordWrap(True)
        self.jig_info.setObjectName("pageSubtitle")
        self.jig_card.body.addWidget(jig_note)
        self.jig_card.body.addLayout(jig_form)
        self.jig_card.body.addWidget(self.jig_info)
        self.jig_card.setVisible(False)  # shown with a group of JIG (``_show_jig_criteria``)

        # an antenna (0.23): standard, method, geometry, meters and budget of the uncertainty
        self.antenna_card = AntennaSettingsCard()
        self.antenna_card.changed.connect(self._edited)
        self.antenna_card.setVisible(False)  # shown with the algorithm of the antennas (``_algorithm_changed``)

        # a LISN (0.24): its lines, the mains terminal, the division factor, the isolation and the tolerances
        self.lisn_card = LisnSettingsCard()
        self.lisn_card.changed.connect(self._edited)
        self.lisn_card.changed.connect(self._show_lisn_info)
        self.lisn_card.setVisible(False)  # shown with the algorithm of the LISN (``_algorithm_changed``)

        measurement = style.Card("Medida: potencia y trazas", icon_name="ajustes")
        self.power = QDoubleSpinBox()
        self.power.setRange(-100, 30)
        self.power.setDecimals(1)
        self.power.setSuffix(" dBm")
        self.traces = TraceEditor()  # IFBW, averaging and smoothing
        self.traces.form.insertRow(0, "Potencia de la fuente", self.power)
        measurement.body.addWidget(self.traces)

        calibration = style.Card("Calibración", icon_name="vna")
        cal_form = QFormLayout()
        calibration.body.addLayout(cal_form)
        self.method = QComboBox()
        for key, text in CALIBRATION_METHODS.items():
            self.method.addItem(text.split(" (")[0], key)
            self.method.setItemData(self.method.count() - 1, text, Qt.ItemDataRole.ToolTipRole)
        self.save_on_vna = QCheckBox("Guardar la calibración en el VNA")
        self.vna_name = QLineEdit()
        cal_form.addRow("Método", self.method)
        cal_form.addRow(self.save_on_vna)
        cal_form.addRow("Nombre en el VNA", self.vna_name)

        verification = style.Card("Verificación de la calibración", icon_name="ok")
        ver_form = QFormLayout()
        verification.body.addLayout(ver_form)
        self.verify = QCheckBox("Verificar tras calibrar")
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setRange(0.001, 10)
        self.tolerance.setDecimals(3)
        self.tolerance.setSuffix(" dB")
        self.s11_max = QDoubleSpinBox()
        self.s11_max.setRange(-120, 0)
        self.s11_max.setSuffix(" dB")
        ver_form.addRow(self.verify)
        ver_form.addRow("Tolerancia |S21| / reciprocidad", self.tolerance)
        ver_form.addRow("|Γ| máximo de la carga", self.s11_max)

        uncertainty = style.Card("Incertidumbre", icon_name="info")
        unc_form = QFormLayout()
        uncertainty.body.addLayout(unc_form)
        self.uncertainty = QCheckBox("Calcular la incertidumbre de cada traza")
        self.uncertainty.setToolTip("Con el fichero de incertidumbres del VNA del hardware setup; las gráficas la muestran sombreada")
        self.coverage = QDoubleSpinBox()
        self.coverage.setRange(1.0, 3.0)
        self.coverage.setDecimals(2)
        self.coverage.setSingleStep(0.1)
        self.trace_noise = QCheckBox("Ruido de traza (si la IFBW es ≥ la del dato)")
        self.temperature_stability = QCheckBox("Estabilidad con la temperatura (fuera del rango de referencia)")
        self.temperature_stability.setToolTip(
            "Con la temperatura del ensayo, de las condiciones ambientales (fichero .xlsx de la sonda TPH). Hasta que se "
            "cargan, la incertidumbre queda pendiente: se calcula sin esta componente."
        )
        unc_form.addRow(self.uncertainty)
        unc_form.addRow("Factor de cobertura k", self.coverage)
        unc_form.addRow(self.trace_noise)
        unc_form.addRow(self.temperature_stability)

        export = style.Card("Exportación", icon_name="exportar")
        exp_form = QFormLayout()
        export.body.addLayout(exp_form)
        self.data_format = QComboBox()
        for key, text in (("RI", "RI — real / imaginario"), ("MA", "MA — magnitud / ángulo"), ("DB", "DB — dB / ángulo")):
            self.data_format.addItem(text, key)
        self.unit = QComboBox()
        self.unit.addItems(["HZ", "KHZ", "MHZ", "GHZ"])
        self.filename = QLineEdit()
        self.filename.setToolTip("Variables: {dut}, {fecha}, {setup}, {procedimiento}, {ensayo}")
        self.csv = QCheckBox("Exportar también CSV (Excel)")
        exp_form.addRow("Formato Touchstone", self.data_format)
        exp_form.addRow("Unidad de frecuencia", self.unit)
        exp_form.addRow("Nombre de fichero", self.filename)
        exp_form.addRow(self.csv)

        # calibration certificate of a cable or a coupler (procedures/report.py): what the test record does not say
        report = style.Card("Certificado de calibración", icon_name="certificado")
        report_form = QFormLayout()
        report.body.addLayout(report_form)
        self.report_procedure = QLineEdit()
        self.report_procedure.setPlaceholderText("Procedimiento de calibración del laboratorio")
        self.report_interval = QLineEdit()
        self.report_interval.setPlaceholderText("p. ej. Anual, Bienal")
        self.report_rows = QLineEdit()
        self.report_rows.setPlaceholderText(f"{DEFAULT_REPORT_POINTS}  o una lista: 10 MHz; 1 GHz; 2 GHz")
        install_frequency_completion(self.report_rows, separator=";")
        self.report_rows.setToolTip(
            "Filas de las tablas Fwd y Rev: n frecuencias igualmente espaciadas en el barrido (redondeadas a dos cifras "
            "significativas, salvo la primera y la última) o una lista; cada fila lleva los valores del punto medido más cercano"
        )
        # always as the laboratory: not a setting
        self.report_smoothing = QLabel(f"VSWR y retardo de grupo: media móvil del {SMOOTHING_PCT:g} % de los puntos")
        self.report_smoothing.setWordWrap(True)
        self.report_smoothing.setToolTip(
            "Como en los certificados del laboratorio, en las tablas, las gráficas del certificado y las del programa; "
            "el retardo, entre puntos consecutivos. La pérdida de inserción, las incertidumbres y el veredicto son los del punto."
        )
        self.report_sensor = QComboBox()
        self.report_sensor.setToolTip("Sonda de las condiciones ambientales: va en la tabla de equipos del certificado")
        self.report_template = QLineEdit()
        self.report_template.setPlaceholderText(DEFAULT_REPORT_TEMPLATE)
        self.report_template.setToolTip("Plantilla de Word con etiquetas, relativa a la biblioteca")
        report_form.addRow("Procedimiento", self.report_procedure)
        report_form.addRow("Intervalo de calibración", self.report_interval)
        report_form.addRow("Frecuencias de las tablas", self.report_rows)
        report_form.addRow("Suavizado", self.report_smoothing)
        report_form.addRow("Sonda ambiental", self.report_sensor)
        report_form.addRow("Plantilla de Word", self.report_template)
        self.report_card = report

        check = style.Card("Comprobación de la plantilla", icon_name="ok")
        self.check_summary = QLabel()
        self.check_summary.setWordWrap(True)
        self.check_summary.setTextFormat(Qt.TextFormat.RichText)
        self.check_issues = QListWidget()
        self.check_issues.setWordWrap(True)
        self.check_issues.setMinimumHeight(60)
        self.check_issues.setMaximumHeight(150)
        check.body.addWidget(self.check_summary)
        check.body.addWidget(self.check_issues)

        options = style.Card("Opciones del algoritmo (YAML)", icon_name="ajustes")
        self.options = QPlainTextEdit()
        self.options.setPlaceholderText("clave: valor (opciones adicionales del algoritmo; normalmente vacío)")
        self.options.setMaximumHeight(100)
        options.body.addWidget(self.options)

        left_column, right_column = QVBoxLayout(), QVBoxLayout()
        # the acceptance criteria under the EUT, in the left column (0.19: the right one was much longer)
        left_cards = (
            general, setup_card, eut_card, self.cable_box, self.coupler_card, self.attenuator_card, self.probe_card, self.jig_card, self.antenna_card,
            self.lisn_card,
        )
        self.left_cards = left_cards
        right_cards = (check, measurement, calibration, verification, uncertainty, export, report)
        for column, cards in ((left_column, left_cards), (right_column, right_cards)):
            column.setSpacing(12)
            for card in cards:
                column.addWidget(card)
            column.addStretch(1)
        grid.addLayout(left_column, 0, 0)
        grid.addLayout(right_column, 0, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.addWidget(options, 1, 0, 1, 2)
        layout.addLayout(grid)
        layout.addStretch(1)
        for combo in (self.algorithm, self.group, self.setup, self.eut, self.method, self.data_format, self.unit):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(18)

        for widget in (
            self.id_edit, self.name, self.version, self.status, self.vna_name, self.filename,
            self.report_procedure, self.report_interval, self.report_rows, self.report_template,
            self.range_start, self.range_stop,
        ):  # fmt: skip
            widget.textEdited.connect(self._edited)
        self.report_sensor.currentIndexChanged.connect(self._edited)
        for widget in (self.description, self.options):
            widget.textChanged.connect(self._edited)
        for widget in (self.method, self.data_format, self.unit):
            widget.currentIndexChanged.connect(self._edited)
        for widget in (self.power, self.tolerance, self.s11_max, self.coverage):
            widget.valueChanged.connect(self._edited)
        for widget in (self.save_on_vna, self.verify, self.csv, self.uncertainty, self.trace_noise, self.temperature_stability):
            widget.toggled.connect(self._edited)
        for widget in (self.coverage, self.trace_noise, self.temperature_stability):
            self.uncertainty.toggled.connect(widget.setEnabled)
        self.traces.changed.connect(self._edited)
        self.algorithm.currentIndexChanged.connect(self._algorithm_changed)
        self.setup.currentIndexChanged.connect(self._setup_changed)
        self.eut.currentIndexChanged.connect(self._eut_changed)
        self.group.currentIndexChanged.connect(self._group_changed)

    # ── behaviour ──────────────────────────────────────────────────────────
    def _edited(self, *_args) -> None:
        if not self._loading:
            self.changed.emit()
            self._check_timer.start()

    def _current_setup(self):
        setup_id = self.setup.currentData()
        return self.library.setups.get(setup_id) if setup_id else None

    def _current_eut(self):
        return self.library.unit(self.eut.currentData())

    def _fill_groups(self) -> None:
        """The groups of the categories that the setups of the algorithm calibrate."""
        current = self.group.currentData()
        categories: set[str] = set()
        for setup in suitable_setups(self.library, self.algorithm.currentData()):
            role, _label, _candidates = eut_choices(self.library, setup)
            template = self.library.resolved_template(setup.template)
            if role and template is not None:
                categories.update(template.roles[role].categories)
        self.group.blockSignals(True)
        self.group.clear()
        self.group.addItem("— Elija el grupo —", None)
        for group in sorted(self.library.groups.values(), key=lambda g: (g.category, g.name)):
            if not categories or group.category in categories:
                self.group.addItem(icon("catalogo", style.INDIGO.name()), group.name, group.id)
        if current and self.group.findData(current) < 0:
            self.group.addItem(icon("error", style.ERROR.name()), f"{current} (no existe o no sirve para el algoritmo)", current)
        self.group.setCurrentIndex(max(self.group.findData(current), 0) if current else 0)
        self.group.blockSignals(False)

    def _group_changed(self, *_args) -> None:
        self._setup_changed()

    def is_attenuator(self) -> bool:
        """A template of attenuators (0.19): a 2-port test of a group of the category «atenuador»."""
        group = self.library.groups.get(self.group.currentData() or "")
        return self.algorithm.currentData() == "vna_2_puertos" and group is not None and group.category == ATTENUATOR_CATEGORY

    def is_jig(self) -> bool:
        """A template of the calibration of a JIG (0.21): a 2-port test of a group of the category «jig»."""
        group = self.library.groups.get(self.group.currentData() or "")
        return self.algorithm.currentData() == "vna_2_puertos" and group is not None and group.category == JIG_CATEGORY

    def is_probe(self) -> bool:
        """A template of current probes (0.21)."""
        return self.algorithm.currentData() == "vna_sonda_corriente"

    def _algorithm_changed(self, *_args) -> None:
        algorithm = self.algorithm.currentData()
        self.traces.set_algorithm(algorithm)
        self.report_card.setVisible(algorithm in REPORT_TEMPLATES)
        self.report_template.setPlaceholderText(REPORT_TEMPLATES.get(algorithm, DEFAULT_REPORT_TEMPLATE))
        self.coupler_card.setVisible(algorithm == "vna_acoplador")
        self.antenna_card.setVisible(algorithm == "vna_antena")
        self.lisn_card.setVisible(algorithm == "vna_lisn")
        self._fill_groups()
        current = self.setup.currentData()
        self.setup.blockSignals(True)
        self.setup.clear()
        self.setup.addItem("— Elija el hardware setup —", None)
        for setup in suitable_setups(self.library, algorithm):
            self.setup.addItem(icon("setups", style.PRIMARY.name()), f"{setup.name}  ·  {setup.required_range}", setup.id)
        self.setup.setCurrentIndex(max(self.setup.findData(current), 0) if current else 0)
        self.setup.blockSignals(False)
        self._setup_changed()

    def _setup_changed(self, *_args) -> None:
        setup = self._current_setup()
        _role, label, candidates = eut_choices(self.library, setup)
        group_id = self.group.currentData()
        if group_id:
            # those of the group, and those of no group (a directional coupler may have none since 0.18: a warning)
            candidates = [e for e in candidates if (group := self.library.group_of(e)) is None or group.id == group_id]
            candidates += [e for e in self.library.euts_of_group(group_id) if e not in candidates]
        self.eut_label.setText(label)
        current = self.eut.currentData()
        self.eut.blockSignals(True)
        self.eut.clear()
        self.eut.addItem("— Elija el EUT —", None)
        for equipment in candidates:
            self.eut.addItem(icon("cable", style.DUT.name()), equipment_text(self.library, equipment), equipment.id)
        self.eut.setCurrentIndex(max(self.eut.findData(current), 0) if current else 0)
        self.eut.blockSignals(False)
        if setup is not None:
            analysis = analyze_setup(setup, self.library)
            plan = analysis.frequency_plan
            vna = ", ".join(setup.ids_for("vna")) or "—"
            text = f"Rango requerido {setup.required_range} · {plan.describe() if plan else 'frecuencias con errores'} · VNA {vna}"
            if not analysis.ok:
                text += " · <span style='color:#c0392b'><b>el setup tiene errores</b></span>"
            self.setup_info.setText(text)
        else:
            self.setup_info.setText("Las frecuencias de medida las da el hardware setup.")
        self._eut_changed()

    def _update_ports(self, wanted: list[str] | None = None) -> None:
        """Ports of the EUT on each plane (not for a coupler: it is measured by pairs)."""
        algorithm = self.algorithm.currentData()
        coupler = algorithm == "vna_acoplador"
        antenna = algorithm == "vna_antena"  # one port: not one per plane (0.23.2)
        needed = PLANES_NEEDED[algorithm]
        self.eut_form.setRowVisible(self.ports_row, not coupler and not antenna)
        self.eut_form.setRowVisible(self.pairs, coupler)
        self.eut_form.setRowVisible(self.antenna_port, antenna)
        ports = default_dut_ports(self.library, self._current_eut())
        if antenna:
            port = ports[0] if ports else "RF"
            self.antenna_port.setText(
                f"{port} (un solo puerto): la antena a calibrar va en PR2, como receptora, en las medidas en que interviene; "
                "PR1 lleva la antena emisora del laboratorio (o la fuente del método)"
            )
        wanted = wanted if wanted is not None else [combo.currentData() for combo in self.eut_ports]
        for index, combo in enumerate(self.eut_ports):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("(orden de su categoría)" if not ports else f"{ports[index]} (orden de su categoría)" if index < len(ports) else "—", None)
            for port in ports:
                combo.addItem(port, port)
            value = wanted[index] if index < len(wanted) else None
            if value and combo.findData(value) < 0:
                combo.addItem(f"{value}  ⚠ el EUT no lo tiene", value)
            combo.setCurrentIndex(max(combo.findData(value), 0) if value else 0)
            combo.setVisible(index < needed)
            combo.blockSignals(False)
        layout = self.ports_row.layout()
        for index in range(layout.count()):
            widget = layout.itemAt(index).widget()
            if isinstance(widget, QLabel):
                widget.setVisible(index // 2 < needed)

    def _show_lisn_info(self, *_args) -> None:
        """A LISN (0.24): what its impedance is evaluated against and what is measured of it."""
        if self.algorithm.currentData() != "vna_lisn":
            return
        from calelektra.procedures.lisn_spec import lisn_lines, resolve_lisn_spec

        equipment = self._current_eut()
        if equipment is None:
            text = "Elija el EUT: su red nominal (la de la norma de su grupo) o su curva de impedancia dan la impedancia nominal."
        else:
            settings = self.lisn_card.values()
            spec = resolve_lisn_spec(self.library, equipment, settings)
            lines, missing = settings.chosen_lines(lisn_lines(self.library, equipment))
            parts = [
                f"<b>{spec.standard_name}</b> · impedancia nominal: {spec.nominal_text()}",
                f"Tolerancia: {spec.tolerance_text()}",
                f"Líneas: {', '.join(lines) or '—'}" + (f" (el EUT no tiene {', '.join(missing)})" if missing else ""),
            ]
            if spec.attenuator_db:
                parts.append(f"Atenuador interno del puerto receptor: {spec.attenuator_db:g} dB")
            if spec.isolation_required:
                parts.append("Aislamiento: FD de la tabla 4 de CISPR 16-1-2" + (f" + {spec.attenuator_db:g} dB" if spec.attenuator_db else ""))
            if not spec.receiver_port:
                parts.append("Sin puerto receptor: solo la impedancia de cada línea")
            text = "<br>".join(parts)
        self.antenna_spec_info.setText(text)
        self.lisn_card.set_info(text)

    def eut_port_values(self) -> list[str]:
        if self.algorithm.currentData() == "vna_antena":  # its one port: the method says where it goes
            return []
        values = [combo.currentData() for combo in self.eut_ports[: PLANES_NEEDED[self.algorithm.currentData()]]]
        return [value for value in values if value] if all(values) else []

    def pair_values(self) -> list[tuple[str, str]]:
        """The pairs checked, in the order of the template (those checked here, after them)."""
        checked = [
            self.pairs.item(row).data(Qt.ItemDataRole.UserRole)
            for row in range(self.pairs.count())
            if self.pairs.item(row).checkState() == Qt.CheckState.Checked
        ]
        order = getattr(self, "_pair_order", [])
        return sorted(checked, key=lambda pair: order.index(pair) if pair in order else len(order))

    def set_pairs(self, pairs: list[tuple[str, str]]) -> None:
        self._pair_order = [tuple(pair) for pair in pairs] or list(DEFAULT_COUPLER_PAIRS)
        wanted = set(self._pair_order)
        self.pairs.blockSignals(True)
        for row in range(self.pairs.count()):
            item = self.pairs.item(row)
            first, second = item.data(Qt.ItemDataRole.UserRole)
            checked = (first, second) in wanted or (second, first) in wanted
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            if (second, first) in wanted:  # pair given the other way round: keep its order
                item.setData(Qt.ItemDataRole.UserRole, (second, first))
                item.setText(f"{second} (PR1) – {first} (PR2)")
        self.pairs.blockSignals(False)

    def _eut_changed(self, *_args) -> None:
        equipment = self._current_eut()
        model = self.library.model_of(equipment) if equipment else None
        self._update_ports()
        coupler = self.algorithm.currentData() == "vna_acoplador"
        antenna = self.algorithm.currentData() == "vna_antena"  # its specification: the antenna factor (.afcal)
        lisn = self.algorithm.currentData() == "vna_lisn"  # its specification: the network of its standard or a curve (CSV)
        attenuator = self.is_attenuator() or self.is_probe() or self.is_jig() or lisn  # their specification is not in S2P files
        formula_only = model is not None and not model.s_specifications and self._has_cable_formula(equipment)
        if antenna:
            title = "Especificación del factor de antena del EUT o de su modelo (pasa / falla)"
        elif lisn:
            title = "Impedancia nominal de la LISN: la red de su norma o su curva de impedancia (pasa / falla)"
        elif coupler:
            title = "Valores nominales del modelo del acoplador (pasa / falla)"
        elif self.is_probe():
            title = "Especificación del modelo de la sonda: relación V/I, valor fijo o fórmula de f (pasa / falla)"
        elif self.is_jig():
            title = "Especificación del modelo del JIG, por bandas (pasa / falla)"
        elif attenuator:
            title = "Especificación del modelo del atenuador, por bandas (pasa / falla)"
        elif formula_only:
            title = "Especificaciones del modelo del EUT (pasa / falla): por fórmula, sin ficheros S2P"
        else:
            title = "Especificaciones S del modelo del EUT (pasa / falla)"
        self.specs_title.setText(title)
        self.specs.setVisible(not coupler and not attenuator and not formula_only and not antenna)  # a cable specified by formula only: no S2P files
        self.edit_specs.setVisible(not antenna and not lisn)
        self.antenna_spec_info.setVisible(antenna or lisn)
        if antenna:
            self.antenna_spec_info.setText(self._antenna_spec_text(equipment))
        self._show_lisn_info()
        self._show_cable_formula(equipment)
        self._show_coupler_criteria(equipment)
        self._show_attenuator_criteria(equipment)
        self._show_probe_criteria(equipment)
        self._show_jig_criteria(equipment)
        self.antenna_card.set_kind(str(self.library.field(equipment, "tipo")) if equipment is not None and self.library.field(equipment, "tipo") else None)
        self.specs.set_traces(TRACES[self.algorithm.currentData()])
        self.specs.load(model.s_specifications if model else [])
        self.edit_specs.setEnabled(model is not None)
        if equipment is not None:
            info = [f"Modelo {model.display_name}" if model else equipment.model_id]
            range_info = self.library.frequency_range_of(equipment).range
            if range_info is not None:
                info.append(f"rango {range_info}")
            self.eut_info.setText(" · ".join(info))
        else:
            self.eut_info.setText("Su modelo da las especificaciones S del pasa / falla.")
        self._edited()

    def _antenna_spec_text(self, equipment) -> str:
        """Where the criteria of the antenna come from: its own (the EUT) or those of its model (0.23.2)."""
        from calelektra.antennas.data import AntennaDataError
        from calelektra.procedures.antenna_spec import resolve_spec

        if equipment is None:
            return "La especificación del factor de antena (.afcal) es la propia del EUT o, si no tiene, la de su modelo."
        try:
            spec = resolve_spec(self.library, equipment, 0.0, "dB(1/m)")
        except AntennaDataError as exc:
            return f"<span style='color:#c0392b'>No se puede leer la especificación del factor de antena: {html.escape(str(exc))}</span>"
        if spec is None:
            return (
                f"Ni «{html.escape(equipment.id)}» ni su modelo tienen especificación del factor de antena: la antena se calibra sin "
                "límites (CALIBRADA). Se da en el modelo (Catálogo) o en el EUT (Servicios)."
            )
        where = "en el EUT (Servicios)" if spec.own else "en el modelo (Catálogo)"
        return (
            f"{html.escape(spec.describe())}. Límites: factor ± (tolerancia + la tolerancia adicional de la tarjeta «Calibración de "
            f"antena»). Se edita {where}."
        )

    def _show_cable_formula(self, equipment) -> None:
        """Tolerances of the specification by formula: for the S-parameter and transmission tests."""
        algorithm = self.algorithm.currentData()
        self.cable_box.setVisible(algorithm in ("vna_2_puertos", "vna_transmision") and not self.is_attenuator() and not self.is_jig())
        self.cable_tolerances.set_reflection(algorithm == "vna_2_puertos")
        spec = None
        if equipment is not None:
            fields = {key: self.library.field(equipment, key) for key in CABLE_FIELDS}
            spec = cable_specification(fields, None, None, None)
            self.cable_tolerances.set_length_unit(fields.get("longitud_normalizacion_k"))
            delay = cable_delay({key: self.library.field(equipment, key) for key in DELAY_FIELDS})
            if spec is None and delay is not None:
                self.cable_info.setText(html.escape(f"Sin especificación de atenuación ni VSWR; retardo nominal {delay.text()}"))
                return
        if spec is None:
            self.cable_info.setText("El EUT no tiene especificación de cable (atenuación, VSWR de los conectores ni retardo nominal): no se aplican.")
            return
        parts = []
        if spec.has_attenuation:
            parts.append(f"Atenuación nominal {spec.formula_text()}")
        if spec.has_return_loss:
            a, b = spec.connector_vswr
            connectors = bands_text(a) if a == b else f"{bands_text(a)} y {bands_text(b)}"
            parts.append(f"VSWR de los conectores {connectors} → cable ensamblado {bands_text(spec.cable_vswr_bands())}")
        parts += spec.problems
        self.cable_info.setText(html.escape(" · ".join(parts)))

    def _has_cable_formula(self, equipment) -> bool:
        return equipment is not None and cable_specification({key: self.library.field(equipment, key) for key in CABLE_FIELDS}, None, None, None) is not None

    def cable_tolerance_values(self) -> dict[str, Any]:
        return self.cable_tolerances.values()

    def coupler_values(self) -> dict[str, Any]:
        """``criterios_acoplador`` of the template: its additional tolerances (``tolerancias_adicionales``)."""
        tolerances = {key: round(box.value(), 4) for key, box in self.coupler_tolerances.items() if box.value() > 0}
        return {TOLERANCES_KEY: tolerances} if tolerances else {}

    def attenuator_values(self) -> dict[str, Any]:
        """``criterios_atenuador`` of the template: its additional tolerances (``tolerancias_adicionales``)."""
        tolerances = {key: round(box.value(), 4) for key, box in self.attenuator_tolerances.items() if box.value() > 0}
        data: dict[str, Any] = {TOLERANCES_KEY: tolerances} if tolerances else {}
        if self.attenuator_delay.isChecked():
            data[DELAY_KEY] = True
        return data

    def probe_values(self) -> dict[str, Any]:
        """``criterios_sonda`` of the template: the tolerance and the direction Rev (0.21; the factor is always V/I, 0.22)."""
        data: dict[str, Any] = {PROBE_REV_KEY: self.probe_rev.isChecked()}
        if self.probe_tolerance.value() > 0:
            data[PROBE_TOLERANCE_KEY] = round(self.probe_tolerance.value(), 4)
        return data

    def jig_values(self) -> dict[str, Any]:
        """``criterios_jig`` of the template: its additional tolerances (0.21)."""
        tolerances = {key: round(box.value(), 4) for key, box in self.jig_tolerances.items() if box.value() > 0}
        return {TOLERANCES_KEY: tolerances} if tolerances else {}

    def _show_probe_criteria(self, equipment) -> None:
        """The criteria that result with the EUT: the nominal curve of the probe and the tolerance."""
        self.probe_card.setVisible(self.is_probe())
        if not self.is_probe():
            return
        if equipment is None:
            self.probe_info.setText("Elija un EUT para ver los criterios que resultan.")
            return
        procedure = SimpleNamespace(probe_criteria=self.probe_values())
        spec = probe_specification(self.library, procedure, equipment)
        lines = "".join(f"<br>· <b>{html.escape(name)}:</b> {html.escape(', '.join(items))}" for name, items in spec.criteria_lines())
        problems = "".join(f"<br><span style='color:{style.WARNING.name()}'>{html.escape(p)}</span>" for p in spec.problems)
        own = " (la propia de la sonda)" if spec.tolerance_origin == "equipo" else ""
        self.probe_info.setText("Criterios con el EUT " + html.escape(equipment.id) + own + ":" + lines + problems)

    def _show_jig_criteria(self, equipment) -> None:
        """The criteria that result with the EUT: the specification of the JIG and the tolerances of the template."""
        self.jig_card.setVisible(self.is_jig())
        if not self.is_jig():
            return
        if equipment is None:
            self.jig_info.setText("Elija un EUT para ver los criterios que resultan.")
            return
        spec = jig_values(self.library, equipment, self.jig_values())
        lines = "".join(f"<br>· <b>{html.escape(name)}:</b> {html.escape('; '.join(items))}" for name, items in spec.criteria_lines())
        self.jig_info.setText(("Criterios con el EUT " + html.escape(equipment.id) + ":" + lines) if lines else "Sin criterios: el modelo del EUT no da especificación")

    def _show_attenuator_criteria(self, equipment) -> None:
        """The criteria that result with the EUT: its specification by bands and the tolerances of the template."""
        self.attenuator_card.setVisible(self.is_attenuator())
        if not self.is_attenuator():
            return
        if equipment is None:
            self.attenuator_info.setText("Elija un EUT para ver los criterios que resultan.")
            return
        try:
            procedure = SimpleNamespace(attenuator_criteria=self.attenuator_values())
            values = attenuator_values(self.library, procedure, equipment)
            spec = AttenuatorSpecification.from_fields(values, values[TOLERANCES_KEY], self.library.frequency_range_of(equipment).range)
        except (ValueError, FieldError) as exc:
            self.attenuator_info.setText(f"<span style='color:{style.ERROR.name()}'>{html.escape(str(exc))}</span>")
            return
        lines = "".join(f"<br>· <b>{html.escape(name)}:</b> {html.escape(', '.join(items))}" for name, items in spec.criteria_lines())
        problems = "".join(f"<br><span style='color:{style.WARNING.name()}'>{html.escape(p)}</span>" for p in spec.problems)
        self.attenuator_info.setText(
            ("Criterios con el EUT " + html.escape(equipment.id) + ":" + lines + problems) if lines else "Sin criterios: el modelo del EUT no da especificación"
        )

    def _show_coupler_criteria(self, equipment) -> None:
        """The criteria that result with the EUT: its specification and the tolerances of the template."""
        if self.algorithm.currentData() != "vna_acoplador":
            return
        if equipment is None:
            self.coupler_info.setText("Elija un EUT para ver los criterios que resultan.")
            return
        try:
            values = coupler_values(self.library, SimpleNamespace(coupler_criteria=self.coupler_values()), equipment)
            spec = CouplerSpecification.from_fields(values, values[TOLERANCES_KEY], self.library.frequency_range_of(equipment).range)
        except (ValueError, FieldError) as exc:
            self.coupler_info.setText(f"<span style='color:{style.ERROR.name()}'>{html.escape(str(exc))}</span>")
            return
        lines = "".join(f"<br>· <b>{html.escape(name)}:</b> {html.escape(', '.join(items))}" for name, items in spec.criteria_lines())
        problems = "".join(f"<br><span style='color:{style.WARNING.name()}'>{html.escape(p)}</span>" for p in spec.problems)
        ignored = [key for key in self._coupler_other if key in COUPLER_FIELDS]
        if ignored:
            problems += (
                f"<br><span style='color:{style.WARNING.name()}'>La plantilla daba valores de la especificación "
                f"({html.escape(', '.join(ignored))}): ya no se usan; al guardarla se quitan.</span>"
            )
        self.coupler_info.setText(("Criterios con el EUT " + html.escape(equipment.id) + ":" + lines + problems) if lines else "Sin criterios: el modelo del EUT no da especificación")

    def report_values(self) -> dict:
        """``informe`` of the template: the settings of the certificate of a cable."""
        rows_text = self.report_rows.text().strip()
        rows: int | list[str] | None = None
        if rows_text.isdigit():
            rows = int(rows_text)
        elif rows_text:
            rows = [part.strip() for part in rows_text.split(";") if part.strip()]
            for part in rows:
                try:
                    parse_frequency(part)
                except UnitError as exc:
                    raise ValueError(f"Frecuencias del certificado: «{part}» no es una frecuencia ({exc})") from exc
        values = {
            "plantilla": self.report_template.text().strip() or None,
            "procedimiento": self.report_procedure.text().strip() or None,
            "intervalo": self.report_interval.text().strip() or None,
            "frecuencias": rows,
            "sonda_ambiental": self.report_sensor.currentData(),
        }
        return {key: value for key, value in values.items() if value is not None}

    def _eut_spec_path(self, reference: str):
        equipment = self._current_eut()
        model = self.library.model_of(equipment) if equipment else None
        return self.library.spec_path(model, reference) if model else self.library.root / reference

    def _open_setup(self) -> None:
        setup_id = self.setup.currentData()
        if setup_id and setup_id in self.library.setups:
            self.open_setup.emit(setup_id)

    def _edit_model(self) -> None:
        equipment = self._current_eut()
        if equipment is not None:
            self.edit_model.emit(equipment.model_id)

    def reload_specs(self) -> None:
        """The model of the EUT may have changed (its specifications)."""
        self._eut_changed()
        self.refresh_check()

    def _show_compatible(self, procedure: ProcedureTemplate) -> None:
        """The hardware setups that fit the group of the template (its connectors) and its range of test."""
        if not procedure.group_id:
            self.compatible_info.setText("Elija el grupo de EUT: los setups compatibles salen de sus conectores y del rango de ensayo.")
            return
        matches = compatible_setups(self.library, procedure)
        fitting = [m for m in matches if m.compatible]
        if not fitting:
            self.compatible_info.setText("<span style='color:#c0392b'><b>Ningún hardware setup compatible</b> con el grupo y el rango de ensayo</span>")
            return
        names = ", ".join(html.escape(m.setup.name) + (" <span style='color:#c0392b'>(con errores)</span>" if m.problems else "") for m in fitting)
        self.compatible_info.setText(f"<b>Setups compatibles ({len(fitting)}):</b> {names}")

    def refresh_check(self) -> None:
        """Check the template as it is in the editor (setup, EUT, specifications, VNA limits)."""
        self.check_issues.clear()
        try:
            procedure = self.build()
        except ValueError as exc:
            self.plan = None
            self.check_summary.setText(f"<span style='color:#c0392b'>{exc}</span>")
            self._show_diagram(None)
            return
        self._show_compatible(procedure)
        self._show_coupler_criteria(self._current_eut())
        self._show_attenuator_criteria(self._current_eut())
        self.plan = prepare_run(self.library, procedure)
        self.check_summary.setText(plan_html(self.library, self.plan))
        for issue in sorted(self.plan.issues, key=lambda i: -int(i.severity)):
            self.check_issues.addItem(QListWidgetItem(style.severity_icon(self, issue.severity), issue.message))
        if not self.plan.issues:
            self.check_issues.addItem(QListWidgetItem(style.severity_icon(self, None), "Lista para lanzar: hardware setup, EUT y especificaciones compatibles"))
        self._show_diagram(self.plan)

    def _show_diagram(self, plan) -> None:
        if plan is not None and plan.setup is not None and plan.template is not None:
            self.diagram.show_setup(plan.template, plan.setup, self.library, plan.analysis, setup_state(plan.template))
        else:
            setup = self._current_setup()
            template = self.library.resolved_template(setup.template) if setup else None
            if setup is None or template is None:
                self.diagram.scene().clear()
                return
            self.diagram.show_setup(template, setup, self.library, None, setup_state(template))
        QTimer.singleShot(0, self.diagram.fit)

    # ── load / build ───────────────────────────────────────────────────────
    def load(self, procedure: ProcedureTemplate, is_new: bool = False) -> None:
        self._loading = True
        self.original = None if is_new else procedure
        self.id_edit.setText(procedure.id)
        self.id_edit.setReadOnly(not is_new)
        self.name.setText(procedure.name)
        self.version.setText(procedure.version)
        self.status.setText(procedure.status or "")
        self.description.setPlainText(procedure.description or "")
        self.algorithm.blockSignals(True)
        self.algorithm.setCurrentIndex(max(self.algorithm.findData(procedure.algorithm), 0))
        self.algorithm.blockSignals(False)
        test_range = procedure.test_range
        self.range_start.setText(format_frequency(test_range.start) if test_range else "")
        self.range_stop.setText(format_frequency(test_range.stop) if test_range else "")
        tolerances = coupler_tolerances(procedure.coupler_criteria)  # also the single one of 0.16 – 0.17
        for key, box in self.coupler_tolerances.items():
            box.blockSignals(True)
            box.setValue(tolerances.get(key, 0.0))
            box.blockSignals(False)
        self._coupler_other = {key: value for key, value in procedure.coupler_criteria.items() if key not in (TOLERANCES_KEY, "tolerancia_adicional_db")}
        tolerances = attenuator_tolerances(procedure.attenuator_criteria)
        for key, box in self.attenuator_tolerances.items():
            box.blockSignals(True)
            box.setValue(tolerances.get(key, 0.0))
            box.blockSignals(False)
        self.attenuator_delay.blockSignals(True)
        self.attenuator_delay.setChecked(delay_characterized(procedure.attenuator_criteria))
        self.attenuator_delay.blockSignals(False)
        tolerance, rev = probe_criteria(procedure.probe_criteria)
        for widget, setter in ((self.probe_tolerance, lambda: self.probe_tolerance.setValue(tolerance or 0.0)),
                               (self.probe_rev, lambda: self.probe_rev.setChecked(rev))):
            widget.blockSignals(True)
            setter()
            widget.blockSignals(False)
        tolerances = jig_tolerances(procedure.jig_criteria)
        for key, box in self.jig_tolerances.items():
            box.blockSignals(True)
            box.setValue(tolerances.get(key, 0.0))
            box.blockSignals(False)
        self.antenna_card.blockSignals(True)
        self.antenna_card.load(procedure.antenna)
        self.antenna_card.blockSignals(False)
        self.lisn_card.blockSignals(True)
        self.lisn_card.load(procedure.lisn)
        self.lisn_card.blockSignals(False)
        # the wanted group, setup and EUT are kept as current data while the lists are filled
        for combo, value in ((self.group, procedure.group_id), (self.setup, procedure.setup_id), (self.eut, procedure.eut_id)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("—", value)
            combo.blockSignals(False)
        self._algorithm_changed()
        if procedure.setup_id and self.setup.currentData() != procedure.setup_id:
            self.setup.addItem(icon("error", style.ERROR.name()), f"{procedure.setup_id} (no existe o no sirve para el algoritmo)", procedure.setup_id)
            self.setup.setCurrentIndex(self.setup.count() - 1)
        if procedure.eut_id and self.eut.currentData() != procedure.eut_id:
            self.eut.blockSignals(True)
            self.eut.addItem(icon("error", style.ERROR.name()), f"{procedure.eut_id} (no existe o no sirve para el setup)", procedure.eut_id)
            self.eut.setCurrentIndex(self.eut.count() - 1)
            self.eut.blockSignals(False)
            self._eut_changed()
        self._update_ports(list(procedure.eut_ports))
        self.set_pairs(list(procedure.pairs))
        sweep = procedure.sweep
        self.power.setValue(sweep.power_dbm)
        self.traces.load(sweep)
        calibration = procedure.calibration
        self.method.setCurrentIndex(max(self.method.findData(calibration.method), 0))
        self.save_on_vna.setChecked(calibration.save_on_vna)
        self.vna_name.setText(calibration.vna_cal_name)
        verification = procedure.verification
        self.verify.setChecked(verification.active)
        self.tolerance.setValue(verification.s21_tolerance_db)
        self.s11_max.setValue(verification.s11_max_db)
        uncertainty = procedure.uncertainty
        self.uncertainty.setChecked(uncertainty.active)
        self.coverage.setValue(uncertainty.coverage_factor)
        self.trace_noise.setChecked(uncertainty.trace_noise)
        self.temperature_stability.setChecked(uncertainty.temperature_stability)
        self.cable_tolerances.load(procedure.cable_tolerances)
        for widget in (self.coverage, self.trace_noise, self.temperature_stability):
            widget.setEnabled(uncertainty.active)
        export = procedure.export
        self.data_format.setCurrentIndex(max(self.data_format.findData(export.data_format), 0))
        self.unit.setCurrentText(export.frequency_unit)
        self.filename.setText(export.filename)
        self.csv.setChecked(export.csv)
        self.options.setPlainText(yaml.safe_dump(procedure.options, allow_unicode=True, sort_keys=False) if procedure.options else "")
        report = procedure.report
        self.report_procedure.setText(report.procedure or "")
        self.report_interval.setText(report.interval or "")
        rows = report.frequencies
        self.report_rows.setText("; ".join(rows) if isinstance(rows, list) else ("" if rows is None else str(rows)))
        self.report_sensor.clear()
        self.report_sensor.addItem("— (ninguna)", None)
        for equipment in sorted(self.library.equipment_in_categories(["sensor_ambiental"]), key=lambda e: e.id):
            self.report_sensor.addItem(icon("condiciones", style.PRIMARY.name()), equipment_text(self.library, equipment), equipment.id)
        if report.ambient_sensor and self.report_sensor.findData(report.ambient_sensor) < 0:
            self.report_sensor.addItem(icon("error", style.ERROR.name()), f"{report.ambient_sensor} (no existe)", report.ambient_sensor)
        self.report_sensor.setCurrentIndex(max(self.report_sensor.findData(report.ambient_sensor), 0))
        self.report_template.setText(report.template or "")
        self._loading = False
        self._check_timer.stop()
        self.refresh_check()

    def _test_range(self) -> list[str] | None:
        start, stop = self.range_start.text().strip(), self.range_stop.text().strip()
        if not start and not stop:
            return None
        if not start or not stop:
            raise ValueError("Rango de ensayo: indique el inicio y el fin, o déjelos vacíos (las frecuencias del setup)")
        try:
            test_range = FrequencyRange(parse_frequency(start), parse_frequency(stop))
        except (UnitError, ValueError) as exc:
            raise ValueError(f"Rango de ensayo: {exc}") from exc
        return test_range.to_yaml()

    def build(self) -> ProcedureTemplate:
        procedure_id = self.id_edit.text().strip()
        if not ID_PATTERN.match(procedure_id):
            raise ValueError("Identificador no válido (letras, números, «-», «_» o «.»)")
        sweep = {"potencia_dbm": self.power.value(), **self.traces.values()}
        try:
            options = yaml.safe_load(self.options.toPlainText()) or {}
        except yaml.YAMLError as exc:
            raise ValueError(f"Opciones: YAML no válido ({exc})") from exc
        if not isinstance(options, dict):
            raise ValueError("Opciones: se espera un diccionario YAML (clave: valor)")
        data = {
            "formato": "calelektra/procedimiento@0.3",
            "id": procedure_id,
            "nombre": self.name.text().strip(),
            "version": self.version.text().strip() or "1.0",
            "estado": self.status.text().strip() or None,
            "descripcion": self.description.toPlainText().strip() or None,
            "algoritmo": self.algorithm.currentData(),
            "grupo": self.group.currentData(),
            "rango_ensayo": self._test_range(),
            "criterios_acoplador": self.coupler_values() if self.algorithm.currentData() == "vna_acoplador" else {},
            "criterios_atenuador": self.attenuator_values() if self.is_attenuator() else {},
            "criterios_sonda": self.probe_values() if self.is_probe() else {},
            "criterios_jig": self.jig_values() if self.is_jig() else {},
            "antena": self.antenna_card.values().to_yaml_dict() if self.algorithm.currentData() == "vna_antena" else None,
            "lisn": self.lisn_card.values().to_yaml_dict() if self.algorithm.currentData() == "vna_lisn" else None,
            "hardware_setup": self.setup.currentData(),
            "eut": self.eut.currentData(),
            "puertos_eut": self.eut_port_values() if self.algorithm.currentData() != "vna_acoplador" else [],
            "pares": [list(pair) for pair in self.pair_values()] if self.algorithm.currentData() == "vna_acoplador" else [],
            "barrido": sweep,
            "calibracion": {
                "metodo": self.method.currentData(),
                "guardar_en_vna": self.save_on_vna.isChecked(),
                "nombre_en_vna": self.vna_name.text().strip() or "CALELEKTRA_{ensayo}",
            },
            "verificacion": {
                "activa": self.verify.isChecked(),
                "tolerancia_s21_db": self.tolerance.value(),
                "s11_max_db": self.s11_max.value(),
            },
            "incertidumbre": {
                "activa": self.uncertainty.isChecked(),
                "k": self.coverage.value(),
                "ruido_traza": self.trace_noise.isChecked(),
                "estabilidad_temperatura": self.temperature_stability.isChecked(),
            },
            "tolerancias_cable": (
                {**self.cable_tolerance_values(), "vswr_sobre": self.vswr_on.currentData()}
                if self.algorithm.currentData() in ("vna_2_puertos", "vna_transmision")
                else {}
            ),
            "exportacion": {
                "formato": self.data_format.currentData(),
                "unidad_frecuencia": self.unit.currentText(),
                "nombre_fichero": self.filename.text().strip() or "{dut}_{fecha}",
                "csv": self.csv.isChecked(),
            },
            "opciones": options,
            "informe": self.report_values(),
        }
        if not data["nombre"]:
            raise ValueError("Indique el nombre de la plantilla de ensayo")
        try:
            procedure = ProcedureTemplate.model_validate({k: v for k, v in data.items() if v is not None})
        except ValidationError as exc:
            raise ValueError(validation_message(exc)) from exc
        if self.original is not None:
            procedure.set_source_path(self.original.source_path)
        return procedure


class ProceduresView(QWidget):
    launch = Signal(str)  # template id: launch it in a folder
    import_measurements = Signal(str)  # template id: import measurement files with it
    procedures_changed = Signal()
    edit_model = Signal(str)
    open_setup = Signal(str)  # hardware setup id
    title = "Plantillas de ensayo"

    def __init__(self, library: Library, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.dirty = False
        self.is_new = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 10)
        self.header = style.PageHeader(
            "Plantillas de ensayo",
            "Las «test templates» de ELEKTRA: cada plantilla llama a un hardware setup (banco y frecuencias) y define el "
            "EUT, cuyo modelo da las especificaciones del pasa / falla. Al lanzarla en una carpeta se crea un ensayo: "
            "el registro de la medida.",
        )
        layout.addWidget(self.header)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.list = QListWidget()
        self.list.setMinimumWidth(300)
        self.list.currentItemChanged.connect(self._selected)
        self.editor = ProcedureEditor(library)
        self.editor.changed.connect(self._changed)
        self.editor.edit_model.connect(self.edit_model.emit)
        self.editor.open_setup.connect(self.open_setup.emit)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.editor)
        splitter.addWidget(self.list)
        splitter.addWidget(scroll)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)

        self.action_new = QAction(icon("nuevo", style.PRIMARY.name()), "Nueva\nplantilla", self)
        self.action_copy = QAction(icon("duplicar", style.PRIMARY.name()), "Duplicar", self)
        self.action_save = QAction(icon("guardar", style.PRIMARY.name()), "Guardar", self)
        self.action_delete = QAction(icon("eliminar", style.ERROR.name()), "Eliminar", self)
        self.action_launch = QAction(icon("ejecutar", style.OK.name()), "Lanzar\nensayo", self)
        self.action_new.triggered.connect(lambda: self.new_procedure())
        self.action_copy.triggered.connect(self.duplicate)
        self.action_save.triggered.connect(self.save)
        self.action_delete.triggered.connect(self.delete)
        self.action_import = QAction(icon("importar", style.PRIMARY.name()), "Importar\nmedidas", self)
        self.action_launch.triggered.connect(lambda: self._current_id() and self.launch.emit(self._current_id()))
        self.action_import.triggered.connect(lambda: self._current_id() and self.import_measurements.emit(self._current_id()))
        self.reload()

    def ribbon_actions(self) -> list[QAction | None]:
        return [self.action_new, self.action_copy, self.action_save, self.action_delete, None, self.action_launch, self.action_import]

    def set_library(self, library: Library) -> None:
        self.library = library
        self.editor.library = library
        self.reload()

    def reload(self, select: str | None = None) -> None:
        current = select or self._current_id()
        self.list.blockSignals(True)
        self.list.clear()
        for procedure in sorted(self.library.procedures.values(), key=lambda p: p.name):
            setup = self.library.setups.get(procedure.setup_id or "")
            details = f"{setup.name if setup else procedure.setup_id or 'sin hardware setup'} · EUT {procedure.eut_id or '—'}"
            item = QListWidgetItem(icon("procedimientos", style.PRIMARY.name()), f"{procedure.name}\n{details}")
            item.setData(Qt.ItemDataRole.UserRole, procedure.id)
            item.setToolTip(str(procedure.source_path or ""))
            self.list.addItem(item)
        row = next((i for i in range(self.list.count()) if self.list.item(i).data(Qt.ItemDataRole.UserRole) == current), 0)
        if self.list.count():
            self.list.setCurrentRow(row)
        self.list.blockSignals(False)
        if not self.dirty and self.list.currentItem() is not None:
            self._selected(self.list.currentItem())  # a form being edited is never overwritten by a reload…
        elif self.dirty:
            self.editor.refresh_check()  # … but it is checked again with the current equipment and setups
        self._update_actions()

    def _current_id(self) -> str | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _selected(self, item: QListWidgetItem | None, previous: QListWidgetItem | None = None) -> None:
        if self.dirty and previous is not None and not self._confirm_discard():
            self.list.blockSignals(True)
            self.list.setCurrentItem(previous)
            self.list.blockSignals(False)
            return
        if item is None:
            return
        procedure = self.library.procedures.get(item.data(Qt.ItemDataRole.UserRole))
        if procedure is not None:
            self.editor.load(procedure)
            self.is_new = False
            self._set_dirty(False)

    def _confirm_discard(self) -> bool:
        answer = QMessageBox.question(self, "Plantilla de ensayo", "Hay cambios sin guardar. ¿Descartarlos?")
        return answer == QMessageBox.StandardButton.Yes

    def _changed(self) -> None:
        self._set_dirty(True)

    def _set_dirty(self, dirty: bool) -> None:
        self.dirty = dirty
        self.header.title.setText("Plantillas de ensayo" + (" — cambios sin guardar" if dirty else ""))
        self._update_actions()

    def _update_actions(self) -> None:
        has = self._current_id() is not None
        self.action_save.setEnabled(self.dirty)
        self.action_copy.setEnabled(has)
        self.action_delete.setEnabled(has and not self.is_new)
        self.action_launch.setEnabled(has and not self.dirty and not self.is_new)
        self.action_launch.setToolTip(
            "Guarde la plantilla para lanzarla" if self.dirty else "Lanzar la plantilla en una carpeta: crea el ensayo (registro de la medida)"
        )
        procedure = self.library.procedures.get(self._current_id() or "")
        importable = procedure is not None and procedure.algorithm in IMPORT_ALGORITHMS
        self.action_import.setEnabled(has and not self.dirty and not self.is_new and importable)
        self.action_import.setToolTip(
            "Guarde la plantilla para importar medidas con ella" if self.dirty
            else "Importar ficheros de medida (Touchstone) y postprocesarlos con la plantilla: crea el ensayo"
            if importable or procedure is None
            else "Solo las plantillas de cable, acoplador direccional o impedancia (LISN) importan medidas"
        )

    def new_procedure(self, setup_id: str | None = None) -> None:
        """New template; with ``setup_id`` it calls that hardware setup."""
        if self.dirty and not self._confirm_discard():
            return
        algorithm = "vna_2_puertos"
        setup = self.library.setups.get(setup_id or "")
        if setup is not None:
            template = self.library.resolved_template(setup.template)
            if template is not None and template.algorithms and template.algorithms[0] in ALGORITHMS:
                algorithm = template.algorithms[0]  # the test the setup is made for
        new_id, counter = "nueva_plantilla", 2
        while new_id in self.library.procedures:
            new_id, counter = f"nueva_plantilla_{counter}", counter + 1
        base = ProcedureTemplate(id=new_id, nombre="Nueva plantilla de ensayo", algoritmo=algorithm, hardware_setup=setup_id)
        self.editor.load(base, is_new=True)
        self.is_new = True
        self._set_dirty(True)

    def duplicate(self) -> None:
        procedure_id = self._current_id()
        if procedure_id is None:
            return
        original = self.library.procedures[procedure_id]
        new_id, counter = f"{procedure_id}_copia", 2
        while new_id in self.library.procedures:
            new_id, counter = f"{procedure_id}_copia{counter}", counter + 1
        copy = original.model_copy(deep=True, update={"id": new_id, "name": f"{original.name} (copia)"})
        self.editor.load(copy, is_new=True)
        self.is_new = True
        self._set_dirty(True)

    def save(self) -> bool:
        try:
            procedure = self.editor.build()
        except ValueError as exc:
            QMessageBox.warning(self, "Guardar plantilla", str(exc))
            return False
        if self.is_new and procedure.id in self.library.procedures:
            QMessageBox.warning(self, "Guardar plantilla", f"Ya existe una plantilla «{procedure.id}».")
            return False
        try:
            self.library.save_procedure(procedure)
        except OSError as exc:
            QMessageBox.critical(self, "Guardar plantilla", str(exc))
            return False
        self.is_new = False
        self._set_dirty(False)
        self.reload(select=procedure.id)
        self.procedures_changed.emit()
        return True

    def delete(self) -> None:
        procedure_id = self._current_id()
        if procedure_id is None:
            return
        answer = QMessageBox.question(
            self,
            "Eliminar plantilla",
            f"¿Eliminar la plantilla de ensayo «{self.library.procedures[procedure_id].name}»? Los ensayos ya lanzados se conservan.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.library.delete_procedure(procedure_id)
        except (LibraryError, OSError) as exc:
            QMessageBox.warning(self, "Eliminar plantilla", str(exc))
            return
        self._set_dirty(False)
        self.reload()
        self.procedures_changed.emit()
