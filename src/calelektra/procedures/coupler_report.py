"""Calibration certificate of a directional coupler (.docx), as those of the laboratory.

The template (``informes/certificado_acoplador.docx`` of the library, or
``informe.plantilla`` of the test template) is made from the certificate
LE0487.043 of the laboratory: the same pages, with Jinja tags (docxtpl). Its
variables are in ``docs/20_acopladores_y_limitaciones.md``; those of every
certificate (cover, dates, equipment, ambient conditions, changes, limitations
of use, verdict) come from ``report.common_context``.

What is particular to a coupler:

* the requirements: the quantities measured, in the range of use (that of the
  specification inside the measured range);
* the acceptance criteria as the certificates write them
  (``CouplerSpecification.criteria_lines``);
* the comments: the minimum directivity (isolation − coupling Rev) against the
  minimum declared and the meaning of «N/A» (no uncertainty: a level outside
  the range of the uncertainty file of the VNA);
* the figures, numbered: VSWR of In and Out, of the coupled ports when the
  manufacturer declares it, insertion loss Fwd, coupling Fwd and Rev,
  isolation, directivity (isolation − coupling Rev: it is not measured) and the
  group delay of the main line (not in a logarithmic sweep: at low frequencies
  it means nothing), in the format of the charts of the laboratory
  (``figures.coupler_figure``);
* the tables of the main line (VSWR In / Out, insertion loss Fwd, group delay)
  and of the secondary lines (coupling Fwd / Rev, directivity instead of the
  isolation), a row per report
  frequency (``informe.frecuencias``, 21 by default) with the values of the
  nearest measured point, the VSWR smoothed over 1 % of the points.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np

from calelektra.catalog.library import Library
from calelektra.core.frequency import FrequencyRange
from calelektra.core.touchstone import TouchstoneError, read_touchstone
from calelektra.core.units import format_frequency, parse_frequency
from calelektra.procedures.cable_results import report_frequencies
from calelektra.procedures.coupler import CouplerSpecification, CouplerTrace, coupler_summary, coupler_traces, current_pair_name
from calelektra.procedures.conformity import coupler_uncertainty_parameters, tolerance_comments, uncertainty_comment
from calelektra.procedures.figures import coupler_figure, save_figure
from calelektra.procedures.limitations import COUPLER_PARAMETERS, excluded_points, limitations_of
from calelektra.procedures.model import ReportSettings
from calelektra.procedures.record import TestRecord
from calelektra.procedures.report import (
    NONE,
    Certificate,
    ReportError,
    _range,
    _template_of,
    common_context,
    fixed,
    template_file,
)
from calelektra.procedures.results import read_uncertainty_csv

NOT_AVAILABLE = "N/A"
CRITERIA_TITLE = "Límites de atenuación de acuerdo con las especificaciones declaradas por el fabricante:"
NOT_AVAILABLE_NOTE = (
    "N/A: sin incertidumbre; el nivel medido está fuera del rango de niveles del fichero de incertidumbres del analizador."
)


@dataclass(frozen=True)
class FigureSpec:
    key: str  # the trace
    title: str  # the caption of the certificate
    label: str  # the legend, as the charts of the laboratory (the S-parameter is added)
    ylabel: str
    margin: float  # the least margin of the y axis
    limits: tuple[str, ...] = ()  # keys of ``CouplerSpecification.limits``
    phase: bool = False


FIGURES = (
    FigureSpec("vswr_in", "Resultado de la calibración del parámetro VSWR asociado a RL Fwd de la línea principal.", "VSWR Main line In (Fwd)", "VSWR", 0.1, ("vswr_main",)),
    FigureSpec("vswr_out", "Resultado de la calibración del parámetro VSWR asociado a RL Rev de la línea principal.", "VSWR Main line Out (Rev)", "VSWR", 0.1, ("vswr_main",)),
    FigureSpec(
        "vswr_cpl_fwd",
        "Resultado de la calibración del parámetro VSWR asociado a RL de la línea secundaria de acoplamiento de la onda transmitida.",
        "VSWR Coupled port Fwd",
        "VSWR",
        0.1,
        ("vswr_coupled",),
    ),
    FigureSpec(
        "vswr_cpl_rev",
        "Resultado de la calibración del parámetro VSWR asociado a RL de la línea secundaria de acoplamiento de la onda reflejada.",
        "VSWR Coupled port Rev",
        "VSWR",
        0.1,
        ("vswr_coupled",),
    ),
    FigureSpec("il_fwd", "Resultado de la calibración de la pérdida de inserción de la línea principal Fwd.", "Insertion Loss Main line Fwd", "IL Fwd (dB)", 1.5, ("il_low",), True),
    FigureSpec(
        "cpl_fwd",
        "Resultado de la calibración de la pérdida de inserción en la línea secundaria de acoplamiento de onda transmitida.",
        "Coupling Fwd",
        "Cpl Fwd (dB)",
        1.5,
        ("cpl_low", "cpl_high"),
        True,
    ),
    FigureSpec(
        "cpl_rev",
        "Resultado de la calibración de la pérdida de inserción en la línea secundaria de acoplamiento de onda reflejada.",
        "Coupling Rev",
        "Cpl Rev (dB)",
        1.5,
        ("cpl_low", "cpl_high"),
        True,
    ),
    FigureSpec(
        "iso",
        "Resultado de la calibración de la pérdida de inserción en la línea secundaria + aislamiento por directividad.",
        "Isolation Coupling + Directivity",
        "Isolation (dB)",
        5.0,
        ("iso_high",),
        True,
    ),
    FigureSpec(
        "dir",
        "Resultado de la directividad, obtenida como diferencia entre el aislamiento y el acoplamiento Rev.",
        "Directivity (Isolation − Coupling Rev)",
        "Directivity (dB)",
        5.0,
        ("dir_low",),
    ),
    FigureSpec("delay", "Resultado de la caracterización del desfase de grupo de la línea principal.", "Transmision", "S21 (ns)", 0.5),
)
FIGURE_FILES = {spec.key: f"figura_{spec.key}.png" for spec in FIGURES}


@dataclass
class CouplerResults:
    """The quantities of a coupler test (``coupler_traces``) and its specification, as the certificate shows them."""

    frequencies: np.ndarray
    traces: dict[str, CouplerTrace]
    spec: CouplerSpecification | None
    has_uncertainty: bool = False
    pairs: list[str] = field(default_factory=list)

    @property
    def range_of_use(self) -> np.ndarray | None:
        """Points inside the range of the specification (None without it): the x axis of the charts."""
        if self.spec is None or self.spec.nominal_range is None:
            return None
        mask = self.spec.inside(self.frequencies)
        return mask if mask.any() else None

    def limits(self) -> dict[str, np.ndarray]:
        if self.spec is None:
            nan = np.full(len(self.frequencies), np.nan)
            return {key: nan for key in ("cpl_low", "cpl_high", "il_low", "iso_high", "dir_low", "vswr_main", "vswr_coupled")}
        return self.spec.limits(self.frequencies)


def coupler_results(record: TestRecord) -> CouplerResults:
    """The measured pairs of a coupler test, read back from its files, with their uncertainty (``ReportError`` without them)."""
    folder = record.folder
    if folder is None:
        raise ReportError("El ensayo no tiene carpeta")
    data: dict[str, np.ndarray] = {}
    uncertainty: dict[str, dict[str, tuple[np.ndarray, np.ndarray]]] = {}
    frequencies: np.ndarray | None = None
    for measurement in record.measurements:
        name, file = str(measurement.get("nombre", "")), str(measurement.get("fichero", ""))
        if not file.lower().endswith(".s2p"):
            continue
        try:
            touchstone = read_touchstone(folder / file)
        except (TouchstoneError, OSError) as exc:
            raise ReportError(f"No se puede leer «{file}»: {exc}") from exc
        if frequencies is None:
            frequencies = touchstone.frequencies
        elif len(touchstone.frequencies) != len(frequencies) or not np.allclose(touchstone.frequencies, frequencies):
            raise ReportError(f"«{file}» no tiene las frecuencias de las otras medidas del acoplador")
        data[current_pair_name(name)] = touchstone.s
        for entry in record.uncertainty.get("medidas", []):
            if entry.get("fichero_resultado") == file and entry.get("fichero"):
                try:
                    uncertainty[current_pair_name(name)] = read_uncertainty_csv(folder / str(entry["fichero"]))
                except (OSError, ValueError):
                    pass
    if frequencies is None or not data:
        raise ReportError("El ensayo no tiene los ficheros .s2p de los pares del acoplador")
    spec = CouplerSpecification.from_record(record.nominal_values)
    if spec is not None and spec.empty:
        spec = None
    traces = coupler_traces(frequencies, data, uncertainty)
    return CouplerResults(frequencies, traces, spec, any(uncertainty.values()), list(data))


# ── formats ─────────────────────────────────────────────────────────────────
def _at(values: np.ndarray | None, index: int) -> float:
    return float(values[index]) if values is not None and len(values) > index else float("nan")


def _vswr(value: float) -> str:
    return f"{value:.4f}" if math.isfinite(value) else NONE


def _uncertainty(value: float, u: float, unit: str | None, digits: int = 4) -> str:
    """The uncertainty of a value: «N/A» when there is a value but not its uncertainty."""
    if not math.isfinite(value):
        return NONE
    if not math.isfinite(u):
        return NOT_AVAILABLE
    return fixed(u, unit, digits) if unit else f"{u:.{digits}f}"


def _window(low: float, high: float) -> str:
    """«-33.0, -37.5 dB»: the coupling between its two limits (the least coupling first), as the certificates."""
    values = [value for value in (high, low) if math.isfinite(value)]
    return ", ".join(f"{value:.1f}" for value in values) + " dB" if values else NONE


def _rows(results: CouplerResults, nominal: list[float]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    f, traces, limits = results.frequencies, results.traces, results.limits()

    def trace(key: str) -> CouplerTrace | None:
        return traces.get(key)

    def value(key: str, index: int) -> float:
        item = trace(key)
        return _at(item.shown, index) if item is not None else float("nan")

    def u(key: str, index: int) -> float:
        item = trace(key)
        return _at(item.uncertainty, index) if item is not None else float("nan")

    main, secondary = [], []
    for target in nominal:
        i = int(np.argmin(np.abs(f - target)))
        frequency = format_frequency(float(target), decimal=".")
        main.append(
            {
                "frecuencia": frequency,
                "frecuencia_medida": format_frequency(float(f[i]), decimal="."),
                "vswr_in": _vswr(value("vswr_in", i)),
                "u_vswr_in": _uncertainty(value("vswr_in", i), u("vswr_in", i), None),
                "vswr_out": _vswr(value("vswr_out", i)),
                "u_vswr_out": _uncertainty(value("vswr_out", i), u("vswr_out", i), None),
                "limite_vswr": f"{limits['vswr_main'][i]:.2f}" if math.isfinite(limits["vswr_main"][i]) else NONE,
                "perdida": fixed(value("il_fwd", i), "dB"),
                "u_perdida": _uncertainty(value("il_fwd", i), u("il_fwd", i), "dB"),
                "perdida_rev": fixed(value("il_rev", i), "dB"),
                "u_perdida_rev": _uncertainty(value("il_rev", i), u("il_rev", i), "dB"),
                "limite_perdida": fixed(float(limits["il_low"][i]), "dB"),
                "retardo": fixed(value("delay", i), "ns"),
                "u_retardo": _uncertainty(value("delay", i), u("delay", i), "ns"),
            }
        )
        secondary.append(
            {
                "frecuencia": frequency,
                "frecuencia_medida": format_frequency(float(f[i]), decimal="."),
                "cpl_fwd": fixed(value("cpl_fwd", i), "dB"),
                "u_cpl_fwd": _uncertainty(value("cpl_fwd", i), u("cpl_fwd", i), "dB"),
                "cpl_rev": fixed(value("cpl_rev", i), "dB"),
                "u_cpl_rev": _uncertainty(value("cpl_rev", i), u("cpl_rev", i), "dB"),
                "limite_acoplamiento": _window(float(limits["cpl_low"][i]), float(limits["cpl_high"][i])),
                "aislamiento": fixed(value("iso", i), "dB"),
                "u_aislamiento": _uncertainty(value("iso", i), u("iso", i), "dB"),
                "limite_aislamiento": fixed(float(limits["iso_high"][i]), "dB"),
                "directividad": fixed(value("dir", i), "dB"),
                "u_directividad": _uncertainty(value("dir", i), u("dir", i), "dB"),
                "limite_directividad": fixed(float(limits["dir_low"][i]), "dB"),
                "vswr_cpl_fwd": _vswr(value("vswr_cpl_fwd", i)),
                "u_vswr_cpl_fwd": _uncertainty(value("vswr_cpl_fwd", i), u("vswr_cpl_fwd", i), None),
                "vswr_cpl_rev": _vswr(value("vswr_cpl_rev", i)),
                "u_vswr_cpl_rev": _uncertainty(value("vswr_cpl_rev", i), u("vswr_cpl_rev", i), None),
                "limite_vswr_acoplados": f"{limits['vswr_coupled'][i]:.2f}" if math.isfinite(limits["vswr_coupled"][i]) else NONE,
            }
        )
    return main, secondary


# ── texts ───────────────────────────────────────────────────────────────────
def quantities_text(traces: dict[str, CouplerTrace]) -> str:
    """«la pérdida de inserción, acoplamiento, en Fwd. y Rev., aislamiento por directividad en Fwd. y VSWR de todos los puertos del equipo»."""
    parts = []
    if "il_fwd" in traces or "cpl_fwd" in traces:
        both = ("il_rev" in traces or "cpl_rev" in traces) and ("il_fwd" in traces or "cpl_fwd" in traces)
        parts.append("la pérdida de inserción, acoplamiento, en Fwd. y Rev." if both else "la pérdida de inserción y acoplamiento en Fwd.")
    if "iso" in traces:
        parts.append("aislamiento por directividad en Fwd.")
    ports = [name for key, name in (("vswr_in", "In"), ("vswr_out", "Out"), ("vswr_cpl_fwd", "Coupl. Fwd"), ("vswr_cpl_rev", "Coupl. Rev")) if key in traces]
    if len(ports) == 4:
        vswr = "VSWR de todos los puertos del equipo"
    elif ports:
        vswr = "VSWR de los puertos " + ", ".join(ports[:-1]) + (" y " if len(ports) > 1 else "") + ports[-1]
    else:
        vswr = ""
    text = ", ".join(parts)
    if vswr:
        text = f"{text} y {vswr}" if text else vswr
    return text or "los parámetros S de los pares de puertos"


def directivity_comment(results: CouplerResults, numbers: dict[str, int]) -> str | None:
    """The minimum directivity, as the certificates write it (LE2355.000), against the minimum declared there."""
    summary = coupler_summary(results.frequencies, results.traces, results.spec).get("directividad_minima")
    directivity = results.traces.get("dir")
    if summary is None or directivity is None:
        return None
    key = "cpl_rev" if "rev" in directivity.source.lower() else "cpl_fwd"  # the coupling at the port of the isolation
    coupling = "acoplamiento Rev." if key == "cpl_rev" else "acoplamiento Fwd."
    where = [
        f"el aislamiento (Figura {numbers['iso']})" if "iso" in numbers else "el aislamiento",
        f"el {coupling} (Figura {numbers[key]})" if key in numbers else f"el {coupling}",
    ]
    value, u = float(summary["valor_db"]), summary.get("U_db")
    figure = f" (Figura {numbers['dir']})" if "dir" in numbers else ""
    text = f"La directividad{figure}, obtenida como diferencia entre {where[0]} y {where[1]}, es como mínimo de {value:.1f} dB"
    if u is not None:
        text += f" ± {float(u):.1f} dB"
    text += f" a {summary['frecuencia']}"
    spec = results.spec
    if spec is not None and spec.directivity_min is not None:
        index = int(np.argmin(np.abs(results.frequencies - parse_frequency(summary["frecuencia"]))))
        declared = float(spec.limits(results.frequencies)["dir_low"][index])
        if math.isfinite(declared):
            side = "por encima del" if value >= declared else "por debajo del"
            text += f", {side} mínimo de {declared:g} dB declarado por el fabricante"
    return text + "."


# ── charts ──────────────────────────────────────────────────────────────────
def figure_list(results: CouplerResults, logarithmic: bool) -> list[FigureSpec]:
    """The figures of the certificate: those of the measured quantities (see the module)."""
    chosen = []
    for spec in FIGURES:
        if spec.key not in results.traces:
            continue
        if spec.key.startswith("vswr_cpl") and (results.spec is None or results.spec.vswr_coupled_max is None):
            continue
        if spec.key == "delay" and logarithmic:
            continue
        chosen.append(spec)
    return chosen


def _parameter(trace: CouplerTrace) -> str:
    return trace.source.split(" ")[0] if trace.source else ""


def draw_coupler_figures(results: CouplerResults, folder: Path, chosen: list[FigureSpec], logarithmic: bool = False) -> dict[str, Path]:
    """The charts of the certificate as PNG files in ``folder`` (``FiguresUnavailable`` without matplotlib)."""
    f = results.frequencies
    scale = "log" if logarithmic and f[0] > 0 else "linear"
    mask = results.range_of_use
    limits = results.limits()
    paths = {}
    for spec in chosen:
        trace = results.traces[spec.key]
        parameter = _parameter(trace)
        label = spec.label if spec.key.startswith("vswr") or spec.key == "dir" else f"{spec.label} ({parameter})" if parameter else spec.label
        if spec.key == "delay":
            label = f"{parameter} ({spec.label})" if parameter else spec.label
        phase = (trace.phase, trace.phase_uncertainty) if spec.phase and trace.phase is not None else None
        figure = coupler_figure(
            f,
            trace.shown,
            trace.uncertainty,
            label,
            spec.ylabel.replace("S21", parameter) if spec.key == "delay" and parameter else spec.ylabel,
            spec.margin,
            [limits[key] for key in spec.limits],
            mask,
            scale,
            phase,
        )
        paths[spec.key] = save_figure(figure, folder / FIGURE_FILES[spec.key])
    return paths


# ── the certificate ─────────────────────────────────────────────────────────
@dataclass
class CouplerTables:
    """The tables of the certificate of a coupler test, with what they come from."""

    results: CouplerResults
    main: list[dict[str, str]]
    secondary: list[dict[str, str]]
    nominal: list[float]  # frequencies of the rows
    span: FrequencyRange  # range of use: the requirements, the rows
    measured: FrequencyRange
    logarithmic: bool
    settings: ReportSettings
    k: float


def coupler_tables(library: Library, record: TestRecord) -> CouplerTables:
    """The rows of the tables of the certificate of a coupler test (``ReportError`` without its measurements)."""
    if record.algorithm != "vna_acoplador":
        raise ReportError("Las tablas de las líneas principal y secundarias son de los ensayos de acopladores")
    template = _template_of(record, library)
    settings = template.report if template is not None else ReportSettings()
    results = coupler_results(record)
    f = results.frequencies
    k = float(record.uncertainty.get("k", template.uncertainty.coverage_factor if template else 2.0))
    measured = _range(record, f)
    span = measured
    if results.spec is not None and results.spec.nominal_range is not None:
        low, high = max(measured.start, results.spec.nominal_range.start), min(measured.stop, results.spec.nominal_range.stop)
        span = FrequencyRange(low, high) if high > low else measured
    logarithmic = record.sweep.get("modo", record.sweep.get("tipo")) == "logaritmico"
    nominal = report_frequencies(settings.frequencies, span.start, span.stop, logarithmic)
    main, secondary = _rows(results, nominal)
    return CouplerTables(results, main, secondary, nominal, span, measured, logarithmic, settings, k)


def prepare_coupler_certificate(
    library: Library,
    record: TestRecord,
    reference: str | None = None,
    report_date: date | None = None,
) -> Certificate:
    """The data of the certificate of the coupler of ``record``, with what is missing in ``warnings``."""
    tables = coupler_tables(library, record)
    results, criteria, logarithmic = tables.results, tables.span, tables.logarithmic
    warnings: list[str] = []
    context = common_context(library, record, tables.settings, tables.k, reference, report_date, warnings)
    if not results.has_uncertainty:
        warnings.append("El ensayo no tiene incertidumbre calculada")
    if results.spec is None:
        warnings.append("El acoplador no tiene especificación: sin límites")
    missing = [name for key, name in (("il_fwd", "In-Out"), ("cpl_fwd", "In-Coupl. Fwd"), ("cpl_rev", "Out-Coupl. Rev"), ("iso", "In-Coupl. Rev")) if key not in results.traces]
    if missing:
        warnings.append("Faltan las medidas de los pares: " + ", ".join(missing))
    chosen = figure_list(results, logarithmic)
    numbers = {spec.key: index for index, spec in enumerate(chosen, start=1)}
    comments = tolerance_comments(results.spec, criteria) if results.spec is not None else []
    if context["comentario_limitaciones"]:
        comments.append(context["comentario_limitaciones"])
    if results.spec is not None and results.has_uncertainty:
        excluded = excluded_points(results.frequencies, limitations_of(record.limitations), COUPLER_PARAMETERS)
        uncertain = uncertainty_comment(coupler_uncertainty_parameters(results.frequencies, results.traces, results.spec, excluded))
        if uncertain:
            comments.append(uncertain)
    directivity = directivity_comment(results, numbers)
    if directivity:
        comments.append(directivity)
    if any(NOT_AVAILABLE in row.values() for row in tables.main + tables.secondary):
        comments.append(NOT_AVAILABLE_NOTE)
    criteria_lines = results.spec.declared_specification().criteria_lines(criteria) if results.spec is not None else []
    context.update(
        {
            "rango": {"inicio": format_frequency(criteria.start, decimal="."), "fin": format_frequency(criteria.stop, decimal=".")},
            "rango_medido": {"inicio": format_frequency(tables.measured.start, decimal="."), "fin": format_frequency(tables.measured.stop, decimal=".")},
            "magnitudes": quantities_text(results.traces),
            "criterios_titulo": CRITERIA_TITLE if criteria_lines else "El fabricante no declara especificaciones: los resultados se dan sin límites.",
            "criterios": [{"nombre": name, "lineas": lines} for name, lines in criteria_lines if lines],
            "comentarios": comments,
            "figuras": [{"clave": spec.key, "numero": str(numbers[spec.key]), "titulo": spec.title, "imagen": ""} for spec in chosen],
            "principal": tables.main,
            "secundaria": tables.secondary,
        }
    )
    return Certificate(
        context,
        context["referencia_certificado"],
        template_file(library, tables.settings, record.algorithm),
        results,
        warnings,
        logarithmic,
        figure_titles={spec.key: spec.title for spec in chosen},
        draw=lambda folder: draw_coupler_figures(results, folder, chosen, logarithmic),
    )
