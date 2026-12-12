"""The calibration of a LISN line by line with respect to ground (0.24, ``docs/25``).

The plan of the test (``LisnPlan``: the lines, the measurements of ``lisn/settings.py`` and the specification of
``procedures/lisn_spec.py``), the requests to the operator, the simulated bench (``lisn/bench.py``), the results of
each line — the impedance |Z| and its phase, the voltage division factor and the isolation, with their expanded
uncertainty — their evaluation, the record and the CSV files.

Uncertainty (``docs/10`` §5.10), from that of the traces of the VNA (k of the template):

- Z: that of S11 (``uncertainty/impedance.py``, Z0 = 50 Ω);
- VDF with compensation: U = √(U²_S21,comp + U²_S21,div) (two transmissions, without correlation);
- VDF calculated: U = √(U²_|1+S11| + U²_S21), U_|1+S11| = 20·lg(1 + |δΓ|/|1 + Γ|), |δΓ| = √(U_ρ² + (ρ·U_φ)²);
- isolation: U = √(U²_S21,aisl + U²_S21,ref).
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

import numpy as np

from calelektra.catalog.library import Library
from calelektra.catalog.model import Equipment
from calelektra.core.units import format_frequency
from calelektra.lisn.bench import Z0, LisnBench, impedance_of
from calelektra.lisn.networks import NETWORKS
from calelektra.lisn.settings import MAINS_TEXT, REFERENCE_NAME, LisnMeasurement, LisnSettings
from calelektra.procedures.coupler import CouplerTrace, Criterion, evaluate_points
from calelektra.procedures.lisn_spec import DEFAULT_NETWORKS, LisnSpecification, lisn_lines, resolve_lisn_spec
from calelektra.uncertainty.impedance import ImpedanceUncertainty, impedance_uncertainty

T_ROLE = "adaptador_t"  # the T at the EUT terminal of the compensation of the division factor
MAINS_ROLE = "adaptador_red"  # the adapter of the mains terminal of the isolation
LOAD_ROLE = "carga_50"  # the 50 Ω load: the EUT terminal in the isolation, the free arm of the T, the receiver port
ACCESSORY_ROLES = {T_ROLE: "adaptador en T", MAINS_ROLE: "adaptador del borne de red", LOAD_ROLE: "carga de 50 Ω"}
OUTLETS = {
    "schuko": "toma Schuko (CEE 7/3)",
    "cee_monofasica": "toma CEE monofásica (2P+T)",
    "cee_trifasica": "toma CEE trifásica (3P+N+T)",
    "raqueta": "conector de raqueta",
    "bornes": "bornes",
    "terminales": "terminales",
    "mil": "terminales de la LISN (MIL-STD-461)",
}
# the measurements read from the uncertainty of the VNA: (u_db, u_deg) per parameter
Uncertainty = Mapping[str, Mapping[str, tuple[np.ndarray, np.ndarray]]]


@dataclass
class LisnPlan:
    settings: LisnSettings
    spec: LisnSpecification
    lines: list[str]
    receiver: bool  # PR2 on the receiver port: the division factor and the isolation can be measured
    isolation: bool
    measurements: list[LisnMeasurement]
    accessories: dict[str, Equipment] = field(default_factory=dict)
    outlet: str | None = None  # the type of the EUT terminals (toma_eut)
    control: str | None = None  # how the line is selected: manual | remoto
    adapter: Equipment | None = None  # the measurement adapter at the end of P1 (its pins are PR1)

    @property
    def division(self) -> bool:
        return self.receiver and self.settings.division.active

    @property
    def division_method(self) -> str | None:
        return self.settings.division.method if self.division else None


def prepare_lisn(
    library: Library,
    settings: LisnSettings,
    setup,
    dut: Equipment | None,
    planes: int,
    error: Callable[[str, str], None],
    warning: Callable[[str, str], None],
) -> LisnPlan:
    """The plan of the calibration of the LISN ``dut`` with a setup of ``planes`` paths."""
    spec = resolve_lisn_spec(library, dut, settings)
    for problem in spec.problems:
        warning(f"Especificación de la LISN «{dut.id if dut else '—'}»: {problem}", "ensayo.especificacion")
    available = lisn_lines(library, dut)
    lines, missing = settings.chosen_lines(available)
    if missing:
        warning(f"La LISN «{dut.id if dut else '—'}» no tiene la(s) línea(s) {', '.join(missing)} de la plantilla", "ensayo.lineas")
    if dut is not None and not lines:
        error(f"La LISN «{dut.id}» no tiene líneas que calibrar (campo «Líneas» de su modelo)", "ensayo.lineas")
    receiver = planes >= 2 and spec.receiver_port
    if planes >= 2 and not spec.receiver_port:
        warning(
            f"La LISN «{dut.id if dut else '—'}» no tiene puerto receptor ({spec.standard_name}): solo se mide la impedancia de cada línea",
            "ensayo.lisn",
        )
    elif planes < 2 and spec.receiver_port and (settings.division.active or settings.isolation.mode == "si"):
        warning(
            "El hardware setup tiene un solo camino: solo se mide la impedancia de cada línea (el factor de división y el "
            "aislamiento necesitan PR2 en el puerto receptor); el puerto receptor se carga con 50 Ω",
            "ensayo.lisn",
        )
    isolation = receiver and settings.isolation_measured(spec.isolation_required)
    if receiver and settings.isolation.mode == "si" and not spec.isolation_required:
        warning(f"{spec.standard_name} no exige aislamiento a esta red: se mide sin límite", "ensayo.lisn")
    if not spec.evaluable and spec.has_nominal:
        warning(
            "La impedancia no tiene tolerancia (ni en la curva, ni en el equipo, ni en la norma, ni en la plantilla): solo se caracteriza",
            "ensayo.especificacion",
        )
    accessories = {}
    adapter = None
    if setup is not None:
        for role in ACCESSORY_ROLES:
            ids = setup.ids_for(role)
            unit = library.unit(ids[0]) if ids else None
            if unit is not None:
                accessories[role] = unit
        first = setup.paths.get("P1") or []
        last = library.unit(first[-1].equipment) if first else None
        if last is not None and library.category_id_of(last) == "adaptador":
            adapter = last
    outlet = library.field(dut, "toma_eut") if dut is not None else None
    control = library.field(dut, "control") if dut is not None else None
    return LisnPlan(
        settings, spec, lines, receiver, isolation, settings.measurements(lines, receiver, isolation), accessories,
        str(outlet) if outlet else None, str(control) if control else None, adapter,
    )


# ── the requests to the operator ──────────────────────────────────────────────────────────────────────────────
def _accessory(plan: LisnPlan, role: str) -> str:
    unit = plan.accessories.get(role)
    return f" «{unit.id}»" if unit is not None else ""


def _selection(plan: LisnPlan, line: str, dut: Equipment | None) -> str:
    how = {"manual": " con su conmutador", "remoto": " desde su control remoto"}.get(plan.control or "", "")
    return f"Seleccione la línea {line} en la LISN «{dut.id if dut else '—'}»{how}."


def prompt_text(plan: LisnPlan, measurement: LisnMeasurement, dut: Equipment | None) -> tuple[str, str, list[str]]:
    """(title, text, details) of the request of a measurement."""
    outlet = OUTLETS.get(plan.outlet or "", plan.outlet or "terminales")
    line = measurement.line or ""
    details: list[str] = []
    if plan.spec.attenuator_db:
        details.append(f"Atenuador interno del puerto receptor: {plan.spec.attenuator_db:g} dB")
    load = _accessory(plan, LOAD_ROLE)
    if measurement.kind == "referencia":
        text = (
            f"Una PR1, con el adaptador del borne de red{_accessory(plan, MAINS_ROLE)}, a PR2: la fuente de 50 Ω sobre la carga de 50 Ω "
            "del receptor da la tensión V1 de referencia del aislamiento (CISPR 16-1-2 4.8.2). La LISN no interviene."
        )
        return measurement.title, text, details
    if measurement.kind == "impedancia":
        parts = [_selection(plan, line, dut), f"Conecte PR1 al terminal EUT de {line} ({outlet}) y a la tierra de referencia"]
        if plan.receiver:
            parts[-1] += " y PR2 al puerto receptor (RX): el VNA lo carga con 50 Ω."
        elif plan.spec.receiver_port:
            parts[-1] += f"; cargue el puerto receptor con 50 Ω{load}."
        else:
            parts[-1] += "."
        if measurement.mains == "cortocircuito":
            parts.append(f"Cortocircuite el borne de red de {line} con la tierra de referencia.")
        else:
            parts.append("Deje el borne de red sin conectar (sin alimentación).")
        details.append("Las líneas que no se miden quedan en 50 Ω (las termina la LISN)")
        return measurement.title, " ".join(parts), details
    adapter = f" «{plan.adapter.id}»" if plan.adapter is not None else ""
    if measurement.kind == "compensacion":
        text = (
            f"{_selection(plan, line, dut)} Compensación (CISPR 16-1-2 A.8, figura A.6 a): con PR1 en el terminal EUT de {line}, inserte "
            f"la T{_accessory(plan, T_ROLE)} en la entrada del adaptador de medida{adapter}, lo más cerca posible del terminal y de la "
            f"tierra, y conecte PR2 a su otra rama: PR2 lee la tensión del terminal EUT. El puerto receptor de la LISN, en 50 Ω{load}. "
            "Borne de red sin conectar."
        )
        return measurement.title, text, details
    if measurement.kind == "division":
        text = (
            f"Factor de división (figura A.6 b): sin mover la T ni PR1, pase la carga de 50 Ω{load} del puerto receptor a la rama libre de "
            "la T y conecte PR2 al puerto receptor de la LISN."
        )
        return measurement.title, text, details
    text = (
        f"{_selection(plan, line, dut)} Aislamiento (CISPR 16-1-2 4.8, figura H.1): PR1 en el borne de red de {line} con el adaptador del "
        f"borne de red{_accessory(plan, MAINS_ROLE)}, el terminal EUT de {line} en 50 Ω (el adaptador de medida{adapter} con la carga{load}) y "
        "PR2 en el puerto receptor. Los demás bornes de red, abiertos."
    )
    return measurement.title, text, details


# ── the simulated bench ─────────────────────────────────────────────────────────────────────────────────────
def _spread(seed_text: str) -> float:
    """A spread of ±2,5 % of each unit and line (the same for the same text)."""
    return 1.0 + ((zlib.crc32(seed_text.encode("utf-8")) % 1001) / 1000.0 - 0.5) * 0.05


def simulated_bench(plan: LisnPlan, line: str | None, dut: Equipment | None) -> LisnBench:
    network = plan.spec.network or NETWORKS[DEFAULT_NETWORKS.get(plan.spec.standard or "", "cispr_50uh_5ohm_ab")]
    if network.resistive is not None:  # the 150 Ω V-AMN: 100 Ω in series with the 50 Ω of the receiver
        network = network.with_circuit(inductance=1e-3, resistance=0.0, coupling_capacitor=None)
    return LisnBench(network.circuit, attenuator_db=plan.spec.attenuator_db, spread=_spread(f"{dut.id if dut else 'LISN'}/{line}"))


def simulated_network(plan: LisnPlan, measurement: LisnMeasurement, dut: Equipment | None) -> Callable[[np.ndarray], np.ndarray]:
    """S (points, n, n) of the measurement on the simulated bench: n = 2 with PR2, else 1."""
    bench = simulated_bench(plan, measurement.line, dut)
    two_ports = plan.receiver or measurement.kind == "referencia"
    return lambda f: bench.measurement(measurement.kind, f, measurement.mains, two_ports)


# ── the results ─────────────────────────────────────────────────────────────────────────────────────────────
def _uncertainty_of(uncertainty: Uncertainty | None, name: str, parameter: str, points: int) -> tuple[np.ndarray, np.ndarray]:
    nan = np.full(points, np.nan)
    found = (uncertainty or {}).get(name) or {}
    value = found.get(parameter)
    if value is None:
        return nan, nan
    if hasattr(value, "magnitude_db"):  # a TraceUncertainty
        return np.asarray(value.magnitude_db, dtype=float), np.asarray(value.phase_deg, dtype=float)
    return np.asarray(value[0], dtype=float), np.asarray(value[1], dtype=float)


def _db(values: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return 20 * np.log10(np.abs(values))


def _quadrature(*values: np.ndarray) -> np.ndarray:
    return np.sqrt(np.sum([np.square(v) for v in values], axis=0))


@dataclass
class LineResult:
    line: str
    impedance: dict[str, np.ndarray] = field(default_factory=dict)  # mains state → Z (complex, Ω)
    impedance_u: dict[str, ImpedanceUncertainty] = field(default_factory=dict)
    division: np.ndarray | None = None  # dB
    division_u: np.ndarray | None = None  # expanded, dB
    isolation: np.ndarray | None = None
    isolation_u: np.ndarray | None = None


@dataclass
class LisnResults:
    frequencies: np.ndarray
    spec: LisnSpecification
    lines: dict[str, LineResult]
    division_method: str | None
    k: float = 2.0
    notes: list[str] = field(default_factory=list)

    def traces(self) -> dict[str, CouplerTrace]:
        """The quantities of each line as traces of ``evaluate_points``."""
        out: dict[str, CouplerTrace] = {}
        for line, result in self.lines.items():
            for state, z in result.impedance.items():
                key = _key(line, state)
                u = result.impedance_u.get(state)
                u_mag = np.fmax(u.magnitude_plus, u.magnitude_minus) if u is not None else np.full(len(z), np.nan)
                u_phase = np.fmax(u.phase_plus, u.phase_minus) if u is not None else np.full(len(z), np.nan)
                label = f"{line} ({MAINS_TEXT[state]})"
                out[f"z_{key}"] = CouplerTrace(f"z_{key}", f"|Z| {label}", "Ω", np.abs(z), u_mag, f"S11 de {_measurement_name(line, state)}")
                out[f"fase_{key}"] = CouplerTrace(f"fase_{key}", f"Fase de Z {label}", "°", np.degrees(np.angle(z)), u_phase, f"S11 de {_measurement_name(line, state)}")
            if result.division is not None:
                source = "S21 de la compensación y de la división" if self.division_method == "compensacion" else "S11 y S21 de la impedancia"
                u = result.division_u if result.division_u is not None else np.full(len(result.division), np.nan)
                out[f"vdf_{line}"] = CouplerTrace(f"vdf_{line}", f"Factor de división {line}", "dB", result.division, u, source)
            if result.isolation is not None:
                u = result.isolation_u if result.isolation_u is not None else np.full(len(result.isolation), np.nan)
                out[f"aisl_{line}"] = CouplerTrace(f"aisl_{line}", f"Aislamiento {line}", "dB", result.isolation, u, "S21 del aislamiento y de la referencia")
        return out

    def summary(self) -> dict[str, Any]:
        """``resultados.lisn`` of the record: per line, the extremes of each quantity and its deviation from the nominal."""
        f = self.frequencies
        nominal = self.spec.nominal_magnitude(f)
        nominal_phase = self.spec.nominal_phase(f)
        lines: dict[str, Any] = {}
        for line, result in self.lines.items():
            entry: dict[str, Any] = {}
            for state, z in result.impedance.items():
                magnitude, phase = np.abs(z), np.degrees(np.angle(z))
                item: dict[str, Any] = {"min_ohm": _round(np.nanmin(magnitude), 4), "max_ohm": _round(np.nanmax(magnitude), 4)}
                with np.errstate(divide="ignore", invalid="ignore"):
                    deviation = 100 * (magnitude - nominal) / nominal
                    phase_deviation = phase - nominal_phase
                if np.isfinite(deviation).any():
                    worst = int(np.nanargmax(np.abs(deviation)))
                    item["desviacion_max_pct"] = _round(deviation[worst], 3)
                    item["frecuencia_desviacion"] = format_frequency(float(f[worst]), decimal=".")
                if np.isfinite(phase_deviation).any():
                    worst = int(np.nanargmax(np.abs(phase_deviation)))
                    item["desviacion_fase_max_deg"] = _round(phase_deviation[worst], 3)
                entry.setdefault("impedancia", {})[state] = item
            if result.division is not None and np.isfinite(result.division).any():
                entry["division_db"] = {"min": _round(np.nanmin(result.division), 4), "max": _round(np.nanmax(result.division), 4)}
            if result.isolation is not None and np.isfinite(result.isolation).any():
                limit = self.spec.isolation_limit(f)
                item = {"min": _round(np.nanmin(result.isolation), 3)}
                if np.isfinite(limit).any():
                    with np.errstate(invalid="ignore"):
                        item["margen_min_db"] = _round(np.nanmin(result.isolation - limit), 3)
                entry["aislamiento_db"] = item
            lines[line] = entry
        data: dict[str, Any] = {"lineas": lines}
        if self.division_method:
            data["metodo_division"] = self.division_method
        return data


def _round(value: float, digits: int) -> float | None:
    return round(float(value), digits) if np.isfinite(value) else None


def _key(line: str, state: str) -> str:
    return line + ("_cc" if state == "cortocircuito" else "")


def _measurement_name(line: str, state: str) -> str:
    return LisnMeasurement("impedancia", line, state).name


def _gamma_uncertainty(gamma: np.ndarray, u_db: np.ndarray, u_deg: np.ndarray) -> np.ndarray:
    """|δΓ| (linear, expanded) of the magnitude (dB) and phase (°) uncertainty of Γ."""
    rho = np.abs(gamma)
    u_rho = rho * (10 ** (u_db / 20) - 1)
    return np.sqrt(u_rho**2 + (rho * np.radians(u_deg)) ** 2)


def lisn_results(
    frequencies: np.ndarray,
    data: Mapping[str, np.ndarray],
    measurements: list[LisnMeasurement],
    spec: LisnSpecification,
    division_method: str | None,
    uncertainty: Uncertainty | None = None,
    k: float = 2.0,
) -> LisnResults:
    """The impedance, the division factor and the isolation of each line from the measurements of the test."""
    f = np.asarray(frequencies, dtype=float)
    n = len(f)
    lines: dict[str, LineResult] = {}
    notes: list[str] = []
    by_name = {m.name: m for m in measurements}
    reference = data.get(REFERENCE_NAME)
    for measurement in measurements:
        if measurement.line is None:
            continue
        result = lines.setdefault(measurement.line, LineResult(measurement.line))
        s = data.get(measurement.name)
        if s is None:
            continue
        if measurement.kind == "impedancia":
            gamma = s[:, 0, 0]
            result.impedance[measurement.mains] = impedance_of(gamma)
            u_db, u_deg = _uncertainty_of(uncertainty, measurement.name, "S11", n)
            if np.isfinite(u_db).any():
                result.impedance_u[measurement.mains] = impedance_uncertainty(gamma, u_db, u_deg, "dB", Z0)
            if division_method == "calculado" and measurement.mains == "abierta" and s.shape[1] == 2:
                s21 = s[:, 1, 0]
                with np.errstate(divide="ignore", invalid="ignore"):
                    result.division = _db(1 + gamma) - _db(s21)
                    u21, _ = _uncertainty_of(uncertainty, measurement.name, "S21", n)
                    delta = _gamma_uncertainty(gamma, u_db, u_deg)
                    u_sum = 20 * np.log10(1 + delta / np.abs(1 + gamma))
                    result.division_u = _quadrature(u_sum, u21)
        elif measurement.kind == "division" and division_method == "compensacion":
            compensation = data.get(LisnMeasurement("compensacion", measurement.line).name)
            if compensation is None:
                notes.append(f"{measurement.line}: falta la compensación del factor de división")
                continue
            with np.errstate(divide="ignore", invalid="ignore"):
                result.division = _db(compensation[:, 1, 0]) - _db(s[:, 1, 0])
            u_comp, _ = _uncertainty_of(uncertainty, LisnMeasurement("compensacion", measurement.line).name, "S21", n)
            u_div, _ = _uncertainty_of(uncertainty, measurement.name, "S21", n)
            result.division_u = _quadrature(u_comp, u_div)
        elif measurement.kind == "aislamiento":
            with np.errstate(divide="ignore", invalid="ignore"):
                level = -_db(s[:, 1, 0])
                u_iso, _ = _uncertainty_of(uncertainty, measurement.name, "S21", n)
                if reference is not None:
                    level = level + _db(reference[:, 1, 0])
                    u_ref, _ = _uncertainty_of(uncertainty, REFERENCE_NAME, "S21", n)
                    result.isolation_u = _quadrature(u_iso, u_ref)
                else:
                    result.isolation_u = u_iso
            result.isolation = level
    if REFERENCE_NAME not in by_name and any(m.kind == "aislamiento" for m in measurements):
        notes.append("Aislamiento sin la referencia V1: se toma |S21| de la medida (calibración de 2 puertos en los planos)")
    return LisnResults(f, spec, lines, division_method, k, notes)


# ── the evaluation ──────────────────────────────────────────────────────────────────────────────────────────
def lisn_criteria(results: LisnResults) -> tuple[Criterion, ...]:
    traces = results.traces()
    impedance = tuple((trace.name.removeprefix("|Z| "), key) for key, trace in traces.items() if key.startswith("z_"))
    phase = tuple((trace.name.removeprefix("Fase de Z "), key) for key, trace in traces.items() if key.startswith("fase_"))
    division = tuple((key.removeprefix("vdf_"), key) for key in traces if key.startswith("vdf_"))
    isolation = tuple((key.removeprefix("aisl_"), key) for key in traces if key.startswith("aisl_"))
    criteria = [
        Criterion("impedancia", "Impedancia (módulo)", "Ω", impedance, ("z_low", "z_high"), "ventana"),
        Criterion("fase", "Impedancia (fase)", "°", phase, ("fase_low", "fase_high"), "ventana"),
    ]
    if division:
        criteria.append(Criterion("division", "Factor de división de tensión", "dB", division, ("vdf_low", "vdf_high"), "ventana"))
    if isolation:
        criteria.append(Criterion("aislamiento", "Aislamiento", "dB", isolation, ("aisl_low",), "minimo"))
    return tuple(criteria)


def lisn_limits(spec: LisnSpecification, f: np.ndarray) -> dict[str, np.ndarray]:
    z_low, z_high = spec.magnitude_limits(f)
    p_low, p_high = spec.phase_limits(f)
    v_low, v_high = spec.division_limits(f)
    return {"z_low": z_low, "z_high": z_high, "fase_low": p_low, "fase_high": p_high, "vdf_low": v_low, "vdf_high": v_high, "aisl_low": spec.isolation_limit(f)}


def _criterion_text(spec: LisnSpecification, key: str) -> str:
    if key in ("impedancia", "fase"):
        return f"{spec.nominal_text()}; {spec.tolerance_text()}"
    for name, text in spec.criteria_lines():
        if (key == "aislamiento" and name == "Aislamiento") or (key == "division" and name.startswith("Factor")):
            return text
    return ""


def evaluate_lisn(results: LisnResults, excluded: Mapping[str, np.ndarray] | None = None) -> list[dict]:
    """Pass / fail of the impedance (|Z| and phase), of the division factor (with a tolerance) and of the isolation of
    each line: one entry per criterion, a parameter per line (and state of the mains terminal)."""
    f = results.frequencies
    spec = results.spec
    limits = lisn_limits(spec, f)
    inside = spec.inside(f) | np.isfinite(limits["aisl_low"]) | np.isfinite(limits["vdf_low"])
    return evaluate_points(f, results.traces(), limits, inside, lisn_criteria(results), lambda key: _criterion_text(spec, key), excluded, missing="no se midió")


# ── the record and the files ───────────────────────────────────────────────────────────────────────────────
def lisn_record(plan: LisnPlan, kept_spec: str | None = None) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "ajustes": plan.settings.to_yaml_dict(),
        "norma": plan.spec.standard,
        "lineas": list(plan.lines),
        "puerto_receptor": plan.receiver,
        "aislamiento": plan.isolation,
        "medidas": [m.to_record() for m in plan.measurements],
        "especificacion": plan.spec.to_record(kept_spec, plan.isolation, plan.division),
    }
    if plan.division_method:
        entry["metodo_division"] = plan.division_method
    if plan.accessories:
        entry["accesorios"] = {role: unit.id for role, unit in plan.accessories.items()}
    if plan.outlet:
        entry["toma_eut"] = plan.outlet
    if plan.control:
        entry["control"] = plan.control
    return entry


def _cell(values: np.ndarray | None, n: int) -> np.ndarray:
    return np.asarray(values, dtype=float) if values is not None else np.full(n, np.nan)


def impedance_columns(results: LisnResults) -> tuple[list[str], list[np.ndarray]]:
    f = results.frequencies
    n = len(f)
    k = results.k
    header, columns = ["Frecuencia (Hz)"], [f]
    low, high = results.spec.magnitude_limits(f)
    p_low, p_high = results.spec.phase_limits(f)
    header += ["|Z| nominal (Ω)", "|Z| mín. (Ω)", "|Z| máx. (Ω)", "Fase nominal (°)", "Fase mín. (°)", "Fase máx. (°)"]
    columns += [results.spec.nominal_magnitude(f), low, high, results.spec.nominal_phase(f), p_low, p_high]
    for line, result in results.lines.items():
        for state, z in result.impedance.items():
            label = f"{line}{' cc' if state == 'cortocircuito' else ''}"
            u = result.impedance_u.get(state)
            header += [f"|Z| {label} (Ω)", f"U |Z| {label} (Ω, k={k:g})", f"Fase {label} (°)", f"U fase {label} (°, k={k:g})"]
            columns += [
                np.abs(z),
                np.fmax(u.magnitude_plus, u.magnitude_minus) if u is not None else np.full(n, np.nan),
                np.degrees(np.angle(z)),
                np.fmax(u.phase_plus, u.phase_minus) if u is not None else np.full(n, np.nan),
            ]
    return header, columns


def division_columns(results: LisnResults) -> tuple[list[str], list[np.ndarray]]:
    f = results.frequencies
    n = len(f)
    header, columns = ["Frecuencia (Hz)"], [f]
    nominal = results.spec.division_nominal(f)
    if np.isfinite(nominal).any():
        header.append("FDT nominal (dB)")
        columns.append(nominal)
    for line, result in results.lines.items():
        if result.division is None:
            continue
        header += [f"FDT {line} (dB)", f"U FDT {line} (dB, k={results.k:g})"]
        columns += [result.division, _cell(result.division_u, n)]
    return header, columns


def isolation_columns(results: LisnResults) -> tuple[list[str], list[np.ndarray]]:
    f = results.frequencies
    n = len(f)
    header, columns = ["Frecuencia (Hz)"], [f]
    limit = results.spec.isolation_limit(f)
    if np.isfinite(limit).any():
        header.append("FD + A (dB)")
        columns.append(limit)
    for line, result in results.lines.items():
        if result.isolation is None:
            continue
        header += [f"Aislamiento {line} (dB)", f"U aislamiento {line} (dB, k={results.k:g})"]
        columns += [result.isolation, _cell(result.isolation_u, n)]
    return header, columns


def write_lisn_csvs(folder: Path, stem: str, results: LisnResults) -> list[Path]:
    """``<stem>_impedancia.csv`` and, if measured, ``<stem>_division.csv``, ``<stem>_aislamiento.csv`` and the correction
    file of the division factor for ELEKTRA (``<stem>_elektra.csv``)."""
    from calelektra.procedures.results import write_csv

    files = []
    path = folder / f"{stem}_impedancia.csv"
    write_csv(path, *impedance_columns(results))
    files.append(path)
    header, columns = division_columns(results)
    if any(result.division is not None for result in results.lines.values()):
        path = folder / f"{stem}_division.csv"
        write_csv(path, header, columns)
        files.append(path)
        files.append(write_elektra_lisn_csv(folder / f"{stem}_elektra.csv", results))
    header, columns = isolation_columns(results)
    if any(result.isolation is not None for result in results.lines.values()):
        path = folder / f"{stem}_aislamiento.csv"
        write_csv(path, header, columns)
        files.append(path)
    return files


def write_elektra_lisn_csv(path: Path, results: LisnResults) -> Path:
    """The voltage division factor of each line as a correction for ELEKTRA: ``freq[Hz]; VDF L1[dB]; VDF N[dB]…``."""
    from datetime import datetime, timezone

    f = results.frequencies
    columns = [(f"VDF {line}[dB]", result.division) for line, result in results.lines.items() if result.division is not None]
    lines = ["! CAL-ELEKTRA", datetime.now(timezone.utc).strftime("! Created: UTC %m/%d/%Y %I:%M:%S %p"), "; ".join(["freq[Hz]"] + [name for name, _ in columns])]
    for index in range(len(f)):
        lines.append("; ".join([f"{f[index]}"] + [f"{values[index]}" for _, values in columns]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def lisn_results_from_record(library: Library, record) -> LisnResults:
    """The results of a test of a LISN again, from its files: the measurements (Touchstone), the uncertainty of their
    traces (``…_incertidumbre.csv``) and the specification it used (its copy kept with the test)."""
    from calelektra.core.touchstone import read_touchstone
    from calelektra.procedures.results import read_uncertainty_csv

    entry = record.lisn
    folder = record.folder
    if not entry or folder is None:
        raise ValueError("El ensayo no es de una LISN o no tiene carpeta")
    spec = LisnSpecification.from_record(entry.get("especificacion"), folder) or LisnSpecification()
    measurements = [LisnMeasurement.from_record(item) for item in entry.get("medidas", [])]
    data: dict[str, np.ndarray] = {}
    f = None
    for measurement in record.measurements:
        touchstone = read_touchstone(folder / measurement["fichero"])
        data[measurement["nombre"]] = touchstone.s
        f = touchstone.frequencies
    if f is None:
        raise ValueError("El ensayo no tiene medidas")
    template = record.launched_template()
    k = template.uncertainty.coverage_factor if template is not None else 2.0
    uncertainty: dict[str, dict[str, tuple[np.ndarray, np.ndarray]]] = {}
    for item in (record.uncertainty or {}).get("medidas", []):
        if item.get("fichero") and (folder / item["fichero"]).is_file():
            uncertainty[item["medida"]] = read_uncertainty_csv(folder / item["fichero"])
    return lisn_results(f, data, measurements, spec, entry.get("metodo_division"), uncertainty, k)


def refresh_lisn_results(library: Library, record) -> str:
    """Evaluate the LISN again (the uncertainty of the VNA with the ambient conditions) and rewrite its CSV files."""
    from calelektra.procedures.coupler import coupler_verdict

    results = lisn_results_from_record(library, record)
    folder = record.folder
    impedance_csv = next((name for name in record.files if name.endswith("_impedancia.csv")), None)
    if impedance_csv:
        stem = impedance_csv.removesuffix("_impedancia.csv")
        write_lisn_csvs(folder, stem, results)
    record.results["lisn"] = results.summary()
    if record.spec_results:
        record.spec_results = evaluate_lisn(results)
        record.verdict = coupler_verdict(record.spec_results) if record.spec_results else "SIN_ESPECIFICACIONES"
    return "Resultados de la LISN recalculados con la nueva incertidumbre"


__all__ = [
    "ACCESSORY_ROLES",
    "LOAD_ROLE",
    "MAINS_ROLE",
    "OUTLETS",
    "T_ROLE",
    "LineResult",
    "LisnPlan",
    "LisnResults",
    "evaluate_lisn",
    "lisn_criteria",
    "lisn_limits",
    "lisn_record",
    "lisn_results",
    "lisn_results_from_record",
    "prepare_lisn",
    "prompt_text",
    "refresh_lisn_results",
    "simulated_bench",
    "simulated_network",
    "write_elektra_lisn_csv",
    "write_lisn_csvs",
]
