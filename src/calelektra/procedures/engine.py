"""Execution of a test: a test template launched in a folder.

A test template calls a hardware setup and defines the EUT to calibrate.
Launching it creates the test record (``Library.new_test_record``) and runs
these steps, using the fields of the assigned equipment:

    validación → conexión → configuración → calibración → verificación →
    medida → evaluación pasa/falla → exportación → cierre

* the frequency points are those of the hardware setup (linear by points or
  step, logarithmic, or a CSV list), inside its required range;
* IFBW and averaging apply to all traces or per trace: traces with different
  IFBW/averaging are measured in separate sweeps. The smoothing of the
  template only changes how traces are displayed: the measured data, the
  pass / fail and the exported files are not smoothed;
* the limits of the VNA (range, points, IFBW, power, calibration methods) and
  its connectors come from its fields;
* the calibration (method, ports, connectors, cal kit and its name in the VNA)
  comes from the reference planes of the setup, at the end of the paths of
  the VNA ports (``setups/paths.py``, ``setups/connections.py``);
* the operator is asked to connect each standard and the EUT, naming the
  plane, the equipment at the end of the path and the connector genders;
* algorithms: 2 ports (S → .s2p), transmission with normalization
  (S21 → .csv), impedance in 1 port (S11 → .s1p) and directional coupler
  (one .s2p per port pair, the other ports on 50 Ω loads);
* pass / fail compares the measurement with the S2P specification files of
  the model of the EUT (``procedures/specs.py``) or, for a coupler, with the
  nominal values of its model (``procedures/coupler.py``).

The measurements can also be imported from files made elsewhere
(``procedures/importing.py``): the same post-processing, with the steps
validación → importación → incertidumbre → evaluación → exportación → cierre.

Operator actions are requests to an :class:`Operator` (dialogs in the GUI,
automatic in simulation and tests). When the VNA is simulated the engine also
connects the corresponding device on the simulated bench, so the whole flow
can be exercised without hardware.
"""

from __future__ import annotations

import re
import shutil
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Protocol

import numpy as np

from calelektra.catalog.fields import NumberRange, resolve_layers
from calelektra.catalog.library import Library, LibraryError, dump_yaml
from calelektra.catalog.model import Equipment, Eut
from calelektra.core.connectors import FAMILIES, GENDERS, MECHANICAL_GROUPS, Connector, interface_family
from calelektra.core.frequency import FrequencyRange
from calelektra.core.issues import Issue, Severity, has_errors
from calelektra.core.networks import gamma_to_impedance, transmission_delay
from calelektra.core.touchstone import Touchstone, TouchstoneError, read_touchstone, write_touchstone
from calelektra.core.units import format_frequency
from calelektra.instruments.base import (
    CALIBRATION_STATUS,
    STANDARD_NAMES,
    InstrumentError,
    VectorNetworkAnalyzer,
    calibration_plan,
)
from calelektra.instruments.dummy_vna import DummyVna
from calelektra.instruments.factory import driver_description, open_vna
from calelektra.instruments.simulation import pair_model, simulated_dut, unknown_through_model
from calelektra.catalog.model import SpecFile
from calelektra.procedures.cable_results import CableResults, results_csv_path
from calelektra.procedures.cable_specs import (
    CABLE_FIELDS,
    DELAY_FIELDS,
    CableDelay,
    CableSpecification,
    cable_delay,
    cable_specification,
)
from calelektra.procedures.attenuator import (
    ATTENUATOR_CATEGORY,
    ATTENUATOR_FIELDS,
    AttenuatorSpecification,
    attenuator_summary,
    attenuator_tolerances,
    attenuator_traces,
    evaluate_attenuator,
)
from calelektra.procedures.coupler import (
    COUPLER_FIELDS,
    ORIGIN_KEY,
    TOLERANCES_KEY,
    CouplerSpecification,
    coupler_tolerances,
    coupler_summary,
    coupler_traces,
    coupler_verdict,
    evaluate_coupler,
    pair_name,
)
from calelektra.procedures.jig import (
    JIG_CATEGORY,
    SPEC_FIELDS as JIG_FIELDS,
    JigSpecification,
    evaluate_jig,
    jig_check,
    jig_specification,
    jig_summary,
    jig_tolerances,
    jig_traces,
)
from calelektra.procedures.antenna import (
    AntennaPlan,
    AntennaResults,
    antenna_file_suffix,
    antenna_record,
    evaluate_antenna,
    prepare_antenna,
    simulated_network,
    vna_standard_uncertainty,
    write_budget_csv,
    write_factor_afcal,
    write_factor_csv,
)
from calelektra.procedures.antenna import prompt_text as antenna_prompt
from calelektra.lisn.settings import LisnMeasurement
from calelektra.procedures.lisn import (
    LisnPlan,
    LisnResults,
    evaluate_lisn,
    lisn_record,
    lisn_results,
    prepare_lisn,
    write_lisn_csvs,
)
from calelektra.procedures.lisn import prompt_text as lisn_prompt
from calelektra.procedures.lisn import simulated_network as simulated_lisn
from calelektra.procedures.model import ALGORITHMS, COUPLER_PORTS, PLANES_NEEDED, CableTolerances, ProcedureTemplate, planes_allowed, smoothing_lines
from calelektra.procedures.probe import (
    PROBE_CATEGORY,
    SPEC_FIELDS as PROBE_FIELDS,
    ProbeSpecification,
    evaluate_probe,
    probe_criteria,
    probe_csv_columns,
    probe_summary,
    probe_traces,
    write_elektra_probe_csv,
)
from calelektra.procedures.record import SETUP_SNAPSHOT, TEMPLATE_SNAPSHOT, StepRecord, TestRecord
from calelektra.procedures.specs import VERDICTS, SpecResult, entries_verdict, evaluate_spec
from calelektra.setups.analysis import SetupAnalysis, analyze_setup
from calelektra.setups.connections import CalibrationDesign, PlaneInfo, check_connections, design_calibration, method_name
from calelektra.setups.frequencies import FrequencyPlan
from calelektra.services.model import Service
from calelektra.setups.model import SWEEP_MODES, ConfiguredSetup, SetupTemplate
from calelektra.setups.paths import ExpandedSetup, Termination, default_dut_ports, dut_role_of, expand, termination_issues
from calelektra.procedures.record_uncertainty import PENDING_NOTE, compute_uncertainty, is_pending
from calelektra.procedures.results import (
    db as _db,
    write_csv,
    uncertainty_csv_path,
    write_coupler_csv,
    write_elektra_coupler_csv,
    write_results_csv_1p,
    write_results_csv_2p,
    write_results_csv_s21,
    write_uncertainty_csv,
)
from calelektra.uncertainty.engine import UncertaintyCalculationError
from calelektra.uncertainty.impedance import ImpedanceUncertainty
from calelektra.uncertainty.traces import TraceUncertainty

STEPS: dict[str, str] = {
    "validacion": "Validación del setup y del procedimiento",
    "conexion": "Conexión con el VNA",
    "configuracion": "Configuración del barrido",
    "calibracion": "Calibración de los puertos",
    "jig": "Comprobación del JIG",
    "verificacion": "Verificación de la calibración",
    "medida": "Medida del DUT",
    "importacion": "Importación de las medidas",
    "incertidumbre": "Cálculo de incertidumbres",
    "evaluacion": "Evaluación pasa / falla",
    "exportacion": "Exportación de resultados",
    "cierre": "Cierre del ensayo",
}
RUN_STEPS = ("validacion", "conexion", "configuracion", "calibracion", "verificacion", "medida", "incertidumbre", "evaluacion", "exportacion", "cierre")
# a current probe (0.21): the planes calibrated without the JIG, then the JIG alone (its VSWR and its thru against its limits)
PROBE_STEPS = ("validacion", "conexion", "configuracion", "calibracion", "jig", "verificacion", "medida", "incertidumbre", "evaluacion", "exportacion", "cierre")
JIG_ROLE = "jig"  # the role of the JIG in the setup template of a current probe


def run_steps(algorithm: str | None) -> tuple[str, ...]:
    """The steps of a measurement of the algorithm: a current probe checks its JIG after the calibration (0.21)."""
    return PROBE_STEPS if algorithm == "vna_sonda_corriente" else RUN_STEPS
IMPORT_STEPS = ("validacion", "importacion", "incertidumbre", "evaluacion", "exportacion", "cierre")  # measurement files (procedures/importing.py)
STANDARD_IMAGES = {"OPEN": "open", "SHORT": "short", "MATCH": "match", "THROUGH": "through", "UNKNOWN_THROUGH": "through"}
# a plane on the pins of a measurement adapter of a LISN (not coaxial): the standards in the form of the outlet, those of
# the characterization of the adapter (CISPR 16-1-2 4.2, note)
OUTLET_STANDARDS = {
    "OPEN": "las clavijas al aire",
    "SHORT": "la clavija de la línea unida a la de tierra",
    "MATCH": "50 Ω entre la clavija de la línea y la de tierra",
}


class RunAborted(Exception):
    """The operator stopped the test."""


class StepError(Exception):
    """A step cannot be completed (the reason is shown to the operator)."""


@dataclass
class PromptRequest:
    title: str
    message: str
    kind: str = "conectar"  # conectar | confirmar
    details: list[str] = field(default_factory=list)
    step: str = ""
    image: str | None = None  # hint for the GUI: open, short, match, through, dut, lisn
    measurement: str | None = None  # the measurement of the EUT it connects («DUT», a pair of a coupler: «In-Out»…)


class Operator(Protocol):
    def request(self, prompt: PromptRequest) -> bool:
        """Show the request; ``True`` to continue, ``False`` to stop the test."""


class AutoOperator:
    """Accepts every request (simulation and tests); keeps them for inspection."""

    def __init__(self, answers: Callable[[PromptRequest], bool] | None = None):
        self.requests: list[PromptRequest] = []
        self._answers = answers

    def request(self, prompt: PromptRequest) -> bool:
        self.requests.append(prompt)
        return self._answers(prompt) if self._answers else True


class RunListener:
    """Progress of a run (the GUI implements it with Qt signals)."""

    def step_changed(self, key: str, status: str, detail: str = "") -> None: ...

    def log(self, level: str, message: str) -> None: ...

    def uncertainty(self, name: str, frequencies: np.ndarray, traces: dict[str, TraceUncertainty]) -> None:
        """Expanded uncertainty of the traces of a measurement (after ``data``)."""

    def data(self, name: str, frequencies: np.ndarray, s: np.ndarray) -> None:
        """New measured data: ``s`` has shape ``(points, n, n)``."""

    def progress(self, fraction: float, text: str = "") -> None: ...


def with_dut(setup: ConfiguredSetup, role: str | None, dut_id: str | None) -> ConfiguredSetup:
    """Copy of the setup with the DUT of the test assigned to its DUT role."""
    if not role or not dut_id:
        return setup
    copy = setup.model_copy(deep=True)
    copy.assignments[role] = dut_id
    copy.set_source_path(setup.source_path)
    return copy


def setup_suits(library: Library, algorithm: str, setup: ConfiguredSetup) -> bool:
    """The template of the setup can be used by the algorithm (``algoritmos``) and has a DUT role."""
    template = library.resolved_template(setup.template)
    return template is not None and algorithm in template.algorithms and dut_role_of(template) is not None


def suitable_setups(library: Library, algorithm: str) -> list[ConfiguredSetup]:
    return sorted((s for s in library.setups.values() if setup_suits(library, algorithm, s)), key=lambda s: s.name)


def eut_choices(library: Library, setup: ConfiguredSetup | None) -> tuple[str | None, str, list[Equipment]]:
    """DUT role of a setup, its label and the equipment of its categories (the possible EUTs).

    The equipment already used by the setup (its paths, the VNA, the kit, the loads…) cannot be the EUT.
    """
    template = library.resolved_template(setup.template) if setup is not None else None
    role_key = dut_role_of(template)
    if setup is None or template is None or role_key is None:
        return None, "EUT (equipo a calibrar)", []
    role = template.roles[role_key]
    used = setup.used_outside(role_key)
    units = library.equipment_in_categories(role.categories) + [e for e in library.euts.values() if library.category_id_of(e) in role.categories]
    equipment = sorted((e for e in units if e.id not in used), key=lambda e: e.id)
    return role_key, role.display(role_key), equipment


# ── preparation: everything resolved from the template, its setup, its EUT and the equipment fields ──
@dataclass
class PlannedMeasurement:
    """One measurement of the EUT: «DUT», or a port pair of a directional coupler (e.g. «In-Out»)."""

    name: str
    dut_ports: list[str]  # ports of the EUT on P1, P2… then the others (``dut.#1``, ``dut.#2``…)
    expanded: ExpandedSetup | None = None  # the setup with these ports of the EUT
    transmit: str | None = None  # an antenna test (0.23): the role of the antenna on PR1 («dut»: the EUT)
    receive: str | None = None  # the role of the antenna on PR2
    lisn: LisnMeasurement | None = None  # a LISN (0.24): the line and what is measured on it

    @property
    def title(self) -> str:
        return self.name.replace("-", " – ")


@dataclass
class RunPlan:
    procedure: ProcedureTemplate
    setup: ConfiguredSetup | None  # the hardware setup of the template, with its EUT assigned
    template: SetupTemplate | None  # template of the setup (paths not expanded)
    analysis: SetupAnalysis | None
    design: CalibrationDesign | None
    vna: Equipment | None
    dut: Equipment | None
    dut_role: str | None
    frequency_plan: FrequencyPlan | None
    specs: list[tuple[SpecFile, Path]]  # specifications of the model of the EUT, with their files
    measurements: list[PlannedMeasurement]
    issues: list[Issue] = field(default_factory=list)
    expanded: ExpandedSetup | None = None  # the setup with its paths as roles (first measurement)
    coupler_spec: CouplerSpecification | None = None  # specification of a coupler (and the nominal range where it applies)
    cable_spec: CableSpecification | None = None  # cable by formula: K1, K2 and the VSWR of its connectors
    cable_delay: CableDelay | None = None  # nominal delay of a cable (informative)
    attenuator_spec: AttenuatorSpecification | None = None  # specification of an attenuator (0.19)
    dut_category: str | None = None
    probe_spec: ProbeSpecification | None = None  # a current probe (0.21)
    jig_spec: JigSpecification | None = None  # a JIG: the EUT of its calibration, or the JIG of the setup of a probe
    jig: Equipment | None = None  # the JIG of the setup of a probe
    antenna: AntennaPlan | None = None  # an antenna (0.23): its method, the antennas of the setup, the STA…
    lisn: LisnPlan | None = None  # a LISN (0.24): its lines, its measurements and its specification

    @property
    def is_attenuator(self) -> bool:
        return self.dut is not None and self.procedure.algorithm == "vna_2_puertos" and self.dut_category == ATTENUATOR_CATEGORY

    @property
    def is_probe(self) -> bool:
        return self.procedure.algorithm == "vna_sonda_corriente"

    @property
    def is_jig(self) -> bool:
        return self.dut is not None and self.procedure.algorithm == "vna_2_puertos" and self.dut_category == JIG_CATEGORY

    @property
    def is_antenna(self) -> bool:
        return self.procedure.algorithm == "vna_antena"

    @property
    def is_lisn(self) -> bool:
        return self.procedure.algorithm == "vna_lisn"

    @property
    def ok(self) -> bool:
        return not has_errors(self.issues)

    @property
    def frequency_range(self) -> FrequencyRange | None:
        if self.frequency_plan is not None:
            return self.frequency_plan.range
        return self.setup.required_range if self.setup is not None else None

    @property
    def ports(self) -> tuple[int, ...]:
        if self.design is not None and self.design.ports:
            return self.design.ports
        return (1,) if PLANES_NEEDED[self.procedure.algorithm] == 1 else (1, 2)

    @property
    def method(self) -> str:
        if self.procedure.calibration.method == "existente":
            return "existente"
        return self.design.method if self.design and self.design.method else "—"


def _planned_measurements(
    library: Library, procedure: ProcedureTemplate, dut: Equipment | None, error: Callable[[str, str], None], paths: int | None = None
) -> list[PlannedMeasurement]:
    """The measurements of the test and the ports of the EUT on each path (``paths``: of the setup template)."""
    ports = default_dut_ports(library, dut)
    if procedure.algorithm == "vna_antena" and procedure.antenna is not None:  # one measurement per pair (0.23)
        own = list(procedure.eut_ports) or ports[:1] or ["RF"]
        return [PlannedMeasurement(name, own, transmit=transmit, receive=receive) for name, transmit, receive in procedure.antenna.measurements()]
    if procedure.algorithm == "vna_acoplador":
        planned = []
        for first, second in procedure.measured_pairs():
            if first not in COUPLER_PORTS or second not in COUPLER_PORTS or first == second:
                error(f"Par de puertos «{first}–{second}» no válido: los puertos del acoplador son {', '.join(COUPLER_PORTS)}", "ensayo.pares")
                continue
            others = [port for port in COUPLER_PORTS if port not in (first, second)]
            planned.append(PlannedMeasurement(pair_name(first, second), [first, second, *others]))
        if not planned:
            error("La plantilla de ensayo no tiene pares de puertos que medir", "ensayo.pares")
        return planned
    needed = 1 if procedure.algorithm == "vna_sonda_corriente" else PLANES_NEEDED[procedure.algorithm]  # a probe: its output
    if procedure.algorithm == "vna_lisn":  # a LISN (0.24): EUT and RX with two paths, only EUT with one
        needed = min(paths or 2, 2)
    chosen = list(procedure.eut_ports) or ports[:needed]
    if dut is not None and ports:
        unknown = [port for port in chosen if port not in ports]
        if unknown:
            error(f"El EUT «{dut.id}» no tiene los puertos {', '.join(unknown)} (puertos: {', '.join(ports)})", "ensayo.puertos_eut")
        elif len(chosen) < needed:
            error(f"La medida necesita {needed} puertos del EUT y «{dut.id}» tiene {len(ports)}", "ensayo.puertos_eut")
    return [PlannedMeasurement("DUT", chosen + [port for port in ports if port not in chosen])]


COMPATIBILITY_CODES = ("ensayo.setup", "conexion.conectores", "ensayo.rango_ensayo", "ensayo.jig")  # what makes a setup unusable for a test


def smoothing_record(procedure: ProcedureTemplate) -> dict[str, dict[str, float]]:
    """The display smoothing of the lines of the template, as the record keeps it (``suavizado_lineas``)."""
    found = {}
    for line in smoothing_lines(procedure.algorithm):
        rl, tl = procedure.sweep.line(line)
        found[line] = {"rl_pct": rl, "tl_pct": tl}
    return found


def specification_values(library: Library, dut: Equipment, keys: tuple[str, ...] | list[str]) -> tuple[dict[str, Any], dict[str, str]]:
    """The values of the specification of an equipment (its own, those of its model or of its group) and where
    each one comes from (``equipo``: an own tolerance of the unit or the EUT, ``modelo``, ``grupo``)."""
    resolved = library.fields_of(dut)
    values: dict[str, Any] = {}
    origin: dict[str, str] = {}
    for key in keys:
        field = resolved.get(key)
        value = field.value if field is not None else None
        values[key] = value.to_yaml() if hasattr(value, "to_yaml") else value
        if field is not None and field.source is not None and value is not None:
            origin[key] = "equipo" if field.source in ("equipo", "eut") else field.source
    return values, origin


def attenuator_values(library: Library, procedure: ProcedureTemplate, dut: Equipment) -> dict[str, Any]:
    """Specification and acceptance criteria of an attenuator (``docs/21``): the values of the equipment, its model
    or its group, and the additional tolerances of the template (``criterios_atenuador``)."""
    values, origin = specification_values(library, dut, ATTENUATOR_FIELDS)
    values[TOLERANCES_KEY] = attenuator_tolerances(procedure.attenuator_criteria)
    values[ORIGIN_KEY] = origin
    return values


def jig_values(library: Library, jig: Equipment, criteria: dict[str, Any] | None = None) -> JigSpecification:
    """Specification of a JIG (``docs/22``): the values of the equipment, its model or its group, with the additional
    tolerances of ``criteria`` (``criterios_jig`` of the template of its calibration; none in the test of a probe)."""
    values, origin = specification_values(library, jig, tuple(JIG_FIELDS))
    manufacturer = manufacturer_values(library, jig, tuple(JIG_FIELDS))
    return jig_specification(values, origin, manufacturer, jig_tolerances(criteria), library.frequency_range_of(jig).range)


def probe_specification(library: Library, procedure: ProcedureTemplate, dut: Equipment) -> ProbeSpecification:
    """Specification and acceptance criterion of a current probe (``docs/22``): the nominal curve of its datasheet and
    the tolerance of the template (``criterios_sonda``) or its own one."""
    values, origin = specification_values(library, dut, PROBE_FIELDS)
    tolerance, rev = probe_criteria(procedure.probe_criteria)
    spec = ProbeSpecification.from_fields(values, tolerance, rev, library.frequency_range_of(dut).range)
    spec.origin = origin
    return spec


def coupler_values(library: Library, procedure: ProcedureTemplate, dut: Equipment) -> dict[str, Any]:
    """Specification and acceptance criteria of a directional coupler (``docs/20``).

    Each value of the specification (nominal, minimum and maximum coupling, maximum insertion loss…) is the own
    tolerance of the equipment (a unit of the inventory or an EUT) if it has one, otherwise that of its model or
    group (the manufacturer's). The test template only adds tolerances on the extreme values (``TOLERANCES_KEY``,
    0.18): the values it gave before 0.18 are not used (``template_coupler_values``). ``ORIGIN_KEY`` says where each
    value comes from (equipo, modelo, grupo).
    """
    values, origin = specification_values(library, dut, COUPLER_FIELDS)
    values[TOLERANCES_KEY] = coupler_tolerances(procedure.coupler_criteria)
    values[ORIGIN_KEY] = origin
    return values


def template_coupler_values(procedure: ProcedureTemplate) -> list[str]:
    """Values of the specification that a template of 0.16 – 0.17 gave (not used since 0.18)."""
    return [key for key, value in procedure.coupler_criteria.items() if key in COUPLER_FIELDS and value is not None]


def manufacturer_values(library: Library, dut: Equipment, keys: tuple[str, ...] | None = None) -> dict[str, Any]:
    """The specification of a coupler (or of ``keys``: an attenuator) as its manufacturer declares it: that of its
    model or, without it, its group."""
    model = library.model_of(dut)
    group = library.group_of(dut)
    category = library.category_of(dut)
    if category is None:
        return {}
    resolved = resolve_layers(category.fields, [("modelo", model.values if model else None), ("grupo", group.values if group else None)])
    found = {}
    for key in keys or COUPLER_FIELDS:
        field = resolved.get(key)
        value = field.value if field is not None else None
        found[key] = value.to_yaml() if hasattr(value, "to_yaml") else value
    return found


def cable_tolerances(procedure: ProcedureTemplate, dut: Equipment | None) -> CableTolerances:
    """The tolerances of a cable: the own ones of the EUT, otherwise those of the test template."""
    if isinstance(dut, Eut) and dut.cable_tolerances:
        return CableTolerances.model_validate(dut.cable_tolerances)
    return procedure.cable_tolerances


def prepare_run(
    library: Library,
    procedure: ProcedureTemplate,
    today: date | None = None,
    setup: ConfiguredSetup | str | None = None,
    eut: Equipment | str | None = None,
) -> RunPlan:
    """Check that the test template, with a hardware setup and an EUT, can be launched, and resolve what it needs.

    ``setup``: the hardware setup chosen among those compatible (by default, the one the template prefers), or the
    copy kept by a test (to repeat it with the same configuration). ``eut``: the equipment under calibration (by
    default, that of the template); the template is of its group.
    """
    issues: list[Issue] = []

    def error(message: str, code: str = "ensayo") -> None:
        issues.append(Issue(Severity.ERROR, code, message))

    def warning(message: str, code: str = "ensayo") -> None:
        issues.append(Issue(Severity.WARNING, code, message))

    algorithm = procedure.algorithm
    if setup is None or isinstance(setup, str):
        setup_id = setup or procedure.setup_id
        setup = library.setups.get(setup_id) if setup_id else None
        if setup is None:
            error(
                f"El hardware setup «{setup_id}» no existe" if setup_id else "Elija el hardware setup del ensayo (uno de los compatibles con la plantilla)",
                "ensayo.setup",
            )
            return RunPlan(procedure, None, None, None, None, None, None, None, None, [], [], issues)
    template = library.resolved_template(setup.template)
    dut_role = dut_role_of(template)
    eut_id = eut.id if isinstance(eut, Equipment) else (eut or procedure.eut_id)
    if not eut_id:
        error("Elija el EUT (equipo a calibrar): el de un servicio", "ensayo.eut")
    elif library.unit(eut_id) is None:
        error(f"El EUT «{eut_id}» no existe", "ensayo.eut")
        eut_id = None
    if eut_id and procedure.group_id:
        unit = library.unit(eut_id)
        group = library.group_of(unit) if unit is not None else None
        if procedure.group_id not in library.groups:
            error(f"El grupo «{procedure.group_id}» de la plantilla no existe en el catálogo", "ensayo.grupo")
        elif group is None:
            warning(f"«{eut_id}» no es de ningún grupo y la plantilla es del grupo «{library.groups[procedure.group_id].name}»", "ensayo.grupo")
        elif group.id != procedure.group_id:
            error(
                f"«{eut_id}» es del grupo «{group.name}» y la plantilla de ensayo es del grupo «{library.groups[procedure.group_id].name}»",
                "ensayo.grupo",
            )
    if template is not None and dut_role is None:
        error(f"La plantilla «{template.name}» del setup no tiene rol de equipo a calibrar (DUT)")
    if template is not None and algorithm not in template.algorithms:
        admitted = ", ".join(ALGORITHMS.get(a, a) for a in template.algorithms)
        error(
            f"El hardware setup «{setup.name}» (plantilla «{template.name}») no sirve para «{ALGORITHMS[algorithm]}»"
            + (f"; sirve para: {admitted}" if admitted else "; no tiene todavía algoritmo de ensayo"),
            "ensayo.setup",
        )
    effective = with_dut(setup, dut_role, eut_id)
    dut = library.unit(eut_id) if eut_id else None
    if isinstance(eut, Equipment) and dut is None:
        dut = eut
    measurements = _planned_measurements(library, procedure, dut, error, len(template.paths) if template is not None else None)
    first_ports = measurements[0].dut_ports if measurements else None
    analysis = analyze_setup(effective, library, today, dut_ports=first_ports) if template is not None else None
    expanded = analysis.expanded if analysis is not None else None
    if analysis is not None:
        # the range of the DUT is checked below on the frequencies of the test (those of the setup reduced to the range of
        # the template: a setup from 5 Hz for a probe from 200 Hz), not on the range required by the setup
        duplicated = "rango.dut" if analysis.frequency_plan is not None else None
        issues.extend(i for i in analysis.issues if i.severity is not Severity.INFO and i.code != duplicated)
    else:
        error(f"La plantilla «{setup.template}» del setup no existe")
    vna_ids = effective.ids_for("vna")
    vna = library.unit(vna_ids[0]) if vna_ids else None
    if vna is None:
        error("El setup no tiene VNA asignado")

    # every port pair of a coupler changes the connections of the EUT: check them all
    if template is not None:
        seen = {issue.message for issue in issues}
        for index, measurement in enumerate(measurements):
            measurement.expanded = expanded if index == 0 else expand(template, effective, library, measurement.dut_ports)
            if measurement.expanded is None:
                continue
            pair = f"Par {measurement.title}" if len(measurements) > 1 else ""
            for issue in termination_issues(measurement.expanded, library, pair):  # the free ports on the loads of the kit
                if issue.message not in seen and issue.severity in (Severity.ERROR, Severity.WARNING):
                    seen.add(issue.message)
                    issues.append(issue)
            if index == 0:
                continue
            for check in check_connections(measurement.expanded.template, measurement.expanded.setup, library):
                if check.state != "medida" or check.severity not in (Severity.ERROR, Severity.WARNING):
                    continue
                if dut_role not in (check.a.endpoint.role, check.b.endpoint.role):
                    continue
                message = f"Par {measurement.title}: {check.a.text()} ↔ {check.b.text()}: {check.message}"
                if message not in seen:
                    seen.add(message)
                    issues.append(Issue(check.severity, "conexion.conectores", message))

    design = None
    method = procedure.calibration.method
    if expanded is not None:
        override = None if method in ("automatico", "existente") else method
        design = design_calibration(expanded.template, expanded.setup, library, method_override=override)
        if override:
            issues.extend(Issue(s, "calibracion.vna", m) for s, m in design.checks if s in (Severity.ERROR, Severity.WARNING))
        allowed = planes_allowed(algorithm)
        if len(design.planes) not in allowed:
            error(
                f"El algoritmo «{ALGORITHMS[algorithm]}» necesita {' o '.join(str(n) for n in allowed)} camino(s) con su plano de referencia "
                f"y la plantilla «{template.name}» del setup define {len(design.planes)}"
            )
        elif method != "existente" and design.method is None:
            error(f"La plantilla «{template.name}» no calibra los puertos del VNA: {design.reason}")
        if algorithm in ("vna_2_puertos", "vna_acoplador", "vna_sonda_corriente", "vna_antena") and method in ("OSM", "normalizacion"):
            error(f"«{method}» no corrige los 4 parámetros S de 2 puertos: use TOSM, UOSM o automático")
        if algorithm == "vna_1_puerto" and method in ("TOSM", "UOSM", "normalizacion"):
            error(f"{method} calibra 2 puertos: use OSM para la medida de 1 puerto")
        if algorithm == "vna_lisn" and len(design.planes) == 2 and method in ("OSM", "normalizacion"):
            error(f"«{method}» no corrige los 4 parámetros S de 2 puertos: use TOSM, UOSM o automático")
        if algorithm == "vna_lisn" and len(design.planes) == 1 and method in ("TOSM", "UOSM", "normalizacion"):
            error(f"{method} calibra 2 puertos y el setup tiene un camino: use OSM o automático")
        if algorithm == "vna_transmision" and method in ("OSM", "TOSM", "UOSM"):
            error(f"El ensayo de transmisión se calibra con normalización (through entre los planos), no con {method}")

    # frequency points: those of the hardware setup (checked by the setup analysis), reduced to the range of the test
    frequency_plan = analysis.frequency_plan if analysis is not None else None
    if frequency_plan is not None and procedure.test_range is not None:
        test_range = procedure.test_range
        if not frequency_plan.range.contains(test_range):
            error(
                f"El rango de ensayo de la plantilla ({test_range}) sale de las frecuencias del hardware setup «{setup.name}» ({frequency_plan.range})",
                "ensayo.rango_ensayo",
            )
        else:
            reduced = frequency_plan.restricted(test_range)
            if reduced is None:
                error(f"Ninguna frecuencia del hardware setup está en el rango de ensayo ({test_range})", "ensayo.rango_ensayo")
            else:
                frequency_plan = reduced
    if dut is not None and frequency_plan is not None:
        dut_range = library.frequency_range_of(dut).range
        if dut_range is not None and not dut_range.contains(frequency_plan.range):
            warning(f"Las frecuencias del setup ({frequency_plan.range}) salen del rango nominal de «{dut.id}» ({dut_range})", "ensayo.rango_dut")
    sweep = procedure.sweep
    if vna is not None:
        ifbw = library.field(vna, "ifbw")
        if isinstance(ifbw, FrequencyRange) and not ifbw.start <= sweep.if_bandwidth <= ifbw.stop:
            error(f"IFBW de {format_frequency(sweep.if_bandwidth)} fuera del rango de «{vna.id}» ({ifbw})")
        power = library.field(vna, "potencia_salida_dbm")
        if isinstance(power, NumberRange) and not power.low <= sweep.power_dbm <= power.high:
            error(f"Potencia de {sweep.power_dbm:g} dBm fuera del rango de «{vna.id}» ({power} dBm)")

    # uncertainty of the traces: data file of the VNA unit
    if vna is not None and procedure.uncertainty.active:
        if not vna.uncertainty_file:
            warning(f"El VNA «{vna.id}» no tiene fichero de incertidumbres: los resultados no tendrán incertidumbre", "ensayo.incertidumbre")
        else:
            for _severity, message in library.uncertainty_problems(vna):
                warning(f"Incertidumbre de «{vna.id}»: {message}", "ensayo.incertidumbre")
            try:
                covered = library.uncertainty_engine(vna).frequency_range_hz
            except UncertaintyCalculationError:
                covered = None
            if covered and frequency_plan is not None and not (covered[0] <= frequency_plan.start and frequency_plan.stop <= covered[1]):
                warning(
                    f"El fichero de incertidumbres de «{vna.id}» cubre {FrequencyRange(*covered)}: fuera de ese rango no habrá incertidumbre",
                    "ensayo.incertidumbre",
                )
            if algorithm == "vna_transmision":
                warning(
                    "Incertidumbre con normalización de transmisión: el fichero del VNA da la de una calibración completa de 2 puertos",
                    "ensayo.incertidumbre",
                )

    # pass / fail: S2P specifications of the model of the EUT, or the nominal values of a coupler
    specs: list[tuple[SpecFile, Path]] = []
    coupler_spec = None
    if dut is not None and algorithm == "vna_acoplador":
        values = coupler_values(library, procedure, dut)
        coupler_spec = CouplerSpecification.from_fields(values, values[TOLERANCES_KEY], library.frequency_range_of(dut).range)
        ignored = template_coupler_values(procedure)
        if ignored:
            warning(
                f"La plantilla da valores de la especificación del acoplador ({', '.join(ignored)}): desde 0.18 solo añade "
                "tolerancias sobre los valores extremos; se usan los del modelo o los propios del equipo",
                "ensayo.criterios",
            )
        coupler_spec.origin = dict(values[ORIGIN_KEY])
        coupler_spec.manufacturer = manufacturer_values(library, dut)
        for problem in coupler_spec.problems:
            warning(f"Especificación del acoplador «{dut.id}»: {problem}", "ensayo.especificacion")
        if coupler_spec.empty:
            warning(f"«{dut.id}» no tiene especificación de acoplador (modelo, grupo ni plantilla): el ensayo no dará veredicto", "ensayo.especificacion")
            coupler_spec = None
    elif dut is not None and algorithm != "vna_lisn":  # a LISN: its impedance curve (procedures/lisn_spec.py)
        for spec, path in library.specifications_of(dut):
            try:
                data = read_touchstone(path)
            except TouchstoneError as exc:
                error(f"Especificación «{spec.name}» del modelo de «{dut.id}»: {exc}", "ensayo.especificacion")
                continue
            measured = [p for p in spec.parameters if p in procedure.traces]
            missing = [p for p in spec.parameters if p not in procedure.traces]
            beyond = [p for p in spec.parameters if int(p[1]) > data.n_ports or int(p[2]) > data.n_ports]
            if beyond:
                error(f"Especificación «{spec.name}»: {', '.join(beyond)} no está en el fichero", "ensayo.especificacion")
                continue
            if missing and algorithm == "vna_transmision":
                if not measured:
                    warning(f"Especificación «{spec.name}»: no se evalúa (el ensayo de transmisión solo mide S21)", "ensayo.especificacion")
                    continue
                warning(f"Especificación «{spec.name}»: solo se evalúa {', '.join(measured)} (el ensayo de transmisión solo mide S21)", "ensayo.especificacion")
                spec = spec.model_copy(update={"parameters": measured})
            elif missing:
                error(f"Especificación «{spec.name}»: {', '.join(missing)} no lo mide la plantilla", "ensayo.especificacion")
            if frequency_plan is not None:
                overlap = data.frequency_range.intersect(frequency_plan.range)
                if overlap is None:
                    warning(f"Especificación «{spec.name}» ({data.frequency_range}) fuera de las frecuencias del setup: no se evaluará", "ensayo.especificacion")
                elif not data.frequency_range.contains(frequency_plan.range):
                    warning(f"Especificación «{spec.name}»: solo se evalúa en {overlap}", "ensayo.especificacion")
            specs.append((spec, path))
    cable_spec = None
    delay = None
    attenuator_spec = None
    dut_category = library.category_id_of(dut) if dut is not None else None
    if dut is not None and algorithm == "vna_2_puertos" and dut_category == ATTENUATOR_CATEGORY:
        # an attenuator (0.19): its specification by bands, like a coupler; the group delay is a characterization
        values = attenuator_values(library, procedure, dut)
        attenuator_spec = AttenuatorSpecification.from_fields(values, values[TOLERANCES_KEY], library.frequency_range_of(dut).range)
        attenuator_spec.origin = dict(values[ORIGIN_KEY])
        attenuator_spec.manufacturer = manufacturer_values(library, dut, ATTENUATOR_FIELDS)
        for problem in attenuator_spec.problems:
            warning(f"Especificación del atenuador «{dut.id}»: {problem}", "ensayo.especificacion")
        if attenuator_spec.empty:
            warning(f"«{dut.id}» no tiene especificación de atenuador (modelo ni grupo): el ensayo no dará veredicto", "ensayo.especificacion")
            attenuator_spec = None
    probe_spec = None
    jig_spec = None
    jig = None
    if dut is not None and algorithm == "vna_2_puertos" and dut_category == JIG_CATEGORY:
        # a JIG (0.21): the VSWR of its ports and the insertion loss of its thru, by bands
        jig_spec = jig_values(library, dut, procedure.jig_criteria)
        for problem in jig_spec.problems:
            warning(f"Especificación del JIG «{dut.id}»: {problem}", "ensayo.especificacion")
        if jig_spec.empty:
            warning(f"«{dut.id}» no tiene especificación de JIG (modelo ni grupo): el ensayo no dará veredicto", "ensayo.especificacion")
            jig_spec = None
    if algorithm == "vna_sonda_corriente":
        jig_ids = effective.ids_for(JIG_ROLE)
        jig = library.unit(jig_ids[0]) if jig_ids else None
        if jig is None:
            error(f"El hardware setup «{setup.name}» no tiene JIG asignado", "ensayo.jig")
        else:
            jig_spec = jig_values(library, jig)
            if jig_spec.vswr_max is None:  # its VSWR is what is checked before the probe (0.22)
                warning(f"El JIG «{jig.id}» no declara VSWR máximo: su comprobación solo guarda las trazas", "ensayo.jig")
        if dut is not None:
            if dut_category != PROBE_CATEGORY:
                error(f"«{dut.id}» no es una sonda de corriente: el ensayo de sonda en su JIG es de sondas", "ensayo.eut")
            probe_spec = probe_specification(library, procedure, dut)
            for problem in probe_spec.problems:
                warning(f"Especificación de la sonda «{dut.id}»: {problem}", "ensayo.especificacion")
            reference = library.field(dut, "jig_referencia")
            if jig is not None and reference and jig.model_id != reference:
                wanted = library.models.get(str(reference))
                error(
                    f"«{dut.id}» se calibra en el JIG «{wanted.display_name if wanted else reference}» y el setup «{setup.name}» "
                    f"tiene «{jig.id}» ({library.identity_of(jig)[2]})",
                    "ensayo.jig",
                )
            if jig is not None:
                outer, room = library.field(dut, "diametro_exterior_mm"), library.field(jig, "ventana_max_sonda_mm")
                if outer is not None and room is not None and float(outer) > float(room):  # 0.22: a warning of the hardware setup
                    warning(
                        f"La sonda «{dut.id}» (diámetro exterior {float(outer):g} mm) no cabe en el JIG «{jig.id}» del hardware setup "
                        f"«{setup.name}» (diámetro máximo de sonda {float(room):g} mm)",
                        "ensayo.sonda",
                    )
    if dut is not None and algorithm in ("vna_2_puertos", "vna_transmision") and dut_category not in (ATTENUATOR_CATEGORY, JIG_CATEGORY):
        delay = cable_delay({key: library.field(dut, key) for key in DELAY_FIELDS})
        for problem in delay.problems if delay is not None else []:
            warning(f"Retardo nominal de «{dut.id}»: {problem}", "ensayo.retardo")
        tolerances = cable_tolerances(procedure, dut)
        cable_spec = cable_specification(
            {key: library.field(dut, key) for key in CABLE_FIELDS},
            tolerances.insertion_loss_db,
            tolerances.vswr_pct,
            library.frequency_range_of(dut).range,
            tolerances.vswr_on,
            insertion_loss_tolerance_unit=tolerances.insertion_loss_unit,
            delay=delay,
            delay_tolerance=tolerances.group_delay,
            delay_tolerance_unit=tolerances.group_delay_unit,
        )
        if cable_spec is not None:
            for problem in cable_spec.problems:
                warning(f"Especificación del cable «{dut.id}»: {problem}", "ensayo.especificacion")
            if not (cable_spec.has_attenuation or cable_spec.has_return_loss or cable_spec.has_delay):
                cable_spec = None
            elif not tolerances.given:
                warning(
                    "La plantilla no fija las tolerancias del cable: los límites son los valores nominales (A(f) y el VSWR del cable)",
                    "ensayo.especificacion",
                )
            if cable_spec is not None and algorithm == "vna_transmision" and cable_spec.has_return_loss:
                warning("Especificación del cable: no se evalúan las pérdidas de retorno (el ensayo de transmisión solo mide S21)", "ensayo.especificacion")
    if dut is not None and algorithm in ("vna_2_puertos", "vna_transmision"):  # a cable or an attenuator
        impedance = library.field(dut, "impedancia_nominal_ohm")
        reference = library.field(vna, "impedancia_ref_ohm") if vna is not None else None
        if impedance is not None and reference is not None:
            tolerance = float(library.field(dut, "tolerancia_impedancia_ohm") or 0.0)
            if abs(float(impedance) - float(reference)) > tolerance + 1e-9:
                warning(
                    f"«{dut.id}» es de {float(impedance):g} Ω y el VNA mide con {float(reference):g} Ω: las pérdidas de retorno "
                    "medidas incluyen el desajuste de impedancias",
                    "ensayo.impedancia",
                )
    antenna = None
    if algorithm == "vna_antena" and procedure.antenna is not None:
        antenna = prepare_antenna(library, procedure.antenna, effective, dut, frequency_plan.range if frequency_plan else None, error, warning)
    lisn = None
    if algorithm == "vna_lisn" and procedure.lisn is not None:  # a LISN (0.24): each line, with respect to ground
        if dut is not None and dut_category != "lisn":
            error(f"«{dut.id}» no es una LISN: el ensayo de LISN es de redes artificiales", "ensayo.eut")
        planes = len(design.planes) if design is not None else (len(template.paths) if template is not None else 1)
        lisn = prepare_lisn(library, procedure.lisn, effective, dut, planes, error, warning)
        base = measurements[0] if measurements else PlannedMeasurement("DUT", [])
        measurements = [PlannedMeasurement(m.name, list(base.dut_ports), base.expanded, lisn=m) for m in lisn.measurements]
    return RunPlan(
        procedure, effective, template, analysis, design, vna, dut, dut_role, frequency_plan, specs, measurements, issues, expanded,
        coupler_spec, cable_spec, delay, attenuator_spec, dut_category, probe_spec, jig_spec, jig, antenna, lisn,
    )


@dataclass
class SetupMatch:
    """A hardware setup for a test template (and an EUT): whether it fits and, if it fits, whether it can be used now."""

    setup: ConfiguredSetup
    compatible: bool
    reasons: list[str] = field(default_factory=list)  # why it does not fit: algorithm, connectors, range of the test
    problems: list[str] = field(default_factory=list)  # what prevents using it now: calibrations, coverage…
    plan: RunPlan | None = None
    preferred: bool = False

    @property
    def usable(self) -> bool:
        return self.compatible and not self.problems


def _families_fit(admitted: str, families: list[str]) -> bool:
    """A connector family admitted by a plane fits one of the families of a group (the same interface or mechanically)."""
    admitted = interface_family(admitted)
    for family in families:
        family = interface_family(family)
        if family == admitted or any(admitted in group and family in group for group in MECHANICAL_GROUPS):
            return True
    return False


def _probe_setup_reasons(library: Library, group, expanded: ExpandedSetup) -> list[str]:
    """Why a setup does not fit a group of current probes (0.21): its JIG is not the reference one of the group, or
    the output of the probe (a connector of the group) does not reach the plane of P2: directly or through the first
    transition of the setup on that output (the adapter that takes it)."""
    reasons = []
    reference = group.values.get("jig_referencia")
    jig_ids = expanded.setup.ids_for(JIG_ROLE)
    jig = library.unit(jig_ids[0]) if jig_ids else None
    if reference and (jig is None or jig.model_id != reference):
        wanted = library.models.get(str(reference))
        have = f"«{jig.id}» ({library.identity_of(jig)[2]})" if jig is not None else "ningún JIG"
        reasons.append(f"Tiene {have} y el grupo «{group.name}» se calibra en el JIG «{wanted.display_name if wanted else reference}»")
    if not group.connectors or len(expanded.paths) < 2:
        return reasons
    families = list(group.connectors)
    names = ", ".join(FAMILIES.get(f, f) for f in families)
    dut_role = dut_role_of(expanded.template)
    ports = default_dut_ports(library, None, expanded.template.roles.get(dut_role) if dut_role else None)
    items = expanded.setup.transitions.get(ports[0], []) if ports else []
    first = library.unit(items[0].equipment) if items else None
    if first is not None:  # the probe reaches its plane through the adapters of the setup: the first one takes it
        ends = [library.port_connector(first, port.name) for port in library.ports_of(first)]
        if not any(end is not None and _families_fit(end.family, families) for end in ends):
            reasons.append(f"La transición «{first.id}» de la salida de la sonda no tiene conector {names}")
        return reasons
    plane = expanded.paths[1]
    admitted = plane.dut_connector
    if admitted is not None and admitted.coaxial and not _families_fit(admitted.family, families):
        reasons.append(f"{plane.plane} admite {admitted.label()} y el grupo «{group.name}» es de {names}: añada una transición en la salida de la sonda")
    return reasons


def compatible_setups(
    library: Library, procedure: ProcedureTemplate, eut: Equipment | str | None = None, today: date | None = None
) -> list[SetupMatch]:
    """The hardware setups of the algorithm of a template, compatible first (the preferred one first).

    With an EUT, each setup is checked with it (connectors and genders of its ports, range of the test). Without
    one, with the group of the template: the connector families of the group against those of the planes, and the
    range of the test (or of the group) against the frequencies of the setup.
    """
    matches: list[SetupMatch] = []
    group = library.groups.get(procedure.group_id or "")
    for setup in library.setups.values():
        if not setup_suits(library, procedure.algorithm, setup):
            continue
        if eut is not None:
            plan = prepare_run(library, procedure, today, setup, eut)
            errors = [i for i in plan.issues if i.severity is Severity.ERROR]
            reasons = [i.message for i in errors if i.code in COMPATIBILITY_CODES]
            problems = [i.message for i in errors if i.code not in COMPATIBILITY_CODES and not i.code.startswith(("ensayo.eut", "ensayo.grupo"))]
            matches.append(SetupMatch(setup, not reasons, reasons, problems, plan, setup.id == procedure.setup_id))
            continue
        analysis = analyze_setup(setup, library, today)
        reasons, problems = [], [i.message for i in analysis.issues if i.severity is Severity.ERROR]
        plan_range = analysis.frequency_plan.range if analysis.frequency_plan is not None else None
        expanded = analysis.expanded
        if procedure.algorithm == "vna_sonda_corriente" and group is not None and expanded is not None:
            reasons += _probe_setup_reasons(library, group, expanded)
        elif group is not None and group.connectors and expanded is not None:
            for path in expanded.paths:
                connector = path.dut_connector
                if connector is not None and connector.coaxial and not _families_fit(connector.family, group.connectors):
                    reasons.append(f"{path.plane} admite {connector.label()} y el grupo «{group.name}» es de {', '.join(FAMILIES.get(f, f) for f in group.connectors)}")
        if plan_range is not None:
            if procedure.test_range is not None and not plan_range.contains(procedure.test_range):
                reasons.append(f"Sus frecuencias ({plan_range}) no cubren el rango de ensayo de la plantilla ({procedure.test_range})")
            elif procedure.test_range is None and group is not None:
                nominal = library.groups[group.id].values.get("rango_frecuencia")
                try:
                    group_range = FrequencyRange.parse(nominal) if nominal is not None else None
                except ValueError:
                    group_range = None
                if group_range is not None and group_range.intersect(plan_range) is None:
                    reasons.append(f"Sus frecuencias ({plan_range}) quedan fuera del rango del grupo ({group_range})")
        matches.append(SetupMatch(setup, not reasons, reasons, problems, None, setup.id == procedure.setup_id))
    return sorted(matches, key=lambda m: (not m.compatible, not m.preferred, bool(m.problems), m.setup.name))


@dataclass
class RunResult:
    record: TestRecord
    frequencies: np.ndarray | None = None
    data: dict[str, np.ndarray] = field(default_factory=dict)  # name → complex (points, n, n)
    files: list[Path] = field(default_factory=list)
    spec_results: list[tuple[str, SpecResult]] = field(default_factory=list)  # (data set, result)
    uncertainty: dict[str, dict[str, TraceUncertainty]] = field(default_factory=dict)  # data set → trace → U
    impedance: dict[str, ImpedanceUncertainty] = field(default_factory=dict)  # data set → U of Z (impedance measurement)
    antenna: AntennaResults | None = None  # an antenna (0.23): its factor and its budget
    lisn: LisnResults | None = None  # a LISN (0.24): the impedance, the division factor and the isolation of each line

    @property
    def status(self) -> str:
        return self.record.status


class ProcedureRunner:
    """Runs a test template: launching it creates the test record in ``folder``.

    ``run()`` blocks; ``stop()`` may be called from another thread. The
    record is created when the run starts (default name: EUT and date). With
    a ``service`` the test goes to its folder (``ensayos/`` of the service)
    and its EUT is that of the service; ``setup`` is the hardware setup chosen
    among those compatible (by default, the one the template prefers) or the
    copy kept by a test, to repeat it with the same configuration. Without a
    service the default folder is ``ensayos/`` of the library.
    """

    def __init__(
        self,
        library: Library,
        procedure: ProcedureTemplate,
        operator: Operator | None = None,
        listener: RunListener | None = None,
        operator_name: str | None = None,
        today: date | None = None,
        seed: int | None = None,
        folder: Path | None = None,
        name: str | None = None,
        setup: ConfiguredSetup | str | None = None,
        eut: Equipment | str | None = None,
        service: Service | None = None,
        repetition: dict | None = None,
    ):
        self.library = library
        self.procedure = procedure
        self.setup_choice = setup
        self.repetition = repetition  # a repetition: {"ensayo": the repeated test, "avisos": newer versions of its template or setup}
        self.service = service
        self.eut_choice = eut if eut is not None else (service.eut if service is not None else None)
        if folder is None and service is not None and service.tests_folder is not None:
            folder = service.tests_folder
        self.operator = operator or AutoOperator()
        self.listener = listener or RunListener()
        self.operator_name = operator_name
        self.today = today
        self.seed = seed
        self.folder = folder
        self.name = name
        self.plan: RunPlan | None = None
        self.vna: VectorNetworkAnalyzer | None = None
        self.result: RunResult | None = None
        self._stop = threading.Event()
        self._log_lines: list[str] = []
        self._verification_failed = False
        self._jig_data: tuple[np.ndarray, np.ndarray] | None = None  # the JIG alone (a current probe, 0.21)
        self._jig_entry: dict | None = None

    # ── control ────────────────────────────────────────────────────────────
    def stop(self) -> None:
        self._stop.set()

    def _check_stop(self) -> None:
        if self._stop.is_set():
            raise RunAborted("Ensayo detenido por el operador")

    def _log(self, message: str, level: str = "info") -> None:
        self._log_lines.append(f"{datetime.now():%H:%M:%S}  [{level}] {message}")
        self.listener.log(level, message)

    def _ask(
        self,
        title: str,
        message: str,
        kind: str = "conectar",
        details: list[str] | None = None,
        image: str | None = None,
        simulate: Callable[[DummyVna], None] | None = None,
        step: str = "",
        measurement: str | None = None,
    ) -> bool:
        self._check_stop()
        prompt = PromptRequest(title, message, kind, list(details or []), step, image, measurement)
        self._log(f"Operador: {title} — {message}", "operador")
        accepted = self.operator.request(prompt)
        self._check_stop()
        if not accepted and kind == "conectar":
            raise RunAborted(f"Cancelado por el operador en «{title}»")
        if accepted and simulate is not None and isinstance(self.vna, DummyVna):
            simulate(self.vna)
        return accepted

    # ── run ────────────────────────────────────────────────────────────────
    completed_text = "Ensayo completado"

    def steps(self) -> list[str]:
        return list(run_steps(self.procedure.algorithm))

    def _end_time(self) -> datetime:
        """End of the test: now (an import gives the time of its measurement)."""
        return datetime.now()

    @property
    def eut_id(self) -> str | None:
        choice = self.eut_choice
        return choice.id if isinstance(choice, Equipment) else (choice or self.procedure.eut_id)

    def _new_record(self) -> TestRecord:
        name = self.name or f"{self.eut_id or self.procedure.id} {datetime.now():%Y-%m-%d %H%M%S}"
        record = self.library.new_test_record(self.folder or self.library.tests_folder, name, self.procedure, self.operator_name)
        record.conditions = {"estado": "pendiente"}  # until the workbook of the TPH probe is loaded
        if self.service is not None:
            record.service = self.service.reference
        if self.repetition:
            record.repetition = dict(self.repetition)
        return record

    def run(self) -> RunResult:
        record = self._new_record()
        self.result = RunResult(record=record)
        setup_id = self.setup_choice.id if isinstance(self.setup_choice, ConfiguredSetup) else (self.setup_choice or self.procedure.setup_id)
        service = f", servicio {self.service.reference}" if self.service is not None else ""
        self._log(f"Ensayo {record.id}: plantilla «{self.procedure.name}», setup «{setup_id}», EUT «{self.eut_id}»{service}")
        if self.repetition:
            self._log(f"Repetición del ensayo {self.repetition.get('ensayo')} con su configuración (plantilla y hardware setup guardados)")
            for notice in self.repetition.get("avisos", []):
                self._log(notice, "aviso")
        current = None
        try:
            for key in self.steps():
                self._check_stop()
                current = key
                self.listener.step_changed(key, "en_curso")
                self._log(f"── {STEPS[key]}")
                status, detail = getattr(self, f"_step_{key}")()
                self._finish_step(key, status, detail)
                current = None
            record.status = "verificacion_fallida" if self._verification_failed else "completado"
            record.message = self.completed_text + (" con la verificación de la calibración fuera de tolerancia" if self._verification_failed else "")
            if record.verdict and record.verdict != "SIN_ESPECIFICACIONES":
                record.message += f" — {VERDICTS[record.verdict].upper()}"
            if is_pending(record):
                record.message += PENDING_NOTE
        except RunAborted as exc:
            record.status, record.message = "abortado", str(exc)
            if current:
                self._finish_step(current, "abortado", str(exc))
            self._log(str(exc), "aviso")
        except (StepError, InstrumentError, OSError, ValueError, LibraryError) as exc:
            record.status, record.message = "error", str(exc)
            if current:
                self._finish_step(current, "error", str(exc))
            self._log(str(exc), "error")
        finally:
            self._close_instrument()
            record.finished = self._end_time()
            self._save_record()
            self._update_service()
        self._log(f"Fin del ensayo: {record.status_name}")
        return self.result

    def _update_service(self) -> None:
        """A test in an open service puts it «en curso»."""
        service = self.service
        if service is None or service.status != "abierto" or self.result is None or self.result.record.status == "error":
            return
        service.status = "en_curso"
        try:
            self.library.save_service(service)
        except OSError as exc:
            self._log(f"No se puede guardar el servicio {service.reference}: {exc}", "aviso")

    def _finish_step(self, key: str, status: str, detail: str) -> None:
        assert self.result is not None
        self.result.record.steps.append(StepRecord(key=key, name=STEPS[key], status=status, detail=detail, finished=datetime.now()))
        self.listener.step_changed(key, status, detail)
        if detail:
            self._log(f"{STEPS[key]}: {detail}", "error" if status == "error" else "info")

    # ── steps ──────────────────────────────────────────────────────────────
    def _step_validacion(self) -> tuple[str, str]:
        record = self.result.record  # type: ignore[union-attr]
        plan = prepare_run(self.library, self.procedure, self.today, self.setup_choice, self.eut_choice)
        self.plan = plan
        warnings = [i for i in plan.issues if i.severity is Severity.WARNING]
        for issue in plan.issues:
            self._log(issue.message, "error" if issue.severity is Severity.ERROR else "aviso")
        if not plan.ok:
            errors = [i.message for i in plan.issues if i.severity is Severity.ERROR]
            raise StepError(f"No se puede ejecutar: {errors[0]}" + (f" (y {len(errors) - 1} errores más)" if len(errors) > 1 else ""))
        assert plan.setup is not None and plan.expanded is not None
        setup = plan.setup
        record.setup = {
            "id": setup.id,
            "nombre": setup.name,
            "plantilla": setup.template,
            "rango_requerido": setup.required_range.to_yaml(),
            "frecuencias": setup.frequencies.model_dump(by_alias=True, exclude_none=True, mode="json"),
            "caminos": {key: [item.to_yaml() for item in items] for key, items in setup.paths.items()},
            "conectores_dut_admitidos": plan.expanded.dut_connectors_text(),
        }
        record.paths = [path.to_record(self.library) for path in plan.expanded.paths]
        record.equipment = [self._equipment_entry(role, eq_id) for role, eq_id in self._assigned()]
        if plan.dut is not None:
            record.dut = self._equipment_entry(plan.dut_role or "dut", plan.dut.id)
            record.dut["puertos_medidos"] = {m.name: m.dut_ports[: len(plan.expanded.paths)] for m in plan.measurements}
        if plan.frequency_plan is not None:
            record.frequency_range = [format_frequency(plan.frequency_plan.start, decimal="."), format_frequency(plan.frequency_plan.stop, decimal=".")]
        self._write_snapshots()
        detail = "Plantilla, hardware setup y EUT compatibles"
        if warnings:
            detail += f" ({len(warnings)} avisos)"
        return ("aviso" if warnings else "ok"), detail

    def _write_snapshots(self) -> None:
        """The test template and the hardware setup as launched, as YAML files of the test."""
        assert self.plan is not None and self.plan.setup is not None and self.result is not None
        record = self.result.record
        if record.folder is None:
            return
        setup = {
            "formato": "calelektra/hardware_setup_ensayo@0.4",
            "ensayo": record.id,
            "setup": self.plan.setup.to_yaml_dict(),  # with the EUT of the template in its role
            "plantilla_setup": self.plan.template.model_dump(by_alias=True, exclude_none=True, mode="json") if self.plan.template else None,
            "caminos": record.paths,  # each path resolved: equipment in order, orientation, connectors, plane
            "conectores_dut_admitidos": record.setup.get("conectores_dut_admitidos"),
            "equipos": record.equipment,
        }
        for name, data, title in (
            (SETUP_SNAPSHOT, setup, "Hardware setup del ensayo, tal como se lanzó"),
            (TEMPLATE_SNAPSHOT, self.procedure.to_yaml_dict(), "Plantilla de ensayo, tal como se lanzó"),
        ):
            dump_yaml(data, record.folder / name, header=f"{title} — ensayo {record.id}")
            if name not in record.files:
                record.files.append(name)

    def _assigned(self) -> list[tuple[str, str]]:
        """Roles and equipment of the setup, the equipment of the paths included (in their order), and the
        transitions of the free ports of the EUT in any of its measurements."""
        assert self.plan is not None and self.plan.expanded is not None
        expanded = self.plan.expanded
        pairs = []
        for role in expanded.template.roles:
            for equipment_id in expanded.setup.ids_for(role):
                pairs.append((role, equipment_id))
        for measurement in self.plan.measurements:
            for termination in measurement.expanded.terminations if measurement.expanded else []:
                for element in termination.elements:
                    if (element.role, element.equipment_id) not in pairs:
                        pairs.append((element.role, element.equipment_id))
        return pairs

    def _equipment_entry(self, role: str, equipment_id: str) -> dict:
        eq = self.library.unit(equipment_id)
        assert eq is not None
        manufacturer, designation, shown = self.library.identity_of(eq)
        entry: dict = {"rol": role, "id": eq.id, "modelo": shown}
        category = self.library.category_id_of(eq)
        if category:
            entry["categoria"] = category
        if eq.reference:
            entry["referencia"] = eq.reference
        if eq.name:
            entry["denominacion"] = eq.name
        if manufacturer or designation:
            entry["fabricante"], entry["designacion"] = manufacturer, designation
        group = self.library.group_of(eq)
        if group is not None:
            entry["grupo"] = group.id
        expanded = self.plan.expanded if self.plan is not None else None
        if expanded is not None and role in expanded.template.roles:
            entry["rol_nombre"] = expanded.template.roles[role].display(role)
            path = expanded.path_of_role(role)
            if path is not None:
                entry["camino"] = path.key
                entry["posicion"] = next(e.index for e in path.elements if e.role == role)
        if eq.serial_number:
            entry["numero_serie"] = eq.serial_number
        if eq.calibration is not None:
            entry["certificado"] = eq.calibration.certificate
            if eq.calibration.due:
                entry["calibracion_vence"] = eq.calibration.due.isoformat()
        if eq.s_parameters is not None:
            entry["datos_s"] = {"fichero": Path(eq.s_parameters.file).name, "referencia": eq.s_parameters.reference}
        fields = self.library.fields_of(eq)
        values = {key: resolved.text for key, resolved in fields.items() if resolved.value is not None and resolved.spec.group in ("RF", "Conectores", "Calibración", "General")}
        if values:
            entry["campos"] = values
        return entry

    def _step_conexion(self) -> tuple[str, str]:
        assert self.plan is not None and self.plan.vna is not None
        vna_eq = self.plan.vna
        self.vna = open_vna(vna_eq, self.library, seed=self.seed)
        self.vna.connect()
        identity = self.vna.identify()
        record = self.result.record  # type: ignore[union-attr]
        record.simulated = self.vna.simulated
        record.instrument = {
            "vna": vna_eq.id,
            "identificacion": identity,
            "driver": driver_description(vna_eq, self.library),
            "simulado": self.vna.simulated,
        }
        if self.vna.simulated:
            self._log("VNA SIMULADO: los resultados no son una medida real", "aviso")
        return "ok", f"{identity}" + (" (simulado)" if self.vna.simulated else "")

    def _trace_settings(self) -> dict[str, dict]:
        """Display smoothing of each line, RL and TL (the IFBW and the averaging are those of all the traces)."""
        return smoothing_record(self.procedure)

    def _step_configuracion(self) -> tuple[str, str]:
        assert self.plan is not None and self.vna is not None and self.plan.frequency_plan is not None
        sweep = self.procedure.sweep
        plan = self.plan.frequency_plan
        self.vna.preset()
        self.vna.set_if_bandwidth(sweep.if_bandwidth)
        self.vna.set_power(sweep.power_dbm)
        self.vna.set_averaging(sweep.averages)
        if plan.mode == "lista":
            self.vna.configure_frequency_list(plan.frequencies)  # segmented sweep on the ZNB, with the IFBW and power above
        else:
            self.vna.configure_sweep(plan.start, plan.stop, plan.points, "logaritmico" if plan.mode == "logaritmico" else "lineal")
        record = self.result.record  # type: ignore[union-attr]
        record.sweep = {
            "modo": plan.mode,
            "inicio": format_frequency(plan.start, decimal="."),
            "fin": format_frequency(plan.stop, decimal="."),
            "puntos": plan.points,
            "ifbw": format_frequency(sweep.if_bandwidth, decimal="."),
            "potencia_dbm": sweep.power_dbm,
            "promedios": sweep.averages,
            "suavizado_activo": sweep.smoothing_enabled,
        }
        if plan.mode == "lineal" and plan.points > 1:
            record.sweep["paso"] = format_frequency(plan.frequencies[1] - plan.frequencies[0], decimal=".")
        if plan.list_path is not None and record.folder is not None:
            record.sweep["lista"] = self._keep_file(plan.list_path, "listas")
        if sweep.smoothing_enabled and sweep.lines:
            record.sweep["suavizado_lineas"] = self._trace_settings()
        text = plan.describe() + f", IFBW {format_frequency(sweep.if_bandwidth)}, {sweep.power_dbm:g} dBm"
        if sweep.averages > 1:
            text += f", {sweep.averages} promedios"
        if not sweep.smoothing_enabled:
            text += " (visualización sin suavizado)"
        return "ok", text

    def _plane_text(self, plane: PlaneInfo) -> str:
        if plane.endpoint is None or plane.endpoint.equipment is None:
            return plane.name
        eq = plane.endpoint.equipment
        connector = f", {plane.connector.label()}" if plane.connector else ""
        if self.plan and self.plan.vna is not None and eq.id == self.plan.vna.id:
            return f"{plane.name} (puerto {plane.endpoint.endpoint.port} del VNA{connector})"
        return f"{plane.name} (extremo {plane.endpoint.endpoint.port} de «{eq.id}»{connector})"

    def _standard_text(self, standard: str, plane: PlaneInfo) -> str:
        name = STANDARD_NAMES[standard]
        connector = plane.connector
        if connector is not None and not connector.coaxial and standard in OUTLET_STANDARDS:  # the pins of a LISN adapter (0.24)
            return f"{name} en la forma de la toma, {OUTLET_STANDARDS[standard]},"
        if connector is None or connector.gender == "sin_genero":
            return name
        return f"{name} {GENDERS[connector.mating_gender()]}"

    def _step_calibracion(self) -> tuple[str, str]:
        assert self.plan is not None and self.vna is not None
        record = self.result.record  # type: ignore[union-attr]
        if self.procedure.calibration.method == "existente":
            status = self.vna.calibration_status()
            record.calibration = {"metodo": "existente", "estado_vna": status}
            if status not in ("CAL", "CAI"):
                raise StepError(f"El VNA no tiene una calibración válida activa ({CALIBRATION_STATUS.get(status, status)})")
            return "ok", f"Se usa la calibración activa del VNA ({CALIBRATION_STATUS[status]})"
        design = self.plan.design
        assert design is not None and design.method is not None
        method, ports = design.method, design.ports
        planes = {plane.vna_port: plane for plane in design.planes}
        kit = design.kit
        kit_text = f"kit «{kit.id}»" + (f" ({design.kit_name})" if design.kit_name else "") if kit else "kit seleccionado en el VNA"
        self._log(f"{design.reason}")
        if method == "normalizacion":
            kit_text = "through"
            self.vna.begin_calibration(method, ports, design.connectors)
        else:
            self.vna.begin_calibration(method, ports, design.connectors, design.kit_name, design.kit_family, design.kit_label)
        steps = calibration_plan(method, ports)
        for index, (standard, standard_ports) in enumerate(steps, start=1):
            self._check_stop()
            self.listener.progress(index / (len(steps) + 1), f"Estándar {index}/{len(steps)}")
            if standard in ("OPEN", "SHORT", "MATCH"):
                plane = planes[standard_ports[0]]
                title = f"Calibración {method} — {index}/{len(steps)}: {STANDARD_NAMES[standard]} en {plane.name}"
                message = f"Conecte el estándar {self._standard_text(standard, plane)} del {kit_text} en el plano {self._plane_text(plane)}."
                simulate = lambda vna, s=standard, p=standard_ports[0]: vna.connect_standard(s, p)  # noqa: E731
            elif standard == "THROUGH" and method == "normalizacion":
                a, b = planes[standard_ports[0]], planes[standard_ports[1]]
                title, message, simulate = self._normalization_through(a, b, standard_ports)
            elif standard == "THROUGH":
                a, b = planes[standard_ports[0]], planes[standard_ports[1]]
                title = f"Calibración {method} — {index}/{len(steps)}: through plano"
                message = f"Una directamente los planos {self._plane_text(a)} y {self._plane_text(b)} (through plano, sin adaptador)."
                simulate = lambda vna, p=standard_ports: vna.connect_through(p)  # noqa: E731
            else:
                a, b = planes[standard_ports[0]], planes[standard_ports[1]]
                adapter = self._through_adapter_text(a.connector, b.connector)
                title = f"Calibración {method} — {index}/{len(steps)}: through desconocido"
                message = (
                    f"Conecte un through desconocido entre {self._plane_text(a)} y {self._plane_text(b)}: "
                    f"{adapter}. Debe ser recíproco y eléctricamente corto."
                )
                simulate = lambda vna, p=standard_ports: vna.connect_through(p, model=unknown_through_model(), label="adaptador (through desconocido)")  # noqa: E731
            self._ask(title, message, image=STANDARD_IMAGES[standard], simulate=simulate, step="calibracion")
            self.vna.acquire_standard(standard, standard_ports)
            self._log(f"Adquirido: {STANDARD_NAMES[standard]} en {'-'.join(f'P{p}' for p in standard_ports)}")
        self.vna.apply_calibration()
        status = self.vna.calibration_status()
        if status not in ("CAL", "CAI"):
            raise StepError(f"La calibración no ha quedado activa en el VNA ({CALIBRATION_STATUS.get(status, status)})")
        record.calibration = {
            "metodo": method,
            "motivo": design.reason,
            "puertos": list(ports),
            "planos": {plane.name: (plane.connector.label() if plane.connector else "—") for plane in design.planes},
            "kit": kit.id if kit and method != "normalizacion" else None,
            "kit_en_vna": design.kit_name if method != "normalizacion" else None,
            "etiqueta_kit_vna": design.kit_label if method != "normalizacion" else None,
            "certificado_kit": kit.calibration.certificate if kit and kit.calibration and method != "normalizacion" else None,
            "through": design.through.id if design.through else None,
            "estado_vna": status,
            "fecha": datetime.now().isoformat(timespec="seconds"),
        }
        record.calibration = {key: value for key, value in record.calibration.items() if value is not None or key == "kit"}
        if self.procedure.calibration.save_on_vna:
            name = self.procedure.calibration.vna_cal_name.format(ensayo=record.id, setup=self.plan.setup.id if self.plan.setup else "")
            self.vna.save_calibration(name)
            record.calibration["guardada_en_vna"] = name
        return "ok", f"{method_name(method)} en {', '.join(f'P{p}' for p in ports)} ({CALIBRATION_STATUS[status]})"

    def _normalization_through(self, a: PlaneInfo, b: PlaneInfo, ports: tuple[int, ...]) -> tuple[str, str, Callable[[DummyVna], None]]:
        """Request and simulation of the through of a transmission normalization."""
        design = self.plan.design if self.plan else None
        through = design.through if design else None
        if through is None:
            title = "Normalización de transmisión: through plano"
            message = f"Una directamente los planos {self._plane_text(a)} y {self._plane_text(b)} (through plano, sin adaptador)."
            return title, message, lambda vna: vna.connect_through(ports)
        title = f"Normalización de transmisión: through «{through.id}»"
        message = (
            f"Conecte el through de normalización «{through.id}» entre {self._plane_text(a)} y {self._plane_text(b)}. "
            "Sus pérdidas quedan dentro de la referencia."
        )
        n_ports, model = simulated_dut(self.library, through)
        if n_ports == 2:
            return title, message, lambda vna: vna.connect_network(model, ports, through.id)
        return title, message, lambda vna: vna.connect_through(ports)

    @staticmethod
    def _through_adapter_text(a: Connector | None, b: Connector | None) -> str:
        if a is None or b is None:
            return "un adaptador o cable corto"
        if a.family == b.family:
            return f"un adaptador {FAMILIES[a.family]} {GENDERS[a.mating_gender()]}–{GENDERS[b.mating_gender()]}"
        return f"un adaptador {FAMILIES[a.family]} {GENDERS[a.mating_gender()]} – {FAMILIES[b.family]} {GENDERS[b.mating_gender()]}"

    def _measure(self, ports: tuple[int, ...]) -> tuple[np.ndarray, np.ndarray]:
        """One sweep with the settings of «all traces» (calibration checks)."""
        assert self.vna is not None
        self.vna.single_sweep()
        frequencies = self.vna.frequencies()
        return frequencies, self.vna.read_s_matrix(ports)

    def _measure_dut(self, ports: tuple[int, ...], traces: tuple[str, ...] | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Measure the traces of the DUT in one sweep, with the IFBW and averaging of all the traces.

        Not smoothed: the smoothing is only for display. Only ``traces`` are
        read (e.g. S21 in the transmission test); the other elements of the S
        matrix are NaN.
        """
        assert self.vna is not None
        n = len(ports)
        names = [f"S{i + 1}{j + 1}" for i in range(n) for j in range(n)]
        if traces:
            names = [name for name in names if name in traces]
        self.vna.single_sweep()
        frequencies = self.vna.frequencies()
        s = np.full((len(frequencies), n, n), np.nan, dtype=complex)
        for name in names:
            i, j = int(name[1]) - 1, int(name[2]) - 1
            s[:, i, j] = self.vna.read_s_parameter(f"S{ports[i]}{ports[j]}")
        return frequencies, s

    def _jig_planes(self) -> tuple[str, str, tuple[int, ...]]:
        """The texts of the two planes and the ports of the VNA, for the requests of the JIG of a probe."""
        assert self.plan is not None
        ports = self.plan.ports
        planes = {plane.vna_port: plane for plane in self.plan.design.planes} if self.plan.design else {}
        texts = [self._plane_text(planes[port]) if port in planes else f"PR{port}" for port in ports]
        return texts[0], (texts[1] if len(texts) > 1 else "PR2"), ports

    def _jig_ports_text(self) -> str:
        """«su extremo A (N 50 Ω hembra) en PR1 (…) y su extremo B (N 50 Ω hembra) en PR2 (…)»."""
        assert self.plan is not None and self.plan.jig is not None
        connectors = [self.library.port_connector(self.plan.jig, port) for port in ("A", "B")]
        a, b = (f" ({c.label()})" if c is not None else "" for c in connectors)
        first, second, _ports = self._jig_planes()
        return f"su extremo A{a} en {first} y su extremo B{b} en {second}"

    def _jig_text(self) -> str:
        assert self.plan is not None and self.plan.jig is not None
        return f"el JIG «{self.plan.jig.id}», sin sonda: {self._jig_ports_text()}"

    def _step_jig(self) -> tuple[str, str]:
        """The JIG alone between the planes (a current probe, 0.21): its VSWR and its thru, kept and against its limits."""
        assert self.plan is not None and self.vna is not None and self.result is not None and self.plan.jig is not None
        jig = self.plan.jig
        _first, _second, ports = self._jig_planes()
        _n, model = simulated_dut(self.library, jig)
        self._ask(
            "Colocar el JIG sin sonda",
            f"Conecte {self._jig_text()}. Se guardan su VSWR, que debe cumplir el VSWR máximo del JIG, y su thru.",
            image="through",
            simulate=lambda vna: vna.connect_network(model, ports, jig.id),
            step="jig",
            measurement="JIG",
        )
        f, s = self._measure_dut(ports, self.procedure.traces)
        check = self._check_jig(f, s)
        values = self._jig_values(check)
        if check["correcto"] is None:
            return "aviso", f"«{jig.id}»: {values} ({check['motivo']})"
        details = "; ".join(line for item in check["comprobaciones"] for line in item.get("detalle", []))
        if not check["correcto"]:
            accepted = self._ask(
                "JIG fuera de sus límites",
                f"El JIG «{jig.id}» no cumple sus límites: {details}. ¿Continuar con la medida de la sonda igualmente?",
                kind="confirmar",
                step="jig",
            )
            if not accepted:
                raise RunAborted(f"El JIG «{jig.id}» no cumple sus límites")
            return "aviso", f"«{jig.id}» fuera de sus límites: {values}"
        return "ok", f"«{jig.id}» dentro de sus límites: {values}"

    def _check_jig(self, f: np.ndarray, s: np.ndarray) -> dict:
        """The JIG alone (a current probe): kept for the export (``_jig.s2p``) and compared with its limits
        (``resultados.jig``). Measured (``_step_jig``) or imported (``ImportRunner``)."""
        assert self.plan is not None and self.result is not None and self.plan.jig is not None
        self._jig_data = (f, s)
        self.listener.data("JIG", f, s)
        spec = self.plan.jig_spec
        if spec is not None:
            self.result.record.jig_specification = spec.to_record()
        self._jig_entry = jig_check(f, s, spec, self.plan.jig.id)
        return self._jig_entry

    @staticmethod
    def _jig_values(check: dict) -> str:
        """«VSWR máx. 1.060 / 1.061, pérdida máx. 0.010 dB»."""
        nan = float("nan")
        return f"VSWR máx. {check.get('vswr_fwd_max', nan):.3f} / {check.get('vswr_rev_max', nan):.3f}, pérdida máx. {check.get('perdida_fwd_max', nan):.3f} dB"

    def _verify_with_jig(self) -> tuple[str, str]:
        """The thru with the JIG without probe (0.21): the usual reciprocity (|S21| − |S12|) and the repeatability against
        the thru of the JIG of the previous step."""
        assert self.plan is not None and self.result is not None and self.plan.jig is not None
        settings = self.procedure.verification
        record = self.result.record
        jig = self.plan.jig
        _first, _second, ports = self._jig_planes()
        _n, model = simulated_dut(self.library, jig)
        self._ask(
            "Verificación: thru con el JIG",
            f"Desconecte el JIG «{jig.id}» y vuelva a conectarlo, sin sonda (thru con el JIG): {self._jig_ports_text()}.",
            image="through",
            simulate=lambda vna: vna.connect_network(model, ports, jig.id),
            step="verificacion",
            measurement="JIG",
        )
        f, s = self._measure(ports)
        self.listener.data("Verificación (thru con el JIG)", f, s)
        checks: list[dict] = []
        reciprocity = float(np.nanmax(np.abs(_db(s[:, 1, 0]) - _db(s[:, 0, 1]))))
        checks.append({"comprobacion": "Reciprocidad |S21| − |S12| del thru con el JIG", "valor_db": round(reciprocity, 4), "limite_db": settings.s21_tolerance_db, "correcto": reciprocity <= settings.s21_tolerance_db})
        if self._jig_data is not None and len(self._jig_data[0]) == len(f):
            repeatability = float(np.nanmax(np.abs(_db(s[:, 1, 0]) - _db(self._jig_data[1][:, 1, 0]))))
            checks.append({"comprobacion": "Repetibilidad |S21| del thru con el JIG (frente a su comprobación)", "valor_db": round(repeatability, 4), "limite_db": settings.s21_tolerance_db, "correcto": repeatability <= settings.s21_tolerance_db})
        return self._verification_outcome(record, checks)

    def _verification_outcome(self, record: TestRecord, checks: list[dict]) -> tuple[str, str]:
        passed = all(check["correcto"] for check in checks)
        record.verification = {"realizada": True, "correcta": passed, "comprobaciones": checks}
        summary = "; ".join(f"{c['comprobacion']}: {c['valor_db']:g} dB ({'OK' if c['correcto'] else 'FUERA'})" for c in checks)
        if not passed:
            self._verification_failed = True
            accepted = self._ask(
                "Verificación fuera de tolerancia",
                f"La verificación de la calibración no cumple: {summary}. ¿Continuar con la medida igualmente?",
                kind="confirmar",
                step="verificacion",
            )
            if not accepted:
                raise RunAborted("Verificación de la calibración fuera de tolerancia")
            return "aviso", summary
        return "ok", summary

    def _step_verificacion(self) -> tuple[str, str]:
        assert self.plan is not None and self.vna is not None
        settings = self.procedure.verification
        method = self.plan.method
        record = self.result.record  # type: ignore[union-attr]
        if settings.active and method != "existente" and self.plan.is_probe:
            return self._verify_with_jig()
        if not settings.active or method == "existente":
            record.verification = {"realizada": False}
            return "omitido", "Verificación desactivada en el procedimiento" if not settings.active else "Calibración existente: sin verificación"
        design = self.plan.design
        assert design is not None
        planes = {plane.vna_port: plane for plane in design.planes}
        ports = design.ports
        checks: list[dict] = []
        if method == "normalizacion":
            a, b = planes[ports[0]], planes[ports[1]]
            title, message, simulate = self._normalization_through(a, b, ports)
            self._ask(f"Verificación: {title[0].lower()}{title[1:]}", f"Vuelva a conectar: {message[0].lower()}{message[1:]}", image="through", simulate=simulate, step="verificacion")
            f, s = self._measure(ports)
            self.listener.data("Verificación (through)", f, s)
            deviation = float(np.max(np.abs(_db(s[:, 1, 0]))))
            checks.append({"comprobacion": "|S21| del through normalizado", "valor_db": round(deviation, 4), "limite_db": settings.s21_tolerance_db, "correcto": deviation <= settings.s21_tolerance_db})
        elif method == "TOSM":
            a, b = planes[ports[0]], planes[ports[1]]
            self._ask(
                "Verificación: through plano",
                f"Una de nuevo directamente los planos {self._plane_text(a)} y {self._plane_text(b)}.",
                image="through",
                simulate=lambda vna: vna.connect_through(ports),
                step="verificacion",
            )
            f, s = self._measure(ports)
            self.listener.data("Verificación (through)", f, s)
            deviation = float(np.max(np.abs(_db(s[:, 1, 0]))))
            reflection = float(np.max(_db(np.concatenate([s[:, 0, 0], s[:, 1, 1]]))))
            checks.append({"comprobacion": "|S21| del through plano", "valor_db": round(deviation, 4), "limite_db": settings.s21_tolerance_db, "correcto": deviation <= settings.s21_tolerance_db})
            checks.append({"comprobacion": "|S11|, |S22| del through plano", "valor_db": round(reflection, 2), "limite_db": settings.s11_max_db, "correcto": reflection <= settings.s11_max_db})
        elif method == "UOSM":
            a, b = planes[ports[0]], planes[ports[1]]
            self._ask(
                "Verificación: reciprocidad del through",
                f"Vuelva a conectar el through desconocido entre {self._plane_text(a)} y {self._plane_text(b)}.",
                image="through",
                simulate=lambda vna: vna.connect_through(ports, model=unknown_through_model(), label="adaptador (through desconocido)"),
                step="verificacion",
            )
            f, s = self._measure(ports)
            self.listener.data("Verificación (through desconocido)", f, s)
            reciprocity = float(np.max(np.abs(_db(s[:, 1, 0]) - _db(s[:, 0, 1]))))
            checks.append({"comprobacion": "Reciprocidad |S21| − |S12| del through", "valor_db": round(reciprocity, 4), "limite_db": settings.s21_tolerance_db, "correcto": reciprocity <= settings.s21_tolerance_db})
        for port in ports if method != "normalizacion" else ():
            plane = planes[port]
            self._ask(
                f"Verificación: carga adaptada en {plane.name}",
                f"Conecte de nuevo el estándar {self._standard_text('MATCH', plane)} en el plano {self._plane_text(plane)}.",
                image="match",
                simulate=lambda vna, p=port: vna.connect_standard("MATCH", p),
                step="verificacion",
            )
            f, s = self._measure((port,))
            value = float(np.max(_db(s[:, 0, 0])))
            checks.append({"comprobacion": f"|Γ| de la carga en {plane.name}", "valor_db": round(value, 2), "limite_db": settings.s11_max_db, "correcto": value <= settings.s11_max_db})
        return self._verification_outcome(record, checks)

    def _step_medida(self) -> tuple[str, str]:
        assert self.plan is not None and self.vna is not None and self.plan.dut is not None
        dut = self.plan.dut
        result = self.result
        assert result is not None
        status = self.vna.calibration_status()
        if status not in ("CAL", "CAI"):
            raise StepError(f"La corrección del VNA no está activa ({CALIBRATION_STATUS.get(status, status)})")
        ports = self.plan.ports
        traces = self.procedure.traces
        n_ports, model = simulated_dut(self.library, dut)
        category_ports = [port.name for port in self.library.ports_of(dut)]
        total = len(self.plan.measurements)
        for index, measurement in enumerate(self.plan.measurements):
            self._check_stop()
            if total > 1:
                self.listener.progress(index / total, f"{'Medida' if self.plan.is_antenna or self.plan.is_lisn else 'Par'} {measurement.title}")
            title = "Conectar el DUT" if total == 1 else f"Par {measurement.title} ({index + 1}/{total})"
            details = self._handling_details()
            image = "dut"
            if self.plan.is_antenna and self.plan.antenna is not None:  # the antennas of the pair and their positions
                title, text, details = antenna_prompt(self.plan.antenna, measurement.name, measurement.transmit, measurement.receive, dut)
                title = f"{title} ({index + 1}/{total})" if total > 1 else title
                network = simulated_network(self.library, self.plan.antenna, measurement.name, measurement.transmit, measurement.receive, dut)
                label = f"{dut.id} {measurement.name}"
                simulate = lambda vna, n=network, lb=label: vna.connect_network(n, ports, lb)  # noqa: E731
            elif self.plan.is_lisn and self.plan.lisn is not None and measurement.lisn is not None:  # a line of a LISN (0.24)
                title, text, details = lisn_prompt(self.plan.lisn, measurement.lisn, dut)
                title = f"{title} ({index + 1}/{total})" if total > 1 else title
                network = simulated_lisn(self.plan.lisn, measurement.lisn, dut)
                label = f"{dut.id} {measurement.name}"
                image = "lisn"
                if len(ports) == 1:
                    simulate = lambda vna, n=network, lb=label: vna.connect_one_port(lambda f: n(f)[:, 0, 0], ports[0], lb)  # noqa: E731
                else:
                    simulate = lambda vna, n=network, lb=label: vna.connect_network(n, ports, lb)  # noqa: E731
            else:
                simulate = self._simulated_connection(model, n_ports, category_ports, measurement, ports)
                text = self._connection_text(measurement)
            if self.plan.is_probe:
                title, text = "Colocar la sonda en el JIG", self._probe_text(measurement)
            self._ask(
                title, text, details=details, image=image, simulate=simulate, step="medida",
                measurement=measurement.name,
            )
            f, s = self._measure_dut(ports, traces)
            result.frequencies, result.data[measurement.name] = f, s
            self.listener.data(measurement.name, f, s)
            if total > 1:
                self._log(f"Medida {measurement.title}: {len(f)} puntos")
        measured = [t for t in traces if int(t[1]) <= len(ports) and int(t[2]) <= len(ports)]  # with one port, S11
        text = f"{len(result.frequencies)} puntos, {' '.join(measured)}" if result.frequencies is not None else "sin datos"
        if total > 1:
            text = (f"{total} medidas, " if self.plan.is_antenna or self.plan.is_lisn else f"{total} pares de puertos, ") + text
        return "ok", f"{text} ({CALIBRATION_STATUS[status]})"

    def _handling_details(self) -> list[str]:
        """What the operator must keep in mind while connecting the EUT: the bend radius of a cable."""
        assert self.plan is not None and self.plan.dut is not None
        dynamic = self.library.field(self.plan.dut, "radio_curvatura_dinamico_mm")
        static = self.library.field(self.plan.dut, "radio_curvatura_estatico_mm")
        if dynamic is None and static is None:
            return []
        parts = []
        if dynamic is not None:
            parts.append(f"{float(dynamic):g} mm al moverlo")
        if static is not None:
            parts.append(f"{float(static):g} mm fijo")
        return [f"Radio de curvatura mínimo del cable: {', '.join(parts)}"]

    def _connection_text(self, measurement: PlannedMeasurement) -> str:
        """Where each port of the EUT goes: the plane at the end of a path, or a load of the setup."""
        assert self.plan is not None and self.plan.dut is not None
        dut = self.plan.dut
        expanded = measurement.expanded
        if expanded is None:
            return f"Conecte el DUT «{dut.id}»."
        planes = {plane.name: plane for plane in self.plan.design.planes} if self.plan.design else {}
        ends = {path.end_endpoint: path for path in expanded.paths}
        state = expanded.template.connection_states.get("medida")
        parts = []
        for connection in state.connections if state else []:
            for own, other in ((connection.a, connection.b), (connection.b, connection.a)):
                role, _, port = own.partition(".")
                if role != self.plan.dut_role or not port:
                    continue
                connector = self.library.port_connector(dut, port)
                port_text = port + (f" ({connector.label()})" if connector else "")
                if other in ends:
                    plane = planes.get(ends[other].plane)
                    parts.append(f"{port_text} en {self._plane_text(plane) if plane else ends[other].plane}")
                elif not any(termination.endpoint == own for termination in expanded.terminations):
                    other_role = other.partition(".")[0]
                    ids = expanded.setup.ids_for(other_role)
                    role_def = expanded.template.roles.get(other_role)
                    label = role_def.display(other_role) if role_def else other_role
                    parts.append(f"{port_text} en «{ids[0] if ids else other_role}» ({label})")
        for termination in expanded.terminations:  # the free ports: on the loads of the kit, through their transitions
            parts.append(self._termination_text(termination))
        return f"Conecte el DUT «{dut.id}»: " + "; ".join(parts) + "." if parts else f"Conecte el DUT «{dut.id}»."

    def _probe_text(self, measurement: PlannedMeasurement) -> str:
        """The probe around the conductor of the JIG: its output to its plane (with its transitions), the output of the
        JIG on the load of the kit (0.21)."""
        assert self.plan is not None and self.plan.dut is not None
        dut, jig = self.plan.dut, self.plan.jig
        expanded = measurement.expanded
        port = measurement.dut_ports[0] if measurement.dut_ports else "Salida"
        connector = self.library.port_connector(dut, port)
        _first, second, ports = self._jig_planes()
        own = f"{self.plan.dut_role}.{port}"
        transitions = expanded.port_transitions.get(own, []) if expanded is not None else []
        through = f" con {'la transición' if len(transitions) == 1 else 'las transiciones'} " + ", ".join(f"«{e.equipment_id}»" for e in transitions) if transitions else ""
        parts = [
            f"Coloque la sonda «{dut.id}» alrededor del conductor del JIG «{jig.id if jig else '—'}» (su extremo A sigue en PR{ports[0]})",
            f"conecte su salida{f' ({connector.label()})' if connector else ''}{through} en {second}",
        ]
        for termination in expanded.terminations if expanded is not None else []:
            parts.append(f"la salida del JIG: {self._termination_text(termination)}")
        return "; ".join(parts) + "."

    @staticmethod
    def _termination_text(termination: Termination) -> str:
        """«Coupl. Fwd (N hembra) en la carga de 50 Ω del kit «KIT-N-01» (N macho)», with its transitions."""
        connector = f" ({termination.dut_connector.label()})" if termination.dut_connector else ""
        load = termination.load_connector
        kit = f" del kit «{termination.kit.id}»" if termination.kit is not None else " del kit"
        target = f"la carga de 50 Ω{kit}" + (f" ({load.label()})" if load else "")
        if not termination.elements:
            return f"{termination.port}{connector} en {target}"
        chain = ", ".join(f"«{element.equipment_id}»" for element in termination.elements)
        return f"{termination.port}{connector} con la transición {chain} y, en su otro extremo, {target}"

    def _simulated_connection(
        self, model: Callable[[np.ndarray], np.ndarray], n_ports: int, category_ports: list[str], measurement: PlannedMeasurement, ports: tuple[int, ...]
    ) -> Callable[[DummyVna], None]:
        """What the simulated bench sees with the ports of the EUT of this measurement."""
        assert self.plan is not None and self.plan.dut is not None
        label = self.plan.dut.id + ("" if measurement.name == "DUT" else f" {measurement.name}")
        indexes = [category_ports.index(p) for p in measurement.dut_ports[: len(ports)] if p in category_ports]
        if n_ports == 4 and len(indexes) == 2:
            return lambda vna: vna.connect_network(pair_model(model, indexes[0], indexes[1]), ports, label)
        if len(ports) == 1:
            if n_ports == 1:
                return lambda vna: vna.connect_one_port(model, ports[0], label)
            first = indexes[0] if indexes else 0
            return lambda vna: vna.connect_one_port(lambda f: model(f)[:, first, first], ports[0], label)
        if n_ports == 2 and indexes == [1, 0]:
            return lambda vna: vna.connect_network(lambda f: model(f)[:, ::-1, ::-1], ports, label)
        return lambda vna: vna.connect_network(model, ports, label)

    def _step_incertidumbre(self) -> tuple[str, str]:
        assert self.plan is not None and self.result is not None
        result, record = self.result, self.result.record
        vna = self.plan.vna
        if not self.procedure.uncertainty.active:
            return "omitido", "Desactivada en la plantilla de ensayo"
        if vna is None or not vna.uncertainty_file:
            return "omitido", f"El VNA «{vna.id if vna else '—'}» no tiene fichero de incertidumbres"
        try:
            engine = self.library.uncertainty_engine(vna)
            designation = self.library.uncertainty_designation(vna)
            engine.validate_equipment(designation)
        except UncertaintyCalculationError as exc:
            self._log(f"Sin incertidumbre: {exc}", "aviso")
            return "aviso", f"No se calcula: {exc}"
        assert result.frequencies is not None
        path = self.library.uncertainty_path(vna)
        assert path is not None

        def measured(name: str, traces: dict[str, TraceUncertainty]) -> None:
            self._check_stop()
            result.uncertainty[name] = traces
            self.listener.uncertainty(name, result.frequencies, traces)

        run = compute_uncertainty(
            engine,
            designation,
            result.frequencies,
            result.data,
            self.procedure,
            record.conditions,
            self.today or date.today(),
            measured,
            calibration_method=record.calibration.get("metodo"),
        )
        result.impedance = run.impedance
        serial = f" nº {engine.serial_number}" if engine.serial_number else ""
        record.uncertainty = {
            "fichero": self._keep_file(path, "incertidumbres"),
            "vna": f"{vna.id} — {designation}{serial}",
            "equipo_vna": vna.id,
            **run.entry,
        }
        for problem in run.problems:
            self._log(f"Incertidumbre: {problem}", "aviso")
        if is_pending(record):
            self._log("Incertidumbre provisional (sin la componente de temperatura): cargue las condiciones ambientales del ensayo", "aviso")
        return run.status, run.detail

    def _step_evaluacion(self) -> tuple[str, str]:
        assert self.result is not None
        assert self.plan is not None
        result, record = self.result, self.result.record
        if self.procedure.algorithm == "vna_acoplador":
            return self._evaluate_coupler()
        if self.plan.is_antenna:
            return self._evaluate_antenna()
        if self.plan.is_lisn:
            return self._evaluate_lisn()
        if self.plan.is_attenuator:
            return self._evaluate_attenuator()
        if self.plan.is_probe:
            return self._evaluate_probe()
        if self.plan.is_jig:
            return self._evaluate_jig()
        specs = self.plan.specs
        cable = self.plan.cable_spec
        if not specs and cable is None:
            record.verdict = "SIN_ESPECIFICACIONES"
            model = self.library.model_of(self.plan.dut) if self.plan.dut else None
            return "omitido", f"El modelo del EUT{f' «{model.id}»' if model else ''} no tiene especificaciones S"
        assert result.frequencies is not None and record.folder is not None
        several = len(result.data) > 1
        for spec, source in specs:
            used = spec.model_dump(by_alias=True, exclude_none=True, mode="json")
            if source.is_file():
                used["fichero"] = self._keep_file(source, "especificaciones")  # the copy kept with the test
            record.specifications.append(used)
            for dataset, s in result.data.items():
                evaluation = evaluate_spec(spec, source, result.frequencies, s)
                result.spec_results.append((dataset, evaluation))
                entry = evaluation.to_record()
                if several:
                    entry["medida"] = dataset
                record.spec_results.append(entry)
                self._log(f"Especificación «{spec.name}»{f' ({dataset})' if several else ''}: {entry['resultado']}", "info" if evaluation.passed else "aviso")
        if cable is not None:
            record.cable_specification = cable.to_record()  # what was used, also drawn in the charts
            for dataset, s in result.data.items():
                for entry in cable.evaluate(result.frequencies, s, self.procedure.traces):
                    if several:
                        entry["medida"] = dataset
                    record.spec_results.append(entry)
                    self._log(f"{entry['nombre']}{f' ({dataset})' if several else ''}: {entry['resultado']}", "info" if entry["resultado"] == "PASA" else "aviso")
        record.verdict = entries_verdict(record.spec_results)
        def outcome(entry: dict) -> str:
            name = f"{entry['nombre']} ({entry['medida']})" if several and entry.get("medida") else entry["nombre"]
            return f"{name}: {entry['resultado'] if entry['resultado'] in ('PASA', 'FALLA') else 'no evaluado'}"

        detail = "; ".join(outcome(entry) for entry in record.spec_results)
        return ("ok" if record.verdict == "PASA" else "aviso"), f"{VERDICTS[record.verdict].upper()} — {detail}"

    def _evaluate_attenuator(self) -> tuple[str, str]:
        """Attenuation, flatness and VSWR against the specification of the attenuator (``docs/21``)."""
        assert self.result is not None and self.plan is not None
        result, record = self.result, self.result.record
        spec = self.plan.attenuator_spec
        if spec is None:
            record.verdict = "SIN_ESPECIFICACIONES"
            return "omitido", "El atenuador no tiene especificación (modelo ni grupo)"
        assert result.frequencies is not None
        record.attenuator_specification = spec.to_record()  # what was used, also drawn in the charts and the certificate
        traces = attenuator_traces(result.frequencies, result.data["DUT"], result.uncertainty.get("DUT"))
        entries = evaluate_attenuator(result.frequencies, traces, spec)
        record.spec_results = entries
        for entry in entries:
            self._log(f"{entry['nombre']}: {entry['resultado']}", "info" if entry["resultado"] == "PASA" else "aviso")
        record.verdict = coupler_verdict(entries) if entries else "SIN_ESPECIFICACIONES"
        detail = "; ".join(f"{entry['nombre']}: {entry['resultado'] if entry['resultado'] in ('PASA', 'FALLA') else 'no evaluado'}" for entry in entries)
        return ("ok" if record.verdict == "PASA" else "aviso"), f"{VERDICTS[record.verdict].upper()} — {detail or 'sin criterios en las frecuencias del ensayo'}"

    def _evaluate_probe(self) -> tuple[str, str]:
        """The insertion loss of the probe against its nominal curve ± the tolerance (``docs/22``)."""
        assert self.result is not None and self.plan is not None
        result, record = self.result, self.result.record
        spec = self.plan.probe_spec
        if spec is not None:
            record.probe_specification = spec.to_record()  # also drawn in the charts and written in the certificate
        if spec is None or not spec.evaluable:
            record.verdict = "SIN_ESPECIFICACIONES"
            return "omitido", "; ".join(spec.problems) if spec is not None and spec.problems else "La sonda no tiene especificación"
        assert result.frequencies is not None
        traces = probe_traces(result.frequencies, result.data["DUT"], spec, result.uncertainty.get("DUT"))
        entries = evaluate_probe(result.frequencies, traces, spec)
        record.spec_results = entries
        for entry in entries:
            self._log(f"{entry['nombre']}: {entry['resultado']}", "info" if entry["resultado"] == "PASA" else "aviso")
        record.verdict = coupler_verdict(entries) if entries else "SIN_ESPECIFICACIONES"
        detail = "; ".join(f"{entry['nombre']}: {entry['resultado'] if entry['resultado'] in ('PASA', 'FALLA') else 'no evaluado'}" for entry in entries)
        return ("ok" if record.verdict == "PASA" else "aviso"), f"{VERDICTS[record.verdict].upper()} — {detail or 'sin criterios en las frecuencias del ensayo'}"

    def _evaluate_jig(self) -> tuple[str, str]:
        """The VSWR (and the insertion loss) of a JIG against its specification (``docs/22``)."""
        assert self.result is not None and self.plan is not None
        result, record = self.result, self.result.record
        spec = self.plan.jig_spec
        if spec is None:
            record.verdict = "SIN_ESPECIFICACIONES"
            return "omitido", "El JIG no tiene especificación (modelo ni grupo)"
        assert result.frequencies is not None
        record.jig_specification = spec.to_record()
        traces = jig_traces(result.frequencies, result.data["DUT"], result.uncertainty.get("DUT"))
        entries = evaluate_jig(result.frequencies, traces, spec)
        record.spec_results = entries
        for entry in entries:
            self._log(f"{entry['nombre']}: {entry['resultado']}", "info" if entry["resultado"] == "PASA" else "aviso")
        record.verdict = coupler_verdict(entries) if entries else "SIN_ESPECIFICACIONES"
        detail = "; ".join(f"{entry['nombre']}: {entry['resultado'] if entry['resultado'] in ('PASA', 'FALLA') else 'no evaluado'}" for entry in entries)
        return ("ok" if record.verdict == "PASA" else "aviso"), f"{VERDICTS[record.verdict].upper()} — {detail or 'sin criterios en las frecuencias del ensayo'}"

    def _evaluate_antenna(self) -> tuple[str, str]:
        """The antenna factor of the method and its uncertainty budget (``procedures/antenna.py``, ``docs/24``)."""
        assert self.result is not None and self.plan is not None and self.plan.antenna is not None
        result, record = self.result, self.result.record
        assert result.frequencies is not None
        plan = self.plan.antenna
        measurements = [(m.name, m.transmit, m.receive) for m in self.plan.measurements]
        results = evaluate_antenna(
            self.library, plan, self.plan.dut, measurements, result.frequencies, result.data,
            vna_standard_uncertainty(result.uncertainty, self._k), self._k,
        )
        result.antenna = results
        record.antenna = antenna_record(plan, results, self.plan.dut)
        sta = plan.antennas.get("antena_aux") if plan.method == "sam" else None
        if sta is not None and self.library.field(sta, "factor_antena"):  # the certificate of the STA as used, with the test
            kept = self._keep_file(self.library.root / str(self.library.field(sta, "factor_antena")), "patron")
            record.antenna.setdefault("patron", {})["fichero"] = kept
            if kept not in record.files:
                record.files.append(kept)
        for note in results.notes:
            self._log(note)
        auc = results.summary()["factor"].get("AUC") or {}
        u = results.summary().get("U") or {}
        detail = f"{plan.settings.method_name}: F_a de {auc.get('min', float('nan')):.2f} a {auc.get('max', float('nan')):.2f} {results.unit}"
        if u:
            detail += f"; U (k = {self._k:g}) hasta {u['max']:.2f} dB"
        spec = plan.spec
        if spec is None:  # a calibration of the factor: values with their uncertainty, no pass / fail
            record.verdict = "SIN_ESPECIFICACIONES"
            return "ok", detail
        kept = self._keep_file(spec.path, "especificaciones")  # the specification as used, with the test (0.23.1)
        record.antenna["especificacion"] = spec.to_record(kept)
        entries = results.evaluation()
        record.spec_results = entries
        for entry in entries:
            self._log(f"{entry['nombre']}: {entry['resultado']}", "info" if entry["resultado"] == "PASA" else "aviso")
        record.verdict = coupler_verdict(entries) if entries else "SIN_ESPECIFICACIONES"
        outcome = "; ".join(f"{entry['nombre']}: {entry['resultado'] if entry['resultado'] in ('PASA', 'FALLA') else 'no evaluado'}" for entry in entries)
        return ("ok" if record.verdict == "PASA" else "aviso"), f"{VERDICTS[record.verdict].upper()} — {outcome or 'sin especificación en las frecuencias del ensayo'}; {detail}"

    def _evaluate_lisn(self) -> tuple[str, str]:
        """The impedance, the division factor and the isolation of each line of a LISN (``procedures/lisn.py``, ``docs/25``)."""
        assert self.result is not None and self.plan is not None and self.plan.lisn is not None
        result, record = self.result, self.result.record
        assert result.frequencies is not None
        plan = self.plan.lisn
        results = lisn_results(result.frequencies, result.data, plan.measurements, plan.spec, plan.division_method, result.uncertainty, self._k)
        result.lisn = results
        kept = self._keep_file(plan.spec.path, "especificaciones") if plan.spec.path is not None and plan.spec.curve is not None else None
        record.lisn = lisn_record(plan, kept)  # the specification as used, with the test
        for note in results.notes:
            self._log(note, "aviso")
        entries = evaluate_lisn(results)
        record.spec_results = entries
        for entry in entries:
            self._log(f"{entry['nombre']}: {entry['resultado']}", "info" if entry["resultado"] == "PASA" else "aviso")
        record.verdict = coupler_verdict(entries) if entries else "SIN_ESPECIFICACIONES"
        lines = ", ".join(plan.lines)
        if not entries:
            return "ok", f"Líneas {lines}: impedancia{', factor de división' if plan.division else ''}{' y aislamiento' if plan.isolation else ''} caracterizados (sin tolerancias)"
        detail = "; ".join(f"{entry['nombre']}: {entry['resultado'] if entry['resultado'] in ('PASA', 'FALLA') else 'no evaluado'}" for entry in entries)
        return ("ok" if record.verdict == "PASA" else "aviso"), f"{VERDICTS[record.verdict].upper()} — líneas {lines}: {detail}"

    def _evaluate_coupler(self) -> tuple[str, str]:
        """Pass / fail of a directional coupler against its specification (``procedures/coupler.py``)."""
        assert self.plan is not None and self.result is not None and self.plan.dut is not None
        result, record = self.result, self.result.record
        assert result.frequencies is not None
        spec = self.plan.coupler_spec
        if spec is None:
            record.verdict = "SIN_ESPECIFICACIONES"
            return "omitido", f"«{self.plan.dut.id}» no tiene especificación de acoplador"
        record.nominal_values = spec.to_record()  # also drawn in the charts and written in the certificate
        traces = coupler_traces(result.frequencies, result.data, result.uncertainty)
        entries = evaluate_coupler(result.frequencies, traces, spec)
        record.spec_results = entries
        record.verdict = coupler_verdict(entries)
        for entry in entries:
            self._log(f"{entry['nombre']}: {entry['resultado']}", "info" if entry["resultado"] == "PASA" else "aviso")
        detail = "; ".join(f"{entry['nombre']}: {VERDICTS[entry['resultado']].lower()}" for entry in entries)
        return ("ok" if record.verdict == "PASA" else "aviso"), f"{VERDICTS[record.verdict].upper()} — {detail}"

    def _keep_file(self, source: Path, subfolder: str) -> str:
        """Keep ``source`` in the test folder (copied if it is elsewhere); returns its path relative to the folder."""
        record = self.result.record  # type: ignore[union-attr]
        assert record.folder is not None
        try:
            relative = source.resolve().relative_to(record.folder.resolve()).as_posix()
        except ValueError:
            target = record.folder / subfolder / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            relative = f"{subfolder}/{source.name}"
        if relative not in record.files:
            record.files.append(relative)
        return relative

    # ── export ─────────────────────────────────────────────────────────────
    def _file_stem(self, suffix: str = "") -> str:
        assert self.plan is not None and self.result is not None
        record = self.result.record
        template = self.procedure.export.filename or "{dut}_{fecha}"
        values = {
            "dut": self.plan.dut.id if self.plan.dut else "DUT",
            "fecha": f"{record.started:%Y%m%d-%H%M%S}",
            "setup": self.plan.setup.id if self.plan.setup else "",
            "procedimiento": self.procedure.id,
            "ensayo": record.id,
        }
        try:
            stem = template.format(**values)
        except (KeyError, IndexError):
            stem = "{dut}_{fecha}".format(**values)
        stem = "".join(c if c.isalnum() or c in "-_." else "_" for c in stem)
        suffix = re.sub(r"[^\w-]+", "_", suffix).strip("_")  # «In-Coupl. Fwd» → «In-Coupl_Fwd»
        return stem + (f"_{suffix}" if suffix else "")

    def _comments(self, extra: list[str]) -> list[str]:
        assert self.plan is not None and self.result is not None
        record = self.result.record
        calibration = record.calibration
        sweep = record.sweep
        lines = [
            "CAL-ELEKTRA — fichero de resultados",
            f"Ensayo: {record.title} [{record.id}]",
            f"Plantilla de ensayo: {self.procedure.name} (v{self.procedure.version})",
            f"Setup: {record.setup.get('nombre', '—')} [{record.setup.get('plantilla', '—')}]",
            *(f"Camino {path.key}: {path.describe()}" for path in (self.plan.expanded.paths if self.plan.expanded else [])),
            f"EUT: {self.plan.dut.id if self.plan.dut else '—'}",
            f"VNA: {record.instrument.get('identificacion', '—')}",
            f"Calibración: {calibration.get('metodo', '—')}" + (f", kit {calibration['kit']}" if calibration.get("kit") else ""),
            f"Barrido: {SWEEP_MODES.get(sweep.get('modo', ''), sweep.get('modo', ''))} {sweep.get('inicio')} – {sweep.get('fin')}, "
            f"{sweep.get('puntos')} puntos, IFBW {sweep.get('ifbw')}, {sweep.get('potencia_dbm')} dBm, {sweep.get('promedios')} promedios"
            + "; trazas sin suavizar",
            f"Fecha: {record.started:%Y-%m-%d %H:%M:%S}",
        ]
        if record.verdict and record.verdict != "SIN_ESPECIFICACIONES":
            lines.append(f"Veredicto frente a especificaciones: {VERDICTS[record.verdict].upper()}")
        if record.simulated:
            lines.insert(1, "DATOS SIMULADOS (VNA simulado): NO es una medida real")
        return lines + extra

    def _step_exportacion(self) -> tuple[str, str]:
        assert self.plan is not None and self.result is not None
        result, record = self.result, self.result.record
        folder = record.folder
        assert folder is not None and result.frequencies is not None
        export = self.procedure.export
        algorithm = self.procedure.algorithm
        f = result.frequencies
        files: list[Path] = []
        measurements: list[dict] = []
        summary: dict = {}
        if algorithm in ("vna_2_puertos", "vna_acoplador", "vna_sonda_corriente", "vna_antena"):
            dut_path = None
            for name, s in result.data.items():
                suffix = "" if name == "DUT" else antenna_file_suffix(name) if algorithm == "vna_antena" else name
                uncertainty = result.uncertainty.get(name)
                path = folder / f"{self._file_stem(suffix)}.s2p"
                if algorithm == "vna_antena":
                    comments = [f"Medida «{name}» de la calibración de la antena: PR1 en el puerto 1, PR2 en el puerto 2"]
                else:
                    comments = [f"Par de puertos del acoplador: {name.replace('-', ' en P1, ')} en P2; los otros dos en 50 Ω"] if suffix else []
                comments += self._uncertainty_comment(path)
                write_touchstone(path, Touchstone(2, f, s, comments=self._comments(comments)), export.data_format, export.frequency_unit)
                files.append(path)
                if export.csv:
                    files.append(write_results_csv_2p(path.with_suffix(".csv"), f, s, uncertainty, self._k))
                if uncertainty:
                    files.append(self._write_uncertainty(name, path, f, uncertainty))
                measurements.append(self._measurement_entry(name, path, "touchstone"))
                dut_path = path if name == "DUT" else dut_path
            if algorithm == "vna_2_puertos":
                summary = self._delay_summary(self._summary_2p(result.data["DUT"]), f, result.data["DUT"][:, 1, 0])
                if dut_path is not None:  # by direction, as the calibration certificate gives them
                    cable = CableResults.compute(
                        f, result.data["DUT"], result.uncertainty.get("DUT"), self.plan.cable_spec, self._k, attenuator=self.plan.attenuator_spec,
                    )
                    files.append(cable.write_csv(results_csv_path(dut_path)))
                    summary["sentidos"] = cable.summary()
                if self.plan.is_attenuator:
                    traces = attenuator_traces(f, result.data["DUT"], result.uncertainty.get("DUT"))
                    summary["atenuador"] = attenuator_summary(f, traces, self.plan.attenuator_spec)
                if self.plan.is_jig:
                    summary["jig"] = jig_summary(f, jig_traces(f, result.data["DUT"], result.uncertainty.get("DUT")), self.plan.jig_spec)
            elif algorithm == "vna_antena":
                antenna = result.antenna
                if antenna is not None:
                    files.append(write_factor_afcal(folder / f"{self._file_stem('factor_antena')}.afcal", antenna))  # 0.23.1
                    files.append(write_factor_csv(folder / f"{self._file_stem('factor_antena')}.csv", antenna))
                    files.append(write_budget_csv(folder / f"{self._file_stem('presupuesto')}.csv", antenna))
                    summary = {"antena": antenna.summary(), "medidas": [m.name for m in self.plan.measurements]}
            elif algorithm == "vna_sonda_corriente":
                spec = self.plan.probe_spec
                traces = probe_traces(f, result.data["DUT"], spec, result.uncertainty.get("DUT"))
                header, columns = probe_csv_columns(f, traces, spec)
                probe_csv = folder / f"{self._file_stem('sonda')}.csv"
                write_csv(probe_csv, header, columns)
                files.append(probe_csv)
                files.append(write_elektra_probe_csv(folder / f"{self._file_stem('elektra')}.csv", f, traces, spec))
                summary = self._summary_2p(result.data["DUT"])
                summary["sonda"] = probe_summary(f, traces, spec)
                if self._jig_data is not None:  # the JIG alone: its VSWR and its thru, as checked
                    jig_f, jig_s = self._jig_data
                    jig_path = folder / f"{self._file_stem('jig')}.s2p"
                    jig = self.plan.jig.id if self.plan.jig is not None else "JIG"
                    comments = self._comments([f"JIG «{jig}» sin sonda entre los planos (comprobación del JIG: VSWR y thru)"])
                    write_touchstone(jig_path, Touchstone(2, jig_f, jig_s, comments=comments), export.data_format, export.frequency_unit)
                    files.append(jig_path)
                    measurements.append(self._measurement_entry("JIG", jig_path, "touchstone"))
                    summary["jig"] = self._jig_entry
            else:
                traces = coupler_traces(f, result.data, result.uncertainty)
                spec = self.plan.coupler_spec
                files.append(write_coupler_csv(folder / f"{self._file_stem('acoplador')}.csv", f, traces, spec, self._k))
                if {"cpl_fwd", "il_fwd"} <= set(traces):  # the correction file of ELEKTRA, in the range of use
                    files.append(write_elektra_coupler_csv(folder / f"{self._file_stem('elektra')}.csv", f, traces, spec))
                summary = coupler_summary(f, traces, spec)
                summary["pares"] = [m.title for m in self.plan.measurements]
        elif algorithm == "vna_lisn":  # a LISN (0.24): a Touchstone file per measurement and the CSV of each quantity
            planned = {m.name: m for m in self.plan.measurements}
            for name, s in result.data.items():
                measurement = planned.get(name)
                suffix = measurement.lisn.suffix if measurement is not None and measurement.lisn is not None else name
                n = s.shape[1]
                path = folder / f"{self._file_stem(suffix)}.s{n}p"
                title = measurement.lisn.title if measurement is not None and measurement.lisn is not None else name
                comments = [f"LISN: {title}" + ("; PR1 en el puerto 1, PR2 en el puerto 2" if n == 2 else "; PR1 en el puerto 1")]
                comments += self._uncertainty_comment(path)
                write_touchstone(path, Touchstone(n, f, s, comments=self._comments(comments)), export.data_format, export.frequency_unit)
                files.append(path)
                uncertainty = result.uncertainty.get(name)
                if uncertainty:
                    files.append(self._write_uncertainty(name, path, f, uncertainty, result.impedance.get(name)))
                measurements.append(self._measurement_entry(name, path, "touchstone"))
            if result.lisn is not None:
                files += write_lisn_csvs(folder, self._file_stem(), result.lisn)
                summary = {"lisn": result.lisn.summary(), "medidas": [m.name for m in self.plan.measurements]}
        elif algorithm == "vna_transmision":
            s = result.data["DUT"]
            uncertainty = result.uncertainty.get("DUT")
            path = folder / f"{self._file_stem()}.csv"  # the result of the test: S21 and its uncertainty
            files.append(write_results_csv_s21(path, f, s[:, 1, 0], uncertainty, self._k))
            if uncertainty:
                files.append(self._write_uncertainty("DUT", path, f, uncertainty))
            measurements.append(self._measurement_entry("DUT", path, "csv_s21"))
            summary = self._delay_summary(self._summary_s21(s[:, 1, 0]), f, s[:, 1, 0])
        else:
            s = result.data["DUT"]
            uncertainty = result.uncertainty.get("DUT")
            path = folder / f"{self._file_stem()}.s1p"
            port = self.plan.measurements[0].dut_ports[0] if self.plan.measurements and self.plan.measurements[0].dut_ports else None
            comments = ([f"Puerto del EUT: {port}"] if port else []) + self._uncertainty_comment(path)
            write_touchstone(path, Touchstone(1, f, s, comments=self._comments(comments)), export.data_format, export.frequency_unit)
            files.append(path)
            impedance = result.impedance.get("DUT")
            if export.csv:
                files.append(write_results_csv_1p(path.with_suffix(".csv"), f, s[:, 0, 0], uncertainty, self._k, impedance))
            if uncertainty:
                files.append(self._write_uncertainty("DUT", path, f, uncertainty, impedance))
            measurements.append(self._measurement_entry("DUT", path, "touchstone"))
            summary = self._summary_1p(f, s[:, 0, 0])
        log_path = folder / "registro.txt"
        files.append(log_path)
        record.results = summary
        record.measurements = measurements
        record.files = [p.name for p in files] + [name for name in record.files if name not in {p.name for p in files}]
        result.files = files
        self._write_log(log_path)
        return "ok", ", ".join(p.name for p in files if p.suffix != ".txt")

    def _measurement_entry(self, name: str, path: Path, data_format: str) -> dict:
        """Measurement of the record: its file and the ports of the EUT on each path."""
        assert self.plan is not None
        entry: dict = {"nombre": name, "fichero": path.name, "formato": data_format}
        planned = next((m for m in self.plan.measurements if m.name == name), None)
        paths = self.plan.expanded.paths if self.plan.expanded else []
        if planned is not None:
            entry["puertos_eut"] = {path.key: port for path, port in zip(paths, planned.dut_ports)}
            others = planned.dut_ports[len(paths) :]
            if self.procedure.algorithm == "vna_acoplador" and others:
                entry["puertos_en_carga"] = others
        return entry

    @property
    def _k(self) -> float:
        return self.procedure.uncertainty.coverage_factor

    def _uncertainty_comment(self, result_path: Path) -> list[str]:
        assert self.result is not None
        if not self.result.uncertainty:
            return []
        return [f"Incertidumbre expandida (k={self._k:g}) de cada punto: {uncertainty_csv_path(result_path).name}"]

    def _write_uncertainty(
        self, dataset: str, result_path: Path, f: np.ndarray, uncertainty: dict[str, TraceUncertainty], impedance: ImpedanceUncertainty | None = None
    ) -> Path:
        """Uncertainty CSV of a measurement; the record keeps both file names."""
        assert self.result is not None
        path = write_uncertainty_csv(uncertainty_csv_path(result_path), f, uncertainty, self._k, impedance)
        for entry in self.result.record.uncertainty.get("medidas", []):
            if entry.get("medida") == dataset:
                entry["fichero_resultado"] = result_path.name
                entry["fichero"] = path.name
        return path

    def _delay_summary(self, summary: dict, f: np.ndarray, s21: np.ndarray) -> dict:
        """Measured delay of S21 (``retardo_ns``) and, for a cable with a nominal delay, the comparison (informative)."""
        assert self.plan is not None
        nominal = self.plan.cable_delay
        delay = transmission_delay(f, s21, nominal.nominal_ns * 1e-9 if nominal is not None else None) * 1e9
        summary["retardo_ns"] = round(float(delay), 4)
        if nominal is not None:
            summary["retardo_nominal"] = nominal.summary(delay)
        return summary

    @staticmethod
    def _summary_2p(s: np.ndarray) -> dict:
        s21_db = _db(s[:, 1, 0])
        return_loss = -np.maximum(_db(s[:, 0, 0]), _db(s[:, 1, 1]))
        return {
            "perdidas_insercion_db": {"min": round(float(-s21_db.max()), 4), "max": round(float(-s21_db.min()), 4)},
            "perdidas_retorno_min_db": round(float(return_loss.min()), 2),
            "reciprocidad_max_db": round(float(np.max(np.abs(s21_db - _db(s[:, 0, 1])))), 4),
        }

    @staticmethod
    def _summary_s21(s21: np.ndarray) -> dict:
        s21_db = _db(s21)
        return {"perdidas_insercion_db": {"min": round(float(-s21_db.max()), 4), "max": round(float(-s21_db.min()), 4)}}

    @staticmethod
    def _summary_1p(f: np.ndarray, gamma: np.ndarray) -> dict:
        z = gamma_to_impedance(gamma)
        return {
            "perdidas_retorno_min_db": round(float(-np.max(_db(gamma))), 2),
            "z_min_ohm": round(float(np.min(np.abs(z))), 3),
            "z_max_ohm": round(float(np.max(np.abs(z))), 3),
        }

    def _step_cierre(self) -> tuple[str, str]:
        self._close_instrument()
        return "ok", "VNA desconectado; ensayo registrado"

    # ── closing ────────────────────────────────────────────────────────────
    def _close_instrument(self) -> None:
        if self.vna is not None and self.vna.connected:
            try:
                self.vna.disconnect()
            except InstrumentError as exc:
                self._log(f"Error al desconectar el VNA: {exc}", "aviso")

    def _write_log(self, path: Path) -> None:
        lines = ["CAL-ELEKTRA — registro del ensayo", "", "## Ensayo", *self._log_lines, "", "## Instrumento (operaciones de alto nivel)"]
        if self.vna is not None:
            lines += [str(entry) for entry in self.vna.log]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _save_record(self) -> None:
        assert self.result is not None
        record = self.result.record
        folder = record.folder
        if folder is None:
            return
        folder.mkdir(parents=True, exist_ok=True)
        self._write_log(folder / "registro.txt")
        if "registro.txt" not in record.files:
            record.files.append("registro.txt")
        self.library.save_test(record)
