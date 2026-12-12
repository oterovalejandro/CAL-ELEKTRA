"""Bring a library to the coaxial cable of 0.15: ``cable`` and ``cable_medida`` become ``cable_coaxial``.

``python tools/migrar_cable_coaxial.py <biblioteca>`` (``docs/19_cable_coaxial.md`` §8). Every file it changes is
first copied to ``<biblioteca>/copia_antes_de_0.15/`` with its path, so nothing is lost (the files it rewrites lose
their comments; the copies keep them). It does, in this order:

1. the category ``cable_coaxial`` (that of the example library) replaces ``cable`` and ``cable_medida``;
2. the groups and the models of those categories pass to it; the obsolete fields are dropped; the maximum VSWR
   of a measurement cable becomes that of each connector (|Γ|/2 each: the same assembled VSWR) and its maximum
   insertion loss, a table of one band in dB/m with its length;
3. a model without group gets the group of its manufacturer («Cables <fabricante>»): every model of a cable
   goes in a group;
4. the length of a model goes to its cables (equipment of the inventory and EUT) that do not have one;
5. the categories of the roles and the paths of the setup templates are renamed.

Reading the library already does steps 1, 2 (but the VSWR and the loss) and 4 in memory, with a notice: this
makes them permanent. The library is not changed if it already has ``cable_coaxial`` and not the others.
"""

from __future__ import annotations

import re
import shutil
import unicodedata
import zipfile
from pathlib import Path
from typing import Any

import yaml

from calelektra.catalog.library import CABLE_CATEGORY, dump_yaml

OLD_CATEGORIES = ("cable", "cable_medida")
BACKUP_FOLDER = "copia_antes_de_0.15"
OBSOLETE = ("tolerancia_impedancia_ohm", "capacidad_pf_m", "apantallamiento_db", "vswr_max", "perdidas_insercion_max_db")


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _slug(text: str) -> str:
    """``cables_generico`` from «Genérico»: without accents, lower case, ``_`` between words."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", plain.lower()).strip("_") or "generico"


class CableMigration:
    def __init__(self, root: Path, category_file: Path):
        self.root = Path(root)
        self.category_file = Path(category_file)
        self.done: list[str] = []
        self.backed_up: set[Path] = set()

    def _backup(self, path: Path) -> None:
        if path in self.backed_up or not path.is_file():
            return
        target = self.root / BACKUP_FOLDER / path.relative_to(self.root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        self.backed_up.add(path)

    def _write(self, path: Path, data: dict[str, Any], what: str) -> None:
        self._backup(path)
        dump_yaml(data, path, header=f"Migrado a «cable coaxial» (0.15): {what}")
        self.done.append(f"{path.relative_to(self.root)}: {what}")

    def needed(self) -> bool:
        folder = self.root / "catalogo" / "categorias"
        return any((folder / f"{old}.yaml").is_file() for old in OLD_CATEGORIES)

    def run(self) -> list[str]:
        if not self.needed():
            return []
        categories = self.root / "catalogo" / "categorias"
        target = categories / f"{CABLE_CATEGORY}.yaml"
        if not target.is_file():
            shutil.copy2(self.category_file, target)
            self.done.append(f"{target.relative_to(self.root)}: categoría «Cable coaxial»")
        for old in OLD_CATEGORIES:
            path = categories / f"{old}.yaml"
            if path.is_file():
                self._backup(path)
                path.unlink()
                self.done.append(f"{path.relative_to(self.root)}: eliminada (la sustituye «cable_coaxial»)")
        groups = self._groups()
        models = self._models(groups)
        self._lengths(models)
        self._templates()
        return self.done

    def _groups(self) -> dict[str, dict[str, Any]]:
        groups: dict[str, dict[str, Any]] = {}
        for path in sorted((self.root / "catalogo" / "grupos").glob("*.yaml")):
            data = _load(path)
            if data.get("categoria") in (*OLD_CATEGORIES, CABLE_CATEGORY):
                groups[str(data.get("id"))] = data
                if data.get("categoria") in OLD_CATEGORIES or any(key in (data.get("campos") or {}) for key in OBSOLETE):
                    data["categoria"] = CABLE_CATEGORY
                    data["campos"] = {k: v for k, v in (data.get("campos") or {}).items() if k not in OBSOLETE}
                    self._write(path, data, "grupo de cable coaxial")
        return groups

    def _models(self, groups: dict[str, dict[str, Any]]) -> dict[str, tuple[Path, dict[str, Any], float | None]]:
        """The models of cables, with the length they had (it goes to their cables)."""
        found: dict[str, tuple[Path, dict[str, Any], float | None]] = {}
        new_groups: dict[str, dict[str, Any]] = {}
        for path in sorted((self.root / "catalogo" / "modelos").glob("*.yaml")):
            data = _load(path)
            if data.get("categoria") not in (*OLD_CATEGORIES, CABLE_CATEGORY):
                continue
            fields = dict(data.get("campos") or {})
            length = fields.pop("longitud_m", None)
            vswr_max, loss_max = fields.get("vswr_max"), fields.get("perdidas_insercion_max_db")
            if vswr_max is not None and fields.get("vswr_conector_a") is None and float(vswr_max) >= 1:
                gamma = (float(vswr_max) - 1) / (float(vswr_max) + 1) / 2  # half the reflection on each connector
                fields["vswr_conector_a"] = fields["vswr_conector_b"] = round((1 + gamma) / (1 - gamma), 4)
            if loss_max is not None and length and fields.get("atenuacion_bandas") is None and fields.get("k1_atenuacion") is None:
                span = fields.get("rango_frecuencia")
                upper = span[1] if isinstance(span, (list, tuple)) and len(span) == 2 else None
                band: dict[str, Any] = {"valor": round(float(loss_max) / float(length), 4)}
                if upper not in (None, "", "DC"):
                    band = {"hasta": upper, **band}
                fields.update({"tipo_especificacion": "tabla", "longitud_normalizacion_k": "1 m", "atenuacion_bandas": [band]})
            data["campos"] = {k: v for k, v in fields.items() if k not in OBSOLETE}
            data["categoria"] = CABLE_CATEGORY
            if not data.get("grupo") or data["grupo"] not in groups:
                manufacturer = str(data.get("fabricante") or "Genérico")
                group_id = f"cables_{_slug(manufacturer)}"
                group = groups.get(group_id) or new_groups.setdefault(
                    group_id,
                    {
                        "formato": "calelektra/grupo@0.3",
                        "id": group_id,
                        "nombre": f"Cables {manufacturer}",
                        "categoria": CABLE_CATEGORY,
                        "fabricante": manufacturer,
                        "criterio": "familia",
                        "descripcion": "Creado al migrar a «cable coaxial» (0.15): revise qué modelos son de la misma familia.",
                        "conectores": [],
                    },
                )
                for key in ("conector_a", "conector_b"):
                    connector = fields.get(key)
                    family = connector.get("familia") if isinstance(connector, dict) else None
                    if family and family not in group.setdefault("conectores", []):
                        group["conectores"].append(family)
                data["grupo"] = group_id
            self._write(path, data, "modelo de cable coaxial" + (f"; su longitud ({length:g} m) pasa a sus cables" if length else ""))
            found[str(data.get("id"))] = (path, data, float(length) if length is not None else None)
        for group_id, group in new_groups.items():
            path = self.root / "catalogo" / "grupos" / f"{group_id}.yaml"
            self._write(path, group, "grupo creado para sus modelos")
        return found

    def _lengths(self, models: dict[str, tuple[Path, dict[str, Any], float | None]]) -> None:
        units = [(path, "modelo") for path in sorted((self.root / "catalogo" / "equipos").glob("*.yaml"))]
        units += [(path, "modelo_catalogo") for path in sorted((self.root / "servicios").glob("*/eut.yaml"))]
        for path, key in units:
            data = _load(path)
            model = models.get(str(data.get(key)))
            if model is None or model[2] is None:
                continue
            fields = dict(data.get("campos") or {})
            if fields.get("longitud_m") is not None:
                continue
            fields["longitud_m"] = model[2]
            data["campos"] = fields
            self._write(path, data, f"longitud {model[2]:g} m (de su modelo)")

    def _templates(self) -> None:
        def renamed(items: Any) -> Any:
            if isinstance(items, str):
                items = [items]
            if not isinstance(items, list):
                return items
            return list(dict.fromkeys(CABLE_CATEGORY if item in OLD_CATEGORIES else item for item in items))

        for path in sorted((self.root / "hardware_setups" / "plantillas").glob("*.yaml")):
            data = _load(path)
            changed = False
            for role in (data.get("roles") or {}).values():
                if isinstance(role, dict) and "categoria" in role and renamed(role["categoria"]) != role["categoria"]:
                    role["categoria"], changed = renamed(role["categoria"]), True
            for route in (data.get("caminos") or {}).values():
                if isinstance(route, dict) and "categorias" in route and renamed(route["categorias"]) != route["categorias"]:
                    route["categorias"], changed = renamed(route["categorias"]), True
            if changed:
                self._write(path, data, "categorías de los roles y los caminos")


def migrate_cable_categories(root: str | Path, category_file: str | Path | None = None) -> list[str]:
    """Migrate a library (``docs/19`` §8); ``category_file``: the category ``cable_coaxial`` (that of the example)."""
    if category_file is None:
        from calelektra.gui.app import EXAMPLE_LIBRARY

        category_file = EXAMPLE_LIBRARY / "catalogo" / "categorias" / f"{CABLE_CATEGORY}.yaml"
    return CableMigration(Path(root), Path(category_file)).run()


# ── directional couplers (0.17 and 0.18) ────────────────────────────────────
COUPLER_CATEGORY = "acoplador"
COUPLER_BACKUP_FOLDER = "copia_antes_de_0.18"
COUPLER_MARKERS = ("acoplamiento_min_db", "vswr_linea_principal_max")  # fields of the specification by bands (0.16)


def coupler_category_outdated(category: Any) -> str | None:
    """Why the category ``acoplador`` of a library is older than the program (None if it is current)."""
    fields = getattr(category, "fields", {}) or {}
    if any(key not in fields for key in COUPLER_MARKERS):
        return "su especificación no admite bandas de frecuencia (es anterior a la versión 0.16)"
    if any(fields[key].level not in ("ambos", "equipo") for key in COUPLER_MARKERS):
        return "cada equipo no puede tener sus tolerancias propias (es de la versión 0.16)"
    nominal = fields.get("acoplamiento_nominal_db")
    if getattr(category, "group_required", False) or (nominal is not None and nominal.level == "grupo"):
        return "sus modelos deben ir en un grupo y el acoplamiento nominal es del grupo (es de la versión 0.17)"
    return None


COUPLER_SETUP_TEMPLATE = "acoplador_4p"
OLD_LOAD_ROLES = ("carga_1", "carga_2")  # the loads of the setups of couplers before 0.17: now those of the kit


class CouplerMigration:
    """The category ``acoplador`` of the example replaces that of the library (a model may have no group since 0.18);
    the setup template ``acoplador_4p`` with loads is replaced (the free ports go on the loads of the kit) and its
    setups lose their loads; the nominal coupling of the groups and the values of the specification that the test
    templates gave go to the models (0.18)."""

    def __init__(self, root: Path, category_file: Path, template_file: Path | None = None):
        self.root = Path(root)
        self.category_file = Path(category_file)
        self.template_file = Path(template_file) if template_file is not None else None
        self.done: list[str] = []

    def _backup(self, path: Path) -> None:
        target = self.root / COUPLER_BACKUP_FOLDER / path.relative_to(self.root)
        if path.is_file() and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)

    def _template_path(self) -> Path | None:
        path = self.root / "hardware_setups" / "plantillas" / f"{COUPLER_SETUP_TEMPLATE}.yaml"
        if not path.is_file():
            return None
        roles = _load(path).get("roles") or {}
        return path if any(role in roles for role in OLD_LOAD_ROLES) else None

    def needed(self) -> bool:
        if self.template_file is not None and self._template_path() is not None:
            return True
        return self._category_needed() or bool(self._group_values()) or bool(self._template_values())

    # ── 0.18: the nominal coupling and the specification are of the models ──
    SPEC_KEYS = (
        "acoplamiento_min_db", "acoplamiento_max_db", "tolerancia_acoplamiento_db", "perdidas_insercion_max_db",
        "directividad_min_db", "aislamiento_min_db", "vswr_linea_principal_max", "vswr_acoplados_max",
    )  # fmt: skip

    def _group_values(self) -> dict[Path, dict[str, Any]]:
        """Groups of couplers that give the nominal coupling (before 0.18): path → their data."""
        found = {}
        for path in sorted((self.root / "catalogo" / "grupos").glob("*.yaml")):
            data = _load(path)
            if data.get("categoria") == COUPLER_CATEGORY and "acoplamiento_nominal_db" in (data.get("campos") or {}):
                found[path] = data
        return found

    def _template_values(self) -> dict[Path, dict[str, Any]]:
        """Test templates that give values of the specification of a coupler or the single tolerance of 0.16 – 0.17."""
        found = {}
        for path in sorted((self.root / "procedimientos").glob("*.yaml")):
            data = _load(path)
            criteria = data.get("criterios_acoplador") or {}
            if any(key in criteria for key in (*self.SPEC_KEYS, "tolerancia_adicional_db")):
                found[path] = data
        return found

    def _to_models(self, group_id: str | None, values: dict[str, Any], what: str) -> None:
        """Values of a group or a template to the models of the group that do not give them."""
        for path in sorted((self.root / "catalogo" / "modelos").glob("*.yaml")):
            data = _load(path)
            if data.get("categoria") != COUPLER_CATEGORY or not group_id or data.get("grupo") != group_id:
                continue
            fields = dict(data.get("campos") or {})
            added = {key: value for key, value in values.items() if fields.get(key) is None and value is not None}
            if not added:
                continue
            self._backup(path)
            data["campos"] = {**fields, **added}
            dump_yaml(data, path, header=f"Migrado a los acopladores de 0.18: {what}")
            self.done.append(f"{path.relative_to(self.root)}: {', '.join(added)} ({what})")

    def _specification_to_models(self) -> None:
        for path, data in self._group_values().items():
            fields = dict(data.get("campos") or {})
            self._to_models(str(data.get("id")), {"acoplamiento_nominal_db": fields.pop("acoplamiento_nominal_db")}, "acoplamiento nominal de su grupo")
            self._backup(path)
            data["campos"] = fields
            if data.get("criterio") == "rango y acoplamiento":
                data["criterio"] = "rango de frecuencia"
            dump_yaml(data, path, header="Migrado a los acopladores de 0.18: el acoplamiento nominal es de cada modelo")
            self.done.append(f"{path.relative_to(self.root)}: sin acoplamiento nominal (pasa a sus modelos)")
        for path, data in self._template_values().items():
            criteria = dict(data.get("criterios_acoplador") or {})
            values = {key: criteria.pop(key) for key in self.SPEC_KEYS if key in criteria}
            if values:
                self._to_models(data.get("grupo"), values, f"criterios de la plantilla de ensayo «{data.get('id')}»")
            legacy = criteria.pop("tolerancia_adicional_db", None)
            tolerances = dict(criteria.get("tolerancias_adicionales") or {})
            if legacy:
                tolerances.setdefault("perdida_insercion_db", legacy)
                tolerances.setdefault("acoplamiento_db", legacy)
            criteria["tolerancias_adicionales"] = tolerances
            self._backup(path)
            data["criterios_acoplador"] = criteria
            dump_yaml(data, path, header="Migrado a los acopladores de 0.18: la plantilla solo da tolerancias adicionales")
            self.done.append(f"{path.relative_to(self.root)}: solo tolerancias adicionales (los valores, a los modelos de su grupo)")

    def _category_needed(self) -> bool:
        path = self.root / "catalogo" / "categorias" / f"{COUPLER_CATEGORY}.yaml"
        if not path.is_file():
            return False
        data = _load(path)
        fields = data.get("campos") or {}
        levels = [str((fields.get(key) or {}).get("nivel", "ambos")) if isinstance(fields.get(key), dict) else "" for key in COUPLER_MARKERS]
        nominal = fields.get("acoplamiento_nominal_db")
        old_group = bool(data.get("requiere_grupo")) or (isinstance(nominal, dict) and nominal.get("nivel") == "grupo")
        return any(key not in fields for key in COUPLER_MARKERS) or any(level not in ("ambos", "equipo") for level in levels) or old_group

    def run(self) -> list[str]:
        if not self.needed():
            return []
        self._setups()
        self._specification_to_models()
        if not self._category_needed():
            return self.done
        target = self.root / "catalogo" / "categorias" / f"{COUPLER_CATEGORY}.yaml"
        self._backup(target)
        shutil.copy2(self.category_file, target)
        self.done.append(f"{target.relative_to(self.root)}: categoría «Acoplador direccional» de 0.18 (especificación por bandas, grupo opcional)")
        # since 0.18 a coupler needs no group: only a reference to a group that does not exist is dropped
        groups = {str(_load(p).get("id")) for p in (self.root / "catalogo" / "grupos").glob("*.yaml")}
        for path in sorted((self.root / "catalogo" / "modelos").glob("*.yaml")):
            data = _load(path)
            if data.get("categoria") != COUPLER_CATEGORY or not data.get("grupo") or data["grupo"] in groups:
                continue
            self._backup(path)
            missing = data.pop("grupo")
            dump_yaml(data, path, header="Migrado a los acopladores de 0.18: sin grupo")
            self.done.append(f"{path.relative_to(self.root)}: sin grupo (el grupo «{missing}» no existe)")
        return self.done

    def _setups(self) -> None:
        """The template of the setups of couplers without loads (those of the kit), and its setups without them."""
        template = self._template_path() if self.template_file is not None else None
        if template is None:
            return
        self._backup(template)
        shutil.copy2(self.template_file, template)
        self.done.append(f"{template.relative_to(self.root)}: los puertos libres del acoplador van a las cargas del kit")
        for path in sorted((self.root / "hardware_setups" / "configurados").glob("*.yaml")):
            data = _load(path)
            assignments = data.get("asignaciones") or {}
            if data.get("plantilla") != COUPLER_SETUP_TEMPLATE or not any(role in assignments for role in OLD_LOAD_ROLES):
                continue
            self._backup(path)
            data["asignaciones"] = {key: value for key, value in assignments.items() if key not in OLD_LOAD_ROLES}
            dump_yaml(data, path, header="Migrado a los acopladores de 0.17: sin cargas (las del kit)")
            self.done.append(f"{path.relative_to(self.root)}: sin cargas propias (las del kit de calibración)")


def migrate_coupler_category(root: str | Path, category_file: str | Path | None = None, template_file: str | Path | None = None) -> list[str]:
    """Bring the directional couplers of a library to 0.18 (``docs/20`` §9); the category and the setup template
    are those of the example library unless given."""
    from calelektra.gui.app import EXAMPLE_LIBRARY

    if category_file is None:
        category_file = EXAMPLE_LIBRARY / "catalogo" / "categorias" / f"{COUPLER_CATEGORY}.yaml"
    if template_file is None:
        template_file = EXAMPLE_LIBRARY / "hardware_setups" / "plantillas" / f"{COUPLER_SETUP_TEMPLATE}.yaml"
    return CouplerMigration(Path(root), Path(category_file), Path(template_file)).run()


# ── attenuators (0.19) ──────────────────────────────────────────────────────
ATTENUATOR_CATEGORY = "atenuador"
ATTENUATOR_BACKUP_FOLDER = "copia_antes_de_0.19"
TWO_PORT_TEMPLATES = ("camino_rf_2p_s", "camino_rf_2p_s21")  # the hardware setups of a cable: also those of an attenuator
ATTENUATOR_REPORT = "informes/certificado_atenuador.docx"
ATTENUATOR_UPDATE_BACKUP = "copia_antes_de_0.20"
# 0.19 → 0.20: the attenuation is only the nominal with its tolerances; the variation with the temperature is the coefficient
ATTENUATOR_OBSOLETE = ("atenuacion_min_db", "atenuacion_max_db", "variacion_temperatura_db")


def migrate_attenuators(root: str | Path, example: str | Path | None = None) -> list[str]:
    """Add the attenuators to a library of before 0.19 (``docs/21``): the category «atenuador» and the Word template of
    its certificate of the example library, and «atenuador» in the paths and the DUT of the setup templates of 2 ports
    (its EUT in ``camino_rf_2p_s``). What it changes is copied before to ``copia_antes_de_0.19/``; nothing twice.

    A library of 0.19 goes to 0.20 (copies in ``copia_antes_de_0.20/``): the category and the template of the
    certificate of the example; in the models and the EUT, a minimum and a maximum of the attenuation become the
    tolerances of the nominal and the variation with the temperature goes; the templates of test lose the additional
    tolerance of the flatness (it is a tolerance of the manufacturer)."""
    root = Path(root)
    if example is None:
        from calelektra.gui.app import EXAMPLE_LIBRARY

        example = EXAMPLE_LIBRARY
    example = Path(example)
    done: list[str] = []

    def backup(path: Path) -> None:
        target = root / ATTENUATOR_BACKUP_FOLDER / path.relative_to(root)
        if path.is_file() and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)

    def update(path: Path) -> None:  # a file of 0.19, before replacing it
        target = root / ATTENUATOR_UPDATE_BACKUP / path.relative_to(root)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)

    category = root / "catalogo" / "categorias" / f"{ATTENUATOR_CATEGORY}.yaml"
    if not category.is_file():
        category.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(example / "catalogo" / "categorias" / f"{ATTENUATOR_CATEGORY}.yaml", category)
        done.append(f"{category.relative_to(root)}: categoría «Atenuador»")
    elif "temperatura_referencia_c" not in ((_load(category).get("campos") or {})):  # the category of 0.19
        update(category)
        shutil.copy2(example / "catalogo" / "categorias" / f"{ATTENUATOR_CATEGORY}.yaml", category)
        done.append(f"{category.relative_to(root)}: categoría «Atenuador» de 0.20 (rango del grupo, solo nominal ± tolerancia)")
    report = root / ATTENUATOR_REPORT
    if not report.is_file() and (example / ATTENUATOR_REPORT).is_file():
        report.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(example / ATTENUATOR_REPORT, report)
        done.append(f"{report.relative_to(root)}: plantilla del certificado del atenuador")
    elif report.is_file() and (example / ATTENUATOR_REPORT).is_file() and _attenuator_report_0_19(report):
        update(report)
        shutil.copy2(example / ATTENUATOR_REPORT, report)
        done.append(f"{report.relative_to(root)}: plantilla del certificado del atenuador de 0.20 (tablas en vertical, retardo opcional)")
    for path in sorted((root / "catalogo" / "modelos").glob("*.yaml")) + sorted((root / "servicios").glob("*/eut.yaml")):
        data = _load(path)
        if data.get("categoria") != ATTENUATOR_CATEGORY or not isinstance(data.get("campos"), dict):
            continue
        changes = _attenuator_fields_0_20(data["campos"])
        if changes:
            update(path)
            dump_yaml(data, path, header="Migrado a 0.20: la atenuación, solo nominal ± tolerancias")
            done.append(f"{path.relative_to(root)}: {', '.join(changes)}")
    for path in sorted((root / "procedimientos").glob("*.yaml")):
        data = _load(path)
        tolerances = ((data.get("criterios_atenuador") or {}).get("tolerancias_adicionales") or {})
        if "planitud_db" in tolerances:
            update(path)
            tolerances.pop("planitud_db")
            dump_yaml(data, path, header="Migrado a 0.20: la planitud es una tolerancia del fabricante, no de la plantilla")
            done.append(f"{path.relative_to(root)}: sin la tolerancia adicional de la planitud")
    for name in TWO_PORT_TEMPLATES:
        path = root / "hardware_setups" / "plantillas" / f"{name}.yaml"
        if not path.is_file():
            continue
        data = _load(path)
        changed = []
        for key, path_def in (data.get("caminos") or {}).items():
            categories = list(path_def.get("categorias") or [])
            if categories and ATTENUATOR_CATEGORY not in categories:
                path_def["categorias"] = categories + [ATTENUATOR_CATEGORY]
                changed.append(f"camino {key}")
        if name == "camino_rf_2p_s":
            role = (data.get("roles") or {}).get("dut") or {}
            categories = role.get("categoria")
            categories = [categories] if isinstance(categories, str) else list(categories or [])
            if categories and ATTENUATOR_CATEGORY not in categories:
                role["categoria"] = categories + [ATTENUATOR_CATEGORY]
                changed.append("DUT")
        if changed:
            backup(path)
            dump_yaml(data, path, header="Migrado a 0.19: los atenuadores, con el hardware setup de un cable")
            done.append(f"{path.relative_to(root)}: atenuador en {', '.join(changed)}")
    return done


def _attenuator_report_0_19(path: Path) -> bool:
    """The template of the certificate of an attenuator of 0.19: its tables in landscape, with the flatness."""
    try:
        with zipfile.ZipFile(path) as archive:
            text = archive.read("word/document.xml").decode("utf-8", errors="replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return False
    return "caracterizacion_retardo" not in text and ('w:orient="landscape"' in text or "planitud" in text)


def _attenuator_fields_0_20(fields: dict[str, Any]) -> list[str]:
    """The fields of a model or an EUT of attenuator of 0.19 as those of 0.20: a minimum and a maximum become the
    tolerances around the nominal (if there is one and no tolerance); the variation with the temperature goes."""
    from calelektra.core.bands import BandValues

    changes: list[str] = []
    low, high = fields.get("atenuacion_min_db"), fields.get("atenuacion_max_db")
    nominal = fields.get("atenuacion_nominal_db")
    has_tolerance = any(fields.get(key) not in (None, "") for key in ("tolerancia_atenuacion_inferior_db", "tolerancia_atenuacion_superior_db"))
    if (low not in (None, "") or high not in (None, "")) and isinstance(nominal, (int, float)) and not has_tolerance:
        for key, value, sign in (("tolerancia_atenuacion_inferior_db", low, -1.0), ("tolerancia_atenuacion_superior_db", high, 1.0)):
            if value in (None, ""):
                continue
            try:
                bands = BandValues.parse(value).map(lambda v, s=sign: round(s * (v - float(nominal)), 6))
            except ValueError:
                continue
            fields[key] = bands.to_yaml()
        changes.append("mínimo y máximo de la atenuación como tolerancias de la nominal")
    for key in ATTENUATOR_OBSOLETE:
        if key in fields:
            fields.pop(key)
            if key == "variacion_temperatura_db":
                changes.append("sin la variación con la temperatura (la da el coeficiente)")
    if (low not in (None, "") or high not in (None, "")) and not changes:
        changes.append("sin la atenuación mínima y máxima (sin nominal: hay que dar la nominal y sus tolerancias)")
    return changes


# ── 0.21: current probes and their JIG (docs/22) ────────────────────────────
PROBE_BACKUP_FOLDER = "copia_antes_de_0.21"
PROBE_CATEGORIES = ("jig", "sonda_corriente")
PROBE_SETUP_TEMPLATE = "sonda_corriente_jig"
PROBE_REPORTS = ("informes/certificado_sonda_corriente.docx", "informes/certificado_jig.docx")
# 0.21 → 0.22: the V/I ratio, a value or a formula of f (the cut-off frequencies of 0.21 become its formula); the
# datasheet of a probe, only its peak current, its outer diameter and its operating temperature; the factor of the
# certificates, always V/I; a JIG without the field «norma» (it only names a group); the certificates with equations
PROBE_UPDATE_BACKUP = "copia_antes_de_0.22"
PROBE_CUTOFFS = ("frecuencia_corte_inferior", "frecuencia_corte_superior")
PROBE_REPORT_MARKERS = {PROBE_REPORTS[0]: "ecuacion_il", PROBE_REPORTS[1]: "if perdida_insercion"}  # in those of 0.22


def probe_category_outdated(category: Any) -> str | None:
    """Why the category ``sonda_corriente`` of a library is older than the program (None if it is current)."""
    if "relacion_v_i_formula" not in (getattr(category, "fields", {}) or {}):
        return "su relación V/I no admite una fórmula de la frecuencia (es de la versión 0.21)"
    return None


def migrate_current_probes(root: str | Path, example: str | Path | None = None) -> list[str]:
    """Add the current probes and their JIG to a library of before 0.21 (``docs/22``): the categories «jig» and
    «sonda_corriente», the setup template of a probe in its JIG and the Word templates of their certificates of the
    example library, and «jig» in the DUT of the setup template of 2 ports (``camino_rf_2p_s``: the calibration of a
    JIG). What it changes is copied before to ``copia_antes_de_0.21/``; nothing twice. The groups (of probes: by
    reference JIG and connector), the models, the JIG of the inventory, the setups and the test templates are made
    later in the program.

    A library of 0.21 goes to 0.22 (copies in ``copia_antes_de_0.22/``): the categories and the templates of the
    certificates of the example; in the models and the EUT of probes, a V/I with cut-off frequencies becomes its
    formula of f (``legacy_formula``) and the fields that left the datasheet go; the templates of test lose their
    factor (always V/I); the models and the EUT of JIG lose the field «norma»."""
    root = Path(root)
    if example is None:
        from calelektra.gui.app import EXAMPLE_LIBRARY

        example = EXAMPLE_LIBRARY
    example = Path(example)
    done: list[str] = []

    def update(path: Path) -> None:  # a file of 0.21, before changing it
        target = root / PROBE_UPDATE_BACKUP / path.relative_to(root)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)

    for name in PROBE_CATEGORIES:
        target = root / "catalogo" / "categorias" / f"{name}.yaml"
        label = "JIG de calibración" if name == "jig" else "Sonda de corriente"
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(example / "catalogo" / "categorias" / f"{name}.yaml", target)
            done.append(f"{target.relative_to(root)}: categoría «{label}»")
        elif _probe_category_0_21(name, target):
            update(target)
            shutil.copy2(example / "catalogo" / "categorias" / f"{name}.yaml", target)
            what = "sin el campo «norma», límites por bandas" if name == "jig" else "relación V/I como valor o fórmula de f, hoja de datos reducida"
            done.append(f"{target.relative_to(root)}: categoría «{label}» de 0.22 ({what})")
    template = root / "hardware_setups" / "plantillas" / f"{PROBE_SETUP_TEMPLATE}.yaml"
    if not template.is_file():
        template.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(example / "hardware_setups" / "plantillas" / f"{PROBE_SETUP_TEMPLATE}.yaml", template)
        done.append(f"{template.relative_to(root)}: plantilla de setup de una sonda en su JIG")
    for report in PROBE_REPORTS:
        target = root / report
        if not target.is_file() and (example / report).is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(example / report, target)
            done.append(f"{target.relative_to(root)}: plantilla del certificado")
        elif target.is_file() and (example / report).is_file() and not _docx_contains(target, PROBE_REPORT_MARKERS[report]):
            update(target)
            shutil.copy2(example / report, target)
            what = "ecuaciones de Word, tablas en Arial 9 y horizontales" if report == PROBE_REPORTS[0] else "pérdida de inserción solo si se declara"
            done.append(f"{target.relative_to(root)}: plantilla del certificado de 0.22 ({what})")
    obsolete = set((_load(example / "catalogo" / "categorias" / "sonda_corriente.yaml").get("campos_obsoletos") or []))
    for path in sorted((root / "catalogo" / "modelos").glob("*.yaml")) + sorted((root / "servicios").glob("*/eut.yaml")):
        data = _load(path)
        fields = data.get("campos")
        if not isinstance(fields, dict):
            continue
        if data.get("categoria") == "sonda_corriente":
            changes = _probe_fields_0_22(fields, obsolete)
        elif data.get("categoria") == "jig" and "norma" in fields:
            fields.pop("norma")
            changes = ["sin el campo «norma» (solo da nombre a un grupo)"]
        else:
            continue
        if changes:
            update(path)
            dump_yaml(data, path, header="Migrado a 0.22: relación V/I como valor o fórmula de f; hoja de datos reducida")
            done.append(f"{path.relative_to(root)}: {', '.join(changes)}")
    for path in sorted((root / "procedimientos").glob("*.yaml")):
        data = _load(path)
        criteria = data.get("criterios_sonda")
        if isinstance(criteria, dict) and "factor" in criteria:
            update(path)
            factor = criteria.pop("factor")
            dump_yaml(data, path, header="Migrado a 0.22: el factor de los certificados de sondas es siempre V/I")
            note = " (era I/V: el certificado da ahora V/I)" if str(factor).strip().upper() == "I/V" else ""
            done.append(f"{path.relative_to(root)}: sin el factor, siempre V/I{note}")
    path = root / "hardware_setups" / "plantillas" / "camino_rf_2p_s.yaml"
    if path.is_file():
        data = _load(path)
        role = (data.get("roles") or {}).get("dut") or {}
        categories = role.get("categoria")
        categories = [categories] if isinstance(categories, str) else list(categories or [])
        if categories and "jig" not in categories:
            target = root / PROBE_BACKUP_FOLDER / path.relative_to(root)
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
            role["categoria"] = categories + ["jig"]
            dump_yaml(data, path, header="Migrado a 0.21: los JIG de calibración de sondas, con el hardware setup de un cable")
            done.append(f"{path.relative_to(root)}: JIG en el DUT")
    return done


def _docx_contains(path: Path, text: str) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            return text in archive.read("word/document.xml").decode("utf-8", errors="replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return True  # not a template we know: left as it is


def _probe_category_0_21(name: str, path: Path) -> bool:
    """The category «sonda_corriente» or «jig» of 0.21: without the formula of the V/I, with the field «norma»."""
    fields = _load(path).get("campos") or {}
    return "norma" in fields if name == "jig" else "relacion_v_i_formula" not in fields


def _probe_fields_0_22(fields: dict[str, Any], obsolete: set[str]) -> list[str]:
    """The fields of a model or an EUT of probe of 0.21 as those of 0.22: a V/I with cut-off frequencies becomes its
    formula of f (as the laboratory writes it), and the fields that left the datasheet go."""
    from calelektra.procedures.probe import FORMULA_KEY, NOMINAL_KEY, _frequency, _number, legacy_formula

    changes: list[str] = []
    nominal = _number(fields.get(NOMINAL_KEY))
    f_low, f_high = (_frequency(fields.get(key)) for key in PROBE_CUTOFFS)
    if nominal and (f_low or f_high) and not str(fields.get(FORMULA_KEY) or "").strip():
        fields[FORMULA_KEY] = legacy_formula(nominal, f_low, f_high)
        fields.pop(NOMINAL_KEY)
        changes.append(f"relación V/I con sus frecuencias de corte como fórmula de f: {fields[FORMULA_KEY]}")
    gone = sorted(key for key in fields if key in obsolete)
    for key in gone:
        fields.pop(key)
    if gone:
        changes.append(f"sin {', '.join(gone)} (fuera de la hoja de datos)")
    return changes


# ── antennas grouped by type (0.23.2) ───────────────────────────────────────
ANTENNA_UPDATE_BACKUP = "copia_antes_de_0.23.2"
ANTENNA_REPORT = "informes/certificado_antena.docx"
ANTENNA_REPORT_MARKER = "columna_especificacion"  # the template of 0.23.2: the column of the criteria, without the budget


def antenna_category_outdated(category: Any) -> str | None:
    """Why the category ``antena`` of a library is older than the program (None if it is current)."""
    if category is None:
        return None
    if not getattr(category, "group_required", False) or "tipo" not in (getattr(category, "group_fields", None) or []):
        return "sus modelos no se agrupan por tipo de antena (es anterior a 0.23.2)"
    return None


def migrate_antenna_groups(root: str | Path, example: str | Path | None = None) -> list[str]:
    """Bring the antennas of a library of 0.23 or 0.23.1 to 0.23.2 (``docs/24`` §3): the category «antena» of the
    example (grouped by type, without the manufacturer in the group), a group per type of antenna of its models
    («antenas_<tipo>»), each model in the group of its type (its type goes to the group), the EUT and the test templates
    of antennas in the group of their model and the template of the certificate of the example (without the budget).
    What it changes is copied before to ``copia_antes_de_0.23.2/``; nothing twice."""
    from calelektra.antennas.defaults import ANTENNA_TYPES, GROUP_NAMES, group_id_for

    root = Path(root)
    if example is None:
        from calelektra.gui.app import EXAMPLE_LIBRARY

        example = EXAMPLE_LIBRARY
    example = Path(example)
    done: list[str] = []

    def update(path: Path) -> None:  # a file of before 0.23.2, before changing it
        target = root / ANTENNA_UPDATE_BACKUP / path.relative_to(root)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)

    category = root / "catalogo" / "categorias" / "antena.yaml"
    source = example / "catalogo" / "categorias" / "antena.yaml"
    if not category.is_file():
        category.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, category)
        done.append(f"{category.relative_to(root)}: categoría «Antena» de 0.23.2")
    else:
        data = _load(category)
        if not data.get("requiere_grupo") or "tipo" not in (data.get("campos_grupo") or []):
            update(category)
            shutil.copy2(source, category)
            done.append(f"{category.relative_to(root)}: categoría «Antena» de 0.23.2 (agrupada por tipo de antena, el grupo sin fabricante)")
    groups_folder = root / "catalogo" / "grupos"
    group_kinds = {path.stem: (_load(path).get("campos") or {}).get("tipo") for path in groups_folder.glob("*.yaml") if _load(path).get("categoria") == "antena"}
    model_groups: dict[str, str] = {}
    for path in sorted((root / "catalogo" / "modelos").glob("*.yaml")):
        data = _load(path)
        if data.get("categoria") != "antena" or not data.get("id"):
            continue
        if data.get("grupo"):
            model_groups[str(data["id"])] = str(data["grupo"])
            continue
        fields = data.get("campos") if isinstance(data.get("campos"), dict) else {}
        kind = fields.get("tipo")
        if kind not in ANTENNA_TYPES:
            done.append(f"{path.relative_to(root)}: sin tipo de antena reconocido; elija su grupo en el catálogo")
            continue
        group_id = group_id_for(kind)
        if group_id not in group_kinds:
            group_path = groups_folder / f"{group_id}.yaml"
            group_path.parent.mkdir(parents=True, exist_ok=True)
            group = {
                "formato": "calelektra/grupo@0.3",
                "id": group_id,
                "nombre": GROUP_NAMES.get(kind, ANTENNA_TYPES[kind]),
                "categoria": "antena",
                "criterio": "tipo de antena",
                "campos": {"tipo": kind},
            }
            dump_yaml(group, group_path, header="Creado en la migración a 0.23.2: las antenas se agrupan por su tipo")
            group_kinds[group_id] = kind
            done.append(f"{group_path.relative_to(root)}: grupo «{group['nombre']}»")
        update(path)
        fields.pop("tipo", None)
        data["grupo"] = group_id
        dump_yaml(data, path, header="Migrado a 0.23.2: las antenas se agrupan por su tipo (el grupo lo da)")
        model_groups[str(data["id"])] = group_id
        done.append(f"{path.relative_to(root)}: en el grupo «{group_id}»")
    eut_groups: dict[str, str] = {}
    for path in sorted((root / "servicios").glob("*/eut.yaml")):
        data = _load(path)
        model = str(data.get("modelo_catalogo") or "")
        if model not in model_groups:
            continue
        reference = str(data.get("referencia") or path.parent.name)
        if data.get("grupo"):
            eut_groups[reference] = str(data["grupo"])
            continue
        update(path)
        data["grupo"] = model_groups[model]
        dump_yaml(data, path, header="Migrado a 0.23.2: el EUT en el grupo de su tipo de antena")
        eut_groups[reference] = model_groups[model]
        done.append(f"{path.relative_to(root)}: en el grupo «{model_groups[model]}»")
    for path in sorted((root / "procedimientos").glob("*.yaml")):
        data = _load(path)
        if data.get("algoritmo") != "vna_antena" or data.get("grupo"):
            continue
        group_id = eut_groups.get(str(data.get("eut") or ""))
        if group_id is None:
            done.append(f"{path.relative_to(root)}: sin grupo (su EUT no tiene); elíjalo en el editor de plantillas")
            continue
        update(path)
        data["grupo"] = group_id
        dump_yaml(data, path, header="Migrado a 0.23.2: la plantilla de ensayo, del grupo del tipo de su antena")
        done.append(f"{path.relative_to(root)}: del grupo «{group_id}»")
    report = root / ANTENNA_REPORT
    if (example / ANTENNA_REPORT).is_file() and (not report.is_file() or not _docx_contains(report, ANTENNA_REPORT_MARKER)):
        if report.is_file():
            update(report)
        report.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(example / ANTENNA_REPORT, report)
        done.append(f"{report.relative_to(root)}: plantilla del certificado de 0.23.2 (criterios del EUT o del modelo, sin el presupuesto)")
    return done


# ── LISN (0.24): grouped by standard, the networks of each standard and the algorithm vna_lisn ─────────────────────
LISN_UPDATE_BACKUP = "copia_antes_de_0.24"
LISN_REPORT = "informes/certificado_lisn.docx"
LISN_GROUPS = ("lisn_cispr_16_1_2", "lisn_mil_std_461", "lisn_ecss_e_st_20_07")
LISN_SETUP_TEMPLATE = "lisn_2p"


def lisn_category_outdated(category: Any) -> str | None:
    """Why the category ``lisn`` of a library is older than the program (None if it is current)."""
    if category is None:
        return None
    if not getattr(category, "group_required", False) or "norma" not in (getattr(category, "fields", None) or {}):
        return "sus modelos no se agrupan por norma ni tienen las redes de CISPR 16-1-2, MIL-STD-461G y ECSS (es anterior a 0.24)"
    return None


def migrate_lisn(root: str | Path, example: str | Path | None = None) -> list[str]:
    """Bring the LISN of a library of before 0.24 to 0.24 (``docs/25`` §8): the category «lisn» of the example (grouped
    by standard, with the outlet of the EUT, the receiver port and its attenuator and the curve of impedance), the
    groups of CISPR 16-1-2, MIL-STD-461G and ECSS-E-ST-20-07C, each model in the group of the standard of its network
    (the networks of before 0.24 are those of CISPR 16-1-2: ``red_nominal`` with its new id; the range and the network
    of its old group go to the model), its EUT too, the test templates of LISN of 1 port as ``vna_lisn`` (the impedance
    of each line), the setup template of 2 paths ``lisn_2p``, ``vna_lisn`` in ``impedancia_1p``, the adapter «en T»
    and the template of the certificate. What it changes is copied before to ``copia_antes_de_0.24/``; nothing twice."""
    from calelektra.lisn.networks import LEGACY_NETWORKS, NETWORKS

    root = Path(root)
    if example is None:
        from calelektra.gui.app import EXAMPLE_LIBRARY

        example = EXAMPLE_LIBRARY
    example = Path(example)
    done: list[str] = []

    def update(path: Path) -> None:  # a file of before 0.24, before changing it
        target = root / LISN_UPDATE_BACKUP / path.relative_to(root)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)

    def copy_from_example(relative: str, what: str) -> None:
        source, target = example / relative, root / relative
        if source.is_file() and not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            done.append(f"{relative}: {what}")

    category = root / "catalogo" / "categorias" / "lisn.yaml"
    source = example / "catalogo" / "categorias" / "lisn.yaml"
    if not category.is_file():
        category.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, category)
        done.append(f"{category.relative_to(root)}: categoría «LISN» de 0.24")
    else:
        data = _load(category)
        if not data.get("requiere_grupo") or "norma" not in (data.get("campos") or {}):
            update(category)
            shutil.copy2(source, category)
            done.append(f"{category.relative_to(root)}: categoría «LISN» de 0.24 (agrupada por norma, redes de cada norma, toma del EUT)")
    adapter = root / "catalogo" / "categorias" / "adaptador.yaml"
    if adapter.is_file():
        data = _load(adapter)
        kind = (data.get("campos") or {}).get("tipo")
        if isinstance(kind, dict) and "t" not in (kind.get("opciones") or []):
            update(adapter)
            kind["opciones"] = list(kind.get("opciones") or []) + ["t"]
            labels = dict(kind.get("etiquetas_opciones") or {})
            labels.setdefault("t", "En T (compensación del factor de división de una LISN)")
            kind["etiquetas_opciones"] = labels
            dump_yaml(data, adapter, header="Migrado a 0.24: el adaptador en T de la compensación del factor de división de una LISN")
            done.append(f"{adapter.relative_to(root)}: tipo «en T» (compensación del factor de división)")
    for group_id in LISN_GROUPS:
        copy_from_example(f"catalogo/grupos/{group_id}.yaml", "grupo de LISN de 0.24")
    groups_folder = root / "catalogo" / "grupos"
    old_groups: dict[str, dict[str, Any]] = {}
    for path in sorted(groups_folder.glob("*.yaml")):
        data = _load(path)
        if data.get("categoria") == "lisn" and data.get("id") not in LISN_GROUPS and "norma" not in (data.get("campos") or {}):
            old_groups[str(data.get("id") or path.stem)] = data.get("campos") if isinstance(data.get("campos"), dict) else {}
            update(path)
            path.unlink()
            done.append(f"{path.relative_to(root)}: grupo anterior a 0.24 (sus modelos pasan al grupo de su norma)")

    def network_id(value: Any) -> str | None:
        if value in NETWORKS:
            return str(value)
        return LEGACY_NETWORKS.get(str(value)) if value else None

    model_groups: dict[str, str] = {}
    for path in sorted((root / "catalogo" / "modelos").glob("*.yaml")):
        data = _load(path)
        if data.get("categoria") != "lisn" or not data.get("id"):
            continue
        fields = data.get("campos") if isinstance(data.get("campos"), dict) else {}
        old = old_groups.get(str(data.get("grupo") or ""))
        changes = []
        if data.get("grupo") in LISN_GROUPS and network_id(fields.get("red_nominal")) == fields.get("red_nominal"):
            model_groups[str(data["id"])] = str(data["grupo"])
            continue
        if old is not None:
            for key in ("rango_frecuencia", "red_nominal", "lineas", "conector_rx", "conector_eut", "control"):
                if key in old and key not in fields:
                    fields[key] = old[key]
        if fields.get("red_nominal") is not None and network_id(fields.get("red_nominal")) != fields.get("red_nominal"):
            new = network_id(fields.get("red_nominal"))
            if new:
                changes.append(f"red «{fields['red_nominal']}» → «{new}»")
                fields["red_nominal"] = new
        network = NETWORKS.get(str(fields.get("red_nominal") or ""))
        group_id = {"cispr_16_1_2": "lisn_cispr_16_1_2", "mil_std_461": "lisn_mil_std_461", "ecss_e_st_20_07": "lisn_ecss_e_st_20_07"}[
            network.standard if network is not None else "cispr_16_1_2"
        ]
        update(path)
        data["campos"] = fields
        data["grupo"] = group_id
        dump_yaml(data, path, header="Migrado a 0.24: las LISN se agrupan por norma; la red nominal es del modelo")
        model_groups[str(data["id"])] = group_id
        done.append(f"{path.relative_to(root)}: en el grupo «{group_id}»" + (f" ({', '.join(changes)})" if changes else ""))
    eut_groups: dict[str, str] = {}
    for path in sorted((root / "servicios").glob("*/eut.yaml")):
        data = _load(path)
        model = str(data.get("modelo_catalogo") or "")
        if model not in model_groups:
            continue
        reference = str(data.get("referencia") or path.parent.name)
        eut_groups[reference] = model_groups[model]
        if data.get("grupo") == model_groups[model]:
            continue
        update(path)
        data["grupo"] = model_groups[model]
        dump_yaml(data, path, header="Migrado a 0.24: el EUT en el grupo de la norma de su LISN")
        done.append(f"{path.relative_to(root)}: en el grupo «{model_groups[model]}»")
    for path in sorted((root / "procedimientos").glob("*.yaml")):
        data = _load(path)
        group = str(data.get("grupo") or "")
        lisn = group in old_groups or group in LISN_GROUPS or str(data.get("eut") or "") in eut_groups
        if not lisn or data.get("algoritmo") == "vna_lisn":
            continue
        update(path)
        data["grupo"] = eut_groups.get(str(data.get("eut") or ""), "lisn_cispr_16_1_2")
        if data.get("algoritmo") == "vna_1_puerto":  # the impedance of the EUT terminal: now of each line
            data["algoritmo"] = "vna_lisn"
            data.setdefault("lisn", {"red": "abierta", "division": {"activa": False}, "aislamiento": {"medir": "no"}})
        dump_yaml(data, path, header="Migrado a 0.24: la calibración de la LISN línea a línea (vna_lisn)")
        done.append(f"{path.relative_to(root)}: algoritmo «vna_lisn», del grupo «{data['grupo']}»")
    one_port = root / "hardware_setups" / "plantillas" / "impedancia_1p.yaml"
    if one_port.is_file():
        data = _load(one_port)
        if "vna_lisn" not in (data.get("algoritmos") or []):
            update(one_port)
            data["algoritmos"] = list(data.get("algoritmos") or []) + ["vna_lisn"]
            dump_yaml(data, one_port, header="Migrado a 0.24: también la impedancia de cada línea de una LISN")
            done.append(f"{one_port.relative_to(root)}: admite «vna_lisn»")
    copy_from_example(f"hardware_setups/plantillas/{LISN_SETUP_TEMPLATE}.yaml", "plantilla de setup de LISN con 2 caminos (impedancia, factor de división y aislamiento)")
    copy_from_example("catalogo/modelos/adaptador_t_lisn.yaml", "modelo del adaptador en T de la compensación del factor de división")
    copy_from_example(LISN_REPORT, "plantilla del certificado de LISN")
    return done
