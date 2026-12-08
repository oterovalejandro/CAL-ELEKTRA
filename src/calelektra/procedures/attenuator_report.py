"""Calibration certificate of an attenuator (.docx), as that of a cable (``docs/21``).

The template (``informes/certificado_atenuador.docx`` of the library, or
``informe.plantilla`` of the test template) has the pages of the certificate of
a cable with the criteria and the figures of a coupler: its variables are in
``docs/21_atenuadores.md``; those of every certificate (cover, dates,
equipment, ambient conditions, changes, limitations of use, verdict) come from
``report.common_context``.

What is particular to an attenuator:

* the requirements: the attenuation and the VSWR in Fwd and Rev, in the range
  of use (that of the specification inside the measured range);
* the acceptance criteria by bands, as those of a coupler
  (``AttenuatorSpecification.criteria_lines``: those declared by the
  manufacturer; the own tolerances of the equipment and the additional ones of
  the template are said in comments);
* the tables Fwd and Rev of a cable (``cable_results.py``) without the group
  delay: the VSWR and the attenuation in positive dB with its window (the
  nominal ∓ the tolerances and the flatness), a row per report frequency
  (``informe.frecuencias``, 21 by default) with the values of the nearest
  measured point (the VSWR smoothed over 1 % of the points);
* the uncertainty of the attenuation with the effect of the temperature (the
  coefficient of the datasheet and the ambient conditions of the test) and its
  comment;
* the group delay, which the manufacturers do not specify, only when the test
  template asks for its characterization (``criterios_atenuador.
  caracterizacion_retardo``): its table, its figure and a comment, without a
  limit;
* the figures, numbered: VSWR of ports 1 and 2, attenuation Fwd and Rev (with
  their phase) and the group delay (not in a logarithmic sweep), in the format
  of the charts of the laboratory (``figures.coupler_figure``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np

from calelektra.catalog.library import Library
from calelektra.core.frequency import FrequencyRange
from calelektra.core.units import format_frequency
from calelektra.procedures.attenuator import AttenuatorSpecification, attenuator_traces, delay_characterized
from calelektra.procedures.cable_results import CableResults, report_frequencies
from calelektra.procedures.conformity import attenuator_uncertainty_parameters, tolerance_comments, uncertainty_comment
from calelektra.procedures.coupler import CouplerTrace
from calelektra.procedures.coupler_report import NOT_AVAILABLE, NOT_AVAILABLE_NOTE, FigureSpec, _uncertainty
from calelektra.procedures.figures import coupler_figure, save_figure
from calelektra.procedures.limitations import ATTENUATOR_PARAMETERS, excluded_points, limitations_of
from calelektra.procedures.model import ATTENUATOR_REPORT_TEMPLATE, ReportSettings
from calelektra.procedures.record import TestRecord
from calelektra.procedures.report import (
    NONE,
    Certificate,
    ReportError,
    _measurement,
    _range,
    _template_of,
    common_context,
    fixed,
)

CRITERIA_TITLE = "Límites de acuerdo con las especificaciones declaradas por el fabricante:"
DELAY_COMMENT = (
    "El fabricante no especifica el desfase de grupo del atenuador: se da como caracterización, sin criterio de aceptación."
)
TEMPERATURE_COMMENT = (
    "La incertidumbre de la atenuación incluye el efecto de la temperatura ambiente: coeficiente de {coefficient} dB/dB/°C "
    "declarado por el fabricante, con una diferencia máxima de {delta} °C respecto a los {reference} °C de sus "
    "especificaciones (± {u} dB, k = {k})."
)
FIGURES = (
    FigureSpec("vswr_fwd", "Resultado de la calibración del parámetro VSWR asociado a RL Fwd (puerto 1).", "S11 (Reflection)", "VSWR Port 1", 0.1, ("vswr",)),
    FigureSpec("vswr_rev", "Resultado de la calibración del parámetro VSWR asociado a RL Rev (puerto 2).", "S22 (Reflection)", "VSWR Port 2", 0.1, ("vswr",)),
    FigureSpec("atenuacion_fwd", "Resultado de la calibración de la atenuación Fwd.", "S21 (Attenuation)", "Atenuación Fwd (dB)", 0.5, ("att_low", "att_high"), True),
    FigureSpec("atenuacion_rev", "Resultado de la calibración de la atenuación Rev.", "S12 (Attenuation)", "Atenuación Rev (dB)", 0.5, ("att_low", "att_high"), True),
    FigureSpec("retardo", "Resultado de la caracterización del desfase de grupo (sin criterio de aceptación).", "S21 (Transmision)", "S21 (ns)", 0.5),
)
FIGURE_FILES = {spec.key: f"figura_{spec.key}.png" for spec in FIGURES}


@dataclass
class AttenuatorResults:
    """The quantities of an attenuator test, by direction (``CableResults``) and as traces, with its specification."""

    frequencies: np.ndarray
    traces: dict[str, CouplerTrace]
    directions: CableResults
    spec: AttenuatorSpecification | None
    has_uncertainty: bool = False
    temperature_u: float | None = None  # expanded uncertainty of the attenuation for the temperature (dB)

    @property
    def range_of_use(self) -> np.ndarray | None:
        if self.spec is None or self.spec.nominal_range is None:
            return None
        mask = self.spec.inside(self.frequencies)
        return mask if mask.any() else None

    def limits(self) -> dict[str, np.ndarray]:
        if self.spec is None:
            nan = np.full(len(self.frequencies), np.nan)
            return {key: nan for key in ("att_low", "att_high", "vswr")}
        return self.spec.limits(self.frequencies)


def attenuator_results(record: TestRecord, k: float = 2.0) -> AttenuatorResults:
    """The measurement of an attenuator test, read back from its files (``ReportError`` without them)."""
    frequencies, s, uncertainty = _measurement(record)
    spec = AttenuatorSpecification.from_record(record.attenuator_specification)
    temperature_u = spec.temperature_uncertainty(record.conditions, k) if spec is not None and uncertainty else None
    if spec is not None and spec.empty:
        spec = None
    traces = attenuator_traces(frequencies, s, uncertainty, temperature_u)
    directions = CableResults.compute(frequencies, s, uncertainty, None, k, attenuator=spec, temperature_u=temperature_u)
    return AttenuatorResults(frequencies, traces, directions, spec, bool(uncertainty), temperature_u)


# ── formats ─────────────────────────────────────────────────────────────────
def _window(low: float, high: float) -> str:
    """«19.50 – 20.80»: the attenuation between its two limits (dB, in the header); one of them alone, «≥ 19.50»."""
    if math.isfinite(low) and math.isfinite(high):
        return f"{low:.2f} – {high:.2f}"
    if math.isfinite(low):
        return f"≥ {low:.2f}"
    if math.isfinite(high):
        return f"≤ {high:.2f}"
    return NONE


def _rows(results: AttenuatorResults, nominal: list[float]) -> dict[str, list[dict[str, str]]]:
    """The rows of the tables Fwd and Rev (VSWR and attenuation) and of the characterization of the group delay."""
    f, limits = results.frequencies, results.limits()
    rows: dict[str, list[dict[str, str]]] = {"fwd": [], "rev": [], "retardo": []}
    for name, (vswr_key, attenuation_key) in (("fwd", ("vswr_fwd", "atenuacion_fwd")), ("rev", ("vswr_rev", "atenuacion_rev"))):
        direction = results.directions.directions["Fwd" if name == "fwd" else "Rev"]
        passes = direction.passes()
        vswr, attenuation = results.traces[vswr_key], results.traces[attenuation_key]
        for target in nominal:
            i = int(np.argmin(np.abs(f - target)))
            shown_vswr = float(vswr.shown[i])
            value = float(attenuation.values[i])
            delay_value = float(direction.group_delay_ns[i])  # that of the direction (S21 or S12), smoothed over 1 %
            rows[name].append(
                {
                    "frecuencia": format_frequency(float(target), decimal="."),
                    "frecuencia_medida": format_frequency(float(f[i]), decimal="."),
                    "vswr": f"{shown_vswr:.4f}" if math.isfinite(shown_vswr) else NONE,
                    "u_vswr": _uncertainty(shown_vswr, float(vswr.uncertainty[i]), None),
                    "limite_vswr": f"{limits['vswr'][i]:.2f}" if math.isfinite(limits["vswr"][i]) else NONE,
                    "atenuacion": fixed(value, "dB"),
                    "u_atenuacion": _uncertainty(value, float(attenuation.uncertainty[i]), "dB"),
                    "limite_atenuacion": _window(float(limits["att_low"][i]), float(limits["att_high"][i])),
                    "retardo": fixed(delay_value, "ns"),
                    "u_retardo": _uncertainty(delay_value, float(direction.group_delay_u_ns[i]), "ns"),
                    "pasa": "PASA" if bool(passes[i]) else "FALLA",
                }
            )
    for fwd, rev in zip(rows["fwd"], rows["rev"]):  # the characterization of the group delay: its own table
        rows["retardo"].append(
            {"frecuencia": fwd["frecuencia"], "frecuencia_medida": fwd["frecuencia_medida"], "fwd": fwd["retardo"], "u_fwd": fwd["u_retardo"], "rev": rev["retardo"], "u_rev": rev["u_retardo"]}
        )
    return rows


def _freq(value: float) -> str:
    return "DC" if value <= 0 else format_frequency(value, decimal=".")


def quantities_text(results: AttenuatorResults) -> str:
    """The requirements: the group delay, an optional characterization, is not one of them."""
    return "la atenuación y el VSWR en Fwd. y Rev."


def temperature_comment(results: AttenuatorResults, conditions, k: float) -> str | None:
    """The effect of the temperature on the uncertainty of the attenuation, as the certificate says it."""
    spec = results.spec
    if spec is None or results.temperature_u is None:
        return None
    deviation = spec.temperature_deviation(conditions)
    return TEMPERATURE_COMMENT.format(
        coefficient=f"{spec.temperature_coefficient:g}", delta=f"{deviation:.1f}", reference=f"{spec.reference_temperature:g}",
        u=f"{results.temperature_u:.3f}", k=f"{k:g}",
    )


# ── charts ──────────────────────────────────────────────────────────────────
def figure_list(results: AttenuatorResults, logarithmic: bool, delay: bool = False) -> list[FigureSpec]:
    """The figures of the certificate; the group delay only characterized, and not in a logarithmic sweep."""
    return [spec for spec in FIGURES if spec.key in results.traces and not (spec.key == "retardo" and (logarithmic or not delay))]


def draw_attenuator_figures(results: AttenuatorResults, folder: Path, chosen: list[FigureSpec], logarithmic: bool = False) -> dict[str, Path]:
    """The charts of the certificate as PNG files in ``folder`` (``FiguresUnavailable`` without matplotlib)."""
    f = results.frequencies
    scale = "log" if logarithmic and f[0] > 0 else "linear"
    mask = results.range_of_use
    limits = results.limits()
    paths = {}
    for spec in chosen:
        trace = results.traces[spec.key]
        phase = (trace.phase, trace.phase_uncertainty) if spec.phase and trace.phase is not None else None
        values = trace.shown
        if spec.key == "retardo":  # that of S21, smoothed over 1 % of the points (as the tables)
            values = results.directions.directions["Fwd"].group_delay_ns
        figure = coupler_figure(f, values, trace.uncertainty, spec.label, spec.ylabel, spec.margin, [limits[key] for key in spec.limits], mask, scale, phase)
        paths[spec.key] = save_figure(figure, folder / FIGURE_FILES[spec.key])
    return paths


# ── the certificate ─────────────────────────────────────────────────────────
@dataclass
class AttenuatorTables:
    """The tables of the certificate of an attenuator test, with what they come from."""

    results: AttenuatorResults
    rows: dict[str, list[dict[str, str]]]  # «fwd», «rev» and «retardo»
    delay: bool  # the template asks for the characterization of the group delay
    nominal: list[float]  # frequencies of the rows
    span: FrequencyRange  # range of use: the requirements, the rows
    measured: FrequencyRange
    logarithmic: bool
    settings: ReportSettings
    k: float


def attenuator_tables(library: Library, record: TestRecord) -> AttenuatorTables:
    """The rows of the tables of the certificate of an attenuator test (``ReportError`` without its measurement)."""
    if not record.is_attenuator:
        raise ReportError("Las tablas del atenuador son de los ensayos de 2 puertos de un atenuador")
    template = _template_of(record, library)
    settings = template.report if template is not None else ReportSettings()
    k = float(record.uncertainty.get("k", template.uncertainty.coverage_factor if template else 2.0))
    results = attenuator_results(record, k)
    f = results.frequencies
    measured = _range(record, f)
    span = measured
    if results.spec is not None and results.spec.nominal_range is not None:
        low, high = max(measured.start, results.spec.nominal_range.start), min(measured.stop, results.spec.nominal_range.stop)
        span = FrequencyRange(low, high) if high > low else measured
    logarithmic = record.sweep.get("modo", record.sweep.get("tipo")) == "logaritmico"
    nominal = report_frequencies(settings.frequencies, span.start, span.stop, logarithmic)
    delay = delay_characterized(template.attenuator_criteria) if template is not None else False
    return AttenuatorTables(results, _rows(results, nominal), delay, nominal, span, measured, logarithmic, settings, k)


def attenuator_template_file(library: Library, settings: ReportSettings) -> Path:
    """The Word template: that of the test template, or ``informes/certificado_atenuador.docx`` of the library."""
    path = library.root / (settings.template or ATTENUATOR_REPORT_TEMPLATE)
    return path if path.is_file() else library.root / ATTENUATOR_REPORT_TEMPLATE


def prepare_attenuator_certificate(
    library: Library,
    record: TestRecord,
    reference: str | None = None,
    report_date: date | None = None,
) -> Certificate:
    """The data of the certificate of the attenuator of ``record``, with what is missing in ``warnings``."""
    tables = attenuator_tables(library, record)
    results, criteria, logarithmic = tables.results, tables.span, tables.logarithmic
    warnings: list[str] = []
    context = common_context(library, record, tables.settings, tables.k, reference, report_date, warnings)
    if not results.has_uncertainty:
        warnings.append("El ensayo no tiene incertidumbre calculada")
    if results.spec is None:
        warnings.append("El atenuador no tiene especificación: sin límites")
    elif results.spec.temperature_coefficient is None:
        warnings.append("El modelo no declara el coeficiente de temperatura: la incertidumbre de la atenuación no incluye su efecto")
    outside = results.spec.outside_operating(record.conditions) if results.spec is not None else []
    if outside:
        low, high = results.spec.operating_temperature  # type: ignore[union-attr, misc]
        warnings.append(
            f"La temperatura del ensayo ({', '.join(f'{t:g} °C' for t in outside)}) está fuera del rango de funcionamiento del "
            f"atenuador ({low:g} a {high:g} °C)"
        )
    chosen = figure_list(results, logarithmic, tables.delay)
    numbers = {spec.key: index for index, spec in enumerate(chosen, start=1)}
    comments = tolerance_comments(results.spec, criteria) if results.spec is not None else []
    if context["comentario_limitaciones"]:
        comments.append(context["comentario_limitaciones"])
    if results.spec is not None and results.has_uncertainty:
        excluded = excluded_points(results.frequencies, limitations_of(record.limitations), ATTENUATOR_PARAMETERS)
        uncertain = uncertainty_comment(attenuator_uncertainty_parameters(results.frequencies, results.traces, results.spec, excluded))
        if uncertain:
            comments.append(uncertain)
    temperature = temperature_comment(results, record.conditions, tables.k)
    if temperature:
        comments.append(temperature)
    if tables.delay:
        delay = DELAY_COMMENT
        if "retardo" in numbers:
            delay = delay.replace("del atenuador:", f"del atenuador (Figura {numbers['retardo']}):")
        comments.append(delay)
    if any(NOT_AVAILABLE in row.values() for key, rows in tables.rows.items() if key != "retardo" or tables.delay for row in rows):
        comments.append(NOT_AVAILABLE_NOTE)
    criteria_lines = results.spec.declared_specification().criteria_lines(criteria) if results.spec is not None else []
    nominal = results.spec.nominal if results.spec is not None else None
    context.update(
        {
            "rango": {"inicio": _freq(criteria.start), "fin": _freq(criteria.stop)},
            "rango_medido": {"inicio": _freq(tables.measured.start), "fin": _freq(tables.measured.stop)},
            "magnitudes": quantities_text(results),
            "atenuacion_nominal": f"{nominal:g} dB" if nominal is not None else NONE,
            "criterios_titulo": CRITERIA_TITLE if criteria_lines else "El fabricante no declara especificaciones: los resultados se dan sin límites.",
            "criterios": [{"nombre": name, "lineas": lines} for name, lines in criteria_lines if lines],
            "comentarios": comments,
            "figuras": [{"clave": spec.key, "numero": str(numbers[spec.key]), "titulo": spec.title, "imagen": ""} for spec in chosen],
            "fwd": tables.rows["fwd"],
            "rev": tables.rows["rev"],
            "caracterizacion_retardo": tables.delay,
            "retardo": tables.rows["retardo"] if tables.delay else [],
        }
    )
    return Certificate(
        context,
        context["referencia_certificado"],
        attenuator_template_file(library, tables.settings),
        results,
        warnings,
        logarithmic,
        figure_titles={spec.key: spec.title for spec in chosen},
        draw=lambda folder: draw_attenuator_figures(results, folder, chosen, logarithmic),
    )
