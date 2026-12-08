"""JIG de calibración of current probes: its specification, its quantities and its pass / fail (``docs/22``).

A JIG is a coaxial 2-port fixture (ends A and B, as a cable) with a central
conductor that the current probe surrounds. Its specification
(``JigSpecification``) is that of the manufacturer by bands (``core/bands.py``:
each value up to the upper frequency of its band), resolved equipment → model →
group: the maximum VSWR of its ports and the maximum insertion loss of its thru
(positive dB). It is evaluated in two tests:

* its own calibration (``vna_2_puertos`` with the JIG as the DUT, the hardware
  setup of a cable): the VSWR of both ports (and the insertion loss, when the
  manufacturer declares it) against the specification, with the additional
  tolerances of the test template (``criterios_jig.tolerancias_adicionales``:
  ``vswr_pct``, ``perdida_insercion_db``), as the attenuators;
* the test of a current probe (``vna_sonda_corriente``): before placing the probe,
  the JIG alone between the planes; its VSWR trace and its thru must meet the same
  limits (``jig_check``).

Quantities, as those of a cable (``cable_results.py``): U_VSWR = 2·U_ρ/(1 − ρ)²,
U_IL = U_dB of the transmission.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from calelektra.core.bands import BandValues
from calelektra.core.frequency import FrequencyRange
from calelektra.core.units import format_frequency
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

JIG_CATEGORY = "jig"
SPEC_FIELDS = {"vswr_max": "vswr_max", "perdidas_insercion_max_db": "il_max"}  # field of the category → attribute
CRITERIA_KEY = "criterios_jig"  # of the test template of the calibration of a JIG
TOLERANCES = {  # the additional tolerances of a template: key → (the quantity, with its article; unit)
    "perdida_insercion_db": ("la pérdida de inserción", "dB"),
    "vswr_pct": ("el VSWR", "%"),
}
TRACE_NAMES = {
    "vswr_fwd": ("VSWR del puerto 1 (Fwd)", ""),
    "vswr_rev": ("VSWR del puerto 2 (Rev)", ""),
    "perdida_fwd": ("Pérdida de inserción Fwd", "dB"),
    "perdida_rev": ("Pérdida de inserción Rev", "dB"),
}
CRITERIA = (
    Criterion("vswr", "VSWR", "", (("Puerto 1", "vswr_fwd"), ("Puerto 2", "vswr_rev")), ("vswr",), "maximo"),
    Criterion("perdida_insercion", "Pérdida de inserción", "dB", (("Fwd", "perdida_fwd"), ("Rev", "perdida_rev")), ("il",), "maximo"),
)
LN10_20 = math.log(10) / 20
INDEX = {"S11": (0, 0), "S21": (1, 0), "S12": (0, 1), "S22": (1, 1)}


def jig_tolerances(criteria: Mapping[str, Any] | None) -> dict[str, float]:
    """The additional tolerances of ``criterios_jig`` (0 when not given)."""
    given = (criteria or {}).get(TOLERANCES_KEY) or {}
    found = {}
    for key in TOLERANCES:
        try:
            found[key] = max(float(given.get(key) or 0.0), 0.0)
        except (TypeError, ValueError):
            found[key] = 0.0
    return found


def _freq(value: float) -> str:
    return "DC" if value <= 0 else format_frequency(value, decimal=".")


@dataclass
class JigSpecification:
    vswr_max: BandValues | None = None
    il_max: BandValues | None = None
    tolerances: dict[str, float] = field(default_factory=lambda: {key: 0.0 for key in TOLERANCES})
    nominal_range: FrequencyRange | None = None
    problems: list[str] = field(default_factory=list)
    origin: dict[str, str] = field(default_factory=dict)  # field → where it comes from (equipo, modelo, grupo)
    manufacturer: dict[str, Any] = field(default_factory=dict)  # the values of the manufacturer, when not those evaluated

    @classmethod
    def from_fields(
        cls, fields: Mapping[str, Any], tolerances: Mapping[str, float] | None = None, nominal_range: FrequencyRange | None = None
    ) -> JigSpecification:
        spec = cls(tolerances={**{key: 0.0 for key in TOLERANCES}, **{k: float(v or 0.0) for k, v in (tolerances or {}).items() if k in TOLERANCES}})
        spec.nominal_range = nominal_range
        for key, attribute in SPEC_FIELDS.items():
            try:
                setattr(spec, attribute, _bands(fields.get(key)))
            except ValueError as exc:
                spec.problems.append(f"«{key}»: {exc}")
        return spec

    @property
    def empty(self) -> bool:
        return self.vswr_max is None and self.il_max is None

    @property
    def has_tolerances(self) -> bool:
        return any(value for value in self.tolerances.values())

    def inside(self, frequencies: np.ndarray) -> np.ndarray:
        f = np.asarray(frequencies, dtype=float)
        if self.nominal_range is None:
            return np.ones(len(f), dtype=bool)
        return (f >= self.nominal_range.start * (1 - 1e-9)) & (f <= self.nominal_range.stop * (1 + 1e-9))

    def limits(self, frequencies: np.ndarray) -> dict[str, np.ndarray]:
        """The limits at each frequency, with the additional tolerances: VSWR_max · (1 + t/100) and IL_max + t."""
        f = np.asarray(frequencies, dtype=float)
        nan = np.full(len(f), np.nan)
        vswr = self.vswr_max.at(f) * (1 + self.tolerances["vswr_pct"] / 100) if self.vswr_max is not None else nan
        il = self.il_max.at(f) + self.tolerances["perdida_insercion_db"] if self.il_max is not None else nan.copy()
        return {"vswr": vswr, "il": il}

    # ── texts ──────────────────────────────────────────────────────────────
    def _band_lines(self, bands: BandValues, span: FrequencyRange | None, text) -> list[str]:
        lines = []
        for low, top, value in _spans(bands, span):
            low_text = _freq(low) if math.isfinite(low) else "DC"
            lines.append(f"{low_text} – {_freq(top)}: {text(value)}" if math.isfinite(top) else f"desde {low_text}: {text(value)}")
        return lines

    def criteria_lines(self, span: FrequencyRange | None = None) -> list[tuple[str, list[str]]]:
        """(name, lines) of each criterion as the certificate writes it, by bands («hasta 100 MHz ≤ 2:1»)."""
        found = []
        if self.vswr_max is not None:
            found.append(("VSWR máximo", self._band_lines(self.vswr_max, span, lambda v: f"≤ {v:.2f}:1")))
        if self.il_max is not None:
            found.append(("Pérdida de inserción máxima", self._band_lines(self.il_max, span, lambda v: f"≤ {v:g} dB")))
        tolerances = self.tolerance_texts()
        if tolerances:
            found.append(("Tolerancias adicionales", tolerances))
        return [(name, lines) for name, lines in found if lines]

    def tolerance_texts(self) -> list[str]:
        return [f"{value:g} {TOLERANCES[key][1]} sobre {TOLERANCES[key][0]}" for key, value in self.tolerances.items() if value]

    def criterion_text(self, key: str) -> str:
        lines = dict(self.criteria_lines(self.nominal_range))
        name = {"vswr": "VSWR máximo", "perdida_insercion": "Pérdida de inserción máxima"}.get(key, key)
        return "; ".join(lines.get(name, []))

    # ── record ─────────────────────────────────────────────────────────────
    def to_record(self) -> dict[str, Any]:
        data: dict[str, Any] = {key: getattr(self, attribute).to_yaml() for key, attribute in SPEC_FIELDS.items() if getattr(self, attribute) is not None}
        if self.nominal_range is not None:
            data["rango_hz"] = [self.nominal_range.start, self.nominal_range.stop]
        if self.has_tolerances:
            data[TOLERANCES_KEY] = {key: value for key, value in self.tolerances.items() if value}
        if self.origin:
            data[ORIGIN_KEY] = dict(self.origin)
        if self.manufacturer:
            data[MANUFACTURER_KEY] = dict(self.manufacturer)
        return data

    @classmethod
    def from_record(cls, data: Mapping[str, Any] | None) -> JigSpecification | None:
        if not data:
            return None
        span = data.get("rango_hz")
        try:
            nominal_range = FrequencyRange(float(span[0]), float(span[1])) if span else None
        except (TypeError, ValueError, IndexError):
            nominal_range = None
        spec = cls.from_fields(data, jig_tolerances(data), nominal_range)
        spec.origin = dict(data.get(ORIGIN_KEY) or {})
        spec.manufacturer = dict(data.get(MANUFACTURER_KEY) or {})
        return spec

    def declared_specification(self) -> JigSpecification:
        """The criteria as the certificate writes them: those of the manufacturer where it declares them (the own
        limits of the JIG and the tolerances of the template are said in comments)."""
        if not self.manufacturer and not self.has_tolerances:
            return self
        declared = replace(self, tolerances={key: 0.0 for key in TOLERANCES}, problems=[])
        for key, attribute in SPEC_FIELDS.items():
            if key in self.manufacturer:
                setattr(declared, attribute, _bands(self.manufacturer[key]))
        return declared

    def curves(self, traces: tuple[str, ...], frequencies: np.ndarray | None = None) -> list:
        """Limit lines of the chart (|S| in dB): the VSWR on S11 / S22 and the insertion loss on S21 / S12."""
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
        vswr = limits["vswr"]
        keep = np.isfinite(vswr)
        if keep.any():
            values = 20 * np.log10((vswr[keep] - 1) / (vswr[keep] + 1))
            curves += [SpecCurve("VSWR del JIG", p, "magnitud_db", "maximo", None, f[keep], values) for p in ("S11", "S22") if p in traces]
        il = limits["il"]
        keep = np.isfinite(il)
        if keep.any():
            curves += [SpecCurve("Pérdida máx. del JIG", p, "magnitud_db", "minimo", None, f[keep], -il[keep]) for p in ("S21", "S12") if p in traces]
        return curves


def jig_specification(values: Mapping[str, Any], origin: Mapping[str, str], manufacturer: Mapping[str, Any], tolerances, nominal_range) -> JigSpecification:
    """The specification resolved for a JIG (``engine.jig_values``) with the tolerances of the template."""
    spec = JigSpecification.from_fields(values, tolerances, nominal_range)
    spec.origin = {key: value for key, value in origin.items() if key in SPEC_FIELDS}
    if any(where in ("equipo", "eut") for where in spec.origin.values()):
        spec.manufacturer = {key: value for key, value in manufacturer.items() if key in SPEC_FIELDS and value is not None}
    return spec


# ── quantities ─────────────────────────────────────────────────────────────
def _uncertainty(uncertainty: Mapping[str, Any] | None, parameter: str, points: int) -> np.ndarray:
    trace = (uncertainty or {}).get(parameter)
    if trace is None:
        return np.full(points, np.nan)
    u_db = trace.magnitude_db if hasattr(trace, "magnitude_db") else trace[0]
    u_db = np.asarray(u_db, dtype=float)
    return u_db if len(u_db) == points else np.full(points, np.nan)


def jig_traces(frequencies: np.ndarray, s: np.ndarray, uncertainty: Mapping[str, Any] | None = None) -> dict[str, CouplerTrace]:
    """The quantities of the JIG from its S-parameters (points, 2, 2) and their uncertainty per trace."""
    f = np.asarray(frequencies, dtype=float)
    s = np.asarray(s)
    points = len(f)
    traces: dict[str, CouplerTrace] = {}
    with np.errstate(divide="ignore", invalid="ignore"):
        for key, parameter in (("vswr_fwd", "S11"), ("vswr_rev", "S22")):
            rho = np.abs(s[:, INDEX[parameter][0], INDEX[parameter][1]])
            u_rho = rho * LN10_20 * _uncertainty(uncertainty, parameter, points)
            name, unit = TRACE_NAMES[key]
            traces[key] = CouplerTrace(key, name, unit, (1 + rho) / (1 - rho), 2 * u_rho / (1 - rho) ** 2, parameter)
        for key, parameter in (("perdida_fwd", "S21"), ("perdida_rev", "S12")):
            values = s[:, INDEX[parameter][0], INDEX[parameter][1]]
            name, unit = TRACE_NAMES[key]
            traces[key] = CouplerTrace(key, name, unit, -db(values), _uncertainty(uncertainty, parameter, points), parameter, np.degrees(np.angle(values)))
    return traces


def evaluate_jig(
    frequencies: np.ndarray,
    traces: Mapping[str, CouplerTrace],
    spec: JigSpecification,
    excluded: Mapping[str, np.ndarray] | None = None,
    criteria: tuple[str, ...] | None = None,
) -> list[dict]:
    """Pass / fail of the VSWR and the insertion loss of the JIG, as entries of the test record (``evaluacion``).
    ``criteria``: only those (the VSWR in the test of a probe, 0.22)."""
    f = np.asarray(frequencies, dtype=float)
    chosen = tuple(c for c in CRITERIA if criteria is None or c.key in criteria)
    return evaluate_points(f, traces, spec.limits(f), spec.inside(f), chosen, spec.criterion_text, excluded, "no se ha medido")


def jig_failures(frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: JigSpecification) -> dict[str, np.ndarray]:
    """Trace → points that fail a criterion: the proposals of limitations."""
    f = np.asarray(frequencies, dtype=float)
    return failing_points(f, traces, spec.limits(f), spec.inside(f), CRITERIA)


def jig_summary(frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: JigSpecification | None) -> dict[str, Any]:
    """Range of each quantity inside the range of use (``resultados.jig`` of a calibration of a JIG)."""
    f = np.asarray(frequencies, dtype=float)
    inside = spec.inside(f) if spec is not None else np.ones(len(f), dtype=bool)
    data: dict[str, Any] = {}
    for key, trace in traces.items():
        values = trace.values[inside & np.isfinite(trace.values)]
        if len(values):
            data[key] = {"min": round(float(values.min()), 4), "max": round(float(values.max()), 4)}
    return data


CHECK_CRITERIA = ("vswr",)  # the JIG in the test of a probe: its VSWR only; the insertion loss, for its own certificate


def jig_check(frequencies: np.ndarray, s: np.ndarray, spec: JigSpecification | None, equipment_id: str) -> dict[str, Any]:
    """The JIG without probe in the test of a probe (``resultados.jig`` of that test): its VSWR against its limits;
    its thru is kept, without a limit (0.22: the limits of the insertion loss are those of the certificate of the JIG).
    ``correcto`` is None when the JIG declares no limit of VSWR (the traces are only kept)."""
    f = np.asarray(frequencies, dtype=float)
    traces = jig_traces(f, s)
    entry: dict[str, Any] = {"equipo": equipment_id}
    for key in ("vswr_fwd", "vswr_rev", "perdida_fwd"):
        values = traces[key].values[np.isfinite(traces[key].values)]
        if len(values):
            entry[f"{key}_max"] = round(float(values.max()), 4)
    if spec is None or spec.vswr_max is None:
        entry["correcto"] = None
        entry["motivo"] = "el JIG no declara VSWR máximo"
        return entry
    entries = evaluate_jig(f, traces, spec, criteria=CHECK_CRITERIA)
    entry["comprobaciones"] = [
        {"criterio": item["nombre"], "resultado": item["resultado"], "margen_minimo": item.get("margen_minimo"), "detalle": item.get("detalle", [])}
        for item in entries
    ]
    states = [item.get("resultado") for item in entries]
    entry["correcto"] = None if not states else "FALLA" not in states
    entry["limites"] = spec.to_record()
    return entry
