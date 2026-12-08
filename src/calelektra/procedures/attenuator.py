"""Fixed attenuator: its specification by bands, its quantities and its pass / fail (``docs/21``).

An attenuator is measured as a cable (``vna_2_puertos``, the same hardware
setup): its end A on P1 (port 1 of the test), its end B on P2. Its quantities,
at each frequency:

==================  ======================================================  ========================
key                 quantity                                                 from
==================  ======================================================  ========================
vswr_fwd            VSWR of port 1 (Fwd)                                     S11
vswr_rev            VSWR of port 2 (Rev)                                     S22
atenuacion_fwd      attenuation Fwd, A = −20·log10|S21| (dB, positive)      S21
atenuacion_rev      attenuation Rev                                          S12
retardo             group delay of S21 (ns): an optional characterization    S21
==================  ======================================================  ========================

with their expanded uncertainties as those of a cable (``cable_results.py``):
U_VSWR = 2·U_ρ/(1 − ρ)², U_A = U_dB of the transmission, U_τ = U_φ/(360°·f).
With the ambient conditions of the test, the attenuation adds the effect of
the temperature with the coefficient of the datasheet (0.20): the ambient
temperature can differ from that of the specifications (25 °C by default) by
up to ΔT = max |T − T_ref| over the test; the attenuation changes by up to
c · A_nom · ΔT, a rectangular distribution: u_T = c · A_nom · ΔT / √3 and
U_A = √(U_A,VNA² + (k · u_T)²).

The specification (``AttenuatorSpecification``) is that of the manufacturer,
in positive dB and VSWR, by bands (``core/bands.py``: each value up to the upper
frequency of its band): the nominal attenuation with its tolerances below and
above (``20 dB −0.5 / +0.8 dB``; one of them alone is ± that value; 0.20: no
minimum and maximum), the flatness of each band (± around the nominal, added to
the tolerance: that of the datasheets, half the variation of the attenuation in
the band) and the VSWR of both ports. The test template only adds tolerances on
the extreme values: t_A in dB, t_VSWR in %:

    A_nom − t_−(f) − F(f) − t_A ≤ A_fwd, A_rev ≤ A_nom + t_+(f) + F(f) + t_A
    VSWR_1, VSWR_2 ≤ VSWR_max · (1 + t_VSWR/100)

Each point of the range of use (the nominal range of the attenuator, inside
the frequencies of the test) is compared with its limit, as a coupler
(``coupler.evaluate_points``). Points, ports or traces under a limitation of
use are not evaluated.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from calelektra.core.bands import BandValues
from calelektra.core.frequency import FrequencyRange
from calelektra.core.networks import group_delay
from calelektra.core.units import UnitError, format_frequency, parse_frequency
from calelektra.procedures.coupler import (
    MANUFACTURER_KEY,
    ORIGIN_KEY,
    TOLERANCES_KEY,
    CouplerTrace,
    Criterion,
    _bands,
    _spans,
    evaluate_points,
    failing_points,
)
from calelektra.procedures.results import db

ATTENUATOR_CATEGORY = "atenuador"
NOMINAL = "atenuacion_nominal_db"
NOMINAL_FREQUENCY = "frecuencia_atenuacion_nominal"
SPEC_FIELDS = {  # field of the category → attribute of the specification
    "tolerancia_atenuacion_inferior_db": "tolerance_low",
    "tolerancia_atenuacion_superior_db": "tolerance_high",
    "planitud_max_db": "flatness",
    "vswr_max": "vswr_max",
}
COEFFICIENT = "coeficiente_temperatura_db_db_c"
REFERENCE_TEMPERATURE = "temperatura_referencia_c"
OPERATING_TEMPERATURE = "temperatura_funcionamiento_c"
TEMPERATURE_FIELDS = (COEFFICIENT, REFERENCE_TEMPERATURE, OPERATING_TEMPERATURE)
DEFAULT_REFERENCE_TEMPERATURE = 25.0  # «ELECTRICAL SPECIFICATIONS AT 25 °C»
ATTENUATOR_FIELDS = (NOMINAL, NOMINAL_FREQUENCY, *SPEC_FIELDS, *TEMPERATURE_FIELDS)
OBSOLETE_FIELDS = ("atenuacion_min_db", "atenuacion_max_db")  # 0.19: the attenuation is only the nominal ± its tolerances
CRITERIA_KEY = "criterios_atenuador"  # of the test template
DELAY_KEY = "caracterizacion_retardo"  # of ``criterios_atenuador``: the optional characterization of the group delay
TOLERANCES = {  # the additional tolerances of a template: key → (the quantity, with its article; unit)
    "atenuacion_db": ("la atenuación", "dB"),
    "vswr_pct": ("el VSWR", "%"),
}
TRACE_NAMES = {
    "vswr_fwd": ("VSWR del puerto 1 (Fwd)", ""),
    "vswr_rev": ("VSWR del puerto 2 (Rev)", ""),
    "atenuacion_fwd": ("Atenuación Fwd", "dB"),
    "atenuacion_rev": ("Atenuación Rev", "dB"),
    "retardo": ("Retardo de grupo (caracterización)", "ns"),
}
CRITERIA = (
    Criterion("atenuacion", "Atenuación", "dB", (("Fwd", "atenuacion_fwd"), ("Rev", "atenuacion_rev")), ("att_low", "att_high"), "ventana"),
    Criterion("vswr", "VSWR", "", (("Puerto 1", "vswr_fwd"), ("Puerto 2", "vswr_rev")), ("vswr",), "maximo"),
)
LN10_20 = math.log(10) / 20
INDEX = {"S11": (0, 0), "S21": (1, 0), "S12": (0, 1), "S22": (1, 1)}


def attenuator_tolerances(criteria: Mapping[str, Any] | None) -> dict[str, float]:
    """The additional tolerances of a template (``criterios_atenuador``) or of a record (that of the flatness of
    0.19 is no longer one: the flatness is of the model, added to its tolerance)."""
    found = {key: 0.0 for key in TOLERANCES}
    for key, value in ((criteria or {}).get(TOLERANCES_KEY) or {}).items():
        if key in found and value is not None:
            found[key] = float(value)
    return found


def delay_characterized(criteria: Mapping[str, Any] | None) -> bool:
    """Whether the template asks for the characterization of the group delay (optional; not by default)."""
    return bool((criteria or {}).get(DELAY_KEY, False))


def _frequency(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value) if isinstance(value, (int, float)) else parse_frequency(str(value))
    except (UnitError, ValueError):
        return None


def _number(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _span(value: Any) -> tuple[float, float] | None:
    """A range of numbers of a field (``rango_numero``): [−45, 100], «−45 – 100» or a ``NumberRange``."""
    if value is None:
        return None
    if hasattr(value, "low") and hasattr(value, "high"):
        return float(value.low), float(value.high)
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return float(value[0]), float(value[1])
        except (TypeError, ValueError):
            return None
    return None


def _freq(value: float) -> str:
    """«DC», «10 MHz», «12.4 GHz» (point, as the criteria of the certificates)."""
    if not math.isfinite(value):
        return "∞"
    return "DC" if value <= 0 else format_frequency(value, decimal=".")


def _n(value: float, digits: int = 2) -> str:
    """«20», «0.3», «0.25», «1.20» as the datasheets."""
    text = f"{value:.{digits}f}".rstrip("0").rstrip(".")
    return text or "0"


@dataclass
class AttenuatorSpecification:
    """The specification of the manufacturer (positive dB, VSWR) and the tolerances added by the test template."""

    nominal: float | None = None
    nominal_frequency: float | None = None
    tolerance_low: BandValues | None = None
    tolerance_high: BandValues | None = None
    flatness: BandValues | None = None  # ± around the nominal in each band, added to the tolerance
    vswr_max: BandValues | None = None
    temperature_coefficient: float | None = None  # dB/dB/°C
    reference_temperature: float = DEFAULT_REFERENCE_TEMPERATURE  # °C, that of the specifications
    operating_temperature: tuple[float, float] | None = None  # °C
    tolerances: dict[str, float] = field(default_factory=lambda: {key: 0.0 for key in TOLERANCES})  # of the template
    nominal_range: FrequencyRange | None = None  # where it is evaluated
    problems: list[str] = field(default_factory=list)
    origin: dict[str, str] = field(default_factory=dict)  # key → equipo | modelo | grupo
    manufacturer: dict[str, Any] = field(default_factory=dict)  # the values of the model or the group (key → YAML)

    @classmethod
    def from_fields(
        cls, fields: Mapping[str, Any], tolerances: Mapping[str, float] | None = None, nominal_range: FrequencyRange | None = None
    ) -> AttenuatorSpecification:
        spec = cls(tolerances={**{key: 0.0 for key in TOLERANCES}, **{k: float(v or 0.0) for k, v in (tolerances or {}).items() if k in TOLERANCES}})
        spec.nominal_range = nominal_range
        spec.nominal = _number(fields.get(NOMINAL))
        spec.nominal_frequency = _frequency(fields.get(NOMINAL_FREQUENCY))
        for key, attribute in SPEC_FIELDS.items():
            try:
                setattr(spec, attribute, _bands(fields.get(key)))
            except ValueError as exc:
                spec.problems.append(f"«{key}»: {exc}")
        spec.temperature_coefficient = _number(fields.get(COEFFICIENT))
        reference = _number(fields.get(REFERENCE_TEMPERATURE))
        spec.reference_temperature = reference if reference is not None else DEFAULT_REFERENCE_TEMPERATURE
        spec.operating_temperature = _span(fields.get(OPERATING_TEMPERATURE))
        if (spec.tolerance_low is not None or spec.tolerance_high is not None) and spec.nominal is None:
            spec.problems.append("hay tolerancia de la atenuación pero no atenuación nominal: no se evalúa la atenuación")
        if any(fields.get(key) not in (None, "") for key in OBSOLETE_FIELDS):
            spec.problems.append("la atenuación mínima y máxima ya no se usan (0.20): solo la nominal con sus tolerancias")
        return spec

    # ── limits ─────────────────────────────────────────────────────────────
    @property
    def by_tolerance(self) -> bool:
        """The attenuation has its window: the nominal with its tolerances."""
        return self.nominal is not None and (self.tolerance_low is not None or self.tolerance_high is not None)

    def attenuation_window(self, frequencies: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Minimum and maximum attenuation of the manufacturer at each frequency (dB): the nominal ∓ its tolerances ∓
        the flatness of the band (NaN where the tolerance is not declared; a band without flatness adds nothing)."""
        f = np.asarray(frequencies, dtype=float)
        nan = np.full(len(f), np.nan)
        if not self.by_tolerance:
            return nan, nan.copy()
        below = self.tolerance_low or self.tolerance_high
        above = self.tolerance_high or self.tolerance_low
        flatness = np.nan_to_num(self.flatness.at(f), nan=0.0) if self.flatness is not None else np.zeros(len(f))
        nominal = float(self.nominal)  # type: ignore[arg-type]
        return nominal - below.at(f) - flatness, nominal + above.at(f) + flatness  # type: ignore[union-attr]

    def inside(self, frequencies: np.ndarray) -> np.ndarray:
        f = np.asarray(frequencies, dtype=float)
        if self.nominal_range is None:
            return np.ones(len(f), dtype=bool)
        return (f >= self.nominal_range.start * (1 - 1e-12)) & (f <= self.nominal_range.stop * (1 + 1e-12))

    def limits(self, frequencies: np.ndarray) -> dict[str, np.ndarray]:
        """Limit of each criterion at each frequency, with the tolerances of the template (NaN: not declared there)."""
        f = np.asarray(frequencies, dtype=float)
        low, high = self.attenuation_window(f)
        t_a = self.tolerances.get("atenuacion_db", 0.0)
        factor = 1 + self.tolerances.get("vswr_pct", 0.0) / 100
        vswr = self.vswr_max.at(f) if self.vswr_max is not None else np.full(len(f), np.nan)
        out = {"att_low": low - t_a, "att_high": high + t_a, "vswr": vswr * factor}
        outside = ~self.inside(f)
        for values in out.values():
            values[outside] = np.nan
        return out

    @property
    def empty(self) -> bool:
        return not self.by_tolerance and self.vswr_max is None

    @property
    def has_tolerances(self) -> bool:
        return any(value for value in self.tolerances.values())

    # ── the temperature ────────────────────────────────────────────────────
    def temperature_deviation(self, conditions: Mapping[str, Any] | None) -> float | None:
        """ΔT = max |T − T_ref| over the ambient temperatures of the test (°C); None without them."""
        values = ((conditions or {}).get("temperatura_c") or {}) if (conditions or {}).get("estado") == "cargadas" else {}
        temperatures = [float(values[bound]) for bound in ("min", "max") if isinstance(values.get(bound), (int, float))]
        if not temperatures:
            return None
        return max(abs(t - self.reference_temperature) for t in temperatures)

    def temperature_uncertainty(self, conditions: Mapping[str, Any] | None, k: float = 2.0) -> float | None:
        """The expanded uncertainty of the attenuation (dB) for the temperature: k · c · A_nom · ΔT / √3 (rectangular);
        None without the coefficient, the nominal attenuation or the ambient conditions."""
        deviation = self.temperature_deviation(conditions)
        if deviation is None or self.temperature_coefficient is None or self.nominal is None:
            return None
        return k * abs(self.temperature_coefficient) * self.nominal * deviation / math.sqrt(3)

    def outside_operating(self, conditions: Mapping[str, Any] | None) -> list[float]:
        """Ambient temperatures of the test outside the operating range of the attenuator (°C)."""
        values = (conditions or {}).get("temperatura_c") or {}
        if self.operating_temperature is None:
            return []
        low, high = self.operating_temperature
        return [float(values[b]) for b in ("min", "max") if isinstance(values.get(b), (int, float)) and not low <= float(values[b]) <= high]

    # ── texts ──────────────────────────────────────────────────────────────
    def _where(self, low: float, top: float, span: FrequencyRange | None) -> str:
        if span is not None and math.isclose(low, span.start) and math.isclose(top, span.stop):
            return f"en el rango de frecuencias de {_freq(low)} a {_freq(top)}"
        if math.isclose(low, top):
            return f"a {_freq(top)}"
        return f"en el rango {_freq(low)} a {_freq(top)}"

    def _pieces(self, bands: BandValues, span: FrequencyRange | None) -> list[tuple[str, float]]:
        if bands.is_single and span is not None:
            return [(self._where(span.start, span.stop, span), bands.values[0])]
        return [(self._where(low, top, span), value) for low, top, value in _spans(bands, span)]

    def criteria_lines(self, span: FrequencyRange | None = None) -> list[tuple[str, list[str]]]:
        """The acceptance criteria as the certificate writes them: (quantity, lines)."""
        span = span or self.nominal_range
        found: list[tuple[str, list[str]]] = []
        if self.by_tolerance:
            below = self.tolerance_low or self.tolerance_high
            above = self.tolerance_high or self.tolerance_low
            assert below is not None and above is not None
            nominal = _n(float(self.nominal))  # type: ignore[arg-type]
            at = f" (nominal a {_freq(self.nominal_frequency)})" if self.nominal_frequency is not None else ""
            lines = []
            if below.is_single and above.is_single:
                minus, plus = below.values[0], above.values[0]
                tolerance = f"± {_n(minus)} dB" if math.isclose(minus, plus) else f"−{_n(minus)} dB / +{_n(plus)} dB"
                where = f" {self._where(span.start, span.stop, span)}" if span is not None else ""
                lines.append(f"{nominal} dB {tolerance}{where}{at}")
            else:
                edges = sorted(set(below.limits) | set(above.limits))
                previous = span.start if span else -math.inf
                for upper in edges + ([span.stop] if span and (not edges or edges[-1] < span.stop) else []):
                    top = min(upper, span.stop) if span else upper
                    minus, plus = float(below.at([upper])[0]), float(above.at([upper])[0])
                    if top >= previous and math.isfinite(minus) and math.isfinite(plus):
                        tolerance = f"± {_n(minus)} dB" if math.isclose(minus, plus) else f"−{_n(minus)} dB / +{_n(plus)} dB"
                        lines.append(f"{nominal} dB {tolerance} {self._where(previous, top, span)}")
                    previous = max(previous, top)
                if lines and at:
                    lines[0] += at
            if lines:
                found.append(("Atenuación", lines))
            if self.flatness is not None:
                found.append(("Planitud", [f"± {_n(v)} dB {where}" for where, v in self._pieces(self.flatness, span)]))
        if self.vswr_max is not None:
            found.append(("VSWR máximo", [self.vswr_text(span)]))
        extra = self.tolerance_texts()
        if extra:
            found.append(("Tolerancias adicionales", extra))
        return found

    def vswr_text(self, span: FrequencyRange | None = None) -> str:
        """«≤ 1.20:1 (DC – 4 GHz) y ≤ 1.25:1 (4 GHz – 8 GHz)» (puertos 1 y 2)."""
        assert self.vswr_max is not None
        span = span or self.nominal_range
        if self.vswr_max.is_single:
            return f"≤ {self.vswr_max.values[0]:.2f}:1"
        parts = [f"≤ {value:.2f}:1 ({_freq(low)} – {_freq(top)})" for low, top, value in _spans(self.vswr_max, span)]
        return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + f" y {parts[-1]}"

    def tolerance_texts(self) -> list[str]:
        """«0.1 dB sobre la atenuación», «5 % sobre el VSWR»: the additional tolerances of the template."""
        return [f"{_n(self.tolerances[key])} {unit} sobre {name}" for key, (name, unit) in TOLERANCES.items() if self.tolerances.get(key)]

    def criterion_text(self, key: str) -> str:
        """The criterion of an entry of the record, as the certificate writes it (the attenuation with its flatness)."""
        names = {"atenuacion": ("Atenuación", "Planitud"), "vswr": ("VSWR máximo",)}.get(key, ())
        parts = []
        for name, lines in self.criteria_lines():
            if name in names:
                text = ", ".join(lines)
                parts.append(f"planitud {text}" if name == "Planitud" else text)
        return "; ".join(parts)

    def describe(self) -> str:
        return "; ".join(f"{name}: {', '.join(lines)}" for name, lines in self.criteria_lines())

    # ── record ─────────────────────────────────────────────────────────────
    def to_record(self) -> dict[str, Any]:
        """As the test record keeps it (``especificacion_atenuador``)."""
        data: dict[str, Any] = {NOMINAL: self.nominal}
        if self.nominal_frequency is not None:
            data[NOMINAL_FREQUENCY] = format_frequency(self.nominal_frequency, decimal=".")
        for key, attribute in SPEC_FIELDS.items():
            value = getattr(self, attribute)
            data[key] = value.to_yaml() if value is not None else None
        if self.temperature_coefficient is not None:
            data[COEFFICIENT] = self.temperature_coefficient
            data[REFERENCE_TEMPERATURE] = self.reference_temperature
        if self.operating_temperature is not None:
            data[OPERATING_TEMPERATURE] = list(self.operating_temperature)
        if self.has_tolerances:
            data[TOLERANCES_KEY] = {key: value for key, value in self.tolerances.items() if value}
        if self.nominal_range is not None:
            data["rango_hz"] = [self.nominal_range.start, self.nominal_range.stop]
        if self.origin:
            data[ORIGIN_KEY] = dict(self.origin)
        if any(where == "equipo" for where in self.origin.values()) or self.has_tolerances:
            data[MANUFACTURER_KEY] = {key: value for key, value in self.manufacturer.items() if key in SPEC_FIELDS and value is not None}
        return {key: value for key, value in data.items() if value is not None}

    @classmethod
    def from_record(cls, data: Mapping[str, Any] | None) -> AttenuatorSpecification | None:
        if not data:
            return None
        span = data.get("rango_hz")
        try:
            nominal_range = FrequencyRange(float(span[0]), float(span[1])) if span else None
        except (TypeError, ValueError, IndexError):
            nominal_range = None
        spec = cls.from_fields(data, attenuator_tolerances(data), nominal_range)
        spec.origin = dict(data.get(ORIGIN_KEY) or {})
        spec.manufacturer = dict(data.get(MANUFACTURER_KEY) or {})
        return spec

    def manufacturer_specification(self) -> AttenuatorSpecification | None:
        """The specification of the manufacturer, when the criteria are not it (own tolerances, template)."""
        if not self.manufacturer and not self.has_tolerances:
            return None
        values = dict(self.manufacturer) | {NOMINAL: self.nominal}
        if self.nominal_frequency is not None:
            values[NOMINAL_FREQUENCY] = self.nominal_frequency
        return AttenuatorSpecification.from_fields(values, None, self.nominal_range)

    def declared_specification(self) -> AttenuatorSpecification:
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

    # ── charts ─────────────────────────────────────────────────────────────
    def curves(self, traces: tuple[str, ...], frequencies: np.ndarray | None = None) -> list:
        """Limit lines of the chart (|S| in dB): the window of the attenuation on S21 / S12 and the VSWR on S11 / S22."""
        from calelektra.procedures.specs import SpecCurve

        if frequencies is None:
            if self.nominal_range is None:
                return []
            frequencies = np.linspace(self.nominal_range.start, self.nominal_range.stop, 801)
        f = np.asarray(frequencies, dtype=float)
        f = f[self.inside(f)]
        if not len(f):
            return []
        limits = self.limits(f)
        curves = []
        for key, kind, name in (("att_high", "minimo", "Atenuación máx."), ("att_low", "maximo", "Atenuación mín.")):
            values = -limits[key]
            keep = np.isfinite(values)
            if keep.any():
                curves += [SpecCurve(name, p, "magnitud_db", kind, None, f[keep], values[keep]) for p in ("S21", "S12") if p in traces]
        vswr = limits["vswr"]
        keep = np.isfinite(vswr)
        if keep.any():
            gamma = (vswr[keep] - 1) / (vswr[keep] + 1)
            values = 20 * np.log10(gamma)
            curves += [SpecCurve("VSWR", p, "magnitud_db", "maximo", None, f[keep], values) for p in ("S11", "S22") if p in traces]
        return curves


# ── quantities ─────────────────────────────────────────────────────────────
def _uncertainty(uncertainty: Mapping[str, Any] | None, parameter: str, points: int) -> tuple[np.ndarray, np.ndarray]:
    trace = (uncertainty or {}).get(parameter)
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


def with_temperature(u_db: np.ndarray, temperature_u: float | None) -> np.ndarray:
    """The expanded uncertainty of the attenuation with that of the temperature (both with the same k), in quadrature."""
    if not temperature_u:
        return u_db
    return np.sqrt(np.asarray(u_db, dtype=float) ** 2 + float(temperature_u) ** 2)


def attenuator_traces(
    frequencies: np.ndarray, s: np.ndarray, uncertainty: Mapping[str, Any] | None = None, temperature_u: float | None = None
) -> dict[str, CouplerTrace]:
    """The quantities of the attenuator from its S-parameters (points, 2, 2) and their uncertainty per trace;
    ``temperature_u``: the expanded uncertainty of the attenuation for the temperature (``temperature_uncertainty``)."""
    f = np.asarray(frequencies, dtype=float)
    s = np.asarray(s)
    points = len(f)
    traces: dict[str, CouplerTrace] = {}
    with np.errstate(divide="ignore", invalid="ignore"):
        for key, parameter in (("vswr_fwd", "S11"), ("vswr_rev", "S22")):
            rho = np.abs(s[:, INDEX[parameter][0], INDEX[parameter][1]])
            u_db, _ = _uncertainty(uncertainty, parameter, points)
            u_rho = rho * LN10_20 * u_db
            name, unit = TRACE_NAMES[key]
            traces[key] = CouplerTrace(key, name, unit, (1 + rho) / (1 - rho), 2 * u_rho / (1 - rho) ** 2, parameter)
        for key, parameter in (("atenuacion_fwd", "S21"), ("atenuacion_rev", "S12")):
            values = s[:, INDEX[parameter][0], INDEX[parameter][1]]
            u_db, u_deg = _uncertainty(uncertainty, parameter, points)
            name, unit = TRACE_NAMES[key]
            traces[key] = CouplerTrace(key, name, unit, -db(values), with_temperature(u_db, temperature_u), parameter, np.degrees(np.angle(values)), u_deg)
        values = s[:, 1, 0]
        _, u_deg = _uncertainty(uncertainty, "S21", points)
        name, unit = TRACE_NAMES["retardo"]
        traces["retardo"] = CouplerTrace("retardo", name, unit, group_delay(f, values) * 1e9, np.where(f > 0, u_deg / (360.0 * f) * 1e9, np.nan), "S21")
    return traces


# ── pass / fail ────────────────────────────────────────────────────────────
def evaluate_attenuator(
    frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: AttenuatorSpecification, excluded: Mapping[str, np.ndarray] | None = None
) -> list[dict]:
    """Pass / fail of the attenuation (with the flatness of each band in its window) and of the VSWR, as entries of
    the test record (``evaluacion``). The group delay is not evaluated: the attenuators do not specify it."""
    f = np.asarray(frequencies, dtype=float)
    return evaluate_points(f, traces, spec.limits(f), spec.inside(f), CRITERIA, spec.criterion_text, excluded, "no se ha medido")


def attenuator_failures(frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: AttenuatorSpecification) -> dict[str, np.ndarray]:
    """Trace → points that fail a criterion: the proposals of limitations."""
    f = np.asarray(frequencies, dtype=float)
    return failing_points(f, traces, spec.limits(f), spec.inside(f), CRITERIA)


def attenuator_summary(
    frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: AttenuatorSpecification | None, conditions: Mapping[str, Any] | None = None, k: float = 2.0
) -> dict[str, Any]:
    """``resultados.atenuador`` of the record: range of each quantity inside the range of use and, with the ambient
    conditions, the effect of the temperature on the uncertainty of the attenuation."""
    f = np.asarray(frequencies, dtype=float)
    inside = spec.inside(f) if spec is not None else np.ones(len(f), dtype=bool)
    data: dict[str, Any] = {}
    for key, trace in traces.items():
        values = trace.values[inside & np.isfinite(trace.values)]
        if len(values):
            data[key] = {"min": round(float(values.min()), 4), "max": round(float(values.max()), 4)}
    if spec is not None:
        deviation = spec.temperature_deviation(conditions)
        temperature_u = spec.temperature_uncertainty(conditions, k)
        if deviation is not None and temperature_u is not None:
            data["temperatura"] = {
                "referencia_c": spec.reference_temperature,
                "delta_t_c": round(deviation, 2),
                "coeficiente_db_db_c": spec.temperature_coefficient,
                "U_atenuacion_db": round(temperature_u, 5),
                "k": k,
            }
    return data
