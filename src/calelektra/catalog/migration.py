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
