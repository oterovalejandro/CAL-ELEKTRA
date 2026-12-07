"""Fixed attenuator: its specification by bands, its quantities and its pass / fail (``docs/21``).

An attenuator is measured as a cable (``vna_2_puertos``, the same hardware
setup): port 1 on P1, port 2 on P2. Its quantities, at each frequency:

==================  ======================================================  ========================
key                 quantity                                                 from
==================  ======================================================  ========================
vswr_fwd            VSWR of port 1 (Fwd)                                     S11
vswr_rev            VSWR of port 2 (Rev)                                     S22
atenuacion_fwd      attenuation Fwd, A = −20·log10|S21| (dB, positive)      S21
atenuacion_rev      attenuation Rev                                          S12
retardo             group delay of S21 (ns): a characterization, no limit    S21
==================  ======================================================  ========================

with their expanded uncertainties as those of a cable (``cable_results.py``):
U_VSWR = 2·U_ρ/(1 − ρ)², U_A = U_dB of the transmission, U_τ = U_φ/(360°·f).

The specification (``AttenuatorSpecification``) is that of the manufacturer,
in positive dB and VSWR, by bands (``core/bands.py``: each value up to the upper
frequency of its band). The attenuation is given as the nominal with its
tolerances below and above (``20 dB −0.5 / +0.8 dB``; one of them alone is ±
that value) or as its minimum and maximum, not both; the flatness, as the
manufacturer defines it, is half the variation of the attenuation inside a
band; the VSWR is the maximum of both ports. The test template only adds
tolerances on the extreme values: t_A and t_F in dB, t_VSWR in %:

    A_min − t_A ≤ A_fwd, A_rev ≤ A_max + t_A          (A_min, A_max = nominal ∓ tolerances)
    (max A − min A)/2 in each band ≤ F_max + t_F       U_F = √(U_A(max)² + U_A(min)²)/2
    VSWR_1, VSWR_2 ≤ VSWR_max · (1 + t_VSWR/100)

Each point of the range of use (the nominal range of the attenuator, inside
the frequencies of the test) is compared with its limit, as a coupler
(``coupler.evaluate_points``); the flatness, band by band. Points, ports or
traces under a limitation of use are not evaluated.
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
    _state,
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
    "atenuacion_min_db": "attenuation_min",
    "atenuacion_max_db": "attenuation_max",
    "planitud_max_db": "flatness_max",
    "vswr_max": "vswr_max",
}
ATTENUATOR_FIELDS = (NOMINAL, NOMINAL_FREQUENCY, *SPEC_FIELDS)
CRITERIA_KEY = "criterios_atenuador"  # of the test template
TOLERANCES = {  # the additional tolerances of a template: key → (the quantity, with its article; unit)
    "atenuacion_db": ("la atenuación", "dB"),
    "planitud_db": ("la planitud", "dB"),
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
FLATNESS = "planitud"
LN10_20 = math.log(10) / 20
INDEX = {"S11": (0, 0), "S21": (1, 0), "S12": (0, 1), "S22": (1, 1)}


def attenuator_tolerances(criteria: Mapping[str, Any] | None) -> dict[str, float]:
    """The additional tolerances of a template (``criterios_atenuador``) or of a record."""
    found = {key: 0.0 for key in TOLERANCES}
    for key, value in ((criteria or {}).get(TOLERANCES_KEY) or {}).items():
        if key in found and value is not None:
            found[key] = float(value)
    return found


def _frequency(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value) if isinstance(value, (int, float)) else parse_frequency(str(value))
    except (UnitError, ValueError):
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
    attenuation_min: BandValues | None = None
    attenuation_max: BandValues | None = None
    flatness_max: BandValues | None = None
    vswr_max: BandValues | None = None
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
        nominal = fields.get(NOMINAL)
        spec.nominal = float(nominal) if nominal not in (None, "") else None
        spec.nominal_frequency = _frequency(fields.get(NOMINAL_FREQUENCY))
        for key, attribute in SPEC_FIELDS.items():
            try:
                setattr(spec, attribute, _bands(fields.get(key)))
            except ValueError as exc:
                spec.problems.append(f"«{key}»: {exc}")
        if (spec.tolerance_low is not None or spec.tolerance_high is not None) and spec.nominal is None:
            spec.problems.append("hay tolerancia de la atenuación pero no atenuación nominal: no se evalúa la atenuación")
        if (spec.tolerance_low is not None or spec.tolerance_high is not None) and (spec.attenuation_min is not None or spec.attenuation_max is not None):
            spec.problems.append("la atenuación se da con mínimo y máximo y con tolerancias: se evalúan el mínimo y el máximo")
        return spec

    # ── limits ─────────────────────────────────────────────────────────────
    @property
    def by_tolerance(self) -> bool:
        """The attenuation is the nominal with its tolerances (not a minimum and a maximum)."""
        return (
            self.attenuation_min is None and self.attenuation_max is None and self.nominal is not None
            and (self.tolerance_low is not None or self.tolerance_high is not None)
        )

    def attenuation_window(self) -> tuple[BandValues | None, BandValues | None]:
        """Minimum and maximum attenuation (dB): those given or, without them, the nominal − / + its tolerances."""
        if self.by_tolerance:
            nominal = float(self.nominal)  # type: ignore[arg-type]
            below = self.tolerance_low or self.tolerance_high
            above = self.tolerance_high or self.tolerance_low
            return below.map(lambda t: nominal - t), above.map(lambda t: nominal + t)  # type: ignore[union-attr]
        return self.attenuation_min, self.attenuation_max

    def inside(self, frequencies: np.ndarray) -> np.ndarray:
        f = np.asarray(frequencies, dtype=float)
        if self.nominal_range is None:
            return np.ones(len(f), dtype=bool)
        return (f >= self.nominal_range.start * (1 - 1e-12)) & (f <= self.nominal_range.stop * (1 + 1e-12))

    def limits(self, frequencies: np.ndarray) -> dict[str, np.ndarray]:
        """Limit of each criterion at each frequency, with the tolerances of the template (NaN: not declared there)."""
        f = np.asarray(frequencies, dtype=float)

        def at(bands: BandValues | None) -> np.ndarray:
            return bands.at(f) if bands is not None else np.full(len(f), np.nan)

        low, high = self.attenuation_window()
        t_a = self.tolerances.get("atenuacion_db", 0.0)
        factor = 1 + self.tolerances.get("vswr_pct", 0.0) / 100
        out = {"att_low": at(low) - t_a, "att_high": at(high) + t_a, "vswr": at(self.vswr_max) * factor}
        outside = ~self.inside(f)
        for values in out.values():
            values[outside] = np.nan
        return out

    def flatness_bands(self, span: FrequencyRange | None = None) -> list[tuple[float, float, float]]:
        """(from, to, limit with the tolerance of the template) of each band of the flatness, inside the range of use."""
        if self.flatness_max is None:
            return []
        span = span or self.nominal_range
        t_f = self.tolerances.get("planitud_db", 0.0)
        return [(low, top, value + t_f) for low, top, value in _spans(self.flatness_max, span)]

    @property
    def empty(self) -> bool:
        low, high = self.attenuation_window()
        return all(item is None for item in (low, high, self.flatness_max, self.vswr_max))

    @property
    def has_tolerances(self) -> bool:
        return any(value for value in self.tolerances.values())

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
            edges = sorted(set(below.limits) | set(above.limits))  # type: ignore[union-attr]
            lines = []
            uppers = [edge for edge in edges] or [span.stop if span else math.inf]
            if below.is_single and above.is_single:  # type: ignore[union-attr]
                uppers = [span.stop if span else math.inf]
            previous = span.start if span else -math.inf
            for upper in uppers:
                top = min(upper, span.stop) if span else upper
                minus = float(below.at([upper])[0]) if not below.is_single else below.values[0]  # type: ignore[union-attr]
                plus = float(above.at([upper])[0]) if not above.is_single else above.values[0]  # type: ignore[union-attr]
                if top >= previous and math.isfinite(minus) and math.isfinite(plus):
                    tolerance = f"± {_n(minus)} dB" if math.isclose(minus, plus) else f"−{_n(minus)} dB / +{_n(plus)} dB"
                    lines.append(f"{_n(float(self.nominal))} dB {tolerance} {self._where(previous, top, span)}")  # type: ignore[arg-type]
                previous = max(previous, top)
            nominal_at = f"a {_freq(self.nominal_frequency)}" if self.nominal_frequency is not None else None
            if nominal_at and lines and not lines[0].endswith(nominal_at):
                lines[0] += f" (nominal {nominal_at})"
            if lines:
                found.append(("Atenuación", lines))
        else:
            low, high = self.attenuation_window()
            lines = [f"{_n(v)} dB mínimo {where}" for where, v in self._pieces(low, span)] if low is not None else []
            lines += [f"{_n(v)} dB máximo {where}" for where, v in self._pieces(high, span)] if high is not None else []
            if lines:
                found.append(("Atenuación", lines))
        if self.flatness_max is not None:
            found.append(("Planitud", [f"{_n(v)} dB máximo {where}" for where, v in self._pieces(self.flatness_max, span)]))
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
        """The criterion of an entry of the record, as the certificate writes it."""
        names = {"atenuacion": "Atenuación", FLATNESS: "Planitud", "vswr": "VSWR máximo"}
        return "; ".join(", ".join(lines) for name, lines in self.criteria_lines() if name == names.get(key))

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


def attenuator_traces(frequencies: np.ndarray, s: np.ndarray, uncertainty: Mapping[str, Any] | None = None) -> dict[str, CouplerTrace]:
    """The quantities of the attenuator from its S-parameters (points, 2, 2) and their uncertainty per trace."""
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
            traces[key] = CouplerTrace(key, name, unit, -db(values), u_db, parameter, np.degrees(np.angle(values)), u_deg)
        values = s[:, 1, 0]
        _, u_deg = _uncertainty(uncertainty, "S21", points)
        name, unit = TRACE_NAMES["retardo"]
        traces["retardo"] = CouplerTrace("retardo", name, unit, group_delay(f, values) * 1e9, np.where(f > 0, u_deg / (360.0 * f) * 1e9, np.nan), "S21")
    return traces


# ── flatness ───────────────────────────────────────────────────────────────
def flatness_rows(
    frequencies: np.ndarray, trace: CouplerTrace, spec: AttenuatorSpecification, limited: np.ndarray | None = None
) -> list[dict[str, Any]]:
    """The flatness of the attenuation of one direction in each band of the specification: half its variation."""
    f = np.asarray(frequencies, dtype=float)
    inside = spec.inside(f) & np.isfinite(trace.values)
    if limited is not None:
        inside &= ~np.asarray(limited, dtype=bool)
    rows = []
    previous_top = None
    for low, top, limit in spec.flatness_bands():
        lower_ok = f >= low * (1 - 1e-12) if previous_top is None or not math.isclose(low, previous_top) else f > low * (1 + 1e-12)
        mask = inside & lower_ok & (f <= top * (1 + 1e-12))
        previous_top = top
        row: dict[str, Any] = {"desde": low, "hasta": top, "limite": limit, "puntos": int(mask.sum())}
        if mask.sum() < 2:
            row.update(planitud=math.nan, u=math.nan, resultado="NO_EVALUADO")
            rows.append(row)
            continue
        values = trace.values[mask]
        u = trace.uncertainty[mask]
        high, small = int(np.argmax(values)), int(np.argmin(values))
        flatness = (float(values[high]) - float(values[small])) / 2
        u_flat = math.sqrt(float(u[high]) ** 2 + float(u[small]) ** 2) / 2 if np.isfinite(u[[high, small]]).all() else math.nan
        row.update(planitud=flatness, u=u_flat, resultado=_state(flatness <= limit + 1e-12), margen=limit - flatness)
        rows.append(row)
    return rows


def _band_text(low: float, top: float) -> str:
    return f"{_freq(low)} – {_freq(top)}"


def evaluate_flatness(
    frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: AttenuatorSpecification, excluded: Mapping[str, np.ndarray] | None = None
) -> dict | None:
    """The entry of the record of the flatness, band by band, Fwd and Rev (None without a declared flatness)."""
    if not spec.flatness_bands():
        return None
    parameters, details = [], []
    for label, key in (("Fwd", "atenuacion_fwd"), ("Rev", "atenuacion_rev")):
        trace = traces.get(key)
        if trace is None:
            continue
        limited = (excluded or {}).get(key)
        rows = flatness_rows(frequencies, trace, spec, limited)
        evaluated = [row for row in rows if row["resultado"] != "NO_EVALUADO"]
        failed = [row for row in evaluated if row["resultado"] == "FALLA"]
        if not evaluated:
            state = "LIMITADO" if limited is not None and np.asarray(limited).any() else "NO_EVALUADO"
        else:
            state = "FALLA" if failed else "PASA"
        parameter: dict[str, Any] = {
            "parametro": label,
            "traza": key,
            "resultado": state,
            "evaluados": len(evaluated),
            "fallos": len(failed),
            "bandas": [
                {
                    "banda": _band_text(row["desde"], row["hasta"]),
                    "planitud_db": None if not math.isfinite(row["planitud"]) else round(row["planitud"], 4),
                    "U_db": None if not math.isfinite(row["u"]) else round(row["u"], 4),
                    "limite_db": round(row["limite"], 4),
                    "resultado": row["resultado"],
                }
                for row in rows
            ],
        }
        if evaluated:
            worst = min(evaluated, key=lambda row: row["margen"])
            parameter.update(
                margen_minimo=round(worst["margen"], 4), valor=round(worst["planitud"], 4), limite=f"{worst['limite']:.4g} dB",
                frecuencia=_band_text(worst["desde"], worst["hasta"]),
            )
            details.append(
                f"Planitud {label}: {'pasa' if not failed else f'FALLA en {len(failed)} de {len(evaluated)} bandas'}; peor "
                f"{worst['planitud']:.4f} dB en {_band_text(worst['desde'], worst['hasta'])} (límite {worst['limite']:.4g} dB)"
            )
        parameters.append(parameter)
    states = [p["resultado"] for p in parameters]
    result = "FALLA" if "FALLA" in states else "PASA" if "PASA" in states else ("LIMITADO" if "LIMITADO" in states else "NO_EVALUADO")
    margins = [p["margen_minimo"] for p in parameters if p.get("margen_minimo") is not None]
    return {
        "nombre": "Planitud",
        "clave": FLATNESS,
        "criterio": spec.criterion_text(FLATNESS) or "Planitud",
        "unidad": "dB",
        "resultado": result,
        "margen_minimo": min(margins) if margins else None,
        "parametros": parameters,
        "detalle": details,
    }


# ── pass / fail ────────────────────────────────────────────────────────────
def evaluate_attenuator(
    frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: AttenuatorSpecification, excluded: Mapping[str, np.ndarray] | None = None
) -> list[dict]:
    """Pass / fail of the attenuation, the flatness and the VSWR, as entries of the test record (``evaluacion``).

    The group delay is not evaluated: the attenuators do not specify it (a characterization).
    """
    f = np.asarray(frequencies, dtype=float)
    entries = evaluate_points(f, traces, spec.limits(f), spec.inside(f), CRITERIA, spec.criterion_text, excluded, "no se ha medido")
    flatness = evaluate_flatness(f, traces, spec, excluded)
    if flatness is not None:
        entries.insert(1, flatness)
    return entries


def attenuator_failures(frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: AttenuatorSpecification) -> dict[str, np.ndarray]:
    """Trace → points that fail a criterion (the flatness: the points of its failing bands): the proposals of limitations."""
    f = np.asarray(frequencies, dtype=float)
    found = failing_points(f, traces, spec.limits(f), spec.inside(f), CRITERIA)
    for key in ("atenuacion_fwd", "atenuacion_rev"):
        trace = traces.get(key)
        if trace is None:
            continue
        for row in flatness_rows(f, trace, spec):
            if row["resultado"] == "FALLA":
                band = (f >= row["desde"]) & (f <= row["hasta"])
                found[key] = found.get(key, np.zeros(len(f), dtype=bool)) | band
    return found


def attenuator_summary(frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: AttenuatorSpecification | None) -> dict[str, Any]:
    """``resultados.atenuador`` of the record: range of each quantity inside the range of use and the flatness of each band."""
    f = np.asarray(frequencies, dtype=float)
    inside = spec.inside(f) if spec is not None else np.ones(len(f), dtype=bool)
    data: dict[str, Any] = {}
    for key, trace in traces.items():
        values = trace.values[inside & np.isfinite(trace.values)]
        if len(values):
            data[key] = {"min": round(float(values.min()), 4), "max": round(float(values.max()), 4)}
    if spec is not None and spec.flatness_bands():
        data["planitud"] = {
            direction: [
                {"banda": _band_text(row["desde"], row["hasta"]), "planitud_db": None if not math.isfinite(row["planitud"]) else round(row["planitud"], 4)}
                for row in flatness_rows(f, traces[key], spec)
            ]
            for direction, key in (("Fwd", "atenuacion_fwd"), ("Rev", "atenuacion_rev"))
            if key in traces
        }
    return data
