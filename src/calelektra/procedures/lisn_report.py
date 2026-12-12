"""The tables and the certificate of the calibration of a LISN (0.24, ``docs/25``).

At the frequencies of the certificate (as the others: 21, equally or logarithmically spaced, the values of the nearest
measured point), one table per line (and state of the mains terminal) with the impedance — |Z| and its phase, each
with its expanded uncertainty and its limits — and, if they were measured, one per line with the voltage division
factor and the isolation, with their uncertainty, the nominal factor of the network and the requirement FD + A. The
charts are in the format of the laboratory (``figures.py``): |Z| and the phase of each line with the limits, the
division factor and the isolation. The Word template is ``informes/certificado_lisn.docx`` of the library
(``tools/plantilla_certificado_lisn.py``); its tables are numbered from the context (``numero``) because their number
depends on the lines of the LISN.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from calelektra.catalog.library import Library
from calelektra.core.frequency import FrequencyRange
from calelektra.core.units import format_frequency
from calelektra.lisn.settings import MAINS_TEXT
from calelektra.procedures.cable_results import report_frequencies
from calelektra.procedures.conformity import depends_on_uncertainty, uncertainty_comment
from calelektra.procedures.figures import BAND, LIMIT, _figure, _finish, save_figure
from calelektra.procedures.lisn import ACCESSORY_ROLES, OUTLETS, LisnResults, lisn_limits, lisn_results_from_record
from calelektra.procedures.model import REPORT_TEMPLATES, ReportSettings
from calelektra.procedures.record import TestRecord
from calelektra.procedures.report import NONE, Certificate, ReportError, _template_of, comma, common_context

LISN_TEMPLATE = REPORT_TEMPLATES["vna_lisn"]
FIRST_TABLE = 4  # the tables of the results after those of the equipment (2) and of the conditions (3)
FIGURE_NAMES = {"impedancia": "figura_1_impedancia.png", "fase": "figura_2_fase.png", "division": "figura_3_factor_division.png", "aislamiento": "figura_4_aislamiento.png"}
LINE_STYLES = {"L1": "#1f5fbf", "L2": "#c2410c", "L3": "#15803d", "N": "#7c3aed"}
RESULT = "CALIBRADA: impedancia{otros} de cada línea, con su incertidumbre, en las tablas de resultados"
NO_CRITERIA = "La LISN no tiene tolerancias (ni su curva, ni el equipo, ni la norma, ni la plantilla de ensayo): se dan sus valores con su incertidumbre, sin límites."
METHOD_TEXT = (
    "Cada línea de la LISN se calibra por separado con respecto a la tierra de referencia (o a su envolvente), con un "
    "analizador de redes vectorial calibrado en el terminal EUT (en las clavijas del adaptador de medida){receptor}. "
    "La impedancia es la del terminal EUT de la línea, Z = 50·(1 + S11)/(1 − S11), {condicion}."
)
RECEIVER_TEXT = " y en el puerto receptor"
METHOD_NAMES = {"compensacion": "con compensación (CISPR 16-1-2 A.8, figura A.6)", "calculado": "calculado de la medida de impedancia"}
DIVISION_TEXT = {
    "compensacion": (
        "El factor de división de tensión entre el terminal EUT y el puerto receptor se mide como en CISPR 16-1-2 A.8 "
        "(figura A.6): primero la compensación, con una T en el terminal EUT cuya otra rama lleva la tensión del "
        "terminal al receptor, y después la medida en el puerto receptor con la rama libre de la T en 50 Ω; "
        "FDT = 20·lg|V_EUT/V_RX|."
    ),
    "calculado": (
        "El factor de división de tensión entre el terminal EUT y el puerto receptor se calcula de la medida de "
        "impedancia de 2 puertos: FDT = 20·lg|(1 + S11)/S21|."
    ),
}
ISOLATION_TEXT = (
    "El aislamiento entre el borne de red y el puerto receptor se mide como en CISPR 16-1-2 4.8 (figura H.1): la fuente "
    "en el borne de red, el terminal EUT en 50 Ω y la tensión en el puerto receptor, frente a la referencia V1 de la "
    "fuente sobre 50 Ω; se exige V1 − V2 ≥ FD + A (tabla 4 y atenuador interno)."
)
UNCERTAINTY_NOTE = (
    "La incertidumbre expandida de la impedancia se obtiene de la del coeficiente de reflexión (fichero de "
    "incertidumbres del analizador de redes); la del factor de división y la del aislamiento, de las de las dos "
    "transmisiones de las que salen. Factor de cobertura k = {k}."
)


@dataclass
class LisnTables:
    results: LisnResults
    impedance: list[dict[str, Any]]  # one table per line and state of the mains terminal: titulo, filas
    division: list[dict[str, Any]]  # one table per line with its division factor and its isolation
    nominal: list[float]
    span: FrequencyRange
    logarithmic: bool
    settings: ReportSettings
    k: float


def _nearest(f: np.ndarray, value: float) -> int:
    return int(np.argmin(np.abs(f - value)))


def _number(value: float, digits: int = 2) -> str:
    return comma(float(value), digits) if np.isfinite(value) else NONE


def _window(low: float, high: float, digits: int = 2) -> str:
    return f"{_number(low, digits)} a {_number(high, digits)}" if np.isfinite(low) and np.isfinite(high) else NONE


def _digits(value: float) -> int:
    """|Z| with 3 significant figures at least (5 Ω: 5,12; 50 Ω: 50,0)."""
    return 3 if np.isfinite(value) and abs(value) < 10 else 2


def impedance_tables(results: LisnResults, nominal: list[float]) -> list[dict[str, Any]]:
    f = results.frequencies
    limits = lisn_limits(results.spec, f)
    tables = []
    for line, result in results.lines.items():
        for state, z in result.impedance.items():
            u = result.impedance_u.get(state)
            rows = []
            for value in nominal:
                i = _nearest(f, value)
                magnitude = float(np.abs(z[i]))
                digits = _digits(magnitude)
                rows.append(
                    {
                        "f": format_frequency(f[i]),
                        "z": _number(magnitude, digits),
                        "uz": _number(max(u.magnitude_plus[i], u.magnitude_minus[i]), digits) if u is not None else NONE,
                        "limz": _window(limits["z_low"][i], limits["z_high"][i], digits),
                        "fase": _number(float(np.degrees(np.angle(z[i]))), 1),
                        "ufase": _number(max(u.phase_plus[i], u.phase_minus[i]), 1) if u is not None else NONE,
                        "limfase": _window(limits["fase_low"][i], limits["fase_high"][i], 1),
                    }
                )
            title = f"Impedancia de la línea {line}" + (f" ({MAINS_TEXT[state]})" if len(result.impedance) > 1 or state == "cortocircuito" else "")
            tables.append({"titulo": title, "linea": line, "red": state, "filas": rows})
    return tables


def division_tables(results: LisnResults, nominal: list[float]) -> list[dict[str, Any]]:
    f = results.frequencies
    vdf_nominal = results.spec.division_nominal(f)
    isolation_limit = results.spec.isolation_limit(f)
    tables = []
    for line, result in results.lines.items():
        if result.division is None and result.isolation is None:
            continue
        rows = []
        for value in nominal:
            i = _nearest(f, value)
            rows.append(
                {
                    "f": format_frequency(f[i]),
                    "fdt": _number(result.division[i]) if result.division is not None else NONE,
                    "ufdt": _number(result.division_u[i]) if result.division_u is not None else NONE,
                    "fdtnom": _number(vdf_nominal[i]) if result.division is not None else NONE,
                    "aisl": _number(result.isolation[i], 1) if result.isolation is not None else NONE,
                    "uaisl": _number(result.isolation_u[i], 1) if result.isolation_u is not None else NONE,
                    "limaisl": _number(isolation_limit[i], 1) if result.isolation is not None else NONE,
                }
            )
        parts = [name for name, given in (("factor de división de tensión", result.division is not None), ("aislamiento", result.isolation is not None)) if given]
        tables.append(
            {
                "titulo": f"{' y '.join(parts).capitalize()} de la línea {line}",
                "linea": line,
                "filas": rows,
                "aislamiento": result.isolation is not None,  # without it, the table has no columns of the isolation
            }
        )
    return tables


def lisn_tables(library: Library, record: TestRecord, results: LisnResults | None = None) -> LisnTables:
    """The rows of the tables of the certificate of a LISN (``ReportError`` without its measurements)."""
    if not record.is_lisn or not record.lisn:
        raise ReportError("Las tablas de LISN son de los ensayos de calibración de LISN")
    try:
        results = results or lisn_results_from_record(library, record)
    except (ValueError, OSError, KeyError) as exc:
        raise ReportError(f"No se pueden leer las medidas del ensayo: {exc}") from exc
    template = _template_of(record, library)
    settings = template.report if template is not None else ReportSettings()
    f = results.frequencies
    span = FrequencyRange(float(f[0]), float(f[-1]))
    logarithmic = record.sweep.get("modo", record.sweep.get("tipo")) == "logaritmico"
    nominal = report_frequencies(settings.frequencies, span.start, span.stop, logarithmic)
    number = FIRST_TABLE
    impedance = impedance_tables(results, nominal)
    division = division_tables(results, nominal)
    for table in impedance + division:
        table["numero"] = str(number)
        number += 1
    return LisnTables(results, impedance, division, nominal, span, logarithmic, settings, results.k)


# ── charts ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _line_figure(results: LisnResults, scale: str, values, axis: str, limits=None, nominal=None):
    f = results.frequencies
    figure, (axes,) = _figure()
    axes.set_xscale(scale)
    for line, result in results.lines.items():
        for label, y, band in values(line, result):
            color = LINE_STYLES.get(line, "#555555")
            dashed = "cc" in label
            axes.plot(f, y, label=label, color=color, linewidth=1.4, linestyle="--" if dashed else "-")
            if band is not None and np.isfinite(band[0]).any():
                axes.fill_between(f, band[0], band[1], **{**BAND, "color": color})
    if nominal is not None and np.isfinite(nominal).any():
        axes.plot(f, nominal, label="Nominal", color="grey", linewidth=0.9, linestyle="--")
    if limits is not None and np.isfinite(limits[0]).any():
        axes.plot(f, limits[0], label="Limit", **LIMIT)
        if limits[1] is not None:
            axes.plot(f, limits[1], **LIMIT)
    _finish(axes, axis)
    figure.tight_layout()
    return figure


def impedance_figure(results: LisnResults, scale: str = "log"):
    f = results.frequencies

    def values(line, result):
        for state, z in result.impedance.items():
            u = result.impedance_u.get(state)
            band = (np.abs(z) - u.magnitude_minus, np.abs(z) + u.magnitude_plus) if u is not None else None
            yield f"|Z| {line}{' cc' if state == 'cortocircuito' else ''}", np.abs(z), band

    low, high = results.spec.magnitude_limits(f)
    return _line_figure(results, scale, values, "|Z| (Ω)", (low, high), results.spec.nominal_magnitude(f))


def phase_figure(results: LisnResults, scale: str = "log"):
    f = results.frequencies

    def values(line, result):
        for state, z in result.impedance.items():
            u = result.impedance_u.get(state)
            phase = np.degrees(np.angle(z))
            band = (phase - u.phase_minus, phase + u.phase_plus) if u is not None else None
            yield f"Phase {line}{' cc' if state == 'cortocircuito' else ''}", phase, band

    low, high = results.spec.phase_limits(f)
    return _line_figure(results, scale, values, "Phase (°)", (low, high), results.spec.nominal_phase(f))


def division_figure(results: LisnResults, scale: str = "log"):
    f = results.frequencies

    def values(line, result):
        if result.division is not None:
            u = result.division_u
            band = (result.division - u, result.division + u) if u is not None else None
            yield f"VDF {line}", result.division, band

    low, high = results.spec.division_limits(f)
    return _line_figure(results, scale, values, "Voltage Division Factor (dB)", (low, high), results.spec.division_nominal(f))


def isolation_figure(results: LisnResults, scale: str = "log"):
    f = results.frequencies

    def values(line, result):
        if result.isolation is not None:
            u = result.isolation_u
            band = (result.isolation - u, result.isolation + u) if u is not None else None
            yield f"Isolation {line}", result.isolation, band

    return _line_figure(results, scale, values, "Isolation (dB)", (results.spec.isolation_limit(f), None))


def figure_list(results: LisnResults) -> list[tuple[str, str]]:
    f = results.frequencies
    magnitude = " y los límites de su especificación" if np.isfinite(results.spec.magnitude_limits(f)[0]).any() else ""
    phase = " y los límites de su especificación" if np.isfinite(results.spec.phase_limits(f)[0]).any() else ""
    figures = [
        ("impedancia", f"Módulo de la impedancia de cada línea con su incertidumbre expandida{magnitude}."),
        ("fase", f"Fase de la impedancia de cada línea con su incertidumbre expandida{phase}."),
    ]
    if any(result.division is not None for result in results.lines.values()):
        limits = " y sus límites" if np.isfinite(results.spec.division_limits(f)[0]).any() else ""
        figures.append(("division", f"Factor de división de tensión de cada línea con su incertidumbre expandida{limits}."))
    if any(result.isolation is not None for result in results.lines.values()):
        figures.append(("aislamiento", "Aislamiento de cada línea con su incertidumbre expandida y el requisito FD + A."))
    return figures


def draw_lisn_figures(results: LisnResults, folder: Path, logarithmic: bool) -> dict[str, Path]:
    scale = "log" if logarithmic and results.frequencies[0] > 0 else "linear"
    draw = {"impedancia": impedance_figure, "fase": phase_figure, "division": division_figure, "aislamiento": isolation_figure}
    return {key: save_figure(draw[key](results, scale), folder / FIGURE_NAMES[key]) for key, _title in figure_list(results)}


# ── certificate ────────────────────────────────────────────────────────────────────────────────────────────────
def lines_text(lines) -> str:
    """«línea L1», «líneas L1 y N», «líneas L1, L2, L3 y N»."""
    lines = list(lines)
    if len(lines) == 1:
        return f"línea {lines[0]}"
    return "líneas " + ", ".join(lines[:-1]) + f" y {lines[-1]}"


def lisn_template_file(library: Library, settings: ReportSettings) -> Path:
    path = library.root / (settings.template or LISN_TEMPLATE)
    return path if path.is_file() else library.root / LISN_TEMPLATE


def _parameters(library: Library, record: TestRecord, results: LisnResults) -> list[dict[str, Any]]:
    """The lines of «Método de calibración»: the standard and the network, the lines, the measurements and the
    accessories."""
    entry = record.lisn
    spec = results.spec
    lines: list[dict[str, Any]] = [{"nombre": "Norma y red", "lineas": [f"{spec.standard_name}: {spec.network.name if spec.network else NONE}"]}]
    calibrated = list(entry.get("lineas", []))
    text = lines_text(calibrated)
    measured = [f"{text[:1].upper()}{text[1:]}, {'respecto a tierra' if len(calibrated) == 1 else 'cada una respecto a tierra'}"]
    outlet = entry.get("toma_eut")
    if outlet:
        measured.append(f"Terminal EUT: {OUTLETS.get(outlet, outlet)}")
    mains = (entry.get("ajustes") or {}).get("red", "abierta")
    measured.append({"abierta": "Impedancia con el borne de red abierto", "cortocircuito": "Impedancia con el borne de red en cortocircuito", "ambas": "Impedancia con el borne de red abierto y en cortocircuito"}[mains])
    if results.division_method:
        measured.append(f"Factor de división de tensión {METHOD_NAMES[results.division_method]}")
    if entry.get("aislamiento"):
        measured.append("Aislamiento con su referencia V1" if any(m.get("tipo") == "referencia" for m in entry.get("medidas", [])) else "Aislamiento")
    lines.append({"nombre": "Medidas", "lineas": measured})
    if spec.attenuator_db:
        lines.append({"nombre": "Puerto receptor", "lineas": [f"Atenuador interno de {comma(spec.attenuator_db, 1)} dB"]})
    accessories = []
    for role, unit_id in (entry.get("accesorios") or {}).items():
        unit = library.unit(unit_id)
        identity = library.identity_of(unit) if unit is not None else None
        name = ACCESSORY_ROLES.get(role, role)
        accessories.append(f"{name[:1].upper()}{name[1:]}: {unit_id}" + (f" ({identity[2]})" if identity and identity[2] else ""))
    if accessories:
        lines.append({"nombre": "Accesorios", "lineas": accessories})
    return lines


CRITERION_NAMES = {"impedancia": "módulo de la impedancia", "fase": "fase de la impedancia", "division": "factor de división de tensión", "aislamiento": "aislamiento"}


def lisn_uncertainty_parameters(results: LisnResults) -> list[str]:
    """The criteria (their names) with points that pass with their value and not with value ± U."""
    from calelektra.procedures.coupler import _margin
    from calelektra.procedures.lisn import lisn_criteria

    f = results.frequencies
    traces = results.traces()
    limits = lisn_limits(results.spec, f)
    found = []
    for criterion in lisn_criteria(results):
        arrays = [limits[key] for key in criterion.limits]
        given = np.zeros(len(f), dtype=bool)
        for array in arrays:
            given |= np.isfinite(array)
        for _label, key in criterion.traces:
            trace = traces.get(key)
            if trace is None:
                continue
            with np.errstate(invalid="ignore"):
                margins = _margin(trace.values, arrays, criterion.kind)
            if depends_on_uncertainty(margins, trace.uncertainty, given).any():
                found.append(CRITERION_NAMES.get(criterion.key, criterion.name))
                break
    return found


def prepare_lisn_certificate(library: Library, record: TestRecord, reference: str | None = None, report_date: date | None = None) -> Certificate:
    """The data of the certificate of the LISN of ``record``, with what is missing in ``warnings``."""
    tables = lisn_tables(library, record)
    results = tables.results
    spec = results.spec
    warnings: list[str] = []
    context = common_context(library, record, tables.settings, tables.k, reference, report_date, warnings)
    comments = list(results.notes)
    comments.append(UNCERTAINTY_NOTE.format(k=f"{tables.k:g}"))
    if context["comentario_limitaciones"]:
        comments.append(context["comentario_limitaciones"])
    uncertain = uncertainty_comment(lisn_uncertainty_parameters(results)) if record.spec_results else None
    if uncertain:
        comments.append(uncertain)
    if not record.spec_results:
        warnings.append("La LISN no tiene tolerancias: sin límites (CALIBRADA)")
    division = any(r.division is not None for r in results.lines.values())
    isolation = any(r.isolation is not None for r in results.lines.values())
    receiver = bool(record.lisn.get("puerto_receptor"))
    mains = (record.lisn.get("ajustes") or {}).get("red", "abierta")
    condition = {
        "abierta": "con el puerto receptor en 50 Ω y el borne de red abierto",
        "cortocircuito": "con el puerto receptor en 50 Ω y el borne de red en cortocircuito",
        "ambas": "con el puerto receptor en 50 Ω y el borne de red abierto y en cortocircuito",
    }[mains]
    if not spec.receiver_port:
        condition = condition.replace("con el puerto receptor en 50 Ω y ", "con ")
    method = [METHOD_TEXT.format(receptor=RECEIVER_TEXT if receiver else "", condicion=condition)]
    if division and results.division_method:
        method.append(DIVISION_TEXT[results.division_method])
    if isolation:
        method.append(ISOLATION_TEXT)
    others = "".join(text for text, given in ((", factor de división de tensión", division), (" y aislamiento", isolation)) if given)
    magnitudes = "impedancia (módulo y fase)" + others
    criteria = [{"nombre": name, "lineas": [text]} for name, text in spec.criteria_lines(isolation, division)] if spec.evaluable or isolation else []
    figures = figure_list(results)
    context.update(
        {
            "rango": {"inicio": format_frequency(tables.span.start), "fin": format_frequency(tables.span.stop)},
            "norma": spec.standard_name,
            "red": spec.network.name if spec.network is not None else NONE,
            "lineas": lines_text(results.lines),
            "magnitudes_lisn": magnitudes,
            "metodo_texto": " ".join(method),
            "parametros": _parameters(library, record, results),
            "criterios_titulo": "La impedancia de cada línea se evalúa frente a:" if spec.evaluable else NO_CRITERIA,
            "criterios": criteria,
            "comentarios": comments,
            "figuras": [{"clave": key, "numero": str(number), "titulo": title, "imagen": ""} for number, (key, title) in enumerate(figures, start=1)],
            "tablas_impedancia": tables.impedance,
            "tablas_division": tables.division,
            "resultado_final": context["resultado_final"] if record.spec_results else RESULT.format(otros=others),
        }
    )
    return Certificate(
        context,
        context["referencia_certificado"],
        lisn_template_file(library, tables.settings),
        results,
        warnings,
        tables.logarithmic,
        figure_titles={key: title for key, title in figures},
        draw=lambda folder: draw_lisn_figures(results, folder, tables.logarithmic),
    )


__all__ = [
    "FIRST_TABLE",
    "LISN_TEMPLATE",
    "LisnTables",
    "division_tables",
    "draw_lisn_figures",
    "figure_list",
    "impedance_tables",
    "lisn_tables",
    "prepare_lisn_certificate",
]
