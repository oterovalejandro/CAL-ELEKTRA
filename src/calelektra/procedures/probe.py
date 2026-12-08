"""Current probe: its specification, its quantities and its pass / fail (``docs/22``).

A current probe (a wideband current transformer: Pearson, Bergoz FCT…) is
calibrated inside its reference JIG (``vna_sonda_corriente``): the input of the
JIG on P1, its output on a 50 Ω load and the output of the probe on P2. The
current of the conductor of the JIG is that of the incident wave on 50 Ω, so the
transmission S21 (port 1 → output of the probe) is the transfer of the probe on
50 Ω. As the laboratory (ATN VNA Tools, «--tipo sonda»):

    IL (dB) = 20·log10|S21| = 20·log10( (V/I) / (k·50) )

with k = 2 when the manufacturer gives the V/I ratio over a high impedance (a
Pearson: its 50 Ω output is halved on a 50 Ω load) and k = 1 when it gives it over
50 Ω (a Bergoz FCT). So, at each frequency, Fwd (S21) and Rev (S12):

==================  =========================================================  ==========
key                 quantity                                                    unit
==================  =========================================================  ==========
perdida_fwd/_rev    insertion loss IL = 20·log10|S|, as the reports (negative)  dB
factor_fwd/_rev     the factor: V/I = k·50·10^(IL/20) or I/V = 1/(V/I)          V/A, A/V
factor_db_fwd/_rev  the factor in dB: 20·log10(factor) = ±(IL + 20·log10(k·50))  dB(V/A)…
vswr_fwd, vswr_rev  VSWR of port 1 (input of the JIG with the probe) and port 2  —
==================  =========================================================  ==========

The uncertainty of the factor comes from that of the insertion loss U_IL (the
VNA, dB): in dB it is the same, U = U_IL; in linear it is asymmetric and exact,
the transformation of IL ± U_IL (ATN VNA Tools):

    U+ = F·(10^(U_IL/20) − 1),   U− = F·(1 − 10^(−U_IL/20))

The specification (``ProbeSpecification``) is the nominal curve of the
datasheet: the nominal V/I with its load (k) and its first-order cut-off
frequencies (−3 dB), |H(f)| = (f/f_L)/√(1 + (f/f_L)²) · 1/√(1 + (f/f_H)²):

    IL_nom(f) = 20·log10( (V/I)·|H(f)| / (k·50) )

and the acceptance criterion is IL_nom ± t, with t the tolerance of the test
template (``criterios_sonda.tolerancia_db``, the «± 2.5 dB with respect to the
nominal attenuation declared by the manufacturer» of the laboratory) or the own
one of the probe (``tolerancia_factor_db`` of the unit or the EUT). The
tolerance of the manufacturer on the V/I ratio (+1/−0 %) is informative. The
factor passes and fails with the insertion loss (it is the same curve).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from calelektra.core.frequency import FrequencyRange
from calelektra.core.units import UnitError, format_frequency, parse_frequency
from calelektra.procedures.coupler import CouplerTrace, Criterion, evaluate_points, failing_points
from calelektra.procedures.results import db

PROBE_CATEGORY = "sonda_corriente"
CRITERIA_KEY = "criterios_sonda"  # of the test template
TOLERANCE_KEY = "tolerancia_db"  # ± dB around the nominal curve
FACTOR_KEY = "factor"  # «V/I» (by default) or «I/V»
REV_KEY = "sentido_rev"  # the Rev direction too (S12): by default
OWN_TOLERANCE = "tolerancia_factor_db"  # of the unit or the EUT
Z0 = 50.0
LOADS = {"alta impedancia": 2.0, "50 Ω": 1.0}  # load of the V/I ratio of the manufacturer → k
FACTORS = {  # the factor of the certificate → (name, linear unit, unit in dB)
    "V/I": ("Factor V/I", "V/A", "dB(V/A)"),
    "I/V": ("Factor I/V", "A/V", "dB(A/V)"),
}
SPEC_FIELDS = (
    "relacion_v_i_nominal",
    "carga_relacion_v_i",
    "tolerancia_v_i_inferior_pct",
    "tolerancia_v_i_superior_pct",
    "frecuencia_corte_inferior",
    "frecuencia_corte_superior",
    OWN_TOLERANCE,
)
INDEX = {"S11": (0, 0), "S21": (1, 0), "S12": (0, 1), "S22": (1, 1)}
LN10_20 = math.log(10) / 20


def probe_criteria(criteria: Mapping[str, Any] | None) -> tuple[float | None, str, bool]:
    """(tolerance in dB, factor «V/I» or «I/V», with Rev) of ``criterios_sonda`` of a test template."""
    criteria = criteria or {}
    try:
        tolerance = float(criteria[TOLERANCE_KEY]) if criteria.get(TOLERANCE_KEY) not in (None, "") else None
    except (TypeError, ValueError):
        tolerance = None
    factor = str(criteria.get(FACTOR_KEY) or "V/I")
    return tolerance, factor if factor in FACTORS else "V/I", bool(criteria.get(REV_KEY, True))


def _number(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _frequency(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value) if isinstance(value, (int, float)) else parse_frequency(str(value))
    except (UnitError, ValueError):
        return None


def _freq(value: float) -> str:
    return format_frequency(value, decimal=".")


def _n(value: float) -> str:
    return f"{value:g}"


@dataclass
class ProbeSpecification:
    nominal: float | None = None  # V/I (V/A) of the datasheet
    load: str = "alta impedancia"  # over which the manufacturer gives it
    tolerance_low_pct: float | None = None  # of the manufacturer on the V/I ratio (informative)
    tolerance_high_pct: float | None = None
    f_low: float | None = None  # −3 dB cut-off frequencies of the nominal curve
    f_high: float | None = None
    tolerance_db: float | None = None  # ± dB of acceptance around the nominal curve
    tolerance_origin: str | None = None  # plantilla | equipo
    factor: str = "V/I"  # the factor of the certificate
    rev: bool = True  # the Rev direction (S12) too
    nominal_range: FrequencyRange | None = None
    problems: list[str] = field(default_factory=list)
    origin: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_fields(
        cls,
        fields: Mapping[str, Any],
        template_tolerance: float | None = None,
        factor: str = "V/I",
        rev: bool = True,
        nominal_range: FrequencyRange | None = None,
    ) -> ProbeSpecification:
        spec = cls(factor=factor if factor in FACTORS else "V/I", rev=rev, nominal_range=nominal_range)
        spec.nominal = _number(fields.get("relacion_v_i_nominal"))
        load = str(fields.get("carga_relacion_v_i") or "alta impedancia")
        if load not in LOADS:
            spec.problems.append(f"carga de la relación V/I «{load}» desconocida: se toma alta impedancia (k = 2)")
            load = "alta impedancia"
        spec.load = load
        spec.tolerance_low_pct = _number(fields.get("tolerancia_v_i_inferior_pct"))
        spec.tolerance_high_pct = _number(fields.get("tolerancia_v_i_superior_pct"))
        spec.f_low = _frequency(fields.get("frecuencia_corte_inferior"))
        spec.f_high = _frequency(fields.get("frecuencia_corte_superior"))
        own = _number(fields.get(OWN_TOLERANCE))
        if own is not None:
            spec.tolerance_db, spec.tolerance_origin = own, "equipo"
        elif template_tolerance is not None:
            spec.tolerance_db, spec.tolerance_origin = float(template_tolerance), "plantilla"
        if spec.nominal is None or spec.nominal <= 0:
            spec.problems.append("la sonda no tiene relación V/I nominal: no se evalúa")
            spec.nominal = None
        elif spec.tolerance_db is None:
            spec.problems.append("sin tolerancia de aceptación (plantilla de ensayo o propia de la sonda): no se evalúa")
        return spec

    @property
    def k(self) -> float:
        return LOADS[self.load]

    @property
    def evaluable(self) -> bool:
        return self.nominal is not None and self.tolerance_db is not None

    def response(self, frequencies: np.ndarray) -> np.ndarray:
        """|H(f)| of the nominal curve: first-order high pass at f_L and low pass at f_H."""
        f = np.abs(np.asarray(frequencies, dtype=float))
        h = np.ones(len(f))
        with np.errstate(divide="ignore", invalid="ignore"):
            if self.f_low:
                x = f / self.f_low
                h = h * x / np.sqrt(1 + x**2)
            if self.f_high:
                h = h / np.sqrt(1 + (f / self.f_high) ** 2)
        return h

    def nominal_il(self, frequencies: np.ndarray) -> np.ndarray:
        """IL_nom(f) = 20·log10((V/I)·|H(f)| / (k·50)), dB (negative); NaN without nominal."""
        f = np.asarray(frequencies, dtype=float)
        if self.nominal is None:
            return np.full(len(f), np.nan)
        with np.errstate(divide="ignore"):
            return 20 * np.log10(self.nominal * self.response(f) / (self.k * Z0))

    @property
    def flat_il(self) -> float | None:
        """The nominal insertion loss in the flat band: 20·log10((V/I)/(k·50))."""
        return 20 * math.log10(self.nominal / (self.k * Z0)) if self.nominal else None

    def inside(self, frequencies: np.ndarray) -> np.ndarray:
        f = np.asarray(frequencies, dtype=float)
        if self.nominal_range is None:
            return np.ones(len(f), dtype=bool)
        return (f >= self.nominal_range.start * (1 - 1e-9)) & (f <= self.nominal_range.stop * (1 + 1e-9))

    def limits(self, frequencies: np.ndarray) -> dict[str, np.ndarray]:
        """The window of the insertion loss (IL_nom ± t) and the same window as the factor, linear and in dB."""
        f = np.asarray(frequencies, dtype=float)
        nominal = self.nominal_il(f)
        t = self.tolerance_db if self.tolerance_db is not None else np.nan
        low, high = nominal - t, nominal + t
        factor_a, factor_b = self.factor_of_il(low), self.factor_of_il(high)
        return {
            "il_low": low,
            "il_high": high,
            "il_nominal": nominal,
            "factor_low": np.fmin(factor_a, factor_b),
            "factor_high": np.fmax(factor_a, factor_b),
            "factor_db_low": np.fmin(to_db(factor_a), to_db(factor_b)),
            "factor_db_high": np.fmax(to_db(factor_a), to_db(factor_b)),
        }

    def factor_of_il(self, il_db: np.ndarray) -> np.ndarray:
        """The factor of the certificate from the insertion loss: V/I = k·50·10^(IL/20), I/V = 1/(V/I)."""
        return factor_of_il(il_db, self.k, self.factor)

    # ── texts ──────────────────────────────────────────────────────────────
    @property
    def factor_name(self) -> str:
        return FACTORS[self.factor][0]

    @property
    def factor_unit(self) -> str:
        return FACTORS[self.factor][1]

    @property
    def factor_db_unit(self) -> str:
        return FACTORS[self.factor][2]

    def ratio_text(self) -> str:
        """«0.1 V/A +1/−0 % sobre alta impedancia (frecuencias de corte de 1 Hz y 20 MHz, −3 dB)»."""
        if self.nominal is None:
            return "—"
        text = f"{_n(self.nominal)} V/A"
        if self.tolerance_low_pct is not None or self.tolerance_high_pct is not None:
            text += f" +{_n(self.tolerance_high_pct or 0)}/−{_n(self.tolerance_low_pct or 0)} %"
        text += f" sobre {self.load}"
        cuts = [value for value in (self.f_low, self.f_high) if value]
        if len(cuts) == 2:
            text += f" (frecuencias de corte de {_freq(self.f_low)} y {_freq(self.f_high)}, −3 dB)"
        elif self.f_low:
            text += f" (frecuencia de corte inferior de {_freq(self.f_low)}, −3 dB)"
        elif self.f_high:
            text += f" (frecuencia de corte superior de {_freq(self.f_high)}, −3 dB)"
        return text

    def formula_text(self) -> str:
        """«IL (dB) = 20·log10( (V/I) / (2·50) ) = −60.00 dB en la banda plana»."""
        k = f"{self.k:g}"
        text = f"IL (dB) = 20·log10( (V/I) / ({k}·50) )"
        if self.flat_il is not None:
            text += f" = {self.flat_il:.2f} dB" + (" en la banda plana" if self.f_low or self.f_high else "")
        return text

    def tolerance_text(self) -> str:
        if self.tolerance_db is None:
            return "—"
        return f"± {_n(self.tolerance_db)} dB con respecto a la pérdida de inserción nominal"

    def criteria_lines(self, span: FrequencyRange | None = None) -> list[tuple[str, list[str]]]:
        """(name, lines) as the certificate writes the criteria."""
        found = [("Relación V/I declarada", [self.ratio_text()]), ("Pérdida de inserción nominal", [self.formula_text()])]
        if self.tolerance_db is not None:
            found.append(("Tolerancia", [self.tolerance_text()]))
        return found

    def criterion_text(self, key: str) -> str:
        return f"{self.formula_text()}; {self.tolerance_text()}" if key == "perdida_insercion" else ""

    # ── record ─────────────────────────────────────────────────────────────
    def to_record(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "relacion_v_i_nominal": self.nominal,
            "carga_relacion_v_i": self.load,
            "k": self.k,
            "tolerancia_v_i_inferior_pct": self.tolerance_low_pct,
            "tolerancia_v_i_superior_pct": self.tolerance_high_pct,
            "frecuencia_corte_inferior_hz": self.f_low,
            "frecuencia_corte_superior_hz": self.f_high,
            TOLERANCE_KEY: self.tolerance_db,
            "origen_tolerancia": self.tolerance_origin,
            FACTOR_KEY: self.factor,
            REV_KEY: self.rev,
        }
        if self.nominal_range is not None:
            data["rango_hz"] = [self.nominal_range.start, self.nominal_range.stop]
        if self.origin:
            data["origen"] = dict(self.origin)
        return {key: value for key, value in data.items() if value is not None}

    @classmethod
    def from_record(cls, data: Mapping[str, Any] | None) -> ProbeSpecification | None:
        if not data:
            return None
        span = data.get("rango_hz")
        try:
            nominal_range = FrequencyRange(float(span[0]), float(span[1])) if span else None
        except (TypeError, ValueError, IndexError):
            nominal_range = None
        fields = dict(data)
        fields["frecuencia_corte_inferior"] = data.get("frecuencia_corte_inferior_hz")
        fields["frecuencia_corte_superior"] = data.get("frecuencia_corte_superior_hz")
        fields.pop(OWN_TOLERANCE, None)
        spec = cls.from_fields(fields, data.get(TOLERANCE_KEY), str(data.get(FACTOR_KEY) or "V/I"), bool(data.get(REV_KEY, True)), nominal_range)
        spec.tolerance_origin = data.get("origen_tolerancia", spec.tolerance_origin)
        spec.origin = dict(data.get("origen") or {})
        return spec

    def curves(self, traces: tuple[str, ...], frequencies: np.ndarray | None = None) -> list:
        """Limit lines of the chart (|S| in dB): the window of the insertion loss on S21 / S12."""
        from calelektra.procedures.specs import SpecCurve

        if frequencies is None:
            if self.nominal_range is None:
                return []
            frequencies = np.geomspace(max(self.nominal_range.start, 1e-3), self.nominal_range.stop, 801)
        f = np.asarray(frequencies, dtype=float)
        f = f[self.inside(f)]
        if not len(f) or not self.evaluable:
            return []
        limits = self.limits(f)
        parameters = [p for p in ("S21", "S12") if p in traces and (p == "S21" or self.rev)]
        curves = []
        for key, kind, name in (("il_low", "minimo", "IL mín."), ("il_high", "maximo", "IL máx.")):
            keep = np.isfinite(limits[key])
            curves += [SpecCurve(name, p, "magnitud_db", kind, None, f[keep], limits[key][keep]) for p in parameters]
        return curves


def to_db(values: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return 20 * np.log10(np.abs(np.asarray(values, dtype=float)))


def factor_of_il(il_db: np.ndarray, k: float, factor: str = "V/I") -> np.ndarray:
    """V/I = k·50·10^(IL/20) (V/A) or I/V = 1/(V/I) (A/V), from the insertion loss in dB."""
    v_i = k * Z0 * 10 ** (np.asarray(il_db, dtype=float) / 20)
    if factor == "I/V":
        with np.errstate(divide="ignore", invalid="ignore"):
            return 1.0 / v_i
    return v_i


def factor_uncertainty(factor: np.ndarray, u_il_db: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(U+, U−) of the linear factor from the expanded uncertainty of the insertion loss (exact, asymmetric)."""
    f = np.abs(np.asarray(factor, dtype=float))
    u = np.asarray(u_il_db, dtype=float)
    return f * (10 ** (u / 20) - 1), f * (1 - 10 ** (-u / 20))


@dataclass
class ProbeTrace(CouplerTrace):
    """A quantity of the probe with an asymmetric uncertainty: ``uncertainty`` is U+ and ``uncertainty_low`` U−."""

    uncertainty_low: np.ndarray | None = None


def _uncertainty(uncertainty: Mapping[str, Any] | None, parameter: str, points: int) -> np.ndarray:
    trace = (uncertainty or {}).get(parameter)
    if trace is None:
        return np.full(points, np.nan)
    u_db = trace.magnitude_db if hasattr(trace, "magnitude_db") else trace[0]
    u_db = np.asarray(u_db, dtype=float)
    return u_db if len(u_db) == points else np.full(points, np.nan)


def probe_traces(frequencies: np.ndarray, s: np.ndarray, spec: ProbeSpecification | None, uncertainty: Mapping[str, Any] | None = None) -> dict[str, CouplerTrace]:
    """The quantities of the probe from the S-parameters (points, 2, 2) of its measurement in the JIG."""
    f = np.asarray(frequencies, dtype=float)
    s = np.asarray(s)
    points = len(f)
    k = spec.k if spec is not None else 2.0
    factor = spec.factor if spec is not None else "V/I"
    name, unit, unit_db = FACTORS[factor]
    traces: dict[str, CouplerTrace] = {}
    with np.errstate(divide="ignore", invalid="ignore"):
        for key, parameter, label in (("vswr_fwd", "S11", "VSWR del puerto 1 (entrada del JIG)"), ("vswr_rev", "S22", "VSWR del puerto 2 (salida de la sonda)")):
            rho = np.abs(s[:, INDEX[parameter][0], INDEX[parameter][1]])
            u_rho = rho * LN10_20 * _uncertainty(uncertainty, parameter, points)
            traces[key] = CouplerTrace(key, label, "", (1 + rho) / (1 - rho), 2 * u_rho / (1 - rho) ** 2, parameter)
        for direction, parameter in (("fwd", "S21"), ("rev", "S12")):
            values = s[:, INDEX[parameter][0], INDEX[parameter][1]]
            il = db(values)
            u_il = _uncertainty(uncertainty, parameter, points)
            sense = "Fwd" if direction == "fwd" else "Rev"
            traces[f"perdida_{direction}"] = CouplerTrace(f"perdida_{direction}", f"Pérdida de inserción {sense}", "dB", il, u_il, parameter, np.degrees(np.angle(values)))
            linear = factor_of_il(il, k, factor)
            plus, minus = factor_uncertainty(linear, u_il)
            traces[f"factor_{direction}"] = ProbeTrace(f"factor_{direction}", f"{name} {sense}", unit, linear, plus, parameter, uncertainty_low=minus)
            traces[f"factor_db_{direction}"] = CouplerTrace(f"factor_db_{direction}", f"{name} {sense} (dB)", unit_db, to_db(linear), u_il, parameter)
    return traces


def _criteria(spec: ProbeSpecification) -> tuple[Criterion, ...]:
    parameters = (("Fwd", "perdida_fwd"), ("Rev", "perdida_rev")) if spec.rev else (("Fwd", "perdida_fwd"),)
    return (Criterion("perdida_insercion", "Pérdida de inserción", "dB", parameters, ("il_low", "il_high"), "ventana"),)


def evaluate_probe(
    frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: ProbeSpecification, excluded: Mapping[str, np.ndarray] | None = None
) -> list[dict]:
    """Pass / fail of the insertion loss (the transfer curve) against the nominal curve ± the tolerance, as entries of
    the test record (``evaluacion``). The factor is the same curve: it passes and fails with it."""
    f = np.asarray(frequencies, dtype=float)
    if not spec.evaluable:
        return []
    return evaluate_points(f, traces, spec.limits(f), spec.inside(f), _criteria(spec), spec.criterion_text, excluded, "no se ha medido")


def probe_failures(frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: ProbeSpecification) -> dict[str, np.ndarray]:
    """Trace → points that fail the criterion: the proposals of limitations."""
    f = np.asarray(frequencies, dtype=float)
    if not spec.evaluable:
        return {}
    return failing_points(f, traces, spec.limits(f), spec.inside(f), _criteria(spec))


def probe_summary(frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: ProbeSpecification | None) -> dict[str, Any]:
    """``resultados.sonda`` of the record: range of each quantity inside the range of use, with the factor of the
    certificate, its units and k."""
    f = np.asarray(frequencies, dtype=float)
    inside = spec.inside(f) if spec is not None else np.ones(len(f), dtype=bool)
    data: dict[str, Any] = {}
    for key, trace in traces.items():
        values = trace.values[inside & np.isfinite(trace.values)]
        if len(values):
            data[key] = {"min": round(float(values.min()), 6), "max": round(float(values.max()), 6)}
    if spec is not None:
        data["factor"] = {"nombre": spec.factor_name, "unidad": spec.factor_unit, "unidad_db": spec.factor_db_unit, "k": spec.k}
    return data


def probe_csv_columns(frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: ProbeSpecification | None) -> tuple[list[str], list[np.ndarray]]:
    """Header and columns of ``<resultado>_sonda.csv`` (``results.write_csv``): each direction with its insertion loss,
    the factor (linear, with U+ and U−, and in dB) and the limits of the window."""
    f = np.asarray(frequencies, dtype=float)
    nan = np.full(len(f), np.nan)
    limits = spec.limits(f) if spec is not None else {}
    unit, unit_db = (spec.factor_unit, spec.factor_db_unit) if spec is not None else FACTORS["V/I"][1:]
    name = spec.factor_name if spec is not None else FACTORS["V/I"][0]
    header, columns = ["Frecuencia (Hz)"], [f]
    for key, sense, parameter in [("fwd", "Fwd", "S21")] + ([("rev", "Rev", "S12")] if spec is None or spec.rev else []):
        il, factor, factor_db = traces[f"perdida_{key}"], traces[f"factor_{key}"], traces[f"factor_db_{key}"]
        low = factor.uncertainty_low if isinstance(factor, ProbeTrace) and factor.uncertainty_low is not None else factor.uncertainty
        header += [
            f"Pérdida de inserción {parameter} ({sense}, dB)", f"U pérdida de inserción {sense} (dB)",
            f"{name} {sense} ({unit})", f"U+ {name} {sense} ({unit})", f"U- {name} {sense} ({unit})",
            f"{name} {sense} ({unit_db})", f"U {name} {sense} ({unit_db})",
        ]
        columns += [il.values, il.uncertainty, factor.values, factor.uncertainty, low, factor_db.values, factor_db.uncertainty]
    header += ["Límite inferior IL (dB)", "Límite superior IL (dB)", f"Límite inferior {name} ({unit})", f"Límite superior {name} ({unit})"]
    columns += [limits.get(key, nan) for key in ("il_low", "il_high", "factor_low", "factor_high")]
    return header, columns


def write_elektra_probe_csv(path, frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: ProbeSpecification | None):
    """The correction file of a current probe for ELEKTRA, as ATN VNA Tools exports it (without phase), in the range of
    use: ``freq[Hz]; IL[dB]; V/I[V/A]; V/I[dB(V/A)]`` (or I/V, the factor of the template), Fwd (S21)."""
    from datetime import datetime, timezone

    f = np.asarray(frequencies, dtype=float)
    inside = spec.inside(f) if spec is not None else np.ones(len(f), dtype=bool)
    factor = spec.factor if spec is not None else "V/I"
    _name, unit, unit_db = FACTORS[factor]
    lines = [
        "! CAL-ELEKTRA",
        datetime.now(timezone.utc).strftime("! Created: UTC %m/%d/%Y %I:%M:%S %p"),
        "; ".join(["freq[Hz]", "IL[dB]", f"{factor}[{unit}]", f"{factor}[{unit_db}]"]),
    ]
    il, linear, in_db = traces["perdida_fwd"].values, traces["factor_fwd"].values, traces["factor_db_fwd"].values
    for index in np.flatnonzero(inside):
        lines.append("; ".join(f"{value}" for value in (f[index], il[index], linear[index], in_db[index])))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
