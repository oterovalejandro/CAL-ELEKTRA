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
factor_fwd/_rev     the factor V/I = k·50·10^(IL/20)                            V/A
factor_db_fwd/_rev  the factor in dB: 20·log10(V/I) = IL + 20·log10(k·50)       dB(V/A)
vswr_fwd, vswr_rev  VSWR of port 1 (input of the JIG with the probe) and port 2  —
==================  =========================================================  ==========

The factor is always V/I (0.22: the I/V of 0.21 is gone). The uncertainty of the
factor comes from that of the insertion loss U_IL (the VNA, dB): in dB it is the
same, U = U_IL; in linear it is asymmetric and exact, the transformation of
IL ± U_IL (ATN VNA Tools):

    U+ = F·(10^(U_IL/20) − 1),   U− = F·(1 − 10^(−U_IL/20))

The specification (``ProbeSpecification``) is the nominal V/I of the datasheet
with its load (k): a fixed value (V/A) or, since 0.22, a formula of the frequency
f (Hz) written in LaTeX (``relacion_v_i_formula``, compiled by ``core/latex.py``),
as the report LE1737 of the laboratory writes it for a Pearson 110:

    V/I = 0.1 · f/√(f² + 1²) · 1/√(1 + (f/20·10⁶)²)

so that

    IL_nom(f) = 20·log10( V/I(f) / (k·50) )

and the acceptance criterion is IL_nom ± t, with t the tolerance of the test
template (``criterios_sonda.tolerancia_db``, the «± 2.5 dB with respect to the
nominal attenuation declared by the manufacturer» of the laboratory) or the own
one of the probe (``tolerancia_factor_db`` of the unit or the EUT). The
tolerance of the manufacturer on the V/I ratio (+1/−0 %) is informative. The
factor passes and fails with the insertion loss (it is the same curve). The
cut-off frequencies of 0.21 (``frecuencia_corte_inferior`` / ``_superior``) are
read as the formula of first order they meant (``legacy_formula``).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from calelektra.core.frequency import FrequencyRange
from calelektra.core.latex import Equation, LatexError, latex_number, parse_latex
from calelektra.core.units import UnitError, format_frequency, parse_frequency
from calelektra.procedures.coupler import CouplerTrace, Criterion, evaluate_points, failing_points
from calelektra.procedures.results import db

PROBE_CATEGORY = "sonda_corriente"
CRITERIA_KEY = "criterios_sonda"  # of the test template
TOLERANCE_KEY = "tolerancia_db"  # ± dB around the nominal curve
REV_KEY = "sentido_rev"  # the Rev direction too (S12): by default
OWN_TOLERANCE = "tolerancia_factor_db"  # of the unit or the EUT
FORMULA_KEY = "relacion_v_i_formula"  # the V/I as a formula of f in LaTeX (0.22)
NOMINAL_KEY = "relacion_v_i_nominal"  # the V/I as a fixed value
Z0 = 50.0
LOADS = {"alta impedancia": 2.0, "50 Ω": 1.0}  # load of the V/I ratio of the manufacturer → k
FACTOR_NAME, FACTOR_UNIT, FACTOR_DB_UNIT = "Factor V/I", "V/A", "dB(V/A)"
SPEC_FIELDS = (
    NOMINAL_KEY,
    FORMULA_KEY,
    "carga_relacion_v_i",
    "tolerancia_v_i_inferior_pct",
    "tolerancia_v_i_superior_pct",
    "frecuencia_corte_inferior",  # 0.21: read as the formula they meant
    "frecuencia_corte_superior",
    OWN_TOLERANCE,
)
VARIABLE = "f"  # the variable of the formula: the frequency in Hz
INDEX = {"S11": (0, 0), "S21": (1, 0), "S12": (0, 1), "S22": (1, 1)}
LN10_20 = math.log(10) / 20


def probe_criteria(criteria: Mapping[str, Any] | None) -> tuple[float | None, bool]:
    """(tolerance in dB, with Rev) of ``criterios_sonda`` of a test template (the «factor» of 0.21 is ignored: V/I)."""
    criteria = criteria or {}
    try:
        tolerance = float(criteria[TOLERANCE_KEY]) if criteria.get(TOLERANCE_KEY) not in (None, "") else None
    except (TypeError, ValueError):
        tolerance = None
    return tolerance, bool(criteria.get(REV_KEY, True))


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


def legacy_formula(nominal: float, f_low: float | None, f_high: float | None) -> str:
    """The V/I of 0.21 (a value with first-order cut-off frequencies) as a formula of f, as the laboratory writes it:
    0.1 · f/√(f² + 1²) · 1/√(1 + (f/20·10⁶)²)."""
    parts = [latex_number(nominal)]
    if f_low:
        parts.append(f"\\frac{{f}}{{\\sqrt{{f^{{2}}+{latex_number(f_low)}^{{2}}}}}}")
    if f_high:
        parts.append(f"\\frac{{1}}{{\\sqrt{{1+\\left(\\frac{{f}}{{{latex_number(f_high)}}}\\right)^{{2}}}}}}")
    return " \\cdot ".join(parts)


def compile_formula(text: str) -> Equation:
    """The V/I of a probe as a formula of f (``LatexError`` if it does not compile or uses another variable)."""
    equation = parse_latex(text)
    others = sorted(equation.variables - {VARIABLE})
    if others:
        raise LatexError(f"la fórmula solo puede usar la frecuencia f (Hz): sobra {', '.join(others)}")
    return equation


@dataclass
class ProbeSpecification:
    nominal: float | None = None  # V/I (V/A) of the datasheet, a fixed value
    formula: str | None = None  # or V/I(f) as LaTeX (f in Hz, V/A)
    load: str = "alta impedancia"  # over which the manufacturer gives it
    tolerance_low_pct: float | None = None  # of the manufacturer on the V/I ratio (informative)
    tolerance_high_pct: float | None = None
    tolerance_db: float | None = None  # ± dB of acceptance around the nominal curve
    tolerance_origin: str | None = None  # plantilla | equipo
    rev: bool = True  # the Rev direction (S12) too
    nominal_range: FrequencyRange | None = None
    problems: list[str] = field(default_factory=list)
    origin: dict[str, str] = field(default_factory=dict)
    equation: Equation | None = field(default=None, repr=False, compare=False)

    @classmethod
    def from_fields(
        cls,
        fields: Mapping[str, Any],
        template_tolerance: float | None = None,
        rev: bool = True,
        nominal_range: FrequencyRange | None = None,
    ) -> ProbeSpecification:
        spec = cls(rev=rev, nominal_range=nominal_range)
        spec.nominal = _number(fields.get(NOMINAL_KEY))
        formula = str(fields.get(FORMULA_KEY) or "").strip() or None
        f_low, f_high = _frequency(fields.get("frecuencia_corte_inferior")), _frequency(fields.get("frecuencia_corte_superior"))
        if formula is None and spec.nominal and (f_low or f_high):  # 0.21: a value with its cut-off frequencies
            formula = legacy_formula(spec.nominal, f_low, f_high)
        load = str(fields.get("carga_relacion_v_i") or "alta impedancia")
        if load not in LOADS:
            spec.problems.append(f"carga de la relación V/I «{load}» desconocida: se toma alta impedancia (k = 2)")
            load = "alta impedancia"
        spec.load = load
        spec.tolerance_low_pct = _number(fields.get("tolerancia_v_i_inferior_pct"))
        spec.tolerance_high_pct = _number(fields.get("tolerancia_v_i_superior_pct"))
        own = _number(fields.get(OWN_TOLERANCE))
        if own is not None:
            spec.tolerance_db, spec.tolerance_origin = own, "equipo"
        elif template_tolerance is not None:
            spec.tolerance_db, spec.tolerance_origin = float(template_tolerance), "plantilla"
        if formula is not None:
            spec.formula = formula
            try:
                spec.equation = compile_formula(formula)
            except LatexError as exc:
                spec.problems.append(f"la fórmula de la relación V/I no es válida: {exc}")
            spec.nominal = None if spec.equation is not None else spec.nominal
        if spec.equation is None and (spec.nominal is None or spec.nominal <= 0):
            if formula is None:
                spec.problems.append("la sonda no tiene relación V/I nominal (valor o fórmula): no se evalúa")
            spec.nominal = None
        elif spec.equation is not None and nominal_range is not None:
            probe = np.geomspace(max(nominal_range.start, 1e-3), max(nominal_range.stop, 2e-3), 61)
            values = spec.v_i(probe)
            if not np.all(np.isfinite(values)):
                spec.problems.append(f"la fórmula de la relación V/I no da un valor positivo en todo su rango ({nominal_range})")
        if spec.evaluable is False and spec.tolerance_db is None and (spec.equation is not None or spec.nominal is not None):
            spec.problems.append("sin tolerancia de aceptación (plantilla de ensayo o propia de la sonda): no se evalúa")
        return spec

    @property
    def k(self) -> float:
        return LOADS[self.load]

    @property
    def is_formula(self) -> bool:
        return self.equation is not None

    @property
    def has_nominal(self) -> bool:
        return self.equation is not None or self.nominal is not None

    @property
    def evaluable(self) -> bool:
        return self.has_nominal and self.tolerance_db is not None

    def v_i(self, frequencies: np.ndarray) -> np.ndarray:
        """The nominal V/I (V/A) at each frequency: the fixed value or the formula; NaN where it is not positive."""
        f = np.asarray(frequencies, dtype=float)
        if self.equation is not None:
            try:
                values = np.asarray(self.equation.evaluate(f=f), dtype=float)
            except (LatexError, TypeError, ValueError):
                return np.full(len(f), np.nan)
            values = np.broadcast_to(values, f.shape).astype(float)
            with np.errstate(invalid="ignore"):
                return np.where(np.isfinite(values) & (values > 0), values, np.nan)
        return np.full(len(f), self.nominal if self.nominal is not None else np.nan)

    def response(self, frequencies: np.ndarray) -> np.ndarray:
        """The nominal V/I relative to its value at its flat band (1 for a fixed value)."""
        values = self.v_i(frequencies)
        peak = np.nanmax(values) if np.any(np.isfinite(values)) else np.nan
        return values / peak

    def nominal_il(self, frequencies: np.ndarray) -> np.ndarray:
        """IL_nom(f) = 20·log10(V/I(f) / (k·50)), dB (negative); NaN without nominal."""
        with np.errstate(divide="ignore", invalid="ignore"):
            return 20 * np.log10(self.v_i(frequencies) / (self.k * Z0))

    @property
    def flat_il(self) -> float | None:
        """The nominal insertion loss of a fixed V/I: 20·log10((V/I)/(k·50))."""
        return 20 * math.log10(self.nominal / (self.k * Z0)) if self.nominal and self.equation is None else None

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
        factor_low, factor_high = self.factor_of_il(low), self.factor_of_il(high)
        return {
            "il_low": low,
            "il_high": high,
            "il_nominal": nominal,
            "factor_low": factor_low,
            "factor_high": factor_high,
            "factor_db_low": to_db(factor_low),
            "factor_db_high": to_db(factor_high),
        }

    def factor_of_il(self, il_db: np.ndarray) -> np.ndarray:
        """V/I = k·50·10^(IL/20) from the insertion loss."""
        return factor_of_il(il_db, self.k)

    # ── texts ──────────────────────────────────────────────────────────────
    factor_name = FACTOR_NAME
    factor_unit = FACTOR_UNIT
    factor_db_unit = FACTOR_DB_UNIT

    def tolerance_pct_text(self) -> str:
        """«+1/−0 %» of the manufacturer (empty without it)."""
        if self.tolerance_low_pct is None and self.tolerance_high_pct is None:
            return ""
        return f"+{_n(self.tolerance_high_pct or 0)}/−{_n(self.tolerance_low_pct or 0)} %"

    def formula_plain(self) -> str:
        """The formula as plain text: «0.1·f/√(f²+1²)·1/√(1+(f/(20·10⁶))²)»."""
        return self.equation.text() if self.equation is not None else (self.formula or "")

    def ratio_text(self) -> str:
        """«0.1 V/A +1/−0 % sobre alta impedancia» or «V/I = 0.1·f/√(f²+1²)… V/A (f en Hz) +1/−0 % sobre alta impedancia»."""
        if self.equation is not None:
            text = f"V/I = {self.formula_plain()} V/A (f en Hz)"
        elif self.nominal is not None:
            text = f"{_n(self.nominal)} V/A"
        else:
            return "—"
        tolerance = self.tolerance_pct_text()
        return f"{text}{' ' + tolerance if tolerance else ''} sobre {self.load}"

    def formula_text(self) -> str:
        """«IL (dB) = 20·log10( (V/I) / (2·50) ) = −60.00 dB»: the insertion loss of the nominal V/I."""
        text = f"IL (dB) = 20·log10( (V/I) / ({self.k:g}·50) )"
        if self.flat_il is not None:
            text += f" = {self.flat_il:.2f} dB"
        return text

    def tolerance_text(self) -> str:
        if self.tolerance_db is None:
            return "—"
        return f"± {_n(self.tolerance_db)} dB con respecto a la pérdida de inserción nominal"

    def criteria_lines(self, span: FrequencyRange | None = None) -> list[tuple[str, list[str]]]:
        """(name, lines) of the criteria in plain text (the forms; the certificate writes equations)."""
        found = [("Relación V/I declarada", [self.ratio_text()]), ("Pérdida de inserción nominal", [self.formula_text()])]
        if self.tolerance_db is not None:
            found.append(("Tolerancia", [self.tolerance_text()]))
        return found

    def criterion_text(self, key: str) -> str:
        return f"{self.formula_text()}; {self.tolerance_text()}" if key == "perdida_insercion" else ""

    # ── equations (the certificate) ────────────────────────────────────────
    def v_i_latex(self) -> str | None:
        """The declared V/I as LaTeX: «\\mathrm{V/I} = 0.1 \\cdot …» (a formula) or «\\mathrm{V/I} = 0.5»."""
        if self.equation is not None:
            return f"\\mathrm{{V/I}} = {self.equation.expression.latex()}"
        if self.nominal is not None:
            return f"\\mathrm{{V/I}} = {latex_number(self.nominal)}"
        return None

    def il_latex(self) -> str:
        """IL (dB) = 20·log10((V/I)/(k·50)) as LaTeX: the equation of the certificate."""
        return f"\\mathrm{{IL}}\\,(\\mathrm{{dB}}) = 20\\cdot\\log_{{10}}\\left(\\frac{{\\mathrm{{V/I}}}}{{{self.k:g}\\cdot 50}}\\right)"

    # ── record ─────────────────────────────────────────────────────────────
    def to_record(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            NOMINAL_KEY: self.nominal,
            FORMULA_KEY: self.formula if self.equation is not None else None,
            "carga_relacion_v_i": self.load,
            "k": self.k,
            "tolerancia_v_i_inferior_pct": self.tolerance_low_pct,
            "tolerancia_v_i_superior_pct": self.tolerance_high_pct,
            TOLERANCE_KEY: self.tolerance_db,
            "origen_tolerancia": self.tolerance_origin,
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
        fields["frecuencia_corte_inferior"] = data.get("frecuencia_corte_inferior_hz")  # records of 0.21
        fields["frecuencia_corte_superior"] = data.get("frecuencia_corte_superior_hz")
        fields.pop(OWN_TOLERANCE, None)
        spec = cls.from_fields(fields, data.get(TOLERANCE_KEY), bool(data.get(REV_KEY, True)), nominal_range)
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


def factor_of_il(il_db: np.ndarray, k: float) -> np.ndarray:
    """V/I = k·50·10^(IL/20) (V/A), from the insertion loss in dB."""
    return k * Z0 * 10 ** (np.asarray(il_db, dtype=float) / 20)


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
    name, unit, unit_db = FACTOR_NAME, FACTOR_UNIT, FACTOR_DB_UNIT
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
            linear = factor_of_il(il, k)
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
        data["factor"] = {"nombre": FACTOR_NAME, "unidad": FACTOR_UNIT, "unidad_db": FACTOR_DB_UNIT, "k": spec.k}
    return data


def probe_csv_columns(frequencies: np.ndarray, traces: Mapping[str, CouplerTrace], spec: ProbeSpecification | None) -> tuple[list[str], list[np.ndarray]]:
    """Header and columns of ``<resultado>_sonda.csv`` (``results.write_csv``): each direction with its insertion loss,
    the factor (linear, with U+ and U−, and in dB) and the limits of the window."""
    f = np.asarray(frequencies, dtype=float)
    nan = np.full(len(f), np.nan)
    limits = spec.limits(f) if spec is not None else {}
    name, unit, unit_db = FACTOR_NAME, FACTOR_UNIT, FACTOR_DB_UNIT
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
    use: ``freq[Hz]; IL[dB]; V/I[V/A]; V/I[dB(V/A)]``, Fwd (S21)."""
    from datetime import datetime, timezone

    f = np.asarray(frequencies, dtype=float)
    inside = spec.inside(f) if spec is not None else np.ones(len(f), dtype=bool)
    factor, unit, unit_db = "V/I", FACTOR_UNIT, FACTOR_DB_UNIT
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
