"""Calibration certificate of a current probe (.docx), as those of the laboratory (``docs/22``).

The template (``informes/certificado_sonda_corriente.docx`` of the library, or
``informe.plantilla`` of the test template) has the pages of the other
certificates; its variables are in ``docs/22_sondas_de_corriente_y_jig.md`` and
those of every certificate (cover, dates, equipment —the JIG among them—,
ambient conditions, changes, limitations of use, verdict) come from
``report.common_context``. What is particular to a probe:

* the requirements: the insertion loss (Fwd, and Rev when the template asks for
  it) and the factor V/I, in linear and in dB, in the range of use;
* the acceptance criteria as the laboratory writes them: «the probe is conforming
  when its measured transfer curve is inside the limits in all the range», the
  V/I ratio declared by the manufacturer (its value, or its formula of f as an
  equation of Word, 0.22) and the nominal insertion loss it gives as an equation
  (IL (dB) = 20·log10((V/I)/(k·50)), ``declared_ratio``), and the tolerance;
* a table per direction, a row per report frequency (``informe.frecuencias``,
  21 by default) with the values of the nearest measured point: the insertion
  loss, the factor in linear (with its asymmetric uncertainty, «+U+ / −U−») and in
  dB, each one with its uncertainty and its limits, in Arial 9 on landscape pages;
* the figures, numbered: the insertion loss and the factor (linear and dB) of
  each direction, in the format of the charts of the laboratory.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from calelektra.catalog.library import Library
from calelektra.core.frequency import FrequencyRange
from calelektra.core.latex import LatexError, office_math
from calelektra.core.units import format_frequency
from calelektra.procedures.cable_results import report_frequencies
from calelektra.procedures.conformity import uncertainty_comment
from calelektra.procedures.coupler import CouplerTrace
from calelektra.procedures.coupler_report import NOT_AVAILABLE, FigureSpec
from calelektra.procedures.figures import coupler_figure, save_figure
from calelektra.procedures.limitations import PROBE_PARAMETERS, excluded_points, limitations_of
from calelektra.procedures.model import REPORT_TEMPLATES, ReportSettings
from calelektra.procedures.probe import ProbeSpecification, ProbeTrace, probe_traces
from calelektra.procedures.record import TestRecord
from calelektra.procedures.report import NONE, Certificate, ReportError, _measurement, _range, _template_of, common_context

PROBE_REPORT_TEMPLATE = REPORT_TEMPLATES["vna_sonda_corriente"]
CONFORMITY = (
    "La sonda de corriente {model} se considerará conforme cuando la curva de transferencia medida se encuentre dentro de los "
    "límites establecidos en todo el rango de frecuencias objeto de calibración."
)
JIG_COMMENT = "El JIG «{jig}» no cumplió sus límites antes de colocar la sonda: {details}."
# rows without uncertainty: the low frequencies of a probe can be below the first range of the file of the VNA
NOT_AVAILABLE_RANGES_NOTE = (
    "N/A: sin incertidumbre; la frecuencia o el nivel medido está fuera de los rangos del fichero de incertidumbres "
    "del analizador."
)


def _freq(value: float) -> str:
    return "DC" if value <= 0 else format_frequency(value, decimal=".")


def _number(value: float, digits: int = 5) -> str:
    return f"{value:.{digits}g}" if math.isfinite(value) else NONE


def _fixed(value: float, digits: int = 4) -> str:
    return f"{value:.{digits}f}" if math.isfinite(value) else NONE


def _u(value: float, u: float, digits: int = 4) -> str:
    if not math.isfinite(value):
        return NONE
    return f"{u:.{digits}f}" if math.isfinite(u) else NOT_AVAILABLE


def _u_linear(value: float, plus: float, minus: float) -> str:
    """«+0.3503 / −0.3384»: the asymmetric uncertainty of the linear factor (3 significant digits)."""
    if not math.isfinite(value):
        return NONE
    if not (math.isfinite(plus) and math.isfinite(minus)):
        return NOT_AVAILABLE
    return f"+{plus:.3g} / −{minus:.3g}"


def _window(low: float, high: float, digits: int | None = 2) -> str:
    """«−62.50 – −57.50»: a value between its two limits."""
    def text(value: float) -> str:
        return f"{value:.{digits}f}" if digits is not None else f"{value:.4g}"


    if math.isfinite(low) and math.isfinite(high):
        return f"{text(low)} – {text(high)}"
    return NONE


@dataclass
class ProbeResults:
    """The quantities of a test of a current probe, read back from its files, with its specification."""

    frequencies: np.ndarray
    traces: dict[str, CouplerTrace]
    spec: ProbeSpecification | None
    has_uncertainty: bool = False

    @property
    def range_of_use(self) -> np.ndarray | None:
        if self.spec is None or self.spec.nominal_range is None:
            return None
        mask = self.spec.inside(self.frequencies)
        return mask if mask.any() else None

    @property
    def directions(self) -> list[tuple[str, str, str]]:
        """(key, sense, S-parameter) of the directions of the certificate: Fwd, and Rev when the template asks for it."""
        rev = self.spec.rev if self.spec is not None else True
        return [("fwd", "Fwd", "S21")] + ([("rev", "Rev", "S12")] if rev else [])

    def limits(self) -> dict[str, np.ndarray]:
        if self.spec is None or not self.spec.evaluable:
            nan = np.full(len(self.frequencies), np.nan)
            return {key: nan for key in ("il_low", "il_high", "factor_low", "factor_high", "factor_db_low", "factor_db_high")}
        return self.spec.limits(self.frequencies)


def probe_results(record: TestRecord) -> ProbeResults:
    """The measurement of a test of a current probe (``ReportError`` without it)."""
    frequencies, s, uncertainty = _measurement(record)
    spec = ProbeSpecification.from_record(record.probe_specification)
    return ProbeResults(frequencies, probe_traces(frequencies, s, spec, uncertainty), spec, bool(uncertainty))


def _rows(results: ProbeResults, nominal: list[float]) -> dict[str, list[dict[str, str]]]:
    """The rows of the table of each direction: the insertion loss and the factor (linear and dB) with their limits."""
    f, limits = results.frequencies, results.limits()
    rows: dict[str, list[dict[str, str]]] = {"fwd": [], "rev": []}
    for key, _sense, _parameter in results.directions:
        il, factor, factor_db = results.traces[f"perdida_{key}"], results.traces[f"factor_{key}"], results.traces[f"factor_db_{key}"]
        minus = factor.uncertainty_low if isinstance(factor, ProbeTrace) and factor.uncertainty_low is not None else factor.uncertainty
        for target in nominal:
            i = int(np.argmin(np.abs(f - target)))
            value = float(il.values[i])
            linear = float(factor.values[i])
            in_db = float(factor_db.values[i])
            inside = (limits["il_low"][i] <= value <= limits["il_high"][i]) if math.isfinite(limits["il_low"][i]) else None
            rows[key].append(
                {
                    "frecuencia": format_frequency(float(target), decimal="."),
                    "frecuencia_medida": format_frequency(float(f[i]), decimal="."),
                    "perdida": _fixed(value),
                    "u_perdida": _u(value, float(il.uncertainty[i])),
                    "limite_perdida": _window(float(limits["il_low"][i]), float(limits["il_high"][i])),
                    "factor": _number(linear),
                    "u_factor": _u_linear(linear, float(factor.uncertainty[i]), float(minus[i])),
                    "limite_factor": _window(float(limits["factor_low"][i]), float(limits["factor_high"][i]), None),
                    "factor_db": _fixed(in_db),
                    "u_factor_db": _u(in_db, float(factor_db.uncertainty[i])),
                    "limite_factor_db": _window(float(limits["factor_db_low"][i]), float(limits["factor_db_high"][i])),
                    "pasa": NONE if inside is None else ("PASA" if inside else "FALLA"),
                }
            )
    return rows


def figure_specs(results: ProbeResults) -> list[FigureSpec]:
    """The figures of the certificate: the insertion loss and the factor (linear and dB) of each direction."""
    spec = results.spec
    name = spec.factor_name if spec is not None else "Factor V/I"
    unit = spec.factor_unit if spec is not None else "V/A"
    unit_db = spec.factor_db_unit if spec is not None else "dB(V/A)"
    short = name.replace("Factor ", "")
    found = []
    for key, sense, parameter in results.directions:
        found += [
            FigureSpec(f"perdida_{key}", f"Resultado de la calibración de la pérdida de inserción {sense}.", f"{parameter} (Insertion Loss)", f"Pérdida de inserción {sense} (dB)", 1.0, ("il_low", "il_high")),
            FigureSpec(f"factor_{key}", f"Resultado de la calibración del factor {short} {sense} ({unit}).", f"{short} {sense} ({parameter})", f"{name} {sense} ({unit})", 0.0, ("factor_low", "factor_high")),
            FigureSpec(f"factor_db_{key}", f"Resultado de la calibración del factor {short} {sense} en dB ({unit_db}).", f"{short} {sense} ({parameter})", f"{name} {sense} ({unit_db})", 1.0, ("factor_db_low", "factor_db_high")),
        ]
    return found


def draw_probe_figures(results: ProbeResults, folder: Path, chosen: list[FigureSpec], logarithmic: bool = False) -> dict[str, Path]:
    """The charts of the certificate as PNG files in ``folder`` (``FiguresUnavailable`` without matplotlib)."""
    f = results.frequencies
    scale = "log" if logarithmic and f[0] > 0 else "linear"
    mask = results.range_of_use
    limits = results.limits()
    paths = {}
    for spec in chosen:
        trace = results.traces[spec.key]
        uncertainty = trace.uncertainty
        if isinstance(trace, ProbeTrace) and trace.uncertainty_low is not None:
            uncertainty = (trace.uncertainty, trace.uncertainty_low)
        figure = coupler_figure(f, trace.values, uncertainty, spec.label, spec.ylabel, spec.margin, [limits[key] for key in spec.limits], mask, scale)
        paths[spec.key] = save_figure(figure, folder / f"figura_{spec.key}.png")
    return paths


@dataclass
class ProbeTables:
    """The tables of the certificate of a test of a current probe, with what they come from."""

    results: ProbeResults
    rows: dict[str, list[dict[str, str]]]
    nominal: list[float]
    span: FrequencyRange
    measured: FrequencyRange
    logarithmic: bool
    settings: ReportSettings
    k: float
    nominal_span: FrequencyRange | None = None  # the range of the test template (the requirements), as the laboratory


def nominal_range(template, span: FrequencyRange, spec_range: FrequencyRange | None) -> FrequencyRange:
    """The range of the requirements: that of the test template (inside the range of the equipment), not the first and
    last measured points (a logarithmic sweep cut to the range of the test does not end on it)."""
    wanted = template.test_range if template is not None and template.test_range is not None else span
    if spec_range is not None:
        low, high = max(wanted.start, spec_range.start), min(wanted.stop, spec_range.stop)
        wanted = FrequencyRange(low, high) if high > low else wanted
    return wanted


def table_span(span: FrequencyRange, wanted: FrequencyRange, frequencies: np.ndarray, logarithmic: bool) -> FrequencyRange:
    """The first and the last frequency of the tables: those of the requirements (``wanted``, the range of the test
    template) where the measured points reach them to within one step of the sweep, as the tables of the laboratory
    («200 Hz» with the values of the nearest point, 207.8 Hz, like the other rows: a logarithmic sweep cut to the range of
    the test does not start or end on it); otherwise those of ``span``."""
    f = np.asarray(frequencies, dtype=float)
    if len(f) < 2:
        return span

    def reached(target: float, edge: float, neighbour: float) -> bool:
        if logarithmic and min(target, edge, neighbour) > 0:
            return abs(math.log(target / edge)) <= abs(math.log(neighbour / edge)) * (1 + 1e-9)
        return abs(target - edge) <= abs(neighbour - edge) * (1 + 1e-9)

    start = wanted.start if wanted.start < span.start and reached(wanted.start, float(f[0]), float(f[1])) else span.start
    stop = wanted.stop if wanted.stop > span.stop and reached(wanted.stop, float(f[-1]), float(f[-2])) else span.stop
    return FrequencyRange(start, stop) if stop > start else span


def probe_tables(library: Library, record: TestRecord) -> ProbeTables:
    """The rows of the tables of the certificate of a probe (``ReportError`` without its measurement)."""
    if not record.is_probe:
        raise ReportError("Las tablas de la sonda son de los ensayos de una sonda de corriente en su JIG")
    template = _template_of(record, library)
    settings = template.report if template is not None else ReportSettings()
    k = float(record.uncertainty.get("k", template.uncertainty.coverage_factor if template else 2.0))
    results = probe_results(record)
    f = results.frequencies
    measured = _range(record, f)
    span = measured
    if results.spec is not None and results.spec.nominal_range is not None:
        low, high = max(measured.start, results.spec.nominal_range.start), min(measured.stop, results.spec.nominal_range.stop)
        span = FrequencyRange(low, high) if high > low else measured
    logarithmic = record.sweep.get("modo", record.sweep.get("tipo")) == "logaritmico"
    requirements = nominal_range(template, span, results.spec.nominal_range if results.spec is not None else None)
    span = table_span(span, requirements, f, logarithmic)
    nominal = report_frequencies(settings.frequencies, span.start, span.stop, logarithmic)
    return ProbeTables(results, _rows(results, nominal), nominal, span, measured, logarithmic, settings, k, requirements)


def probe_uncertainty_parameters(results: ProbeResults, excluded) -> list[str]:
    """The directions where a point passes with its value but not with its value ± U (the comment of the uncertainty)."""
    spec = results.spec
    if spec is None or not spec.evaluable:
        return []
    f = results.frequencies
    limits = spec.limits(f)
    inside = spec.inside(f)
    found = []
    for key, sense, _parameter in results.directions:
        trace = results.traces[f"perdida_{key}"]
        values, u = trace.values, trace.uncertainty
        limited = np.asarray((excluded or {}).get(f"perdida_{key}", np.zeros(len(f), dtype=bool)), dtype=bool)
        with np.errstate(invalid="ignore"):
            margin = np.minimum(values - limits["il_low"], limits["il_high"] - values)
            doubtful = inside & ~limited & np.isfinite(margin) & np.isfinite(u) & (margin >= 0) & (margin - u < 0)
        if doubtful.any():
            found.append(f"pérdida de inserción {sense}")
    return found


def probe_template_file(library: Library, settings: ReportSettings) -> Path:
    path = library.root / (settings.template or PROBE_REPORT_TEMPLATE)
    return path if path.is_file() else library.root / PROBE_REPORT_TEMPLATE


def declared_ratio(spec: ProbeSpecification | None) -> dict[str, Any]:
    """The criteria of the certificate as the reports of the laboratory write them (0.22): «El fabricante declara una
    relación V/I de:» and its formula as an equation of Word (or its value, in the sentence), «, que se asocia con una
    pérdida de inserción de:» and IL (dB) = 20·log10((V/I)/(k·50)) as an equation, and the tolerance."""
    if spec is None or not spec.has_nominal:
        return {"declaracion": "", "v_i_formula": False, "ecuacion_v_i": "", "ecuacion_il": "", "tolerancia_criterio": ""}
    load, tolerance = f"sobre {spec.load}", spec.tolerance_pct_text()
    if spec.is_formula:
        declaration = f"{load}{f' ({tolerance})' if tolerance else ''} de:"
    else:
        declaration = f"de {spec.nominal:g} V/A{f' {tolerance}' if tolerance else ''} {load}, que se asocia con una pérdida de inserción de:"
    try:
        v_i = office_math(spec.v_i_latex() or "") if spec.is_formula else ""
        il = office_math(spec.il_latex())
    except LatexError:  # a formula that compiled once always compiles: only as a guard
        v_i, il = spec.formula_plain(), spec.formula_text()
    tolerance_text = (
        f"Tolerancia de ± {spec.tolerance_db:g} dB con respecto a la pérdida de inserción nominal declarada por el fabricante."
        if spec.tolerance_db is not None
        else ""
    )
    return {"declaracion": declaration, "v_i_formula": spec.is_formula, "ecuacion_v_i": v_i, "ecuacion_il": il, "tolerancia_criterio": tolerance_text}


def prepare_probe_certificate(
    library: Library,
    record: TestRecord,
    reference: str | None = None,
    report_date: date | None = None,
) -> Certificate:
    """The data of the certificate of the current probe of ``record``, with what is missing in ``warnings``."""
    tables = probe_tables(library, record)
    results, span, logarithmic = tables.results, tables.span, tables.logarithmic
    spec = results.spec
    warnings: list[str] = []
    context = common_context(library, record, tables.settings, tables.k, reference, report_date, warnings)
    if not results.has_uncertainty:
        warnings.append("El ensayo no tiene incertidumbre calculada")
    if spec is None or not spec.evaluable:
        warnings.append("La sonda no tiene especificación o tolerancia de aceptación: sin límites")
    chosen = figure_specs(results)
    numbers = {figure.key: index for index, figure in enumerate(chosen, start=1)}
    comments = [context["comentario_limitaciones"]] if context["comentario_limitaciones"] else []
    if spec is not None and results.has_uncertainty:
        excluded = excluded_points(results.frequencies, limitations_of(record.limitations), PROBE_PARAMETERS)
        uncertain = uncertainty_comment(probe_uncertainty_parameters(results, excluded))
        if uncertain:
            comments.append(uncertain)
    check = (record.results or {}).get("jig") or {}
    if check.get("correcto") is False:
        details = "; ".join(line for item in check.get("comprobaciones", []) for line in item.get("detalle", []) if "FALLA" in line)
        comments.append(JIG_COMMENT.format(jig=check.get("equipo", "—"), details=details or "fuera de sus límites"))
    if any(NOT_AVAILABLE in row.values() for rows in tables.rows.values() for row in rows):
        comments.append(NOT_AVAILABLE_RANGES_NOTE)
    senses = " y ".join(f"{sense}." for _key, sense, _p in results.directions)
    factor = spec.factor_name.replace("Factor ", "") if spec is not None else "V/I"
    maker, model = record.dut.get("fabricante") or "", record.dut.get("modelo") or record.dut_id or ""
    model = model if not maker or model.startswith(maker) else f"{maker} {model}"
    criteria = spec.criteria_lines(span) if spec is not None else []
    requirements = tables.nominal_span or span
    context.update(declared_ratio(spec))
    context.update(
        {
            "rango": {"inicio": _freq(requirements.start), "fin": _freq(requirements.stop)},
            "rango_medido": {"inicio": _freq(tables.measured.start), "fin": _freq(tables.measured.stop)},
            "requisitos": (
                f"Medida de la pérdida de inserción en {senses} y del factor {factor}, en lineal y en dB, en el rango de frecuencias "
                f"de {_freq(requirements.start)} a {_freq(requirements.stop)}."
            ),
            "magnitudes": f"la pérdida de inserción y el factor {factor} en {senses}.",
            "factor": {
                "nombre": spec.factor_name if spec is not None else "Factor V/I",
                "unidad": spec.factor_unit if spec is not None else "V/A",
                "unidad_db": spec.factor_db_unit if spec is not None else "dB(V/A)",
                "k": f"{spec.k:g}" if spec is not None else "2",
            },
            "criterios_titulo": CONFORMITY.format(model=model) if criteria else "La sonda no tiene especificación: los resultados se dan sin límites.",
            "criterios": [{"nombre": name, "lineas": lines} for name, lines in criteria if lines],
            "comentarios": comments,
            "figuras": [{"clave": figure.key, "numero": str(numbers[figure.key]), "titulo": figure.title, "imagen": ""} for figure in chosen],
            "fwd": tables.rows["fwd"],
            "rev": tables.rows["rev"],
            "sentido_rev": bool(tables.rows["rev"]),
        }
    )
    return Certificate(
        context,
        context["referencia_certificado"],
        probe_template_file(library, tables.settings),
        results,
        warnings,
        logarithmic,
        figure_titles={figure.key: figure.title for figure in chosen},
        draw=lambda folder: draw_probe_figures(results, folder, chosen, logarithmic),
    )
