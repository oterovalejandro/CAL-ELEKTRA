"""Directional coupler: its quantities from the measured port pairs, its specification and its pass / fail.

Ports In, Out, Coupl. Fwd (coupled port of the forward wave) and Coupl. Rev
(coupled port of the reflected wave; the isolated port of a single coupler).
Each measured pair (port on P1, port on P2) gives a 2 × 2 S matrix with the
other two ports terminated in 50 Ω. As the laboratory (``docs/20``):

====================  ====================  ===============================================
pair (P1 – P2)        what it gives          traces
====================  ====================  ===============================================
In – Out              main line             S21 = IL Fwd, S12 = IL Rev, S11 / S22 = VSWR In / Out,
                                            group delay of S21
In – Coupl. Fwd       coupling Fwd          S21 = coupling Fwd, S22 = VSWR Coupl. Fwd
Out – Coupl. Rev      coupling Rev          S21 = coupling Rev, S22 = VSWR Coupl. Rev
In – Coupl. Rev       isolation             S21 = coupling + directivity (both at Coupl. Rev)
====================  ====================  ===============================================

The directivity is the isolation minus the coupling Rev (D = C_rev − I in dB of
S21, both measured at Coupl. Rev), with U_D = √(U_I² + U_C²). A test of
0.8–0.15 measured the isolation Out → Coupl. Fwd: then D = C_fwd − I. The VSWR
of each port comes from one measurement (In and Out from the main line), with
U_VSWR = 2·U_ρ/(1 − ρ)², U_ρ = ρ·ln10/20·U_dB; the uncertainty of a
transmission is that of its S-parameter, U_τ = U_φ/(360°·f) that of the delay.

The specification (``CouplerSpecification``) is that of the manufacturer, in
positive dB and VSWR, by bands (``core/bands.py``: each value up to the upper
frequency of its band):
coupling window (minimum and maximum, or nominal ± tolerance), maximum insertion
loss, minimum directivity, minimum isolation (by default the minimum coupling
plus the minimum directivity, as the certificates of the laboratory), maximum
VSWR of the main line and of the coupled lines. The test template only adds
tolerances on the extreme values (0.18): t_IL, t_C and t_D in dB and t_VSWR in %,
whether the coupling is given as minimum and maximum or as nominal ± tolerance.
In the sign of the S-parameters (dB, negative):

    −(C_max + t_C) ≤ C_fwd, C_rev ≤ −(C_min − t_C)        IL_fwd, IL_rev ≥ −(IL_max + t_IL)
    I ≤ −(I_min − t_C − t_D)                                D ≥ D_min − t_D
    VSWR ≤ VSWR_max · (1 + t_VSWR/100)

Each point of the frequency range of use (the nominal range of the coupler,
inside the frequencies of the test) is compared with its limit; the margin is
positive when it passes. Points, ports or traces under a limitation of use
(``procedures/limitations.py``) are not evaluated.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from calelektra.catalog.model import LEGACY_COUPLER_PORTS
from calelektra.core.bands import BandValues
from calelektra.core.frequency import FrequencyRange
from calelektra.core.networks import group_delay, smoothed
from calelektra.core.units import format_frequency
from calelektra.procedures.model import COUPLER_PORTS
from calelektra.procedures.results import db

IN, OUT, FWD, REV = COUPLER_PORTS
LN10_20 = math.log(10) / 20


# ── pairs ──────────────────────────────────────────────────────────────────
def pair_name(first: str, second: str) -> str:
    return f"{first}-{second}"


def pair_ports(name: str) -> tuple[str, str]:
    first, _, second = name.partition("-")
    return first, second


def current_pair_name(name: str) -> str:
    """Name of a pair with the current names of the ports (records before 0.8.3: «ENTRADA-SALIDA» → «In-Out»)."""
    first, second = pair_ports(name)
    if first in LEGACY_COUPLER_PORTS and second in LEGACY_COUPLER_PORTS:
        return pair_name(LEGACY_COUPLER_PORTS[first], LEGACY_COUPLER_PORTS[second])
    return name


TRANSMISSION_SYMBOLS = {
    frozenset({IN, OUT}): "IL",
    frozenset({IN, FWD}): "C",
    frozenset({OUT, REV}): "C",
    frozenset({OUT, FWD}): "I",
    frozenset({IN, REV}): "I",
}


def transmission_symbol(name: str) -> str | None:
    """IL, C or I: the quantity of the coupler given by the transmission of the pair (``None``: none)."""
    return TRANSMISSION_SYMBOLS.get(frozenset(pair_ports(name)))


def return_loss_sources(names: list[str]) -> dict[str, tuple[str, int]]:
    """Port → (pair, 0 or 1: its position in the pair) whose reflection gives the VSWR of the port.

    In and Out come from the In–Out pair when it is measured; every other port (and In or Out
    without that pair) from the first measured pair that has it.
    """
    through = next((name for name in names if set(pair_ports(name)) == {IN, OUT}), None)
    sources: dict[str, tuple[str, int]] = {}
    for port in COUPLER_PORTS:
        candidates = [name for name in names if port in pair_ports(name)]
        if port in (IN, OUT) and through is not None:
            candidates.insert(0, through)
        if candidates:
            sources[port] = (candidates[0], pair_ports(candidates[0]).index(port))
    return sources


def port_return_losses(data: Mapping[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Return loss (dB, positive) of each port measured, from the pair given by :func:`return_loss_sources`."""
    return {port: -db(data[name][:, index, index]) for port, (name, index) in return_loss_sources(list(data)).items()}


def pair_transmission_losses(data: Mapping[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Transmission loss (dB, positive) of each pair: −|S21|, from its port on P1 to its port on P2."""
    return {name: -db(s[:, 1, 0]) for name, s in data.items()}


def _transmission(names: list[str], source: str, target: str) -> tuple[str, str] | None:
    """(pair, parameter) of S(target ← source): S21 of «source-target», S12 of «target-source»."""
    if pair_name(source, target) in names:
        return pair_name(source, target), "S21"
    if pair_name(target, source) in names:
        return pair_name(target, source), "S12"
    return None


# ── quantities ─────────────────────────────────────────────────────────────
@dataclass
class CouplerTrace:
    """A quantity of the coupler at each frequency, with its expanded uncertainty (NaN where there is none)."""

    key: str  # vswr_in, vswr_out, vswr_cpl_fwd, vswr_cpl_rev, il_fwd, il_rev, cpl_fwd, cpl_rev, iso, dir, delay
    name: str
    unit: str  # «» (VSWR), «dB» or «ns»
    values: np.ndarray
    uncertainty: np.ndarray
    source: str  # where it comes from: «S11 de In-Out»
    phase: np.ndarray | None = None  # degrees, of a transmission
    phase_uncertainty: np.ndarray | None = None

    @property
    def shown(self) -> np.ndarray:
        """As the tables and the charts show it: the VSWR smoothed over 1 % of the points (the delay already is)."""
        return smoothed(self.values) if self.key.startswith("vswr") else self.values


TRACE_NAMES = {
    "vswr_in": ("VSWR puerto In", ""),
    "vswr_out": ("VSWR puerto Out", ""),
    "vswr_cpl_fwd": ("VSWR puerto Coupl. Fwd", ""),
    "vswr_cpl_rev": ("VSWR puerto Coupl. Rev", ""),
    "il_fwd": ("Pérdida de inserción Fwd", "dB"),
    "il_rev": ("Pérdida de inserción Rev", "dB"),
    "cpl_fwd": ("Acoplamiento Fwd", "dB"),
    "cpl_rev": ("Acoplamiento Rev", "dB"),
    "iso": ("Aislamiento (acoplamiento + directividad)", "dB"),
    "dir": ("Directividad", "dB"),
    "delay": ("Desfase de grupo de la línea principal", "ns"),
}
PORT_TRACES = {IN: "vswr_in", OUT: "vswr_out", FWD: "vswr_cpl_fwd", REV: "vswr_cpl_rev"}


def _uncertainty_of(uncertainty: Mapping[str, Any] | None, pair: str, parameter: str, points: int) -> tuple[np.ndarray, np.ndarray]:
    """(U dB, U °) of a parameter of a pair: ``TraceUncertainty`` or (U dB, U °); NaN without uncertainty."""
    trace = ((uncertainty or {}).get(pair) or {}).get(parameter)
    if trace is None:
        return np.full(points, np.nan), np.full(points, np.nan)
    if hasattr(trace, "magnitude_db"):
        u_db, u_deg = trace.magnitude_db, trace.phase_deg
    else:
        u_db, u_deg = trace
    u_db, u_deg = np.asarray(u_db, dtype=float), np.asarray(u_deg, dtype=float)
    if len(u_db) != points:
        return np.full(points, np.nan), np.full(points, np.nan)
    return u_db, u_deg


INDEX = {"S11": (0, 0), "S21": (1, 0), "S12": (0, 1), "S22": (1, 1)}


def coupler_traces(
    frequencies: np.ndarray, data: Mapping[str, np.ndarray], uncertainty: Mapping[str, Mapping[str, Any]] | None = None
) -> dict[str, CouplerTrace]:
    """The quantities of the coupler that the measured pairs give (all of them on the frequencies of the test)."""
    f = np.asarray(frequencies, dtype=float)
    data = {current_pair_name(name): np.asarray(s) for name, s in data.items()}
    uncertainty = {current_pair_name(name): value for name, value in (uncertainty or {}).items()}
    names = list(data)
    points = len(f)
    traces: dict[str, CouplerTrace] = {}

    def add(key: str, values: np.ndarray, u: np.ndarray, source: str, phase=None, phase_u=None) -> None:
        name, unit = TRACE_NAMES[key]
        traces[key] = CouplerTrace(key, name, unit, np.asarray(values, dtype=float), np.asarray(u, dtype=float), source, phase, phase_u)

    with np.errstate(divide="ignore", invalid="ignore"):
        for port, (pair, index) in return_loss_sources(names).items():
            parameter = f"S{index + 1}{index + 1}"
            rho = np.abs(data[pair][:, index, index])
            u_db, _ = _uncertainty_of(uncertainty, pair, parameter, points)
            u_rho = rho * LN10_20 * u_db
            vswr = np.where(rho < 1, (1 + rho) / (1 - rho), np.inf)
            add(PORT_TRACES[port], vswr, 2 * u_rho / (1 - rho) ** 2, f"{parameter} de {pair}")
        for key, source, target in (("il_fwd", IN, OUT), ("il_rev", OUT, IN), ("cpl_fwd", IN, FWD), ("cpl_rev", OUT, REV), ("iso", IN, REV)):
            found = _transmission(names, source, target)
            if found is None and key == "iso":
                found = _transmission(names, OUT, FWD)  # the isolation at Coupl. Fwd (tests of 0.8 – 0.15)
            if found is None:
                continue
            pair, parameter = found
            values = data[pair][:, INDEX[parameter][0], INDEX[parameter][1]]
            u_db, u_deg = _uncertainty_of(uncertainty, pair, parameter, points)
            add(key, db(values), u_db, f"{parameter} de {pair}", np.degrees(np.angle(values)), u_deg)
        if "iso" in traces:
            at_rev = traces["iso"].source.endswith(pair_name(IN, REV)) or traces["iso"].source.endswith(pair_name(REV, IN))
            coupling = traces.get("cpl_rev" if at_rev else "cpl_fwd")
            if coupling is not None:
                add(
                    "dir",
                    coupling.values - traces["iso"].values,
                    np.sqrt(traces["iso"].uncertainty ** 2 + coupling.uncertainty ** 2),
                    f"{traces['iso'].name.split(' (')[0]} − {coupling.name.lower()}",
                )
        main = _transmission(names, IN, OUT)
        if main is not None and points >= 3:
            pair, parameter = main
            values = data[pair][:, INDEX[parameter][0], INDEX[parameter][1]]
            _, u_deg = _uncertainty_of(uncertainty, pair, parameter, points)
            add("delay", group_delay(f, values) * 1e9, np.where(f > 0, u_deg / (360.0 * f) * 1e9, np.nan), f"{parameter} de {pair}")
    return traces


# ── specification ──────────────────────────────────────────────────────────
SPEC_FIELDS = {
    "acoplamiento_min_db": "coupling_min",
    "acoplamiento_max_db": "coupling_max",
    "tolerancia_acoplamiento_db": "coupling_tolerance",
    "perdidas_insercion_max_db": "insertion_loss_max",
    "directividad_min_db": "directivity_min",
    "aislamiento_min_db": "isolation_min",
    "vswr_linea_principal_max": "vswr_main_max",
    "vswr_acoplados_max": "vswr_coupled_max",
}
COUPLER_FIELDS = ("acoplamiento_nominal_db", *SPEC_FIELDS, "perdidas_retorno_min_db")
EXTRA_TOLERANCE = "tolerancia_adicional_db"  # before 0.18: one tolerance of the template on the coupling, the IL and the isolation
TOLERANCES_KEY = "tolerancias_adicionales"  # of the test template (0.18): on the extreme values of the specification
TOLERANCES = {  # key → (the quantity, with its article; unit)
    "perdida_insercion_db": ("la pérdida de inserción", "dB"),
    "acoplamiento_db": ("el acoplamiento", "dB"),
    "directividad_db": ("la directividad", "dB"),
    "vswr_pct": ("el VSWR", "%"),
}


def coupler_tolerances(criteria: Mapping[str, Any] | None) -> dict[str, float]:
    """The additional tolerances of a template (or of a record): those of 0.18, or the single one of 0.16 – 0.17
    (``tolerancia_adicional_db``: on the coupling and the insertion loss, so on the isolation too)."""
    criteria = criteria or {}
    found = {key: 0.0 for key in TOLERANCES}
    legacy = criteria.get(EXTRA_TOLERANCE)
    if legacy:
        found["perdida_insercion_db"] = found["acoplamiento_db"] = float(legacy)
    for key, value in (criteria.get(TOLERANCES_KEY) or {}).items():
        if key in found and value is not None:
            found[key] = float(value)
    return found
ORIGIN_KEY = "origen"  # where each value comes from: equipo (own tolerance), plantilla, modelo or grupo
MANUFACTURER_KEY = "fabricante"  # the specification of the manufacturer (model or group), when the criteria differ


def _bands(value: Any) -> BandValues | None:
    if value is None or value == "":
        return None
    return BandValues.parse(value)


def vswr_of_return_loss(return_loss_db: float) -> float:
    gamma = 10 ** (-return_loss_db / 20)
    return (1 + gamma) / (1 - gamma)


@dataclass
class CouplerSpecification:
    """The specification of the manufacturer (positive dB, VSWR) and the tolerance added by the test template."""

    nominal_coupling: float | None = None
    coupling_min: BandValues | None = None
    coupling_max: BandValues | None = None
    coupling_tolerance: BandValues | None = None
    insertion_loss_max: BandValues | None = None
    directivity_min: BandValues | None = None
    isolation_min: BandValues | None = None
    vswr_main_max: BandValues | None = None
    vswr_coupled_max: BandValues | None = None
    tolerances: dict[str, float] = field(default_factory=lambda: {key: 0.0 for key in TOLERANCES})  # of the template
    nominal_range: FrequencyRange | None = None  # where it is evaluated
    problems: list[str] = field(default_factory=list)
    origin: dict[str, str] = field(default_factory=dict)  # key → equipo | plantilla | modelo | grupo
    manufacturer: dict[str, Any] = field(default_factory=dict)  # the values of the model or the group (key → YAML)

    @classmethod
    def from_fields(
        cls, fields: Mapping[str, Any], tolerances: Mapping[str, float] | float | None = None, nominal_range: FrequencyRange | None = None
    ) -> CouplerSpecification:
        """``tolerances``: the additional ones of the template (a number: the single one of 0.16 – 0.17)."""
        if not isinstance(tolerances, Mapping):
            tolerances = coupler_tolerances({EXTRA_TOLERANCE: tolerances})
        spec = cls(tolerances={**{key: 0.0 for key in TOLERANCES}, **{k: float(v or 0.0) for k, v in tolerances.items()}}, nominal_range=nominal_range)
        nominal = fields.get("acoplamiento_nominal_db")
        spec.nominal_coupling = float(nominal) if nominal is not None else None
        for key, attribute in SPEC_FIELDS.items():
            try:
                setattr(spec, attribute, _bands(fields.get(key)))
            except ValueError as exc:
                spec.problems.append(f"«{key}»: {exc}")
        legacy = fields.get("perdidas_retorno_min_db")  # before 0.16: one return loss for every port
        if legacy is not None:
            vswr = BandValues.single(round(vswr_of_return_loss(float(legacy)), 4))
            spec.vswr_main_max = spec.vswr_main_max or vswr
            spec.vswr_coupled_max = spec.vswr_coupled_max or vswr
        if spec.coupling_tolerance is not None and spec.nominal_coupling is None and spec.coupling_min is None:
            spec.problems.append("hay tolerancia del acoplamiento pero no acoplamiento nominal: no se evalúa el acoplamiento")
        return spec

    # ── limits ─────────────────────────────────────────────────────────────
    def coupling_window(self) -> tuple[BandValues | None, BandValues | None]:
        """Minimum and maximum coupling (dB): those given or, without them, the nominal ± the tolerance."""
        low, high = self.coupling_min, self.coupling_max
        if low is None and high is None and self.coupling_tolerance is not None and self.nominal_coupling is not None:
            nominal = self.nominal_coupling
            return self.coupling_tolerance.map(lambda t: nominal - t), self.coupling_tolerance.map(lambda t: nominal + t)
        return low, high

    def isolation_limit(self) -> BandValues | None:
        """Minimum isolation (dB): the one given or the minimum coupling + the minimum directivity."""
        if self.isolation_min is not None:
            return self.isolation_min
        low, _ = self.coupling_window()
        if low is None or self.directivity_min is None:
            return None
        return _combine(low, self.directivity_min, lambda a, b: a + b)

    @property
    def empty(self) -> bool:
        low, high = self.coupling_window()
        return all(
            item is None
            for item in (low, high, self.insertion_loss_max, self.directivity_min, self.isolation_limit(), self.vswr_main_max, self.vswr_coupled_max)
        )

    def inside(self, frequencies: np.ndarray) -> np.ndarray:
        f = np.asarray(frequencies, dtype=float)
        if self.nominal_range is None:
            return np.ones(len(f), dtype=bool)
        return (f >= self.nominal_range.start * (1 - 1e-12)) & (f <= self.nominal_range.stop * (1 + 1e-12))

    def limits(self, frequencies: np.ndarray) -> dict[str, np.ndarray]:
        """Limits at each frequency, in the sign of the S-parameters (dB) and in VSWR; NaN where there is none."""
        f = np.asarray(frequencies, dtype=float)
        nan = np.full(len(f), np.nan)
        t_il, t_c, t_d = (self.tolerances.get(key, 0.0) for key in ("perdida_insercion_db", "acoplamiento_db", "directividad_db"))
        factor = 1 + self.tolerances.get("vswr_pct", 0.0) / 100

        def at(bands: BandValues | None) -> np.ndarray:
            return bands.at(f) if bands is not None else nan.copy()

        low, high = self.coupling_window()
        isolation = self.isolation_limit()
        out = {
            "cpl_low": -(at(high) + t_c),  # the coupling Fwd / Rev (S21) ≥ this
            "cpl_high": -(at(low) - t_c),  # … and ≤ this
            "il_low": -(at(self.insertion_loss_max) + t_il),
            "iso_high": -(at(isolation) - t_c - t_d),  # isolation = coupling + directivity
            "dir_low": at(self.directivity_min) - t_d,
            "vswr_main": at(self.vswr_main_max) * factor,
            "vswr_coupled": at(self.vswr_coupled_max) * factor,
        }
        outside = ~self.inside(f)
        for values in out.values():
            values[outside] = np.nan
        return out

    # ── texts ──────────────────────────────────────────────────────────────
    def criteria_lines(self, span: FrequencyRange | None = None) -> list[tuple[str, list[str]]]:
        """The acceptance criteria as the certificates of the laboratory write them: (quantity, lines)."""
        span = span or self.nominal_range
        found: list[tuple[str, list[str]]] = []
        low, high = self.coupling_window()
        if self.coupling_min is None and self.coupling_max is None and self.coupling_tolerance is not None and self.nominal_coupling is not None:
            found.append(("Acoplamiento", [f"{_n(self.nominal_coupling)} dB ± {_n(v)} dB {where}" for where, v in _pieces(self.coupling_tolerance, span)]))
        elif low is not None or high is not None:
            lines = [f"{_n(v)} dB mínimo {where}" for where, v in _pieces(low, span)] if low is not None else []
            lines += [f"{_n(v)} dB máximo {where}" for where, v in _pieces(high, span)] if high is not None else []
            found.append(("Acoplamiento", lines))
        for label, bands, word in (
            ("Pérdida de inserción", self.insertion_loss_max, "máximo"),
            ("Directividad", self.directivity_min, "mínimo"),
            ("Aislamiento", self.isolation_min, "mínimo"),
        ):
            if bands is not None:
                found.append((label, [f"{_n(v, 2 if label == 'Pérdida de inserción' else 1)} dB {word} {where}" for where, v in _pieces(bands, span)]))
        vswr = []
        if self.vswr_main_max is not None:
            vswr.append(f"Línea principal (entrada/salida): {_vswr_text(self.vswr_main_max, span)}")
        if self.vswr_coupled_max is not None:
            vswr.append(f"Líneas acopladas: {_vswr_text(self.vswr_coupled_max, span)}")
        if vswr:
            found.append(("VSWR máximo", vswr))
        extra = self.tolerance_texts()
        if extra:
            found.append(("Tolerancias adicionales", extra))
        return found

    @property
    def has_tolerances(self) -> bool:
        return any(value for value in self.tolerances.values())

    def tolerance_texts(self) -> list[str]:
        """«0.5 dB sobre el acoplamiento», «5 % sobre el VSWR»: the additional tolerances of the template."""
        texts = []
        for key, (name, unit) in TOLERANCES.items():
            value = self.tolerances.get(key, 0.0)
            if value:
                texts.append(f"{_n(value)} {unit} sobre {name}")
        return texts

    def describe(self) -> str:
        return "; ".join(f"{name}: {', '.join(lines)}" for name, lines in self.criteria_lines())

    # ── record ─────────────────────────────────────────────────────────────
    def to_record(self) -> dict[str, Any]:
        """As the test record keeps it (``valores_nominales``)."""
        data: dict[str, Any] = {"acoplamiento_nominal_db": self.nominal_coupling}
        for key, attribute in SPEC_FIELDS.items():
            value = getattr(self, attribute)
            data[key] = value.to_yaml() if value is not None else None
        if self.has_tolerances:
            data[TOLERANCES_KEY] = {key: value for key, value in self.tolerances.items() if value}
        if self.nominal_range is not None:
            data["rango_hz"] = [self.nominal_range.start, self.nominal_range.stop]
        if self.origin:
            data[ORIGIN_KEY] = dict(self.origin)
        if any(where in ("equipo", "plantilla") for where in self.origin.values()) or self.has_tolerances:
            data[MANUFACTURER_KEY] = {key: value for key, value in self.manufacturer.items() if key in SPEC_FIELDS and value is not None}
        return {key: value for key, value in data.items() if value is not None}

    @classmethod
    def from_record(cls, data: Mapping[str, Any] | None) -> CouplerSpecification | None:
        """The specification kept in a test record (that of 0.8.3 – 0.15, scalar limits, too)."""
        if not data:
            return None
        span = data.get("rango_hz")
        try:
            nominal_range = FrequencyRange(float(span[0]), float(span[1])) if span else None
        except (TypeError, ValueError, IndexError):
            nominal_range = None
        fields = dict(data)
        for item in data.get("limites", []) or []:  # before 0.16
            key, value = item.get("magnitud"), item.get("valor")
            if key == "acoplamiento":
                fields.update(acoplamiento_nominal_db=value, tolerancia_acoplamiento_db=item.get("tolerancia"))
            elif key == "perdidas_insercion":
                fields["perdidas_insercion_max_db"] = value
            elif key in ("aislamiento", "directividad"):
                fields[f"{key}_min_db"] = value
            elif key == "perdidas_retorno":
                fields["perdidas_retorno_min_db"] = value
        spec = cls.from_fields(fields, coupler_tolerances(data), nominal_range)
        spec.origin = dict(data.get(ORIGIN_KEY) or {})
        spec.manufacturer = dict(data.get(MANUFACTURER_KEY) or {})
        return spec

    def manufacturer_specification(self) -> CouplerSpecification | None:
        """The specification of the manufacturer, when the criteria are not it (own tolerances, template, tolerance)."""
        if not self.manufacturer and not self.has_tolerances:
            return None
        values = dict(self.manufacturer) | {"acoplamiento_nominal_db": self.nominal_coupling}
        return CouplerSpecification.from_fields(values, None, self.nominal_range)

    def declared_specification(self) -> CouplerSpecification:
        """The criteria as the certificate writes them: those declared by the manufacturer where it declares them
        (the own tolerances and those of the template are said in comments), the others as evaluated."""
        manufacturer = self.manufacturer_specification()
        if manufacturer is None:
            return self
        declared = replace(self, tolerances={key: 0.0 for key in TOLERANCES}, problems=[], origin=dict(self.origin), manufacturer=dict(self.manufacturer))
        for attribute in SPEC_FIELDS.values():
            if getattr(manufacturer, attribute) is not None:
                setattr(declared, attribute, getattr(manufacturer, attribute))
        return declared


def _combine(a: BandValues, b: BandValues, function) -> BandValues:
    """``function`` of two values by bands, band by band (the edges of both)."""
    edges = sorted({upper for item in (a, b) for upper in item.limits})
    last_open = a.bands[-1][0] is None and b.bands[-1][0] is None
    uppers: list[float | None] = list(edges) + ([None] if last_open else [])
    bands = []
    for upper in uppers:
        probe = upper if upper is not None else (edges[-1] * 2 if edges else 1.0)
        x, y = float(a.at([probe])[0]), float(b.at([probe])[0])
        bands.append((upper, function(x, y) if math.isfinite(x) and math.isfinite(y) else math.nan))
    if not any(math.isfinite(value) for _, value in bands):
        return BandValues.single(function(a.values[0], b.values[0]))
    return BandValues(tuple(bands))


def _n(value: float, digits: int = 1) -> str:
    """The figures of a datasheet: «33», «37.5», «0.20» (point, as the criteria of the certificates)."""
    text = f"{value:.{digits}f}"
    if digits == 1:
        text = text.rstrip("0").rstrip(".") if text.endswith(".0") else text
    return text


def _mhz(value: float) -> str:
    return f"{value / 1e6:g} MHz"


def _spans(bands: BandValues, span: FrequencyRange | None) -> list[tuple[float, float, float]]:
    """(from, to, value) of each band with a value, inside ``span``: each band is kept up to its upper frequency."""
    found, previous = [], -math.inf
    for upper, value in bands.bands:
        top = upper if upper is not None else math.inf
        low, previous = previous, top
        if span is not None:
            low, top = max(low, span.start), min(top, span.stop)
        if top < low or not math.isfinite(value):
            continue
        found.append((low, top, value))
    return found


def _where(low: float, top: float) -> str:
    """«en el rango 900 MHz a 1050 MHz»; «a 900 MHz» for a band that only reaches the start of the range."""
    if not math.isfinite(low):
        return f"hasta {_mhz(top)}" if math.isfinite(top) else ""
    if not math.isfinite(top):
        return f"desde {_mhz(low)}"
    return f"a {_mhz(top)}" if math.isclose(low, top) else f"en el rango {_mhz(low)} a {_mhz(top)}"


def _pieces(bands: BandValues, span: FrequencyRange | None) -> list[tuple[str, float]]:
    """(where, value) of each band: «en el rango 900 MHz a 1050 MHz», «en el rango de frecuencias de …» for one value."""
    if bands.is_single:
        where = f"en el rango de frecuencias de {format_frequency(span.start)} a {format_frequency(span.stop)}" if span else ""
        return [(where, bands.values[0])]
    return [(_where(low, top), value) for low, top, value in _spans(bands, span)]


def _vswr_text(bands: BandValues, span: FrequencyRange | None) -> str:
    if bands.is_single:
        return f"≤ {bands.values[0]:.2f}:1"
    parts = []
    for low, top, value in _spans(bands, span):
        where = f"{_mhz(top)}" if math.isclose(low, top) else f"{low / 1e6:g}-{top / 1e6:g} MHz"
        parts.append(f"≤ {value:.2f}:1 ({where})")
    return " y ".join(parts)


# ── pass / fail ────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Criterion:
    key: str
    name: str
    unit: str
    traces: tuple[tuple[str, str], ...]  # (label, trace)
    limits: tuple[str, ...]  # one limit (with ``kind``) or two: the coupling window
    kind: str  # minimo | maximo | ventana


CRITERIA = (
    Criterion("vswr_linea_principal", "VSWR de la línea principal", "", (("In", "vswr_in"), ("Out", "vswr_out")), ("vswr_main",), "maximo"),
    Criterion("vswr_acoplados", "VSWR de las líneas acopladas", "", (("Coupl. Fwd", "vswr_cpl_fwd"), ("Coupl. Rev", "vswr_cpl_rev")), ("vswr_coupled",), "maximo"),
    Criterion("perdida_insercion", "Pérdida de inserción", "dB", (("Fwd", "il_fwd"), ("Rev", "il_rev")), ("il_low",), "minimo"),
    Criterion("acoplamiento", "Acoplamiento", "dB", (("Fwd", "cpl_fwd"), ("Rev", "cpl_rev")), ("cpl_low", "cpl_high"), "ventana"),
    Criterion("aislamiento", "Aislamiento (acoplamiento + directividad)", "dB", (("I", "iso"),), ("iso_high",), "maximo"),
    Criterion("directividad", "Directividad", "dB", (("D", "dir"),), ("dir_low",), "minimo"),
)


def _state(passed: bool | None) -> str:
    return "PASA" if passed else ("FALLA" if passed is False else "NO_EVALUADO")


def _margin(values: np.ndarray, limits: list[np.ndarray], kind: str) -> np.ndarray:
    with np.errstate(invalid="ignore"):
        if kind == "minimo":
            return values - limits[0]
        if kind == "maximo":
            return limits[0] - values
        low = values - limits[0]
        high = limits[1] - values
        return np.where(np.isnan(low), high, np.where(np.isnan(high), low, np.minimum(low, high)))


def _limit_text(criterion: Criterion, limits: list[np.ndarray], index: int) -> str:
    unit = f" {criterion.unit}" if criterion.unit else ""
    values = [limit[index] for limit in limits if np.isfinite(limit[index])]
    return ", ".join(f"{value:.4g}" for value in values) + unit


def evaluate_coupler(
    frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: CouplerSpecification, excluded: Mapping[str, np.ndarray] | None = None
) -> list[dict]:
    """Pass / fail of each criterion with a limit, as entries of the test record (``evaluacion``).

    ``excluded``: trace → points not evaluated (a limitation of use: its port, its trace or a frequency range).
    """
    f = np.asarray(frequencies, dtype=float)
    return evaluate_points(f, traces, spec.limits(f), spec.inside(f), CRITERIA, lambda key: _criterion_text(spec, key), excluded)


def evaluate_points(
    frequencies: np.ndarray,
    traces: Mapping[str, CouplerTrace],
    limits: Mapping[str, np.ndarray],
    inside: np.ndarray,
    criteria: tuple[Criterion, ...],
    criterion_text,
    excluded: Mapping[str, np.ndarray] | None = None,
    missing: str = "los pares medidos no la dan",
) -> list[dict]:
    """Each point of the range of use (``inside``) of each trace against the limits of its criterion (a coupler, an
    attenuator): an entry of the record per criterion whose limit is declared somewhere, with its parameters."""
    f = np.asarray(frequencies, dtype=float)
    entries = []
    for criterion in criteria:
        arrays = [limits[key] for key in criterion.limits]
        if not any(np.isfinite(array).any() for array in arrays):
            continue  # the manufacturer does not declare it
        parameters = []
        details = []
        for label, key in criterion.traces:
            trace = traces.get(key)
            if trace is None:
                continue
            values = trace.values
            limited = np.asarray((excluded or {}).get(key, np.zeros(len(f), dtype=bool)), dtype=bool)
            given = np.zeros(len(f), dtype=bool)
            for array in arrays:
                given |= np.isfinite(array)
            valid = inside & given & np.isfinite(values) & ~limited
            margins = _margin(values, arrays, criterion.kind)
            evaluated = int(valid.sum())
            failed = int((margins[valid] < 0).sum()) if evaluated else 0
            passed = None if evaluated == 0 else failed == 0
            parameter: dict[str, Any] = {
                "parametro": label,
                "traza": key,
                "resultado": "LIMITADO" if evaluated == 0 and limited.any() else _state(passed),
                "evaluados": evaluated,
                "fallos": failed,
                "fuera_de_rango": int((~inside).sum()),
                "limitados": int((limited & inside).sum()),
            }
            if evaluated:
                worst = int(np.flatnonzero(valid)[np.argmin(margins[valid])])
                parameter.update(
                    margen_minimo=round(float(margins[worst]), 4),
                    frecuencia=format_frequency(float(f[worst]), decimal="."),
                    valor=round(float(values[worst]), 4),
                    limite=_limit_text(criterion, arrays, worst),
                )
                state = "pasa" if passed else f"FALLA en {failed} de {evaluated} puntos"
                unit = f" {criterion.unit}" if criterion.unit else ""
                details.append(
                    f"{criterion.name} {label}: {state}; peor {values[worst]:.4f}{unit} a {format_frequency(float(f[worst]))} "
                    f"(límite {parameter['limite']}, margen {margins[worst]:+.4f})"
                )
            elif limited.any():
                details.append(f"{criterion.name} {label}: no se evalúa (limitación de uso)")
            parameters.append(parameter)
        states = [p["resultado"] for p in parameters]
        if not parameters:
            result = "NO_EVALUADO"
            details.append(f"{criterion.name}: {missing}")
        elif "FALLA" in states:
            result = "FALLA"
        elif "PASA" in states:
            result = "PASA"
        else:
            result = "LIMITADO" if "LIMITADO" in states else "NO_EVALUADO"
        margins_found = [p["margen_minimo"] for p in parameters if p.get("margen_minimo") is not None]
        entries.append(
            {
                "nombre": criterion.name,
                "clave": criterion.key,
                "criterio": criterion_text(criterion.key) or criterion.name,
                "unidad": criterion.unit,
                "resultado": result,
                "margen_minimo": min(margins_found) if margins_found else None,
                "parametros": parameters,
                "detalle": details,
            }
        )
    return entries


def coupler_failures(frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: CouplerSpecification) -> dict[str, np.ndarray]:
    """Trace → points that fail a criterion (inside the range of the specification): the proposals of limitations."""
    f = np.asarray(frequencies, dtype=float)
    return failing_points(f, traces, spec.limits(f), spec.inside(f), CRITERIA)


def failing_points(
    frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], limits: Mapping[str, np.ndarray], inside: np.ndarray, criteria: tuple[Criterion, ...]
) -> dict[str, np.ndarray]:
    """Trace → points that fail a criterion of ``criteria`` inside ``inside``."""
    f = np.asarray(frequencies, dtype=float)
    found: dict[str, np.ndarray] = {}
    for criterion in criteria:
        arrays = [limits[key] for key in criterion.limits]
        given = np.zeros(len(f), dtype=bool)
        for array in arrays:
            given |= np.isfinite(array)
        for _label, key in criterion.traces:
            trace = traces.get(key)
            if trace is None:
                continue
            with np.errstate(invalid="ignore"):
                failing = inside & given & np.isfinite(trace.values) & (_margin(trace.values, arrays, criterion.kind) < 0)
            if failing.any():
                found[key] = found.get(key, np.zeros(len(f), dtype=bool)) | failing
    return found


def _criterion_text(spec: CouplerSpecification, key: str) -> str:
    """The criterion of an entry, as the certificate writes it."""
    if key.startswith("vswr"):
        start = "Línea principal" if key == "vswr_linea_principal" else "Líneas acopladas"
        lines = [line for name, lines in spec.criteria_lines() if name == "VSWR máximo" for line in lines if line.startswith(start)]
        return "; ".join(line.split(": ", 1)[-1] for line in lines)
    text = "; ".join(", ".join(lines) for name, lines in spec.criteria_lines() if _matches(name, key))
    if not text and key == "aislamiento" and spec.isolation_limit() is not None:
        t = spec.tolerances.get("acoplamiento_db", 0.0) + spec.tolerances.get("directividad_db", 0.0)
        return "acoplamiento mínimo + directividad mínima" + (f" − {_n(t)} dB" if t else "")
    return text


def _matches(name: str, key: str) -> bool:
    return {
        "Acoplamiento": "acoplamiento",
        "Pérdida de inserción": "perdida_insercion",
        "Directividad": "directividad",
        "Aislamiento": "aislamiento",
    }.get(name) == key or (name == "VSWR máximo" and key.startswith("vswr"))


def coupler_verdict(entries: list[dict]) -> str:
    """FALLA if a criterion fails; PASA_CON_LIMITACIONES if what passes leaves points or parameters out by a limitation."""
    states = [entry.get("resultado") for entry in entries]
    if "FALLA" in states:
        return "FALLA"
    limited = "LIMITADO" in states or any(p.get("limitados") for entry in entries for p in entry.get("parametros", []))
    if "PASA" in states:
        return "PASA_CON_LIMITACIONES" if limited else "PASA"
    if limited:
        return "PASA_CON_LIMITACIONES"
    return "NO_EVALUADO" if states else "SIN_ESPECIFICACIONES"


def coupler_summary(frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: CouplerSpecification | None) -> dict[str, Any]:
    """``resultados.acoplador`` of the record: range of each quantity inside the range of use, and the minimum directivity."""
    f = np.asarray(frequencies, dtype=float)
    inside = spec.inside(f) if spec is not None else np.ones(len(f), dtype=bool)
    data: dict[str, Any] = {}
    for key, trace in traces.items():
        values = trace.values[inside & np.isfinite(trace.values)]
        if len(values):
            data[key] = {"min": round(float(values.min()), 4), "max": round(float(values.max()), 4)}
    directivity = traces.get("dir")
    if directivity is not None:
        valid = inside & np.isfinite(directivity.values)
        if valid.any():
            worst = int(np.flatnonzero(valid)[np.argmin(directivity.values[valid])])
            data["directividad_minima"] = {
                "valor_db": round(float(directivity.values[worst]), 4),
                "U_db": None if not np.isfinite(directivity.uncertainty[worst]) else round(float(directivity.uncertainty[worst]), 4),
                "frecuencia": format_frequency(float(f[worst]), decimal="."),
            }
    return data
