"""The specifications of a model, an equipment of the inventory or an EUT, exported to a YAML file.

What is exported is the specification of the category (the fields of its
groups «Especificación…», the frequency range and the nominal values), each
one as the library resolves it (the equipment → its model → its group) and
written as in the YAML of the library (``numero_bandas`` by bands), with where
it comes from (``origen``: equipo, eut, modelo, grupo or defecto). The files of
S-parameter specifications of a model are listed with their paths::

    formato: calelektra/especificaciones@0.3
    categoria: acoplador
    modelo: zgbdc35_93hp
    fabricante: Mini-Circuits
    designacion: ZGBDC35-93HP+
    exportado: 2026-12-07
    especificaciones:
      rango_frecuencia: [900 MHz, 9 GHz]
      acoplamiento_min_db:
        - { hasta: 1.05 GHz, valor: 33 }
        - { hasta: 9 GHz, valor: 31 }
      …
    origen: { rango_frecuencia: grupo, acoplamiento_min_db: modelo, … }

Every equipment (0.20; a directional coupler since 0.18) writes its
specification in the format of the specification files of the laboratory
(those of ATN VNA Tools, ``--espec-acoplador``): frequencies in MHz,
attenuations in positive dB and VSWR as a ratio, each parameter a list of
bands ``{f_mhz: [start, end], min / max / valor: value}`` inside the frequency
range of the equipment; the values that are not by bands (a coefficient, a
unit) as they are. A coupler::

    dispositivo: "Mini-Circuits ZGBDC35-93HP+"
    rango_mhz: [900, 9000]
    tolerancia_db: 0.0
    acoplamiento:
      - {f_mhz: [900, 1050], min: 33.0, max: 37.5}
      - {f_mhz: [1050, 8000], min: 31.0, max: 37.5}
      - {f_mhz: [8000, 9000], min: 31.0, max: 37.0}
    perdida_insercion:
      - {f_mhz: [900, 900], max: 0.2}
      - {f_mhz: [900, 6000], max: 0.25}
      …
    vswr_linea_principal:
      - {f_mhz: [900, 9000], max: 1.5}
    vswr_puertos_acoplados:
      - {f_mhz: [900, 6000], max: 1.43}
      - {f_mhz: [6000, 9000], max: 1.5}

Each band is kept up to its upper frequency: where two bands touch, the first
one gives the value at that frequency (that of the file of the laboratory). The
coupling of a nominal ± tolerance is written as its minimum and maximum.
:func:`coupler_values_from_rf` reads such a file back as the fields of a model.

An attenuator (``attenuator_rf``) writes its nominal attenuation (and the
frequency where the datasheet gives it), the window of its tolerances
(``atenuacion``, min / max), its flatness (``planitud``, ± in each band) and its
VSWR; :func:`attenuator_values_from_rf` reads it back. Any other category
(``generic_rf``): each field of its specification by bands as a list of bands
(``max`` for a maximum or a VSWR, ``min`` for a minimum, ``valor`` otherwise).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from calelektra.catalog.library import Library
from calelektra.catalog.model import Category, Equipment, EquipmentModel, Eut
from calelektra.core.bands import BandValues, merge_limits
from calelektra.core.frequency import FrequencyRange
from calelektra.core.units import UnitError, format_frequency, parse_frequency

COUPLER_CATEGORY = "acoplador"
ATTENUATOR_CATEGORY = "atenuador"
# the RF part of the file of a coupler: its key → (field of the category, bound)
RF_KEYS = {
    "perdida_insercion": ("perdidas_insercion_max_db", "max"),
    "directividad": ("directividad_min_db", "min"),
    "aislamiento": ("aislamiento_min_db", "min"),
    "vswr_linea_principal": ("vswr_linea_principal_max", "max"),
    "vswr_puertos_acoplados": ("vswr_acoplados_max", "max"),
}

SPECIFICATION_FORMAT = "calelektra/especificaciones@0.3"
# the range, and the data of the datasheet that enter the evaluation (the temperature of an attenuator, 0.20)
EXTRA_KEYS = ("rango_frecuencia", "temperatura_funcionamiento_c", "temperatura_referencia_c", "coeficiente_temperatura_db_db_c")


def specification_keys(category: Category) -> list[str]:
    """The fields of a category that are its specification: the range, the nominal values, «Especificación…» and the
    values by bands (the VSWR of the connectors of a cable); not the data of the simulation (``en_formulario: false``)."""
    return [
        key
        for key, spec in category.fields.items()
        if spec.in_form
        and (key in EXTRA_KEYS or "nominal" in key or spec.type == "numero_bandas" or str(spec.group or "").startswith("Especificación"))
    ]


def _layers(library: Library, item: Equipment | EquipmentModel) -> list[tuple[str, dict[str, Any]]]:
    if isinstance(item, EquipmentModel):
        group = library.group_of(item)
        return [("modelo", item.values), ("grupo", group.values if group else {})]
    model = library.model_of(item)
    group = library.group_of(item)
    unit = "eut" if isinstance(item, Eut) else "equipo"
    return [(unit, item.values), ("modelo", model.values if model else {}), ("grupo", group.values if group else {})]


def specifications_document(library: Library, item: Equipment | EquipmentModel, today: date | None = None) -> dict[str, Any]:
    """The document of the specifications of a model or an equipment (``ValueError`` without category)."""
    if isinstance(item, EquipmentModel):
        category = library.categories.get(item.category)
        resolved = library.model_fields(item)
        head: dict[str, Any] = {"modelo": item.id, "fabricante": item.manufacturer, "designacion": item.designation}
        if item.group_id:
            head["grupo"] = item.group_id
        files = list(item.s_specifications)
    else:
        category = library.category_of(item)
        resolved = library.fields_of(item)
        manufacturer, designation, _shown = library.identity_of(item)
        head = {"equipo": item.id}
        for key, value in (("referencia", item.reference), ("numero_serie", item.serial_number), ("modelo", item.model_id)):
            if value:
                head[key] = value
        head |= {"fabricante": manufacturer or None, "designacion": designation or None}
        model = library.model_of(item)
        files = list(getattr(item, "s_specifications", []) or []) + (list(model.s_specifications) if model else [])
    if category is None:
        raise ValueError("No se sabe su categoría: no tiene especificaciones")
    layers = dict(_layers(library, item))
    values: dict[str, Any] = {}
    origin: dict[str, str] = {}
    for key in specification_keys(category):
        field = resolved.get(key)
        if field is None or field.value is None or field.source is None:
            continue
        raw = layers.get(field.source, {}).get(key) if field.source != "defecto" else category.fields[key].default
        values[key] = raw if raw is not None else str(field.text)
        origin[key] = field.source
    document: dict[str, Any] = {"formato": SPECIFICATION_FORMAT, "categoria": category.id}
    document |= {key: value for key, value in head.items() if value}
    document["exportado"] = (today or date.today()).isoformat()
    # the specification, in the format of the files of the laboratory (all the categories since 0.20)
    span = _range(values.get("rango_frecuencia"))
    name = " ".join(part for part in (head.get("fabricante"), head.get("designacion")) if part) or str(item.id)
    if category.id == COUPLER_CATEGORY:
        document |= coupler_rf(values, span, name)
    elif category.id == ATTENUATOR_CATEGORY:
        document |= attenuator_rf(values, span, name)
    else:
        document |= generic_rf(values, span, name, category)
    document["origen"] = origin
    if files:
        document["especificaciones_s"] = [spec.model_dump(by_alias=True, exclude_none=True) for spec in files]
    return document


def export_specifications(library: Library, item: Equipment | EquipmentModel, path: str | Path, today: date | None = None) -> Path:
    """Write the specifications of a model or an equipment to ``path`` (.yaml), in the format of the laboratory."""
    target = Path(path)
    document = specifications_document(library, item, today)
    name = document.get("dispositivo") or document.get("equipo") or document.get("modelo")
    head = {key: value for key, value in document.items() if key in HEAD_KEYS}
    tail = {key: document[key] for key in ("origen", "especificaciones_s") if key in document}
    rf = {key: value for key, value in document.items() if key not in HEAD_KEYS and key not in tail}
    header = RF_HEADER if document.get("categoria") == COUPLER_CATEGORY else GENERIC_HEADER
    text = "".join(f"# {line}\n" for line in header.format(name=name).splitlines())
    text += yaml.safe_dump(head, sort_keys=False, allow_unicode=True, width=100) + "\n" + rf_text(rf) + "\n"
    text += yaml.safe_dump(tail, sort_keys=False, allow_unicode=True, width=100)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


# ── the format of the files of specifications of the laboratory ─────────────
HEAD_KEYS = ("formato", "categoria", "equipo", "referencia", "numero_serie", "modelo", "fabricante", "designacion", "grupo", "exportado")
RF_ORDER = ("dispositivo", "rango_mhz", "tolerancia_db", "acoplamiento", *RF_KEYS)
RF_HEADER = """Especificaciones de {name} exportadas por CAL-ELEKTRA.

- Frecuencias en MHz; acoplamiento, pérdida de inserción, directividad y aislamiento en dB con signo POSITIVO
  (atenuación), tal como las declara el fabricante. VSWR como relación (p.ej. 1.20 para 1.20:1).
- Cada parámetro es una lista de bandas {{f_mhz: [inicio, fin], min/max: valor}}. El valor es constante dentro de
  la banda y vale hasta su frecuencia final (si dos bandas se tocan, manda la primera). Fuera de las bandas no hay límite.
- Los parámetros que el fabricante no declara se omiten. El aislamiento, si no se da, es acoplamiento mínimo +
  directividad mínima.
- tolerancia_db: tolerancia adicional; la da la plantilla de ensayo de CAL-ELEKTRA, no la especificación (0)."""
GENERIC_HEADER = """Especificaciones de {name} exportadas por CAL-ELEKTRA.

- Frecuencias en MHz; atenuaciones en dB con signo POSITIVO, tal como las declara el fabricante. VSWR como relación
  (p.ej. 1.20 para 1.20:1).
- Cada parámetro por bandas es una lista {{f_mhz: [inicio, fin], min/max/valor: valor}}: max un máximo (o un VSWR), min
  un mínimo, valor otro dato. El valor es constante dentro de la banda y vale hasta su frecuencia final (si dos bandas
  se tocan, manda la primera). Fuera de las bandas no hay límite. Los datos que no van por bandas, tal cual.
- Atenuador: atenuacion es la ventana de la nominal con sus tolerancias; planitud, la de cada banda (±), que se suma a
  esa ventana.
- tolerancia_db: tolerancia adicional; la da la plantilla de ensayo de CAL-ELEKTRA, no la especificación (0)."""


def _range(value: Any) -> FrequencyRange | None:
    try:
        return FrequencyRange.parse(value) if value is not None else None
    except (UnitError, ValueError, TypeError):
        return None


def _mhz(value: float) -> float | int:
    number = round(value / 1e6, 6)
    return int(number) if number.is_integer() else number


def _bands(value: Any) -> BandValues | None:
    if value in (None, ""):
        return None
    try:
        return BandValues.parse(value)
    except ValueError:
        return None


def _pieces(bands: BandValues, span: FrequencyRange | None) -> list[tuple[float, float, float]]:
    from calelektra.procedures.coupler import _spans

    return [(low, high, value) for low, high, value in _spans(bands, span) if math.isfinite(low) and math.isfinite(high)]


def coupler_rf(values: Mapping[str, Any], span: FrequencyRange | None, name: str) -> dict[str, Any]:
    """The RF part of the specifications of a coupler, in the format of the files of the laboratory."""
    rf = _head_rf(span, name)
    low, high = _bands(values.get("acoplamiento_min_db")), _bands(values.get("acoplamiento_max_db"))
    tolerance, nominal = _bands(values.get("tolerancia_acoplamiento_db")), values.get("acoplamiento_nominal_db")
    if low is None and high is None and tolerance is not None and nominal is not None:
        low, high = tolerance.map(lambda t: float(nominal) - t), tolerance.map(lambda t: float(nominal) + t)
    coupling = []
    if low is not None or high is not None:
        edges = sorted(set(merge_limits(low, high)))
        whole = span or FrequencyRange(min(edges, default=0.0), max(edges, default=0.0))
        uppers = sorted({edge for edge in edges if whole.start <= edge <= whole.stop} | {whole.stop})
        previous = whole.start
        for upper in uppers:
            if upper <= previous and not (upper == whole.start and upper in edges):
                continue  # a band that only reaches the start of the range is kept: it gives the value there
            band: dict[str, Any] = {"f_mhz": [_mhz(previous), _mhz(upper)]}
            for key, bands in (("min", low), ("max", high)):
                value = float(bands.at([upper])[0]) if bands is not None else math.nan
                if math.isfinite(value):
                    band[key] = value
            if len(band) > 1:
                coupling.append(band)
            previous = upper
    if coupling:
        rf["acoplamiento"] = _joined(coupling)
    for key, (field, bound) in RF_KEYS.items():
        bands = _bands(values.get(field))
        if bands is None:
            continue
        found = [{"f_mhz": [_mhz(a), _mhz(b)], bound: value} for a, b, value in _pieces(bands, span)]
        if found:
            rf[key] = found
    return rf


def _joined(bands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Consecutive bands with the same values, joined."""
    joined: list[dict[str, Any]] = []
    for band in bands:
        last = joined[-1] if joined else None
        same = last is not None and {k: v for k, v in last.items() if k != "f_mhz"} == {k: v for k, v in band.items() if k != "f_mhz"}
        if same and last["f_mhz"][1] == band["f_mhz"][0] and last["f_mhz"][0] != last["f_mhz"][1]:
            last["f_mhz"] = [last["f_mhz"][0], band["f_mhz"][1]]
        else:
            joined.append(band)
    return joined


def _number(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) and not float(value).is_integer() else (f"{float(value):.1f}" if isinstance(value, float) else str(value))


def is_band_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(item, Mapping) and "f_mhz" in item for item in value)


def rf_text(rf: Mapping[str, Any]) -> str:
    """The RF part as the files of the laboratory write it: one band per line, in flow style; other data as they are."""
    lines = []
    ordered = [key for key in RF_ORDER if key in rf] + [key for key in rf if key not in RF_ORDER]
    for key in ordered:
        value = rf[key]
        if key == "dispositivo":
            lines.append(f'dispositivo: "{value}"')
        elif key == "rango_mhz":
            lines.append(f"rango_mhz: [{value[0]}, {value[1]}]")
        elif key == "tolerancia_db":
            lines.append(f"tolerancia_db: {float(value):.1f}")
        elif is_band_list(value):
            lines.append("")
            lines.append(f"{key}:")
            for band in value:
                bounds = ", ".join(f"{bound}: {_number(band[bound])}" for bound in ("min", "max", "valor") if bound in band)
                lines.append(f"  - {{f_mhz: [{band['f_mhz'][0]}, {band['f_mhz'][1]}], {bounds}}}")
        else:
            if lines and lines[-1].startswith("  - {f_mhz"):
                lines.append("")  # after a list of bands
            lines.append(_plain(key, value))
    return "\n".join(lines) + "\n"


def _plain(key: str, value: Any) -> str:
    """A datum that is not by bands: ``clave: valor``, a list in flow style (``[-45, 100]``)."""
    if isinstance(value, (list, tuple)) and all(not isinstance(item, (list, tuple, Mapping)) for item in value):
        text = yaml.safe_dump(list(value), default_flow_style=True, allow_unicode=True, width=1000).strip()
        return f"{key}: {text}"
    return yaml.safe_dump({key: value}, sort_keys=False, allow_unicode=True, width=100, default_flow_style=False).rstrip()


def _band_list(bands: BandValues, span: FrequencyRange | None, bound: str) -> list[dict[str, Any]]:
    """The bands of a value inside ``span``, as the files of the laboratory: ``{f_mhz: [a, b], <bound>: value}``."""
    return _joined([{"f_mhz": [_mhz(low), _mhz(high)], bound: value} for low, high, value in _pieces(bands, span)])


def _head_rf(span: FrequencyRange | None, name: str) -> dict[str, Any]:
    rf: dict[str, Any] = {"dispositivo": name}
    if span is not None:
        rf["rango_mhz"] = [_mhz(span.start), _mhz(span.stop)]
    rf["tolerancia_db"] = 0.0
    return rf


def attenuator_rf(values: Mapping[str, Any], span: FrequencyRange | None, name: str) -> dict[str, Any]:
    """The specification of an attenuator in the format of the files of the laboratory: its nominal attenuation, the
    window of its tolerances, its flatness and its VSWR."""
    rf = _head_rf(span, name)
    nominal = values.get("atenuacion_nominal_db")
    if nominal is not None:
        rf["atenuacion_nominal_db"] = float(nominal)
    frequency = values.get("frecuencia_atenuacion_nominal")
    if frequency not in (None, ""):
        try:
            rf["frecuencia_nominal_mhz"] = _mhz(parse_frequency(frequency))
        except (UnitError, ValueError):
            pass
    below, above = _bands(values.get("tolerancia_atenuacion_inferior_db")), _bands(values.get("tolerancia_atenuacion_superior_db"))
    below, above = below or above, above or below
    if nominal is not None and below is not None and above is not None:
        edges = sorted(set(below.limits) | set(above.limits))
        whole = span or FrequencyRange(0.0, max(edges, default=0.0))
        uppers = sorted({edge for edge in edges if whole.start < edge <= whole.stop} | {whole.stop})
        window, previous = [], whole.start
        for upper in uppers:
            minus, plus = float(below.at([upper])[0]), float(above.at([upper])[0])
            if math.isfinite(minus) and math.isfinite(plus):
                window.append({"f_mhz": [_mhz(previous), _mhz(upper)], "min": round(float(nominal) - minus, 6), "max": round(float(nominal) + plus, 6)})
            previous = upper
        if window:
            rf["atenuacion"] = _joined(window)
    for key, field, bound in (("planitud", "planitud_max_db", "max"), ("vswr", "vswr_max", "max")):
        bands = _bands(values.get(field))
        if bands is not None:
            found = _band_list(bands, span, bound)
            if found:
                rf[key] = found
    for key, value in values.items():  # the other data (impedance, temperatures, coefficient), as they are
        if key not in ATTENUATOR_RF_FIELDS and value is not None:
            rf[key] = value
    return rf


# the data of the datasheet of an attenuator that a file of specifications can bring back
ATTENUATOR_DATA = ("impedancia_nominal_ohm", "temperatura_funcionamiento_c", "temperatura_referencia_c", "coeficiente_temperatura_db_db_c")
# the fields of an attenuator that its specification writes in the format of the laboratory
ATTENUATOR_RF_FIELDS = (
    "rango_frecuencia",
    "atenuacion_nominal_db",
    "frecuencia_atenuacion_nominal",
    "tolerancia_atenuacion_inferior_db",
    "tolerancia_atenuacion_superior_db",
    "planitud_max_db",
    "vswr_max",
)


def _bound_of(key: str) -> str:
    """The bound of a value by bands of a category: a maximum (or a VSWR), a minimum or another datum."""
    if "_max" in key or key.endswith("max") or key.startswith("vswr"):
        return "max"
    if "_min" in key or key.endswith("min"):
        return "min"
    return "valor"


def generic_rf(values: Mapping[str, Any], span: FrequencyRange | None, name: str, category: Category) -> dict[str, Any]:
    """The specification of any category in the format of the files of the laboratory: its fields by bands as band
    lists, the others as they are."""
    rf = _head_rf(span, name)
    for key, value in values.items():
        if key == "rango_frecuencia" or value is None:
            continue
        spec = category.fields.get(key)
        bands = _bands(value) if spec is not None and spec.type == "numero_bandas" else None
        found = _band_list(bands, span, _bound_of(key)) if bands is not None else []
        if found:
            rf[key] = found
        elif bands is None or bands.is_single:  # a datum, or one value without a range of frequencies
            rf[key] = value
    return rf


def attenuator_values_from_rf(data: Mapping[str, Any]) -> dict[str, Any]:
    """The fields of a model of attenuator from a file of specifications in the format of the laboratory (``ValueError``):
    the tolerances are those of the window around the nominal attenuation."""
    nominal = data.get("atenuacion_nominal_db")
    window = data.get("atenuacion") or []
    if nominal is None and window:
        raise ValueError("el fichero da la ventana de la atenuación pero no su nominal (atenuacion_nominal_db)")
    values: dict[str, Any] = {}
    span = data.get("rango_mhz")
    if isinstance(span, (list, tuple)) and len(span) == 2:
        values["rango_frecuencia"] = [format_frequency(float(span[0]) * 1e6, decimal="."), format_frequency(float(span[1]) * 1e6, decimal=".")]
    if nominal is not None:
        values["atenuacion_nominal_db"] = float(nominal)
    if data.get("frecuencia_nominal_mhz") is not None:
        values["frecuencia_atenuacion_nominal"] = format_frequency(float(data["frecuencia_nominal_mhz"]) * 1e6, decimal=".")
    if window:
        below = [{**item, "max": round(float(nominal) - float(item["min"]), 6)} for item in window if "min" in item]
        above = [{**item, "max": round(float(item["max"]) - float(nominal), 6)} for item in window if "max" in item]
        for field, items in (("tolerancia_atenuacion_inferior_db", below), ("tolerancia_atenuacion_superior_db", above)):
            found = _rf_bands(items, "max")
            if found is not None:
                values[field] = found
    for key, field in (("planitud", "planitud_max_db"), ("vswr", "vswr_max")):
        found = _rf_bands(data.get(key), "max")
        if found is not None:
            values[field] = found
    for key in ATTENUATOR_DATA:  # the data of the datasheet that the file brings
        if data.get(key) is not None:
            values[key] = data[key]
    if not any(key in values for key in ("tolerancia_atenuacion_inferior_db", "vswr_max", "planitud_max_db")):
        raise ValueError("el fichero no tiene especificaciones de atenuador (atenuacion, planitud, vswr)")
    return values


def _rf_bands(items: Any, bound: str) -> Any:
    """A list of bands of the files of the laboratory as the value of a field (a number or bands with «hasta»).

    Each band ``[start, end]`` is kept up to its end; a gap between bands is a band without value; where bands
    overlap, the first one of the list rules (its end cuts the next one).
    """
    rows = []
    for item in items or []:
        if not isinstance(item, Mapping) or bound not in item:
            continue
        try:
            start, end = (float(x) * 1e6 for x in item["f_mhz"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"banda no válida: {item!r}") from exc
        rows.append((start, end, float(item[bound])))
    if not rows:
        return None
    bands: list[tuple[float, float]] = []
    covered = None
    for start, end, value in rows:
        if covered is not None and end <= covered:
            continue  # inside the previous ones: the first rules
        if covered is not None and start > covered:
            bands.append((start, math.nan))  # a gap: not declared there
        if bands and bands[-1][1] == value:
            bands[-1] = (end, value)  # the same value: the band goes on
        else:
            bands.append((end, value))
        covered = end
    if len(bands) == 1:
        return bands[0][1]
    return [{"hasta": format_frequency(upper, decimal="."), "valor": value if math.isfinite(value) else None} for upper, value in bands]


def coupler_values_from_rf(data: Mapping[str, Any]) -> dict[str, Any]:
    """The fields of a model of coupler from a file of specifications in the format of the laboratory (``ValueError``)."""
    bands_of = _rf_bands
    values: dict[str, Any] = {}
    span = data.get("rango_mhz")
    if isinstance(span, (list, tuple)) and len(span) == 2:
        values["rango_frecuencia"] = [format_frequency(float(span[0]) * 1e6, decimal="."), format_frequency(float(span[1]) * 1e6, decimal=".")]
    coupling = data.get("acoplamiento") or []
    for bound, field in (("min", "acoplamiento_min_db"), ("max", "acoplamiento_max_db")):
        found = bands_of(coupling, bound)
        if found is not None:
            values[field] = found
    for key, (field, bound) in RF_KEYS.items():
        found = bands_of(data.get(key), bound)
        if found is not None:
            values[field] = found
    if not any(key in values for key in ("acoplamiento_min_db", "acoplamiento_max_db", *(field for field, _ in RF_KEYS.values()))):
        raise ValueError("el fichero no tiene especificaciones de acoplador (acoplamiento, perdida_insercion, directividad…)")
    return values
