"""Uncertainty budget of the antenna factor: one per type of antenna and method (``defaults.py``).

Each row of a budget is a source of uncertainty that acts on the SIL of each measurement (``sil``), on the site
constant of each pair, i.e. its geometry (``k``), or directly on the antenna factor (``fa``). Its standard uncertainty
in dB is either a value of the laboratory (``valor``, with its distribution) or computed (``vna``, ``desadaptacion``,
``distancia``, ``altura``, ``apuntamiento``, ``polarizacion``, ``centro_fase``, ``campo_cercano``, ``factor_patron``,
the rows of the ECSM, the TEM cell and the loops) from the measurement, the antennas and the meters of distance,
height and angle (``instruments.py``):

- distance: δA = ∂K/∂d·δd, linear: u = |∂K/∂d|·u_d, ∂K/∂d = 20/(d·ln 10) dB/m (plus the near-field term);
- height (vertical offset Δh of the antennas, free space): the path grows to √(d² + Δh²) and each antenna sees the
  other at θ = Δh/d off its boresight. The effect is quadratic, δA = c_h·Δh², with
  c_h = (10/ln 10)/d² + (180/(π·d))²·Σ p_i, p_i the pattern coefficient of the antenna i in the vertical plane;
- pointing (azimuth or elevation): δA = Σ p_i·θ_i², each antenna with its own error θ_i;
- polarization (roll ψ between the antennas): δA = −20·lg cos ψ ≈ (20/ln 10)·(π/180)²·ψ² (ψ in °);
- the pattern (CISPR 16-1-6 E.2, the double-ridged horn): the field falls as cos(45°·θ/θ_3), θ_3 half the
  beamwidth at −3 dB; for small angles p = (20/ln 10)·½·(π/(4·θ_3))² dB/°² (a loop: θ_3 = 45°, cos θ).

A quadratic effect δA = Σ a_i·x_i², x_i normal with mean 0 and standard uncertainty u_i, is never negative: its
expectation Σ a_i·u_i² is not corrected and its variance is 2·Σ a_i²·u_i⁴ (GUM 5.1.2, second order). The row takes
the root mean square of the error, both together: u = √((Σ a_i·u_i²)² + 2·Σ a_i²·u_i⁴) (√3·a·u² for one variable).

The method gives the sensitivity of each kind of row (CISPR 16-1-6 7.4): three antennas, ½ for each measurement and
each pair (Eq. 34; √3/2 when the three are alike, Eq. 36); two identical antennas, ½; standard antenna, 1 for each of
its two measurements and 1 for F_a(STA) (Eq. 52 and 53); ECSM, TEM cell and loops, 1 (Eq. 9). The rows on ``fa`` have
sensitivity 1. u_c = √Σ u_i² and U = k·u_c.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from calelektra.antennas import factor as af
from calelektra.antennas.instruments import Meter

LN10 = math.log(10)
POLARIZATION_COEFFICIENT = 20 / LN10 / 2 * (math.pi / 180) ** 2  # dB/°²: −20·lg cos ψ ≈ this·ψ²

Distribution = Literal["normal", "rectangular", "triangular", "en_u"]
DISTRIBUTION_DIVISORS = {"normal": 1.0, "rectangular": math.sqrt(3), "triangular": math.sqrt(6), "en_u": math.sqrt(2)}
DISTRIBUTIONS = {"normal": "Normal", "rectangular": "Rectangular", "triangular": "Triangular", "en_u": "En U"}
ActsOn = Literal["sil", "k", "fa"]
ACTS_ON = {"sil": "SIL de cada medida", "k": "Geometría de cada par (K)", "fa": "Factor de antena"}

ROW_KINDS: dict[str, str] = {
    "valor": "Valor del laboratorio",
    "vna": "Instrumentación: VNA (fichero de incertidumbres)",
    "desadaptacion": "Desadaptación (adaptación efectiva del VNA y reflexiones medidas)",
    "distancia": "Distancia (medidor de distancia)",
    "altura": "Altura (medidor de altura)",
    "apuntamiento": "Apuntamiento (medidor de ángulo)",
    "polarizacion": "Polarización (medidor de ángulo)",
    "centro_fase": "Centro de fase",
    "campo_cercano": "Campo cercano",
    "factor_patron": "Factor de antena de la antena patrón (su certificado)",
    "capacidad": "Capacidad de la antena ficticia (ECSM)",
    "altura_efectiva": "Altura efectiva de la varilla (ECSM)",
    "septo": "Altura del septo de la celda TEM",
    "distancia_cuadros": "Distancia entre los cuadros (medidor de distancia)",
    "diametro_cuadros": "Diámetro de los cuadros",
    "corriente": "Corriente del cuadro emisor (S11)",
}
DEFAULT_ACTS_ON = {
    "vna": "sil", "desadaptacion": "sil", "distancia": "k", "altura": "k", "apuntamiento": "k", "polarizacion": "k",
    "centro_fase": "k", "campo_cercano": "k", "factor_patron": "fa", "capacidad": "fa", "altura_efectiva": "fa",
    "septo": "fa", "distancia_cuadros": "k", "diametro_cuadros": "k", "corriente": "sil",
}  # fmt: skip
PLANES = {"horizontal": "Azimut (plano horizontal)", "vertical": "Elevación (plano vertical)"}


class _Model(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class BudgetRow(_Model):
    """A source of uncertainty of the budget (YAML: ``presupuesto`` of the antenna settings of the test template)."""

    id: str
    name: str = Field(alias="nombre")
    kind: str = Field(default="valor", alias="tipo")
    acts_on: ActsOn = Field(default="fa", alias="actua_en")
    value: float | None = Field(default=None, alias="valor", ge=0)  # dB: the semi-range or U (normal, with k)
    distribution: Distribution = Field(default="rectangular", alias="distribucion")
    coverage: float = Field(default=1.0, alias="k", gt=0)  # of a normal value: 2 when it is an expanded U
    parameters: dict[str, Any] = Field(default_factory=dict, alias="parametros")
    active: bool = Field(default=True, alias="activa")
    note: str | None = Field(default=None, alias="nota")

    @property
    def divisor(self) -> float:
        return self.coverage if self.distribution == "normal" else DISTRIBUTION_DIVISORS[self.distribution]

    @property
    def standard_value(self) -> float:
        """u of a «valor» row: the value over its divisor."""
        return (self.value or 0.0) / self.divisor

    def parameter(self, key: str, default: Any = None) -> Any:
        value = self.parameters.get(key, default)
        return default if value is None else value

    def to_yaml_dict(self) -> dict[str, Any]:
        data = self.model_dump(by_alias=True, exclude_none=True, mode="json")
        if not data.get("parametros"):
            data.pop("parametros", None)
        if data.get("activa", True):
            data.pop("activa", None)
        if self.value is None:  # a computed row without a value to fall back on
            data.pop("distribucion", None)
            data.pop("k", None)
        elif self.distribution != "normal":
            data.pop("k", None)
        return data


# ── what the evaluation needs ──────────────────────────────────────────────────────────────────────────────────
Curve = Callable[[np.ndarray], np.ndarray]


def constant_curve(value: float) -> Curve:
    return lambda f: np.full(len(np.atleast_1d(f)), float(value))


@dataclass
class AntennaInfo:
    """An antenna of a measurement: its type and what the budget needs of it (beamwidths, phase centre…)."""

    name: str  # «AUC», «2», «3», «STA», «TX»…
    kind: str = "biconica"
    beamwidth_e: Curve | None = None  # full beamwidth at −3 dB, E plane (°); None: omnidirectional
    beamwidth_h: Curve | None = None  # H plane (°)
    circular: bool = False  # circular polarization (insensitive to the roll)
    phase_offset: Curve | None = None  # d_f − d_P of an LPDA, Δ behind the aperture of a horn (m)
    phase_uncertainty: Curve | None = None  # semi-range of the position of its phase centre (m), rectangular
    standard_factor: Curve | None = None  # F_a of a standard antenna (its certificate), dB(1/m)
    standard_uncertainty: Curve | None = None  # its standard uncertainty u (dB)

    def plane_beamwidth(self, plane: str, polarization: str) -> Curve | None:
        """Beamwidth in the horizontal or vertical plane: with vertical polarization the vertical plane is E."""
        e_plane = (plane == "vertical") == (polarization.upper() != "H")
        return self.beamwidth_e if e_plane else self.beamwidth_h


def pattern_coefficient(beamwidth_deg) -> np.ndarray:
    """p (dB/°²) of the pattern cos(45°·θ/θ_3), θ_3 = beamwidth/2: p = (20/ln 10)·½·(π/(4·θ_3))²; 0 if omni."""
    width = np.asarray(beamwidth_deg, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        p = 20 / LN10 / 2 * (math.pi / (4 * (width / 2))) ** 2
    return np.where(np.isfinite(p) & (width > 0) & (width < 360), p, 0.0)


def quadratic_rms(coefficients: list[np.ndarray], uncertainties: list[float]) -> np.ndarray:
    """RMS of δ = Σ a_i·x_i², x_i ~ N(0, u_i²): √((Σ a_i·u_i²)² + 2·Σ a_i²·u_i⁴)."""
    mean = sum(a * u**2 for a, u in zip(coefficients, uncertainties))
    variance = 2 * sum(a**2 * u**4 for a, u in zip(coefficients, uncertainties))
    return np.sqrt(mean**2 + variance)


@dataclass
class Measurement:
    """One measurement of the method: a pair of antennas (or the direct / antenna measurement of the ECSM…)."""

    name: str  # «2→1», «STA», «AUC», «Directa», «Antena», «Celda», «Cuadro», «Cuadros»
    frequencies: np.ndarray
    s11: np.ndarray
    s21: np.ndarray
    s22: np.ndarray
    tx: AntennaInfo | None = None
    rx: AntennaInfo | None = None
    distance_m: float | None = None  # between the reference points
    phase_distance_m: np.ndarray | None = None  # between the phase centres (the K of the pair, if corrected)
    vna_u_db: np.ndarray | None = None  # standard uncertainty of 20·lg|S21| from the VNA file
    placement: bool = False  # the SAM: only the placement of the receiving antenna counts

    @property
    def geometry_distance(self) -> np.ndarray:
        if self.phase_distance_m is not None:
            return np.asarray(self.phase_distance_m, dtype=float)
        return np.full(len(self.frequencies), float(self.distance_m or np.nan))


@dataclass
class BudgetContext:
    """Everything the rows need: method, settings, meters and measurements."""

    method: str  # tam | sam | identicas | ecsm | celda_tem | cuadros
    frequencies: np.ndarray
    measurements: list[Measurement]  # the SIL of each measurement
    pairs: list[Measurement]  # the geometries (TAM: the 3 pairs; SAM: the 2 placements; others: one)
    meters: dict[str, Meter]
    polarization: str = "V"
    near_field: str = "corregir"  # corregir | incertidumbre | omitir
    phase_centre: str = "corregir"  # corregir | incertidumbre | omitir
    antenna: AntennaInfo | None = None  # the antenna whose factor is evaluated
    capacitance_pf: np.ndarray | None = None  # ECSM: C_a
    septum_m: float | None = None  # TEM cell: b
    loops: dict[str, float] = field(default_factory=dict)  # transmit_diameter, receive_diameter, distance, turns, formula

    def meter(self, key: str) -> float:
        meter = self.meters.get(key)
        return meter.standard if meter is not None else 0.0


# ── the rows ───────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class RowEvaluation:
    """Standard uncertainty (dB) of a row for one measurement or pair, and how it was derived."""

    standard_db: np.ndarray
    input_text: str = ""
    sensitivity_text: str = ""


def _fmt(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}g}".replace(".", ",")


def _value_row(row: BudgetRow, f: np.ndarray) -> RowEvaluation:
    return RowEvaluation(np.full(len(f), row.standard_value), f"{_fmt(row.value or 0)} dB", f"÷ {_fmt(row.divisor)}")


def _vna(row: BudgetRow, m: Measurement, ctx: BudgetContext) -> RowEvaluation:
    if m.vna_u_db is None or not np.any(np.isfinite(m.vna_u_db)):
        fallback = row.standard_value
        return RowEvaluation(np.full(len(m.frequencies), fallback), "sin fichero de incertidumbres del VNA", f"valor {_fmt(row.value or 0)} dB")
    return RowEvaluation(np.asarray(m.vna_u_db, dtype=float), "U(|S21|)/k del fichero del VNA", "1")


def _mismatch(row: BudgetRow, m: Measurement, ctx: BudgetContext) -> RowEvaluation:
    rl_source = float(row.parameter("perdida_retorno_fuente_db", 35.0))
    rl_load = float(row.parameter("perdida_retorno_carga_db", 35.0))
    g_s, g_l = 10 ** (-rl_source / 20), 10 ** (-rl_load / 20)
    s11, s22, s21 = np.abs(m.s11), np.abs(m.s22), np.abs(m.s21)
    term = g_s * s11 + g_l * s22 + g_s * g_l * s11 * s22 + g_s * g_l * s21**2  # CISPR 16-1-6 Eq. 13 and 14
    worst = np.maximum(np.abs(20 * np.log10(1 + term)), np.abs(20 * np.log10(np.clip(1 - term, 1e-12, None))))
    return RowEvaluation(worst / math.sqrt(2), f"Γ_S = {_fmt(g_s)}, Γ_L = {_fmt(g_l)}; |S11|, |S22| medidos", "en U: M/√2")


def _distance(row: BudgetRow, m: Measurement, ctx: BudgetContext) -> RowEvaluation:
    u_d = ctx.meter("distancia")
    near = ctx.near_field == "corregir"
    slope = np.abs(af.constant_derivative(m.frequencies, m.geometry_distance, near))
    return RowEvaluation(slope * u_d, f"u_d = {_fmt(u_d)} m", f"∂K/∂d = {_fmt(float(np.nanmedian(slope)))} dB/m")


def _antennas(m: Measurement) -> list[AntennaInfo]:
    if m.placement:  # the SAM: the transmitting antenna does not move
        return [m.rx] if m.rx else []
    return [a for a in (m.tx, m.rx) if a is not None]


def _height(row: BudgetRow, m: Measurement, ctx: BudgetContext) -> RowEvaluation:
    u_h = ctx.meter("altura")
    u_offset = u_h if m.placement else math.sqrt(2) * u_h  # Δh = h_tx − h_rx, both measured
    d = m.geometry_distance
    coefficient = 10 / LN10 / d**2
    for antenna in _antennas(m):
        width = antenna.plane_beamwidth("vertical", ctx.polarization)
        if width is not None:
            coefficient = coefficient + (180 / (math.pi * d)) ** 2 * pattern_coefficient(width(m.frequencies))
    value = quadratic_rms([coefficient], [u_offset])
    return RowEvaluation(value, f"u_h = {_fmt(u_h)} m; u(Δh) = {_fmt(u_offset)} m", f"c_h = {_fmt(float(np.nanmedian(coefficient)))} dB/m²; √3·c_h·u²")


def _pointing(row: BudgetRow, m: Measurement, ctx: BudgetContext) -> RowEvaluation:
    u_a = ctx.meter("angulo")
    plane = str(row.parameter("plano", "horizontal"))
    coefficients, widths = [], []
    for antenna in _antennas(m):
        width = antenna.plane_beamwidth(plane, ctx.polarization)
        if width is not None:
            values = width(m.frequencies)
            coefficients.append(pattern_coefficient(values))
            widths.append(float(np.nanmedian(values)))
    if not coefficients:
        return RowEvaluation(np.zeros(len(m.frequencies)), f"u_θ = {_fmt(u_a)}°", "omnidireccional")
    value = quadratic_rms(coefficients, [u_a] * len(coefficients))
    text = ", ".join(f"{_fmt(w)}°" for w in widths)
    return RowEvaluation(value, f"u_θ = {_fmt(u_a)}° por antena; haz −3 dB {text}", "√((Σp)² + 2Σp²)·u²")


def _polarization(row: BudgetRow, m: Measurement, ctx: BudgetContext) -> RowEvaluation:
    u_a = ctx.meter("angulo")
    antennas = _antennas(m) if m.placement else [a for a in (m.tx, m.rx) if a is not None]
    if any(a.circular for a in (m.tx, m.rx) if a is not None):
        return RowEvaluation(np.zeros(len(m.frequencies)), f"u_θ = {_fmt(u_a)}°", "polarización circular: sin efecto")
    u_roll = u_a * math.sqrt(max(len(antennas), 1))  # ψ = ψ_tx − ψ_rx
    value = quadratic_rms([np.full(len(m.frequencies), POLARIZATION_COEFFICIENT)], [u_roll])
    return RowEvaluation(value, f"u_θ = {_fmt(u_a)}°; u(ψ) = {_fmt(u_roll)}°", f"p = {_fmt(POLARIZATION_COEFFICIENT)} dB/°²")


def _phase_centre(row: BudgetRow, m: Measurement, ctx: BudgetContext) -> RowEvaluation:
    f = m.frequencies
    if ctx.phase_centre == "omitir":
        return RowEvaluation(np.zeros(len(f)), "sin corrección ni contribución", "—")
    near = ctx.near_field == "corregir"
    d = m.geometry_distance
    slope = np.abs(af.constant_derivative(f, d, near))
    model = np.zeros(len(f))
    for antenna in _antennas(m):
        if antenna.phase_uncertainty is not None:
            model = model + (antenna.phase_uncertainty(f) / math.sqrt(3)) ** 2
    value = slope * np.sqrt(model)
    text = "posición del centro de fase (rectangular)"
    if ctx.phase_centre == "incertidumbre" and m.distance_m:
        def offset(antenna: AntennaInfo | None) -> np.ndarray:
            return antenna.phase_offset(f) if antenna is not None and antenna.phase_offset is not None else np.zeros(len(f))

        if m.placement:  # the SAM: once, the difference between the phase centres of the AUC and of the STA
            bias = np.zeros(len(f))
            if m is ctx.pairs[-1] and len(ctx.pairs) > 1:
                base = m.distance_m + offset(m.tx)
                bias = np.abs(20 * np.log10((base + offset(m.rx)) / (base + offset(ctx.pairs[0].rx))))
        else:  # not corrected: 20·lg(d_phase/d)
            bias = np.abs(20 * np.log10((m.distance_m + offset(m.tx) + offset(m.rx)) / m.distance_m))
        value = np.sqrt(value**2 + (bias / math.sqrt(3)) ** 2)
        text += "; sin corregir: 20·lg(d_fase/d)/√3"
    return RowEvaluation(value, text, f"∂K/∂d = {_fmt(float(np.nanmedian(slope)))} dB/m")


def _near_field(row: BudgetRow, m: Measurement, ctx: BudgetContext) -> RowEvaluation:
    f = m.frequencies
    if ctx.method in ("ecsm", "celda_tem", "cuadros") or ctx.near_field == "omitir":
        return RowEvaluation(np.zeros(len(f)), "—", "—")
    if m.placement:  # the SAM: the STA and the AUC at the same place, K cancels
        return RowEvaluation(np.zeros(len(f)), "se cancela en el SAM (misma geometría)", "—")
    delta = np.abs(af.near_field_correction(f, m.geometry_distance))
    if ctx.near_field == "corregir":
        fraction = float(row.parameter("fraccion_residual", 0.2))
        return RowEvaluation(fraction * delta / math.sqrt(3), f"residual {_fmt(100 * fraction)} % de la corrección", "rectangular")
    return RowEvaluation(delta / math.sqrt(3), "sin corregir: |ΔK| del campo cercano", "rectangular")


def _standard_factor(row: BudgetRow, ctx: BudgetContext) -> RowEvaluation:
    f = ctx.frequencies
    sta = next((m.rx for m in ctx.measurements if m.rx is not None and m.rx.standard_uncertainty is not None), None)
    if sta is None:
        return RowEvaluation(np.full(len(f), row.standard_value), "sin certificado de la antena patrón", f"valor {_fmt(row.value or 0)} dB")
    return RowEvaluation(sta.standard_uncertainty(f), f"certificado de {sta.name}: U/k", "1")


def _capacitance(row: BudgetRow, ctx: BudgetContext) -> RowEvaluation:
    f = ctx.frequencies
    error = float(row.parameter("error_pf", 1.3))
    c = np.asarray(ctx.capacitance_pf if ctx.capacitance_pf is not None else np.full(len(f), 12.0), dtype=float)
    worst = np.maximum(np.abs(af.capacitance_error_db(c, error)), np.abs(af.capacitance_error_db(c, -error)))
    return RowEvaluation(worst / math.sqrt(3), f"C_a = {_fmt(float(np.nanmedian(c)))} pF ± {_fmt(error)} pF", "20·lg(C_a/(C_a − ε))/√3")


def _effective_height(row: BudgetRow, ctx: BudgetContext) -> RowEvaluation:
    pct = float(row.parameter("error_pct", 4.0))
    value = float(af.effective_height_error_db(pct / 100)) / math.sqrt(3)
    return RowEvaluation(np.full(len(ctx.frequencies), value), f"h_e ± {_fmt(pct)} %", "20·lg(1 + x)/√3")


def _septum(row: BudgetRow, ctx: BudgetContext) -> RowEvaluation:
    b = float(ctx.septum_m or row.parameter("septo_m", 0.5))
    error = float(row.parameter("error_m", 0.002))
    value = abs(20 * math.log10((b - error) / b)) / math.sqrt(3)
    return RowEvaluation(np.full(len(ctx.frequencies), value), f"b = {_fmt(b)} m ± {_fmt(error)} m", "20·lg(b/(b − δb))/√3")


def _loops_field(ctx: BudgetContext, **changes: float) -> np.ndarray:
    g = {**ctx.loops, **changes}
    return 20 * np.log10(
        af.loop_field_per_ampere(
            ctx.frequencies, g["transmit_diameter"], g["receive_diameter"], g["distance"], g.get("turns", 1.0), str(ctx.loops.get("formula", "promediada"))
        )
    )


def _loops_distance(row: BudgetRow, ctx: BudgetContext) -> RowEvaluation:
    u_d = ctx.meter("distancia")
    step = 1e-4
    d = ctx.loops["distance"]
    slope = (_loops_field(ctx, distance=d + step) - _loops_field(ctx, distance=d - step)) / (2 * step)
    return RowEvaluation(np.abs(slope) * u_d, f"u_d = {_fmt(u_d)} m", f"∂(20·lg H/I)/∂L = {_fmt(float(np.nanmedian(slope)))} dB/m")


def _loops_diameter(row: BudgetRow, ctx: BudgetContext) -> RowEvaluation:
    error = float(row.parameter("error_m", 0.001))
    total = np.zeros(len(ctx.frequencies))
    for key in ("transmit_diameter", "receive_diameter"):
        step = 1e-5
        value = ctx.loops[key]
        slope = (_loops_field(ctx, **{key: value + step}) - _loops_field(ctx, **{key: value - step})) / (2 * step)
        total = total + (slope * error / math.sqrt(3)) ** 2
    return RowEvaluation(np.sqrt(total), f"diámetros ± {_fmt(error)} m", "derivada numérica de la ec. 12")


def _current(row: BudgetRow, m: Measurement, ctx: BudgetContext) -> RowEvaluation:
    u_s11 = float(row.parameter("incertidumbre_s11", 0.01))
    denominator = np.abs(1 - np.asarray(m.s11))
    value = 20 * np.log10(1 + u_s11 / np.clip(denominator, 1e-6, None))
    return RowEvaluation(value, f"u(S11) = {_fmt(u_s11)}", "20·lg(1 + u/|1 − S11|)")


PER_MEASUREMENT: dict[str, Callable[[BudgetRow, Measurement, BudgetContext], RowEvaluation]] = {
    "vna": _vna,
    "desadaptacion": _mismatch,
    "distancia": _distance,
    "altura": _height,
    "apuntamiento": _pointing,
    "polarizacion": _polarization,
    "centro_fase": _phase_centre,
    "campo_cercano": _near_field,
    "corriente": _current,
}
GLOBAL: dict[str, Callable[[BudgetRow, BudgetContext], RowEvaluation]] = {
    "factor_patron": _standard_factor,
    "capacidad": _capacitance,
    "altura_efectiva": _effective_height,
    "septo": _septum,
    "distancia_cuadros": _loops_distance,
    "diametro_cuadros": _loops_diameter,
}


# ── the budget ─────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class BudgetLine:
    row: BudgetRow
    sensitivity: float  # of each measurement or pair (½ or 1)
    count: int  # measurements or pairs combined
    standard_db: np.ndarray  # its contribution to u_c, in dB of F_a
    parts: dict[str, np.ndarray] = field(default_factory=dict)  # u of each measurement or pair (before the sensitivity)
    input_text: str = ""
    sensitivity_text: str = ""

    @property
    def coefficient(self) -> float:
        """The equivalent coefficient when the parts are alike: sensitivity·√count (√3/2 in the TAM)."""
        return self.sensitivity * math.sqrt(self.count)


@dataclass
class BudgetResult:
    antenna: str
    frequencies: np.ndarray
    lines: list[BudgetLine]
    combined_db: np.ndarray
    coverage: float

    @property
    def expanded_db(self) -> np.ndarray:
        return self.coverage * self.combined_db

    def at(self, frequency: float) -> int:
        return int(np.argmin(np.abs(self.frequencies - frequency)))


def method_sensitivity(method: str) -> float:
    """Sensitivity of the SIL and the geometry of each measurement or pair: ½ (TAM, two identical antennas) or 1."""
    return 0.5 if method in ("tam", "identicas") else 1.0


def evaluate_budget(rows: list[BudgetRow], ctx: BudgetContext, coverage: float = 2.0) -> BudgetResult:
    """u_c(F_a) of the antenna of ``ctx`` from the rows: each row combined over the measurements or pairs it acts on."""
    f = ctx.frequencies
    weight = method_sensitivity(ctx.method)
    lines: list[BudgetLine] = []

    def combined_line(row: BudgetRow, group: list[Measurement], evaluate: Callable[[Measurement], RowEvaluation]) -> BudgetLine:
        parts, first = {}, None
        for m in group:
            evaluation = evaluate(m)
            first = first or evaluation
            parts[m.name] = np.asarray(evaluation.standard_db, dtype=float)
        total = weight * np.sqrt(sum(p**2 for p in parts.values())) if parts else np.zeros(len(f))
        return BudgetLine(row, weight, len(group), total, parts, first.input_text if first else "", first.sensitivity_text if first else "")

    for row in rows:
        if not row.active:
            continue
        if row.kind == "valor":  # a value of the laboratory: on the factor, or on the SIL or K of each measurement or pair
            evaluation = _value_row(row, f)
            if row.acts_on == "fa":
                lines.append(BudgetLine(row, 1.0, 1, evaluation.standard_db, {}, evaluation.input_text, evaluation.sensitivity_text))
            else:
                group = ctx.measurements if row.acts_on == "sil" else ctx.pairs
                lines.append(combined_line(row, group, lambda m, e=evaluation: e))
        elif row.kind in GLOBAL:  # computed once, on the factor
            evaluation = GLOBAL[row.kind](row, ctx)
            lines.append(BudgetLine(row, 1.0, 1, np.asarray(evaluation.standard_db, dtype=float), {}, evaluation.input_text, evaluation.sensitivity_text))
        elif row.kind in PER_MEASUREMENT:  # computed for each measurement (SIL) or pair (K): where its kind acts
            group = ctx.measurements if DEFAULT_ACTS_ON[row.kind] == "sil" else ctx.pairs
            compute = PER_MEASUREMENT[row.kind]
            lines.append(combined_line(row, group, lambda m, r=row: compute(r, m, ctx)))
        else:
            raise ValueError(f"Tipo de fila del presupuesto desconocido: {row.kind}")
    combined = np.sqrt(sum(np.nan_to_num(line.standard_db) ** 2 for line in lines)) if lines else np.zeros(len(f))
    return BudgetResult(ctx.antenna.name if ctx.antenna else "AUC", f, lines, combined, coverage)
