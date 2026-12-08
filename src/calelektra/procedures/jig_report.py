"""Calibration certificate of a JIG of calibration of current probes (.docx), as that of the laboratory (``docs/22``).

The template (``informes/certificado_jig.docx`` of the library, or
``informe.plantilla`` of the test template) has the pages of the other
certificates. What is particular to a JIG:

* the requirements: the VSWR Fwd and Rev (and the insertion loss of its thru,
  when its manufacturer declares it) in its range of use;
* the acceptance criteria: «with respect to the maximum VSWR declared by the
  manufacturer in the range of use», by bands (``JigSpecification.criteria_lines``);
* the tables Fwd and Rev: the VSWR of the port (smoothed over 1 % of the points,
  as the cables) with its uncertainty and its limit, and the insertion loss with
  its uncertainty and its limit (``—`` where none is declared), a row per report
  frequency;
* the figures, numbered: VSWR of ports 1 and 2 and, when declared, the
  insertion loss Fwd and Rev.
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
from calelektra.procedures.cable_results import report_frequencies
from calelektra.procedures.conformity import uncertainty_comment
from calelektra.procedures.coupler import CouplerTrace
from calelektra.procedures.coupler_report import NOT_AVAILABLE, FigureSpec, _uncertainty
from calelektra.procedures.figures import coupler_figure, save_figure
from calelektra.procedures.jig import CRITERIA, JigSpecification, jig_traces
from calelektra.procedures.limitations import JIG_PARAMETERS, excluded_points, limitations_of
from calelektra.procedures.model import JIG_REPORT_TEMPLATE, ReportSettings
from calelektra.procedures.probe_report import NOT_AVAILABLE_RANGES_NOTE, nominal_range, table_span
from calelektra.procedures.record import TestRecord
from calelektra.procedures.report import NONE, Certificate, ReportError, _measurement, _range, _template_of, common_context

CRITERIA_TITLE = "Respecto al VSWR máximo declarado por el fabricante en el rango de frecuencias de uso:"
FIGURES = (
    FigureSpec("vswr_fwd", "Resultado de la calibración de VSWR Fwd.", "S11 (Reflection)", "VSWR Port 1", 0.1, ("vswr",)),
    FigureSpec("vswr_rev", "Resultado de la calibración de VSWR Rev.", "S22 (Reflection)", "VSWR Port 2", 0.1, ("vswr",)),
    FigureSpec("perdida_fwd", "Resultado de la calibración de la pérdida de inserción Fwd.", "S21 (Insertion Loss)", "Pérdida de inserción Fwd (dB)", 0.5, ("il",)),
    FigureSpec("perdida_rev", "Resultado de la calibración de la pérdida de inserción Rev.", "S12 (Insertion Loss)", "Pérdida de inserción Rev (dB)", 0.5, ("il",)),
)


def _freq(value: float) -> str:
    return "DC" if value <= 0 else format_frequency(value, decimal=".")


@dataclass
class JigResults:
    frequencies: np.ndarray
    traces: dict[str, CouplerTrace]
    spec: JigSpecification | None
    has_uncertainty: bool = False

    @property
    def range_of_use(self) -> np.ndarray | None:
        if self.spec is None or self.spec.nominal_range is None:
            return None
        mask = self.spec.inside(self.frequencies)
        return mask if mask.any() else None

    @property
    def insertion_loss(self) -> bool:
        """The manufacturer declares the insertion loss of the thru: it is a requirement."""
        return self.spec is not None and self.spec.il_max is not None

    def limits(self) -> dict[str, np.ndarray]:
        if self.spec is None:
            nan = np.full(len(self.frequencies), np.nan)
            return {"vswr": nan, "il": nan}
        return self.spec.limits(self.frequencies)


def jig_results(record: TestRecord) -> JigResults:
    frequencies, s, uncertainty = _measurement(record)
    spec = JigSpecification.from_record(record.jig_specification)
    return JigResults(frequencies, jig_traces(frequencies, s, uncertainty), spec, bool(uncertainty))


def _rows(results: JigResults, nominal: list[float]) -> dict[str, list[dict[str, str]]]:
    f, limits = results.frequencies, results.limits()
    rows: dict[str, list[dict[str, str]]] = {"fwd": [], "rev": []}
    for name, (vswr_key, loss_key) in (("fwd", ("vswr_fwd", "perdida_fwd")), ("rev", ("vswr_rev", "perdida_rev"))):
        vswr, loss = results.traces[vswr_key], results.traces[loss_key]
        for target in nominal:
            i = int(np.argmin(np.abs(f - target)))
            shown = float(vswr.shown[i])
            value = float(loss.values[i])
            rows[name].append(
                {
                    "frecuencia": format_frequency(float(target), decimal="."),
                    "frecuencia_medida": format_frequency(float(f[i]), decimal="."),
                    "vswr": f"{shown:.4f}" if math.isfinite(shown) else NONE,
                    "u_vswr": _uncertainty(shown, float(vswr.uncertainty[i]), None),
                    "limite_vswr": f"{limits['vswr'][i]:.2f}" if math.isfinite(limits["vswr"][i]) else NONE,
                    "perdida": f"{round(value, 4) + 0.0:.4f}" if math.isfinite(value) else NONE,  # «0.0000», not «-0.0000»
                    "u_perdida": _uncertainty(value, float(loss.uncertainty[i]), None),
                    "limite_perdida": f"≤ {limits['il'][i]:.2f}" if math.isfinite(limits["il"][i]) else NONE,
                }
            )
    return rows


def jig_uncertainty_parameters(results: JigResults, excluded) -> list[str]:
    """The criteria of the JIG (their names) with points that pass only without the uncertainty."""
    spec = results.spec
    if spec is None:
        return []
    f = results.frequencies
    limits = spec.limits(f)
    inside = spec.inside(f)
    found = []
    for criterion in CRITERIA:
        limit = limits[criterion.limits[0]]
        for _label, key in criterion.traces:
            trace = results.traces[key]
            limited = np.asarray((excluded or {}).get(key, np.zeros(len(f), dtype=bool)), dtype=bool)
            with np.errstate(invalid="ignore"):
                margin = limit - trace.values
                doubtful = inside & ~limited & np.isfinite(margin) & np.isfinite(trace.uncertainty) & (margin >= 0) & (margin - trace.uncertainty < 0)
            if doubtful.any():
                found.append(criterion.name if criterion.key != "vswr" else "VSWR")
    return found


def draw_jig_figures(results: JigResults, folder: Path, chosen: list[FigureSpec], logarithmic: bool = False) -> dict[str, Path]:
    f = results.frequencies
    scale = "log" if logarithmic and f[0] > 0 else "linear"
    mask = results.range_of_use
    limits = results.limits()
    paths = {}
    for spec in chosen:
        trace = results.traces[spec.key]
        figure = coupler_figure(f, trace.shown, trace.uncertainty, spec.label, spec.ylabel, spec.margin, [limits[key] for key in spec.limits], mask, scale)
        paths[spec.key] = save_figure(figure, folder / f"figura_{spec.key}.png")
    return paths


@dataclass
class JigTables:
    results: JigResults
    rows: dict[str, list[dict[str, str]]]
    nominal: list[float]
    span: FrequencyRange
    measured: FrequencyRange
    logarithmic: bool
    settings: ReportSettings
    k: float
    nominal_span: FrequencyRange | None = None  # the range of the test template (the requirements)


def jig_tables(library: Library, record: TestRecord) -> JigTables:
    """The rows of the tables of the certificate of a JIG (``ReportError`` without its measurement)."""
    if not record.is_jig:
        raise ReportError("Las tablas del JIG son de los ensayos de 2 puertos de un JIG")
    template = _template_of(record, library)
    settings = template.report if template is not None else ReportSettings()
    k = float(record.uncertainty.get("k", template.uncertainty.coverage_factor if template else 2.0))
    results = jig_results(record)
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
    return JigTables(results, _rows(results, nominal), nominal, span, measured, logarithmic, settings, k, requirements)


def jig_template_file(library: Library, settings: ReportSettings) -> Path:
    path = library.root / (settings.template or JIG_REPORT_TEMPLATE)
    return path if path.is_file() else library.root / JIG_REPORT_TEMPLATE


def prepare_jig_certificate(
    library: Library,
    record: TestRecord,
    reference: str | None = None,
    report_date: date | None = None,
) -> Certificate:
    """The data of the certificate of the JIG of ``record``, with what is missing in ``warnings``."""
    tables = jig_tables(library, record)
    results, span, logarithmic = tables.results, tables.span, tables.logarithmic
    warnings: list[str] = []
    context = common_context(library, record, tables.settings, tables.k, reference, report_date, warnings)
    if not results.has_uncertainty:
        warnings.append("El ensayo no tiene incertidumbre calculada")
    if results.spec is None:
        warnings.append("El JIG no tiene especificación: sin límites")
    chosen = [spec for spec in FIGURES if spec.key.startswith("vswr") or results.insertion_loss]
    numbers = {spec.key: index for index, spec in enumerate(chosen, start=1)}
    comments = [context["comentario_limitaciones"]] if context["comentario_limitaciones"] else []
    if results.spec is not None and results.has_uncertainty:
        excluded = excluded_points(results.frequencies, limitations_of(record.limitations), JIG_PARAMETERS)
        uncertain = uncertainty_comment(jig_uncertainty_parameters(results, excluded))
        if uncertain:
            comments.append(uncertain)
    if any(NOT_AVAILABLE in row.values() for rows in tables.rows.values() for row in rows):
        comments.append(NOT_AVAILABLE_RANGES_NOTE)
    requirements = tables.nominal_span or span
    criteria = results.spec.declared_specification().criteria_lines(requirements) if results.spec is not None else []
    quantities = "VSWR Fwd. y Rev." + (" y de la pérdida de inserción del thru" if results.insertion_loss else "")
    context.update(
        {
            "rango": {"inicio": _freq(requirements.start), "fin": _freq(requirements.stop)},
            "rango_medido": {"inicio": _freq(tables.measured.start), "fin": _freq(tables.measured.stop)},
            "requisitos": f"Medida de {quantities} en el rango de frecuencias de uso de {_freq(requirements.start)} a {_freq(requirements.stop)}.",
            "magnitudes": quantities,
            "criterios_titulo": CRITERIA_TITLE if criteria else "El fabricante no declara especificaciones: los resultados se dan sin límites.",
            "criterios": [{"nombre": name, "lineas": lines} for name, lines in criteria if lines],
            "comentarios": comments,
            "figuras": [{"clave": spec.key, "numero": str(numbers[spec.key]), "titulo": spec.title, "imagen": ""} for spec in chosen],
            "fwd": tables.rows["fwd"],
            "rev": tables.rows["rev"],
            "perdida_insercion": results.insertion_loss,
        }
    )
    return Certificate(
        context,
        context["referencia_certificado"],
        jig_template_file(library, tables.settings),
        results,
        warnings,
        logarithmic,
        figure_titles={spec.key: spec.title for spec in chosen},
        draw=lambda folder: draw_jig_figures(results, folder, chosen, logarithmic),
    )
