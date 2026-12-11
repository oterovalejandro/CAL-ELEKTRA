"""The files of the antenna factor (.afcal) and the specification of the manufacturer (0.23.1, docs/24 §6): the
format, the limits and the verdict, the test, the certificate and the forms."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from conftest import TODAY, tph_workbook
from docx import Document
from PySide6.QtWidgets import QApplication

from calelektra.antennas import factor as F
from calelektra.antennas.data import (
    AFCAL_COLUMNS,
    AntennaDataError,
    parse_antenna_factor,
    read_antenna_factor,
    write_afcal,
)
from calelektra.antennas.settings import AntennaSettings
from calelektra.catalog.fields import FieldError
from calelektra.core.issues import Severity
from calelektra.gui.antenna_factor import CALIBRATED, SPECIFICATION, AntennaFactorEditor
from calelektra.gui.antenna_settings import AntennaSettingsCard
from calelektra.gui.equipment_dialogs import EquipmentDialog, ModelDialog
from calelektra.gui.report_tables import ReportTablesView
from calelektra.gui.test_window import TestWindow
from calelektra.gui.tests_view import TestDetail
from calelektra.procedures.antenna import antenna_results_from_record
from calelektra.procedures.antenna_spec import (
    evaluate_antenna_spec,
    load_spec,
    result_unit,
    spec_uncertainty_comment,
)
from calelektra.procedures.coupler import coupler_verdict
from calelektra.procedures.engine import AutoOperator, ProcedureRunner, prepare_run
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate

SPEC = "catalogo/factores_antena/antena_log_periodica.afcal"


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def run(library, template: str = "antena_lpda_tam_cispr"):
    runner = ProcedureRunner(library, library.procedures[template], operator=AutoOperator(), today=TODAY, folder=library.root / "ensayos")
    return runner.run()


def results(f, factor, u, unit="dB(1/m)"):
    return SimpleNamespace(frequencies=np.asarray(f, float), auc=np.asarray(factor, float), expanded=np.asarray(u, float), unit=unit)


# ── the format ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_afcal_is_a_csv_separated_by_tabs_with_three_columns(tmp_path):
    f = np.array([30e6, 31.2125e6, 1e9])
    path = write_afcal(tmp_path / "x.afcal", f, [13.1, 12.95, 24.0], [1.5, 1.5, 2.0])
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "\t".join(AFCAL_COLUMNS) == "Freq(Hz)\tAF(dB)\tUnc(dB)"
    assert lines[2] == "31212500\t12.950\t1.500"  # integer Hz, decimal point
    data = read_antenna_factor(path)
    assert np.allclose(data.frequencies, f) and np.allclose(data.factor_db, [13.1, 12.95, 24.0]) and np.allclose(data.expanded_db, [1.5, 1.5, 2.0])
    assert np.allclose(data.coverage, 2.0) and np.allclose(data.standard_db, [0.75, 0.75, 1.0])  # Unc of a calibration: k = 2
    assert data.factor(np.array([30.60625e6]))[0] == pytest.approx((13.1 + 12.95) / 2)  # linear in frequency
    assert np.isnan(data.factor(np.array([20e6, 2e9]))).all()  # outside the file: nothing
    assert data.covers(30e6, 1e9) and not data.covers(30e6, 2e9)


def test_the_reader_is_lenient_and_strict_where_it_matters(tmp_path):
    data = parse_antenna_factor("# certificado 1234\nfrecuencia (MHz);factor;U;k\n30;13,1;0,8;2\n40;10,9;0,8;2\n")
    assert np.allclose(data.frequencies, [30e6, 40e6]) and data.comments == ["certificado 1234"]
    data = parse_antenna_factor("Freq(Hz),AF(dB),Unc(dB)\n1e9,24,2\n")  # a single point: only at its frequency
    assert data.factor(np.array([1e9]))[0] == 24 and np.isnan(data.factor(np.array([1.1e9]))[0])
    for text, message in (
        ("Freq(Hz)\tAF(dB)\tUnc(dB)\n", "filas"),
        ("Freq(Hz)\tAF(dB)\tUnc(dB)\n1e9\t2\t1\n1e9\t3\t1\n", "repetidas"),
        ("Freq(Hz)\tAF(dB)\tUnc(dB)\n1e9\tx\t1\n", "no numérica"),
    ):
        with pytest.raises(AntennaDataError, match=message):
            parse_antenna_factor(text)
    with pytest.raises(AntennaDataError):
        read_antenna_factor(tmp_path / "no.afcal")


# ── the specification ──────────────────────────────────────────────────────────────────────────────────────────
def test_limits_verdict_and_comments_of_the_specification(tmp_path):
    path = write_afcal(tmp_path / "m.afcal", [100e6, 200e6], [10.0, 12.0], [1.0, 1.0])
    spec = load_spec(path, "m", 0.0, "dB(1/m)")
    measured = results([50e6, 100e6, 150e6, 200e6], [0.0, 10.5, 12.2, 12.9], [0.3] * 4)
    limits = spec.limits(measured.frequencies)
    assert np.isnan(limits["af_low"][0]) and limits["af_low"][2] == pytest.approx(10.0) and limits["af_high"][2] == pytest.approx(12.0)
    entries = evaluate_antenna_spec(measured, spec)
    parameter = entries[0]["parametros"][0]
    assert entries[0]["clave"] == "factor_antena" and entries[0]["resultado"] == "FALLA"
    assert (parameter["evaluados"], parameter["fallos"], parameter["fuera_de_rango"]) == (3, 1, 1)  # 50 MHz is not declared
    assert coupler_verdict(entries) == "FALLA"
    wider = load_spec(path, "m", 0.5, "dB(1/m)")  # + the additional tolerance of the test template
    assert coupler_verdict(evaluate_antenna_spec(measured, wider)) == "PASA"
    assert wider.criterion_text() == "factor de antena declarado ± 1 dB y 0,5 dB de tolerancia adicional"
    assert wider.tolerance_text() == "± 1,5 dB" and "0.5 dB adicionales" in wider.tolerance_comments()[0]
    assert spec_uncertainty_comment(measured, wider) is None  # 12,2 is 0,3 dB inside and U = 0,3 dB
    measured.expanded[:] = 0.4
    assert spec_uncertainty_comment(measured, wider) == (
        "No se tiene en cuenta la incertidumbre en la evaluación del cumplimiento de los criterios de aceptación del factor de antena."
    )
    lines = dict(wider.criteria_lines())["Factor de antena"]
    assert "2 puntos" in lines[0] and lines[1] == "Tolerancia declarada: ± 1 dB" and "0,5 dB" in lines[2]


def test_the_specification_of_a_loop_in_flux_units(tmp_path):
    path = write_afcal(tmp_path / "loop.afcal", [9e3, 30e6], [-40.0, -40.0], [1.0, 1.0])
    assert result_unit("cuadros", True) == "dB(pT/µV)" and result_unit("celda_tem", False) == "dB(S/m)" and result_unit("tam", True) == "dB(1/m)"
    spec = load_spec(path, None, 0.0, result_unit("cuadros", True))  # the file in dB(S/m), the result in dB(pT/µV)
    assert spec.nominal([1e6])[0] == pytest.approx(-40.0 + F.MAGNETIC_FLUX_OFFSET_DB)
    assert load_spec(path, None, 0.0, "dB(S/m)").nominal([1e6])[0] == pytest.approx(-40.0)


# ── the test ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_test_is_evaluated_against_the_specification_of_the_model(library):
    record = run(library).record
    assert record.verdict == "PASA"
    kept = record.antenna["especificacion"]
    assert kept["fichero"] == "especificaciones/antena_log_periodica.afcal" and kept["modelo"] == "antena_log_periodica"
    assert (record.folder / kept["fichero"]).read_text(encoding="utf-8") == (library.root / SPEC).read_text(encoding="utf-8")
    # the specification changed later: the test keeps its copy
    write_afcal(library.root / SPEC, [200e6, 2e9], [0.0, 0.0], [0.1, 0.1])
    again = antenna_results_from_record(library, record)
    assert coupler_verdict(again.evaluation()) == "PASA"
    # the ambient conditions: the .afcal of the result is written again with the new U, the verdict stays
    afcal = next(name for name in record.files if name.endswith("_factor_antena.afcal"))
    before = read_antenna_factor(record.folder / afcal).expanded_db
    load_ambient_conditions(library, record, tph_workbook(record.folder / "tph.xlsx", record.started, record.finished, 30.0))
    after = read_antenna_factor(record.folder / afcal).expanded_db
    assert record.verdict == "PASA" and not np.allclose(before, after)
    # now the model declares a factor 5 dB higher: the next test fails
    write_afcal(library.root / SPEC, [200e6, 2e9], [16.0, 34.0], [1.5, 1.5])
    failed = run(library).record
    assert failed.verdict == "FALLA" and failed.spec_results[0]["resultado"] == "FALLA"


def test_the_preparation_checks_the_specification(library):
    procedure = library.procedures["antena_lpda_tam_cispr"]
    (library.root / SPEC).write_text("Freq(Hz)\tAF(dB)\tUnc(dB)\n", encoding="utf-8")
    plan = prepare_run(library, procedure, TODAY)
    assert any("especificación del factor de antena" in issue.message for issue in plan.issues if issue.severity is Severity.ERROR)
    write_afcal(library.root / SPEC, [500e6, 1e9], [17.0, 24.0], [1.5, 1.5])  # only part of the range
    plan = prepare_run(library, procedure, TODAY)
    assert plan.ok and any("no cubre" in issue.message for issue in plan.issues if issue.severity is Severity.WARNING)
    template = procedure.model_copy(update={"antenna": procedure.antenna.model_copy(update={"additional_tolerance_db": 0.7})})
    assert prepare_run(library, template, TODAY).antenna.spec.additional_db == 0.7


def test_a_model_without_specification_is_calibrated_without_limits(library):
    model = library.models["antena_log_periodica"]
    model.values.pop("especificacion_factor_antena")
    library.save_model(model)
    record = run(library).record
    assert record.verdict == "SIN_ESPECIFICACIONES" and "especificacion" not in record.antenna
    load_ambient_conditions(library, record, tph_workbook(record.folder / "tph.xlsx", record.started, record.finished))
    path, certificate = generate_certificate(library, record)
    document = Document(str(path))
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "Ni el EUT ni su modelo tienen especificación del factor de antena" in text and "Resultado final: CALIBRADA" in text
    factor = next(table for table in document.tables if table.rows[0].cells[0].text == "Frecuencia")
    assert [cell.text for cell in factor.rows[0].cells] == ["Frecuencia", "Factor de antena (dB(1/m))", "Incertidumbre expandida (dB)", "Ganancia realizada (dBi)", "VSWR"]
    assert any("sin límites" in warning for warning in certificate.warnings)


def test_the_certificate_with_the_specification(library):
    record = run(library, "antena_bocina_identicas_arp958").record  # 0,01 dB inside at 1,3 GHz: the uncertainty decides
    load_ambient_conditions(library, record, tph_workbook(record.folder / "tph.xlsx", record.started, record.finished))
    path, certificate = generate_certificate(library, record)
    document = Document(str(path))
    text = [paragraph.text for paragraph in document.paragraphs]
    start = text.index("Criterios de aceptación:")
    assert text.index("Método de calibración:") < start < text.index("Condiciones ambientales:")
    assert text[start + 1] == "Respecto al factor de antena declarado por el fabricante y su tolerancia:"
    assert any(line.startswith("- Factor de antena:") and "antena_bocina" in line for line in text)
    assert "No se tiene en cuenta la incertidumbre en la evaluación del cumplimiento de los criterios de aceptación del factor de antena." in text
    assert "Resultado final: PASA" in text
    factor = next(table for table in document.tables if table.rows[0].cells[0].text == "Frecuencia")
    assert [cell.text for cell in factor.rows[0].cells][3:5] == ["Factor declarado (dB(1/m))", "Límites (dB(1/m))"]
    row = [cell.text for cell in factor.rows[1].cells]
    assert " a " in row[4] and row[3] != "—"
    assert "límites de la especificación" in certificate.figure_titles["factor"]


# ── the forms ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_table_of_an_antenna_factor(qapp, tmp_path):
    editor = AntennaFactorEditor(SPECIFICATION)
    assert editor.is_empty() and editor.values() is None and "Sin puntos" in editor.state.text()
    assert editor.paste_text("Freq(Hz)\tAF(dB)\tUnc(dB)\n30000000\t13.1\t1.5\n40000000\t10,9\t1,5\n") == 2
    assert editor.rows()[0] == ("30 MHz", "13,1", "1,5") and "2 puntos de 30 MHz a 40 MHz" in editor.state.text()
    assert editor.paste_text("50 MHz\t9,6\t1,5\n") == 1  # with the unit, as a spreadsheet of the laboratory
    editor.add_row("1,2125 GHz", "24", "2")
    f, factor, unc = editor.values()
    assert np.allclose(f, [30e6, 40e6, 50e6, 1.2125e9]) and factor[-1] == 24 and unc[-1] == 2
    path = editor.save_afcal(tmp_path / "x.afcal")
    assert path.read_text(encoding="utf-8").splitlines()[-1] == "1212500000\t24.000\t2.000"
    other = AntennaFactorEditor(CALIBRATED, "dB(S/m)")
    other.load_file(path)
    assert other.rows()[-1] == ("1,2125 GHz", "24", "2") and other.table.horizontalHeaderItem(1).text() == "AF (dB(S/m))"
    assert other.table.horizontalHeaderItem(2).text() == "U, k = 2 (dB)"
    for row, message in ((("", "1", "1"), "frecuencia"), (("1 GHz", "x", "1"), "factor"), (("1 GHz", "1", ""), "incertidumbre"), (("1 GHz", "1", "-1"), "positivo")):
        bad = AntennaFactorEditor(CALIBRATED)
        bad.set_rows([row])
        with pytest.raises(FieldError, match=message):
            bad.values()
    twice = AntennaFactorEditor()
    twice.set_rows([("1 GHz", "1", "1"), ("1000 MHz", "2", "1")])
    with pytest.raises(FieldError, match="repetida"):
        twice.values()


def test_the_model_and_the_unit_of_an_antenna_save_their_afcal(qapp, library):
    dialog = ModelDialog(library, library.models["antena_cuadro"])
    assert dialog.afcal_card.isVisibleTo(dialog) and dialog.afcal_editor.unit == "dB(S/m)"
    assert "especificacion_factor_antena" not in dialog.form.editors  # in its table, not as a path
    dialog.afcal_editor.table.item(0, 1).setText("-39,5")
    dialog._save()
    saved = read_antenna_factor(library.root / "catalogo" / "factores_antena" / "antena_cuadro.afcal")
    assert saved.factor_db[0] == -39.5 and library.models["antena_cuadro"].values["especificacion_factor_antena"] == "catalogo/factores_antena/antena_cuadro.afcal"
    dialog = ModelDialog(library, library.models["antena_monopolo"])
    dialog.afcal_editor.set_rows([])
    assert "especificacion_factor_antena" not in dialog.build().values  # without rows: no specification
    coupler = ModelDialog(library, None, "acoplador")
    assert not coupler.afcal_card.isVisibleTo(coupler)
    unit = EquipmentDialog(library, library.unit("BIC-02"))
    assert unit.afcal_editor.mode == CALIBRATED and len(unit.afcal_editor.rows()) == 55 and "factor_antena" not in unit.form.editors
    assert unit.build().values["factor_antena"] == "catalogo/factores_antena/BIC-02.afcal"
    lpda = EquipmentDialog(library, library.unit("LPDA-01"))
    assert lpda.afcal_editor.is_empty() and "factor_antena" not in lpda.build().values
    lpda.afcal_editor.set_rows([("200 MHz", "11,7", "0,6"), ("2 GHz", "29,9", "0,6")])
    lpda._save()
    assert read_antenna_factor(library.root / "catalogo" / "factores_antena" / "LPDA-01.afcal").factor_db[-1] == pytest.approx(29.9)


def test_the_template_card_the_charts_and_the_tables(qapp, library):
    card = AntennaSettingsCard()
    card.load(AntennaSettings(tolerancia_adicional_db=0.5))
    assert card.values().additional_tolerance_db == 0.5
    assert AntennaSettings.model_validate(card.values().to_yaml_dict()).additional_tolerance_db == 0.5
    record = run(library).record
    window = TestWindow(library, record=record)
    lines = window.plot.factor._last[3]
    assert [line.label for line in lines[:2]] == ["Espec. factor declarado", "Espec. límites (± 1,5 dB)"]
    view = ReportTablesView()
    assert view.show_record(library, record)
    headers = [view.tables["factor"].horizontalHeaderItem(c).text() for c in range(view.tables["factor"].columnCount()) if not view.tables["factor"].isColumnHidden(c)]
    assert "F_a declarado (dB(1/m))" in headers and "Límites" in headers
    assert "Límites" in view.text() and "resultado PASA" in view.note.text()


def test_the_view_of_the_tests_shows_an_antenna_test(qapp, library):
    """A regression of 0.23: the detail of a test of an antenna asked its chart for «datasets»."""
    record = run(library).record
    detail = TestDetail(library)
    detail.show_record(record)
    assert list(detail.plot.datasets) == ["2→1", "3→1", "3→2"] and detail.plot.results is not None
    assert detail.plot_card.isVisibleTo(detail) and "Factor de antena" in detail.specs.text()


def test_the_eut_of_an_antenna_in_its_group_or_without_one(qapp, library):
    """0.23.2: the EUT of an antenna is in the group of its type. A regression of 0.23: in a library of before, without
    group, the dialog of the EUT only took the models without group of the couplers."""
    from calelektra.gui.services_view import EutDialog

    dialog = EutDialog(library, library.unit("LE9701.001"))
    assert dialog.group.currentData() == "antenas_log_periodica" and dialog.model.currentData() == "antena_log_periodica"
    assert dialog._category().id == "antena" and dialog.inherited["tipo"].value == "log_periodica"
    assert not [key for key in dialog.form.editors if "factor" in key]  # the .afcal go in their card
    assert dialog.build().model_id == "antena_log_periodica"
    library.categories["antena"].group_required = False  # as before 0.23.2: the models and the EUT without group
    library.models["antena_log_periodica"].group_id = None
    eut = library.unit("LE9701.001")
    eut.group_id = None
    dialog = EutDialog(library, eut)
    assert dialog.group.currentData() is None and dialog.model.currentData() == "antena_log_periodica" and dialog._category().id == "antena"
