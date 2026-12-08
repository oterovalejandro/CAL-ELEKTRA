"""Attenuators (0.19 and 0.20, docs/21): the category grouped only by connector with the range of its group, the
specification of the models of the example (Mini-Circuits VAT-20A+ and BW-S20W2+: nominal ± tolerances, flatness as
an additional tolerance, VSWR by bands), the temperature coefficient as an uncertainty, the test with the hardware
setup of a cable, the optional characterization of the group delay, the own tolerances, the limitations of use, the
certificate, the specifications in the format of the laboratory and the GUI."""

from __future__ import annotations

import csv
import zipfile
from datetime import date

import numpy as np
import pytest
import yaml
from conftest import TODAY, tph_workbook
from PySide6.QtWidgets import QApplication

from calelektra.catalog.fields import FieldError
from calelektra.catalog.migration import migrate_attenuators
from calelektra.catalog.specifications import attenuator_values_from_rf, export_specifications, specifications_document
from calelektra.core.frequency import FrequencyRange
from calelektra.gui.coupler_spec import ATTENUATOR, CouplerSpecTable
from calelektra.gui.equipment_dialogs import ModelDialog
from calelektra.gui.equipment_icons import GLYPHS, glyph_for
from calelektra.gui.group_dialog import GroupDialog
from calelektra.gui.procedures_view import ProcedureEditor
from calelektra.gui.report_tables import ReportTablesView
from calelektra.gui.services_view import EutDialog
from calelektra.procedures.attenuator import AttenuatorSpecification, attenuator_traces, evaluate_attenuator
from calelektra.procedures.attenuator_report import attenuator_tables, prepare_attenuator_certificate
from calelektra.procedures.engine import AutoOperator, ProcedureRunner, prepare_run
from calelektra.procedures.limitations import ATTENUATOR as ATTENUATOR_KEY, UsageLimitation, apply_limitations, limitation_key, limitation_proposals
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate

DAY = date(2026, 12, 7)
VAT = {
    "atenuacion_nominal_db": 20,
    "frecuencia_atenuacion_nominal": "10 MHz",
    "tolerancia_atenuacion_inferior_db": 0.3,
    "tolerancia_atenuacion_superior_db": 0.3,
    "planitud_max_db": [{"hasta": "5 GHz", "valor": 0.4}, {"hasta": "6 GHz", "valor": 0.35}],
    "vswr_max": [{"hasta": "3 GHz", "valor": 1.5}, {"hasta": "5 GHz", "valor": 1.6}],
}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def run(library, template: str, ambient=None, temperature: float = 23.0):
    record = ProcedureRunner(library, library.procedures[template], AutoOperator(), today=TODAY, seed=1).run().record
    if ambient is not None:
        load_ambient_conditions(library, record, tph_workbook(ambient / "tph.xlsx", record.started, record.finished, temperature))
    return record


def test_the_category_and_the_models_of_the_datasheets(library):
    category = library.categories["atenuador"]
    assert category.group_required and category.group_criteria == ["conector"] and category.group_fields == ["rango_frecuencia"]
    assert [port.name for port in category.port_defs({})] == ["A", "B"]  # as a cable: the DUT of its setup names them
    assert {"atenuacion_min_db", "atenuacion_max_db", "variacion_temperatura_db"} <= set(category.obsolete_fields)
    assert not {"atenuacion_min_db", "variacion_temperatura_db"} & set(category.fields)
    group = library.groups["atenuadores_sma"]
    assert group.criterion == "conector" and group.connectors == ["SMA"] and group.values == {"rango_frecuencia": ["DC", "18 GHz"]}
    vat, bw = library.models["vat_20a"], library.models["bw_s20w2"]
    assert vat.group_id == bw.group_id == "atenuadores_sma"
    assert vat.values["potencia_max_w"] == 0.3 and bw.values["potencia_pico_w"] == 125
    assert vat.values["coeficiente_temperatura_db_db_c"] == 0.0002 and vat.values["temperatura_referencia_c"] == 25
    assert str(library.frequency_range_of(library.euts["LE9401.001"]).range) == "DC – 6 GHz"  # the model reduces that of its group
    assert str(library.frequency_range_of(library.euts["LE9402.001"]).range) == "DC – 18 GHz"
    assert not [issue for issue in library.load_issues if issue.code == "modelo.rango"]
    # the setup of a cable: its template admits an attenuator as DUT and in its paths
    template = library.templates["camino_rf_2p_s"]
    assert "atenuador" in template.roles["dut"].categories and "atenuador" in template.paths["P1"].categories
    assert glyph_for("atenuador") == "atenuador" and "atenuador" in GLYPHS


def test_the_specification_nominal_tolerances_and_flatness():
    spec = AttenuatorSpecification.from_fields(VAT, {"atenuacion_db": 0.1, "vswr_pct": 10}, FrequencyRange(0, 6e9))
    limits = spec.limits(np.array([10e6, 4e9, 5.5e9, 7e9]))
    # the flatness of its band is added to the tolerances: 20 ∓ (0.3 + 0.4 + 0.1) up to 5 GHz, ∓ (0.3 + 0.35 + 0.1) above
    assert np.allclose(limits["att_low"][:3], [19.2, 19.2, 19.25]) and np.allclose(limits["att_high"][:3], [20.8, 20.8, 20.75])
    assert np.isnan(limits["att_low"][3]) and np.allclose(limits["vswr"][:2], [1.65, 1.76]) and np.isnan(limits["vswr"][2:]).all()
    lines = dict(spec.criteria_lines(FrequencyRange(0, 6e9)))
    assert lines["Atenuación"] == ["20 dB ± 0.3 dB en el rango de frecuencias de DC a 6 GHz (nominal a 10 MHz)"]
    assert lines["Planitud"] == ["± 0.4 dB en el rango DC a 5 GHz", "± 0.35 dB en el rango 5 GHz a 6 GHz"]
    assert lines["VSWR máximo"] == ["≤ 1.50:1 (DC – 3 GHz) y ≤ 1.60:1 (3 GHz – 5 GHz)"]
    assert lines["Tolerancias adicionales"] == ["0.1 dB sobre la atenuación", "10 % sobre el VSWR"]
    assert "planitud_db" not in spec.tolerances  # the flatness is a tolerance of the manufacturer, not of the template
    # asymmetric tolerances (the BW-S20W2+: −0.5 / +0.8 dB); one alone is ± that value
    spec = AttenuatorSpecification.from_fields({"atenuacion_nominal_db": 20, "tolerancia_atenuacion_inferior_db": 0.5, "tolerancia_atenuacion_superior_db": 0.8}, None, FrequencyRange(0, 18e9))
    assert dict(spec.criteria_lines(FrequencyRange(0, 18e9)))["Atenuación"] == ["20 dB −0.5 dB / +0.8 dB en el rango de frecuencias de DC a 18 GHz"]
    low, high = spec.attenuation_window(np.array([1e9]))
    assert low.tolist() == [19.5] and high.tolist() == [20.8]
    alone = AttenuatorSpecification.from_fields({"atenuacion_nominal_db": 10, "tolerancia_atenuacion_inferior_db": 0.4})
    assert [list(bound) for bound in alone.attenuation_window(np.array([1e9]))] == [[9.6], [10.4]]
    # the minimum and the maximum are not used any more (0.20): a problem, and nothing evaluated with them
    old = AttenuatorSpecification.from_fields({"atenuacion_nominal_db": 10, "atenuacion_min_db": 9, "atenuacion_max_db": 11})
    assert any("ya no se usan" in problem for problem in old.problems) and np.isnan(old.limits(np.array([1e9]))["att_low"]).all()
    record = AttenuatorSpecification.from_record(spec.to_record())
    assert record.tolerance_high == spec.tolerance_high and record.nominal_range == spec.nominal_range


def test_the_flatness_only_widens_the_window():
    f = np.linspace(10e6, 6e9, 600)
    s = np.zeros((len(f), 2, 2), dtype=complex)
    attenuation = 20 + 0.5 * f / 6e9  # from 20 to 20.5 dB
    s[:, 1, 0] = s[:, 0, 1] = 10 ** (-attenuation / 20)
    s[:, 0, 0] = s[:, 1, 1] = 0.02
    traces = attenuator_traces(f, s, {"S21": (np.full(len(f), 0.04), np.full(len(f), 0.3)), "S12": (np.full(len(f), 0.04), np.full(len(f), 0.3))})
    values = {"atenuacion_nominal_db": 20, "tolerancia_atenuacion_inferior_db": 0.3}
    without = {e["clave"]: e for e in evaluate_attenuator(f, traces, AttenuatorSpecification.from_fields(values, None, FrequencyRange(0, 6e9)))}
    assert without["atenuacion"]["resultado"] == "FALLA" and "planitud" not in without  # above 20.3 dB from 3.6 GHz
    flat = AttenuatorSpecification.from_fields(values | {"planitud_max_db": 0.25}, None, FrequencyRange(0, 6e9))
    entries = {e["clave"]: e for e in evaluate_attenuator(f, traces, flat)}
    assert entries["atenuacion"]["resultado"] == "PASA" and set(entries) == {"atenuacion"}  # 20 ± 0.55 dB: no evaluation of its own
    # the temperature: a component of the uncertainty of the attenuation
    with_t = attenuator_traces(f, s, {"S21": (np.full(len(f), 0.04), np.full(len(f), 0.3)), "S12": (np.full(len(f), 0.04), np.full(len(f), 0.3))}, temperature_u=0.03)
    assert with_t["atenuacion_fwd"].uncertainty[0] == pytest.approx(0.05)


def test_the_temperature_coefficient_as_an_uncertainty():
    spec = AttenuatorSpecification.from_fields(VAT | {"coeficiente_temperatura_db_db_c": 0.0002, "temperatura_funcionamiento_c": [-45, 100]})
    assert spec.reference_temperature == 25.0  # by default: the «Electrical specifications at 25 °C»
    loaded = {"estado": "cargadas", "temperatura_c": {"min": 22.5, "max": 23.5}}
    assert spec.temperature_deviation(loaded) == 2.5 and spec.outside_operating(loaded) == []
    assert spec.temperature_uncertainty(loaded) == pytest.approx(2 * 0.0002 * 20 * 2.5 / np.sqrt(3))
    assert spec.temperature_uncertainty({"estado": "pendiente"}) is None  # without the conditions: none yet
    assert spec.outside_operating({"estado": "cargadas", "temperatura_c": {"min": -50, "max": 20}}) == [-50.0]
    assert AttenuatorSpecification.from_fields(VAT).temperature_uncertainty(loaded) is None  # without coefficient


def test_the_tests_of_the_example(library, tmp_path):
    for template, eut in (("atenuador_vat_20a", "LE9401.001"), ("atenuador_bw_s20w2", "LE9402.001")):
        plan = prepare_run(library, library.procedures[template], TODAY)
        assert plan.ok and plan.is_attenuator and plan.attenuator_spec is not None and plan.cable_spec is None
        record = run(library, template)
        assert record.status == "completado" and record.verdict == "PASA" and record.dut["categoria"] == "atenuador"
        assert record.dut["id"] == eut and record.is_attenuator and record.attenuator_specification
        entries = {entry["clave"]: entry for entry in record.spec_results}
        assert set(entries) == {"atenuacion", "vswr"}  # the flatness widens the window; the group delay is not evaluated
        assert [p["parametro"] for p in entries["atenuacion"]["parametros"]] == ["Fwd", "Rev"]
        assert entries["atenuacion"]["parametros"][0]["evaluados"] == entries["vswr"]["parametros"][0]["evaluados"] + (100 if eut == "LE9401.001" else 560)
        directions = record.results["sentidos"]["Fwd"]
        assert 20 < directions["atenuacion_db"]["min"] < directions["atenuacion_db"]["max"] < 20.2 and "perdida_insercion_peor_db" not in directions
        assert "temperatura" not in record.results["atenuador"]  # without the ambient conditions
        path = record.folder / next(name for name in record.files if name.endswith("_fwd_rev.csv"))
        first = path.read_text(encoding="utf-8").splitlines()[0]
        header = next(csv.reader([first], delimiter=";" if ";" in first else ","))
        assert any(column.startswith("Atenuación S21 (Fwd, dB)") for column in header)
    bw = run(library, "atenuador_bw_s20w2", ambient=tmp_path)
    temperature = bw.results["atenuador"]["temperatura"]
    assert temperature["delta_t_c"] == 2.0 and temperature["coeficiente_db_db_c"] == 0.0004 and temperature["referencia_c"] == 25.0
    assert temperature["U_atenuacion_db"] == pytest.approx(2 * 0.0004 * 20 * 2 / np.sqrt(3), abs=1e-5)
    spec = AttenuatorSpecification.from_record(bw.attenuator_specification)
    assert spec.tolerances["atenuacion_db"] == 0.1 and spec.origin["vswr_max"] == "modelo" and spec.temperature_coefficient == 0.0004


def test_own_tolerances_fail_and_their_comment(library, tmp_path):
    eut = library.euts["LE9402.001"].model_copy(deep=True)
    eut.values["tolerancia_atenuacion_superior_db"] = 0.02  # the simulated attenuator: 20.03 – 20.13 dB
    library.save_eut(eut)
    record = run(library, "atenuador_bw_s20w2", ambient=tmp_path)
    entries = {entry["clave"]: entry for entry in record.spec_results}
    assert record.verdict == "FALLA" and entries["atenuacion"]["resultado"] == "FALLA"
    spec = AttenuatorSpecification.from_record(record.attenuator_specification)
    assert spec.origin["tolerancia_atenuacion_superior_db"] == "equipo" and record.attenuator_specification["fabricante"]["tolerancia_atenuacion_superior_db"] == 0.8
    certificate = prepare_attenuator_certificate(library, record, report_date=DAY)
    comments = certificate.context["comentarios"]
    assert any("una tolerancia de +0.02 dB sobre la atenuación, distinta a la declarada por el fabricante" in c for c in comments)
    criteria = {item["nombre"]: item["lineas"] for item in certificate.context["criterios"]}
    assert criteria["Atenuación"] == ["20 dB −0.5 dB / +0.8 dB en el rango de frecuencias de 10 MHz a 18 GHz"]  # those of the manufacturer
    assert certificate.context["resultado_final"] == "FALLA" and "planitud" not in certificate.context
    # limitations of use: the parameters and the ports of an attenuator
    assert limitation_key(record) == ATTENUATOR_KEY
    proposals = limitation_proposals(record)
    assert {p.parameter for p in proposals if p.kind == "parametro"} == {"atenuacion_fwd", "atenuacion_rev"}
    verdict = apply_limitations(library, record, [UsageLimitation(kind="parametro", parameter="atenuacion_fwd"), UsageLimitation(kind="parametro", parameter="atenuacion_rev")])
    assert verdict == "PASA_CON_LIMITACIONES"
    with pytest.raises(ValueError, match="no es un parámetro de este ensayo"):
        apply_limitations(library, record, [UsageLimitation(kind="parametro", parameter="planitud")])


def _document(path):
    with zipfile.ZipFile(path) as archive:
        return archive.read("word/document.xml").decode("utf-8")


def test_the_certificate(library, tmp_path):
    from docx import Document
    from docx.oxml.ns import qn

    # the BW-S20W2+: its template characterizes the group delay (optional)
    record = run(library, "atenuador_bw_s20w2", ambient=tmp_path)
    path, certificate = generate_certificate(library, record, tmp_path / "cert.docx", report_date=DAY)
    assert path.is_file() and certificate.template.name == "certificado_atenuador.docx"
    context = certificate.context
    assert context["magnitudes"] == "la atenuación y el VSWR en Fwd. y Rev." and context["rango"] == {"inicio": "10 MHz", "fin": "18 GHz"}
    assert context["caracterizacion_retardo"] and len(context["retardo"]) == len(context["fwd"])
    assert [f["clave"] for f in context["figuras"]] == ["vswr_fwd", "vswr_rev", "atenuacion_fwd", "atenuacion_rev", "retardo"]
    comments = context["comentarios"]
    assert any(c.startswith("La incertidumbre de la atenuación incluye el efecto de la temperatura ambiente: coeficiente de 0.0004 dB/dB/°C") for c in comments)
    assert "El fabricante no especifica el desfase de grupo del atenuador (Figura 5)" in comments[-1]
    row = context["fwd"][0]
    assert row["frecuencia"] == "10 MHz" and row["limite_atenuacion"] == "19.40 – 20.90" and row["atenuacion"].endswith(" dB")
    assert context["rev"][0]["vswr"].startswith("1.0") and (path.parent / "cert_figuras" / "figura_atenuacion_fwd.png").is_file()
    document = Document(str(path))
    text = "\n".join(p.text for p in document.paragraphs)
    assert "Calibración de la atenuación y el VSWR" in text and "{{" not in text and "Resultado final: PASA" in text
    # the requirements do not name the group delay; the tables: in portrait, their number at the start, with a bottom line
    requirements = text[text.index("Calibración de la atenuación") : text.index("Calibración de la atenuación") + 300]
    assert "desfase" not in requirements and "retardo" not in requirements
    assert all(section.orientation == 0 for section in document.sections)  # WD_ORIENT.PORTRAIT
    # the text of each caption in its order, with the number of its SEQ field (python-docx leaves it out of ``text``)
    captions = ["".join(node.text or "" for node in p._p.iter(qn("w:t"))) for p in document.paragraphs if p.text.startswith("Tabla ")]
    assert [caption.split(".")[0] for caption in captions][-3:] == ["Tabla 4", "Tabla 5", "Tabla 6"]
    assert "Caracterización del desfase de grupo" in captions[-1] and "Fwd" in captions[-3] and "Rev" in captions[-2]
    for table in document.tables[-3:]:
        last = table.rows[-1]._tr.xml
        assert 'w:bottom w:val="single"' in last
    tables = attenuator_tables(library, record)
    assert len(tables.rows["fwd"]) == len(tables.nominal) and tables.span.stop == 18e9 and tables.delay
    # the VAT-20A+: without the characterization of the delay, neither its table nor its figure
    vat = run(library, "atenuador_vat_20a", ambient=tmp_path)
    path, certificate = generate_certificate(library, vat, tmp_path / "vat.docx", report_date=DAY)
    assert not certificate.context["caracterizacion_retardo"] and len(certificate.context["figuras"]) == 4
    assert not any("desfase de grupo" in c for c in certificate.context["comentarios"])
    text = "\n".join(p.text for p in Document(str(path)).paragraphs)
    assert "Caracterización del desfase de grupo" not in text and "{%" not in text
    assert not attenuator_tables(library, vat).delay


def test_the_template_of_the_cable_has_the_bottom_line(library):
    xml = _document(library.root / "informes" / "certificado_cable.docx")
    assert xml.count('w:bottom w:val="single"') >= 2


def test_the_specifications_in_the_format_of_the_laboratory(library, tmp_path):
    path = export_specifications(library, library.models["vat_20a"], tmp_path / "vat.yaml", DAY)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Especificaciones de Mini-Circuits VAT-20A+") and "  - {f_mhz: [0, 5000], max: 0.4}" in text
    data = yaml.safe_load(text)
    assert data["dispositivo"] == "Mini-Circuits VAT-20A+" and data["rango_mhz"] == [0, 6000] and data["tolerancia_db"] == 0.0
    assert data["atenuacion_nominal_db"] == 20.0 and data["frecuencia_nominal_mhz"] == 10
    assert data["atenuacion"] == [{"f_mhz": [0, 6000], "min": 19.7, "max": 20.3}]
    assert data["vswr"] == [{"f_mhz": [0, 3000], "max": 1.5}, {"f_mhz": [3000, 5000], "max": 1.6}]
    assert data["coeficiente_temperatura_db_db_c"] == 0.0002 and data["temperatura_funcionamiento_c"] == [-45, 100]
    assert data["origen"]["planitud_max_db"] == "modelo" and "especificaciones" not in data
    # and back: the tolerances from the window around the nominal
    values = attenuator_values_from_rf(data)
    assert values["tolerancia_atenuacion_inferior_db"] == values["tolerancia_atenuacion_superior_db"] == 0.3
    assert values["planitud_max_db"] == [{"hasta": "5 GHz", "valor": 0.4}, {"hasta": "6 GHz", "valor": 0.35}]
    assert values["frecuencia_atenuacion_nominal"] == "10 MHz" and values["coeficiente_temperatura_db_db_c"] == 0.0002
    bw = attenuator_values_from_rf(specifications_document(library, library.models["bw_s20w2"], DAY))
    assert (bw["tolerancia_atenuacion_inferior_db"], bw["tolerancia_atenuacion_superior_db"]) == (0.5, 0.8)
    with pytest.raises(ValueError, match="no tiene especificaciones de atenuador"):
        attenuator_values_from_rf({"dispositivo": "x"})
    # every category: the specification of a cable by bands, in the same format
    cable = specifications_document(library, library.models["cable_coaxial_292_hh_k"], DAY)
    assert cable["vswr_conector_a"] == [{"f_mhz": [0, 40000], "max": 1.15}] and cable["k1_atenuacion"] == 0.26 and cable["rango_mhz"] == [0, 40000]


def test_the_gui_of_an_attenuator(qapp, library, tmp_path):
    # the model: nominal ± tolerances (no minimum and maximum), with its frequency, in the card of the specification
    dialog = ModelDialog(library, library.models["vat_20a"])
    table = dialog.coupler_table
    assert dialog.coupler_card.isVisibleTo(dialog) and not dialog.specs_card.isVisibleTo(dialog) and dialog.import_button.isVisibleTo(dialog)
    assert not dialog.identity_form.isRowVisible(dialog.variant) and not dialog.identity_form.isRowVisible(dialog.status)
    assert table.profile is ATTENUATOR and table.mode == "nominal" and not table.coupling_mode.isVisibleTo(dialog)
    assert table.nominal.text() == "20" and table.nominal_frequency is not None and table.nominal_frequency.text() == "10 MHz"
    assert "frecuencia_atenuacion_nominal" not in dialog.form.editors and "variacion_temperatura_db" not in dialog.form.editors
    assert table.cell(0, "planitud_max_db") == "0,4" and "Planitud" in table.table.horizontalHeaderItem(4).text()
    table.nominal_frequency.setText("50 MHz")
    built = dialog.build()
    assert built.values["frecuencia_atenuacion_nominal"] == "50 MHz" and built.values["tolerancia_atenuacion_superior_db"] == 0.3
    assert "atenuacion_min_db" not in built.values
    # the range of a model: inside that of its group (DC – 18 GHz), never wider
    dialog.form.editors["rango_frecuencia"].set_value(["DC", "26.5 GHz"])
    with pytest.raises(FieldError, match="no puede ser más amplio que el de su grupo"):
        dialog.build()
    # its specifications from a file in the format of the laboratory
    path = export_specifications(library, library.models["bw_s20w2"], tmp_path / "bw.yaml", DAY)
    assert dialog.import_specifications(path)
    assert table.cell(0, "tolerancia_atenuacion_superior_db") == "0,8" and table.nominal.text() == "20"
    empty = CouplerSpecTable(profile=ATTENUATOR)
    empty.set_cell(0, "tolerancia_atenuacion_inferior_db", "0,3")
    with pytest.raises(Exception, match="hace falta la atenuación nominal"):
        empty.values()
    # the EUT: the specification of its model and its own tolerances
    eut = EutDialog(library, library.euts["LE9401.001"])
    assert eut.coupler_spec is not None and eut.coupler_spec.profile is ATTENUATOR and eut.coupler_spec.model_table.table.rowCount() >= 2
    # the group: only by connector, with its range
    group = GroupDialog(library, library.groups["atenuadores_sma"])
    assert [group.criterion.itemText(i) for i in range(group.criterion.count())] == ["conector"] and not group.criterion.isEditable()
    # the test template: the card of the attenuator, in the left column, the additional tolerances and the optional delay
    editor = ProcedureEditor(library)
    editor.load(library.procedures["atenuador_bw_s20w2"])
    editor.refresh_check()
    assert editor.is_attenuator() and editor.attenuator_card.isVisibleTo(editor) and not editor.cable_box.isVisibleTo(editor)
    assert set(editor.attenuator_tolerances) == {"atenuacion_db", "vswr_pct"} and editor.attenuator_delay.isChecked()
    assert editor.attenuator_tolerances["atenuacion_db"].value() == 0.1 and "−0.5 dB / +0.8 dB" in editor.attenuator_info.text()
    editor.attenuator_tolerances["vswr_pct"].setValue(5)
    assert editor.build().attenuator_criteria == {"tolerancias_adicionales": {"atenuacion_db": 0.1, "vswr_pct": 5.0}, "caracterizacion_retardo": True}
    editor.attenuator_delay.setChecked(False)
    assert "caracterizacion_retardo" not in editor.build().attenuator_criteria
    assert {editor.attenuator_card, editor.coupler_card, editor.cable_box} <= set(editor.left_cards)  # the criteria, in the left column
    # the tables of the certificate in the test window: without the delay if it is not characterized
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


def test_a_library_of_0_19_goes_to_0_20(library_copy):
    category = library_copy / "catalogo" / "categorias" / "atenuador.yaml"
    data = yaml.safe_load(category.read_text(encoding="utf-8"))
    data["campos"].pop("temperatura_referencia_c")  # the category of 0.19
    data["campos"]["atenuacion_min_db"] = {"etiqueta": "Atenuación mínima", "tipo": "numero_bandas", "nivel": "ambos"}
    category.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    model = library_copy / "catalogo" / "modelos" / "bw_s20w2.yaml"
    data = yaml.safe_load(model.read_text(encoding="utf-8"))
    for key in ("tolerancia_atenuacion_inferior_db", "tolerancia_atenuacion_superior_db"):
        data["campos"].pop(key)
    data["campos"] |= {"atenuacion_min_db": 19.5, "atenuacion_max_db": [{"hasta": "8 GHz", "valor": 20.8}, {"hasta": "18 GHz", "valor": 21}], "variacion_temperatura_db": 0.3}
    model.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    template = library_copy / "procedimientos" / "atenuador_vat_20a.yaml"
    data = yaml.safe_load(template.read_text(encoding="utf-8"))
    data["criterios_atenuador"] = {"tolerancias_adicionales": {"atenuacion_db": 0.1, "planitud_db": 0.05}}
    template.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    report = library_copy / "informes" / "certificado_atenuador.docx"
    with zipfile.ZipFile(report, "w") as archive:  # as the template of 0.19: its last section in landscape, with the flatness
        archive.writestr("word/document.xml", '<w:document><w:sectPr><w:pgSz w:orient="landscape"/></w:sectPr>{{ planitud }}</w:document>')
    done = migrate_attenuators(library_copy)
    assert any("categoría «Atenuador» de 0.20" in line for line in done) and any("bw_s20w2.yaml" in line for line in done)
    assert any("atenuador_vat_20a.yaml" in line for line in done) and any("plantilla del certificado del atenuador de 0.20" in line for line in done)
    assert (library_copy / "copia_antes_de_0.20" / "catalogo" / "modelos" / "bw_s20w2.yaml").is_file()
    values = yaml.safe_load(model.read_text(encoding="utf-8"))["campos"]
    assert values["tolerancia_atenuacion_inferior_db"] == 0.5
    assert values["tolerancia_atenuacion_superior_db"] == [{"hasta": "8 GHz", "valor": 0.8}, {"hasta": "18 GHz", "valor": 1.0}]
    assert not {"atenuacion_min_db", "atenuacion_max_db", "variacion_temperatura_db"} & set(values)
    criteria = yaml.safe_load(template.read_text(encoding="utf-8"))["criterios_atenuador"]
    assert criteria == {"tolerancias_adicionales": {"atenuacion_db": 0.1}}
    assert "caracterizacion_retardo" in _document(report)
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
