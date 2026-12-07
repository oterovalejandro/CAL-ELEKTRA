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
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from calelektra.catalog.library import Library, dump_yaml
from calelektra.catalog.model import Category, Equipment, EquipmentModel, Eut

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
    document["especificaciones"] = values
    document["origen"] = origin
    if files:
        document["especificaciones_s"] = [spec.model_dump(by_alias=True, exclude_none=True) for spec in files]
    return document


def export_specifications(library: Library, item: Equipment | EquipmentModel, path: str | Path, today: date | None = None) -> Path:
    """Write the specifications of a model or an equipment to ``path`` (.yaml)."""
    target = Path(path)
    document = specifications_document(library, item, today)
    name = document.get("equipo") or document.get("modelo")
    dump_yaml(document, target, header=f"Especificaciones de {name} exportadas por CAL-ELEKTRA")
    return target
