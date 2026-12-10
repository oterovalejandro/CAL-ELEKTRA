"""Calibration of antennas in the program (0.23): catalog, templates, the test on the simulated bench, import,
ambient conditions, certificate and the forms (docs/24)."""

from __future__ import annotations

import numpy as np
import pytest
from conftest import E5061B_VALID_DAY, TODAY, renew_calibration, tph_workbook
from docx import Document
from PySide6.QtWidgets import QApplication

from calelektra.antennas import factor as F
from calelektra.antennas.data import read_antenna_factor
from calelektra.antennas.settings import AntennaSettings
from calelektra.core.issues import Severity
from calelektra.gui.antenna_settings import AntennaSettingsCard
from calelektra.gui.coupler_spec import ANTENNA, profile_of
from calelektra.gui.equipment_dialogs import ModelDialog
from calelektra.gui.procedures_view import ProcedureEditor
from calelektra.gui.report_tables import ReportTablesView
from calelektra.gui.test_window import TestWindow
from calelektra.procedures.antenna import antenna_results_from_record, lpda_geometry, true_factor
from calelektra.procedures.antenna_report import antenna_tables
from calelektra.procedures.engine import AutoOperator, ProcedureRunner, prepare_run
from calelektra.procedures.importing import ImportRunner, assign_files
from calelektra.procedures.model import ProcedureTemplate
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate

TEMPLATES = {
    "antena_lpda_tam_cispr": ["2→1", "3→1", "3→2"],
    "antena_biconica_sam_cispr": ["STA", "AUC"],
    "antena_bocina_tam_cispr": ["2→1", "3→1", "3→2"],
    "antena_bocina_identicas_arp958": ["Gemela→AUC"],
    "antena_monopolo_ecsm": ["Directa", "Antena"],
    "antena_cuadro_celda_tem": ["Celda", "Cuadro"],
    "antena_cuadro_arp958": ["Cuadros"],
}
LOW_FREQUENCY = ("antena_monopolo_ecsm", "antena_cuadro_celda_tem", "antena_cuadro_arp958")  # the E5061B


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def run(library, template: str, operator=None):
    if template in LOW_FREQUENCY:
        renew_calibration(library, "VNA-BF-01")
    return ProcedureRunner(library, library.procedures[template], operator or AutoOperator(), today=TODAY, seed=1).run()


def test_the_category_models_and_the_standard_antenna(library):
    category = library.categories["antena"]
    for key in ("ancho_haz_e_deg", "ancho_haz_h_deg", "centro_fase_m", "lpda_l_min_m", "longitud_varilla_m", "diametro_cuadro_m", "factor_antena"):
        assert key in category.fields
    assert {"monopolo", "cuadro", "dipolo", "espiral_logaritmica"} <= set(category.fields["tipo"].options)
    geometry = lpda_geometry(library, library.unit("LPDA-01"))
    assert geometry is not None and geometry.reference_distance == pytest.approx(0.30)
    assert library.field(library.unit("HORN-01"), "centro_fase_m").at(np.array([1.5e9, 10e9])) == pytest.approx([0.15, 0.06])
    assert library.field(library.unit("BIC-02"), "factor_antena") == "catalogo/factores_antena/BIC-02.afcal"
    assert library.field(library.unit("LPDA-01"), "especificacion_factor_antena") == "catalogo/factores_antena/antena_log_periodica.afcal"
    assert profile_of("antena") is ANTENNA


def test_every_template_is_ready(library):
    renew_calibration(library, "VNA-BF-01")
    for template, names in TEMPLATES.items():
        plan = prepare_run(library, library.procedures[template], TODAY)
        assert plan.ok, (template, [i.message for i in plan.issues if i.severity is Severity.ERROR])
        assert [m.name for m in plan.measurements] == names
        assert plan.method == "UOSM"  # the usual calibration of the planes: N male on both, unknown through


def test_wrong_settings_are_errors(library):
    procedure = library.procedures["antena_lpda_tam_cispr"]
    wrong = procedure.model_copy(update={"antenna": procedure.antenna.model_copy(update={"method": "ecsm"})})
    plan = prepare_run(library, wrong, TODAY)
    assert any("no calibra antenas" in issue.message for issue in plan.issues if issue.severity is Severity.ERROR)
    arp = procedure.antenna.model_copy(update={"standard": "arp958", "method": "sam"})
    plan = prepare_run(library, procedure.model_copy(update={"antenna": arp}), TODAY)
    assert any("no es un método de SAE ARP958" in issue.message for issue in plan.issues)
    sam = library.procedures["antena_biconica_sam_cispr"]
    sta = library.equipment["BIC-02"]
    sta.values.pop("factor_antena")
    library.save_equipment(sta)
    plan = prepare_run(library, sam, TODAY)
    assert any("no tiene fichero de su factor de antena" in issue.message for issue in plan.issues if issue.severity is Severity.ERROR)
    # «no» without quotes in YAML is a boolean: read as «omitir»
    assert AntennaSettings.model_validate({"campo_cercano": False, "centro_fase": "no"}).phase_centre == "omitir"


@pytest.mark.parametrize("template", ["antena_lpda_tam_cispr", "antena_biconica_sam_cispr", "antena_bocina_tam_cispr"])
def test_the_radiated_methods_recover_the_factor_of_the_simulated_bench(library, template):
    result = run(library, template)
    record = result.record
    assert record.status == "completado" and record.verdict == "PASA"  # against the .afcal of its model (0.23.1)
    assert [entry["clave"] for entry in record.spec_results] == ["factor_antena"]
    assert record.antenna["especificacion"]["fichero"].startswith("especificaciones/") and record.antenna["especificacion"]["fichero"].endswith(".afcal")
    antenna = result.antenna
    true = true_factor(library, library.unit(record.dut_id), antenna.frequencies)
    assert np.max(np.abs(antenna.auc - true)) < 0.1  # the bench adds a ripple of the site of 0,05 dB
    assert np.all(np.isfinite(antenna.expanded)) and 0.3 < np.max(antenna.expanded) < 1.0
    assert antenna.gain is not None and antenna.vswr is not None
    if template.endswith("tam_cispr"):  # the factors of the antennas 2 and 3 come out too
        assert set(antenna.factors) == {"AUC", "2", "3"}
        assert np.max(np.abs(antenna.factors["2"] - true_factor(library, library.unit(record.antenna["antenas"]["antena_tx"]), antenna.frequencies))) < 0.1
    files = set(record.files)
    assert any(name.endswith("_factor_antena.csv") for name in files) and any(name.endswith("_presupuesto.csv") for name in files)
    afcal = next(name for name in files if name.endswith("_factor_antena.afcal"))
    data = read_antenna_factor(record.folder / afcal)  # Freq(Hz), AF(dB), Unc(dB) = U with k = 2
    assert (record.folder / afcal).read_text(encoding="utf-8").splitlines()[0] == "Freq(Hz)\tAF(dB)\tUnc(dB)"
    assert np.allclose(data.frequencies, antenna.frequencies) and np.allclose(data.factor_db, antenna.auc, atol=6e-4)
    assert np.allclose(data.expanded_db, 2 * antenna.budget.combined_db, atol=6e-4)
    assert len([m for m in record.measurements if m["fichero"].endswith(".s2p")]) == len(TEMPLATES[template])
    assert record.antenna["resultados"]["metodo"] == record.antenna["ajustes"]["metodo"]


def test_two_identical_horns_give_the_factor_of_1_m(library):
    """ARP958: the factor of 1 m refers to the aperture; the phase centre of a horn is behind it, so at 1 GHz the factor of
    1 m is about 1 dB above that of free space (ARP958 D.1 says so of the DRH)."""
    result = run(library, "antena_bocina_identicas_arp958")
    antenna = result.antenna
    true = true_factor(library, library.unit(result.record.dut_id), antenna.frequencies)
    assert 0.7 < float(antenna.auc[0] - true[0]) < 1.4
    assert abs(float(antenna.auc[-1] - true[-1])) < 0.6


@pytest.mark.parametrize("template", LOW_FREQUENCY)
def test_monopoles_and_loops(library, template):
    result = run(library, template)
    antenna = result.antenna
    assert result.record.status == "completado"
    if template == "antena_monopolo_ecsm":
        assert antenna.unit == "dB(1/m)" and np.all(np.abs(antenna.auc - 9.5) < 0.6)  # an active monopole of the bench
        assert result.record.antenna["capacidad_pf"] == pytest.approx(12.0)
    else:
        assert antenna.unit == "dB(S/m)" and np.all(np.abs(antenna.auc + 40.0) < 0.6)  # an active loop of the bench
    assert antenna.gain is None and np.all(np.isfinite(antenna.expanded))


def test_the_operator_places_each_pair(library):
    operator = AutoOperator()
    run(library, "antena_lpda_tam_cispr", operator)
    requests = [prompt for prompt in operator.requests if prompt.step == "medida"]
    assert [prompt.measurement for prompt in requests] == ["2→1", "3→1", "3→2"]
    assert "LPDA-01" in requests[0].message and "2,5 m" in requests[0].message and "PR1" in requests[0].message
    assert "LPDA-02" in requests[2].message and "LPDA-01" in requests[2].message


def test_import_and_ambient_conditions(library):
    result = run(library, "antena_lpda_tam_cispr")
    record = result.record
    files = [record.folder / m["fichero"] for m in record.measurements]
    plan = prepare_run(library, library.procedures["antena_lpda_tam_cispr"], TODAY)
    assigned = assign_files(plan.measurements, files)
    assert set(assigned) == {"2→1", "3→1", "3→2"}
    imported = ImportRunner(library, library.procedures["antena_lpda_tam_cispr"], assigned, today=TODAY).run()
    assert imported.record.status == "completado"
    assert np.allclose(imported.antenna.auc, result.antenna.auc)
    again = antenna_results_from_record(library, record)
    assert np.allclose(again.auc, result.antenna.auc) and np.allclose(again.expanded, result.antenna.expanded)
    message = load_ambient_conditions(library, record, tph_workbook(record.folder / "tph.xlsx", record.started, record.finished, 27.0))
    assert "del factor de antena hasta" in message
    stored = library.load_test(record.folder)
    assert stored.antenna["resultados"]["U"]["max"] > 0


def test_the_standard_antenna_certificate_is_kept_with_the_test(library):
    result = run(library, "antena_biconica_sam_cispr")
    record = result.record
    assert record.antenna["patron"]["fichero"] == "patron/BIC-02.afcal"
    (library.root / "catalogo" / "factores_antena" / "BIC-02.afcal").write_text("Freq(Hz)\tAF(dB)\tUnc(dB)\n10000000\t0\t1\n", encoding="utf-8")
    again = antenna_results_from_record(library, record)  # the copy of the test, not the file changed later
    assert np.allclose(again.auc, result.antenna.auc)


def test_the_certificate(library):
    result = run(library, "antena_lpda_tam_cispr")
    record = result.record
    load_ambient_conditions(library, record, tph_workbook(record.folder / "tph.xlsx", record.started, record.finished))
    path, certificate = generate_certificate(library, record)
    text = "\n".join(paragraph.text for paragraph in Document(str(path)).paragraphs)
    assert "Método de calibración" in text and "Tres antenas (TAM)" in text and "CISPR 16-1-6" in text
    assert "Criterios de aceptación" in text and "Resultado final: PASA" in text  # against the .afcal of the model (0.23.1)
    tables = Document(str(path)).tables
    factor = next(table for table in tables if table.rows[0].cells[0].text == "Frecuencia" and "Factor de antena" in table.rows[0].cells[1].text)
    assert len(factor.rows) == 1 + len(antenna_tables(library, record).nominal)  # 21 frequencies of 2 digits, without repeats
    budget = next(table for table in tables if table.rows[0].cells[0].text == "Fuente de incertidumbre")
    assert any("Distancia" in row.cells[0].text for row in budget.rows)
    assert "Incertidumbre expandida U (k = 2)" in budget.rows[-1].cells[0].text
    assert set(certificate.figure_titles) == {"factor", "ganancia", "vswr"}


def test_the_editor_card_and_the_template(qapp, library):
    editor = ProcedureEditor(library)
    for template in ("antena_lpda_tam_cispr", "antena_monopolo_ecsm", "antena_cuadro_arp958"):
        procedure = library.procedures[template]
        editor.load(procedure)
        assert editor.antenna_card.isVisibleTo(editor)
        assert editor.build().antenna.model_dump() == procedure.antenna.model_dump()
    card = AntennaSettingsCard()
    card.set_kind("log_periodica")
    card.load(AntennaSettings(norma="arp958", metodo="identicas"))
    assert card.lpda.isVisibleTo(card) or not card.isVisible()
    card._default_budget()
    values = card.values()
    assert values.method == "identicas" and any(row.id == "identidad" for row in values.budget)
    assert ProcedureTemplate.model_validate({"id": "x", "nombre": "x", "algoritmo": "vna_antena", "antena": values.to_yaml_dict()}).antenna == values


def test_the_window_shows_the_factor_and_the_tables(qapp, library):
    record = run(library, "antena_lpda_tam_cispr").record
    window = TestWindow(library, record=record)
    assert window.plot is window.plots.antenna and window.plot.results is not None
    assert "1 — AUC" in window.plot.factor.labels()[0]
    view = ReportTablesView()
    assert view.show_record(library, record)
    assert view.tables["factor"].rowCount() == len(antenna_tables(library, record).nominal) and view.tables["presupuesto"].rowCount() > 10


def test_the_model_form_of_an_antenna(qapp, library):
    dialog = ModelDialog(library, library.models["antena_bocina"])
    assert dialog.coupler_card.title_label.text().startswith("Diagrama y centro de fase")
    model = dialog.build()
    assert model.values["centro_fase_m"] == library.models["antena_bocina"].values["centro_fase_m"]
    assert F.CIRCULAR_TO_LINEAR_DB == pytest.approx(3.01, abs=0.01)
    _ = E5061B_VALID_DAY
