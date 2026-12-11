"""The tables and the certificate of the calibration of an antenna (0.23, ``docs/24``).

Two tables at the frequencies of the certificate (as the others: 21, equally or logarithmically spaced, the values
of the nearest measured point): the antenna factor of the AUC with its expanded uncertainty, the factor of the criteria
and its limits (0.23.1: declared by the manufacturer in the model, or 0.23.2 the own one of the EUT), its realized gain
and its VSWR; and the uncertainty budget, each source with its input, its derivation, its coefficient and its
contribution at three frequencies, in the program (the tab «Tabla») but not in the certificate (0.23.2). The charts are in the format of the laboratory (``figures.py``): the factor with its uncertainty (and
the limits), the gain and the VSWR. The Word template is ``informes/certificado_antena.docx`` of the library
(``tools/plantilla_certificado_antena.py``): «Método de calibración» and «Criterios de aceptación»; without a
specification the factor is given without limits and the result is «CALIBRADA».
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from calelektra.antennas.budget import DISTRIBUTIONS
from calelektra.antennas.defaults import ANTENNA_TYPES
from calelektra.antennas.instruments import METERS
from calelektra.catalog.library import Library
from calelektra.core.frequency import FrequencyRange
from calelektra.core.units import format_frequency
from calelektra.procedures.antenna import AntennaResults, antenna_results_from_record
from calelektra.procedures.antenna_spec import spec_uncertainty_comment
from calelektra.procedures.cable_results import report_frequencies
from calelektra.procedures.figures import BAND, LIMIT, TRACE, _figure, _finish, _mean, save_figure
from calelektra.procedures.model import REPORT_TEMPLATES, ReportSettings
from calelektra.procedures.record import TestRecord
from calelektra.procedures.report import NONE, Certificate, ReportError, _template_of, comma, common_context

ANTENNA_TEMPLATE = REPORT_TEMPLATES["vna_antena"]
FIGURE_NAMES = {"factor": "figura_1_factor_antena.png", "ganancia": "figura_2_ganancia.png", "vswr": "figura_3_vswr.png"}
METHOD_TEXT = {
    "tam": (
        "Método de las tres antenas: se mide la pérdida de inserción del emplazamiento (SIL) de los tres pares de "
        "antenas (2→1, 3→1 y 3→2) en espacio libre y el factor de cada antena sale de las tres ecuaciones "
        "A(i,j) = F_a(i) + F_a(j) + K(i,j), cada par con su constante K (distancia entre centros de fase y campo cercano)."
    ),
    "sam": (
        "Método de la antena patrón: con la misma antena emisora y en el mismo sitio se mide la antena patrón (STA), de "
        "factor de antena conocido, y la antena a calibrar (AUC): F_a(AUC) = F_a(STA) + A_AUC − A_STA."
    ),
    "identicas": (
        "Método de dos antenas idénticas: la SIL del par da la ganancia de 1 m de cada una (ARP958 ec. 6) y su factor de "
        "antena AF1 = 20·lg(9,73/λ) − G (ec. 7), con la distancia efectiva del campo cercano (D.2)."
    ),
    "ecsm": (
        "Método de sustitución por capacidad equivalente (ECSM): la varilla se sustituye por una antena ficticia de su "
        "capacidad C_a; con el VNA se miden V_D y V_L y F_ac = V_D − V_L − L_h, con L_h = 20·lg h_e."
    ),
    "celda_tem": (
        "Celda TEM: el campo en el centro de la celda es E = V/b, con V la tensión a la salida de la celda y b la distancia "
        "del septo a la pared, y H = E/η0; el factor magnético es F_H = 20·lg(H/V_cuadro)."
    ),
    "cuadros": (
        "Dos cuadros coaxiales: el campo del cuadro emisor promediado en el cuadro receptor (ARP958 ec. 12), con la "
        "corriente del emisor de su S11 en el plano calibrado, y AF = 20·lg(H/V) (ec. 13)."
    ),
}


SHORT_ACTS_ON = {"sil": "SIL (A)", "k": "Geometría (K)", "fa": "F_a"}
RESULT = "CALIBRADA: factor de antena e incertidumbre en las tablas de resultados"
NO_CRITERIA = "Ni el EUT ni su modelo tienen especificación del factor de antena: se dan sus valores con su incertidumbre, sin límites."
DECLARED = {"color": "grey", "linewidth": 0.9, "linestyle": "--"}
UNCERTAINTY_NOTE = (
    "La incertidumbre expandida se obtiene del presupuesto de incertidumbre del método (en el registro primario), con las "
    "incertidumbres de los medidores de distancia, altura y ángulo llevadas a dB por sus coeficientes de sensibilidad, "
    "multiplicada por un factor de cobertura k = {k}."
)


@dataclass
class AntennaTables:
    results: AntennaResults
    rows: dict[str, list[dict[str, str]]]
    nominal: list[float]  # frequencies of the table of the factor
    budget_frequencies: list[float]  # the three of the table of the budget
    span: FrequencyRange
    logarithmic: bool
    settings: ReportSettings
    k: float


def _nearest(f: np.ndarray, value: float) -> int:
    return int(np.argmin(np.abs(f - value)))


def _number(value: float, digits: int = 2) -> str:
    return comma(float(value), digits) if np.isfinite(value) else NONE


def factor_rows(results: AntennaResults, nominal: list[float]) -> list[dict[str, str]]:
    """Each frequency: the factor, U, the declared factor and its limits («—» outside the specification), the gain
    and the VSWR."""
    f = results.frequencies
    spec = results.spec
    declared = spec.nominal(f) if spec is not None else np.full(len(f), np.nan)
    limits = spec.limits(f) if spec is not None else {"af_low": declared, "af_high": declared}
    rows = []
    for value in nominal:
        i = _nearest(f, value)
        low, high = limits["af_low"][i], limits["af_high"][i]
        row = {
            "f": format_frequency(f[i]),
            "af": _number(results.auc[i]),
            "u": _number(results.expanded[i]),
            "esp": _number(declared[i]),
            "lim": f"{_number(low)} a {_number(high)}" if np.isfinite(low) and np.isfinite(high) else NONE,
            "g": _number(results.gain[i]) if results.gain is not None else NONE,
            "vswr": _number(results.vswr[i]) if results.vswr is not None else NONE,
        }
        for name, values in results.factors.items():
            if name != "AUC":
                row[f"af{name}"] = _number(values[i])
        rows.append(row)
    return rows


def budget_rows(results: AntennaResults, frequencies: list[float]) -> list[dict[str, str]]:
    f = results.frequencies
    indexes = [_nearest(f, value) for value in frequencies]
    rows = []
    for line in results.budget.lines:
        values = np.asarray(line.standard_db, dtype=float)
        distribution = DISTRIBUTIONS.get(line.row.distribution, "") if line.row.kind == "valor" else "calculada"
        rows.append(
            {
                "fuente": line.row.name,
                "actua": SHORT_ACTS_ON.get(line.row.acts_on if line.row.kind == "valor" else _acts_on(line.row.kind), ""),
                "entrada": line.input_text or NONE,
                "derivacion": line.sensitivity_text or NONE,
                "distribucion": distribution,
                "c": comma(line.coefficient, 3),
                **{f"u{n}": _number(values[i], 3) for n, i in enumerate(indexes, start=1)},
            }
        )
    combined = results.budget.combined_db
    rows.append({"fuente": "Incertidumbre típica combinada u_c", "actua": "", "entrada": "", "derivacion": "√Σ u_i²", "distribucion": "", "c": "",
                 **{f"u{n}": _number(combined[i], 3) for n, i in enumerate(indexes, start=1)}})  # fmt: skip
    expanded = results.budget.expanded_db
    rows.append({"fuente": f"Incertidumbre expandida U (k = {results.budget.coverage:g})", "actua": "", "entrada": "", "derivacion": "k·u_c",
                 "distribucion": "", "c": "", **{f"u{n}": _number(expanded[i], 2) for n, i in enumerate(indexes, start=1)}})  # fmt: skip
    return rows


def _acts_on(kind: str) -> str:
    from calelektra.antennas.budget import DEFAULT_ACTS_ON

    return DEFAULT_ACTS_ON.get(kind, "fa")


def antenna_tables(library: Library, record: TestRecord, results: AntennaResults | None = None) -> AntennaTables:
    """The rows of the tables of the certificate of an antenna (``ReportError`` without its measurements)."""
    if not record.is_antenna or not record.antenna:
        raise ReportError("Las tablas de antena son de los ensayos de calibración de antenas")
    try:
        results = results or antenna_results_from_record(library, record)
    except (ValueError, OSError, KeyError) as exc:
        raise ReportError(f"No se pueden leer las medidas del ensayo: {exc}") from exc
    template = _template_of(record, library)
    settings = template.report if template is not None else ReportSettings()
    k = results.budget.coverage
    f = results.frequencies
    span = FrequencyRange(float(f[0]), float(f[-1]))
    logarithmic = record.sweep.get("modo", record.sweep.get("tipo")) == "logaritmico"
    nominal = report_frequencies(settings.frequencies, span.start, span.stop, logarithmic)
    three = [nominal[0], nominal[len(nominal) // 2], nominal[-1]] if len(nominal) >= 3 else nominal
    rows = {"factor": factor_rows(results, nominal), "presupuesto": budget_rows(results, three)}
    return AntennaTables(results, rows, nominal, three, span, logarithmic, settings, k)


# ── charts ─────────────────────────────────────────────────────────────────────────────────────────────────────
def factor_figure(results: AntennaResults, scale: str = "linear"):
    f = results.frequencies
    figure, (axes,) = _figure()
    axes.set_xscale(scale)
    y = results.auc
    axes.plot(f, y, label="Antenna Factor", **TRACE)
    u = results.expanded
    if np.isfinite(u).any():
        axes.fill_between(f, y - u, y + u, label=f"u_exp ±{_mean(u):.3f}", **BAND)
    spec = results.spec
    if spec is not None and np.isfinite(spec.nominal(f)).any():  # the specification of the manufacturer (0.23.1)
        limits = spec.limits(f)
        axes.plot(f, spec.nominal(f), label="Reference AF" if spec.own else "Declared AF", **DECLARED)
        axes.plot(f, limits["af_low"], label="Limit", **LIMIT)
        axes.plot(f, limits["af_high"], **LIMIT)
    _finish(axes, f"Antenna Factor ({results.unit})")
    figure.tight_layout()
    return figure


def gain_figure(results: AntennaResults, scale: str = "linear"):
    f = results.frequencies
    figure, (axes,) = _figure()
    axes.set_xscale(scale)
    y = results.gain
    axes.plot(f, y, label="Realized Gain", **TRACE)
    u = results.expanded
    if np.isfinite(u).any():
        axes.fill_between(f, y - u, y + u, label=f"u_exp ±{_mean(u):.3f}", **BAND)
    _finish(axes, "Gain (dBi)")
    figure.tight_layout()
    return figure


def vswr_figure(results: AntennaResults, scale: str = "linear"):
    f = results.frequencies
    figure, (axes,) = _figure()
    axes.set_xscale(scale)
    axes.plot(f, results.vswr, label="VSWR (Reflection)", **TRACE)
    _finish(axes, "VSWR")
    figure.tight_layout()
    return figure


def figure_list(results: AntennaResults) -> list[tuple[str, str]]:
    title = "Factor de antena de la antena calibrada con su incertidumbre expandida"
    if results.spec is not None:
        title += " y los límites de su especificación" if results.spec.own else " y los límites de la especificación del fabricante"
    figures = [("factor", f"{title}.")]
    if results.gain is not None:
        figures.append(("ganancia", "Ganancia realizada de la antena calibrada."))
    if results.vswr is not None:
        figures.append(("vswr", "VSWR de la antena calibrada."))
    return figures


def draw_antenna_figures(results: AntennaResults, folder: Path, logarithmic: bool) -> dict[str, Path]:
    scale = "log" if logarithmic and results.frequencies[0] > 0 else "linear"
    draw = {"factor": factor_figure, "ganancia": gain_figure, "vswr": vswr_figure}
    paths = {}
    for key, _title in figure_list(results):
        paths[key] = save_figure(draw[key](results, scale), folder / FIGURE_NAMES[key])
    return paths


# ── certificate ────────────────────────────────────────────────────────────────────────────────────────────────
def antenna_template_file(library: Library, settings: ReportSettings) -> Path:
    path = library.root / (settings.template or ANTENNA_TEMPLATE)
    return path if path.is_file() else library.root / ANTENNA_TEMPLATE


def _parameters(library: Library, record: TestRecord, results: AntennaResults) -> list[dict[str, Any]]:
    """The lines of «Método de calibración»: standard, geometry, antennas and meters."""
    s = results.settings
    entry = record.antenna
    lines: list[dict[str, Any]] = [{"nombre": "Norma y método", "lineas": [f"{s.standard_name}: {s.method_name}"]}]
    if s.radiated:
        distance = entry.get("distancia_m")
        geometry = [f"Distancia de {comma(float(distance), 3)} m entre los puntos de referencia" if distance else "Distancia de la plantilla"]
        geometry.append(f"Polarización {'vertical' if s.polarization == 'V' else 'horizontal'}" + (f", altura {comma(s.height_m, 2)} m" if s.height_m else ""))
        geometry.append(
            {"corregir": "Campo cercano corregido (e0 del dipolo)", "incertidumbre": "Campo cercano sin corregir, en la incertidumbre", "omitir": "Sin corrección de campo cercano"}[s.near_field]
        )
        geometry.append(
            {"corregir": "Distancia entre los centros de fase de las antenas", "incertidumbre": "Centros de fase sin corregir, en la incertidumbre", "omitir": "Distancia entre los puntos de referencia"}[s.phase_centre]
        )
        lines.append({"nombre": "Geometría", "lineas": geometry})
    antennas = []
    for role, unit_id in (entry.get("antenas") or {}).items():
        unit = library.unit(unit_id)
        identity = library.identity_of(unit) if unit is not None else None
        name = s.role_name(role)
        antennas.append(f"{name[:1].upper()}{name[1:]}: {unit_id}" + (f" ({identity[2]})" if identity and identity[2] else ""))
    if antennas:
        lines.append({"nombre": "Antenas del laboratorio", "lineas": antennas})
    if s.method == "ecsm" and entry.get("capacidad_pf"):
        lines.append({"nombre": "Antena ficticia", "lineas": [f"C_a = {comma(float(entry['capacidad_pf']), 2)} pF" + (" con divisor de altura efectiva" if s.divider else "")]})
    if s.method == "celda_tem" and s.septum_m:
        lines.append({"nombre": "Celda TEM", "lineas": [f"Distancia del septo a la pared b = {comma(s.septum_m, 4)} m"]})
    meters = []
    for key, meter in s.meters.items():
        label, unit = METERS.get(key, (key, ""))
        meters.append(f"{label}: {meter.description or NONE} (u = {comma(meter.standard, 4)} {unit})")
    if s.radiated or s.method == "cuadros":
        lines.append({"nombre": "Medidores", "lineas": meters})
    return lines


def prepare_antenna_certificate(library: Library, record: TestRecord, reference: str | None = None, report_date: date | None = None) -> Certificate:
    """The data of the certificate of the antenna of ``record``, with what is missing in ``warnings``."""
    tables = antenna_tables(library, record)
    results = tables.results
    warnings: list[str] = []
    context = common_context(library, record, tables.settings, tables.k, reference, report_date, warnings)
    s = results.settings
    kind = (record.antenna or {}).get("tipo_auc")
    comments = list(results.notes)
    comments.append(UNCERTAINTY_NOTE.format(k=f"{tables.k:g}"))  # 0.23.2: the budget is not in the certificate
    spec = results.spec
    if spec is not None:
        comments.extend(spec.tolerance_comments())
    if context["comentario_limitaciones"]:
        comments.append(context["comentario_limitaciones"])
    uncertain = spec_uncertainty_comment(results, spec)
    if uncertain:
        comments.append(uncertain)
    if spec is None:
        warnings.append("Ni el EUT ni el modelo de la antena tienen especificación del factor de antena: sin límites (CALIBRADA)")
    elif not np.isfinite(spec.nominal(results.frequencies)).any():
        warnings.append("La especificación del factor de antena no cubre ninguna frecuencia del ensayo")
    figures = figure_list(results)
    context.update(
        {
            "rango": {"inicio": format_frequency(tables.span.start), "fin": format_frequency(tables.span.stop)},
            "tipo_antena": ANTENNA_TYPES.get(str(kind), str(kind or NONE)).lower(),
            "norma": s.standard_name,
            "metodo": s.method_name,
            "metodo_texto": METHOD_TEXT[s.method],
            "parametros": _parameters(library, record, results),
            "unidad": results.unit,
            "especificacion": spec is not None,
            "columna_especificacion": spec.column_title() if spec is not None else "Factor declarado",
            "criterios_titulo": spec.title() if spec is not None else NO_CRITERIA,
            "criterios": [{"nombre": name, "lineas": lines} for name, lines in spec.criteria_lines() if lines] if spec is not None else [],
            "comentarios": comments,
            "figuras": [{"clave": key, "numero": str(number), "titulo": title, "imagen": ""} for number, (key, title) in enumerate(figures, start=1)],
            "factor": tables.rows["factor"],  # 0.23.2: without the budget (in the record, its CSV and the tab «Tabla»)
            # with a specification, PASA / FALLA (common_context); without one, a calibration of the factor
            "resultado_final": context["resultado_final"] if spec is not None else RESULT,
        }
    )
    return Certificate(
        context,
        context["referencia_certificado"],
        antenna_template_file(library, tables.settings),
        results,
        warnings,
        tables.logarithmic,
        figure_titles={key: title for key, title in figures},
        draw=lambda folder: draw_antenna_figures(results, folder, tables.logarithmic),
    )
