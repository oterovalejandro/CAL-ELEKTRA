"""Current probes and their JIG (0.21 and 0.22, docs/22): the categories (probes grouped by reference JIG and connector,
the JIG as an equipment with its datasheet and its certificate), the V/I of the datasheet as a value or a formula of f
(LaTeX), the factor V/I in linear and in dB from the insertion loss as the laboratory (ATN VNA Tools), the hardware
setup with the probe inside the JIG, the flow of the calibration (planes without the JIG, the JIG alone against its
VSWR, the thru with the JIG, the probe), the certificates of the probe (with equations of Word) and of the JIG, the
limitations, the migrations and the GUI."""

from __future__ import annotations

import zipfile
from datetime import date, datetime

import numpy as np
import pytest
import yaml
from conftest import TODAY, renew_calibration, tph_workbook
from PySide6.QtWidgets import QApplication

from calelektra.catalog.fields import FieldError
from calelektra.catalog.library import Library
from calelektra.catalog.migration import migrate_current_probes
from calelektra.core.frequency import FrequencyRange
from calelektra.core.issues import Severity
from calelektra.core.latex import parse_latex
from calelektra.core.touchstone import Touchstone, read_touchstone, write_touchstone
from calelektra.gui.coupler_spec import JIG
from calelektra.gui.equipment_dialogs import ModelDialog
from calelektra.gui.equipment_icons import GLYPHS, glyph_for
from calelektra.gui.group_dialog import GroupDialog
from calelektra.gui.import_measurements import ImportMeasurementsDialog
from calelektra.gui.procedures_view import ProcedureEditor
from calelektra.gui.report_tables import ReportTablesView
from calelektra.gui.services_view import EutDialog
from calelektra.gui.setup_diagram import (
    FIXTURE_B,
    FIXTURE_CX,
    FIXTURE_H,
    FIXTURE_W,
    NODE_W,
    build_diagram_model,
    connection_picture,
)
from calelektra.gui.test_common import plan_html
from calelektra.gui.test_window import TestWindow
from calelektra.procedures.engine import (
    PROBE_STEPS,
    AutoOperator,
    ProcedureRunner,
    compatible_setups,
    prepare_run,
)
from calelektra.procedures.importing import (
    ImportRunner,
    assign_files,
    file_issues,
    read_measurement_file,
)
from calelektra.procedures.jig import (
    JigSpecification,
    evaluate_jig,
    jig_check,
    jig_traces,
)
from calelektra.procedures.limitations import (
    PROBE,
    UsageLimitation,
    apply_limitations,
    limitation_key,
    limitation_proposals,
)
from calelektra.procedures.probe import (
    ProbeSpecification,
    factor_of_il,
    factor_uncertainty,
    legacy_formula,
    probe_traces,
)
from calelektra.procedures.probe_report import prepare_probe_certificate
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate
from calelektra.procedures.results import read_csv_columns
from calelektra.setups.analysis import analyze_setup

DAY = date(2026, 12, 8)
# the V/I of the Pearson of LE1737, as the laboratory writes it: 0.1 · f/√(f² + 1²) · 1/√(1 + (f/20·10⁶)²)
PEARSON_FORMULA = "0.1 \\cdot \\frac{f}{\\sqrt{f^{2}+1^{2}}} \\cdot \\frac{1}{\\sqrt{1+\\left(\\frac{f}{20\\cdot10^{6}}\\right)^{2}}}"
PEARSON_110 = {
    "relacion_v_i_formula": PEARSON_FORMULA,
    "carga_relacion_v_i": "alta impedancia",
    "tolerancia_v_i_inferior_pct": 0,
    "tolerancia_v_i_superior_pct": 1,
}
LEGACY_110 = {  # the same probe in 0.21: a value and its cut-off frequencies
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
    # the JIG may be grouped by standard (the name of the group), with no field «norma» (0.22)
    assert not jig.group_required and jig.group_criteria == ["norma", "conector", "rango de frecuencia"] and "norma" not in jig.fields
    assert jig.fields["ventana_max_sonda_mm"].label == "Diámetro máximo de sonda"
    assert [port.name for port in jig.port_defs({})] == ["A", "B"]
    assert probe.fields["jig_referencia"].model_category == "jig"
    assert probe.fields["jig_referencia"].model_choices() == [("atn_jig_nnff_1ghz", "ATN NN-FF 1GHz")]
    # the datasheet of a probe: its peak current, its outer diameter and its operating temperature (0.22)
    assert [key for key, spec in probe.fields.items() if spec.group == "Hoja de datos"] == ["corriente_pico_max_a", "diametro_exterior_mm", "temperatura_funcionamiento_c"]
    group = library.groups["sondas_jig_nnff_bnc"]
    assert group.connectors == ["BNC"] and group.values["jig_referencia"] == "atn_jig_nnff_1ghz"
    assert library.groups["sondas_jig_nnff_sma"].connectors == ["SMA"]
    # the V/I of the datasheets: a formula of f (Pearson 110, as LE1737) or a fixed value (Pearson 101, Bergoz)
    pearson = library.unit("LE9601.001")
    assert library.field(pearson, "relacion_v_i_formula") == PEARSON_FORMULA == legacy_formula(0.1, 1.0, 20e6)
    assert library.field(pearson, "relacion_v_i_nominal") is None and library.field(pearson, "corriente_pico_max_a") == 5000
    assert library.field(pearson, "jig_referencia") == "atn_jig_nnff_1ghz" and library.port_connector(pearson, "Salida").family == "BNC"
    assert library.field(library.unit("LE9602.001"), "relacion_v_i_nominal") == 0.01
    assert library.field(library.unit("LE9603.001"), "carga_relacion_v_i") == "50 Ω"
    # the JIG: an equipment of the inventory with its calibration, and the EUT of its own calibration
    unit = library.unit("JIG-01")
    assert unit.reference == "LE9501.001" and unit.calibration.due == date(2028, 10, 26)
    assert str(library.field(unit, "vswr_max")).startswith("2 hasta 100 MHz") and library.unit("LE9501.001") is not None
    assert library.field(unit, "perdidas_insercion_max_db") is None  # as its certificate: no insertion loss declared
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
    """LE1737.000 (Pearson, k = 2): IL −59.9679 dB ± 0.3002 dB at 1 MHz gives I/V 9.9631 A/V, +0.3503 / −0.3384 in
    the report; the factor is V/I (0.22): 0.100370 V/A, +0.0035296 / −0.0034097."""
    il = np.array([-59.9679])
    factor = factor_of_il(il, 2.0)
    assert factor[0] == pytest.approx(1 / 9.9631, rel=1e-4) and factor[0] == pytest.approx(0.100370, abs=1e-6)
    plus, minus = factor_uncertainty(factor, np.array([0.3002]))
    assert (plus[0], minus[0]) == (pytest.approx(0.0035296, abs=1e-6), pytest.approx(0.0034097, abs=1e-6))
    assert factor_of_il(np.array([-40.0]), 1.0)[0] == pytest.approx(0.5)  # a Bergoz on 50 Ω (k = 1): 0.5 V/A
    # the V/I of the datasheet as a formula of f: IL_nom = 20·log10(V/I(f)/(k·50)), −3 dB at the cut-offs
    spec = ProbeSpecification.from_fields(PEARSON_110, 2.5, False, FrequencyRange(1, 20e6))
    assert spec.k == 2 and spec.is_formula and spec.flat_il is None and not spec.problems
    f = np.array([5.0, 1e6, 20e6])
    expected = 0.1 * f / np.sqrt(f**2 + 1) / np.sqrt(1 + (f / 20e6) ** 2)
    assert np.allclose(spec.v_i(f), expected)
    limits = spec.limits(f)
    nominal = 20 * np.log10(expected / 100)
    assert np.allclose(limits["il_low"], nominal - 2.5) and np.allclose(limits["il_high"], nominal + 2.5)
    assert limits["il_nominal"][2] == pytest.approx(-63.01, abs=0.01)
    assert np.allclose(limits["factor_db_low"], limits["il_low"] + 40) and np.allclose(limits["factor_low"], 100 * 10 ** (limits["il_low"] / 20))
    lines = dict(spec.criteria_lines())
    assert lines["Relación V/I declarada"] == ["V/I = 0.1·f/√(f²+1²)·1/√(1+(f/(20·10⁶))²) V/A (f en Hz) +1/−0 % sobre alta impedancia"]
    assert lines["Pérdida de inserción nominal"] == ["IL (dB) = 20·log10( (V/I) / (2·50) )"]
    assert lines["Tolerancia"] == ["± 2.5 dB con respecto a la pérdida de inserción nominal"]
    # the equations of the certificate
    assert spec.v_i_latex().startswith("\\mathrm{V/I} = 0.1\\cdot \\frac{f}")
    assert parse_latex(spec.il_latex()).text() == "IL(dB) = 20·log₁₀((V/I)/(2·50))"
    # the V/I of 0.21 (a value and its cut-off frequencies) is the same formula
    legacy = ProbeSpecification.from_fields(LEGACY_110, 2.5, False, FrequencyRange(1, 20e6))
    assert legacy.formula == PEARSON_FORMULA and np.allclose(legacy.v_i(f), expected)
    # a fixed value: flat
    fixed = ProbeSpecification.from_fields({"relacion_v_i_nominal": 0.01}, 2.0)
    assert not fixed.is_formula and fixed.flat_il == pytest.approx(-80.0) and fixed.v_i_latex() == "\\mathrm{V/I} = 0.01"
    assert fixed.ratio_text() == "0.01 V/A sobre alta impedancia" and fixed.formula_text() == "IL (dB) = 20·log10( (V/I) / (2·50) ) = -80.00 dB"
    # a formula that does not compile, or that is not positive in the range of the probe: its problem, nothing evaluated
    broken = ProbeSpecification.from_fields({"relacion_v_i_formula": "0.1 \\cdot \\frac{f}{"}, 2.5)
    assert not broken.has_nominal and not broken.evaluable and any("no es válida" in problem for problem in broken.problems)
    negative = ProbeSpecification.from_fields({"relacion_v_i_formula": "0.1 - f"}, 2.5, True, FrequencyRange(1, 1e6))
    assert any("no da un valor positivo" in problem for problem in negative.problems)
    # in dB the factor is the insertion loss plus a constant: the same uncertainty
    s = np.zeros((3, 2, 2), complex)
    s[:, 1, 0] = s[:, 0, 1] = 10 ** (-60.1 / 20)
    traces = probe_traces(f, s, spec, {"S21": (np.full(3, 0.3), np.zeros(3)), "S12": (np.full(3, 0.3), np.zeros(3))})
    assert np.allclose(traces["factor_db_fwd"].values, -20.1) and np.allclose(traces["factor_db_fwd"].uncertainty, 0.3)
    # an own tolerance of the probe rules; without nominal or tolerance, nothing is evaluated
    own = ProbeSpecification.from_fields(PEARSON_110 | {"tolerancia_factor_db": 1.5}, 2.5)
    assert own.tolerance_db == 1.5 and own.tolerance_origin == "equipo"
    assert not ProbeSpecification.from_fields({"relacion_v_i_nominal": 0.1}).evaluable
    again = ProbeSpecification.from_record(spec.to_record())
    assert again.formula == PEARSON_FORMULA and again.limits(f)["il_low"] == pytest.approx(limits["il_low"])
    # a record of 0.21: its cut-off frequencies (and its factor, now always V/I)
    old = ProbeSpecification.from_record(
        {"relacion_v_i_nominal": 0.1, "frecuencia_corte_inferior_hz": 1.0, "frecuencia_corte_superior_hz": 20e6, "factor": "I/V", "tolerancia_db": 2.5}
    )
    assert old.is_formula and old.factor_name == "Factor V/I" and np.allclose(old.limits(f)["il_low"], limits["il_low"])



def test_the_limits_of_the_jig():
    spec = JigSpecification.from_fields({"vswr_max": [{"hasta": "100 MHz", "valor": 2}], "perdidas_insercion_max_db": 1}, {"vswr_pct": 10})
    f = np.array([1e6, 50e6])
    s = np.zeros((2, 2, 2), complex)
    s[:, 0, 0] = s[:, 1, 1] = [0.1, 0.4]  # VSWR 1.22 and 2.33
    s[:, 1, 0] = s[:, 0, 1] = 0.5  # a thru of 6 dB: over the 1 dB of its certificate
    # in the test of a probe the JIG is checked by its VSWR only; its thru is kept, without a limit (0.22)
    check = jig_check(f, s, spec, "JIG-01")
    assert check["correcto"] is False and check["vswr_fwd_max"] == pytest.approx(2.3333, abs=1e-3)
    assert [item["criterio"] for item in check["comprobaciones"]] == ["VSWR"] and check["comprobaciones"][0]["resultado"] == "FALLA"
    assert check["perdida_fwd_max"] == pytest.approx(6.0206, abs=1e-3)
    s[:, 0, 0] = s[:, 1, 1] = 0.1
    assert jig_check(f, s, spec, "JIG-01")["correcto"] is True
    assert jig_check(f, s, None, "JIG-01")["correcto"] is None
    # the certificate of the JIG: its insertion loss too, against its limit
    entries = {entry["clave"]: entry for entry in evaluate_jig(f, jig_traces(f, s), spec)}
    assert entries["vswr"]["resultado"] == "PASA" and entries["perdida_insercion"]["resultado"] == "FALLA"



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
    # a probe wider than what the JIG admits: a warning of the hardware setup (0.22)
    probes.models["atn_jig_nnff_1ghz"].values["ventana_max_sonda_mm"] = 30
    probes.models["pearson_110"].values["diametro_exterior_mm"] = 41
    fit = [issue for issue in prepare_run(probes, probes.procedures["sonda_pearson_110"], TODAY).issues if issue.code == "ensayo.sonda"]
    assert [issue.severity for issue in fit] == [Severity.WARNING] and "diámetro máximo de sonda 30 mm" in fit[0].message
    probes.models["pearson_110"].values["diametro_exterior_mm"] = 25
    assert not [issue for issue in prepare_run(probes, probes.procedures["sonda_pearson_110"], TODAY).issues if issue.code == "ensayo.sonda"]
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
    assert record.probe_specification["k"] == 2 and record.probe_specification["relacion_v_i_formula"] == PEARSON_FORMULA
    assert record.jig_specification["vswr_max"] and [check["criterio"] for check in jig["comprobaciones"]] == ["VSWR"]  # no limit to its thru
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

    def document_xml(path) -> str:
        with zipfile.ZipFile(path) as archive:
            return archive.read("word/document.xml").decode("utf-8")

    record = run(probes, "sonda_bergoz_fct", tmp_path)
    path, certificate = generate_certificate(probes, record, tmp_path / "probe.docx", report_date=DAY)
    assert certificate.template.name == "certificado_sonda_corriente.docx" and record.verdict == "PASA"
    context = certificate.context
    assert context["requisitos"] == (
        "Medida de la pérdida de inserción en Fwd. y Rev. y del factor V/I, en lineal y en dB, en el rango de frecuencias de 200 Hz a 1 GHz."
    )
    assert context["criterios_titulo"].startswith("La sonda de corriente Bergoz FCT-055-0.5 se considerará conforme")
    # the criteria as the reports of the laboratory: the declared V/I and the insertion loss, an equation of Word (0.22)
    assert context["declaracion"] == "de 0.5 V/A sobre 50 Ω, que se asocia con una pérdida de inserción de:" and not context["v_i_formula"]
    assert context["tolerancia_criterio"] == "Tolerancia de ± 2.5 dB con respecto a la pérdida de inserción nominal declarada por el fabricante."
    assert str(context["ecuacion_il"]).startswith("<m:oMathPara>") and "<m:f>" in str(context["ecuacion_il"])
    assert context["factor"] == {"nombre": "Factor V/I", "unidad": "V/A", "unidad_db": "dB(V/A)", "k": "1"} and context["sentido_rev"]
    assert len(context["figuras"]) == 6 and context["fwd"][0]["u_factor"].startswith("+")
    row = context["rev"][0]
    assert row["limite_perdida"] == "-42.50 – -37.50" and row["limite_factor_db"] == "-8.52 – -3.52"
    text = "\n".join(p.text for p in Document(str(path)).paragraphs)
    assert "{{" not in text and "{%" not in text and "Resultado final: PASA" in text
    assert "El fabricante declara una relación V/I de 0.5 V/A sobre 50 Ω, que se asocia con una pérdida de inserción de:" in text
    xml = document_xml(path)
    assert xml.count("<m:oMathPara>") == 1 and 'w:ascii="Cambria Math"' in xml and "<m:t>IL</m:t>" in xml
    headers = [cell.text for cell in Document(str(path)).tables[-1].rows[0].cells]
    assert headers[4] == "Factor V/I (V/A)" and headers[7] == "Factor V/I (dB(V/A))"
    # the rows from the range of the template (200 Hz), with the values of the nearest point (the first one, 207.8 Hz)
    assert context["fwd"][0]["frecuencia"] == "200 Hz" and context["fwd"][0]["frecuencia_medida"].startswith("207.8")
    assert context["fwd"][-1]["frecuencia"] == "1 GHz"
    # a Pearson 110: its V/I, a formula of f, is an equation too; only Fwd (neither the table nor the figures of Rev)
    pearson = run(probes, "sonda_pearson_110", tmp_path)
    certificate = prepare_probe_certificate(probes, pearson, report_date=DAY)
    assert not certificate.context["sentido_rev"] and len(certificate.context["figuras"]) == 3
    assert certificate.context["v_i_formula"] and certificate.context["declaracion"] == "sobre alta impedancia (+1/−0 %) de:"
    path, _certificate = generate_certificate(probes, pearson, tmp_path / "pearson.docx", report_date=DAY)
    text = "\n".join(p.text for p in Document(str(path)).paragraphs)
    assert "calibración Rev" not in text and "El fabricante declara una relación V/I sobre alta impedancia (+1/−0 %) de:" in text
    assert ", que se asocia con una pérdida de inserción de:" in text and document_xml(path).count("<m:oMathPara>") == 2
    # the template: the tables in Arial 9, on landscape pages (0.22)
    template = document_xml(probes.root / "informes" / "certificado_sonda_corriente.docx")
    assert 'w:orient="landscape"' in template and "{{r ecuacion_il }}" in template and "{{r ecuacion_v_i }}" in template
    assert 'w:ascii="Arial"' in template and '<w:sz w:val="18"/>' in template and "caracterizacion_retardo" not in template
    # the JIG: its VSWR Fwd and Rev in its range of use; no insertion loss declared, none in the certificate (as LE2332)
    jig = run(probes, "jig_nnff_1ghz", tmp_path)
    assert jig.is_jig and jig.verdict == "PASA" and {e["clave"] for e in jig.spec_results} == {"vswr"}
    path, certificate = generate_certificate(probes, jig, tmp_path / "jig.docx", report_date=DAY)
    assert certificate.template.name == "certificado_jig.docx" and not certificate.context["perdida_insercion"]
    assert certificate.context["requisitos"] == "Medida de VSWR Fwd. y Rev. en el rango de frecuencias de uso de 200 Hz a 300 MHz."
    assert certificate.context["criterios"][0]["lineas"][0] == "200 Hz – 100 MHz: ≤ 2.00:1"
    rows = certificate.context["fwd"]
    assert rows[-1]["frecuencia"] == "300 MHz" and " " not in rows[0]["perdida"] and " " not in rows[0]["u_perdida"]
    tables = Document(str(path)).tables
    assert [cell.text for cell in tables[-1].rows[0].cells] == ["Frecuencia", "VSWR. Puerto 2", "Incertidumbre VSWR", "Límite VSWR"]
    # with its insertion loss declared (its own limits): a requirement, with its limit, in the certificate of the JIG
    eut = probes.euts["LE9501.001"].model_copy(deep=True)
    eut.values["perdidas_insercion_max_db"] = [{"hasta": "300 MHz", "valor": 2}]
    probes.save_eut(eut)
    jig = run(probes, "jig_nnff_1ghz", tmp_path)
    assert {e["clave"] for e in jig.spec_results} == {"vswr", "perdida_insercion"} and jig.verdict == "PASA"
    path, certificate = generate_certificate(probes, jig, tmp_path / "jig_il.docx", report_date=DAY)
    assert certificate.context["requisitos"] == (
        "Medida de VSWR Fwd. y Rev. y de la pérdida de inserción del thru en el rango de frecuencias de uso de 200 Hz a 300 MHz."
    )
    headers = [cell.text for cell in Document(str(path)).tables[-1].rows[0].cells]
    assert headers[4] == "Pérdida de inserción Rev (dB)" and headers[6] == "Límite pérdida de inserción (dB)"
    template = document_xml(probes.root / "informes" / "certificado_jig.docx")
    assert 'w:orient="landscape"' not in template and "{%p if perdida_insercion %}" in template and 'w:ascii="Arial"' in template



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


def _yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _write(path, data) -> None:
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def test_a_library_of_0_21_goes_to_0_22(library_copy):
    """0.21 → 0.22: the V/I with its cut-off frequencies becomes its formula, the datasheet of a probe loses what
    left it, the factor I/V of a template goes (always V/I), a JIG loses its field «norma», and the categories and the
    templates of the certificates are those of 0.22; each file changed, first copied to ``copia_antes_de_0.22/``."""
    categories = library_copy / "catalogo" / "categorias"
    probe = _yaml(categories / "sonda_corriente.yaml")  # the category of 0.21: the cut-off frequencies, no formula
    probe["campos"].pop("relacion_v_i_formula")
    probe.pop("campos_obsoletos")
    probe["campos"]["frecuencia_corte_inferior"] = {"etiqueta": "Frecuencia de corte inferior", "tipo": "frecuencia", "nivel": "modelo"}
    probe["campos"]["frecuencia_corte_superior"] = {"etiqueta": "Frecuencia de corte superior", "tipo": "frecuencia", "nivel": "modelo"}
    probe["campos"]["tiempo_subida_ns"] = {"etiqueta": "Tiempo de subida", "tipo": "numero", "unidad": "ns", "nivel": "modelo"}
    _write(categories / "sonda_corriente.yaml", probe)
    jig = _yaml(categories / "jig.yaml")
    jig.pop("campos_obsoletos")
    jig["campos"]["norma"] = {"etiqueta": "Norma", "tipo": "texto", "nivel": "grupo"}
    _write(categories / "jig.yaml", jig)
    model_path = library_copy / "catalogo" / "modelos" / "pearson_110.yaml"
    model = _yaml(model_path)
    model["campos"].pop("relacion_v_i_formula")
    model["campos"] |= {"relacion_v_i_nominal": 0.1, "frecuencia_corte_inferior": "1 Hz", "frecuencia_corte_superior": "20 MHz", "tiempo_subida_ns": 3.5}
    _write(model_path, model)
    jig_path = library_copy / "catalogo" / "modelos" / "atn_jig_nnff_1ghz.yaml"
    jig_model = _yaml(jig_path)
    jig_model["campos"]["norma"] = "CISPR 16-1-2"
    _write(jig_path, jig_model)
    template_path = library_copy / "procedimientos" / "sonda_pearson_110.yaml"
    template = _yaml(template_path)
    template["criterios_sonda"]["factor"] = "I/V"
    _write(template_path, template)
    report = library_copy / "informes" / "certificado_sonda_corriente.docx"
    report.write_bytes((library_copy / "informes" / "certificado_atenuador.docx").read_bytes())  # not one of 0.22
    old = Library.load(library_copy)
    warnings = {issue.code for issue in old.load_issues if issue.severity is Severity.WARNING}
    assert {"categoria.anterior", "plantilla.criterios"} <= warnings
    assert old.field(old.unit("LE9601.001"), "frecuencia_corte_superior") == 20e6  # still read as it was
    done = migrate_current_probes(library_copy)
    changed = {line.split(":")[0] for line in done}
    assert changed == {
        "catalogo/categorias/jig.yaml",
        "catalogo/categorias/sonda_corriente.yaml",
        "informes/certificado_sonda_corriente.docx",
        "catalogo/modelos/pearson_110.yaml",
        "catalogo/modelos/atn_jig_nnff_1ghz.yaml",
        "procedimientos/sonda_pearson_110.yaml",
    }
    assert any("era I/V: el certificado da ahora V/I" in line for line in done)
    backup = library_copy / "copia_antes_de_0.22"
    assert all((backup / name).is_file() for name in changed)
    migrated = _yaml(model_path)["campos"]
    assert migrated["relacion_v_i_formula"] == PEARSON_FORMULA and not {"relacion_v_i_nominal", "frecuencia_corte_inferior", "tiempo_subida_ns"} & set(migrated)
    assert "norma" not in _yaml(jig_path)["campos"] and "factor" not in _yaml(template_path)["criterios_sonda"]
    library = Library.load(library_copy)
    assert not [issue for issue in library.load_issues if issue.code in ("categoria.anterior", "plantilla.criterios")]
    spec = ProbeSpecification.from_fields({key: library.field(library.unit("LE9601.001"), key) for key in PEARSON_110})
    assert spec.is_formula and spec.v_i(np.array([20e6]))[0] == pytest.approx(0.1 / np.sqrt(2), rel=1e-6)
    assert migrate_current_probes(library_copy) == []



def test_the_gui_of_the_probes(qapp, probes):
    # the setup: the JIG standing, with the probe around its conductor; the load of the kit under its port B (0.22)
    plan = prepare_run(probes, probes.procedures["sonda_pearson_110"], TODAY)
    model = build_diagram_model(plan.template, plan.setup, probes, plan.analysis, "medida", plan.measurements[0].expanded)
    jig, probe = model.nodes["jig"], model.nodes["dut"]
    assert jig.fixture is not None and jig.fixture.probe == "dut" and (jig.width, jig.height) == (FIXTURE_W, FIXTURE_H) and probe.inside == "jig"
    x, y = model.positions["jig"]
    assert model.positions["dut"] == (x, y) and not [edge for edge in model.edges if edge.kind == "sonda"]
    assert model.positions["carga:B"] == (x + FIXTURE_CX - NODE_W / 2, y + FIXTURE_B + 26.0)
    # on the row of PR1 (its port A), to the right of the transition of the output of the probe, on the row of PR2
    assert y == model.positions["plano:PR1"][1] and model.positions["T-Salida-1"][1] == model.positions["plano:PR2"][1]
    assert model.positions["T-Salida-1"][0] < x
    alone = build_diagram_model(plan.template, plan.setup, probes, plan.analysis, "jig", plan.expanded)
    assert alone.nodes["jig"].fixture is not None and alone.nodes["jig"].fixture.probe is None and alone.nodes["dut"].inside is None
    assert connection_picture(plan.measurements[0].expanded, probes, "medida") is not None
    assert connection_picture(plan.expanded, probes, "jig", focus="jig") is not None
    # the group of probes: its reference JIG among the models of JIG of the catalogue
    group = GroupDialog(probes, probes.groups["sondas_jig_nnff_bnc"])
    editor = group.form.editors.get("jig_referencia") or group.identity_form.editors["jig_referencia"]
    assert editor.combo.itemData(1) == "atn_jig_nnff_1ghz" and editor.raw() == "atn_jig_nnff_1ghz"
    # the model of a probe (0.22): the card of its V/I (a formula of f, with its preview), its datasheet, no variant nor status
    dialog = ModelDialog(probes, probes.models["pearson_110"])
    card = dialog.probe_spec
    assert dialog.probe_card.isVisibleTo(dialog) and not dialog.specs_card.isVisibleTo(dialog) and not dialog.coupler_card.isVisibleTo(dialog)
    assert not dialog.identity_form.isRowVisible(dialog.variant) and not dialog.identity_form.isRowVisible(dialog.status)
    assert set(dialog.form.editors) == {"rango_frecuencia", "conector_salida", "corriente_pico_max_a", "diametro_exterior_mm", "temperatura_funcionamiento_c"}
    assert card.is_formula and card.formula.text() == PEARSON_FORMULA and card.formula.error() is None
    assert not card.formula.preview.pixmap().isNull() and card.formula.status.text() == "V/I: 1 Hz: 0.07071 V/A · 4,47 kHz: 0.1 V/A · 20 MHz: 0.07071 V/A"
    assert "1 Hz: -63.01 dB" in card.summary.text() and "20 MHz: -63.01 dB" in card.summary.text()
    built = dialog.build()
    assert built.values["relacion_v_i_formula"] == PEARSON_FORMULA and "relacion_v_i_nominal" not in built.values
    card.formula.set_text("0.1 \\cdot \\frac{f}{")
    assert card.formula.error() and card.formula.preview.pixmap().isNull()
    with pytest.raises(FieldError, match="la fórmula no es válida"):
        dialog.build()
    card.mode.setCurrentIndex(card.mode.findData("fijo"))
    card.value.setText("0,1")
    built = dialog.build()
    assert built.values["relacion_v_i_nominal"] == 0.1 and "relacion_v_i_formula" not in built.values
    assert "IL = 20·log10(0.1/(2·50)) = -60.00 dB" in card.summary.text()
    dialog.close()
    # the model of a JIG: its limits by bands in a table as that of the couplers; no field «norma», no variant nor status
    dialog = ModelDialog(probes, probes.models["atn_jig_nnff_1ghz"])
    table = dialog.coupler_table
    assert dialog.coupler_card.isVisibleTo(dialog) and table.profile is JIG and not dialog.import_button.isVisibleTo(dialog)
    assert not dialog.identity_form.isRowVisible(dialog.variant) and not dialog.identity_form.isRowVisible(dialog.status)
    assert "norma" not in dialog.form.editors and "vswr_max" not in dialog.form.editors and "ventana_max_sonda_mm" in dialog.form.editors
    assert [table.table.horizontalHeaderItem(i).text() for i in range(table.table.columnCount())][2:] == ["VSWR máx.\n(puertos A y B)", "IL máx. del thru\n(dB, opcional)"]
    assert [table.cell(row, "vswr_max") for row in range(3)] == ["2", "4", "6"]
    assert dialog.build().values["vswr_max"][:3] == [{"hasta": "100 MHz", "valor": 2.0}, {"hasta": "200 MHz", "valor": 4.0}, {"hasta": "300 MHz", "valor": 6.0}]
    dialog.close()
    # the JIG of a calibration (EUT): the limits of its model and its own ones
    eut = EutDialog(probes, probes.euts["LE9501.001"])
    assert eut.coupler_spec is not None and eut.coupler_spec.profile is JIG
    eut.close()
    # the test template: the criteria of the probe (tolerance and Rev; the factor is always V/I) and of a JIG
    procedures = ProcedureEditor(probes)
    procedures.load(probes.procedures["sonda_pearson_110"])
    procedures.refresh_check()
    assert procedures.is_probe() and procedures.probe_card.isVisibleTo(procedures) and procedures.probe_tolerance.value() == 2.5
    assert not procedures.probe_rev.isChecked() and "Relación V/I declarada" in procedures.probe_info.text()
    assert not hasattr(procedures, "probe_factor")
    procedures.probe_rev.setChecked(True)
    assert procedures.build().probe_criteria == {"sentido_rev": True, "tolerancia_db": 2.5}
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
