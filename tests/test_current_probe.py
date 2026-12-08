"""Current probes and their JIG (0.21, docs/22): the categories (probes grouped by reference JIG and connector, the JIG
as an equipment with its datasheet and its certificate), the factor V/I (or I/V) in linear and in dB from the insertion
loss as the laboratory (ATN VNA Tools), the hardware setup with the probe inside the JIG, the flow of the calibration
(planes without the JIG, the JIG alone against its limits, the thru with the JIG, the probe), the certificates of the
probe and of the JIG, the limitations, the migration and the GUI."""

from __future__ import annotations

import zipfile
from datetime import date, datetime

import numpy as np
import pytest
import yaml
from conftest import TODAY, renew_calibration, tph_workbook
from PySide6.QtWidgets import QApplication

from calelektra.catalog.library import Library
from calelektra.catalog.migration import migrate_current_probes
from calelektra.core.frequency import FrequencyRange
from calelektra.core.issues import Severity
from calelektra.core.touchstone import Touchstone, read_touchstone, write_touchstone
from calelektra.gui.equipment_icons import GLYPHS, glyph_for
from calelektra.gui.group_dialog import GroupDialog
from calelektra.gui.import_measurements import ImportMeasurementsDialog
from calelektra.gui.procedures_view import ProcedureEditor
from calelektra.gui.report_tables import ReportTablesView
from calelektra.gui.setup_diagram import FIXTURE_W, build_diagram_model, connection_picture
from calelektra.gui.test_common import plan_html
from calelektra.gui.test_window import TestWindow
from calelektra.procedures.engine import PROBE_STEPS, AutoOperator, ProcedureRunner, compatible_setups, prepare_run
from calelektra.procedures.importing import ImportRunner, assign_files, file_issues, read_measurement_file
from calelektra.procedures.jig import JigSpecification, jig_check
from calelektra.procedures.limitations import PROBE, UsageLimitation, apply_limitations, limitation_key, limitation_proposals
from calelektra.procedures.probe import ProbeSpecification, factor_of_il, factor_uncertainty, probe_traces
from calelektra.procedures.probe_report import prepare_probe_certificate
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate
from calelektra.procedures.results import read_csv_columns
from calelektra.setups.analysis import analyze_setup

DAY = date(2026, 12, 8)
PEARSON_110 = {
    "relacion_v_i_nominal": 0.1,
    "carga_relacion_v_i": "alta impedancia",
    "tolerancia_v_i_inferior_pct": 0,
    "tolerancia_v_i_superior_pct": 1,
    "frecuencia_corte_inferior": "1 Hz",
    "frecuencia_corte_superior": "20 MHz",
}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def probes(library):
    renew_calibration(library, "VNA-BF-01")  # the E5061B of the example: its certificate expired on 2026-07-30
    return library


def run(library, template: str, ambient=None, operator=None):
    record = ProcedureRunner(library, library.procedures[template], operator or AutoOperator(), today=TODAY, seed=1).run().record
    if ambient is not None:
        load_ambient_conditions(library, record, tph_workbook(ambient / "tph.xlsx", record.started, record.finished))
    return record


def test_the_categories_groups_and_models(library):
    probe, jig = library.categories["sonda_corriente"], library.categories["jig"]
    assert probe.group_required and probe.group_criteria == ["JIG de referencia y conector"] and probe.group_fields == ["jig_referencia"]
    assert [port.name for port in probe.port_defs({})] == ["Salida"]
    assert not jig.group_required and jig.group_criteria == ["norma", "conector", "rango de frecuencia"]
    assert [port.name for port in jig.port_defs({})] == ["A", "B"]
    assert probe.fields["jig_referencia"].model_category == "jig"
    assert probe.fields["jig_referencia"].model_choices() == [("atn_jig_nnff_1ghz", "ATN NN-FF 1GHz")]
    group = library.groups["sondas_jig_nnff_bnc"]
    assert group.connectors == ["BNC"] and group.values["jig_referencia"] == "atn_jig_nnff_1ghz"
    assert library.groups["sondas_jig_nnff_sma"].connectors == ["SMA"]
    # the datasheets: Pearson 110 and 101, Bergoz FCT-055-0.5
    pearson = library.unit("LE9601.001")
    assert library.field(pearson, "relacion_v_i_nominal") == 0.1 and library.field(pearson, "corriente_pico_max_a") == 5000
    assert library.field(pearson, "jig_referencia") == "atn_jig_nnff_1ghz" and library.port_connector(pearson, "Salida").family == "BNC"
    assert library.field(library.unit("LE9602.001"), "producto_it_max_as") == 2.5
    assert library.field(library.unit("LE9603.001"), "carga_relacion_v_i") == "50 Ω"
    # the JIG: an equipment of the inventory with its calibration, and the EUT of its own calibration
    unit = library.unit("JIG-01")
    assert unit.reference == "LE9501.001" and unit.calibration.due == date(2028, 10, 26)
    assert str(library.field(unit, "vswr_max")).startswith("2 hasta 100 MHz") and library.unit("LE9501.001") is not None
    assert glyph_for("sonda_corriente") == "sonda_corriente" and glyph_for("jig") == "jig" and {"sonda_corriente", "jig"} <= set(GLYPHS)
    assert not [issue for issue in library.load_issues if issue.severity.name == "ERROR"]


def test_a_reference_to_a_model_that_is_not_a_jig(library_copy):
    path = library_copy / "catalogo" / "grupos" / "sondas_jig_nnff_bnc.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["campos"]["jig_referencia"] = "pearson_110"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    issues = [issue for issue in Library.load(library_copy).load_issues if issue.code == "campo.modelo"]
    assert issues and "no es un modelo de JIG de calibración" in issues[0].message


def test_the_factor_as_the_laboratory():
    """LE1737.000 (Pearson, k = 2): IL −59.9679 dB ± 0.3002 dB at 1 MHz → I/V 9.9631 A/V, +0.3503 / −0.3384."""
    il = np.array([-59.9679])
    assert factor_of_il(il, 2.0, "I/V")[0] == pytest.approx(9.9631, abs=1e-4)
    plus, minus = factor_uncertainty(factor_of_il(il, 2.0, "I/V"), np.array([0.3002]))
    assert (plus[0], minus[0]) == (pytest.approx(0.3503, abs=1e-4), pytest.approx(0.3384, abs=1e-4))
    assert factor_of_il(il, 2.0, "V/I")[0] == pytest.approx(1 / 9.9631, rel=1e-4)  # V/I, in V/A
    assert factor_of_il(np.array([-40.0]), 1.0)[0] == pytest.approx(0.5)  # a Bergoz on 50 Ω (k = 1): 0.5 V/A
    spec = ProbeSpecification.from_fields(PEARSON_110, 2.5, "V/I", False, FrequencyRange(1, 20e6))
    assert spec.k == 2 and spec.flat_il == pytest.approx(-60.0)
    f = np.array([5.0, 1e6, 20e6])
    limits = spec.limits(f)
    nominal = 20 * np.log10(0.1 * spec.response(f) / 100)  # the first-order cut-offs: −3 dB at 20 MHz
    assert np.allclose(limits["il_low"], nominal - 2.5) and np.allclose(limits["il_high"], nominal + 2.5)
    assert limits["il_nominal"][2] == pytest.approx(-63.01, abs=0.01)
    assert np.allclose(limits["factor_db_low"], limits["il_low"] + 40) and np.allclose(limits["factor_low"], 100 * 10 ** (limits["il_low"] / 20))
    lines = dict(spec.criteria_lines())
    assert lines["Relación V/I declarada"] == ["0.1 V/A +1/−0 % sobre alta impedancia (frecuencias de corte de 1 Hz y 20 MHz, −3 dB)"]
    assert lines["Tolerancia"] == ["± 2.5 dB con respecto a la pérdida de inserción nominal"]
    # in dB the factor is the insertion loss plus a constant: the same uncertainty
    s = np.zeros((3, 2, 2), complex)
    s[:, 1, 0] = s[:, 0, 1] = 10 ** (-60.1 / 20)
    traces = probe_traces(f, s, spec, {"S21": (np.full(3, 0.3), np.zeros(3)), "S12": (np.full(3, 0.3), np.zeros(3))})
    assert np.allclose(traces["factor_db_fwd"].values, -20.1) and np.allclose(traces["factor_db_fwd"].uncertainty, 0.3)
    # an own tolerance of the probe rules; without nominal or tolerance, nothing is evaluated
    own = ProbeSpecification.from_fields(PEARSON_110 | {"tolerancia_factor_db": 1.5}, 2.5)
    assert own.tolerance_db == 1.5 and own.tolerance_origin == "equipo"
    assert not ProbeSpecification.from_fields({"relacion_v_i_nominal": 0.1}).evaluable
    assert ProbeSpecification.from_record(spec.to_record()).limits(f)["il_low"] == pytest.approx(limits["il_low"])


def test_the_limits_of_the_jig():
    spec = JigSpecification.from_fields({"vswr_max": [{"hasta": "100 MHz", "valor": 2}], "perdidas_insercion_max_db": 1}, {"vswr_pct": 10})
    f = np.array([1e6, 50e6])
    s = np.zeros((2, 2, 2), complex)
    s[:, 0, 0] = s[:, 1, 1] = [0.1, 0.4]  # VSWR 1.22 and 2.33
    s[:, 1, 0] = s[:, 0, 1] = 0.95
    check = jig_check(f, s, spec, "JIG-01")
    assert check["correcto"] is False and check["vswr_fwd_max"] == pytest.approx(2.3333, abs=1e-3)
    assert [item["resultado"] for item in check["comprobaciones"]] == ["FALLA", "PASA"]  # 2.33 > 2 · 1.1; 0.45 dB ≤ 1 dB
    assert jig_check(f, s, None, "JIG-01")["correcto"] is None


def test_the_setup_of_a_probe_in_its_jig(probes):
    plan = prepare_run(probes, probes.procedures["sonda_pearson_110"], TODAY)
    assert plan.ok and plan.is_probe and plan.jig.id == "JIG-01" and plan.probe_spec.evaluable and plan.method == "UOSM"
    expanded = plan.measurements[0].expanded
    medida = [(c.a, c.b, c.kind) for c in expanded.template.connection_states["medida"].connections]
    # the output of the probe goes to PR2 through the adapter N – BNC; the JIG goes from PR1 to the load of the kit
    assert ("dut.Salida", "T-Salida-1.B", "coaxial") in medida and ("T-Salida-1.A", "P2-2.B", "coaxial") in medida
    assert ("dut", "jig", "sonda") in medida and [t.endpoint for t in expanded.terminations] == ["jig.B"]
    # the output of the probe reaches PR2 through its adapter (not the plane of its order, PR1: there is the JIG)
    assert expanded.plane_of("dut.Salida", "medida") == "PR2" and expanded.plane_of("jig.A", "medida") == "PR1"
    assert "Salida de la sonda en PR2 (con «ADP-NBNC-01»); la sonda alrededor del conductor del JIG «JIG-01»" in plan_html(probes, plan)
    # the range of the probe against the frequencies of the test (the setup from 5 Hz, cut to the range of the template)
    bergoz = probes.procedures["sonda_bergoz_fct"]
    assert not [i for i in prepare_run(probes, bergoz, TODAY).issues if "rango" in i.code]
    wide = prepare_run(probes, bergoz.model_copy(update={"test_range": None}), TODAY)
    assert [i.code for i in wide.issues if "rango" in i.code] == ["ensayo.rango_dut"]
    assert ("jig.B", "P2-2.B", "coaxial") in [(c.a, c.b, c.kind) for c in expanded.template.connection_states["jig"].connections]
    # the setup alone (its editor, without the probe): the adapter oriented from PR2, its BNC side towards the probe
    alone = analyze_setup(probes.setups["sonda_jig_nnff_bnc"], probes, TODAY)
    (adapter,) = alone.expanded.port_transitions["dut.Salida"]
    assert adapter.equipment_id == "ADP-NBNC-01" and adapter.vna_side == "B" and adapter.vna_connector.family == "BNC"
    assert ("T-Salida-1.A", "P2-2.B", "coaxial") in [(c.a, c.b, c.kind) for c in alone.expanded.template.connection_states["medida"].connections]
    assert not [i for i in alone.issues if i.code.startswith(("conexion", "camino", "terminacion")) and i.severity is not Severity.INFO]
    # the setups of a group of probes: the reference JIG and the connector of the probes
    matches = {match.setup.id: match for match in compatible_setups(probes, probes.procedures["sonda_pearson_110"])}
    assert matches["sonda_jig_nnff_bnc"].compatible and not matches["sonda_jig_nnff_sma"].compatible
    assert "no tiene conector BNC" in matches["sonda_jig_nnff_sma"].reasons[0]
    # a JIG that is not the reference one of the probe: the setup does not fit
    unit = probes.equipment["JIG-01"].model_copy(deep=True)
    unit.model_id = "atn_jig_otro"
    model = probes.models["atn_jig_nnff_1ghz"].model_copy(update={"id": "atn_jig_otro"})
    probes.models["atn_jig_otro"] = model
    probes.equipment["JIG-01"] = unit
    plan = prepare_run(probes, probes.procedures["sonda_pearson_110"], TODAY)
    assert any(issue.code == "ensayo.jig" and "se calibra en el JIG «ATN NN-FF 1GHz»" in issue.message for issue in plan.issues)


def test_the_calibration_of_a_probe(probes, tmp_path):
    prompts = []
    operator = AutoOperator(lambda prompt: prompts.append(prompt) or True)
    record = run(probes, "sonda_pearson_110", tmp_path, operator)
    assert record.status == "completado" and record.verdict == "PASA" and record.is_probe and [s.key for s in record.steps] == list(PROBE_STEPS)
    # the planes without the JIG, then the JIG alone, the thru with the JIG and the probe inside it
    titles = [prompt.title for prompt in prompts]
    assert titles.index("Colocar el JIG sin sonda") < titles.index("Verificación: thru con el JIG") < titles.index("Colocar la sonda en el JIG")
    assert all("Calibración" in title for title in titles[: titles.index("Colocar el JIG sin sonda")])
    probe_prompt = prompts[titles.index("Colocar la sonda en el JIG")]
    assert "con la transición «ADP-NBNC-01»" in probe_prompt.message and "la salida del JIG: B (N 50 Ω hembra) en la carga de 50 Ω" in probe_prompt.message
    jig = record.results["jig"]
    assert jig["equipo"] == "JIG-01" and jig["correcto"] is True and jig["vswr_fwd_max"] < 2
    checks = {check["comprobacion"].split(" ")[0]: check for check in record.verification["comprobaciones"]}
    assert checks["Reciprocidad"]["correcto"] and checks["Repetibilidad"]["correcto"] and record.verification["correcta"]
    assert record.probe_specification["k"] == 2 and record.probe_specification["factor"] == "V/I" and record.jig_specification["vswr_max"]
    assert [entry["clave"] for entry in record.spec_results] == ["perdida_insercion"]
    assert [p["parametro"] for p in record.spec_results[0]["parametros"]] == ["Fwd"]  # the template asks only for Fwd
    summary = record.results["sonda"]
    assert -63.5 < summary["perdida_fwd"]["min"] < summary["perdida_fwd"]["max"] < -59.5 and summary["factor"]["unidad"] == "V/A"  # −3 dB at 20 MHz
    names = record.files
    assert any(name.endswith("_jig.s2p") for name in names) and any(name.endswith("_elektra.csv") for name in names)
    header, columns = read_csv_columns(record.folder / next(name for name in names if name.endswith("_sonda.csv")))
    assert "Factor V/I Fwd (V/A)" in header and "Factor V/I Fwd (dB(V/A))" in header and "U+ Factor V/I Fwd (V/A)" in header
    elektra = (record.folder / next(name for name in names if name.endswith("_elektra.csv"))).read_text(encoding="utf-8").splitlines()
    assert elektra[2] == "freq[Hz]; IL[dB]; V/I[V/A]; V/I[dB(V/A)]"


def test_the_certificates(probes, tmp_path):
    from docx import Document

    record = run(probes, "sonda_bergoz_fct", tmp_path)
    path, certificate = generate_certificate(probes, record, tmp_path / "probe.docx", report_date=DAY)
    assert certificate.template.name == "certificado_sonda_corriente.docx" and record.verdict == "PASA"
    context = certificate.context
    assert context["requisitos"] == (
        "Medida de la pérdida de inserción en Fwd. y Rev. y del factor V/I, en lineal y en dB, en el rango de frecuencias de 200 Hz a 1 GHz."
    )
    assert context["criterios_titulo"].startswith("La sonda de corriente Bergoz FCT-055-0.5 se considerará conforme")
    assert dict((c["nombre"], c["lineas"]) for c in context["criterios"])["Pérdida de inserción nominal"] == ["IL (dB) = 20·log10( (V/I) / (1·50) ) = -40.00 dB"]
    assert context["factor"] == {"nombre": "Factor V/I", "unidad": "V/A", "unidad_db": "dB(V/A)", "k": "1"} and context["sentido_rev"]
    assert len(context["figuras"]) == 6 and context["fwd"][0]["u_factor"].startswith("+")
    row = context["rev"][0]
    assert row["limite_perdida"] == "-42.50 – -37.50" and row["limite_factor_db"] == "-8.52 – -3.52"
    text = "\n".join(p.text for p in Document(str(path)).paragraphs)
    assert "{{" not in text and "{%" not in text and "Resultado final: PASA" in text
    headers = [cell.text for cell in Document(str(path)).tables[-1].rows[0].cells]
    assert headers[4] == "Factor V/I (V/A)" and headers[7] == "Factor V/I (dB(V/A))"
    # the rows from the range of the template (200 Hz), with the values of the nearest point (the first one, 207.8 Hz)
    assert context["fwd"][0]["frecuencia"] == "200 Hz" and context["fwd"][0]["frecuencia_medida"].startswith("207.8")
    assert context["fwd"][-1]["frecuencia"] == "1 GHz"
    # only Fwd (a Pearson): neither the table nor the figures of Rev
    pearson = run(probes, "sonda_pearson_101", tmp_path)
    certificate = prepare_probe_certificate(probes, pearson, report_date=DAY)
    assert not certificate.context["sentido_rev"] and len(certificate.context["figuras"]) == 3
    path, _certificate = generate_certificate(probes, pearson, tmp_path / "pearson.docx", report_date=DAY)
    assert "calibración Rev" not in "\n".join(p.text for p in Document(str(path)).paragraphs)
    # the JIG: its VSWR Fwd and Rev and the insertion loss of its thru, in its range of use
    jig = run(probes, "jig_nnff_1ghz", tmp_path)
    assert jig.is_jig and jig.verdict == "PASA" and {e["clave"] for e in jig.spec_results} == {"vswr", "perdida_insercion"}
    path, certificate = generate_certificate(probes, jig, tmp_path / "jig.docx", report_date=DAY)
    assert certificate.template.name == "certificado_jig.docx"
    assert certificate.context["requisitos"] == "Medida de VSWR Fwd. y Rev. y de la pérdida de inserción del thru en el rango de frecuencias de uso de 200 Hz a 300 MHz."
    assert certificate.context["criterios"][0]["lineas"][0] == "200 Hz – 100 MHz: ≤ 2.00:1"
    rows = certificate.context["fwd"]
    assert rows[-1]["frecuencia"] == "300 MHz" and " " not in rows[0]["perdida"] and " " not in rows[0]["u_perdida"]
    for name in ("certificado_sonda_corriente.docx", "certificado_jig.docx"):  # in vertical, without the group delay
        with zipfile.ZipFile(probes.root / "informes" / name) as archive:
            xml = archive.read("word/document.xml").decode("utf-8")
        assert 'w:orient="landscape"' not in xml and "caracterizacion_retardo" not in xml


def test_limitations_and_the_ambient_conditions(probes, tmp_path):
    eut = probes.euts["LE9603.001"].model_copy(deep=True)
    eut.values["tolerancia_factor_db"] = 0.02  # an own tolerance of the probe that the simulated one does not meet
    probes.save_eut(eut)
    record = run(probes, "sonda_bergoz_fct")
    assert record.verdict == "FALLA" and record.probe_specification["origen_tolerancia"] == "equipo"
    assert limitation_key(record) == PROBE
    proposals = limitation_proposals(record)
    assert {p.parameter for p in proposals if p.kind == "parametro"} <= {"perdida_fwd", "perdida_rev"}
    verdict = apply_limitations(probes, record, [UsageLimitation(kind="parametro", parameter="perdida_fwd"), UsageLimitation(kind="parametro", parameter="perdida_rev")])
    assert verdict == "PASA_CON_LIMITACIONES"
    # with the ambient conditions the uncertainty is complete and the CSV of the probe is written again
    load_ambient_conditions(probes, record, tph_workbook(tmp_path / "tph.xlsx", record.started, record.finished))
    assert record.uncertainty["estado"] == "completa"
    header, _columns = read_csv_columns(record.folder / next(name for name in record.files if name.endswith("_sonda.csv")))
    assert "U Factor V/I Rev (dB(V/A))" in header


def test_probes_added_to_an_older_library(library_copy):
    for path in (
        library_copy / "catalogo" / "categorias" / "jig.yaml",
        library_copy / "catalogo" / "categorias" / "sonda_corriente.yaml",
        library_copy / "hardware_setups" / "plantillas" / "sonda_corriente_jig.yaml",
        library_copy / "informes" / "certificado_sonda_corriente.docx",
        library_copy / "informes" / "certificado_jig.docx",
    ):
        path.unlink()
    template = library_copy / "hardware_setups" / "plantillas" / "camino_rf_2p_s.yaml"
    data = yaml.safe_load(template.read_text(encoding="utf-8"))
    data["roles"]["dut"]["categoria"] = ["cable_coaxial", "adaptador", "path", "atenuador"]
    template.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    for folder in ("procedimientos", "catalogo/grupos", "catalogo/modelos", "catalogo/equipos", "servicios", "hardware_setups/configurados"):
        for path in (library_copy / folder).rglob("*.yaml"):
            if any(word in path.read_text(encoding="utf-8") for word in ("sonda_corriente", "categoria: jig", "jig_nnff", "JIG-01")):
                path.unlink()
    done = migrate_current_probes(library_copy)
    assert len(done) == 6 and (library_copy / "copia_antes_de_0.21" / "hardware_setups" / "plantillas" / "camino_rf_2p_s.yaml").is_file()
    migrated = Library.load(library_copy)
    assert {"jig", "sonda_corriente"} <= set(migrated.categories) and "sonda_corriente_jig" in migrated.templates
    assert "jig" in migrated.templates["camino_rf_2p_s"].roles["dut"].categories
    assert migrate_current_probes(library_copy) == []


def test_the_gui_of_the_probes(qapp, probes):
    # the setup: the JIG as a fixture with the probe around its conductor, its load after it, the output down to PR2
    plan = prepare_run(probes, probes.procedures["sonda_pearson_110"], TODAY)
    model = build_diagram_model(plan.template, plan.setup, probes, plan.analysis, "medida", plan.measurements[0].expanded)
    jig, probe = model.nodes["jig"], model.nodes["dut"]
    assert jig.fixture is not None and jig.fixture.probe == "dut" and jig.width == FIXTURE_W and probe.inside == "jig"
    assert model.positions["dut"][1] == model.positions["jig"][1] and not [edge for edge in model.edges if edge.kind == "sonda"]
    assert model.positions["carga:B"] == (model.positions["jig"][0] + FIXTURE_W + 16.0, model.positions["jig"][1])
    alone = build_diagram_model(plan.template, plan.setup, probes, plan.analysis, "jig", plan.expanded)
    assert alone.nodes["jig"].fixture is not None and alone.nodes["jig"].fixture.probe is None and alone.nodes["dut"].inside is None
    assert connection_picture(plan.measurements[0].expanded, probes, "medida") is not None
    assert connection_picture(plan.expanded, probes, "jig", focus="jig") is not None
    # the group of probes: its reference JIG among the models of JIG of the catalogue
    group = GroupDialog(probes, probes.groups["sondas_jig_nnff_bnc"])
    editor = group.form.editors.get("jig_referencia") or group.identity_form.editors["jig_referencia"]
    assert editor.combo.itemData(1) == "atn_jig_nnff_1ghz" and editor.raw() == "atn_jig_nnff_1ghz"
    # the test template: the criteria of the probe (tolerance, factor, Rev) and of a JIG
    procedures = ProcedureEditor(probes)
    procedures.load(probes.procedures["sonda_pearson_110"])
    procedures.refresh_check()
    assert procedures.is_probe() and procedures.probe_card.isVisibleTo(procedures) and procedures.probe_tolerance.value() == 2.5
    assert not procedures.probe_rev.isChecked() and "Relación V/I declarada" in procedures.probe_info.text()
    procedures.probe_factor.setCurrentIndex(procedures.probe_factor.findData("I/V"))
    procedures.probe_rev.setChecked(True)
    assert procedures.build().probe_criteria == {"factor": "I/V", "sentido_rev": True, "tolerancia_db": 2.5}
    assert {procedures.probe_card, procedures.jig_card} <= set(procedures.left_cards)
    procedures.load(probes.procedures["jig_nnff_1ghz"])
    procedures.refresh_check()
    assert procedures.is_jig() and procedures.jig_card.isVisibleTo(procedures) and not procedures.cable_box.isVisibleTo(procedures)
    # the tables of the certificate in the test window
    record = run(probes, "sonda_pearson_110")
    view = ReportTablesView()
    assert view.show_record(probes, record) and view.layout_kind == "sonda Factor V/I"
    assert view.tables["fwd"].horizontalHeaderItem(4).text().startswith("Factor V/I") and not view.tables["rev"].isVisibleTo(view)
    window = TestWindow(probes, record=record)
    assert window.tabs.isTabVisible(window.tabs.indexOf(window.report_tables)) and window.report_tables.layout_kind == "sonda Factor V/I"
    # the band of a tiny reflection (the JIG at low frequency: U of thousands of dB) is cut where |Γ| would reach 1
    plot = window.plot
    f = np.array([1e3, 1e6, 1e8])
    values = np.array([1e-5, 0.01, 0.3], dtype=complex)
    plot.uncertainty = {"DUT": {"S11": (np.array([2e4, 3.0, 0.5]), np.array([10.0, 10.0, 10.0]))}}
    _y, (low, high) = plot._values("db", "DUT", "S11", values, True, f)
    assert np.isnan(high[0]) and np.isnan(low[0]) and high[1] == pytest.approx(-37.0) and low[2] == pytest.approx(-10.958, abs=1e-3)
    window.close()


def test_the_import_of_a_probe(qapp, probes, tmp_path):
    measured = run(probes, "sonda_bergoz_fct")
    files = {m["nombre"]: measured.folder / m["fichero"] for m in measured.measurements}
    assert set(files) == {"DUT", "JIG"} and files["JIG"].name.endswith("_jig.s2p")
    # the file of the JIG by its name, the other one is the probe
    assert assign_files(["DUT", "JIG"], [files["JIG"], files["DUT"]]) == files
    assert assign_files(["DUT", "JIG"], [files["DUT"]]) == {"DUT": files["DUT"]}
    record = ImportRunner(probes, probes.procedures["sonda_bergoz_fct"], files, today=TODAY).run().record
    assert record.status == "completado" and record.imported and record.verdict == measured.verdict == "PASA"
    assert record.results["jig"]["correcto"] and record.results["sonda"] == measured.results["sonda"]
    assert [entry["medida"] for entry in record.importation["ficheros"]] == ["DUT", "JIG"] and not record.verification["realizada"]
    assert any(name.endswith("_jig.s2p") and not name.startswith("importados/") for name in record.files)
    assert "JIG «JIG-01» dentro de sus límites" in next(step.detail for step in record.steps if step.key == "importacion")
    # without the JIG: a warning and no check of the JIG; a JIG of one port is an error
    alone = ImportRunner(probes, probes.procedures["sonda_bergoz_fct"], {"DUT": files["DUT"]}, today=TODAY).run().record
    assert alone.verdict == "PASA" and "jig" not in alone.results
    plan = prepare_run(probes, probes.procedures["sonda_bergoz_fct"], TODAY)
    issues = file_issues(probes, plan, {"DUT": read_measurement_file(files["DUT"])})
    assert [issue.severity for issue in issues if "JIG sin sonda" in issue.message] == [Severity.WARNING]
    data = read_touchstone(files["JIG"])
    one_port = tmp_path / "jig.s1p"
    write_touchstone(one_port, Touchstone(1, data.frequencies, data.s[:, :1, :1]))
    issues = file_issues(probes, plan, {"DUT": read_measurement_file(files["DUT"]), "JIG": read_measurement_file(one_port)})
    assert any(issue.severity is Severity.ERROR and "el JIG necesita un .s2p" in issue.message for issue in issues)
    # the calibration of a JIG is imported as that of a cable
    jig = run(probes, "jig_nnff_1ghz")
    jig_files = {m["nombre"]: jig.folder / m["fichero"] for m in jig.measurements}
    imported = ImportRunner(probes, probes.procedures["jig_nnff_1ghz"], jig_files, today=TODAY).run().record
    assert imported.is_jig and imported.verdict == jig.verdict == "PASA" and imported.results["jig"] == jig.results["jig"]
    # the dialog: the probe and, optional, its JIG
    dialog = ImportMeasurementsDialog(probes, "sonda_bergoz_fct", probes.tests_folder, measured=datetime(2026, 10, 19, 10, 30))
    table = [[dialog.table.item(r, c).text() for c in range(2)] for r in range(dialog.table.rowCount())]
    assert table == [["Medida del EUT", "— sin fichero —"], ["JIG sin sonda (opcional)", "— sin fichero —"]]
    assert dialog.add_files([files["JIG"], files["DUT"]]) == files and dialog.imports() == files and dialog.accept_button.isEnabled()
    dialog.table.selectRow(1)
    dialog.remove_file()
    assert dialog.imports() == {"DUT": files["DUT"]} and dialog.accept_button.isEnabled()
    assert dialog.table.item(1, 2).text().startswith("Opcional")
    dialog.close()
