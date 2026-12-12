"""LISN in 0.24 (docs/25): the networks of CISPR 16-1-2, MIL-STD-461G and ECSS-E-ST-20-07C, the impedance curve in a CSV,
the calibration of each line with respect to ground (impedance, voltage division factor with its compensation,
isolation with its reference), the setups of one and two paths, the evaluation, the files, the import, the ambient
conditions, the certificate, the forms and the migration of a library of before 0.24."""

from __future__ import annotations

import shutil
from datetime import date, datetime

import numpy as np
import pytest
from conftest import E5061B_VALID_DAY, EXAMPLE_LIBRARY, tph_workbook
from docx import Document

from calelektra.catalog.library import Library, dump_yaml
from calelektra.catalog.migration import lisn_category_outdated, migrate_lisn
from calelektra.core.connectors import Connector, mating_issue
from calelektra.core.issues import Severity
from calelektra.lisn.bench import LisnBench, impedance_of
from calelektra.lisn.data import CurveDataError, curve_text, parse_impedance_curve
from calelektra.lisn.networks import NETWORKS, insertion_loss, network_for
from calelektra.lisn.settings import LisnMeasurement, LisnSettings, measurement_of
from calelektra.procedures.engine import AutoOperator, ProcedureRunner, prepare_run
from calelektra.procedures.importing import ImportRunner, assign_files
from calelektra.procedures.lisn import evaluate_lisn, lisn_results, lisn_results_from_record
from calelektra.procedures.lisn_spec import LisnSpecification, curve_from_calibration, lisn_calibrations, resolve_lisn_spec
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate

LISN_TEMPLATES = ("lisn_cispr16", "lisn_cispr16_trifasica", "lisn_cispr16_5uh", "lisn_mil461", "lisn_ecss")


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def run(library, template_id: str, seed: int = 1):
    operator = AutoOperator()
    result = ProcedureRunner(library, library.procedures[template_id], operator, today=E5061B_VALID_DAY, seed=seed).run()
    return result, operator


# ── the networks of the standards ─────────────────────────────────────────────────────────────────────────────
def test_the_networks_give_the_tables_of_the_standards():
    f = np.array([9e3, 150e3])
    z = NETWORKS["cispr_50uh_5ohm"].nominal(f)  # CISPR 16-1-2 table 1: 5,22 Ω / 26,55° at 9 kHz
    assert np.abs(z[0]) == pytest.approx(5.22, abs=0.01) and np.degrees(np.angle(z[0])) == pytest.approx(26.5, abs=0.1)
    z = NETWORKS["cispr_50uh"].nominal(np.array([150e3, 30e6]))  # table 2
    assert np.abs(z[0]) == pytest.approx(34.29, abs=0.01) and np.abs(z[1]) == pytest.approx(50.0, abs=0.01)
    assert np.abs(NETWORKS["cispr_5uh_1ohm"].nominal(np.array([150e3])))[0] == pytest.approx(4.70, abs=0.01)  # table 3
    combined = NETWORKS["cispr_50uh_5ohm_ab"]  # 4.3 below 150 kHz and 4.4 above
    assert combined.nominal(np.array([9e3]))[0] == pytest.approx(NETWORKS["cispr_50uh_5ohm"].nominal(np.array([9e3]))[0])
    assert combined.nominal(np.array([1e6]))[0] == pytest.approx(NETWORKS["cispr_50uh"].nominal(np.array([1e6]))[0])
    # table 4: from 0 dB at 9 kHz to 40 dB at 50 kHz (linear with lg f) and 40 dB up to 30 MHz
    assert combined.isolation_minimum(np.array([9e3, 50e3, 1e6])) == pytest.approx([0.0, 40.0, 40.0])
    # MIL-STD-461G figure 7: 5 Ω at 10 kHz (insertion loss −14,8 dB) and 27 Ω at 100 kHz; its division factor at 10 kHz
    mil = NETWORKS["mil_50uh"]
    z = mil.nominal(np.array([10e3, 100e3]))
    assert np.abs(z) == pytest.approx([5.0, 26.1], abs=0.1) and insertion_loss(z[:1])[0] == pytest.approx(-14.8, abs=0.1)
    assert mil.division(np.array([10e3]))[0] == pytest.approx(4.45, abs=0.05) and mil.tolerance_deg is None
    # ECSS-E-ST-20-07C: x µH and y Ω of the test plan, no receiver port and no tolerance
    ecss = network_for("ecss", 5.0, 0.2, 1.0)
    assert ecss.circuit.inductance == pytest.approx(5e-6) and ecss.circuit.source_capacitor == pytest.approx(1e-6)
    assert not ecss.receiver_port and ecss.tolerance_pct is None
    assert network_for("50Ω‖(50µH+5Ω)").id == "cispr_50uh_5ohm_ab"  # the names of before 0.24


def test_the_simulated_bench_measures_what_the_network_is():
    f = np.geomspace(9e3, 30e6, 31)
    network = NETWORKS["cispr_50uh"]
    bench = LisnBench(network.circuit, attenuator_db=10.0)
    s = bench.measurement("impedancia", f)
    assert s.shape == (31, 2, 2)
    inside = network.inside(f)  # 0,15 – 30 MHz: below, the decoupling of the source side of a real one
    assert np.allclose(np.abs(impedance_of(s[inside, 0, 0])), np.abs(network.circuit.impedance(f[inside])), rtol=0.03)
    compensation, division = bench.measurement("compensacion", f), bench.measurement("division", f)
    vdf = 20 * np.log10(np.abs(compensation[:, 1, 0] / division[:, 1, 0]))
    assert vdf == pytest.approx(np.full(31, 10.0), abs=0.05)  # the 10 dB attenuator
    calculated = 20 * np.log10(np.abs((1 + s[:, 0, 0]) / s[:, 1, 0]))
    assert calculated == pytest.approx(vdf, abs=0.05)  # the same with the calibration at the EUT terminal
    one = bench.measurement("impedancia", f, two_ports=False)
    assert one.shape == (31, 1, 1)


# ── the CSV of the impedance curve ────────────────────────────────────────────────────────────────────────────
def test_the_impedance_curve_of_a_csv():
    text = "# hoja de datos\nFreq(kHz);Z(ohm);Fase(deg);TolZ(%);TolFase(deg)\n9;5,2;26,5;20;\n150;34,3;46,7;15;11,5\n30000;50;0,5;;\n"
    curve = parse_impedance_curve(text)
    assert curve.frequencies == pytest.approx([9e3, 150e3, 30e6]) and curve.comments == ["hoja de datos"]
    assert curve.magnitude_at([9e3, 1e6, 40e6])[2] != curve.magnitude_at([9e3, 1e6, 40e6])[2]  # NaN outside
    assert curve.tolerance_pct_at([9e3])[0] == 20 and np.isnan(curve.tolerance_deg_at([9e3])[0])
    middle = curve.magnitude_at([np.sqrt(150e3 * 30e6)])[0]  # linear in lg f
    assert middle == pytest.approx((34.3 + 50) / 2)
    again = parse_impedance_curve(curve_text(curve.frequencies, curve.magnitude, curve.phase_deg, curve.tolerance_pct, curve.tolerance_deg))
    assert np.allclose(again.magnitude, curve.magnitude) and np.allclose(again.tolerance_pct, curve.tolerance_pct, equal_nan=True)
    for wrong in ("", "Freq(Hz)\tZ(ohm)\n1e6\tx\n", "1e6\t5\n1e6\t6\n", "-1\t5\n"):
        with pytest.raises(CurveDataError):
            parse_impedance_curve(wrong)


# ── the measurements of each line ─────────────────────────────────────────────────────────────────────────────
def test_the_measurements_of_each_line():
    settings = LisnSettings.model_validate({"red": ["abierta", "cortocircuito"], "aislamiento": {"medir": True}})
    assert settings.mains == "ambas" and settings.isolation.mode == "si"
    plan = settings.measurements(["L1", "N"], receiver=True, isolation=True)
    assert [m.name for m in plan] == [
        "Referencia aislamiento", "L1 Z", "L1 Z cc", "L1 compensación", "L1 división", "L1 aislamiento",
        "N Z", "N Z cc", "N compensación", "N división", "N aislamiento",
    ]  # fmt: skip
    assert [m.suffix for m in plan[:6]] == ["aisl_ref", "L1_Z", "L1_Zcc", "L1_comp", "L1_div", "L1_aisl"]
    assert all(measurement_of(m.name) == m and measurement_of(m.suffix) == m for m in plan)
    assert [m.name for m in settings.measurements(["L1"], receiver=False, isolation=False)] == ["L1 Z", "L1 Z cc"]  # one path
    calculated = LisnSettings.model_validate({"division": {"metodo": "calculado"}})
    assert [m.name for m in calculated.measurements(["L1"], True, False)] == ["L1 Z"]  # from the impedance measurement
    assert LisnSettings.model_validate({"aislamiento": {"medir": "no"}}).isolation_measured(True) is False
    assert LisnSettings().chosen_lines(["L1", "L2", "L3", "N"]) == (["L1", "L2", "L3", "N"], [])
    assert LisnSettings(lineas=["N", "L2"]).chosen_lines(["L1", "N"]) == (["N"], ["L2"])
    assert LisnMeasurement.from_record(plan[2].to_record()) == plan[2]


def test_the_evaluation_of_each_line_with_its_tolerances():
    f = np.geomspace(9e3, 30e6, 41)
    spec = LisnSpecification(network=NETWORKS["cispr_50uh_5ohm_ab"], standard="cispr_16_1_2", tolerance_pct=20.0, tolerance_deg=11.5, attenuator_db=10.0)
    settings = LisnSettings()
    measurements = settings.measurements(["L1"], True, True)
    bench = LisnBench(spec.network.circuit, attenuator_db=10.0)
    data = {m.name: bench.measurement(m.kind, f, m.mains) for m in measurements}
    results = lisn_results(f, data, measurements, spec, "compensacion")
    entries = {entry["clave"]: entry for entry in evaluate_lisn(results)}
    assert {key: entry["resultado"] for key, entry in entries.items()} == {"impedancia": "PASA", "fase": "PASA", "aislamiento": "PASA"}
    assert results.lines["L1"].division == pytest.approx(np.full(41, 10.0), abs=0.05)
    # a line 30 % above its nominal fails; the 150 Ω V-AMN: (150 ± 20) Ω and |φ| ≤ 20°
    data["L1 Z"] = data["L1 Z"].copy()
    z = impedance_of(data["L1 Z"][:, 0, 0]) * 1.3
    data["L1 Z"][:, 0, 0] = (z - 50) / (z + 50)
    failed = {e["clave"]: e["resultado"] for e in evaluate_lisn(lisn_results(f, data, measurements, spec, "compensacion"))}
    assert failed["impedancia"] == "FALLA"
    resistive = LisnSpecification(network=NETWORKS["cispr_150ohm"], tolerance_pct=None)
    low, high = resistive.magnitude_limits(np.array([1e6]))
    assert (low[0], high[0]) == (130.0, 170.0) and resistive.phase_limits(np.array([1e6]))[1][0] == 20.0
    # additional tolerances of the template on top of those of the standard
    wider = LisnSpecification(network=NETWORKS["cispr_50uh"], tolerance_pct=20.0, tolerance_deg=11.5, additional_pct=5.0, additional_deg=2.0)
    low, high = wider.magnitude_limits(np.array([30e6]))
    nominal = wider.nominal_phase(np.array([30e6]))[0]
    assert low[0] == pytest.approx(50 * 0.75, rel=1e-3) and wider.phase_limits(np.array([30e6]))[1][0] - nominal == pytest.approx(13.5)
    assert "tolerancias adicionales" in wider.tolerance_text()


# ── the tests of the example ──────────────────────────────────────────────────────────────────────────────────
def test_the_lisn_templates_of_the_example(library):
    assert library.load_issues == []
    assert {group.id for group in library.groups.values() if group.category == "lisn"} == {"lisn_cispr_16_1_2", "lisn_mil_std_461", "lisn_ecss_e_st_20_07"}
    verdicts = {}
    for template_id in LISN_TEMPLATES:
        result, _ = run(library, template_id)
        verdicts[template_id] = (result.record.status, result.record.verdict, len(result.record.measurements))
    assert verdicts == {
        "lisn_cispr16": ("completado", "PASA", 11),  # Schuko: 2 lines, mains open and short, compensation, isolation + its reference
        "lisn_cispr16_trifasica": ("completado", "PASA", 17),  # CEE three-phase: 4 lines
        "lisn_cispr16_5uh": ("completado", "PASA", 5),  # raqueta: the division factor calculated, no T
        "lisn_mil461": ("completado", "PASA", 3),  # one line: impedance, compensation and division; no isolation
        "lisn_ecss": ("completado", "PASA", 2),  # no receiver port: the impedance of each line, one path
    }


def test_a_cispr_lisn_line_by_line(library):
    result, operator = run(library, "lisn_cispr16")
    record = result.record
    assert record.calibration["metodo"] == "UOSM" and record.calibration["planos"] == {"PR1": "Schuko (CEE 7/3 – 7/4) macho", "PR2": "N 50 Ω macho"}
    assert record.lisn["lineas"] == ["L1", "N"] and record.lisn["aislamiento"] and record.lisn["metodo_division"] == "compensacion"
    assert record.lisn["accesorios"] == {"adaptador_t": "ADP-T-LISN-01", "carga_50": "LOAD-N-01"}
    assert record.lisn["especificacion"]["red"] == "cispr_50uh_5ohm_ab" and record.lisn["especificacion"]["atenuador_interno_db"] == 10
    measured = [r for r in operator.requests if r.step == "medida"]
    assert measured[0].title == "Referencia V1 del aislamiento (1/11)" and measured[0].image == "lisn"
    assert "Cortocircuite el borne de red de L1" in measured[2].message
    assert "inserte la T «ADP-T-LISN-01» en la entrada del adaptador de medida «ADP-LISN-SCH-01»" in measured[3].message
    assert "pase la carga de 50 Ω «LOAD-N-01» del puerto receptor a la rama libre de la T" in measured[4].message
    files = record.files
    assert any(name.endswith("_L1_Zcc.s2p") for name in files) and any(name.endswith("_aisl_ref.s2p") for name in files)
    for suffix in ("_impedancia.csv", "_division.csv", "_aislamiento.csv", "_elektra.csv"):
        assert any(name.endswith(suffix) for name in files), suffix
    summary = record.results["lisn"]["lineas"]["L1"]
    assert set(summary["impedancia"]) == {"abierta", "cortocircuito"} and summary["division_db"]["min"] == pytest.approx(10.0, abs=0.05)
    assert summary["aislamiento_db"]["margen_min_db"] > 0
    # the impedance of each measurement of the impedance has its uncertainty from that of S11 (as vna_1_puerto)
    assert {entry["medida"] for entry in record.uncertainty["medidas"] if "impedancia" in entry} == {"L1 Z", "L1 Z cc", "N Z", "N Z cc"}
    again = lisn_results_from_record(library, record)  # the results from the files of the test
    assert np.allclose(again.lines["N"].division, result.lisn.lines["N"].division)


def test_the_setups_of_the_lisn(library):
    # a CEE three-phase LISN does not fit the Schuko setup: its outlet is another one
    plan = prepare_run(library, library.procedures["lisn_cispr16_trifasica"], E5061B_VALID_DAY, setup="lisn_schuko_2p_VNA-BF")
    assert any(i.code == "conexion.conectores" and "tomas incompatibles" in i.message for i in plan.issues)
    assert mating_issue(Connector("schuko", "macho"), Connector("schuko", "hembra")) is None
    assert mating_issue(Connector("schuko", "macho"), Connector("schuko", "macho"))[0] is Severity.ERROR
    assert mating_issue(Connector("terminales", "sin_genero"), Connector("schuko", "hembra"))[0] is Severity.INFO
    # a CISPR LISN in a setup of one path: its impedance only, with a warning
    plan = prepare_run(library, library.procedures["lisn_cispr16"], E5061B_VALID_DAY, setup="lisn_impedancia_VNA-BF")
    assert plan.ok and [m.name for m in plan.measurements] == ["L1 Z", "L1 Z cc", "N Z", "N Z cc"]
    assert any(i.code == "ensayo.lisn" and "un solo camino" in i.message for i in plan.issues)
    # an ECSS LISN in a setup of two paths: no receiver port, its impedance only
    plan = prepare_run(library, library.procedures["lisn_ecss"], E5061B_VALID_DAY, setup="lisn_bornes_2p_VNA-BF")
    assert [m.name for m in plan.measurements] == ["L1 Z", "N Z"] and any("no tiene puerto receptor" in i.message for i in plan.issues)
    # an EUT that is not a LISN
    plan = prepare_run(library, library.procedures["lisn_cispr16"], E5061B_VALID_DAY, eut="LE9801.001")
    assert not plan.ok and any(i.code == "ensayo.eut" and "no es una LISN" in i.message for i in plan.issues)


def test_the_curve_of_an_eut_and_its_calibration(library):
    eut = library.unit("LE9201.001")
    spec = resolve_lisn_spec(library, eut, LisnSettings())
    assert spec.origin == "norma" and spec.tolerance_source == "de CISPR 16-1-2" and spec.attenuator_db == 10
    result, _ = run(library, "lisn_cispr16")
    [(record, path)] = lisn_calibrations(library, "LE9201.001")
    f, z, phase, tz, tp = curve_from_calibration(path, 10.0)
    assert len(f) == 201 and np.all(tz == 10.0) and np.all(np.isnan(tp))
    assert np.allclose(z, np.mean([np.abs(result.lisn.lines[line].impedance["abierta"]) for line in ("L1", "N")], axis=0), rtol=1e-3)
    # its own curve manda: the EUT with the curve of its calibration ± 10 %
    target = library.root / "servicios" / "LE9201.001" / "especificacion_impedancia.csv"
    target.write_text(curve_text(f, z, phase, tz, tp), encoding="utf-8")
    eut.values["especificacion_impedancia"] = "servicios/LE9201.001/especificacion_impedancia.csv"
    eut.values["referencia_especificacion_impedancia"] = "Calibración inicial"
    spec = resolve_lisn_spec(library, eut, LisnSettings())
    assert spec.origin == "eut" and spec.curve is not None and spec.tolerance_pct_at(np.array([1e6]))[0] == 10.0
    assert "curva propia del EUT" in spec.nominal_text() and "Calibración inicial" in spec.nominal_text()


def test_the_import_of_the_measurements_of_a_lisn(library, tmp_path):
    measured, _ = run(library, "lisn_cispr16")
    files = {m["nombre"]: measured.record.folder / m["fichero"] for m in measured.record.measurements}
    procedure = library.procedures["lisn_cispr16"]
    plan = prepare_run(library, procedure, E5061B_VALID_DAY)
    assigned = assign_files(plan.measurements, list(files.values())[::-1])  # by the names of the files
    assert assigned == files
    record = ImportRunner(library, procedure, assigned, datetime(2026, 7, 15, 10, 0), folder=tmp_path).run().record
    assert record.status == "completado" and record.imported and record.results == measured.record.results
    assert [(e["nombre"], e["resultado"]) for e in record.spec_results] == [(e["nombre"], e["resultado"]) for e in measured.record.spec_results]
    missing = {name: path for name, path in assigned.items() if name != "N división"}
    failed = ImportRunner(library, procedure, missing, datetime(2026, 7, 15, 10, 0), folder=tmp_path).run().record
    assert failed.status == "error" and "Falta el fichero de la medida" in failed.message


def test_the_ambient_conditions_recalculate_the_lisn(library, tmp_path):
    result, _ = run(library, "lisn_mil461")
    record = result.record
    before = record.results["lisn"]
    message = load_ambient_conditions(library, record, tph_workbook(tmp_path / "tph.xlsx", record.started, record.finished))
    assert record.uncertainty["estado"] == "completa" and "Resultados de la LISN recalculados" in message
    assert record.results["lisn"]["lineas"]["L1"]["division_db"] == before["lineas"]["L1"]["division_db"]  # the values do not change
    assert [e["clave"] for e in record.spec_results] == ["impedancia", "division"]  # MIL: no phase; the division ± 1 dB


def test_the_certificate_of_a_lisn(library, tmp_path):
    result, _ = run(library, "lisn_cispr16_trifasica")
    record = result.record
    path, certificate = generate_certificate(library, record, tmp_path / "LE9202.001_2026_07.docx")
    context = certificate.context
    assert [t["titulo"] for t in context["tablas_impedancia"]] == [f"Impedancia de la línea {line}" for line in ("L1", "L2", "L3", "N")]
    assert [t["numero"] for t in context["tablas_impedancia"] + context["tablas_division"]] == [str(n) for n in range(4, 12)]
    assert context["tablas_division"][0]["titulo"] == "Factor de división de tensión y aislamiento de la línea L1"
    assert len(context["tablas_impedancia"][0]["filas"]) == 21 and context["resultado_final"] == "PASA"
    assert "CISPR 16-1-2" in context["norma"] and "factor de división de tensión y aislamiento" in context["magnitudes_lisn"]
    assert [c["nombre"] for c in context["criterios"]] == ["Impedancia nominal", "Tolerancia", "Aislamiento"]
    text = "\n".join(p.text for p in Document(str(path)).paragraphs)
    assert "Tabla 4. Impedancia de la línea L1." in text and "Tabla 11. Factor de división de tensión y aislamiento de la línea N." in text
    assert "{{" not in text and "{%" not in text
    assert sorted(p.name for p in (tmp_path / "LE9202.001_2026_07_figuras").glob("*.png")) == [
        "figura_1_impedancia.png", "figura_2_fase.png", "figura_3_factor_division.png", "figura_4_aislamiento.png",
    ]  # fmt: skip
    # an ECSS LISN: only its impedance, against the curve of its model and the tolerance of the test plan
    ecss = generate_certificate(library, run(library, "lisn_ecss")[0].record, tmp_path / "LE9205.001.docx")[1].context
    assert ecss["tablas_division"] == [] and "curva declarada por el fabricante" in ecss["criterios"][0]["lineas"][0]
    assert "de la plantilla de ensayo" in ecss["criterios"][1]["lineas"][0]


# ── forms ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_forms_of_the_lisn(qapp, library, tmp_path):
    from calelektra.gui.equipment_dialogs import ModelDialog
    from calelektra.gui.impedance_curve import ImpedanceCurveEditor
    from calelektra.gui.plots import LisnPlots
    from calelektra.gui.procedures_view import ProcedureEditor
    from calelektra.gui.services_view import EutDialog

    dialog = ModelDialog(library, library.models["lisn_ecss_2uh"])
    assert dialog.curve_card.isVisibleTo(dialog) and dialog.curve_editor.reference() == "Hoja de datos del fabricante (curva típica)"
    assert len(dialog.curve_editor.values()[0]) == 13 and "especificacion_impedancia" not in dialog.form.editors
    assert "ECSS-E-ST-20-07C" in dialog.inherited_text.text() and "ecss_e_st_20_07" not in dialog.inherited_text.text()  # the labels
    assert not dialog.identity_form.isRowVisible(dialog.variant)  # a LISN model: without variant nor state
    model = dialog.build()
    assert model.values["especificacion_impedancia"] == "catalogo/impedancias_lisn/lisn_ecss_2uh.csv"
    editor = ImpedanceCurveEditor()
    assert editor.paste_text("Freq(Hz)\tZ(ohm)\tFase(deg)\n150000\t34,3\t46,7\n30000000\t50\t0,5\n") == 2
    editor.set_common_tolerance(20.0, 11.5)
    saved = editor.save_csv(tmp_path / "curva.csv")
    assert parse_impedance_curve(saved.read_text(encoding="utf-8")).tolerance_deg == pytest.approx([11.5, 11.5])
    eut = EutDialog(library, library.euts["LE9201.001"])
    assert eut.curve_card.isVisibleTo(eut) and "red nominal de su norma" in eut.curve_inherited.text()
    run(library, "lisn_cispr16")
    record, path = lisn_calibrations(library, "LE9201.001")[0]
    eut.use_lisn_calibration(record, path, 15.0)
    built = eut.build()
    assert built.values["especificacion_impedancia"] == "servicios/LE9201.001/especificacion_impedancia.csv"
    template = ProcedureEditor(library)
    template.load(library.procedures["lisn_mil461"])
    assert template.lisn_card.isVisibleTo(template) and template.lisn_card.division_tolerance.value() == 1.0
    assert "MIL-STD-461G" in template.lisn_card.info.text()
    assert template.build().lisn == library.procedures["lisn_mil461"].lisn  # saving from the editor keeps it
    plots = LisnPlots()
    result, _ = run(library, "lisn_cispr16")
    plots.set_lisn(result.lisn)
    assert plots.magnitude.labels() == ["L1", "L1 (red en cc)", "N", "N (red en cc)"] and plots.isolation.labels() == ["L1", "N"]
    for widget in (dialog, editor, eut, template, plots):
        widget.close()
        widget.deleteLater()


# ── a library of before 0.24 ──────────────────────────────────────────────────────────────────────────────────
def test_the_migration_of_a_library_of_before_0_24(tmp_path):
    root = tmp_path / "anterior"
    shutil.copytree(EXAMPLE_LIBRARY, root, ignore=shutil.ignore_patterns("ensayos"))
    category = root / "catalogo" / "categorias" / "lisn.yaml"
    old = {
        "formato": "calelektra/categoria@0.3",
        "id": "lisn",
        "nombre": "LISN / red artificial (AMN)",
        "clase": "pasivo",
        "rf": True,
        "puertos": [{"nombre": "EUT", "conector": "conector_eut"}, {"nombre": "RX", "conector": "conector_rx"}, {"nombre": "RED"}],
        "campos": {
            "rango_frecuencia": {"etiqueta": "Rango de frecuencia", "tipo": "rango_frecuencia", "nivel": "modelo", "obligatorio": True},
            "lineas": {"etiqueta": "Líneas", "tipo": "multiopcion", "opciones": ["L1", "L2", "L3", "N"], "nivel": "modelo"},
            "red_nominal": {"etiqueta": "Red nominal", "tipo": "opcion", "opciones": ["50Ω‖(50µH+5Ω)", "50Ω‖50µH", "50Ω‖5µH+1Ω"], "nivel": "modelo"},
            "conector_rx": {"etiqueta": "Conector RX", "tipo": "conector", "nivel": "modelo"},
            "conector_eut": {"etiqueta": "Terminal EUT", "tipo": "conector", "nivel": "modelo", "por_defecto": {"familia": "terminales"}},
        },
    }
    dump_yaml(old, category)
    for path in (root / "catalogo" / "grupos").glob("lisn_*.yaml"):
        path.unlink()
    dump_yaml(
        {"formato": "calelektra/grupo@0.3", "id": "lisn_cispr16_50uh", "nombre": "LISN 50 µH", "categoria": "lisn", "criterio": "norma",
         "campos": {"rango_frecuencia": ["9 kHz", "30 MHz"], "red_nominal": "50Ω‖(50µH+5Ω)"}},
        root / "catalogo" / "grupos" / "lisn_cispr16_50uh.yaml",
    )  # fmt: skip
    for path in (root / "catalogo" / "modelos").glob("lisn_*.yaml"):
        path.unlink()
    dump_yaml(
        {"formato": "calelektra/modelo@0.3", "id": "lisn_vieja", "categoria": "lisn", "grupo": "lisn_cispr16_50uh", "fabricante": "Genérico",
         "modelo": "LISN de antes", "campos": {"lineas": ["L1", "N"], "conector_rx": {"familia": "N", "genero": "hembra"}}},
        root / "catalogo" / "modelos" / "lisn_vieja.yaml",
    )  # fmt: skip
    for reference in ("LE9201.001", "LE9202.001", "LE9203.001", "LE9204.001", "LE9205.001"):
        shutil.rmtree(root / "servicios" / reference)
    (root / "servicios" / "LE9201.001").mkdir()
    dump_yaml({"formato": "calelektra/eut@0.3", "referencia": "LE9201.001", "denominacion": "LISN", "grupo": "lisn_cispr16_50uh", "modelo_catalogo": "lisn_vieja"},
              root / "servicios" / "LE9201.001" / "eut.yaml")  # fmt: skip
    for path in (root / "procedimientos").glob("lisn_*.yaml"):
        path.unlink()
    dump_yaml(
        {"formato": "calelektra/procedimiento@0.3", "id": "lisn_vieja", "nombre": "Impedancia LISN", "algoritmo": "vna_1_puerto",
         "grupo": "lisn_cispr16_50uh", "hardware_setup": "lisn_impedancia_VNA-BF", "eut": "LE9201.001", "puertos_eut": ["EUT"]},
        root / "procedimientos" / "lisn_vieja.yaml",
    )  # fmt: skip
    for name in ("lisn_2p.yaml",):
        (root / "hardware_setups" / "plantillas" / name).unlink()
    for path in (root / "hardware_setups" / "configurados").glob("lisn_*2p*.yaml"):
        path.unlink()
    (root / "hardware_setups" / "configurados" / "lisn_bornes_1p_VNA-BF.yaml").unlink()
    (root / "informes" / "certificado_lisn.docx").unlink()
    library = Library.load(root)
    assert any(i.code == "categoria.anterior" and "migrar_lisn.py" in i.message for i in library.load_issues)
    assert lisn_category_outdated(library.categories["lisn"])
    done = migrate_lisn(root, EXAMPLE_LIBRARY)
    assert any("lisn_vieja.yaml: en el grupo «lisn_cispr_16_1_2» (red «50Ω‖(50µH+5Ω)» → «cispr_50uh_5ohm_ab»)" in line for line in done)
    assert migrate_lisn(root, EXAMPLE_LIBRARY) == []  # nothing twice
    library = Library.load(root)
    assert not [i for i in library.load_issues if "lisn" in i.message.lower()]
    model = library.models["lisn_vieja"]
    assert model.group_id == "lisn_cispr_16_1_2" and model.values["red_nominal"] == "cispr_50uh_5ohm_ab"
    assert model.values["rango_frecuencia"] == ["9 kHz", "30 MHz"]  # from its old group
    assert library.procedures["lisn_vieja"].algorithm == "vna_lisn" and library.procedures["lisn_vieja"].group_id == "lisn_cispr_16_1_2"
    assert (root / "copia_antes_de_0.24" / "catalogo" / "grupos" / "lisn_cispr16_50uh.yaml").is_file()
    assert (root / "informes" / "certificado_lisn.docx").is_file() and "lisn_2p" in library.templates
    renew = library.equipment["VNA-BF-01"]
    renew.calibration.due = date(2027, 7, 30)
    result = ProcedureRunner(library, library.procedures["lisn_vieja"], AutoOperator(), today=E5061B_VALID_DAY, seed=1).run()
    assert result.record.status == "completado" and [m["nombre"] for m in result.record.measurements] == ["L1 Z", "N Z"]
