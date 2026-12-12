"""File-based library: the catalogue, hardware setups, procedures and test records.

Folder layout under the library root::

    catalogo/categorias/*.yaml          categories (typed fields, ports)
    catalogo/grupos/*.yaml              groups of models (cable families, LISN standards, couplers by range)
    catalogo/modelos/*.yaml             equipment models
    catalogo/equipos/*.yaml             physical equipment of the laboratory (inventory)
    catalogo/especificaciones/          specification files of the models: S2P/S1P for pass / fail
                                        (``especificaciones_s``) and datasheet/uncertainty YAML (stored)
    catalogo/datos_s/*.sNp              S-parameter files referenced by equipment
    catalogo/patrones/<kit>/*           data of the standards of the calibration kits (.sdatb, .sNp)
    catalogo/incertidumbres/*.yaml      uncertainty data files of the VNA units (``incertidumbre`` of the
                                        equipment): datasheet, certificate, trace noise, temperature…
    hardware_setups/plantillas/*.yaml   generic hardware setup templates
    hardware_setups/configurados/*.yaml configured setups (equipment and frequency points)
    hardware_setups/listas/*.csv        frequency lists of the setups
    procedimientos/*.yaml               test templates (a group + acceptance criteria + how to measure)
    servicios/<LE>/eut.yaml             equipment under calibration (outside the inventory), by LE reference
    servicios/<LE>/<AAAA_MM>/           its services: servicio.yaml, ensayos/, certificado/ (``services/``)
    ensayos/[carpetas/]<id>/ensayo.yaml tests outside the services, in folders chosen by the user, with
                                        their files (ensayos/carpetas.yaml lists test folders outside the library)
"""

from __future__ import annotations

import hashlib
import re
import shutil
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, TypeVar

import numpy as np
import yaml
from pydantic import BaseModel, ValidationError

from calelektra.catalog.fields import ResolvedField, missing_required, validate_values
from calelektra.catalog.model import (
    Calibration,
    Category,
    Equipment,
    EquipmentGroup,
    EquipmentModel,
    Eut,
    PortDef,
    SpecFile,
    parse_format,
    resolved_fields,
)
from calelektra.core.connectors import GENDERS, Connector
from calelektra.core.frequency import FrequencyRange, intersect_all
from calelektra.core.issues import Issue, Severity
from calelektra.core.touchstone import Touchstone, TouchstoneError, read_touchstone
from calelektra.core.units import UnitError
from calelektra.kits.calibration import StandardDeviations, standard_deviations
from calelektra.kits.contribution import FLAT, CalibrationStandards, calibration_standards
from calelektra.kits.model import KitError, RealValues
from calelektra.kits.standards import (
    DEFAULT_POINTS,
    KitSettings,
    ResolvedStandard,
    export_sdatb,
    kit_frequencies,
    resolve_standards,
    select_ports,
    standard_data,
)
from calelektra.procedures.model import ProcedureTemplate
from calelektra.procedures.record import RECORD_FILE, TestRecord
from calelektra.procedures.limitations import limitations_of
from calelektra.sdata.files import load_sparam_data
from calelektra.sdata.model import SParamData
from calelektra.sdata.unclib import SDataError
from calelektra.services.model import (
    EUT_FILE,
    SERVICE_FILE,
    SERVICES_FOLDER,
    Service,
    document_reference,
    period_of,
)
from calelektra.setups.model import SETUP_FORMAT_VERSION, ConfiguredSetup, SetupTemplate
from calelektra.uncertainty.engine import UncertaintyCalculationError, UncertaintyEngine

FOLDERS = {
    "categoria": Path("catalogo/categorias"),
    "grupo": Path("catalogo/grupos"),
    "modelo": Path("catalogo/modelos"),
    "equipo": Path("catalogo/equipos"),
    "especificaciones": Path("catalogo/especificaciones"),
    "plantilla_setup": Path("hardware_setups/plantillas"),
    "setup": Path("hardware_setups/configurados"),
    "procedimiento": Path("procedimientos"),
}
S_PARAMETER_FOLDER = Path("catalogo/datos_s")
STANDARDS_FOLDER = Path("catalogo/patrones")
OSM_TYPES = frozenset({"abierto", "cortocircuito", "carga"})  # the standards of a gender that a kit needs to calibrate a port
UNCERTAINTY_FOLDER = Path("catalogo/incertidumbres")
LIST_FOLDER = Path("hardware_setups/listas")
TESTS_FOLDER = Path("ensayos")
TEST_ROOTS_FILE = "carpetas.yaml"  # external test folders (inside ensayos/)
# oldest format version that can be read, per kind (0.4: hardware setups with paths per VNA port)
MIN_FORMAT_VERSIONS = {"plantilla_setup": SETUP_FORMAT_VERSION, "setup": SETUP_FORMAT_VERSION}

T = TypeVar("T", bound=BaseModel)
CABLE_CATEGORY = "cable_coaxial"  # since 0.15: the cables of the setups and those calibrated (``cable`` and ``cable_medida`` before)
INTERVAL_MONTHS = {"mensual": 1, "trimestral": 3, "semestral": 6, "anual": 12, "bienal": 24, "trienal": 36}


def _add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    for last in (31, 30, 29, 28):
        try:
            return day.replace(year=year, month=month, day=min(day.day, last))
        except ValueError:
            continue
    return day


@dataclass
class EquipmentRange:
    """Frequency range of an equipment and where each limit comes from."""

    range: FrequencyRange | None
    sources: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)


class LibraryError(ValueError):
    pass


def validation_message(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors():
        location = ".".join(str(item) for item in error["loc"])
        parts.append(f"{location}: {error['msg']}")
    return "; ".join(parts)


def _version_tuple(text: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in text.split("."))
    except ValueError:
        return (0,)


def dump_yaml(data: dict[str, Any], path: Path, header: str | None = None) -> None:
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
    if header:
        text = "".join(f"# {line}\n" for line in header.splitlines()) + text
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class Library:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.categories: dict[str, Category] = {}
        self._category_aliases: dict[str, str] = {}  # replaced category → the one that replaces it
        self.groups: dict[str, EquipmentGroup] = {}
        self.models: dict[str, EquipmentModel] = {}
        self.equipment: dict[str, Equipment] = {}  # the inventory: the equipment of the laboratory
        self.euts: dict[str, Eut] = {}  # equipment under calibration, by LE reference (servicios/)
        self.services: dict[str, Service] = {}  # by the reference of their document
        self.templates: dict[str, SetupTemplate] = {}
        self.setups: dict[str, ConfiguredSetup] = {}
        self.procedures: dict[str, ProcedureTemplate] = {}
        self.specification_files: list[Path] = []
        self.load_issues: list[Issue] = []
        self._touchstone_cache: dict[Path, tuple[float, Touchstone]] = {}
        self._uncertainty_cache: dict[Path, tuple[float, UncertaintyEngine]] = {}
        self._standard_cache: dict[Path, tuple[float, SParamData]] = {}

    # ── loading ────────────────────────────────────────────────────────────
    @classmethod
    def load(cls, root: str | Path) -> "Library":
        library = cls(root)
        library.reload()
        return library

    def reload(self) -> None:
        if not self.root.is_dir():
            raise LibraryError(f"La biblioteca {self.root} no existe")
        self.load_issues = []
        self._touchstone_cache.clear()
        self._uncertainty_cache.clear()
        self._standard_cache.clear()
        self.categories = self._load_kind("categoria", Category)
        self.groups = self._load_kind("grupo", EquipmentGroup)
        self.models = self._load_kind("modelo", EquipmentModel)
        self.equipment = self._load_kind("equipo", Equipment)
        self._load_services()
        self.templates = self._load_kind("plantilla_setup", SetupTemplate)
        self.setups = self._load_kind("setup", ConfiguredSetup)
        self.procedures = self._load_kind("procedimiento", ProcedureTemplate)
        self.specification_files = sorted((self.root / FOLDERS["especificaciones"]).glob("*.yaml"))
        self._apply_category_changes()
        self._check_coupler_category()
        self._check_probe_category()
        self._check_antenna_category()
        self._check_lisn_category()
        self._cross_check()

    def _check_coupler_category(self) -> None:
        """A category ``acoplador`` older than the program: what it cannot do, and how to bring it up to date."""
        from calelektra.catalog.migration import coupler_category_outdated

        template = self.templates.get("acoplador_4p")
        if template is not None and any(role in template.roles for role in ("carga_1", "carga_2")):
            self._issue(
                Severity.WARNING,
                "plantilla_setup.anterior",
                f"La plantilla de setup «{template.name}» es antigua: termina los puertos libres del acoplador con cargas del "
                "setup y no con las del kit de calibración. Actualícela con «python tools/migrar_acopladores.py <biblioteca>» "
                "(docs/20 §9).",
                template.source_path,
            )
        spec_keys = {
            "acoplamiento_min_db", "acoplamiento_max_db", "tolerancia_acoplamiento_db", "perdidas_insercion_max_db",
            "directividad_min_db", "aislamiento_min_db", "vswr_linea_principal_max", "vswr_acoplados_max",
        }  # fmt: skip
        for procedure in self.procedures.values():
            given = sorted(key for key, value in procedure.coupler_criteria.items() if key in spec_keys and value is not None)
            if given:
                self._issue(
                    Severity.WARNING,
                    "plantilla.criterios",
                    f"Plantilla de ensayo «{procedure.id}»: da valores de la especificación del acoplador ({', '.join(given)}); desde "
                    "0.18 solo da tolerancias adicionales y no se usan. «python tools/migrar_acopladores.py <biblioteca>» los "
                    "pasa a los modelos de su grupo (docs/20 §9).",
                    procedure.source_path,
                )
        category = self.categories.get("acoplador")
        why = coupler_category_outdated(category) if category is not None else None
        if why:
            self._issue(
                Severity.WARNING,
                "categoria.anterior",
                f"La categoría «{category.name}» de la biblioteca es antigua: {why}. Actualícela con "
                "«python tools/migrar_acopladores.py <biblioteca>» (docs/20 §9).",
                category.source_path,
            )

    def _check_lisn_category(self) -> None:
        """A category ``lisn`` of before 0.24 (not grouped by standard): how to bring it up to date."""
        from calelektra.catalog.migration import lisn_category_outdated

        category = self.categories.get("lisn")
        why = lisn_category_outdated(category)
        if why:
            self._issue(
                Severity.WARNING,
                "categoria.anterior",
                f"La categoría «{category.name}» de la biblioteca es antigua: {why}. Actualícela con "
                "«python tools/migrar_lisn.py <biblioteca>» (docs/25 §8).",
                category.source_path,
            )

    def _check_antenna_category(self) -> None:
        """A category ``antena`` of before 0.23.2 (its models not grouped by type): how to bring it up to date."""
        from calelektra.catalog.migration import antenna_category_outdated

        category = self.categories.get("antena")
        why = antenna_category_outdated(category)
        if why:
            self._issue(
                Severity.WARNING,
                "categoria.anterior",
                f"La categoría «{category.name}» de la biblioteca es antigua: {why}. Actualícela con "
                "«python tools/migrar_antenas.py <biblioteca>» (docs/24 §3).",
                category.source_path,
            )

    def _check_probe_category(self) -> None:
        """A category ``sonda_corriente`` of 0.21, or a test template with the factor I/V: how to bring them up to date."""
        from calelektra.catalog.migration import probe_category_outdated

        category = self.categories.get("sonda_corriente")
        why = probe_category_outdated(category) if category is not None else None
        if why:
            self._issue(
                Severity.WARNING,
                "categoria.anterior",
                f"La categoría «{category.name}» de la biblioteca es antigua: {why}. Actualícela con "
                "«python tools/anadir_sondas.py <biblioteca>» (docs/22 §11).",
                category.source_path,
            )
        for procedure in self.procedures.values():
            if str(procedure.probe_criteria.get("factor") or "").strip().upper() == "I/V":
                self._issue(
                    Severity.WARNING,
                    "plantilla.criterios",
                    f"Plantilla de ensayo «{procedure.id}»: pide el factor I/V; desde 0.22 el factor de las sondas es siempre V/I "
                    "(«python tools/anadir_sondas.py <biblioteca>» lo quita de la plantilla).",
                    procedure.source_path,
                )

    # ── categories that replace others, obsolete fields, fields moved to the units ──
    def category_id(self, category_id: str) -> str:
        """The category a stored id stands for: a replaced one (``cable``, ``cable_medida``) is read as the one that
        replaces it (``cable_coaxial``); in a library from before it, ``cable_coaxial`` is read as ``cable_medida``."""
        if category_id in self.categories:
            return category_id
        if category_id in self._category_aliases:
            return self._category_aliases[category_id]
        if category_id == CABLE_CATEGORY and "cable_medida" in self.categories:
            return "cable_medida"
        return category_id

    def _category_ids(self, ids: list[str]) -> list[str]:
        return list(dict.fromkeys(self.category_id(item) for item in ids))

    def _apply_category_changes(self) -> None:
        """What changed in the categories, applied to what was stored with the old ones (``docs/19``)."""
        self._category_aliases = {}
        for category in self.categories.values():
            for old in category.replaces:
                self._category_aliases[old] = category.id
        for old, new in self._category_aliases.items():
            replaced = self.categories.pop(old, None)
            if replaced is not None:
                self._issue(
                    Severity.WARNING,
                    "categoria.sustituida",
                    f"La categoría «{replaced.name}» ({old}) la sustituye «{self.categories[new].name}»: se ignora su fichero",
                    replaced.source_path,
                )
        for item in [*self.groups.values(), *self.models.values()]:
            item.category = self.category_id(item.category)
        for template in self.templates.values():
            for role in template.roles.values():
                role.categories = self._category_ids(role.categories)
            for path in template.paths.values():
                path.categories = self._category_ids(path.categories)
        # obsolete fields are dropped (and so are not written again)
        for item in [*self.groups.values(), *self.models.values()]:
            category = self.categories.get(item.category)
            if category is not None and category.obsolete_fields:
                item.values = {k: v for k, v in item.values.items() if k not in category.obsolete_fields}
        for unit in [*self.equipment.values(), *self.euts.values()]:
            category = self.categories.get(self.category_id_of(unit) or "")
            if category is not None and category.obsolete_fields:
                unit.values = {k: v for k, v in unit.values.items() if k not in category.obsolete_fields}
        # a field of the units given by a model (the length of a cable before 0.15) goes to its units that lack it
        for model in self.models.values():
            category = self.categories.get(model.category)
            if category is None:
                continue
            moved = {k: v for k, v in model.values.items() if k in category.fields and category.fields[k].level == "equipo"}
            if not moved:
                continue
            model.values = {k: v for k, v in model.values.items() if k not in moved}
            units = [u for u in [*self.equipment.values(), *self.euts.values()] if u.model_id == model.id]
            for unit in units:
                unit.values = {**moved, **unit.values}
            names = ", ".join(category.fields[k].label for k in moved)
            self._issue(
                Severity.INFO,
                "campo.unidad",
                f"Modelo «{model.id}»: {names} es de cada unidad: pasa a {', '.join(u.id for u in units) or 'sus unidades'} "
                "(se guarda al editarlas)",
                model.source_path,
            )

    def _issue(self, severity: Severity, code: str, message: str, path: Path | None = None, **kw: Any) -> None:
        self.load_issues.append(Issue(severity, code, message, source=str(path) if path else None, **kw))

    def _load_services(self) -> None:
        """The EUT (``servicios/<LE>/eut.yaml``) and their services (``servicios/<LE>/<AAAA_MM>/servicio.yaml``)."""
        self.euts, self.services = {}, {}
        folder = self.services_folder
        if not folder.is_dir():
            return
        for path in sorted(folder.glob(f"*/{EUT_FILE}")):
            eut = self._load_file(path, "eut", Eut)
            if eut is None:
                continue
            if eut.id in self.euts or eut.id in self.equipment:
                self._issue(Severity.ERROR, "id.duplicado", f"{path}: la referencia «{eut.id}» está repetida", path)
                continue
            if path.parent.name != eut.id:
                self._issue(Severity.WARNING, "eut.carpeta", f"{path}: la carpeta «{path.parent.name}» no es la referencia «{eut.id}» del EUT", path)
            self.euts[eut.id] = eut
        for path in sorted(folder.glob(f"*/*/{SERVICE_FILE}")):
            service = self._load_file(path, "servicio", Service)
            if service is None:
                continue
            if service.reference in self.services:
                self._issue(Severity.ERROR, "id.duplicado", f"{path}: el servicio «{service.reference}» está repetido", path)
                continue
            self.services[service.reference] = service

    def _load_file(self, path: Path, kind: str, cls: type[T]) -> T | None:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            self._issue(Severity.ERROR, "yaml.ilegible", f"{path.name}: no se puede leer el YAML ({exc})", path)
            return None
        fmt = parse_format(data.get("formato") if isinstance(data, dict) else None)
        if fmt is None or fmt[0] != kind:
            self._issue(Severity.ERROR, "yaml.formato", f"{path}: se esperaba 'formato: calelektra/{kind}@…'", path)
            return None
        try:
            item = cls.model_validate(data)
        except (ValidationError, UnitError, ValueError) as exc:
            detail = validation_message(exc) if isinstance(exc, ValidationError) else str(exc)
            self._issue(Severity.ERROR, "yaml.invalido", f"{path}: {detail}", path)
            return None
        item.set_source_path(path)  # type: ignore[attr-defined]
        return item

    def _load_kind(self, kind: str, cls: type[T]) -> dict[str, T]:
        items: dict[str, T] = {}
        folder = self.root / FOLDERS[kind]
        for path in sorted(folder.glob("*.yaml")):
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError) as exc:
                self._issue(Severity.ERROR, "yaml.ilegible", f"{path.name}: no se puede leer el YAML ({exc})", path)
                continue
            if not isinstance(data, dict):
                self._issue(Severity.ERROR, "yaml.vacio", f"{path.name}: el fichero no contiene un objeto YAML", path)
                continue
            fmt = parse_format(data.get("formato"))
            if fmt is None or fmt[0] != kind:
                self._issue(
                    Severity.ERROR,
                    "yaml.formato",
                    f"{path.name}: se esperaba 'formato: calelektra/{kind}@…' y se encontró {data.get('formato')!r}",
                    path,
                )
                continue
            minimum = MIN_FORMAT_VERSIONS.get(kind)
            if minimum and _version_tuple(fmt[1]) < _version_tuple(minimum):
                self._issue(
                    Severity.ERROR,
                    "yaml.version",
                    f"{path.name}: formato {fmt[1]} anterior a {minimum}; los hardware setups se describen ahora con un camino "
                    "por puerto del VNA (caminos: P1, P2…). Vuelva a crearlo con la plantilla actual",
                    path,
                )
                continue
            try:
                item = cls.model_validate(data)
            except (ValidationError, UnitError, ValueError) as exc:
                detail = validation_message(exc) if isinstance(exc, ValidationError) else str(exc)
                self._issue(Severity.ERROR, "yaml.invalido", f"{path.name}: {detail}", path)
                continue
            item.set_source_path(path)  # type: ignore[attr-defined]
            item_id = item.id  # type: ignore[attr-defined]
            if item_id in items:
                self._issue(Severity.ERROR, "id.duplicado", f"{path.name}: el identificador «{item_id}» está repetido", path)
                continue
            items[item_id] = item
        return items

    def _check_model_references(self, category: Category, values: dict[str, Any], owner: str, source: Path | None) -> None:
        """The fields that name a model of another category (``modelos_de``: the reference JIG of a group of probes)."""
        for key, spec in category.fields.items():
            value = values.get(key)
            if not spec.model_category or value in (None, ""):
                continue
            model = self.models.get(str(value))
            if model is None or model.category != spec.model_category:
                wanted = self.categories.get(spec.model_category)
                self._issue(
                    Severity.ERROR,
                    "campo.modelo",
                    f"{owner}: «{spec.label}» es «{value}» y no es un modelo de {wanted.name if wanted else spec.model_category} del catálogo",
                    source,
                )

    def _cross_check(self) -> None:
        for category in self.categories.values():  # the fields that name a model: their choices are the models of the library
            for spec in category.fields.values():
                if spec.model_category:
                    spec._model_source = lambda wanted=spec.model_category: sorted(
                        ((model.id, model.display_name) for model in self.models.values() if model.category == wanted), key=lambda item: item[1]
                    )
        for group in self.groups.values():
            category = self.categories.get(group.category)
            if category is None:
                self._issue(Severity.ERROR, "grupo.categoria", f"Grupo «{group.id}»: la categoría «{group.category}» no existe", group.source_path)
                continue
            self.load_issues.extend(validate_values(category.fields, group.values, "grupo", f"Grupo «{group.id}»", str(group.source_path)))
            self._check_model_references(category, group.values, f"Grupo «{group.id}»", group.source_path)
        for model in self.models.values():
            group = self.groups.get(model.group_id) if model.group_id else None
            if model.group_id and group is None:
                self._issue(Severity.ERROR, "modelo.grupo", f"Modelo «{model.id}»: el grupo «{model.group_id}» no existe", model.source_path)
            elif group is not None and group.category != model.category:
                self._issue(
                    Severity.ERROR,
                    "modelo.grupo",
                    f"Modelo «{model.id}»: el grupo «{group.id}» es de la categoría «{group.category}», no de «{model.category}»",
                    model.source_path,
                )
                group = None
            category = self.categories.get(model.category)
            if category is None:
                self._issue(
                    Severity.ERROR,
                    "modelo.categoria",
                    f"Modelo «{model.id}»: la categoría «{model.category}» no existe",
                    model.source_path,
                )
                continue
            owner = f"Modelo «{model.id}»"
            if category.group_required and not model.group_id:
                self._issue(Severity.ERROR, "modelo.grupo", f"{owner}: un modelo de «{category.name}» va en un grupo", model.source_path)
            self.load_issues.extend(
                validate_values(category.fields, model.values, "modelo", owner, str(model.source_path))
            )
            resolved = resolved_fields(category, model, group=group)
            self.load_issues.extend(missing_required(category.fields, resolved, owner, ("grupo", "modelo")))
            self._check_model_references(category, model.values, owner, model.source_path)
            own_range, group_range = model.values.get("rango_frecuencia"), (group.values.get("rango_frecuencia") if group else None)
            if own_range is not None and group_range is not None:
                try:
                    inside = FrequencyRange.parse(group_range).contains(FrequencyRange.parse(own_range))
                except (UnitError, ValueError):
                    inside = True
                if not inside:
                    self._issue(
                        Severity.ERROR,
                        "modelo.rango",
                        f"{owner}: su rango ({FrequencyRange.parse(own_range)}) sale del de su grupo ({FrequencyRange.parse(group_range)}): "
                        "un modelo solo lo reduce",
                        model.source_path,
                    )
            for resolved in self.kit_standards(model):
                path = resolved.data_path()
                if resolved.definition.kind == "datos" and (path is None or not path.is_file()):
                    self._issue(
                        Severity.WARNING,
                        "modelo.patron",
                        f"Modelo «{model.id}»: no se encuentra el fichero de datos del patrón «{resolved.standard.label or resolved.id}» "
                        f"({resolved.definition.file})",
                        model.source_path,
                    )
            for spec in model.s_specifications:
                if not self.spec_path(model, spec).is_file():
                    self._issue(
                        Severity.WARNING,
                        "modelo.especificacion",
                        f"Modelo «{model.id}»: no se encuentra el fichero de especificación «{spec.file}» ({spec.name})",
                        model.source_path,
                    )
        for eq in self.equipment.values():
            model = self.models.get(eq.model_id)
            if model is None:
                self._issue(
                    Severity.ERROR,
                    "equipo.modelo",
                    f"Equipo «{eq.id}»: el modelo «{eq.model_id}» no existe",
                    eq.source_path,
                    equipment_id=eq.id,
                )
                continue
            category = self.categories.get(model.category)
            if category is not None:
                owner = f"Equipo «{eq.id}»"
                self.load_issues.extend(validate_values(category.fields, eq.values, "equipo", owner, str(eq.source_path)))
                resolved = resolved_fields(category, model, eq, self.group_of(eq))
                self.load_issues.extend(missing_required(category.fields, resolved, owner, ("equipo", "ambos")))
            if eq.s_parameters is not None and not self.s_parameter_path(eq).is_file():
                self._issue(
                    Severity.ERROR,
                    "equipo.datos_s",
                    f"Equipo «{eq.id}»: no se encuentra el fichero de parámetros S «{eq.s_parameters.file}»",
                    eq.source_path,
                    equipment_id=eq.id,
                )
            unknown = sorted(set(eq.standards) - {standard.id for standard in model.standards})
            if unknown:
                self._issue(
                    Severity.WARNING,
                    "equipo.patron",
                    f"Equipo «{eq.id}»: patrones que no están en el modelo «{model.id}»: {', '.join(unknown)}",
                    eq.source_path,
                    equipment_id=eq.id,
                )
            if eq.uncertainty_file:
                for severity, message in self.uncertainty_problems(eq):
                    self._issue(severity, "equipo.incertidumbre", f"Equipo «{eq.id}»: {message}", eq.source_path, equipment_id=eq.id)
        for eut in self.euts.values():
            owner = f"EUT «{eut.id}»"
            group = self.groups.get(eut.group_id) if eut.group_id else None
            model = self.models.get(eut.model_id) if eut.model_id else None
            if eut.group_id and group is None:
                self._issue(Severity.ERROR, "eut.grupo", f"{owner}: el grupo «{eut.group_id}» no existe", eut.source_path, equipment_id=eut.id)
                continue
            if group is None and model is None:  # a model without group (a directional coupler) gives its category
                self._issue(
                    Severity.ERROR, "eut.grupo", f"{owner}: sin grupo, hace falta su modelo del catálogo", eut.source_path, equipment_id=eut.id
                )
                continue
            if eut.model_id and model is None:
                self._issue(Severity.ERROR, "eut.modelo", f"{owner}: el modelo «{eut.model_id}» no existe", eut.source_path, equipment_id=eut.id)
            elif model is not None and group is not None and model.group_id != group.id:
                self._issue(Severity.WARNING, "eut.modelo", f"{owner}: el modelo «{model.id}» no es del grupo «{group.id}»", eut.source_path, equipment_id=eut.id)
            category = self.categories.get(group.category if group is not None else model.category)
            if category is not None:
                self.load_issues.extend(validate_values(category.fields, eut.values, "eut", owner, str(eut.source_path)))
                resolved = resolved_fields(category, model, eut, group)  # without a model, it gives what a model gives
                self.load_issues.extend(missing_required(category.fields, resolved, owner, ("grupo", "modelo", "equipo", "ambos")))
        for service in self.services.values():
            if service.eut not in self.euts:
                self._issue(Severity.ERROR, "servicio.eut", f"Servicio «{service.reference}»: el EUT «{service.eut}» no existe", service.source_path)
        for template in self.templates.values():
            if template.extends and template.extends not in self.templates:
                self._issue(
                    Severity.ERROR,
                    "plantilla.extiende",
                    f"Plantilla «{template.id}»: extiende «{template.extends}», que no existe",
                    template.source_path,
                )
        for template_id in self.templates:
            resolved = self.resolved_template(template_id)
            for key, role in (resolved.roles.items() if resolved else []):
                if not role.categories:
                    self._issue(
                        Severity.ERROR,
                        "plantilla.rol_sin_categoria",
                        f"Plantilla «{template_id}»: el rol «{key}» no tiene categoría",
                        self.templates[template_id].source_path,
                    )
                for category_id in role.categories:
                    if category_id not in self.categories:
                        self._issue(
                            Severity.ERROR,
                            "plantilla.categoria",
                            f"Plantilla «{template_id}», rol «{key}»: la categoría «{category_id}» no existe",
                            self.templates[template_id].source_path,
                        )
        for setup in self.setups.values():
            if setup.template not in self.templates:
                self._issue(
                    Severity.ERROR,
                    "setup.plantilla",
                    f"Setup «{setup.id}»: la plantilla «{setup.template}» no existe",
                    setup.source_path,
                )
            if setup.frequencies.mode == "lista" and not self.setup_list_path(setup).is_file():
                self._issue(
                    Severity.WARNING,
                    "setup.lista",
                    f"Setup «{setup.id}»: no se encuentra la lista de frecuencias «{setup.frequencies.list_file}»",
                    setup.source_path,
                )
        for procedure in self.procedures.values():
            if procedure.setup_id and procedure.setup_id not in self.setups:
                self._issue(
                    Severity.WARNING,
                    "procedimiento.setup",
                    f"Plantilla de ensayo «{procedure.id}»: el hardware setup «{procedure.setup_id}» no existe",
                    procedure.source_path,
                )
            if procedure.eut_id and self.unit(procedure.eut_id) is None:
                self._issue(
                    Severity.WARNING,
                    "procedimiento.eut",
                    f"Plantilla de ensayo «{procedure.id}»: el EUT por defecto «{procedure.eut_id}» no existe",
                    procedure.source_path,
                )
            if procedure.group_id and procedure.group_id not in self.groups:
                self._issue(
                    Severity.ERROR,
                    "procedimiento.grupo",
                    f"Plantilla de ensayo «{procedure.id}»: el grupo «{procedure.group_id}» no existe",
                    procedure.source_path,
                )

    # ── queries ────────────────────────────────────────────────────────────
    def unit(self, unit_id: str | None) -> Equipment | None:
        """An equipment of the inventory or an EUT (by its LE reference)."""
        if not unit_id:
            return None
        return self.equipment.get(unit_id) or self.euts.get(unit_id)

    def model_of(self, equipment: Equipment) -> EquipmentModel | None:
        return self.models.get(equipment.model_id) if equipment.model_id else None

    def group_of(self, item: Equipment | EquipmentModel) -> EquipmentGroup | None:
        """The group of a model, of an equipment (that of its model) or of an EUT (its own)."""
        if isinstance(item, Eut):
            if item.group_id:
                return self.groups.get(item.group_id)
            model = self.model_of(item)  # an EUT without group: that of its model, if it has one
            return self.groups.get(model.group_id) if model is not None and model.group_id else None
        model = item if isinstance(item, EquipmentModel) else self.model_of(item)
        return self.groups.get(model.group_id) if model is not None and model.group_id else None

    def category_of(self, equipment: Equipment) -> Category | None:
        category_id = self.category_id_of(equipment)
        return self.categories.get(category_id) if category_id else None

    def category_id_of(self, equipment: Equipment) -> str | None:
        model = self.model_of(equipment)
        if model is not None:
            return model.category
        group = self.group_of(equipment)
        return group.category if group else None

    def identity_of(self, equipment: Equipment) -> tuple[str, str, str]:
        """Manufacturer, model and the name to show: those of an EUT as identified, otherwise its model's."""
        model = self.model_of(equipment)
        if isinstance(equipment, Eut):
            manufacturer = equipment.manufacturer or (model.manufacturer if model else "")
            designation = equipment.designation or (model.designation if model else "")
            group = self.group_of(equipment)
            shown = " ".join(part for part in (manufacturer, designation) if part) or (group.name if group else equipment.id)
            return manufacturer, designation, shown
        if model is None:
            return "", "", equipment.model_id or ""
        return model.manufacturer, model.designation, model.display_name

    def equipment_in_categories(self, categories: list[str]) -> list[Equipment]:
        return [eq for eq in self.equipment.values() if self.category_id_of(eq) in categories]

    def fields_of(self, equipment: Equipment) -> dict[str, ResolvedField]:
        """Effective field values of an equipment (the unit → its model → its group → default)."""
        model = self.model_of(equipment)
        category = self.category_of(equipment)
        if category is None or (model is None and not isinstance(equipment, Eut)):
            return {}
        return resolved_fields(category, model, equipment, self.group_of(equipment))

    def model_fields(self, model: EquipmentModel) -> dict[str, ResolvedField]:
        """Effective field values of a model (the model → its group → default)."""
        category = self.categories.get(model.category)
        return resolved_fields(category, model, group=self.group_of(model)) if category else {}

    def field(self, equipment: Equipment, key: str, default: Any = None) -> Any:
        resolved = self.fields_of(equipment).get(key)
        return resolved.value if resolved is not None and resolved.value is not None else default

    def ports_of(self, equipment: Equipment) -> list[PortDef]:
        category = self.category_of(equipment)
        return category.port_defs(self.fields_of(equipment)) if category else []

    def port_connector(self, equipment: Equipment, port: str) -> Connector | None:
        for definition in self.ports_of(equipment):
            if definition.name == port and definition.connector_field:
                value = self.field(equipment, definition.connector_field)
                return value if isinstance(value, Connector) else None
        return None

    def resolved_template(self, template_id: str) -> SetupTemplate | None:
        template = self.templates.get(template_id)
        if template is None:
            return None
        chain = [template]
        while chain[-1].extends:
            parent = self.templates.get(chain[-1].extends)
            if parent is None or parent in chain:
                break
            chain.append(parent)
        resolved = chain[-1]
        for child in reversed(chain[:-1]):
            resolved = child.merged_over(resolved)
        return resolved

    def models_of_group(self, group_id: str) -> list[EquipmentModel]:
        return sorted((m for m in self.models.values() if m.group_id == group_id), key=lambda m: m.display_name)

    def euts_of_group(self, group_id: str) -> list[Eut]:
        return sorted((e for e in self.euts.values() if e.group_id == group_id), key=lambda e: e.id)

    def references_to(self, equipment_id: str) -> list[str]:
        """Configured setups that use an equipment (in a role or in a path)."""
        return [setup.id for setup in self.setups.values() if equipment_id in setup.equipment_ids()]

    def templates_using(self, setup_id: str | None = None, equipment_id: str | None = None, group_id: str | None = None) -> list[str]:
        """Test templates that prefer a hardware setup, calibrate an equipment by default (EUT) or are of a group."""
        return sorted(
            p.id
            for p in self.procedures.values()
            if (setup_id is not None and p.setup_id == setup_id)
            or (equipment_id is not None and p.eut_id == equipment_id)
            or (group_id is not None and p.group_id == group_id)
        )

    # ── frequency lists of the setups, specifications of the models ────────
    def setup_list_path(self, setup: ConfiguredSetup, reference: str | None = None) -> Path:
        """Path of the frequency list of a setup (relative to the setup YAML)."""
        path = Path(reference or setup.frequencies.list_file or "")
        if path.is_absolute():
            return path
        base = setup.source_path.parent if setup.source_path else self.root / FOLDERS["setup"]
        return (base / path).resolve()

    def copy_setup_list(self, source: Path) -> str:
        """Copy a CSV frequency list into ``hardware_setups/listas/``; returns its path relative to the setups."""
        target_dir = self.root / LIST_FOLDER
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / Path(source).name
        if Path(source).resolve() != target.resolve():
            shutil.copy2(source, target)
        return str(Path("..") / "listas" / Path(source).name)

    def spec_path(self, model: EquipmentModel | EquipmentGroup | Eut, spec: SpecFile | str) -> Path:
        """Path of a specification file of a model, a group or an EUT (relative to its YAML)."""
        path = Path(spec.file if isinstance(spec, SpecFile) else spec)
        if path.is_absolute():
            return path
        folder = FOLDERS["grupo"] if isinstance(model, EquipmentGroup) else FOLDERS["modelo"]
        base = model.source_path.parent if model.source_path else self.root / folder
        return (base / path).resolve()

    def copy_spec_file(self, source: Path) -> str:
        """Copy an S2P/S1P specification into ``catalogo/especificaciones/``; returns its path relative to the models."""
        target_dir = self.root / FOLDERS["especificaciones"]
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / Path(source).name
        if Path(source).resolve() != target.resolve():
            shutil.copy2(source, target)
        return str(Path("..") / "especificaciones" / Path(source).name)

    def specifications_of(self, equipment: Equipment) -> list[tuple[SpecFile, Path]]:
        """S-parameter specifications of an equipment, with their files: those of the EUT, else its model's, else its group's."""
        owners: list[Any] = [equipment] if isinstance(equipment, Eut) else []
        owners += [self.model_of(equipment), self.group_of(equipment)]
        for owner in owners:
            if owner is not None and owner.s_specifications:
                return [(spec, self.spec_path(owner, spec)) for spec in owner.s_specifications]
        return []

    # ── S-parameters and frequency ranges ──────────────────────────────────
    def s_parameter_path(self, equipment: Equipment) -> Path:
        assert equipment.s_parameters is not None
        relative = Path(equipment.s_parameters.file)
        if relative.is_absolute():
            return relative
        base = equipment.source_path.parent if equipment.source_path else self.root / FOLDERS["equipo"]
        return (base / relative).resolve()

    def touchstone_of(self, equipment: Equipment) -> Touchstone:
        """Parsed S-parameter file of an equipment (cached until the file changes)."""
        if equipment.s_parameters is None:
            raise TouchstoneError(f"«{equipment.id}» no tiene datos S")
        path = self.s_parameter_path(equipment)
        try:
            mtime = path.stat().st_mtime
        except OSError as exc:
            raise TouchstoneError(f"No se encuentra {path.name}") from exc
        cached = self._touchstone_cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        data = read_touchstone(path)
        self._touchstone_cache[path] = (mtime, data)
        return data

    # ── uncertainty data of the VNA units ──────────────────────────────────
    def uncertainty_path(self, equipment: Equipment) -> Path | None:
        if not equipment.uncertainty_file:
            return None
        relative = Path(equipment.uncertainty_file)
        if relative.is_absolute():
            return relative
        base = equipment.source_path.parent if equipment.source_path else self.root / FOLDERS["equipo"]
        return (base / relative).resolve()

    def uncertainty_engine(self, equipment: Equipment) -> UncertaintyEngine:
        """Uncertainty engine of the data file of an equipment (cached until the file changes)."""
        path = self.uncertainty_path(equipment)
        if path is None:
            raise UncertaintyCalculationError(f"«{equipment.id}» no tiene fichero de incertidumbres")
        try:
            mtime = path.stat().st_mtime
        except OSError as exc:
            raise UncertaintyCalculationError(f"No se encuentra el fichero de incertidumbres {path.name}") from exc
        cached = self._uncertainty_cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        try:
            engine = UncertaintyEngine(path)
        except (OSError, yaml.YAMLError) as exc:
            raise UncertaintyCalculationError(f"{path.name}: {exc}") from exc
        self._uncertainty_cache[path] = (mtime, engine)
        return engine

    def uncertainty_designation(self, equipment: Equipment) -> str:
        """Text the engine checks against the equipment of the file (manufacturer and model)."""
        model = self.model_of(equipment)
        return f"{model.manufacturer} {model.designation}" if model else equipment.model_id

    def uncertainty_problems(self, equipment: Equipment) -> list[tuple[Severity, str]]:
        """Missing or invalid file, or a file of another model or unit."""
        try:
            engine = self.uncertainty_engine(equipment)
        except UncertaintyCalculationError as exc:
            return [(Severity.ERROR, str(exc))]
        problems: list[tuple[Severity, str]] = []
        try:
            engine.validate_equipment(self.uncertainty_designation(equipment))
        except UncertaintyCalculationError as exc:
            problems.append((Severity.WARNING, str(exc)))
        serial = engine.serial_number
        if serial and equipment.serial_number and serial.strip().upper() != equipment.serial_number.strip().upper():
            problems.append(
                (Severity.WARNING, f"el fichero de incertidumbres es del nº de serie {serial} y el equipo es el {equipment.serial_number}")
            )
        return problems

    def copy_uncertainty_file(self, source: Path) -> str:
        """Copy an uncertainty data file into the library; returns its path relative to the equipment folder."""
        target_dir = self.root / UNCERTAINTY_FOLDER
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / source.name
        if source.resolve() != target.resolve():
            shutil.copy2(source, target)
        return str(Path("..") / "incertidumbres" / source.name)

    # ── standards of the calibration kits ──────────────────────────────────
    def kit_settings(self, model: EquipmentModel, equipment: Equipment | None = None) -> KitSettings:
        """Name, reference impedance (Zr), frequency range and points of the standards of a kit."""
        category = self.categories.get(model.category)
        fields = resolved_fields(category, model, equipment) if category else {}

        def value(key: str, default: Any) -> Any:
            item = fields.get(key)
            return item.value if item is not None and item.value is not None else default

        zr = complex(float(value("zr_real_ohm", 50.0)), float(value("zr_imag_ohm", 0.0)))
        return KitSettings(model.designation, zr, value("rango_frecuencia", None), int(value("puntos_patrones", DEFAULT_POINTS)))

    def kit_standards(self, model: EquipmentModel, equipment: Equipment | None = None) -> list[ResolvedStandard]:
        """The standards of a kit model, with what a unit of the kit says of each one."""
        model_folder = model.source_path.parent if model.source_path else self.root / FOLDERS["modelo"]
        unit_folder = None
        if equipment is not None:
            unit_folder = equipment.source_path.parent if equipment.source_path else self.root / FOLDERS["equipo"]
        return resolve_standards(model.standards, equipment.standards if equipment else {}, model_folder, unit_folder)

    def _standard_file(self, path: Path) -> SParamData:
        """S-parameter data of a file of a standard (cached until the file changes)."""
        mtime = path.stat().st_mtime
        cached = self._standard_cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        data = load_sparam_data(path)
        self._standard_cache[path] = (mtime, data)
        return data

    def standard_data(self, resolved: ResolvedStandard, settings: KitSettings) -> SParamData:
        """S-parameters of a standard with their uncertainty (``kits/standards.py``)."""
        return standard_data(resolved, settings, loader=self._standard_file)

    def real_values_data(self, resolved: ResolvedStandard, path: Path | None = None) -> SParamData:
        """The real values of a standard: the file of the unit, or ``path`` (e.g. before entering it)."""
        label = resolved.standard.label or resolved.id
        target = Path(path) if path is not None else resolved.real_values_path()
        if target is None or not target.is_file():
            raise KitError(f"no se encuentra el fichero de valores reales de «{label}»" + (f" ({target.name})" if target else ""))
        try:
            data = self._standard_file(target)
        except SDataError as exc:
            raise KitError(f"«{label}»: {exc}") from exc
        ports = resolved.real_values.ports if path is None and resolved.real_values else []
        return select_ports(data, ports)

    def standard_deviations(self, resolved: ResolvedStandard, settings: KitSettings, path: Path | None = None) -> StandardDeviations:
        """The deviations of the real values of a standard from its definition by the model, with the specifications
        of the manufacturer as limits (``kits/calibration.py``)."""
        definition = resolved.definition if resolved.definition.kind == "modelo" else resolved.standard.definition
        data = self.real_values_data(resolved, path)
        return standard_deviations(resolved.standard, data, settings.zr, definition, resolved.standard.specifications)

    def kit_real_values(
        self,
        resolved: ResolvedStandard,
        settings: KitSettings,
        source: Path,
        kit_id: str,
        calibration_date: date | None,
        band_width: float | None,
        reference: str | None = None,
        deviations: StandardDeviations | None = None,
    ) -> RealValues:
        """The real values of a standard from a file of the calibration of the kit: the file copied into
        ``catalogo/patrones/<unit>/``, whether they meet the specification of the manufacturer and its own
        specifications by bands of ``band_width`` (``kits/calibration.py``)."""
        deviations = deviations or self.standard_deviations(resolved, settings, source)
        relative, digest = self.copy_standard_file(source, kit_id)
        return RealValues(
            fichero=relative,
            sha256=digest,
            fecha=calibration_date,
            referencia=reference or None,
            ancho_bandas=band_width,
            resultado=deviations.verdict,
            especificaciones=deviations.specifications(band_width),
        )

    def calibration_standards(
        self,
        model: EquipmentModel,
        equipment: Equipment | None,
        method: str,
        genders: tuple[str, ...],
        through: str = FLAT,
        frequencies: np.ndarray | None = None,
    ) -> CalibrationStandards:
        """The definitions of a calibration (OSM, TOSM, UOSM or normalization) with the standards of a kit, with their
        uncertainty, on ``frequencies`` (by default those of the kit): ``kits/contribution.py``."""
        settings = self.kit_settings(model, equipment)
        f = kit_frequencies(settings) if frequencies is None else np.asarray(frequencies, float)
        return calibration_standards(self.kit_standards(model, equipment), method, genders, f, lambda r: self.standard_data(r, settings), through)

    def export_standards(self, standards: list[ResolvedStandard], settings: KitSettings, folder: Path) -> list[Path]:
        """A ``.sdatb`` per standard with definition, named as VNA Tools names them."""
        return export_sdatb(standards, settings, folder, loader=self._standard_file)

    def copy_standard_file(self, source: Path, kit_id: str) -> tuple[str, str]:
        """Copy the data of a standard into ``catalogo/patrones/<kit>/``; its path relative to the models and
        equipment, and its SHA-256."""
        folder = re.sub(r"[^A-Za-z0-9_.-]+", "_", kit_id) or "kit"
        target_dir = self.root / STANDARDS_FOLDER / folder
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / Path(source).name
        if Path(source).resolve() != target.resolve():
            shutil.copy2(source, target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        return str(Path("..") / "patrones" / folder / Path(source).name), digest

    def kit_genders(self, equipment: Equipment) -> list[str]:
        """Genders for which the kit has an open, a short and a load usable and defined.

        Without standards in its model, those of the field «Géneros de los estándares»."""
        model = self.model_of(equipment)
        if model is None or not model.standards:
            return list(self.field(equipment, "generos_disponibles", []))
        kinds: dict[str, set[str]] = {}
        for resolved in self.kit_standards(model, equipment):
            if resolved.usable and resolved.definition.kind != "ninguna" and resolved.standard.ports == 1:
                kinds.setdefault(resolved.standard.genders[0], set()).add(resolved.standard.type)
        return [gender for gender in GENDERS if OSM_TYPES <= kinds.get(gender, set())]

    def kit_loads(self, equipment: Equipment) -> dict[str, int]:
        """Gender → loads of the kit usable and defined (the free ports of a coupler go on them).

        Without standards in its model, one of each gender of the field «Géneros de los estándares»."""
        model = self.model_of(equipment)
        if model is None or not model.standards:
            return {gender: 1 for gender in self.field(equipment, "generos_disponibles", [])}
        loads: dict[str, int] = {}
        for resolved in self.kit_standards(model, equipment):
            if resolved.usable and resolved.standard.type == "carga" and resolved.standard.ports == 1:
                gender = resolved.standard.genders[0]
                loads[gender] = loads.get(gender, 0) + 1
        return loads

    def kit_issues(self, equipment: Equipment) -> list[Issue]:
        """State of the standards of a kit unit: damaged, replaced after the certificate, without
        definition, without their data file or with data older than the certificate of the kit; with real
        values (the calibration of the kit) that do not meet the specification of the manufacturer, that are
        older than the certificate or without their file."""
        model = self.model_of(equipment)
        if model is None or not model.standards:
            return []
        issues: list[Issue] = []
        owner = f"Kit «{equipment.id}»"
        issued = equipment.calibration.issued if equipment.calibration else None

        def add(severity: Severity, code: str, message: str) -> None:
            issues.append(Issue(severity, code, f"{owner}: {message}", equipment_id=equipment.id))

        for resolved in self.kit_standards(model, equipment):
            name = resolved.standard.label or resolved.id
            unit = resolved.unit
            if resolved.state == "danado":
                add(Severity.WARNING, "patron.danado", f"el patrón «{name}» está dañado y no se usa")
            if unit and unit.state == "sustituido" and unit.state_date and issued and unit.state_date > issued:
                add(
                    Severity.WARNING,
                    "patron.sustituido",
                    f"el patrón «{name}» se sustituyó el {unit.state_date:%d/%m/%Y}, después del certificado del kit "
                    f"({issued:%d/%m/%Y}): la calibración no lo cubre",
                )
            definition = resolved.definition
            if definition.kind == "ninguna" and resolved.standard.type != "adaptador":
                add(Severity.WARNING, "patron.sin_definicion", f"el patrón «{name}» no tiene definición")
            if definition.kind == "datos":
                path = resolved.data_path()
                if path is None or not path.is_file():
                    add(Severity.ERROR, "patron.fichero", f"no se encuentra el fichero de datos del patrón «{name}» ({definition.file})")
                if resolved.own_definition and definition.data_date and issued and definition.data_date < issued:
                    add(
                        Severity.WARNING,
                        "patron.datos_antiguos",
                        f"los datos del patrón «{name}» son del {definition.data_date:%d/%m/%Y}, anteriores al último "
                        f"certificado del kit ({issued:%d/%m/%Y})",
                    )
            real = resolved.real_values
            if real is not None:
                path = resolved.real_values_path()
                if path is None or not path.is_file():
                    add(Severity.ERROR, "patron.valores_reales", f"no se encuentra el fichero de valores reales del patrón «{name}» ({real.file})")
                when = f" del {real.calibration_date:%d/%m/%Y}" if real.calibration_date else ""
                if real.verdict == "no_cumple":
                    add(
                        Severity.WARNING,
                        "patron.fuera_de_especificacion",
                        f"con sus valores reales{when}, el patrón «{name}» no cumple la especificación del fabricante: "
                        "su incertidumbre sale de sus desviaciones",
                    )
                if real.calibration_date and issued and real.calibration_date < issued:
                    add(
                        Severity.WARNING,
                        "patron.valores_antiguos",
                        f"los valores reales del patrón «{name}» son{when}, anteriores al último certificado del kit ({issued:%d/%m/%Y})",
                    )
        return issues

    def frequency_range_of(self, equipment: Equipment) -> EquipmentRange:
        """Usable range: intersection of the model's range, the unit's own range and its S-parameter data."""
        result = EquipmentRange(range=None)
        ranges: list[FrequencyRange] = []
        model = self.model_of(equipment)
        group = self.group_of(equipment)
        category = self.category_of(equipment)
        spec = category.fields.get("rango_frecuencia") if category else None
        for owner, values, label in (
            ("grupo", group.values if group else {}, f"Grupo {group.name}" if group else ""),
            ("modelo", model.values if model else {}, f"Modelo {model.display_name}" if model else ""),
            ("eut" if isinstance(equipment, Eut) else "equipo", equipment.values, f"{'EUT' if isinstance(equipment, Eut) else 'Equipo'} {equipment.id}"),
        ):
            raw = values.get("rango_frecuencia")
            if raw is None or (spec is not None and not spec.allowed_in(owner)):
                continue
            try:
                value = FrequencyRange.parse(raw)
            except (UnitError, ValueError) as exc:
                result.issues.append(
                    Issue(Severity.ERROR, "equipo.rango", f"«{equipment.id}»: {exc}", equipment_id=equipment.id)
                )
                continue
            ranges.append(value)
            result.sources.append(f"{label}: {value}")
        if equipment.s_parameters is not None:
            try:
                data = self.touchstone_of(equipment)
            except TouchstoneError as exc:
                result.issues.append(
                    Issue(Severity.ERROR, "equipo.datos_s", f"«{equipment.id}»: {exc}", equipment_id=equipment.id)
                )
            else:
                ranges.append(data.frequency_range)
                reference = f" — {equipment.s_parameters.reference}" if equipment.s_parameters.reference else ""
                result.sources.append(
                    f"Datos S {Path(equipment.s_parameters.file).name}{reference}: {data.frequency_range}"
                )
        for limitation in limitations_of(equipment.limitations):  # the range of use of its last calibration
            span = limitation.frequency_range if limitation.kind == "rango_frecuencia" else None
            if span is not None:
                ranges.append(span)
                origin = f" ({limitation.source})" if limitation.source else ""
                result.sources.append(f"Limitación de uso{origin}: {span}")
        if ranges:
            result.range = intersect_all(ranges)
            if result.range is None:
                result.issues.append(
                    Issue(
                        Severity.ERROR,
                        "equipo.rango_vacio",
                        f"«{equipment.id}»: sus rangos de frecuencia (modelo, equipo, datos S, limitación de uso) no se solapan",
                        equipment_id=equipment.id,
                    )
                )
        return result

    # ── saving, deleting and importing ─────────────────────────────────────
    def _target_path(self, kind: str, item_id: str, current: Path | None) -> Path:
        return current or (self.root / FOLDERS[kind] / f"{item_id}.yaml")

    def save_equipment(self, equipment: Equipment) -> Path:
        if isinstance(equipment, Eut):
            return self.save_eut(equipment)
        path = self._target_path("equipo", equipment.id, equipment.source_path)
        dump_yaml(equipment.to_yaml_dict(), path, header="Equipo del inventario — editado con CAL-ELEKTRA")
        equipment.set_source_path(path)
        self.equipment[equipment.id] = equipment
        return path

    def save_group(self, group: EquipmentGroup) -> Path:
        path = self._target_path("grupo", group.id, group.source_path)
        dump_yaml(group.to_yaml_dict(), path, header="Grupo de modelos — editado con CAL-ELEKTRA")
        group.set_source_path(path)
        self.groups[group.id] = group
        return path

    def save_model(self, model: EquipmentModel) -> Path:
        path = self._target_path("modelo", model.id, model.source_path)
        dump_yaml(model.to_yaml_dict(), path, header="Modelo de equipo — editado con CAL-ELEKTRA")
        model.set_source_path(path)
        self.models[model.id] = model
        return path

    def save_setup(self, setup: ConfiguredSetup) -> Path:
        path = self._target_path("setup", setup.id, setup.source_path)
        dump_yaml(setup.to_yaml_dict(), path, header="Hardware setup configurado — editado con CAL-ELEKTRA")
        setup.set_source_path(path)
        self.setups[setup.id] = setup
        return path

    def save_procedure(self, procedure: ProcedureTemplate) -> Path:
        path = self._target_path("procedimiento", procedure.id, procedure.source_path)
        dump_yaml(procedure.to_yaml_dict(), path, header="Procedimiento de medida — editado con CAL-ELEKTRA")
        procedure.set_source_path(path)
        self.procedures[procedure.id] = procedure
        return path

    def delete_equipment(self, equipment_id: str) -> None:
        users = self.references_to(equipment_id)
        if users:
            raise LibraryError(f"«{equipment_id}» se usa en: {', '.join(users)}. Quítelo de esos setups antes de borrarlo.")
        templates = self.templates_using(equipment_id=equipment_id)
        if templates:
            raise LibraryError(f"«{equipment_id}» es el EUT de las plantillas de ensayo: {', '.join(templates)}")
        equipment = self.equipment.pop(equipment_id)
        if equipment.source_path and equipment.source_path.exists():
            equipment.source_path.unlink()

    def delete_setup(self, setup_id: str) -> None:
        templates = self.templates_using(setup_id=setup_id)
        if templates:
            raise LibraryError(f"El setup «{setup_id}» lo usan las plantillas de ensayo: {', '.join(templates)}")
        setup = self.setups.pop(setup_id)
        if setup.source_path and setup.source_path.exists():
            setup.source_path.unlink()

    def delete_procedure(self, procedure_id: str) -> None:
        procedure = self.procedures.pop(procedure_id)
        if procedure.source_path and procedure.source_path.exists():
            procedure.source_path.unlink()

    def copy_s_parameter_file(self, source: Path) -> str:
        """Copy an sNp file into the library and return its path relative to the equipment folder."""
        target_dir = self.root / S_PARAMETER_FOLDER
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / source.name
        if source.resolve() != target.resolve():
            shutil.copy2(source, target)
        return str(Path("..") / "datos_s" / source.name)

    def import_yaml(self, source: Path) -> tuple[str, Path]:
        """Copy a catalogue/setup/procedure YAML into its folder (detected from ``formato``) and reload."""
        data = yaml.safe_load(Path(source).read_text(encoding="utf-8"))
        fmt = parse_format(data.get("formato") if isinstance(data, dict) else None)
        if fmt is None or fmt[0] not in FOLDERS:
            raise LibraryError(f"{Path(source).name}: 'formato' no reconocido ({data!r:.60})")
        kind = fmt[0]
        minimum = MIN_FORMAT_VERSIONS.get(kind)
        if minimum and _version_tuple(fmt[1]) < _version_tuple(minimum):
            raise LibraryError(f"{Path(source).name}: formato {fmt[1]} anterior a {minimum} (los setups se describen ahora con caminos)")
        validators: dict[str, Callable[[Any], Any]] = {
            "categoria": Category.model_validate,
            "modelo": EquipmentModel.model_validate,
            "equipo": Equipment.model_validate,
            "plantilla_setup": SetupTemplate.model_validate,
            "setup": ConfiguredSetup.model_validate,
            "procedimiento": ProcedureTemplate.model_validate,
        }
        if kind in validators:
            try:
                validators[kind](data)
            except ValidationError as exc:
                raise LibraryError(f"{Path(source).name}: {validation_message(exc)}") from exc
        target = self.root / FOLDERS[kind] / Path(source).name
        target.parent.mkdir(parents=True, exist_ok=True)
        if Path(source).resolve() != target.resolve():
            shutil.copy2(source, target)
        self.reload()
        return kind, target

    @property
    def tests_folder(self) -> Path:
        return self.root / TESTS_FOLDER

    @property
    def services_folder(self) -> Path:
        return self.root / SERVICES_FOLDER

    # ── services: the EUT and their calibrations ───────────────────────────
    def services_of(self, eut_id: str) -> list[Service]:
        """The services of an EUT, the most recent first (its history)."""
        return sorted((s for s in self.services.values() if s.eut == eut_id), key=lambda s: s.period, reverse=True)

    def eut_folder(self, eut_id: str) -> Path:
        return self.services_folder / eut_id

    def save_eut(self, eut: Eut) -> Path:
        """``servicios/<LE>/eut.yaml``; a new EUT cannot take the reference of another one or of an inventory equipment."""
        current = self.euts.get(eut.id)
        if current is not None and current is not eut and current.source_path != eut.source_path:
            raise LibraryError(f"Ya existe el EUT «{eut.id}»")
        if eut.id in self.equipment:
            raise LibraryError(f"«{eut.id}» es un equipo del inventario")
        path = eut.source_path or self.eut_folder(eut.id) / EUT_FILE
        dump_yaml(eut.to_yaml_dict(), path, header=f"EUT {eut.id}: equipo bajo calibración (fuera del inventario) — CAL-ELEKTRA")
        eut.set_source_path(path)
        self.euts[eut.id] = eut
        return path

    def open_service(self, eut: Eut, day: date | None = None) -> Service:
        """The service of the EUT in the month of ``day`` (today): the existing one, or a new one.

        A second calibration in the same month is not another service: its tests go to the same folder and the
        report is issued again as a new version (a closed service is opened again).
        """
        day = day or date.today()
        period = period_of(day)
        reference = document_reference(eut.id, period)
        if reference in self.services:
            service = self.services[reference]
            if service.status == "cerrado":
                service.status, service.closed = "abierto", None
                self.save_service(service)
            return service
        cover = {"referencia": eut.id, "referencia_documento": reference, **{k: v for k, v in eut.identification().items() if k != "referencia"}}
        service = Service(reference=reference, eut=eut.id, period=period, opened=day, cover=cover)
        self.save_service(service, path=self.eut_folder(eut.id) / period / SERVICE_FILE)
        return service

    def save_service(self, service: Service, path: Path | None = None) -> Path:
        target = path or service.source_path or self.eut_folder(service.eut) / service.period / SERVICE_FILE
        dump_yaml(service.to_yaml_dict(), target, header=f"Servicio {service.reference} — CAL-ELEKTRA")
        service.set_source_path(target)
        self.services[service.reference] = service
        return target

    def service_of_record(self, record: TestRecord) -> Service | None:
        """The service of a test: the one it names (``servicio``) or the one whose folder holds it."""
        reference = getattr(record, "service", None) or (record.model_extra or {}).get("servicio")
        if reference and reference in self.services:
            return self.services[reference]
        if record.folder is not None:
            for service in self.services.values():
                if service.folder is not None and self._inside(record.folder, service.folder):
                    return service
        return None

    def tests_of_service(self, service: Service) -> list[TestRecord]:
        return self.tests(service.tests_folder) if service.tests_folder is not None else []

    def close_service(self, service: Service, day: date | None = None) -> Equipment | None:
        """Close a service. An own equipment (an equipment of the inventory with the LE reference of the EUT) gets its
        new calibration: the reference of the document, its date and the next one by the interval of the template.
        Returns that equipment (``None`` for an equipment of a customer)."""
        day = day or date.today()
        service.status, service.closed = "cerrado", day
        self.save_service(service)
        eut = self.euts.get(service.eut)
        twin = self.inventory_twin(eut) if eut is not None else None
        if twin is None:
            return None
        report = service.last_report
        issued = report.issued if report is not None else day
        months = None
        for record in self.tests_of_service(service):
            template = record.launched_template()
            if template is not None and template.report.interval:
                months = INTERVAL_MONTHS.get(template.report.interval.strip().lower())
                break
        due = _add_months(issued, months) if months else (twin.calibration.due if twin.calibration else None)
        laboratory = twin.calibration.laboratory if twin.calibration else None
        certificate = service.report_name(report.version) if report else service.reference
        twin.calibration = Calibration(certificate=certificate, laboratory=laboratory, issued=issued, due=due)
        # the limitations of use of the calibration reported (none: the equipment has none now)
        record = self.reported_test(service)
        twin.limitations = [
            {**item, "desde": issued.isoformat(), "origen": certificate} for item in (record.limitations if record is not None else [])
        ]
        self.save_equipment(twin)
        return twin

    def reported_test(self, service: Service) -> TestRecord | None:
        """The test of the last report of a service (the last test of the service without report)."""
        tests = self.tests_of_service(service)
        report = service.last_report
        if report is not None and service.folder is not None:
            for record in tests:
                if record.folder is not None and self._inside(record.folder, service.folder):
                    if record.folder.resolve().relative_to(service.folder.resolve()).as_posix() == report.test:
                        return record
        return max(tests, key=lambda r: r.started) if tests else None

    def inventory_twin(self, eut: Eut) -> Equipment | None:
        """The equipment of the inventory with the LE reference of an EUT (an own equipment calibrated by the laboratory)."""
        return next((e for e in self.equipment.values() if e.reference and e.reference == eut.id), None)

    @property
    def procedures_folder(self) -> Path:
        return self.root / FOLDERS["procedimiento"]

    # ── tests: folders and records ─────────────────────────────────────────
    def _external_roots_file(self) -> Path:
        return self.tests_folder / TEST_ROOTS_FILE

    def test_roots(self) -> list[Path]:
        """Folders that contain tests: ``ensayos/`` and ``servicios/`` of the library and the external folders added by the user."""
        return [self.tests_folder, self.services_folder] + self._external_roots()

    def _external_roots(self) -> list[Path]:
        roots: list[Path] = []
        path = self._external_roots_file()
        if path.is_file():
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError):
                data = {}
            for item in data.get("externas", []) or []:
                folder = Path(item)
                if folder not in roots and folder not in (self.tests_folder, self.services_folder):
                    roots.append(folder)
        return roots

    def add_test_root(self, folder: Path) -> None:
        folder = Path(folder).resolve()
        external = [p for p in self._external_roots() if p != folder]
        if any(folder == base.resolve() or self._inside(folder, base) for base in (self.tests_folder, self.services_folder)):
            return
        external.append(folder)
        dump_yaml({"formato": "calelektra/carpetas_ensayos@0.3", "externas": [str(p) for p in external]}, self._external_roots_file(),
                  header="Carpetas de ensayos externas a la biblioteca")

    def remove_test_root(self, folder: Path) -> None:
        external = [p for p in self._external_roots() if Path(p).resolve() != Path(folder).resolve()]
        dump_yaml({"formato": "calelektra/carpetas_ensayos@0.3", "externas": [str(p) for p in external]}, self._external_roots_file(),
                  header="Carpetas de ensayos externas a la biblioteca")

    @staticmethod
    def _inside(path: Path, folder: Path) -> bool:
        try:
            Path(path).resolve().relative_to(Path(folder).resolve())
        except ValueError:
            return False
        return True

    def load_test(self, folder: Path) -> TestRecord:
        path = Path(folder) / RECORD_FILE
        try:
            record = TestRecord.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        except (OSError, yaml.YAMLError, ValidationError, TypeError) as exc:
            raise LibraryError(f"No se puede leer el ensayo {path}: {exc}") from exc
        record.set_folder(Path(folder))
        return record

    def tests(self, root: Path | None = None) -> list[TestRecord]:
        """Tests under the test folders (or under ``root``), most recent first; unreadable ones are skipped."""
        records = []
        seen: set[Path] = set()
        for base in [Path(root)] if root is not None else self.test_roots():
            if not base.is_dir():
                continue
            for path in sorted(base.rglob(RECORD_FILE)):
                folder = path.parent.resolve()
                if folder in seen:
                    continue
                seen.add(folder)
                try:
                    records.append(self.load_test(path.parent))
                except LibraryError:
                    continue
        return sorted(records, key=lambda r: r.started, reverse=True)

    def test_folders(self, root: Path) -> list[Path]:
        """Sub-folders of ``root`` that organise tests (folders that are not tests themselves)."""
        if not root.is_dir():
            return []
        return sorted(p for p in root.iterdir() if p.is_dir() and not (p / RECORD_FILE).exists() and not p.name.startswith("."))

    def new_test_id(self, folder: Path, name: str) -> str:
        """Folder name of a new test: the name without accents or symbols, unique in ``folder``."""
        ascii_name = unicodedata.normalize("NFKD", name.strip()).encode("ascii", "ignore").decode("ascii")
        base = re.sub(r"[^A-Za-z0-9_.-]+", "_", ascii_name).strip("_.") or "ensayo"
        test_id, counter = base, 2
        while (Path(folder) / test_id).exists():
            test_id, counter = f"{base}_{counter}", counter + 1
        return test_id

    def new_test_record(self, folder: Path, name: str, procedure: ProcedureTemplate, operator: str | None = None) -> TestRecord:
        """Record of a test template launched in ``folder`` (``<folder>/<id>/ensayo.yaml``)."""
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        test_id = self.new_test_id(folder, name)
        record = TestRecord(
            id=test_id,
            name=name.strip() or test_id,
            operator=operator or None,
            started=datetime.now(),
            procedure={"id": procedure.id, "nombre": procedure.name, "version": procedure.version, "algoritmo": procedure.algorithm},
            template=procedure.to_yaml_dict(),
        )
        record.set_folder(folder / test_id)
        self.save_test(record)
        return record

    def save_test(self, record: TestRecord) -> Path:
        assert record.folder is not None
        record.folder.mkdir(parents=True, exist_ok=True)
        path = record.folder / RECORD_FILE
        dump_yaml(record.to_yaml_dict(), path, header=f"Ensayo {record.id} — registrado por CAL-ELEKTRA")
        return path

    def delete_test(self, test: "TestRecord | str | Path") -> None:
        if isinstance(test, TestRecord):
            folder = test.folder
        elif isinstance(test, Path):
            folder = test
        else:
            folder = next((r.folder for r in self.tests() if r.id == test), None)
        if folder is None or not (Path(folder) / RECORD_FILE).is_file():
            raise LibraryError(f"No existe el ensayo «{test}»")
        shutil.rmtree(folder)
