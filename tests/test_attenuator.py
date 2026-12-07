"""Attenuators (0.19, docs/21): the category grouped only by connector, the specification by bands of the models of the
example (Mini-Circuits VAT-20A+ and BW-S20W2+), the test with the hardware setup of a cable, the group delay as a
characterization, the flatness by bands, the own tolerances, the limitations of use, the certificate and the GUI."""

from __future__ import annotations

import csv
from datetime import date

import numpy as np
import pytest
import yaml
from conftest import TODAY, tph_workbook
from PySide6.QtWidgets import QApplication

from calelektra.catalog.migration import migrate_attenuators
from calelektra.core.frequency import FrequencyRange
from calelektra.gui.coupler_spec import ATTENUATOR, CouplerSpecTable
from calelektra.gui.equipment_dialogs import ModelDialog
from calelektra.gui.equipment_icons import GLYPHS, glyph_for
from calelektra.gui.group_dialog import GroupDialog
from calelektra.gui.procedures_view import ProcedureEditor
from calelektra.gui.report_tables import ReportTablesView
from calelektra.gui.services_view import EutDialog
from calelektra.procedures.attenuator import AttenuatorSpecification, attenuator_traces, evaluate_attenuator, flatness_rows
from calelektra.procedures.attenuator_report import attenuator_tables, prepare_attenuator_certificate
from calelektra.procedures.engine import AutoOperator, ProcedureRunner, prepare_run
from calelektra.procedures.limitations import ATTENUATOR as ATTENUATOR_KEY, UsageLimitation, apply_limitations, limitation_key, limitation_proposals
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate

DAY = date(2026, 12, 7)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def run(library, template: str, ambient=None):
    record = ProcedureRunner(library, library.procedures[template], AutoOperator(), today=TODAY, seed=1).run().record
    if ambient is not None:
        load_ambient_conditions(library, record, tph_workbook(ambient / "tph.xlsx", record.started, record.finished))
    return record


def test_the_category_and_the_models_of_the_datasheets(library):
    category = library.categories["atenuador"]
    assert category.group_required and category.group_criteria == ["conector"] and category.group_fields == []
    assert [port.name for port in category.port_defs({})] == ["A", "B"]  # as a cable: the DUT of its setup names them
    group = library.groups["atenuadores_sma"]
    assert group.criterion == "conector" and group.connectors == ["SMA"] and not group.values
    vat, bw = library.models["vat_20a"], library.models["bw_s20w2"]
    assert vat.group_id == bw.group_id == "atenuadores_sma"
    assert vat.values["potencia_max_w"] == 0.3 and bw.values["potencia_pico_w"] == 125
    assert bw.values["rango_frecuencia"] == ["DC", "18 GHz"] and str(library.frequency_range_of(library.euts["LE9402.001"]).range) == "DC – 18 GHz"
    # the setup of a cable: its template admits an attenuator as DUT and in its paths
    template = library.templates["camino_rf_2p_s"]
    assert "atenuador" in template.roles["dut"].categories and "atenuador" in template.paths["P1"].categories
    assert glyph_for("atenuador") == "atenuador" and "atenuador" in GLYPHS


def test_the_specification_by_bands():
    values = {
        "atenuacion_nominal_db": 20,
        "frecuencia_atenuacion_nominal": "10 MHz",
        "tolerancia_atenuacion_inferior_db": [{"hasta": "10 MHz", "valor": 0.3}, {"hasta": "6 GHz", "valor": None}],
        "tolerancia_atenuacion_superior_db": [{"hasta": "10 MHz", "valor": 0.3}, {"hasta": "6 GHz", "valor": None}],
        "vswr_max": [{"hasta": "3 GHz", "valor": 1.5}, {"hasta": "5 GHz", "valor": 1.6}],
    }
    spec = AttenuatorSpecification.from_fields(values, {"atenuacion_db": 0.1, "vswr_pct": 10}, FrequencyRange(0, 6e9))
    limits = spec.limits(np.array([10e6, 1e9, 4e9, 5.5e9, 7e9]))
    assert np.allclose(limits["att_low"][:1], 19.6) and np.allclose(limits["att_high"][:1], 20.4) and np.isnan(limits["att_low"][1:]).all()
    assert np.allclose(limits["vswr"][:3], [1.65, 1.65, 1.76]) and np.isnan(limits["vswr"][3:]).all()  # × (1 + 10 %); none above 5 GHz
    lines = dict(spec.criteria_lines())
    assert lines["Atenuación"] == ["20 dB ± 0.3 dB en el rango DC a 10 MHz"]
    assert lines["VSWR máximo"] == ["≤ 1.50:1 (DC – 3 GHz) y ≤ 1.60:1 (3 GHz – 5 GHz)"]
    assert lines["Tolerancias adicionales"] == ["0.1 dB sobre la atenuación", "10 % sobre el VSWR"]
    # asymmetric tolerances (the BW-S20W2+: −0.5 / +0.8 dB); one alone is ± that value
    spec = AttenuatorSpecification.from_fields({"atenuacion_nominal_db": 20, "tolerancia_atenuacion_inferior_db": 0.5, "tolerancia_atenuacion_superior_db": 0.8}, None, FrequencyRange(0, 18e9))
    assert dict(spec.criteria_lines())["Atenuación"] == ["20 dB −0.5 dB / +0.8 dB en el rango de frecuencias de DC a 18 GHz"]
    low, high = spec.attenuation_window()
    assert low.values == [19.5] and high.values == [20.8]
    alone = AttenuatorSpecification.from_fields({"atenuacion_nominal_db": 10, "tolerancia_atenuacion_inferior_db": 0.4})
    assert [band.values for band in alone.attenuation_window()] == [[9.6], [10.4]]
    # minimum and maximum instead; both ways: a problem, the minimum and the maximum are evaluated
    both = AttenuatorSpecification.from_fields({"atenuacion_nominal_db": 10, "tolerancia_atenuacion_inferior_db": 0.4, "atenuacion_min_db": 9})
    assert both.problems and both.attenuation_window()[0].values == [9.0] and both.attenuation_window()[1] is None
    record = AttenuatorSpecification.from_record(spec.to_record())
    assert record.attenuation_window()[1].values == [20.8] and record.nominal_range == spec.nominal_range


def test_flatness_band_by_band():
    f = np.linspace(10e6, 6e9, 600)
    s = np.zeros((len(f), 2, 2), dtype=complex)
    attenuation = 20 + 0.1 * f / 6e9  # 0.1 dB of variation: a flatness of 0.05 dB over the whole range
    s[:, 1, 0] = s[:, 0, 1] = 10 ** (-attenuation / 20)
    s[:, 0, 0] = s[:, 1, 1] = 0.02
    traces = attenuator_traces(f, s, {"S21": (np.full(len(f), 0.04), np.full(len(f), 0.3)), "S12": (np.full(len(f), 0.04), np.full(len(f), 0.3))})
    spec = AttenuatorSpecification.from_fields(
        {"atenuacion_nominal_db": 20, "planitud_max_db": [{"hasta": "3 GHz", "valor": 0.02}, {"hasta": "6 GHz", "valor": 0.03}]}, None, FrequencyRange(0, 6e9)
    )
    rows = flatness_rows(f, traces["atenuacion_fwd"], spec)
    assert [row["resultado"] for row in rows] == ["FALLA", "PASA"]
    assert rows[0]["planitud"] == pytest.approx(0.0248, abs=1e-3) and rows[1]["planitud"] == pytest.approx(0.025, abs=1e-3)
    assert rows[1]["u"] == pytest.approx(np.sqrt(2) * 0.04 / 2)
    entries = {entry["clave"]: entry for entry in evaluate_attenuator(f, traces, spec)}
    assert entries["planitud"]["resultado"] == "FALLA" and [b["resultado"] for b in entries["planitud"]["parametros"][0]["bandas"]] == ["FALLA", "PASA"]
    assert "atenuacion" not in entries  # no window declared: only the flatness


def test_the_tests_of_the_example(library, tmp_path):
    for template, eut in (("atenuador_vat_20a", "LE9401.001"), ("atenuador_bw_s20w2", "LE9402.001")):
        plan = prepare_run(library, library.procedures[template], TODAY)
        assert plan.ok and plan.is_attenuator and plan.attenuator_spec is not None and plan.cable_spec is None
        record = run(library, template)
        assert record.status == "completado" and record.verdict == "PASA" and record.dut["categoria"] == "atenuador"
        assert record.dut["id"] == eut and record.is_attenuator and record.attenuator_specification
        entries = {entry["clave"]: entry for entry in record.spec_results}
        assert set(entries) == {"atenuacion", "vswr"}  # the group delay: a characterization, not evaluated
        assert [p["parametro"] for p in entries["atenuacion"]["parametros"]] == ["Fwd", "Rev"]
        directions = record.results["sentidos"]["Fwd"]
        assert 20 < directions["atenuacion_db"]["min"] < directions["atenuacion_db"]["max"] < 20.2 and "perdida_insercion_peor_db" not in directions
        assert record.results["atenuador"]["retardo"]["min"] > 0
        path = record.folder / next(name for name in record.files if name.endswith("_fwd_rev.csv"))
        first = path.read_text(encoding="utf-8").splitlines()[0]
        header = next(csv.reader([first], delimiter=";" if ";" in first else ","))
        assert any(column.startswith("Atenuación S21 (Fwd, dB)") for column in header) and any("caracterización" in column for column in header)
    vat = run(library, "atenuador_vat_20a")
    attenuation = next(e for e in vat.spec_results if e["clave"] == "atenuacion")
    assert attenuation["parametros"][0]["evaluados"] == 1  # the VAT-20A+ declares its attenuation at 10 MHz only
    bw = AttenuatorSpecification.from_record(run(library, "atenuador_bw_s20w2").attenuator_specification)
    assert bw.tolerances["atenuacion_db"] == 0.1 and bw.origin["vswr_max"] == "modelo"


def test_own_tolerances_fail_and_their_comment(library, tmp_path):
    eut = library.euts["LE9402.001"].model_copy(deep=True)
    eut.values["tolerancia_atenuacion_superior_db"] = 0.02  # the simulated attenuator: 20.03 – 20.13 dB
    eut.values["planitud_max_db"] = 0.01  # not declared by the manufacturer
    library.save_eut(eut)
    record = run(library, "atenuador_bw_s20w2", ambient=tmp_path)
    entries = {entry["clave"]: entry for entry in record.spec_results}
    assert record.verdict == "FALLA" and entries["atenuacion"]["resultado"] == "FALLA" and entries["planitud"]["resultado"] == "FALLA"
    spec = AttenuatorSpecification.from_record(record.attenuator_specification)
    assert spec.origin["tolerancia_atenuacion_superior_db"] == "equipo" and record.attenuator_specification["fabricante"]["tolerancia_atenuacion_superior_db"] == 0.8
    certificate = prepare_attenuator_certificate(library, record, report_date=DAY)
    comments = certificate.context["comentarios"]
    assert any("una tolerancia de +0.02 dB sobre la atenuación, distinta a la declarada por el fabricante" in c for c in comments)
    assert any("una tolerancia de 0.01 dB máximo sobre la planitud, no declarada por el fabricante" in c for c in comments)
    criteria = {item["nombre"]: item["lineas"] for item in certificate.context["criterios"]}
    assert criteria["Atenuación"] == ["20 dB −0.5 dB / +0.8 dB en el rango de frecuencias de 10 MHz a 18 GHz"]  # those of the manufacturer
    assert certificate.context["resultado_final"] == "FALLA" and certificate.context["planitud"][0]["resultado"] == "FALLA"
    # limitations of use: the parameters and the ports of an attenuator
    assert limitation_key(record) == ATTENUATOR_KEY
    proposals = limitation_proposals(record)
    assert {p.parameter for p in proposals if p.kind == "parametro"} == {"atenuacion_fwd", "atenuacion_rev"}
    verdict = apply_limitations(library, record, [UsageLimitation(kind="parametro", parameter="atenuacion_fwd"), UsageLimitation(kind="parametro", parameter="atenuacion_rev")])
    assert verdict == "PASA_CON_LIMITACIONES"
    with pytest.raises(ValueError, match="no es un parámetro de este ensayo"):
        apply_limitations(library, record, [UsageLimitation(kind="parametro", parameter="perdida_fwd")])


def test_the_certificate(library, tmp_path):
    record = run(library, "atenuador_bw_s20w2", ambient=tmp_path)
    path, certificate = generate_certificate(library, record, tmp_path / "cert.docx", report_date=DAY)
    assert path.is_file() and certificate.template.name == "certificado_atenuador.docx"
    context = certificate.context
    assert context["magnitudes"].startswith("la atenuación y el VSWR en Fwd. y Rev.") and context["rango"] == {"inicio": "10 MHz", "fin": "18 GHz"}
    assert [f["clave"] for f in context["figuras"]] == ["vswr_fwd", "vswr_rev", "atenuacion_fwd", "atenuacion_rev", "retardo"]
    assert "El fabricante no especifica el desfase de grupo del atenuador (Figura 5)" in context["comentarios"][-1]
    row = context["fwd"][0]
    assert row["frecuencia"] == "10 MHz" and row["limite_atenuacion"] == "19.40 – 20.90" and row["atenuacion"].endswith(" dB")
    assert context["rev"][0]["vswr"].startswith("1.0") and context["planitud"] == []
    assert (path.parent / "cert_figuras" / "figura_atenuacion_fwd.png").is_file()
    from docx import Document

    text = "\n".join(p.text for p in Document(str(path)).paragraphs)
    assert "Calibración de la atenuación y el VSWR" in text and "{{" not in text and "Resultado final: PASA" in text
    tables = attenuator_tables(library, record)
    assert len(tables.rows["fwd"]) == len(tables.nominal) and tables.span.stop == 18e9


def test_the_gui_of_an_attenuator(qapp, library, tmp_path):
    # the model: its specification by bands in the table of the attenuator (nominal and tolerances, or min and max)
    dialog = ModelDialog(library, library.models["bw_s20w2"])
    table = dialog.coupler_table
    assert dialog.coupler_card.isVisibleTo(dialog) and not dialog.specs_card.isVisibleTo(dialog) and not dialog.import_button.isVisibleTo(dialog)
    assert table.profile is ATTENUATOR and table.mode == "nominal" and table.nominal.text() == "20" and table.table.rowCount() == 4
    assert table.cell(0, "tolerancia_atenuacion_inferior_db") == "0,5" and table.cell(3, "vswr_max") == ""
    built = dialog.build()
    assert built.values["tolerancia_atenuacion_superior_db"] == 0.8 and built.values["vswr_max"][-1] == {"hasta": "12.4 GHz", "valor": 1.3}
    table.set_mode("minmax")
    for row in range(table.table.rowCount()):
        table.set_cell(row, "atenuacion_min_db", "19,5")
        table.set_cell(row, "atenuacion_max_db", "20,8")
    built = dialog.build()
    assert built.values["atenuacion_min_db"] == 19.5 and "tolerancia_atenuacion_inferior_db" not in built.values
    empty = CouplerSpecTable(profile=ATTENUATOR)
    empty.set_cell(0, "tolerancia_atenuacion_inferior_db", "0,3")
    with pytest.raises(Exception, match="hace falta la atenuación nominal"):
        empty.values()
    # the EUT: the specification of its model and its own tolerances
    eut = EutDialog(library, library.euts["LE9401.001"])
    assert eut.coupler_spec is not None and eut.coupler_spec.profile is ATTENUATOR and eut.coupler_spec.model_table.table.rowCount() == 4
    # the group: only by connector, no fields
    group = GroupDialog(library, library.groups["atenuadores_sma"])
    assert [group.criterion.itemText(i) for i in range(group.criterion.count())] == ["conector"] and not group.criterion.isEditable()
    # the test template: the card of the attenuator, in the left column, with the additional tolerances
    editor = ProcedureEditor(library)
    editor.load(library.procedures["atenuador_bw_s20w2"])
    editor.refresh_check()
    assert editor.is_attenuator() and editor.attenuator_card.isVisibleTo(editor) and not editor.cable_box.isVisibleTo(editor)
    assert editor.attenuator_tolerances["atenuacion_db"].value() == 0.1 and "−0.5 dB / +0.8 dB" in editor.attenuator_info.text()
    editor.attenuator_tolerances["vswr_pct"].setValue(5)
    assert editor.build().attenuator_criteria == {"tolerancias_adicionales": {"atenuacion_db": 0.1, "vswr_pct": 5.0}}
    assert {editor.attenuator_card, editor.coupler_card, editor.cable_box} <= set(editor.left_cards)  # the criteria, in the left column
    # the tables of the certificate in the test window
    record = run(library, "atenuador_vat_20a")
    view = ReportTablesView()
    assert view.show_record(library, record) and view.layout_kind == "atenuador"
    assert view.tables["fwd"].horizontalHeaderItem(4).text().startswith("Atenuación") and view.tables["fwd"].rowCount() > 10


def test_attenuators_added_to_an_older_library(library_copy, tmp_path):
    for path in (library_copy / "catalogo" / "categorias" / "atenuador.yaml", library_copy / "informes" / "certificado_atenuador.docx"):
        path.unlink()
    for name in ("camino_rf_2p_s", "camino_rf_2p_s21"):  # the setup templates of a cable, before 0.19
        template = library_copy / "hardware_setups" / "plantillas" / f"{name}.yaml"
        data = yaml.safe_load(template.read_text(encoding="utf-8"))
        if name == "camino_rf_2p_s":
            data["roles"]["dut"]["categoria"] = ["cable_coaxial", "adaptador", "path"]
        for path_def in data["caminos"].values():
            path_def["categorias"] = ["cable_coaxial", "adaptador", "path"]
        template.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    for folder in ("procedimientos", "catalogo/grupos", "catalogo/modelos", "servicios"):  # what uses the category
        for path in (library_copy / folder).rglob("*.yaml"):
            if "atenuador" in path.read_text(encoding="utf-8"):
                path.unlink()
    done = migrate_attenuators(library_copy)
    assert len(done) == 4 and (library_copy / "informes" / "certificado_atenuador.docx").is_file()
    from calelektra.catalog.library import Library

    migrated = Library.load(library_copy)
    assert "atenuador" in migrated.categories and "atenuador" in migrated.templates["camino_rf_2p_s"].roles["dut"].categories
    assert migrate_attenuators(library_copy) == []


def test_an_attenuator_imported_from_its_file(library, tmp_path):
    """Its measurement from a Touchstone file, as a cable (docs/17): the same evaluation and results."""
    from datetime import datetime

    from calelektra.procedures.importing import ImportRunner

    measured = run(library, "atenuador_bw_s20w2")
    source = measured.folder / next(name for name in measured.files if name.endswith(".s2p"))
    record = ImportRunner(
        library, library.procedures["atenuador_bw_s20w2"], {"DUT": source}, datetime(2026, 10, 19, 10), folder=tmp_path / "importados", today=TODAY,
    ).run().record
    assert record.status == "completado" and record.is_attenuator and record.verdict == "PASA"
    assert {entry["clave"] for entry in record.spec_results} == {"atenuacion", "vswr"} and "atenuacion_db" in record.results["sentidos"]["Rev"]
