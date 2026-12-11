"""Antennas in 0.23.2 (docs/24): grouped by type of antenna, the own specification of an EUT (for example its initial
calibration), one port in the forms, the specification of the factor in the editor of templates, the certificate
without the budget and the migration of a library of 0.23 or 0.23.1."""

from __future__ import annotations

import shutil

import numpy as np
import pytest
import yaml
from conftest import EXAMPLE_LIBRARY, TODAY, tph_workbook
from docx import Document
from PySide6.QtWidgets import QApplication, QGroupBox

from calelektra.antennas.data import read_antenna_factor, write_afcal
from calelektra.antennas.defaults import ANTENNA_TYPES, GROUP_NAMES, group_id_for
from calelektra.catalog.library import Library, dump_yaml
from calelektra.catalog.migration import (
    antenna_category_outdated,
    migrate_antenna_groups,
)
from calelektra.gui.antenna_factor import AntennaFactorEditor
from calelektra.gui.equipment_dialogs import ModelDialog
from calelektra.gui.group_dialog import GroupDialog
from calelektra.gui.procedures_view import ProcedureEditor
from calelektra.gui.services_view import EutDialog
from calelektra.gui.test_common import plan_html
from calelektra.procedures.antenna import antenna_results_from_record, result_afcal_name
from calelektra.procedures.antenna_spec import antenna_calibrations, resolve_spec
from calelektra.procedures.engine import AutoOperator, ProcedureRunner, prepare_run
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate

ANTENNA_TEMPLATES = (
    "antena_lpda_tam_cispr", "antena_biconica_sam_cispr", "antena_bocina_tam_cispr", "antena_bocina_identicas_arp958",
    "antena_monopolo_ecsm", "antena_cuadro_celda_tem", "antena_cuadro_arp958",
)


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def run(library, template: str = "antena_lpda_tam_cispr"):
    runner = ProcedureRunner(library, library.procedures[template], operator=AutoOperator(), today=TODAY, folder=library.root / "ensayos")
    return runner.run()


# ── grouped by type ────────────────────────────────────────────────────────────────────────────────────────────
def test_antennas_are_grouped_by_their_type(library):
    category = library.categories["antena"]
    assert category.group_required and category.group_criteria == ["tipo de antena"] and category.group_fields == ["tipo"]
    assert not category.group_manufacturer and category.fields["tipo"].level == "grupo"
    models = [model for model in library.models.values() if model.category == "antena"]
    assert len(models) == 7
    for model in models:
        group = library.groups[model.group_id]
        kind = group.values["tipo"]
        assert model.group_id == group_id_for(kind) and group.name == GROUP_NAMES[kind] and kind in ANTENNA_TYPES
        assert group.manufacturer is None and model.manufacturer and "tipo" not in model.values  # the type, of the group
    for eut_id in ("LE9701.001", "LE9702.001", "LE9703.001", "LE9704.001", "LE9705.001"):
        eut = library.unit(eut_id)
        assert eut.group_id == library.model_of(eut).group_id
    for template in ANTENNA_TEMPLATES:
        procedure = library.procedures[template]
        assert procedure.group_id == library.unit(procedure.eut_id).group_id
    assert library.field(library.unit("LPDA-01"), "tipo") == "log_periodica" and library.field(library.unit("LOOP-TX-01"), "tipo") == "cuadro"
    assert antenna_category_outdated(category) is None and not library.load_issues


def test_the_group_of_antennas_has_no_manufacturer(qapp, library):
    dialog = GroupDialog(library, None, "antena")
    assert not dialog.manufacturer.isVisibleTo(dialog) and dialog.criterion.currentText() == "tipo de antena"
    assert list(dialog.identity_form.editors) == ["tipo"] and not dialog.criterion.isEditable()
    dialog.id_edit.setText("antenas_dipolo")
    dialog.name.setText("Dipolos")
    dialog.manufacturer.setText("No se guarda")
    dialog.identity_form.editors["tipo"].set_value("dipolo")
    group = dialog.build()
    assert group.manufacturer is None and group.values == {"tipo": "dipolo"} and group.criterion == "tipo de antena"
    cable = GroupDialog(library, library.groups["sucoflex_118"])
    assert cable.manufacturer.isVisibleTo(cable)


def test_the_model_takes_its_type_from_its_group(qapp, library):
    dialog = ModelDialog(library, library.models["antena_monopolo"])
    assert "tipo" not in dialog.form.editors and dialog.group.currentData() == "antenas_monopolo"
    boxes = {box.title(): box.isVisibleTo(dialog) for box in dialog.form.findChildren(QGroupBox)}
    assert boxes["Varilla"] and not boxes["Cuadro"]  # what a monopole uses
    model = dialog.build()
    assert model.group_id == "antenas_monopolo" and "tipo" not in model.values and model.manufacturer == "Genérico"
    loop = ModelDialog(library, library.models["antena_cuadro"])
    assert loop.afcal_editor.unit == "dB(S/m)"


# ── the own specification of an EUT ────────────────────────────────────────────────────────────────────────────
def test_the_eut_has_its_own_specification_from_its_initial_calibration(qapp, library):
    first = run(library).record  # the initial calibration, against the specification of the model
    assert first.verdict == "PASA" and first.antenna["especificacion"]["origen"] == "modelo"
    found = antenna_calibrations(library, "LE9701.001")
    assert [record.id for record, _path in found] == [first.id] and found[0][1].name == result_afcal_name(first.files)
    dialog = EutDialog(library, library.unit("LE9701.001"))
    assert dialog.afcal_card.isVisibleTo(dialog) and "Sin especificación propia se usa la de su modelo" in dialog.afcal_inherited.text()
    dialog.use_calibration(*found[0], 0.5)
    assert dialog.afcal_editor.reference().startswith("Calibración del ")
    dialog._save()
    library = Library.load(library.root)
    eut = library.unit("LE9701.001")
    assert eut.values["especificacion_factor_antena"] == "servicios/LE9701.001/especificacion_factor_antena.afcal"
    spec = resolve_spec(library, eut, 0.0, "dB(1/m)")
    assert spec.origin == "eut" and spec.own and spec.owner == "LE9701.001" and spec.reference.startswith("Calibración del ")
    assert np.allclose(spec.data.expanded_db, 0.5) and len(spec.data.frequencies) == len(read_antenna_factor(found[0][1]).frequencies)
    assert spec.criterion_text() == "factor de antena de referencia ± 0,5 dB" and spec.column_title() == "Factor de referencia"
    second = run(library).record  # the next one, against its initial calibration
    kept = second.antenna["especificacion"]
    assert kept["origen"] == "eut" and kept["propietario"] == "LE9701.001" and second.verdict in ("PASA", "FALLA")
    load_ambient_conditions(library, second, tph_workbook(second.folder / "tph.xlsx", second.started, second.finished))
    copy = read_antenna_factor(second.folder / kept["fichero"])  # a regression: the refresh rewrote it with the result
    assert np.allclose(copy.expanded_db, 0.5)
    assert antenna_results_from_record(library, second).spec.own
    path, _certificate = generate_certificate(library, second)
    document = Document(str(path))
    text = [paragraph.text for paragraph in document.paragraphs]
    assert "Respecto al factor de antena de referencia del EUT «LE9701.001» y su tolerancia:" in text
    assert any(line.startswith("- Factor de antena:\tFactor de antena de referencia del EUT «LE9701.001» (Calibración del ") for line in text)
    assert "Tolerancia: ± 0,5 dB" in text
    factor = next(table for table in document.tables if table.rows[0].cells[0].text == "Frecuencia")
    assert factor.rows[0].cells[3].text == "Factor de referencia (dB(1/m))"


def test_the_own_specification_rules_and_can_be_removed(qapp, library):
    eut = library.unit("LE9702.001")
    own = library.eut_folder(eut.id) / "especificacion_factor_antena.afcal"
    write_afcal(own, [30e6, 300e6], [12.0, 17.0], [2.0, 2.0])
    eut.values["especificacion_factor_antena"] = own.relative_to(library.root).as_posix()
    eut.values["referencia_especificacion_factor"] = "Especificación del cliente"
    library.save_eut(eut)
    spec = resolve_spec(library, library.unit("LE9702.001"), 0.3, "dB(1/m)")
    assert spec.own and spec.reference == "Especificación del cliente" and spec.tolerance_text() == "± 2,3 dB"
    dialog = EutDialog(library, library.unit("LE9702.001"))
    assert len(dialog.afcal_editor.rows()) == 2 and dialog.afcal_editor.reference() == "Especificación del cliente"
    dialog.afcal_editor.set_rows([])  # without rows: that of its model again
    dialog._save()
    library = Library.load(library.root)
    spec = resolve_spec(library, library.unit("LE9702.001"), 0.0, "dB(1/m)")
    assert spec.origin == "modelo" and spec.model == "antena_biconica" and not spec.own
    assert "especificacion_factor_antena" not in library.unit("LE9702.001").values


def test_the_table_sets_a_common_tolerance(qapp):
    editor = AntennaFactorEditor()
    editor.load_values([1e9, 2e9], [24.0, 30.0], [0.4, 0.45])
    editor.set_common_unc(1.5)
    assert np.allclose(editor.values()[2], 1.5) and not editor.common_button.isHidden()
    editor.set_reference("Hoja de datos rev. B")
    assert editor.reference() == "Hoja de datos rev. B"


# ── one port and the specification of the factor in the editor of templates ───────────────────────────────────
def test_the_editor_of_templates_shows_one_port_and_the_factor(qapp, library):
    editor = ProcedureEditor(library)
    editor.load(library.procedures["antena_lpda_tam_cispr"])
    assert not editor.ports_row.isVisibleTo(editor) and editor.antenna_port.isVisibleTo(editor)
    assert editor.antenna_port.text().startswith("RF (un solo puerto)") and "PR2" in editor.antenna_port.text()
    assert not editor.specs.isVisibleTo(editor) and not editor.edit_specs.isVisibleTo(editor)
    assert editor.specs_title.text() == "Especificación del factor de antena del EUT o de su modelo (pasa / falla)"
    assert "Especificación del fabricante (modelo «antena_log_periodica»)" in editor.antenna_spec_info.text()
    assert editor.build().eut_ports == []
    editor.load(library.procedures["atenuador_vat_20a"])
    assert editor.ports_row.isVisibleTo(editor) and not editor.antenna_port.isVisibleTo(editor)
    assert not editor.antenna_spec_info.isVisibleTo(editor)
    plan = prepare_run(library, library.procedures["antena_lpda_tam_cispr"], TODAY)
    summary = plan_html(library, plan)
    assert "Puerto de la antena:" in summary and "RF de la antena a calibrar en PR2 (receptora) en las medidas" in summary
    assert "Puertos del EUT" not in summary


# ── the migration of a library of 0.23 or 0.23.1 ───────────────────────────────────────────────────────────────
def _as_before(root) -> None:
    """The antennas of the example as 0.23.1 had them: the type in each model, no groups."""
    path = root / "catalogo" / "categorias" / "antena.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for key in ("requiere_grupo", "criterios_grupo", "campos_grupo", "fabricante_en_grupo"):
        data.pop(key)
    data["campos"]["tipo"]["nivel"] = "modelo"
    dump_yaml(data, path)
    kinds = {}
    for group in list((root / "catalogo" / "grupos").glob("antenas_*.yaml")):
        kinds[group.stem] = yaml.safe_load(group.read_text(encoding="utf-8"))["campos"]["tipo"]
        group.unlink()
    for folder, key in (("catalogo/modelos", "grupo"), ("servicios", "grupo"), ("procedimientos", "grupo")):
        for path in sorted((root / folder).rglob("*.yaml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get(key) not in kinds:
                continue
            group = data.pop(key)
            if folder == "catalogo/modelos":
                data.setdefault("campos", {})["tipo"] = kinds[group]
            dump_yaml(data, path)
    shutil.copy2(root / "informes" / "certificado_atenuador.docx", root / "informes" / "certificado_antena.docx")


def test_a_library_of_0_23_is_migrated(library_copy):
    _as_before(library_copy)
    before = Library.load(library_copy)
    assert any(issue.code == "categoria.anterior" and "tipo de antena" in issue.message for issue in before.load_issues)
    assert before.field(before.unit("LE9701.001"), "tipo") == "log_periodica"  # it still works before migrating
    done = migrate_antenna_groups(library_copy, EXAMPLE_LIBRARY)
    assert any("grupo «Antenas log-periódicas (LPDA)»" in line for line in done)
    assert any(line.startswith("informes/certificado_antena.docx") for line in done)
    after = Library.load(library_copy)
    assert not after.load_issues
    assert after.models["antena_log_periodica"].group_id == "antenas_log_periodica" and "tipo" not in after.models["antena_log_periodica"].values
    assert after.field(after.unit("LE9701.001"), "tipo") == "log_periodica" and after.unit("LE9701.001").group_id == "antenas_log_periodica"
    assert after.procedures["antena_cuadro_arp958"].group_id == "antenas_cuadro"
    assert (library_copy / "copia_antes_de_0.23.2" / "catalogo" / "modelos" / "antena_log_periodica.yaml").is_file()
    assert migrate_antenna_groups(library_copy, EXAMPLE_LIBRARY) == []  # nothing twice
    assert run(after).record.status == "completado"
