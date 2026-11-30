"""A library of 0.14 brought to the coaxial cable of 0.15 (``catalog/migration.py``), and read before that."""

from __future__ import annotations

import shutil

import yaml

from calelektra.catalog.library import Library
from calelektra.catalog.migration import BACKUP_FOLDER, migrate_cable_categories

OLD_CABLE = {
    "formato": "calelektra/categoria@0.3",
    "id": "cable",
    "nombre": "Cable / componente coaxial (a calibrar)",
    "clase": "pasivo",
    "puertos": [{"nombre": "A", "conector": "conector_a"}, {"nombre": "B", "conector": "conector_b"}],
    "campos": {
        "conector_a": {"etiqueta": "Conector extremo A", "tipo": "conector", "nivel": "ambos"},
        "conector_b": {"etiqueta": "Conector extremo B", "tipo": "conector", "nivel": "ambos"},
        "longitud_m": {"etiqueta": "Longitud", "tipo": "numero", "unidad": "m", "nivel": "ambos"},
        "capacidad_pf_m": {"etiqueta": "Capacidad", "tipo": "numero", "nivel": "modelo"},
    },
}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def legacy_library(root, tmp_path):
    """The example library as a library of 0.14: the two cable categories, lengths in the models, no groups."""
    categories = root / "catalogo" / "categorias"
    category_file = tmp_path / "cable_coaxial.yaml"
    shutil.move(categories / "cable_coaxial.yaml", category_file)
    write(categories / "cable.yaml", OLD_CABLE)
    write(categories / "cable_medida.yaml", {**OLD_CABLE, "id": "cable_medida", "nombre": "Cable de medida", "requiere_datos_s": True})
    model = root / "catalogo" / "modelos" / "cable_medida_sainty_8536-1522-0630-L1.yaml"
    data = yaml.safe_load(model.read_text(encoding="utf-8"))
    data["categoria"] = "cable_medida"
    data.pop("grupo")
    data["campos"] = {
        "rango_frecuencia": ["DC", "40 GHz"],
        "conector_a": {"familia": "NMD 2.92 mm", "genero": "hembra"},
        "conector_b": {"familia": "2.92 mm", "genero": "hembra"},
        "longitud_m": 0.63,
        "vswr_max": 1.30,
        "perdidas_insercion_max_db": 2.8,
        "capacidad_pf_m": 87,
    }
    write(model, data)
    unit = root / "catalogo" / "equipos" / "CAB-PT-NMD-01.yaml"
    data = yaml.safe_load(unit.read_text(encoding="utf-8"))
    data.pop("campos")
    write(unit, data)
    template = root / "hardware_setups" / "plantillas" / "camino_rf_2p_s.yaml"
    text = template.read_text(encoding="utf-8").replace("categoria: [cable_coaxial, adaptador, path]", "categoria: [cable, cable_medida, adaptador, path]")
    template.write_text(text.replace("categorias: [cable_coaxial,", "categorias: [cable_medida,"), encoding="utf-8")
    group = root / "catalogo" / "grupos" / "sucoflex_118.yaml"
    data = yaml.safe_load(group.read_text(encoding="utf-8"))
    data["categoria"] = "cable"
    data["campos"]["capacidad_pf_m"] = 87
    write(group, data)
    return category_file


def test_a_library_of_014_is_migrated(library_copy, tmp_path):
    category_file = legacy_library(library_copy, tmp_path)
    before = Library.load(library_copy)
    assert {"cable", "cable_medida"} <= set(before.categories) and "cable_coaxial" not in before.categories
    done = migrate_cable_categories(library_copy, category_file)
    assert "catalogo/categorias/cable_coaxial.yaml: categoría «Cable coaxial»" in done
    assert "catalogo/categorias/cable_medida.yaml: eliminada (la sustituye «cable_coaxial»)" in done
    assert "catalogo/equipos/CAB-PT-NMD-01.yaml: longitud 0.63 m (de su modelo)" in done
    library = Library.load(library_copy)
    assert not {"cable", "cable_medida"} & set(library.categories) and not library.load_issues
    model = library.models["sainty_8536_1522_0630_l1"]
    assert model.category == "cable_coaxial" and model.group_id == "cables_sainty_tech"
    assert model.values["vswr_conector_a"] == model.values["vswr_conector_b"] == 1.1395  # |Γ| of 1.30, half on each
    assert model.values["atenuacion_bandas"] == [{"hasta": "40 GHz", "valor": 4.4444}]  # 2.8 dB in 0.63 m
    assert not {"longitud_m", "vswr_max", "perdidas_insercion_max_db", "capacidad_pf_m"} & set(model.values)
    group = library.groups["cables_sainty_tech"]
    assert (group.name, group.manufacturer, group.connectors) == ("Cables Sainty-Tech", "Sainty-Tech", ["NMD 2.92 mm", "2.92 mm"])
    assert library.field(library.equipment["CAB-PT-NMD-01"], "longitud_m") == 0.63
    assert library.groups["sucoflex_118"].category == "cable_coaxial" and "capacidad_pf_m" not in library.groups["sucoflex_118"].values
    assert library.templates["camino_rf_2p_s"].roles["dut"].categories == ["cable_coaxial", "adaptador", "path"]
    # the originals are kept; a second run does nothing
    backup = library_copy / BACKUP_FOLDER
    assert (backup / "catalogo" / "categorias" / "cable_medida.yaml").is_file()
    assert yaml.safe_load((backup / "catalogo" / "equipos" / "CAB-PT-NMD-01.yaml").read_text(encoding="utf-8")).get("campos") is None
    assert migrate_cable_categories(library_copy, category_file) == []


def test_what_was_stored_before_is_read_as_the_new_category(library_copy):
    """Without migrating: models, groups and setup templates with the old categories, obsolete fields and lengths."""
    model = library_copy / "catalogo" / "modelos" / "cable_medida_N_BF.yaml"
    data = yaml.safe_load(model.read_text(encoding="utf-8"))
    data["categoria"] = "cable_medida"
    data["campos"].update({"longitud_m": 1.0, "capacidad_pf_m": 90})
    write(model, data)
    unit = library_copy / "catalogo" / "equipos" / "CAB-PT-BF-01.yaml"
    data = yaml.safe_load(unit.read_text(encoding="utf-8"))
    data.pop("campos")
    write(unit, data)
    library = Library.load(library_copy)
    model = library.models["cable_medida_n_bf"]
    assert model.category == "cable_coaxial" and "capacidad_pf_m" not in model.values and "longitud_m" not in model.values
    assert library.field(library.equipment["CAB-PT-BF-01"], "longitud_m") == 1.0  # the length of its model
    [notice] = [i for i in library.load_issues if i.code == "campo.unidad"]
    assert notice.severity.name == "INFO" and "pasa a CAB-PT-BF-01" in notice.message
    # the category of before, if its file is still there, is replaced
    write(library_copy / "catalogo" / "categorias" / "cable_medida.yaml", {**OLD_CABLE, "id": "cable_medida", "nombre": "Cable de medida"})
    library = Library.load(library_copy)
    assert "cable_medida" not in library.categories
    assert any(i.code == "categoria.sustituida" for i in library.load_issues)
