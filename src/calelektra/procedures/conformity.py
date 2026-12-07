"""Comments of a certificate on the evaluation of conformity (cables, directional couplers and attenuators).

* **Uncertainty not taken into account.** The verdict compares each measured
  value with its limit; the uncertainty is not added (the decision rule of the
  laboratory). When a value passes but its interval value ± U crosses the limit,
  the equipment would fail because of the uncertainty of the measurement: the
  certificate says that it was not taken into account for that parameter:
  «No se tiene en cuenta la incertidumbre en la evaluación del cumplimiento de
  los criterios de aceptación del acoplamiento.»
* **Limited calibration.** With limitations of use (``limitations.py``):
  «Debido a una no conformidad detectada en la calibración del equipo su uso
  queda restringido a: el rango de frecuencias de 2 GHz a 9 GHz; los puertos
  In, Out y Coupl. Fwd.»
* **Tolerances other than those of the manufacturer.** When the acceptance
  criteria of a coupler are not those of its model (own values of the
  equipment or of the test template, an additional tolerance): «Para la
  evaluación del cumplimiento de los criterios de aceptación, en el rango de
  frecuencia de 900 MHz a 9 GHz, se ha tenido en cuenta una tolerancia de
  30 dB mínimo sobre el acoplamiento, distinta a la declarada por el
  fabricante.»
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

from calelektra.core.units import format_frequency
from calelektra.procedures.limitations import PORTS, UsageLimitation

FEMININE = ("pérdida", "directividad", "tolerancia", "atenuación", "planitud")


def of_the(name: str) -> str:
    """«del acoplamiento», «de la directividad», «del VSWR de la línea principal»."""
    text = name if name[:4].isupper() else name[:1].lower() + name[1:]
    return f"de la {text}" if text.split(" ")[0].lower() in FEMININE else f"del {text}"


def the(name: str) -> str:
    """«el acoplamiento», «la directividad», «el VSWR de las líneas acopladas»."""
    text = name if name[:4].isupper() else name[:1].lower() + name[1:]
    return f"la {text}" if text.split(" ")[0].lower() in FEMININE else f"el {text}"


def _join(items: list[str], separator: str = ", ") -> str:
    return items[0] if len(items) == 1 else separator.join(items[:-1]) + " y " + items[-1]


# ── uncertainty ─────────────────────────────────────────────────────────────
def depends_on_uncertainty(margins: np.ndarray, uncertainty: np.ndarray, valid: np.ndarray | None = None) -> np.ndarray:
    """Points that pass (margin ≥ 0) but not with the uncertainty (margin − U < 0): they would fail because of it."""
    m = np.asarray(margins, dtype=float)
    u = np.asarray(uncertainty, dtype=float)
    mask = np.isfinite(m) & np.isfinite(u) & (m >= 0) & (m - u < 0)
    if valid is not None:
        mask &= np.asarray(valid, dtype=bool)
    return mask


def uncertainty_comment(names: list[str]) -> str | None:
    """The comment for the parameters whose conformity depends on the uncertainty (None without them)."""
    unique = list(dict.fromkeys(names))
    if not unique:
        return None
    return (
        "No se tiene en cuenta la incertidumbre en la evaluación del cumplimiento de los criterios de aceptación "
        + _join([of_the(name) for name in unique])
        + "."
    )


def coupler_uncertainty_parameters(frequencies, traces, spec, excluded: Mapping[str, np.ndarray] | None = None) -> list[str]:
    """The criteria of a coupler (their names) with points that pass only without the uncertainty."""
    from calelektra.procedures.coupler import CRITERIA, _margin

    f = np.asarray(frequencies, dtype=float)
    limits = spec.limits(f)
    inside = spec.inside(f)
    found = []
    for criterion in CRITERIA:
        arrays = [limits[key] for key in criterion.limits]
        given = np.zeros(len(f), dtype=bool)
        for array in arrays:
            given |= np.isfinite(array)
        for _label, key in criterion.traces:
            trace = traces.get(key)
            if trace is None:
                continue
            limited = np.asarray((excluded or {}).get(key, np.zeros(len(f), dtype=bool)), dtype=bool)
            with np.errstate(invalid="ignore"):
                margins = _margin(trace.values, arrays, criterion.kind)
            if depends_on_uncertainty(margins, trace.uncertainty, inside & given & ~limited).any():
                found.append(COUPLER_NAMES.get(criterion.key, criterion.name))
                break
    return found


COUPLER_NAMES = {"aislamiento": "aislamiento"}  # «Aislamiento (acoplamiento + directividad)» in the comment


def attenuator_uncertainty_parameters(frequencies, traces, spec, excluded: Mapping[str, np.ndarray] | None = None) -> list[str]:
    """The criteria of an attenuator (atenuación, planitud, VSWR) with points (or bands) that pass only without the
    uncertainty."""
    from calelektra.procedures.attenuator import CRITERIA, flatness_rows
    from calelektra.procedures.coupler import _margin

    f = np.asarray(frequencies, dtype=float)
    limits = spec.limits(f)
    inside = spec.inside(f)
    names = {"atenuacion": "atenuación", "vswr": "VSWR"}
    found = []
    for criterion in CRITERIA:
        arrays = [limits[key] for key in criterion.limits]
        given = np.zeros(len(f), dtype=bool)
        for array in arrays:
            given |= np.isfinite(array)
        for _label, key in criterion.traces:
            trace = traces.get(key)
            if trace is None:
                continue
            limited = np.asarray((excluded or {}).get(key, np.zeros(len(f), dtype=bool)), dtype=bool)
            with np.errstate(invalid="ignore"):
                margins = _margin(trace.values, arrays, criterion.kind)
            if depends_on_uncertainty(margins, trace.uncertainty, inside & given & ~limited).any():
                found.append(names[criterion.key])
                break
        if criterion.key == "atenuacion":  # the flatness, band by band, after the attenuation
            for key in ("atenuacion_fwd", "atenuacion_rev"):
                trace = traces.get(key)
                if trace is None or "planitud" in found:
                    continue
                for row in flatness_rows(f, trace, spec, (excluded or {}).get(key)):
                    margin, u = row.get("margen", np.nan), row.get("u", np.nan)
                    if np.isfinite(margin) and np.isfinite(u) and margin >= 0 and margin - u < 0:
                        found.append("planitud")
                        break
    return found


def cable_uncertainty_parameters(results, excluded: Mapping[str, np.ndarray] | None = None) -> list[str]:
    """The quantities of a cable (VSWR, pérdida de inserción, retardo de grupo) that pass only without the uncertainty."""
    found: list[str] = []
    n = len(results.frequencies)
    none = np.zeros(n, dtype=bool)
    for name, direction in results.directions.items():
        side = name.lower()
        checks = (
            ("VSWR", f"vswr_{side}", direction.vswr_limit - direction.vswr, direction.vswr_u),
            ("pérdida de inserción", f"perdida_{side}", direction.insertion_loss_db - direction.insertion_loss_limit, direction.insertion_loss_u),
            (
                "retardo de grupo",
                "retardo",
                np.minimum(direction.group_delay_ns - direction.group_delay_low, direction.group_delay_high - direction.group_delay_ns),
                direction.group_delay_u_ns,
            ),
        )
        for label, key, margins, u in checks:
            limited = np.asarray((excluded or {}).get(key, none), dtype=bool)
            with np.errstate(invalid="ignore"):
                if depends_on_uncertainty(margins, u, ~limited).any() and label not in found:
                    found.append(label)
    return found


# ── limitations of use ──────────────────────────────────────────────────────
def limitation_comment(limitations: list[UsageLimitation], algorithm: str | None) -> str | None:
    """«Debido a una no conformidad detectada en la calibración del equipo su uso queda restringido a: …»."""
    if not limitations:
        return None
    parts: list[str] = []
    for item in limitations:
        span = item.frequency_range
        if item.kind == "rango_frecuencia" and span is not None:
            parts.append(f"el rango de frecuencias de {format_frequency(span.start, decimal='.')} a {format_frequency(span.stop, decimal='.')}")
    limited_ports = [item.port for item in limitations if item.kind == "puerto" and item.port]
    if limited_ports:
        usable = [port for port in PORTS.get(str(algorithm), ()) if port not in limited_ports]
        if usable:
            parts.append(f"el puerto {usable[0]}" if len(usable) == 1 else "los puertos " + _join(usable))
        else:
            parts.append("ningún puerto")
    parameters = []
    for item in limitations:
        if item.kind != "parametro":
            continue
        span = item.frequency_range
        between = f" entre {format_frequency(span.start, decimal='.')} y {format_frequency(span.stop, decimal='.')}" if span else ""
        parameters.append(of_the(item.name_of_parameter(algorithm)) + between)
    if parameters:
        parts.append("medidas que no dependan " + " ni ".join(parameters))
    if not parts:
        return None
    return "Debido a una no conformidad detectada en la calibración del equipo su uso queda restringido a: " + "; ".join(parts) + "."


# ── tolerances other than those of the manufacturer ─────────────────────────
TOLERANCE_TEXTS = {
    "acoplamiento_min_db": ("acoplamiento", "{} dB mínimo"),
    "acoplamiento_max_db": ("acoplamiento", "{} dB máximo"),
    "tolerancia_acoplamiento_db": ("acoplamiento", "± {} dB"),
    "perdidas_insercion_max_db": ("pérdida de inserción", "{} dB máximo"),
    "directividad_min_db": ("directividad", "{} dB mínimo"),
    "aislamiento_min_db": ("aislamiento", "{} dB mínimo"),
    "vswr_linea_principal_max": ("VSWR de la línea principal", "{}:1 máximo"),
    "vswr_acoplados_max": ("VSWR de las líneas acopladas", "{}:1 máximo"),
    # an attenuator (0.19)
    "tolerancia_atenuacion_inferior_db": ("atenuación", "−{} dB"),
    "tolerancia_atenuacion_superior_db": ("atenuación", "+{} dB"),
    "atenuacion_min_db": ("atenuación", "{} dB mínimo"),
    "atenuacion_max_db": ("atenuación", "{} dB máximo"),
    "planitud_max_db": ("planitud", "{} dB máximo"),
    "vswr_max": ("VSWR", "{}:1 máximo"),
}
TOLERANCE_SENTENCE = (
    "Para la evaluación del cumplimiento de los criterios de aceptación, en el rango de frecuencia de {span}, "
    "se ha tenido en cuenta una tolerancia de {value} sobre {parameter}, distinta a la declarada por el fabricante."
)


def _span_text(low: float, high: float) -> str:
    first, second = format_frequency(low, decimal="."), format_frequency(high, decimal=".")
    return first if np.isclose(low, high) else f"{first} a {second}"


def _differs(declared, value: float, low: float, high: float) -> bool:
    """Whether the manufacturer declares, anywhere from ``low`` to ``high``, other than ``value`` (or nothing)."""
    edges = [edge for edge in declared.limits if low < edge < high]
    probes = [low, high, *edges, *((a + b) / 2 for a, b in zip([low, *edges], [*edges, high]))]
    declared_values = declared.at(probes)
    return bool(np.any(~np.isfinite(declared_values) | ~np.isclose(declared_values, value, rtol=1e-9, atol=1e-12)))


def tolerance_comments(spec, span=None) -> list[str]:
    """The comments of the criteria of a coupler (or an attenuator) that are not those declared by its manufacturer.

    For each value that is an own tolerance of the equipment or one of the test template (``spec.origin``) and that
    differs from the one declared by the manufacturer, one sentence per band; and one for the additional tolerance.
    """
    from calelektra.procedures.attenuator import AttenuatorSpecification
    from calelektra.procedures.attenuator import SPEC_FIELDS as ATTENUATOR_FIELDS
    from calelektra.procedures.attenuator import TOLERANCES as ATTENUATOR_TOLERANCES
    from calelektra.procedures.coupler import SPEC_FIELDS, TOLERANCES, _spans

    attenuator = isinstance(spec, AttenuatorSpecification)
    fields, tolerances = (ATTENUATOR_FIELDS, ATTENUATOR_TOLERANCES) if attenuator else (SPEC_FIELDS, TOLERANCES)

    manufacturer = spec.manufacturer_specification()
    if manufacturer is None:
        return []
    span = span or spec.nominal_range
    sentences: list[str] = []
    for key, attribute in fields.items():
        own, declared = getattr(spec, attribute), getattr(manufacturer, attribute)
        if own is None or spec.origin.get(key) not in ("equipo", "plantilla"):
            continue
        parameter, pattern = TOLERANCE_TEXTS[key]
        for low, high, value in _spans(own, span):
            if not (np.isfinite(low) and np.isfinite(high)) or (declared is not None and not _differs(declared, value, low, high)):
                continue
            number = f"{value:.2f}" if key.startswith("vswr") else f"{value:g}"
            sentence = TOLERANCE_SENTENCE.format(span=_span_text(low, high), value=pattern.format(number), parameter=the(parameter))
            if declared is None:  # the manufacturer does not declare it at all
                sentence = sentence.replace("distinta a la declarada por el fabricante", "no declarada por el fabricante")
            sentences.append(sentence)
    if span is not None:  # the additional tolerances of the template, on the extreme values
        for key, (parameter, unit) in tolerances.items():
            value = spec.tolerances.get(key, 0.0)
            if value:
                quantity = f"{value:g} %" if unit == "%" else f"{value:g} dB"
                sentences.append(TOLERANCE_SENTENCE.format(span=_span_text(span.start, span.stop), value=quantity, parameter=parameter))
    return sentences
