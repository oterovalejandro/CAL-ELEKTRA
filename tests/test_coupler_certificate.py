"""Certificate of a directional coupler (docs/20): figures, tables 4 and 5, criteria and limitations of use."""

from __future__ import annotations

import re
import zipfile
from datetime import date
from pathlib import Path

import pytest
from conftest import TODAY, renew_calibration, tph_workbook
from docx import Document
from PySide6.QtWidgets import QApplication

from calelektra.catalog.library import Library
from calelektra.gui.limitations_dialog import LimitationsDialog, limitations_problem
from calelektra.gui.report_tables import ReportTablesView
from calelektra.gui.test_window import TestWindow
from calelektra.procedures.coupler_report import FIGURE_FILES, coupler_results, coupler_tables, figure_list
from calelektra.procedures.engine import AutoOperator, ProcedureRunner
from calelektra.procedures.limitations import UsageLimitation, apply_limitations, limitation_proposals
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import certificate_problem, generate_certificate

TEMPLATE = "acoplador_0_9_9ghz_35db"  # the Mini-Circuits ZGBDC35-93HP+ LE9302.001: its specification by bands and points


def run_coupler(library: Library, tmp_path: Path, template: str = TEMPLATE):
    record = ProcedureRunner(library, library.procedures[template], AutoOperator(), today=TODAY, seed=1).run().record
    load_ambient_conditions(library, record, tph_workbook(tmp_path / "tph.xlsx", record.started, record.finished))
    return record


def body_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    return "".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", xml))


def test_certificate_of_the_example_coupler(library, tmp_path):
    record = run_coupler(library, tmp_path)
    assert record.status == "completado" and record.verdict == "PASA" and certificate_problem(record) is None
    path, certificate = generate_certificate(library, record, report_date=date(2026, 12, 7))
    reference = f"LE9302.001_{record.started:%Y_%m}"
    assert path == record.folder / "certificado" / f"{reference}.docx" and path.is_file()
    context = certificate.context
    assert context["eut"]["modelo"] == "ZGBDC35-93HP+" and context["eut"]["fabricante"] == "Mini-Circuits"
    assert context["procedimiento"] == "ATN-Q-IO-22-181" and context["intervalo"] == "Bienal"
    assert context["rango"] == {"inicio": "900 MHz", "fin": "9 GHz"}
    # the criteria as the certificates of the laboratory write them: by bands, each one up to its frequency
    criteria = {item["nombre"]: item["lineas"] for item in context["criterios"]}
    assert criteria["Acoplamiento"] == [
        "33 dB mínimo en el rango 900 MHz a 1050 MHz", "31 dB mínimo en el rango 1050 MHz a 9000 MHz",
        "37.5 dB máximo en el rango 900 MHz a 8000 MHz", "37 dB máximo en el rango 8000 MHz a 9000 MHz",
    ]  # fmt: skip
    assert criteria["Pérdida de inserción"] == [
        "0.20 dB máximo a 900 MHz", "0.25 dB máximo en el rango 900 MHz a 6000 MHz", "0.30 dB máximo en el rango 6000 MHz a 9000 MHz",
    ]  # fmt: skip
    assert criteria["VSWR máximo"] == [
        "Línea principal (entrada/salida): ≤ 1.50:1", "Líneas acopladas: ≤ 1.43:1 (900-6000 MHz) y ≤ 1.50:1 (6000-9000 MHz)",
    ]  # fmt: skip
    comments = context["comentarios"]
    directivity = next(comment for comment in comments if comment.startswith("La directividad"))
    assert not any("punto medio" in comment for comment in comments)  # each band up to its frequency (0.17)
    assert re.match(
        r"La directividad \(Figura 9\), obtenida como diferencia entre el aislamiento \(Figura 8\) y el acoplamiento Rev\. \(Figura 7\), "
        r"es como mínimo de [\d.]+ dB",
        directivity,
    )
    assert "por encima del mínimo de" in directivity and "declarado por el fabricante" in directivity
    # the figures: the VSWR of the four ports (all specified, as in certificate LE0487.043), the directivity (not measured:
    # the isolation − the coupling Rev) and the group delay (linear sweep)
    keys = [figure["clave"] for figure in context["figuras"]]
    assert keys == ["vswr_in", "vswr_out", "vswr_cpl_fwd", "vswr_cpl_rev", "il_fwd", "cpl_fwd", "cpl_rev", "iso", "dir", "delay"]
    assert [figure["numero"] for figure in context["figuras"]] == [str(n) for n in range(1, 11)]
    figures = path.with_name(f"{reference}_figuras")
    assert sorted(item.name for item in figures.iterdir()) == sorted(FIGURE_FILES[key] for key in keys)
    # tables 4 and 5: 21 rows from 900 MHz to 9 GHz
    principal, secondary = context["principal"], context["secundaria"]
    assert len(principal) == len(secondary) == 21 and principal[0]["frecuencia"] == "900 MHz" and principal[-1]["frecuencia"] == "9 GHz"
    assert principal[0]["limite_vswr"] == "1.50" and principal[0]["limite_perdida"] == "-0.2000 dB"
    assert secondary[0]["limite_acoplamiento"] == "-33.0, -37.5 dB" and secondary[-1]["limite_acoplamiento"] == "-31.0, -37.0 dB"
    assert secondary[0]["limite_directividad"] == "22.0000 dB" and secondary[1]["limite_directividad"] == "20.0000 dB"
    assert context["resultado_final"] == "PASA" and context["limitaciones"] == []

    text = body_text(path)
    with zipfile.ZipFile(path) as archive:
        assert not [name for name in archive.namelist() if name.endswith(".xml") and b"{{" in archive.read(name)]
    assert "ATN-Q-IO-22-181" in text and "Resultado final: PASA" in text and "Limitaciones de uso" not in text
    assert "Calibración de la pérdida de inserción" in text and "en el rango de frecuencias de 900 MHz a 9 GHz" in text
    assert "31 dB mínimo en el rango 1050 MHz a 9000 MHz" in text and "Figura 10" in text
    document = Document(str(path))
    assert document.core_properties.title == reference
    main, lines = [table for table in document.tables if table.rows[0].cells[0].text == "Frecuencia"]
    assert len(main.rows) == len(lines.rows) == 23  # heading, 21 rows and the closing row
    assert main.rows[1].cells[0].text == "900 MHz" and lines.rows[21].cells[0].text == "9 GHz"
    # table 5: the directivity instead of the isolation
    assert lines.rows[0].cells[6].text.startswith("Directividad") and lines.rows[1].cells[8].text == "22.0000 dB"
    images = [r for r in document.part.rels.values() if r.reltype.endswith("/image")]
    assert len(images) >= 10
    saved = library.load_test(record.folder)
    assert saved.results["certificado"]["referencia"] == reference


def test_figures_of_a_coupler_with_the_vswr_of_its_coupled_ports(library, tmp_path):
    record = run_coupler(library, tmp_path, "acoplador_2_18ghz_20db")
    results = coupler_results(record)
    assert [spec.key for spec in figure_list(results, False)] == [
        "vswr_in", "vswr_out", "vswr_cpl_fwd", "vswr_cpl_rev", "il_fwd", "cpl_fwd", "cpl_rev", "iso", "dir", "delay",
    ]  # fmt: skip
    assert "delay" not in [spec.key for spec in figure_list(results, True)]  # a logarithmic sweep: no group delay
    tables = coupler_tables(library, record)
    assert tables.span.start == 2e9 and tables.main[0]["limite_vswr"] == "1.50"
    assert len(tables.main) == len(tables.secondary) == 19  # 21 frequencies at 2 significant figures: 12 GHz and 16 GHz twice


def failing_coupler(library: Library, tmp_path: Path):
    """The example with a stricter directivity above 10 GHz (as if the manufacturer declared 40 dB): it fails."""
    record = run_coupler(library, tmp_path, "acoplador_2_18ghz_20db")
    nominal = dict(record.nominal_values)
    nominal["directividad_min_db"] = [{"hasta": "10 GHz", "valor": 12}, {"hasta": "18 GHz", "valor": 40}]
    record.nominal_values = nominal
    assert apply_limitations(library, record, []) == "FALLA"
    return record


def test_limitations_of_use_of_a_coupler(library, tmp_path):
    record = failing_coupler(library, tmp_path)
    proposals = limitation_proposals(record)
    assert [item.short("vna_acoplador") for item in proposals[:2]] == ["Aislamiento", "Directividad"]
    span = proposals[-1]
    assert span.kind == "rango_frecuencia" and span.span == ["2 GHz", "10 GHz"]  # 40 dB above 10 GHz
    # the range of use proposed: what is outside is not evaluated, the rest passes
    assert apply_limitations(library, record, [span]) == "PASA_CON_LIMITACIONES"
    entries = {entry["clave"]: entry for entry in record.spec_results}
    assert entries["directividad"]["resultado"] == "PASA" and entries["directividad"]["parametros"][0]["limitados"] > 0
    # a port that must not be used: its quantities are not evaluated (isolation and directivity need Coupl. Rev)
    port = UsageLimitation(kind="puerto", port="Coupl. Rev", reason="conector dañado")
    assert apply_limitations(library, record, [port]) == "PASA_CON_LIMITACIONES"
    entries = {entry["clave"]: entry for entry in record.spec_results}
    assert entries["aislamiento"]["resultado"] == entries["directividad"]["resultado"] == "LIMITADO"
    assert [p["resultado"] for p in entries["acoplamiento"]["parametros"]] == ["PASA", "LIMITADO"]  # Rev: Out – Coupl. Rev
    assert [p["resultado"] for p in entries["vswr_acoplados"]["parametros"]] == ["PASA", "LIMITADO"]
    saved = library.load_test(record.folder)
    assert saved.limitations == [{"tipo": "puerto", "puerto": "Coupl. Rev", "motivo": "conector dañado"}]
    # the certificate: the limitations and the final result
    path, certificate = generate_certificate(library, record, report_date=date(2026, 12, 7))
    assert certificate.context["limitaciones"] == ["No utilizar el puerto Coupl. Rev (conector dañado)."]
    assert certificate.context["limitaciones_titulo"] == "El equipo es apto para su uso con las siguientes limitaciones:"
    assert certificate.context["resultado_final"] == "PASA CON LIMITACIONES"
    restricted = "Debido a una no conformidad detectada en la calibración del equipo su uso queda restringido a: los puertos In, Out y Coupl. Fwd."
    assert certificate.context["comentarios"][0] == restricted  # the comment of the laboratory
    text = body_text(path)
    assert restricted in text and "Limitaciones de uso:" not in text
    assert "Resultado final: PASA CON LIMITACIONES" in text
    # without them, the test is evaluated again as it was
    assert apply_limitations(library, record, []) == "FALLA" and library.load_test(record.folder).limitations == []


def test_an_incomplete_limitation_is_not_applied(library, tmp_path):
    record = failing_coupler(library, tmp_path)
    with pytest.raises(ValueError, match="Falta el puerto"):
        apply_limitations(library, record, [UsageLimitation(kind="puerto")])
    with pytest.raises(ValueError, match="no es un parámetro de este ensayo"):
        apply_limitations(library, record, [UsageLimitation(kind="parametro", parameter="vswr_fwd")])  # of a cable
    assert record.limitations == [] and record.verdict == "FALLA"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_the_dialog_of_the_limitations(qapp, library, tmp_path):
    record = failing_coupler(library, tmp_path)
    assert limitations_problem(record) is None
    dialog = LimitationsDialog(library, record)
    proposals = [dialog.proposals.item(i).text() for i in range(dialog.proposals.count())]
    assert proposals[0].startswith("Aislamiento: parámetro no garantizado") and proposals[-1].startswith("Uso limitado al rango de frecuencias de 2 GHz")
    dialog.proposals.setCurrentRow(dialog.proposals.count() - 1)
    dialog.take_proposal()
    dialog.take_proposal()  # twice: only once in the list
    assert dialog.table.rowCount() == 1 and dialog.message.text() == "Ya está en la lista"
    # a new one: a parameter in a range
    dialog.kind.setCurrentIndex(dialog.kind.findData("parametro"))
    assert dialog.form.isRowVisible(dialog.span_label) and dialog.span_label.text() == "Rango (opcional)"
    dialog.parameter.setCurrentIndex(dialog.parameter.findData("vswr_cpl_rev"))
    dialog.start.setText("17 GHz")
    dialog.add_new()
    assert dialog.message.text() == "El rango necesita el inicio y el fin" and dialog.table.rowCount() == 1
    dialog.stop.setText("18 GHz")
    dialog.add_new()
    assert dialog.table.rowCount() == 2 and dialog.table.item(1, 1).text() == "VSWR del puerto Coupl. Rev (17 GHz – 18 GHz)"
    dialog.kind.setCurrentIndex(dialog.kind.findData("puerto"))
    dialog.port.setCurrentText("")
    dialog.add_new()
    assert dialog.message.text() == "Falta el puerto"
    dialog.table.selectRow(1)
    dialog.remove_selected()
    assert dialog.table.rowCount() == 1
    dialog.apply()
    assert dialog.result() == dialog.DialogCode.Accepted and dialog.verdict == "PASA_CON_LIMITACIONES"
    assert library.load_test(record.folder).limitations[0]["tipo"] == "rango_frecuencia"
    # a test of another algorithm has none
    lisn = library.tests()[0].model_copy(update={"procedure": {"algoritmo": "vna_1_puerto"}})
    assert "cables, atenuadores y JIG (2 puertos), de acopladores direccionales y de sondas de corriente" in limitations_problem(lisn)


def test_tables_4_and_5_in_the_test_window(qapp, library, tmp_path):
    renew_calibration(library, "KIT-N-01")
    record = run_coupler(library, tmp_path)
    view = ReportTablesView()
    assert view.show_record(library, record) and view.layout_kind == "acoplador"
    assert set(view.tables) == {"principal", "secundaria"} and view.tables["principal"].rowCount() == 21
    assert view.tables["principal"].item(0, 0).text() == "900 MHz" and "Directividad" in view.text()
    assert "21 frecuencias igualmente espaciadas en el rango de uso (900 MHz a 9 GHz)" in view.note.text()
    window = TestWindow(library, record=record, today=TODAY)
    assert window.tabs.isTabVisible(window.tabs.indexOf(window.report_tables))
    assert window.limitations_button.isEnabled() and window.certificate_button.isEnabled()
    window.close()
    window.deleteLater()
