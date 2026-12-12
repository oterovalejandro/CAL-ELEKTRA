"""Render the main GUI screens offscreen to PNG (visual check / documentation).

    QT_QPA_PLATFORM=offscreen python tools/capturas.py [carpeta_salida]

Works on a temporary copy of the example library and first launches the
example test templates in folders, so the dashboard and the test explorer
have data. The LISN template uses the E5061B, whose certificate expired on
2026-07-30: it is launched on a day when the calibration was valid. The
current probes (0.21) also use it, with the JIG calibrated after that date:
in the copy its calibration is renewed. A synthetic workbook of the TPH probe
gives the ambient conditions of all the tests but one, whose uncertainty
stays pending.
"""

from __future__ import annotations

import math
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView, QApplication, QMessageBox, QScrollArea

from calelektra.catalog.library import Library
from calelektra.gui.app import EXAMPLE_LIBRARY
from calelektra.gui.certificate_dialog import CertificateDialog
from calelektra.gui.equipment_dialogs import EquipmentDialog, GroupDialog, ModelDialog
from calelektra.gui.equipment_icons import GLYPH_NAMES, paint_icon
from calelektra.gui.import_measurements import ImportMeasurementsDialog
from calelektra.gui.kit_standards import StandardDialog
from calelektra.gui.limitations_dialog import LimitationsDialog
from calelektra.gui.main_window import MainWindow
from calelektra.gui.plots import SParameterDialog
from calelektra.gui.services_view import EutDialog
from calelektra.procedures.antenna_spec import antenna_calibrations
from calelektra.gui.sparam_viewer import SParamViewer
from calelektra.gui.style import apply_theme
from calelektra.gui.test_window import LaunchTestDialog, PromptDialog, TestWindow
from calelektra.procedures.ambient import AmbientReading, write_tph_workbook
from calelektra.procedures.engine import AutoOperator, ProcedureRunner, PromptRequest
from calelektra.procedures.limitations import apply_limitations
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate


def grab(widget, path: Path) -> None:
    QApplication.processEvents()
    QTest.qWait(30)
    widget.grab().save(str(path))
    print("captura", path)


def wait(test: TestWindow) -> None:
    for _ in range(600):
        QTest.qWait(20)
        if not test.running:
            break


def probe_workbook(path: Path, start: datetime, end: datetime) -> Path:
    """Synthetic export of the TPH probe: a reading per minute, 22,8 – 23,6 °C."""
    readings = []
    time = start.replace(second=45, microsecond=0) - timedelta(minutes=10)
    while time <= end:
        i = len(readings)
        readings.append(AmbientReading(time, round(23.2 + 0.4 * math.sin(i / 9), 1), round(942.6 + 0.3 * math.sin(i / 40), 1), round(37 + 1.5 * math.cos(i / 15), 1)))
        time += timedelta(minutes=1)
    return write_tph_workbook(path, readings, "VIRTUAL LAB: Datos sonda TPH")


def icon_sheet(path: Path) -> None:
    """All the pictograms of the equipment, with their names."""
    names = list(GLYPH_NAMES)
    columns, size, cell_w, cell_h = 9, 56, 150, 100
    rows = -(-len(names) // columns)
    image = QImage(columns * cell_w + 20, rows * cell_h + 20, QImage.Format.Format_ARGB32)
    image.fill(QColor("#ffffff"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = QFont()
    font.setPointSizeF(8)
    painter.setFont(font)
    for index, name in enumerate(names):
        row, column = divmod(index, columns)
        x, y = 10 + column * cell_w, 10 + row * cell_h
        paint_icon(painter, QRectF(x + (cell_w - size) / 2, y, size, size), name)
        painter.setPen(QColor("#5b6b80"))
        text = QRectF(x, y + size + 4, cell_w, 34)
        painter.drawText(text, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, GLYPH_NAMES[name])
    painter.end()
    image.save(str(path))
    print("captura", path)


def kit_captures(library: Library, window: MainWindow, out: Path) -> None:
    """The standards of the kit AA180-VNACKN: its model, a standard (chart, table and correlation), the unit
    and the calibration of the unit (deviations of its standards); and the correlation of the adapter of VNA
    Tools of the tests."""
    model_dialog = ModelDialog(library, library.models["aa180_vnackn"], window)
    model_dialog.resize(1180, 960)
    model_dialog.show()
    scroll = model_dialog.findChild(QScrollArea)
    if scroll is not None:
        QApplication.processEvents()
        scroll.ensureWidgetVisible(model_dialog.kit_card, 0, 0)
        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
    grab(model_dialog, out / "38_kit_modelo_patrones.png")
    editor = model_dialog.kit_editor
    taken = {s.id for s in editor.items}
    for name, index, mode, tab in (
        ("38b_patron_abierto_fase.png", 1, "fase", 0),
        ("38c_patron_abierto_tabla.png", 1, "fase", 1),
        ("38d_patron_carga_parte_real.png", 0, "real", 0),
        ("38e_patron_through.png", 6, "fase", 0),
    ):
        dialog = StandardDialog(library, editor.items[index], taken, model_dialog._kit_settings, lambda: "aa180_vnackn", model_dialog._model_folder, window)
        dialog.preview.mode.setCurrentIndex(dialog.preview.mode.findData(mode))
        dialog.preview.tabs.setCurrentIndex(tab)
        dialog.show()
        grab(dialog, out / name)
        dialog.close()
    dialog = StandardDialog(library, editor.items[1], taken, model_dialog._kit_settings, lambda: "aa180_vnackn", model_dialog._model_folder, window)
    dialog.preview.tabs.setCurrentIndex(2)
    dialog.show()
    grab(dialog, out / "38g_patron_abierto_correlacion.png")
    dialog.close()
    model_dialog.close()
    adapter = Path(__file__).resolve().parents[1] / "tests" / "datos" / "metas" / "Example_Ada_ABf-f_101388_20211217.sdatb"
    viewer = SParamViewer(adapter, library.root, window)
    view = viewer.preview.correlation
    viewer.preview.tabs.setCurrentIndex(2)
    view.scope.setCurrentIndex(view.scope.findData("punto"))
    view.at.setText("20 GHz")
    viewer.show()
    view.redraw()
    grab(viewer, out / "38h_adaptador_vna_tools_correlacion.png")
    viewer.close()
    unit_dialog = EquipmentDialog(library, library.equipment["KIT-N-02"], window)
    unit_dialog.resize(1320, 760)
    unit_dialog.tabs.setCurrentIndex(unit_dialog.standards_tab_index)
    unit_dialog.show()
    grab(unit_dialog, out / "38f_kit_unidad_patrones.png")
    calibration = unit_dialog.unit_standards.calibration_dialog()  # the calibration of 01/09/2026 of the example
    calibration.show()
    for name, standard_id, quantity in (("38i_kit_calibracion_abierto.png", "abierto_m", 1), ("38j_kit_calibracion_carga.png", "carga_m", 0)):
        calibration.table.selectRow(next(i for i, e in enumerate(calibration.entries) if e.resolved.id == standard_id))
        calibration.detail.quantity.setCurrentIndex(quantity)
        grab(calibration, out / name)
    calibration.close()
    contribution = unit_dialog.unit_standards.contribution_dialog()  # the contribution of the kit to the uncertainty
    contribution.show()
    contribution.definitions.setCurrentIndex(contribution.definitions.findData("modelo"))
    contribution.compute()
    grab(contribution, out / "38k_contribucion_kit_osm.png")
    contribution.definitions.setCurrentIndex(contribution.definitions.findData("unidad"))
    contribution.method.setCurrentIndex(contribution.method.findData("UOSM"))
    contribution.dut.setCurrentIndex(contribution.dut.findData("atenuador"))
    contribution.compute()
    contribution.parameter.setCurrentText("S21")
    contribution.quantity.setCurrentIndex(contribution.quantity.findData("db"))
    grab(contribution, out / "38l_contribucion_kit_uosm.png")
    contribution.close()
    unit_dialog.close()


def import_captures(window: MainWindow, library: Library, records: list, client: Path, out: Path) -> None:
    """The import of measurement files: the dialog with the pairs of a coupler, and a cable imported (docs/17)."""
    coupler = next(r for r in records if r.title == "Acoplador nº 9001")
    files = {m["nombre"]: coupler.folder / m["fichero"] for m in coupler.measurements}
    dialog = ImportMeasurementsDialog(library, "acoplador_2_18ghz_20db", client, parent=window)
    dialog.show()
    dialog.name.setText("Acoplador nº 9001 (medidas importadas)")
    dialog._name_typed("")
    dialog.add_files(list(files.values()))
    grab(dialog, out / "20c_importar_medidas.png")
    dialog.close()
    cable = next(r for r in records if r.title == "Cable SUCOFLEX 526S LE2333.001")
    files = {m["nombre"]: cable.folder / m["fichero"] for m in cable.measurements}
    test = window._add_test_window(
        TestWindow(library, library.procedures["cable_sucoflex_526s"], client, "Cable SUCOFLEX 526S (medida importada)", "Demo", imports=files, measured=cable.started)
    )
    test.start()
    wait(test)
    test.tabs.setCurrentWidget(test.results)
    grab(window, out / "20d_ensayo_importado.png")
    window.workspace.removeTab(window.workspace.indexOf(test))


def service_captures(window: MainWindow, library: Library, workbook: Path, out: Path) -> None:
    """Groups, EUT and services (docs/18): a service of this month with a test and its report, the launch in it."""
    window.show_section("catalogo")
    window.catalog._select(("grupo", "sucoflex_118"))
    grab(window, out / "40_catalogo_grupo.png")
    eut = library.euts["LE2333.001"]
    service = library.open_service(eut, date.today())
    record = ProcedureRunner(
        library, library.procedures["cable_sucoflex_526s"], AutoOperator(), operator_name="Demo", seed=1, eut=eut.id, service=service,
        name=f"{eut.id} calibración",
    ).run().record
    load_ambient_conditions(library, record, workbook)
    generate_certificate(library, record)
    window._library_changed()
    window.show_section("servicios")
    window.services_view.reload(("servicio", service.reference))
    window.services_view.tests.selectRow(0)
    grab(window, out / "40b_servicios.png")
    dialog = EutDialog(library, library.euts["LE9101.005"], window)
    dialog.show()
    grab(dialog, out / "40c_eut.png")
    dialog.close()
    launch = LaunchTestDialog(library, parent=window, service=service.reference)
    launch.show()
    grab(launch, out / "40d_lanzar_ensayo_servicio.png")
    launch.close()
    certificate = CertificateDialog(library, record, window)
    certificate.show()
    grab(certificate, out / "40e_certificado_segunda_version.png")
    certificate.close()


def cable_captures(window: MainWindow, library: Library, out: Path) -> None:
    """The coaxial cable (docs/19): the group in steps, the model in its group, the criteria of the template."""
    dialog = GroupDialog(library, category_id="cable_coaxial", parent=window)
    dialog.show()
    dialog.id_edit.setText("sucoflex_104")
    dialog.name.setText("SUCOFLEX 104")
    dialog.manufacturer.setText("HUBER+SUHNER")
    for family in ("N", "SMA", "3.5 mm"):
        dialog.family_checks[family].setChecked(True)
    dialog.identity_form.editors["rango_frecuencia"].set_value(["DC", "18 GHz"])
    dialog._next()
    editors = dialog.form.editors
    editors["tipo_cable"].set_value("baja pérdida, dieléctrico PTFE")
    editors["impedancia_nominal_ohm"].set_value(50)
    QTest.keyClicks(editors["retardo_ns_m"].edit, "4,3")
    editors["radio_curvatura_estatico_mm"].set_value(25)
    editors["radio_curvatura_dinamico_mm"].set_value(50)
    grab(dialog, out / "41a_grupo_hoja_de_datos.png")
    dialog._next()
    spec = dialog.spec_editor
    spec.mode.set_value("tabla")
    table = spec.table.table
    table.item(0, 1).setText("1 GHz")
    table.item(0, 2).setText("0,16")
    for upper, value in (("6 GHz", "0,41"), ("12 GHz", "0,61"), ("18 GHz", "0,77")):
        spec.table.add_band(upper, value)
    grab(dialog, out / "41b_grupo_especificacion_tabla.png")
    dialog.close()
    model = ModelDialog(library, category_id="cable_coaxial", group_id="sucoflex_118", parent=window)
    model.show()
    model.id_edit.setText("hs_sucoflex_118_b")
    model.designation.setText("SUCOFLEX_118_B")
    model.variant.setText("SMA macho – SMA macho")
    for key in ("conector_a", "conector_b"):
        model.form.editors[key].set_value({"familia": "SMA", "genero": "macho"})
    model.form.editors["vswr_conector_a"].set_value(1.15)
    grab(model, out / "41c_modelo_en_grupo.png")
    model.close()
    window.show_section("procedimientos")
    window.procedures_view.reload(select="cable_sucoflex_118")
    editor = window.procedures_view.editor
    scroll = editor.parentWidget().parentWidget()
    scroll.ensureWidgetVisible(editor.cable_box, 40, 40)
    grab(window, out / "41d_criterios_plantilla.png")
    scroll.verticalScrollBar().setValue(0)
    eut = EutDialog(library, library.euts["LE9101.005"], window)
    eut.show()
    eut.tolerances.load({"retardo_grupo": 0.1, "retardo_grupo_unidad": "ns/ud"})
    grab(eut, out / "41e_eut_longitud_y_tolerancias.png")
    eut.close()


def coupler_captures(window: MainWindow, library: Library, out: Path) -> None:
    """Couplers and limitations of use (docs/20): the criteria of a template, the tables 4 and 5, the limitations."""
    window.show_section("procedimientos")
    window.procedures_view.reload(select="acoplador_0_9_9ghz_35db")
    editor = window.procedures_view.editor
    editor.refresh_check()
    QApplication.processEvents()  # the layout with the coupler card shown
    scroll = editor.parentWidget().parentWidget()
    scroll.verticalScrollBar().setValue(editor.coupler_card.mapTo(editor, editor.coupler_card.rect().topLeft()).y() - 12)
    grab(window, out / "61_plantilla_criterios_acoplador.png")
    scroll.verticalScrollBar().setValue(0)
    record = next(r for r in library.tests() if r.template_id == "acoplador_0_9_9ghz_35db")
    test = window._add_test_window(TestWindow(library, record=record))
    test.tabs.setCurrentWidget(test.report_tables)
    grab(window, out / "63_acoplador_tablas.png")
    # a coupler that fails a stricter directivity above 10 GHz: the range of use proposed
    failed = next(r for r in library.tests() if r.template_id == "acoplador_2_18ghz_20db")
    nominal = dict(failed.nominal_values)
    nominal["directividad_min_db"] = [{"hasta": "10 GHz", "valor": 12}, {"hasta": "18 GHz", "valor": 40}]
    failed.nominal_values = nominal
    apply_limitations(library, failed, [])
    dialog = LimitationsDialog(library, failed, window)
    dialog.show()
    dialog.proposals.setCurrentRow(dialog.proposals.count() - 1)
    dialog.take_proposal()
    dialog.kind.setCurrentIndex(dialog.kind.findData("puerto"))
    dialog.port.setCurrentText("Coupl. Rev")
    dialog.reason.setText("conector dañado")
    dialog.add_new()
    grab(dialog, out / "62_limitaciones.png")
    dialog.close()
    coupler_captures_17(window, library, out, record)
    coupler_captures_18(window, library, out)


def _scroll_to(widget, area: QScrollArea) -> None:
    QApplication.processEvents()
    area.verticalScrollBar().setValue(widget.mapTo(area.widget(), widget.rect().topLeft()).y() - 12)


def coupler_captures_17(window: MainWindow, library: Library, out: Path, record) -> None:
    """0.17 (docs/20): the model by bands, the own tolerances, the loads of the kit, the tables and the directivity."""
    model = ModelDialog(library, library.models["zgbdc35_93hp"], parent=window)
    model.resize(1100, 860)
    model.show()
    _scroll_to(model.coupler_card, model.fields_holder.parentWidget().parentWidget())
    grab(model, out / "71_modelo_acoplador_bandas.png")
    model.close()
    eut = EutDialog(library, library.euts["LE9302.001"], window)
    eut.resize(1100, 900)
    eut.show()
    spec = eut.coupler_spec
    spec.own.setChecked(True)
    for row in range(2, spec.own_table.table.rowCount()):
        spec.own_table.set_cell(row, "acoplamiento_min_db", "30")
    _scroll_to(spec.own, eut.fields_holder.parentWidget().parentWidget())  # the own tolerances, with the rows changed
    spec.own_table.table.scrollToBottom()
    grab(eut, out / "72_tolerancias_propias.png")
    eut.close()
    editor = window.open_setup("acoplador_N_9G")
    editor._role_clicked("terminacion:Coupl. Fwd")
    QApplication.processEvents()
    editor.diagram.fit()
    grab(window, out / "73_setup_cargas_del_kit.png")
    test = window._add_test_window(TestWindow(library, record=record))
    test.tabs.setCurrentWidget(test.report_tables)
    grab(window, out / "74_acoplador_tablas.png")
    test.tabs.setCurrentWidget(test.plots)
    test.plots.coupler.mode.setCurrentIndex(test.plots.coupler.mode.findData("vswr_db"))
    grab(window, out / "75_acoplador_directividad.png")


def coupler_captures_18(window: MainWindow, library: Library, out: Path) -> None:
    """0.18 (docs/20): the coupling as nominal ± tolerance, the additional tolerances of a template and the smoothing
    per line of the coupler."""
    model = ModelDialog(library, library.models["acoplador_n_20db"], parent=window)
    model.resize(1100, 860)
    model.show()
    _scroll_to(model.coupler_card, model.fields_holder.parentWidget().parentWidget())
    grab(model, out / "76_modelo_nominal_tolerancia.png")
    model.close()
    window.show_section("procedimientos")
    view = window.procedures_view
    view.reload(select="acoplador_0_9_9ghz_35db")
    editor = view.editor
    editor.coupler_tolerances["acoplamiento_db"].setValue(0.5)
    editor.coupler_tolerances["vswr_pct"].setValue(5)
    editor.refresh_check()
    scroll = editor.parentWidget().parentWidget()
    _scroll_to(editor.coupler_card, scroll)
    grab(window, out / "77_plantilla_tolerancias_adicionales.png")
    editor.traces.table.item(0, 0).setText("1")
    editor.traces.table.item(1, 1).setText("2")
    _scroll_to(editor.traces, scroll)
    grab(window, out / "78_suavizado_por_lineas.png")
    view._set_dirty(False)
    scroll.verticalScrollBar().setValue(0)


def attenuator_captures(window: MainWindow, library: Library, out: Path) -> None:
    """0.19 (docs/21): the criteria in the left column of the template editor, the model of an attenuator, the card
    of its template, and its test: the charts and the tables of the certificate."""
    window.show_section("procedimientos")
    view = window.procedures_view
    view.reload(select="acoplador_0_9_9ghz_35db")
    editor = view.editor
    editor.refresh_check()
    scroll = editor.parentWidget().parentWidget()
    _scroll_to(editor.coupler_card, scroll)
    grab(window, out / "80_plantilla_criterios_izquierda.png")
    model = ModelDialog(library, library.models["bw_s20w2"], parent=window)
    model.resize(1100, 860)
    model.show()
    _scroll_to(model.coupler_card, model.fields_holder.parentWidget().parentWidget())
    grab(model, out / "81_modelo_atenuador.png")
    model.close()
    view.reload(select="atenuador_bw_s20w2")
    editor = view.editor
    editor.refresh_check()
    scroll = editor.parentWidget().parentWidget()
    _scroll_to(editor.eut_info, scroll)
    grab(window, out / "82_plantilla_atenuador.png")
    scroll.verticalScrollBar().setValue(0)
    record = next(r for r in library.tests() if r.template_id == "atenuador_bw_s20w2")
    test = window._add_test_window(TestWindow(library, record=record))
    test.tabs.setCurrentWidget(test.plots)
    grab(window, out / "83_atenuador_graficas.png")
    test.tabs.setCurrentWidget(test.report_tables)
    grab(window, out / "84_atenuador_tablas.png")


def attenuator_captures_20(window: MainWindow, library: Library, out: Path) -> None:
    """0.20 (docs/21): the specification of the model (nominal ± tolerances at its frequency, the flatness as a
    tolerance) and the card of the template with the optional characterization of the group delay."""
    model = ModelDialog(library, library.models["vat_20a"], parent=window)
    model.resize(1100, 860)
    model.show()
    _scroll_to(model.coupler_card, model.fields_holder.parentWidget().parentWidget())
    grab(model, out / "87_modelo_atenuador_nominal.png")
    model.close()
    window.show_section("procedimientos")
    view = window.procedures_view
    view.reload(select="atenuador_bw_s20w2")
    editor = view.editor
    editor.refresh_check()
    scroll = editor.parentWidget().parentWidget()
    _scroll_to(editor.attenuator_card, scroll)
    grab(window, out / "88_plantilla_atenuador_retardo.png")
    scroll.verticalScrollBar().setValue(0)


def probe_captures(window: MainWindow, library: Library, out: Path, operators: dict, client: Path) -> None:
    """0.21 (docs/22): the setup of a current probe with the probe inside its JIG, the criteria of its test template,
    the group of probes with its reference JIG, the requests of the JIG alone and of the probe with their pictures, the
    charts and the tables of its test and the import of its files."""
    size = window.size()
    window.resize(1920, size.height())  # the whole setup at a readable zoom: the JIG, its load and the probe output
    window.show_section("setups")
    setup = window.open_setup("sonda_jig_nnff_bnc")
    QApplication.processEvents()
    setup.diagram.fit()
    grab(window, out / "90_setup_sonda_jig.png")
    window.resize(size)
    window.show_section("procedimientos")
    view = window.procedures_view
    view.reload(select="sonda_bergoz_fct")
    editor = view.editor
    editor.refresh_check()
    scroll = editor.parentWidget().parentWidget()
    _scroll_to(editor.probe_card, scroll)
    grab(window, out / "91_plantilla_sonda.png")
    scroll.verticalScrollBar().setValue(0)
    group = GroupDialog(library, library.groups["sondas_jig_nnff_bnc"], parent=window)
    group.show()
    grab(group, out / "92_grupo_sondas.png")
    group.close()
    test = window._add_test_window(
        TestWindow(library, library.procedures["sonda_pearson_110"], client, "Sonda Pearson 110 LE9601.001 (recalibración)", "Demo", automatic=True)
    )
    requests = operators["sonda_pearson_110"].requests
    for request, name in (
        (next(r for r in requests if r.step == "jig"), "94_peticion_jig.png"),
        (next(r for r in requests if r.step == "medida"), "95_peticion_sonda.png"),
    ):
        prompt = PromptDialog(request, window, test.prompt_picture(request))
        prompt.show()
        grab(prompt, out / name)
        prompt.close()
    record = next(r for r in library.tests() if r.template_id == "sonda_bergoz_fct")
    probe = window._add_test_window(TestWindow(library, record=record))
    probe.tabs.setCurrentWidget(probe.plots)
    grab(window, out / "96_sonda_graficas.png")
    probe.tabs.setCurrentWidget(probe.report_tables)
    grab(window, out / "97_sonda_tablas.png")
    # its files imported again: the probe in its JIG and, optional, the JIG without probe
    files = {entry["nombre"]: record.folder / entry["fichero"] for entry in record.measurements}
    dialog = ImportMeasurementsDialog(library, "sonda_bergoz_fct", client, parent=window, files=files)
    dialog.show()
    grab(dialog, out / "98_importar_sonda.png")
    dialog.close()


def probe_form_captures(window: MainWindow, library: Library, out: Path) -> None:
    """0.22 (docs/22, docs/23): the model of a probe with its V/I as a formula of f in LaTeX (its preview and what it
    gives) and the model of a JIG with its limits by bands in the table of the couplers."""
    model = ModelDialog(library, library.models["pearson_110"], parent=window)
    model.resize(1100, 1000)
    model.show()
    _scroll_to(model.probe_card, model.fields_holder.parentWidget().parentWidget())
    grab(model, out / "99_modelo_sonda.png")
    model.close()
    model = ModelDialog(library, library.models["atn_jig_nnff_1ghz"], parent=window)
    model.resize(1100, 860)
    model.show()
    _scroll_to(model.coupler_card, model.fields_holder.parentWidget().parentWidget())
    grab(model, out / "100_modelo_jig.png")
    model.close()


def antenna_captures(window: MainWindow, library: Library, out: Path) -> None:
    """0.23 (docs/24): the setup of the antennas in free space, the card «Calibración de antena» of a test template
    (method, meters and budget), the model of an LPDA and of a horn with their beamwidths and phase centre by bands, and
    the test of an LPDA by the three antenna method: its factor and gain, and the tables of the factor and the budget;
    0.23.1: the .afcal of the specification of a model and of the certificate of a standard antenna in their forms;
    0.23.2: the group of a type of antenna, the own criteria of an EUT and the one port of an antenna."""
    window.show_section("setups")
    setup = window.open_setup("antena_lpda_far")
    QApplication.processEvents()
    setup.diagram.fit()
    grab(window, out / "110_setup_antenas.png")
    window.show_section("procedimientos")
    view = window.procedures_view
    view.reload(select="antena_lpda_tam_cispr")
    editor = view.editor
    editor.refresh_check()
    scroll = editor.parentWidget().parentWidget()
    _scroll_to(editor.antenna_card, scroll)
    grab(window, out / "111_plantilla_antena.png")
    scroll.ensureWidgetVisible(editor.antenna_card.budget, 40, 40)
    grab(window, out / "112_plantilla_antena_presupuesto.png")
    scroll.verticalScrollBar().setValue(0)
    for name, file in (("antena_log_periodica", "113_modelo_lpda.png"), ("antena_bocina", "114_modelo_bocina.png")):
        model = ModelDialog(library, library.models[name], parent=window)
        model.resize(1100, 1000)
        model.show()
        _scroll_to(model.coupler_card, model.fields_holder.parentWidget().parentWidget())
        grab(model, out / file)
        model.close()
    # 0.23.1: the .afcal of the specification of the model and of the certificate of a standard antenna, in their tables
    model = ModelDialog(library, library.models["antena_log_periodica"], parent=window)
    model.resize(1100, 1000)
    model.show()
    _scroll_to(model.afcal_card, model.fields_holder.parentWidget().parentWidget())
    grab(model, out / "118_modelo_especificacion_factor.png")
    model.close()
    unit = EquipmentDialog(library, library.unit("BIC-02"), parent=window)
    unit.resize(1100, 1000)
    unit.show()
    _scroll_to(unit.afcal_card, unit.fields_holder.parentWidget().parentWidget())
    grab(unit, out / "119_sta_factor_calibrado.png")
    unit.close()
    # 0.23.2: the group of a type of antenna (without manufacturer), the own criteria of an EUT from its initial
    # calibration and the one port of the antenna with its specification of the factor in the editor of templates
    group = GroupDialog(library, library.groups["antenas_log_periodica"], parent=window)
    group.resize(940, 640)
    group.show()
    grab(group, out / "120_grupo_antenas.png")
    group.close()
    eut = EutDialog(library, library.unit("LE9701.001"), parent=window)
    eut.resize(1000, 1000)
    eut.show()
    found = antenna_calibrations(library, "LE9701.001")
    if found:
        eut.use_calibration(*found[-1], 1.0)  # the oldest: the initial calibration, ± 1 dB
    _scroll_to(eut.afcal_card, eut.fields_holder.parentWidget().parentWidget())
    grab(eut, out / "121_eut_especificacion_propia.png")
    eut.close()
    window.show_section("procedimientos")
    view.reload(select="antena_lpda_tam_cispr")
    editor = view.editor
    scroll = editor.parentWidget().parentWidget()
    _scroll_to(editor.antenna_port, scroll)
    grab(window, out / "122_plantilla_antena_puerto.png")
    scroll.verticalScrollBar().setValue(0)
    record = next(r for r in library.tests() if r.template_id == "antena_lpda_tam_cispr")
    test = window._add_test_window(TestWindow(library, record=record))
    test.tabs.setCurrentWidget(test.plots)
    grab(window, out / "115_antena_graficas.png")
    test.tabs.setCurrentWidget(test.report_tables)
    grab(window, out / "116_antena_tablas.png")
    sam = next(r for r in library.tests() if r.template_id == "antena_biconica_sam_cispr")
    other = window._add_test_window(TestWindow(library, record=sam))
    other.tabs.setCurrentWidget(other.plots)
    grab(window, out / "117_antena_sam.png")


def lisn_captures(window: MainWindow, library: Library, out: Path, record) -> None:
    """0.24 (docs/25): the hardware setup of a LISN with two paths, the card «Calibración de LISN» of a test template,
    the test of a CISPR LISN line by line (|Z| and phase, voltage division factor and isolation; its tables), the request
    of the compensation of the division factor, the models of a Schuko LISN and of an ECSS LISN with its impedance curve
    (CSV), the own curve of an EUT from its calibration and the test of a MIL-STD-461G LISN."""
    from calelektra.procedures.engine import prepare_run
    from calelektra.procedures.lisn import prompt_text as lisn_prompt
    from calelektra.procedures.lisn_spec import lisn_calibrations

    window.show_section("setups")
    setup = window.open_setup("lisn_schuko_2p_VNA-BF")
    QApplication.processEvents()
    setup.diagram.fit()
    grab(window, out / "130_setup_lisn_2_caminos.png")
    window.show_section("procedimientos")
    view = window.procedures_view
    view.reload(select="lisn_cispr16")
    editor = view.editor
    editor.refresh_check()
    scroll = editor.parentWidget().parentWidget()
    _scroll_to(editor.lisn_card, scroll)
    grab(window, out / "131_plantilla_lisn.png")
    scroll.verticalScrollBar().setValue(0)
    test = window._add_test_window(TestWindow(library, record=record))
    test.tabs.setCurrentWidget(test.plots)
    grab(window, out / "132_lisn_graficas.png")
    test.tabs.setCurrentWidget(test.report_tables)
    grab(window, out / "133_lisn_tablas.png")
    plan = prepare_run(library, library.procedures["lisn_cispr16"], date(2026, 7, 15))
    compensation = next(m for m in plan.measurements if m.lisn is not None and m.lisn.kind == "compensacion")
    title, text, details = lisn_prompt(plan.lisn, compensation.lisn, plan.dut)
    prompt = PromptDialog(PromptRequest(f"{title} (4/11)", text, details=details, step="medida", image="lisn", measurement=compensation.name), window)
    prompt.show()
    grab(prompt, out / "134_lisn_peticion_compensacion.png")
    prompt.close()
    for name, file, card in (("lisn_2_lineas", "135_modelo_lisn_schuko.png", None), ("lisn_ecss_2uh", "136_modelo_lisn_curva.png", "curve_card")):
        model = ModelDialog(library, library.models[name], parent=window)
        model.resize(1100, 1000)
        model.show()
        if card:
            _scroll_to(getattr(model, card), model.fields_holder.parentWidget().parentWidget())
        grab(model, out / file)
        model.close()
    eut = EutDialog(library, library.unit("LE9201.001"), parent=window)
    eut.resize(1000, 1000)
    eut.show()
    found = lisn_calibrations(library, "LE9201.001")
    if found:
        eut.use_lisn_calibration(*found[-1], 10.0)  # the oldest: the initial calibration, ± 10 %
    _scroll_to(eut.curve_card, eut.fields_holder.parentWidget().parentWidget())
    grab(eut, out / "137_eut_curva_propia.png")
    eut.close()
    mil = ProcedureRunner(library, library.procedures["lisn_mil461"], AutoOperator(), operator_name="Demo", seed=1, name="LISN MIL-STD-461G LE9204.001").run().record
    other = window._add_test_window(TestWindow(library, record=mil))
    other.tabs.setCurrentWidget(other.plots)
    grab(window, out / "138_lisn_mil_graficas.png")


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "capturas")
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="calelektra_")) / "biblioteca"
    shutil.copytree(EXAMPLE_LIBRARY, work, ignore=shutil.ignore_patterns("ensayos"))
    app = QApplication(sys.argv)
    apply_theme(app)
    library = Library.load(work)
    kit = library.equipment["KIT-N-01"]  # «caduca pronto» in the example: keep it so whatever the date
    kit.calibration.due = date.today() + timedelta(days=20)
    library.save_equipment(kit)
    low_frequency = library.equipment["VNA-BF-01"]  # the E5061B, for the current probes and their JIG (0.21)
    low_frequency.calibration.due = date.today() + timedelta(days=365)
    library.save_equipment(low_frequency)
    client = library.tests_folder / "2026" / "Cliente ACME"
    lisn = None
    records = []
    operators = {}
    for folder, name, template, today in (
        (client, "Cable 2,92 mm nº 2001", "cable_292_mascara", None),
        (client, "Cable 2,92 mm nº 3001", "cable_292_insertable", None),
        (client, "Cable N nº 1234", "cable_coaxial_n", None),
        (library.tests_folder / "2026" / "LISN", "LE9201.001 verificación anual", "lisn_cispr16", date(2026, 7, 15)),
        (client, "Pérdidas cable N nº 1234", "transmision_coaxial_n", None),
        (client, "Acoplador nº 9001", "acoplador_2_18ghz_20db", None),
        (client, "Acoplador ZGBDC35-93HP+ LE9302.001", "acoplador_0_9_9ghz_35db", None),
        (client, "Cable 2,92 mm nº 4001 (por fórmula)", "cable_292_formula", None),
        (client, "Cable SUCOFLEX_118_A nº 5001", "cable_sucoflex_118", None),
        (client, "Cable SUCOFLEX 526S LE2333.001", "cable_sucoflex_526s", None),
        (client, "Atenuador VAT-20A+ LE9401.001", "atenuador_vat_20a", None),
        (client, "Atenuador BW-S20W2+ LE9402.001", "atenuador_bw_s20w2", None),
        (client, "Sonda Pearson 110 LE9601.001", "sonda_pearson_110", None),
        (client, "Sonda Bergoz FCT-055-0.5 LE9603.001", "sonda_bergoz_fct", None),
        (client, "JIG NN-FF 1 GHz LE9501.001", "jig_nnff_1ghz", None),
        (client, "LPDA LE9701.001 (TAM)", "antena_lpda_tam_cispr", None),
        (client, "Bicónica LE9702.001 (SAM)", "antena_biconica_sam_cispr", None),
    ):
        operators[template] = AutoOperator()
        result = ProcedureRunner(
            library, library.procedures[template], operators[template], operator_name="Demo", seed=1, folder=folder, name=name, today=today,
        ).run()
        records.append(result.record)
        if template.startswith("lisn"):
            lisn = result.record
    workbook = probe_workbook(work.parent / "Condiciones_ambientales.xlsx", min(r.started for r in records), datetime.now() + timedelta(hours=1))
    for record in records:
        if "3001" not in record.title:  # this one keeps its uncertainty pending
            load_ambient_conditions(library, record, workbook)

    icon_sheet(out / "15_iconos_equipos.png")
    window = MainWindow(library)
    window.resize(1600, 980)
    window.show()
    window._library_changed()
    grab(window, out / "01_inicio.png")

    window.show_section("equipos")
    window.inventory.select("VNA-01")
    grab(window, out / "02_equipos_vna.png")
    window.inventory.select("CAB-PT-292-01")
    grab(window, out / "03_equipos_cable.png")
    window.inventory.select("CAB-PT-NMD-02")
    grab(window, out / "03b_equipos_cable_nmd.png")
    window.inventory.select("KIT-N-02")
    grab(window, out / "03c_equipos_kit_aa180.png")

    window.show_section("catalogo")
    window.catalog._select(("categoria", "vna"))
    grab(window, out / "04_catalogo_categoria_vna.png")
    window.catalog._select(("modelo", "cable_coaxial_292_hh"))
    grab(window, out / "05_catalogo_modelo_cable.png")
    model_dialog = ModelDialog(library, library.models["cable_coaxial_292_hh"], parent=window)
    model_dialog.show()
    scroll = model_dialog.fields_holder.parentWidget().parentWidget()
    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
    grab(model_dialog, out / "05b_modelo_especificaciones.png")
    model_dialog.close()

    window.show_section("setups")
    grab(window, out / "06_setups.png")
    editor = window.open_setup("cable_vna_292")
    editor.diagram.fit()
    editor.bottom_tabs.setCurrentIndex(0)
    grab(window, out / "10_setup_frecuencias.png")
    editor.bottom_tabs.setCurrentWidget(editor.checks)
    grab(window, out / "10b_setup_cable_vna_compatibilidad.png")
    editor.bottom_tabs.setCurrentWidget(editor.calibration_panel)
    grab(window, out / "11_setup_cable_vna_calibracion.png")
    listed = window.open_setup("cable_N_18G")
    listed.diagram.fit()
    listed.bottom_tabs.setCurrentIndex(0)
    grab(window, out / "11b_setup_lista_frecuencias.png")
    alarm = window.open_setup("cable_vna_N_alarma")
    alarm.diagram.fit()
    alarm.bottom_tabs.setCurrentWidget(alarm.checks)
    grab(window, out / "12_setup_conectores_alarma.png")
    for name in ("componente_292_tosm", "sac_nsa_3m", "lisn_impedancia_VNA-01", "acoplador_N_18G", "transmision_N_18G"):
        other = window.open_setup(name)
        other.diagram.fit()
        grab(window, out / f"13_setup_{name}.png")
    paths = window.open_setup("acoplador_N_18G")
    paths.diagram.fit()
    paths._role_clicked("P1-2")
    paths.bottom_tabs.setCurrentWidget(paths.checks)
    grab(window, out / "14_setup_camino_P1.png")
    transmission = window.open_setup("transmision_N_18G")
    transmission.diagram.fit()
    transmission.state_combo.setCurrentIndex(transmission.state_combo.findText("normalizacion"))
    transmission.bottom_tabs.setCurrentWidget(transmission.calibration_panel)
    grab(window, out / "14b_setup_transmision_normalizacion.png")

    window.show_section("procedimientos")
    window.procedures_view.reload(select="cable_292_mascara")
    grab(window, out / "07_plantilla_ensayo.png")
    scroll = window.procedures_view.editor.parentWidget().parentWidget()
    scroll.ensureWidgetVisible(window.procedures_view.editor.traces, 40, 240)  # power, IFBW, averaging and the smoothing table
    grab(window, out / "08_plantilla_trazas.png")
    scroll.verticalScrollBar().setValue(0)
    window.procedures_view.reload(select="acoplador_2_18ghz_20db")
    grab(window, out / "07b_plantilla_acoplador.png")
    window.procedures_view.reload(select="cable_292_formula")
    editor = window.procedures_view.editor
    scroll.ensureWidgetVisible(editor.cable_box)
    grab(window, out / "07c_plantilla_cable_formula.png")
    window.procedures_view.reload(select="cable_sucoflex_526s")
    scroll.ensureWidgetVisible(window.procedures_view.editor.report_card)
    grab(window, out / "07d_plantilla_certificado.png")
    scroll.verticalScrollBar().setValue(0)
    model_dialog = ModelDialog(library, library.models["cable_coaxial_292_hh_k"], parent=window)
    model_dialog.show()
    model_scroll = model_dialog.fields_holder.parentWidget().parentWidget()
    model_scroll.verticalScrollBar().setValue(model_scroll.verticalScrollBar().maximum())
    grab(model_dialog, out / "05c_modelo_cable_formula.png")
    model_dialog.close()
    model_dialog = ModelDialog(library, library.models["hs_sucoflex_118_a"], parent=window)
    model_dialog.show()
    grab(model_dialog, out / "05d_modelo_cable_hoja_datos_rf.png")
    model_scroll = model_dialog.fields_holder.parentWidget().parentWidget()
    model_scroll.verticalScrollBar().setValue(model_scroll.verticalScrollBar().maximum() // 2)
    grab(model_dialog, out / "05e_modelo_cable_hoja_datos_mecanica.png")
    model_dialog.close()

    dialog = LaunchTestDialog(library, "cable_292_mascara", client, parent=window)
    dialog.show()
    dialog.name.setText("Cable 2,92 mm nº 2001 (recalibración)")
    dialog._name_typed("")
    grab(dialog, out / "20_lanzar_ensayo.png")
    dialog.close()
    import_captures(window, library, records, client, out)
    service_captures(window, library, workbook, out)
    cable_captures(window, library, out)

    prompt = PromptDialog(
        PromptRequest(
            "Calibración UOSM — 1/7: Abierto (Open) en PR1",
            "Conecte el estándar Abierto (Open) hembra del kit «KIT-292-01» (2.92 mm Ideal Kit) en el plano PR1 "
            "(puerto P1 del VNA, 2,92 mm (K) macho).",
            image="open",
        ),
        window,
    )
    prompt.show()
    grab(prompt, out / "21_peticion_operador.png")
    prompt.close()
    prompt = PromptDialog(next(r for r in operators["cable_sucoflex_118"].requests if r.step == "medida"), window)
    prompt.show()
    grab(prompt, out / "21b_peticion_radio_curvatura.png")
    prompt.close()

    test = window._add_test_window(
        TestWindow(library, library.procedures["cable_292_mascara"], client, "Cable 2,92 mm nº 2001 (recalibración)", "Demo", automatic=True)
    )
    grab(window, out / "22_ensayo_listo.png")
    test.start()
    wait(test)
    test.tabs.setCurrentWidget(test.plots)
    grab(window, out / "23_ensayo_grafica.png")
    test.plot.mode.setCurrentIndex(test.plot.mode.findData("fase"))
    test.plot.plot.setXRange(0, 3e9)
    grab(window, out / "23b_ensayo_incertidumbre_fase.png")
    test.plot.mode.setCurrentIndex(test.plot.mode.findData("vswr_db"))
    test.plot.plot.getPlotItem().getViewBox().autoRange()
    grab(window, out / "23c_ensayo_vswr_magnitud.png")
    test.plot.mode.setCurrentIndex(test.plot.mode.findData("db"))
    test.plot.plot.getPlotItem().getViewBox().autoRange()
    test.tabs.setCurrentWidget(test.spec_table)
    grab(window, out / "24_ensayo_pasa_falla.png")
    test.tabs.setCurrentWidget(test.diagram)
    grab(window, out / "25_ensayo_hardware_setup.png")
    test.tabs.setCurrentWidget(test.results)
    grab(window, out / "26_ensayo_resultados.png")
    test.load_conditions(workbook)
    for box in window.findChildren(QMessageBox):
        grab(box, out / "26b_condiciones_cargadas.png")
        box.close()
    grab(window, out / "26c_ensayo_con_condiciones.png")

    window.show_section("ensayos")
    failed = next(r for r in library.tests() if r.verdict == "FALLA")
    window.tests_view.show_test(failed.folder)
    grab(window, out / "27_explorador_ensayos.png")
    pending = next(r for r in library.tests() if "3001" in r.title)
    window.tests_view.show_test(pending.folder)
    grab(window, out / "27b_explorador_incertidumbre_pendiente.png")
    coupler = next(r for r in library.tests() if r.template_id == "acoplador_2_18ghz_20db")
    coupler_window = window._add_test_window(TestWindow(library, record=coupler))
    coupler_window.tabs.setCurrentWidget(coupler_window.spec_table)
    grab(window, out / "27c_acoplador_pasa_falla.png")
    coupler_window.tabs.setCurrentWidget(coupler_window.plots)
    grab(window, out / "27d_acoplador_grafica.png")
    coupler_window.plot.mode.setCurrentIndex(coupler_window.plot.mode.findData("vswr_db"))
    grab(window, out / "27g_acoplador_vswr.png")
    # recalibration of the coupler: each pair of ports with its connections, in the request and in the setup tab
    pair_test = window._add_test_window(
        TestWindow(library, library.procedures["acoplador_2_18ghz_20db"], client, "Acoplador nº 9001 (recalibración)", "Demo", automatic=True)
    )
    pair = next(r for r in operators["acoplador_2_18ghz_20db"].requests if r.measurement == "In-Coupl. Fwd")
    prompt = PromptDialog(pair, window, pair_test.prompt_picture(pair))
    prompt.show()
    grab(prompt, out / "21c_peticion_par_acoplador.png")
    prompt.close()
    pair_test._prompted(pair)
    pair_test.tabs.setCurrentWidget(pair_test.diagram)
    pair_test.diagram.fit()
    grab(window, out / "25b_ensayo_par_acoplador.png")
    coupler_window.plot.mode.setCurrentIndex(coupler_window.plot.mode.findData("db"))
    window.show_section("ensayos")
    window.tests_view.show_test(coupler.folder)
    grab(window, out / "27f_explorador_acoplador.png")
    formula = next(r for r in library.tests() if r.template_id == "cable_292_formula")
    formula_window = window._add_test_window(TestWindow(library, record=formula))
    formula_window.tabs.setCurrentWidget(formula_window.plots)
    grab(window, out / "27h_cable_formula_grafica.png")
    formula_window.plot.mode.setCurrentIndex(formula_window.plot.mode.findData("vswr_db"))
    grab(window, out / "27i_cable_formula_vswr.png")
    formula_window.plot.mode.setCurrentIndex(formula_window.plot.mode.findData("db"))
    formula_window.tabs.setCurrentWidget(formula_window.spec_table)
    grab(window, out / "27j_cable_formula_pasa_falla.png")
    window._add_test_window(
        TestWindow(library, library.procedures["cable_sucoflex_118"], client, "Cable SUCOFLEX_118_A nº 5001 (recalibración)", "Demo", automatic=True)
    )
    grab(window, out / "27k_cable_retardo_comprobacion.png")
    delay = next(r for r in library.tests() if r.template_id == "cable_sucoflex_118")
    delay_window = window._add_test_window(TestWindow(library, record=delay))
    delay_window.tabs.setCurrentWidget(delay_window.results)
    table = delay_window.results
    last = max(row for row in range(table.rowCount()) if table.item(row, 0).text().startswith("retardo nominal"))
    table.scrollToItem(table.item(last, 0), QAbstractItemView.ScrollHint.PositionAtBottom)
    grab(window, out / "27l_cable_retardo_resultados.png")
    transmission_record = next(r for r in library.tests() if r.template_id == "transmision_coaxial_n")
    transmission_window = window._add_test_window(TestWindow(library, record=transmission_record))
    transmission_window.tabs.setCurrentWidget(transmission_window.results)
    grab(window, out / "27e_transmision_resultados.png")
    # the cable of the certificate: group delay in the chart, results by direction and the certificate
    certified = next(r for r in library.tests() if r.template_id == "cable_sucoflex_526s")
    certified_window = window._add_test_window(TestWindow(library, record=certified))
    certified_window.tabs.setCurrentWidget(certified_window.plots)
    certified_window.plot.mode.setCurrentIndex(certified_window.plot.mode.findData("retardo"))
    certified_window.plot.plot.getPlotItem().getViewBox().autoRange()
    grab(window, out / "33_cable_retardo_de_grupo.png")
    certified_window.plot.mode.setCurrentIndex(certified_window.plot.mode.findData("vswr_db"))
    certified_window.plot.plot.getPlotItem().getViewBox().autoRange()
    grab(window, out / "33b_cable_vswr_por_bandas.png")
    certified_window.plot.mode.setCurrentIndex(certified_window.plot.mode.findData("db"))
    certified_window.tabs.setCurrentWidget(certified_window.results)
    table = certified_window.results
    first = min(row for row in range(table.rowCount()) if table.item(row, 0).text().startswith("sentidos"))
    table.scrollToItem(table.item(first, 0), QAbstractItemView.ScrollHint.PositionAtTop)
    grab(window, out / "33c_cable_resultados_sentidos.png")
    certified_window.tabs.setCurrentWidget(certified_window.report_tables)
    grab(window, out / "33d_cable_tabla_fwd_rev.png")
    certificate_dialog = CertificateDialog(library, certified, window)
    certificate_dialog.show()
    grab(certificate_dialog, out / "34_certificado_dialogo.png")
    certificate_dialog.close()
    model_dialog = ModelDialog(library, library.models["hs_sucoflex_526s_35mm"], parent=window)
    model_dialog.show()
    model_scroll = model_dialog.fields_holder.parentWidget().parentWidget()
    model_scroll.verticalScrollBar().setValue(model_scroll.verticalScrollBar().maximum())
    grab(model_dialog, out / "05f_modelo_cable_vswr_por_bandas.png")
    bands = model_dialog.form.editors["vswr_conector_a"].edit_bands()
    grab(bands, out / "05g_tabla_bandas_vswr.png")
    bands.reject()
    model_dialog.close()
    lisn_window = window._add_test_window(TestWindow(library, record=lisn))
    lisn_window.tabs.setCurrentWidget(lisn_window.plots)
    grab(window, out / "28_lisn_impedancia.png")
    lisn_window.tabs.setCurrentWidget(lisn_window.results)
    lisn_window.results.scrollToBottom()
    grab(window, out / "29_resultados_incertidumbre.png")

    equipment_dialog = EquipmentDialog(library, library.equipment["VNA-01"], window)
    equipment_dialog.show()
    grab(equipment_dialog, out / "30_editar_equipo_vna.png")
    equipment_dialog.tabs.setCurrentIndex(1)
    grab(equipment_dialog, out / "30b_vna_incertidumbres.png")
    equipment_dialog.close()
    new_dialog = EquipmentDialog(library, parent=window, model_id="cable_coaxial_292_hh")
    new_dialog.show()
    grab(new_dialog, out / "31_nuevo_equipo_cable.png")
    new_dialog.close()

    s_dialog = SParameterDialog(library, library.equipment["CAB-PT-N-01"], window)
    s_dialog.show()
    grab(s_dialog, out / "32_parametros_s.png")
    kit_captures(library, window, out)
    attenuator_captures(window, library, out)
    attenuator_captures_20(window, library, out)
    probe_captures(window, library, out, operators, client)
    probe_form_captures(window, library, out)
    antenna_captures(window, library, out)
    lisn_captures(window, library, out, lisn)
    coupler_captures(window, library, out)  # the last: it makes the coupler of the example fail
    window.close()
    shutil.rmtree(work.parent, ignore_errors=True)


if __name__ == "__main__":
    main()
