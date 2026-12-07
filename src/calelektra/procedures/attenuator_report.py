"""Calibration certificate of an attenuator (.docx), as that of a cable (``docs/21``).

The template (``informes/certificado_atenuador.docx`` of the library, or
``informe.plantilla`` of the test template) has the pages of the certificate of
a cable with the criteria and the figures of a coupler: its variables are in
``docs/21_atenuadores.md``; those of every certificate (cover, dates,
equipment, ambient conditions, changes, limitations of use, verdict) come from
``report.common_context``.

What is particular to an attenuator:

* the requirements: the attenuation and the VSWR in Fwd and Rev and the group
  delay, in the range of use (that of the specification inside the measured
  range);
* the acceptance criteria by bands, as those of a coupler
  (``AttenuatorSpecification.criteria_lines``: those declared by the
  manufacturer; the own tolerances of the equipment and the additional ones of
  the template are said in comments);
* the group delay is not specified by the manufacturers: it is given as a
  characterization, without a limit (its column, its figure and a comment);
* the tables Fwd and Rev of a cable (``cable_results.py``), with the
  attenuation in positive dB and its window, a row per report frequency
  (``informe.frecuencias``, 21 by default) with the values of the nearest
  measured point (VSWR and group delay smoothed over 1 % of the points);
* the flatness of each band of the specification, Fwd and Rev, when the
  manufacturer declares it;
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
from calelektra.procedures.attenuator import AttenuatorSpecification, attenuator_traces, flatness_rows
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
    if spec is not None and spec.empty:
        spec = None
    traces = attenuator_traces(frequencies, s, uncertainty)
    directions = CableResults.compute(frequencies, s, uncertainty, None, k, attenuator=spec)
    return AttenuatorResults(frequencies, traces, directions, spec, bool(uncertainty))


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
    f, limits = results.frequencies, results.limits()
    rows: dict[str, list[dict[str, str]]] = {"fwd": [], "rev": []}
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
    return rows


def flatness_table(results: AttenuatorResults, excluded: dict[str, np.ndarray] | None = None) -> list[dict[str, str]]:
    """A row per band of the declared flatness: the flatness Fwd and Rev with their uncertainty, the limit and the result."""
    if results.spec is None or not results.spec.flatness_bands():
        return []
    by_direction = {
        key: flatness_rows(results.frequencies, results.traces[key], results.spec, (excluded or {}).get(key))
        for key in ("atenuacion_fwd", "atenuacion_rev")
    }
    table = []
    for fwd, rev in zip(by_direction["atenuacion_fwd"], by_direction["atenuacion_rev"]):
        states = {fwd["resultado"], rev["resultado"]}
        table.append(
            {
                "banda": f"{_freq(fwd['desde'])} – {_freq(fwd['hasta'])}",
                "fwd": fixed(fwd["planitud"], "dB"),
                "u_fwd": _uncertainty(fwd["planitud"], fwd["u"], "dB"),
                "rev": fixed(rev["planitud"], "dB"),
                "u_rev": _uncertainty(rev["planitud"], rev["u"], "dB"),
                "limite": fixed(fwd["limite"], "dB"),
                "resultado": "FALLA" if "FALLA" in states else ("PASA" if "PASA" in states else "NO EVALUADO"),
            }
        )
    return table


def _freq(value: float) -> str:
    return "DC" if value <= 0 else format_frequency(value, decimal=".")


def quantities_text(results: AttenuatorResults) -> str:
    return "la atenuación y el VSWR en Fwd. y Rev. y la caracterización del desfase de grupo"


# ── charts ──────────────────────────────────────────────────────────────────
def figure_list(results: AttenuatorResults, logarithmic: bool) -> list[FigureSpec]:
    """The figures of the certificate (the group delay, not in a logarithmic sweep)."""
    return [spec for spec in FIGURES if spec.key in results.traces and not (spec.key == "retardo" and logarithmic)]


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
    rows: dict[str, list[dict[str, str]]]  # «fwd» and «rev»
    flatness: list[dict[str, str]]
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
    excluded = excluded_points(f, limitations_of(record.limitations), ATTENUATOR_PARAMETERS)
    return AttenuatorTables(results, _rows(results, nominal), flatness_table(results, excluded), nominal, span, measured, logarithmic, settings, k)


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
    chosen = figure_list(results, logarithmic)
    numbers = {spec.key: index for index, spec in enumerate(chosen, start=1)}
    comments = tolerance_comments(results.spec, criteria) if results.spec is not None else []
    if context["comentario_limitaciones"]:
        comments.append(context["comentario_limitaciones"])
    if results.spec is not None and results.has_uncertainty:
        excluded = excluded_points(results.frequencies, limitations_of(record.limitations), ATTENUATOR_PARAMETERS)
        uncertain = uncertainty_comment(attenuator_uncertainty_parameters(results.frequencies, results.traces, results.spec, excluded))
        if uncertain:
            comments.append(uncertain)
    delay = DELAY_COMMENT
    if "retardo" in numbers:
        delay = delay.replace("del atenuador:", f"del atenuador (Figura {numbers['retardo']}):")
    comments.append(delay)
    if any(NOT_AVAILABLE in row.values() for rows in tables.rows.values() for row in rows):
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
            "planitud": tables.flatness,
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
