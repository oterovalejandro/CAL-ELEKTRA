"""Forms of the coaxial cable (offscreen): the group in steps, the model in its group, the cable and the criteria."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from calelektra.catalog.fields import FieldError
from calelektra.catalog.library import Library
from calelektra.core.frequency import FrequencyRange
from calelektra.gui.cable_widgets import CableTolerancesEditor
from calelektra.gui.equipment_dialogs import EquipmentDialog, GroupDialog, ModelDialog
from calelektra.gui.procedures_view import ProceduresView


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def test_new_group_of_cables_in_four_steps(qapp, library):
    dialog = GroupDialog(library, category_id="cable_coaxial")
    assert dialog.step_names == ["Identificación", "Hoja de datos", "Especificación", "Resumen"]
    assert dialog.step == 0 and not dialog.save_button.isVisibleTo(dialog) and dialog.next_button.isVisibleTo(dialog)
    dialog._next()  # nothing written: it stays, and says why
    assert dialog.step == 0 and dialog.status.text().startswith("Indique un identificador")
    dialog.id_edit.setText("sucoflex_104")
    dialog.name.setText("SUCOFLEX 104")
    dialog.manufacturer.setText("HUBER+SUHNER")
    for family in ("N", "SMA"):
        dialog.family_checks[family].setChecked(True)
    dialog.identity_form.editors["rango_frecuencia"].set_value(["DC", "18 GHz"])
    dialog._next()
    assert dialog.step == 1 and dialog.status.text() == "Paso 2 de 4: Hoja de datos"
    # the removed fields are not asked; the other data of the sheet, folded
    editors = dialog.form.editors
    assert not {"tolerancia_impedancia_ohm", "capacidad_pf_m", "apantallamiento_db", "longitud_m", "atenuacion_db_m_1ghz"} & set(editors)
    assert "Más datos de la hoja" in dialog.form.folds and not dialog.form.folds["Más datos de la hoja"].isChecked()
    # the delay written gives the velocity, and the other way round
    QTest.keyClicks(editors["retardo_ns_m"].edit, "4,3")
    assert editors["velocidad_propagacion_pct"].edit.text() == "77,57" and editors["velocidad_propagacion_pct"].computed
    editors["velocidad_propagacion_pct"].edit.clear()
    QTest.keyClicks(editors["velocidad_propagacion_pct"].edit, "80")
    assert editors["retardo_ns_m"].edit.text() == "4,17" and editors["retardo_ns_m"].computed
    assert not editors["velocidad_propagacion_pct"].computed and dialog.link.computed_key() == "retardo_ns_m"
    dialog._next()
    # the attenuation by a table of bands, per 100 m
    spec = dialog.spec_editor
    assert spec.mode.value() == "formula" and spec.range == FrequencyRange(0.0, 18e9)
    spec.mode.set_value("tabla")
    assert spec.table.isVisibleTo(spec) and not spec.formula_box.isVisibleTo(spec)
    spec.length.setCurrentIndex(spec.length.findData("100 m"))
    table = spec.table.table
    assert table.horizontalHeaderItem(2).text() == "Atenuación máx. (dB/100 m)"
    table.item(0, 1).setText("1 GHz")
    table.item(0, 2).setText("16")
    spec.table.add_band("18 GHz", "77")
    assert spec.values() == {
        "tipo_especificacion": "tabla",
        "longitud_normalizacion_k": "100 m",
        "atenuacion_bandas": [{"hasta": "1 GHz", "valor": 16.0}, {"hasta": "18 GHz", "valor": 77.0}],
    }
    assert spec.plot.getPlotItem().listDataItems()  # the chart of the attenuation
    dialog._next()
    summary = dialog.summary.text()
    assert "Retardo nominal:</b> se calcula (no se guarda)" in summary and "Velocidad de propagación:</b> 80 %" in summary
    assert "A = tabla 16 hasta 1 GHz; 77 hasta 18 GHz dB/100 m" in summary and dialog.save_button.isVisibleTo(dialog)
    group = dialog.build()
    assert (group.category, group.manufacturer, group.connectors) == ("cable_coaxial", "HUBER+SUHNER", ["N", "SMA"])
    assert "retardo_ns_m" not in group.values and group.values["velocidad_propagacion_pct"] == 80.0
    assert group.values["rango_frecuencia"] == ["DC", "18 GHz"] and group.values["tipo_especificacion"] == "tabla"
    dialog._save()
    assert dialog.saved_id == "sucoflex_104" and Library.load(library.root).groups["sucoflex_104"].values == group.values
    # editing: the same steps, saved from any of them; what it does not show is kept
    edit = GroupDialog(library, library.groups["sucoflex_118"])
    assert edit.save_button.isVisibleTo(edit) and not edit.category.isEnabled()
    assert edit.build().values == library.groups["sucoflex_118"].values
    other = GroupDialog(library, library.groups["lisn_cispr_16_1_2"])
    assert other.step_names == ["Identificación", "Datos", "Resumen"]


def test_a_model_does_not_ask_what_its_group_gives(qapp, library):
    dialog = ModelDialog(library, category_id="cable_coaxial", group_id="sucoflex_118")
    assert [dialog.group.itemData(i) for i in range(dialog.group.count())] == sorted(
        (g.id for g in library.groups.values() if g.category == "cable_coaxial"), key=lambda i: library.groups[i].name
    )  # no «sin grupo»: a cable model goes in a group
    assert sorted(dialog.form.editors) == ["conector_a", "conector_b", "rango_frecuencia", "vswr_conector_a", "vswr_conector_b"]
    assert dialog.manufacturer.text() == "HUBER+SUHNER" and dialog.manufacturer.isReadOnly()
    assert dialog.inherited_card.isVisibleTo(dialog) and "Del grupo SUCOFLEX 118" in dialog.inherited_title.text()
    assert "Impedancia · retardo:</span> 50 Ω · 4.3 ns/m · 77 %" in dialog.inherited_text.text()
    assert "Atenuación:</span> A = (0.15·√f + 0.0071·f) dB/1 m con f en GHz" in dialog.inherited_text.text()
    assert dialog.form.editors["rango_frecuencia"].inherited_text == "DC – 18 GHz"
    families = [dialog.form.editors["conector_a"].family.itemData(i) for i in range(dialog.form.editors["conector_a"].family.count())]
    assert families == [None, "N", "3.5 mm", "SMA"]  # only those of the family
    dialog.id_edit.setText("hs_sucoflex_118_b")
    dialog.designation.setText("SUCOFLEX_118_B")
    with pytest.raises(FieldError, match="Conector extremo A, Conector extremo B"):
        dialog.build()
    for key in ("conector_a", "conector_b"):
        dialog.form.editors[key].set_value({"familia": "SMA", "genero": "macho"})
    model = dialog.build()
    assert model.group_id == "sucoflex_118" and model.values == {
        "conector_a": {"familia": "SMA", "genero": "macho"},
        "conector_b": {"familia": "SMA", "genero": "macho"},
    }
    # a model only reduces the range of its group
    model.values["rango_frecuencia"] = ["DC", "26.5 GHz"]
    library.save_model(model)
    issues = [i for i in Library.load(library.root).load_issues if i.code == "modelo.rango"]
    assert issues and "un modelo solo lo reduce" in issues[0].message


def test_the_cable_asks_its_length_and_shows_its_nominal_values(qapp, library):
    cable = library.equipment["CAB-PT-NMD-01"]
    dialog = EquipmentDialog(library, cable)
    assert list(dialog.form.editors) == ["longitud_m"] and dialog.form.editors["longitud_m"].raw() == "0.63"
    text = dialog.nominal.text.text()
    assert "Atenuación nominal a 1 GHz:</b> 2.797 dB" in text and "Atenuación nominal a 40 GHz:</b> 2.797 dB" in text  # 4.44 dB/m
    dialog.form.editors["longitud_m"].set_value(1.0)
    dialog.form.changed.emit()
    assert "4.440 dB" in dialog.nominal.text.text()
    dialog.s_file.setText("")  # without its S-parameters it is saved; it cannot be in a setup
    assert dialog.build().s_parameters is None


def test_criteria_of_the_template_with_their_units(qapp, library):
    view = ProceduresView(library)
    view.reload("cable_sucoflex_118")
    editor = view.editor
    tolerances = editor.cable_tolerances
    assert editor.cable_tolerance_values() == {"perdidas_insercion_db": 0.3, "retardo_grupo": 0.5}
    assert tolerances.il_unit.buttons["dB/ud"].text() == "dB/m" and "|τ(f) − τ₀| ≤ 0.5 ns" in tolerances.formulas.text()
    assert "retardo nominal" not in editor.cable_info.text() or "4.3" in editor.cable_info.text()
    tolerances.il_unit.set_value("dB/ud")
    tolerances.delay_unit.set_value("ns/ud")
    tolerances.delay_tolerance.setValue(0.2)
    built = editor.build().cable_tolerances
    assert (built.insertion_loss_unit, built.group_delay, built.group_delay_unit) == ("dB/ud", 0.2, "ns/ud")
    assert "IL máx(f) = (A(f) + 0.3 dB/m)·L" in tolerances.formulas.text()
    view.close()


def test_tolerances_editor_alone(qapp):
    editor = CableTolerancesEditor(empty="— (las de la plantilla)")
    assert editor.values() == {}
    editor.set_length_unit("100 ft")
    assert editor.delay_unit.buttons["ns/ud"].text() == "ns/100 ft"
    editor.load({"vswr_pct": 5, "vswr_sobre": "conectores", "retardo_grupo": 1})
    assert editor.values() == {"vswr_pct": 5.0, "retardo_grupo": 1.0} and editor.vswr_on.currentData() == "conectores"
    editor.set_reflection(False)
    assert not editor.vswr_tolerance.isVisibleTo(editor)
