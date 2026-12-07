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

A directional coupler (0.18) writes its RF part in the format of the
specification files of the laboratory (those of ATN VNA Tools,
``--espec-acoplador``): frequencies in MHz, attenuations in positive dB and
VSWR as a ratio, each parameter a list of bands ``{f_mhz: [start, end],
min / max: value}`` inside the frequency range of the coupler::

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
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from calelektra.catalog.library import Library, dump_yaml
from calelektra.catalog.model import Category, Equipment, EquipmentModel, Eut
from calelektra.core.bands import BandValues, merge_limits
from calelektra.core.frequency import FrequencyRange
from calelektra.core.units import UnitError

COUPLER_CATEGORY = "acoplador"
# the RF part of the file of a coupler: its key → (field of the category, bound)
RF_KEYS = {
    "perdida_insercion": ("perdidas_insercion_max_db", "max"),
    "directividad": ("directividad_min_db", "min"),
    "aislamiento": ("aislamiento_min_db", "min"),
    "vswr_linea_principal": ("vswr_linea_principal_max", "max"),
    "vswr_puertos_acoplados": ("vswr_acoplados_max", "max"),
}

SPECIFICATION_FORMAT = "calelektra/especificaciones@0.3"
EXTRA_KEYS = ("rango_frecuencia",)


def specification_keys(category: Category) -> list[str]:
    """The fields of a category that are its specification: the range, the nominal values and «Especificación…»."""
    return [
        key
        for key, spec in category.fields.items()
        if key in EXTRA_KEYS or "nominal" in key or str(spec.group or "").startswith("Especificación")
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
    if category.id == COUPLER_CATEGORY:  # the RF part, in the format of the files of the laboratory
        span = _range(values.get("rango_frecuencia"))
        name = " ".join(part for part in (head.get("fabricante"), head.get("designacion")) if part) or str(item.id)
        document |= coupler_rf(values, span, name)
    else:
        document["especificaciones"] = values
    document["origen"] = origin
    if files:
        document["especificaciones_s"] = [spec.model_dump(by_alias=True, exclude_none=True) for spec in files]
    return document


def export_specifications(library: Library, item: Equipment | EquipmentModel, path: str | Path, today: date | None = None) -> Path:
    """Write the specifications of a model or an equipment to ``path`` (.yaml)."""
    target = Path(path)
    document = specifications_document(library, item, today)
    name = document.get("dispositivo") or document.get("equipo") or document.get("modelo")
    if document.get("categoria") != COUPLER_CATEGORY:
        dump_yaml(document, target, header=f"Especificaciones de {name} exportadas por CAL-ELEKTRA")
        return target
    head = {key: value for key, value in document.items() if key not in (*RF_ORDER, "origen")}
    rf = {key: document[key] for key in RF_ORDER if key in document}
    text = "".join(f"# {line}\n" for line in RF_HEADER.format(name=name).splitlines())
    text += yaml.safe_dump(head, sort_keys=False, allow_unicode=True, width=100) + "\n" + rf_text(rf) + "\n"
    text += yaml.safe_dump({"origen": document["origen"]}, sort_keys=False, allow_unicode=True, width=100)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


# ── the RF part of a directional coupler ────────────────────────────────────
RF_ORDER = ("dispositivo", "rango_mhz", "tolerancia_db", "acoplamiento", *RF_KEYS)
RF_HEADER = """Especificaciones de {name} exportadas por CAL-ELEKTRA.

- Frecuencias en MHz; acoplamiento, pérdida de inserción, directividad y aislamiento en dB con signo POSITIVO
  (atenuación), tal como las declara el fabricante. VSWR como relación (p.ej. 1.20 para 1.20:1).
- Cada parámetro es una lista de bandas {{f_mhz: [inicio, fin], min/max: valor}}. El valor es constante dentro de
  la banda y vale hasta su frecuencia final (si dos bandas se tocan, manda la primera). Fuera de las bandas no hay límite.
- Los parámetros que el fabricante no declara se omiten. El aislamiento, si no se da, es acoplamiento mínimo +
  directividad mínima.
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
    rf: dict[str, Any] = {"dispositivo": name}
    if span is not None:
        rf["rango_mhz"] = [_mhz(span.start), _mhz(span.stop)]
    rf["tolerancia_db"] = 0.0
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


def rf_text(rf: Mapping[str, Any]) -> str:
    """The RF part as the files of the laboratory write it: one band per line, in flow style."""
    lines = []
    for key in RF_ORDER:
        if key not in rf:
            continue
        value = rf[key]
        if key == "dispositivo":
            lines.append(f'dispositivo: "{value}"')
        elif key == "rango_mhz":
            lines.append(f"rango_mhz: [{value[0]}, {value[1]}]")
        elif key == "tolerancia_db":
            lines.append(f"tolerancia_db: {float(value):.1f}")
        else:
            lines.append("")
            lines.append(f"{key}:")
            for band in value:
                bounds = ", ".join(f"{bound}: {_number(band[bound])}" for bound in ("min", "max") if bound in band)
                lines.append(f"  - {{f_mhz: [{band['f_mhz'][0]}, {band['f_mhz'][1]}], {bounds}}}")
    return "\n".join(lines) + "\n"


def coupler_values_from_rf(data: Mapping[str, Any]) -> dict[str, Any]:
    """The fields of a model of coupler from a file of specifications in the format of the laboratory (``ValueError``).

    Each band ``[start, end]`` is kept up to its end; a gap between bands is a band without value; where bands
    overlap, the first one of the list rules (its end cuts the next one).
    """
    def bands_of(items: Any, bound: str) -> Any:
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
        from calelektra.core.units import format_frequency

        return [{"hasta": format_frequency(upper, decimal="."), "valor": value if math.isfinite(value) else None} for upper, value in bands]

    values: dict[str, Any] = {}
    span = data.get("rango_mhz")
    if isinstance(span, (list, tuple)) and len(span) == 2:
        from calelektra.core.units import format_frequency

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
