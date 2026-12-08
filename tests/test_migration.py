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
    assert library.templates["camino_rf_2p_s"].roles["dut"].categories == ["cable_coaxial", "adaptador", "path", "atenuador", "jig"]  # 0.19, 0.21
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


OLD_COUPLER_FIELDS = {
    "rango_frecuencia": {"etiqueta": "Rango de frecuencia nominal", "tipo": "rango_frecuencia", "nivel": "ambos", "obligatorio": True},
    "acoplamiento_nominal_db": {"etiqueta": "Acoplamiento nominal", "tipo": "numero", "unidad": "dB", "nivel": "modelo"},
    "directividad_min_db": {"etiqueta": "Directividad mínima", "tipo": "numero", "unidad": "dB", "nivel": "modelo"},
    "conector_entrada": {"etiqueta": "Conector In", "tipo": "conector", "nivel": "ambos"},
    "conector_salida": {"etiqueta": "Conector Out", "tipo": "conector", "nivel": "ambos"},
    "conector_acoplado": {"etiqueta": "Conector Coupl. Fwd", "tipo": "conector", "nivel": "ambos"},
    "conector_aislado": {"etiqueta": "Conector Coupl. Rev", "tipo": "conector", "nivel": "ambos"},
}


def test_couplers_of_a_library_brought_to_0_17(library_copy, tmp_path):
    """The category of 0.15 (scalar specification) and the setups with loads of their own: warned and migrated."""
    from calelektra.catalog.migration import COUPLER_BACKUP_FOLDER, migrate_coupler_category

    categories = library_copy / "catalogo" / "categorias"
    templates = library_copy / "hardware_setups" / "plantillas"
    category_file, template_file = tmp_path / "acoplador.yaml", tmp_path / "acoplador_4p.yaml"
    shutil.copy2(categories / "acoplador.yaml", category_file)
    shutil.copy2(templates / "acoplador_4p.yaml", template_file)
    old = yaml.safe_load(category_file.read_text(encoding="utf-8"))
    write(categories / "acoplador.yaml", {**old, "campos": OLD_COUPLER_FIELDS, "requiere_grupo": False})
    template = yaml.safe_load(template_file.read_text(encoding="utf-8"))
    template["roles"]["carga_1"] = {"categoria": "carga", "etiqueta": "Carga 50 Ω (puerto libre 1)"}
    template["roles"]["carga_2"] = {"categoria": "carga", "etiqueta": "Carga 50 Ω (puerto libre 2)"}
    template.pop("terminaciones")
    write(templates / "acoplador_4p.yaml", template)
    setup = library_copy / "hardware_setups" / "configurados" / "acoplador_N_18G.yaml"
    data = yaml.safe_load(setup.read_text(encoding="utf-8"))
    data["asignaciones"] |= {"carga_1": "LOAD-N-01", "carga_2": "LOAD-N-02"}
    write(setup, data)
    codes = {issue.code for issue in Library.load(library_copy).load_issues}
    assert {"categoria.anterior", "plantilla_setup.anterior"} <= codes
    done = migrate_coupler_category(library_copy, category_file, template_file)
    assert len(done) == 3 and (library_copy / COUPLER_BACKUP_FOLDER / "catalogo" / "categorias" / "acoplador.yaml").is_file()
    migrated = Library.load(library_copy)
    assert not {"categoria.anterior", "plantilla_setup.anterior"} & {issue.code for issue in migrated.load_issues}
    assert "carga_1" not in migrated.setups["acoplador_N_18G"].assignments and migrated.templates["acoplador_4p"].terminations is not None
    assert migrated.categories["acoplador"].fields["acoplamiento_min_db"].level == "ambos"
    assert migrate_coupler_category(library_copy, category_file, template_file) == []  # once


def test_couplers_of_0_17_brought_to_0_18(library_copy, tmp_path):
    """The nominal coupling of a group and the values of a test template go to the models; the single tolerance of
    the template, to the tolerances of the coupling and the insertion loss; a group is no longer needed."""
    from calelektra.catalog.migration import migrate_coupler_category

    categories = library_copy / "catalogo" / "categorias"
    category_file = tmp_path / "acoplador.yaml"
    shutil.copy2(categories / "acoplador.yaml", category_file)
    old = yaml.safe_load(category_file.read_text(encoding="utf-8"))
    old["requiere_grupo"] = True
    old["campos"]["acoplamiento_nominal_db"]["nivel"] = "grupo"
    write(categories / "acoplador.yaml", old)
    group = library_copy / "catalogo" / "grupos" / "acopladores_n_2_18ghz.yaml"
    data = yaml.safe_load(group.read_text(encoding="utf-8"))
    data["campos"]["acoplamiento_nominal_db"] = 20
    data["criterio"] = "rango y acoplamiento"
    write(group, data)
    model = library_copy / "catalogo" / "modelos" / "acoplador_N_20dB.yaml"
    data = yaml.safe_load(model.read_text(encoding="utf-8"))
    for key in ("acoplamiento_nominal_db", "directividad_min_db"):
        data["campos"].pop(key)
    write(model, data)
    template = library_copy / "procedimientos" / "acoplador_2_18ghz_20db.yaml"
    data = yaml.safe_load(template.read_text(encoding="utf-8"))
    data["criterios_acoplador"] = {"directividad_min_db": 12, "tolerancia_adicional_db": 0.5}
    write(template, data)
    codes = {issue.code for issue in Library.load(library_copy).load_issues}
    assert {"categoria.anterior", "plantilla.criterios"} <= codes
    done = migrate_coupler_category(library_copy, category_file, None)
    assert any("acoplamiento nominal de su grupo" in line for line in done) and any("solo tolerancias" in line for line in done)
    migrated = Library.load(library_copy)
    assert not {"categoria.anterior", "plantilla.criterios"} & {issue.code for issue in migrated.load_issues}
    values = migrated.models["acoplador_n_20db"].values
    assert values["acoplamiento_nominal_db"] == 20 and values["directividad_min_db"] == 12
    assert "acoplamiento_nominal_db" not in migrated.groups["acopladores_n_2_18ghz"].values
    assert migrated.groups["acopladores_n_2_18ghz"].criterion == "rango de frecuencia"
    criteria = migrated.procedures["acoplador_2_18ghz_20db"].coupler_criteria
    assert criteria == {"tolerancias_adicionales": {"perdida_insercion_db": 0.5, "acoplamiento_db": 0.5}}
    assert not migrated.categories["acoplador"].group_required
