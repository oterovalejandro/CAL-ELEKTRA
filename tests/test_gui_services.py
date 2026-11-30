"""GUI of the services: the EUT, their services, the launch in a service, the repetition and the report versions (offscreen)."""

from __future__ import annotations

import os
from datetime import date

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from conftest import TODAY, tph_workbook
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from calelektra.catalog.library import Library
from calelektra.gui.catalog_view import CatalogView
from calelektra.gui.certificate_dialog import CertificateDialog
from calelektra.gui.equipment_dialogs import GroupDialog
from calelektra.gui.field_form import FieldError
from calelektra.gui.main_window import SECTIONS, MainWindow
from calelektra.gui.services_view import EutDialog, NewServiceDialog, ServicesView
from calelektra.gui.test_window import LaunchTestDialog, TestWindow
from calelektra.procedures.record_uncertainty import load_ambient_conditions


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def wait_for(predicate, timeout_ms: int = 60_000) -> None:
    waited = 0
    while not predicate() and waited < timeout_ms:
        QTest.qWait(20)
        waited += 20
    assert predicate(), "tiempo de espera agotado"


def tree_texts(view: ServicesView) -> dict[str, list[str]]:
    tree = view.tree
    return {
        tree.topLevelItem(i).text(0): [tree.topLevelItem(i).child(j).text(0) for j in range(tree.topLevelItem(i).childCount())]
        for i in range(tree.topLevelItemCount())
    }


def test_the_services_section(qapp, library):
    assert ("servicios", "Servicios", "certificado") in SECTIONS
    view = ServicesView(library)
    texts = tree_texts(view)
    assert len(texts) == len(library.euts) and texts["LE2333.001  ·  Cable Sucoflex 526s 3.5mm-3.5mm"] == ["10/2026  ·  LE2333.001_2026_10"]
    view.select(("servicio", "LE2333.001_2026_10"))
    assert view.current_eut() is library.euts["LE2333.001"] and view.current_service() is library.services["LE2333.001_2026_10"]
    assert "Huber+Suhner · SF526S/11PC35/11PC35/2500mm" in view.eut_text.text() and "Plantillas de su grupo:</b> cable_sucoflex_526s" in view.eut_text.text()
    assert "<b>Estado:</b> Abierto" in view.service_text.text() and "LE2333.001_2026_10 · Cable Sucoflex 526s" in view.service_text.text()
    assert view.action_launch.isEnabled() and view.action_import.isEnabled() and not view.action_repeat.isEnabled()
    # search by reference, name, model or serial number
    view.search.setText("682138001")
    assert list(tree_texts(view)) == ["LE2333.001  ·  Cable Sucoflex 526s 3.5mm-3.5mm"]
    view.search.setText("")
    # an EUT without services: a service is opened by month
    view.select(("eut", "LE9101.005"))
    assert view.current_service() is None and not view.action_launch.isEnabled() and view.action_new_service.isEnabled()
    dialog = NewServiceDialog(library, library.euts["LE9101.005"])
    dialog.day.setDate(date(2026, 11, 20))
    assert "LE9101.005_2026_11" in dialog.reference.text() and dialog.accept_button.text() == "Abrir servicio"
    service = view.new_service(date(2026, 11, 20))
    assert service.reference == "LE9101.005_2026_11" and view.current_service().reference == service.reference
    again = NewServiceDialog(view.library, view.library.euts["LE9101.005"])
    again.day.setDate(date(2026, 11, 2))
    assert "ya existe" in again.reference.text() and again.accept_button.text() == "Abrir el existente"
    # closed: nothing more is launched in it
    assert view.close_service(confirm=False).status == "cerrado"
    assert not view.action_launch.isEnabled() and not view.action_close.isEnabled()
    view.close()


def test_the_eut_dialog(qapp, library):
    dialog = EutDialog(library)
    with pytest.raises(FieldError, match="Indique la referencia LE"):
        dialog.build()
    dialog.reference.setText("LE7777.001")
    with pytest.raises(FieldError, match="denominación"):
        dialog.build()
    dialog.name.setText("Cable de cliente")
    dialog.manufacturer.setText("HUBER+SUHNER")
    dialog.designation.setText("SUCOFLEX_118_A")
    dialog.serial.setText("SN-77")
    dialog.group.setCurrentIndex(dialog.group.findData("sucoflex_118"))
    # without a model, the EUT gives its connectors; the group gives what the family shares
    assert dialog.form.editors["rango_frecuencia"].inherited_text == "DC – 18 GHz"
    with pytest.raises(FieldError, match="Longitud, Conector extremo A, Conector extremo B"):
        dialog.build()
    dialog.model.setCurrentIndex(dialog.model.findData("hs_sucoflex_118_a"))
    assert dialog.form.editors["conector_a"].inherited_text is not None
    assert dialog.tolerances_card.isVisibleTo(dialog)
    with pytest.raises(FieldError, match="Longitud"):  # the only thing of the specification that is of each cable
        dialog.build()
    dialog.form.editors["longitud_m"].set_value(3)
    dialog.form.changed.emit()
    assert "Atenuación nominal a 1 GHz:</b> 0.471 dB" in dialog.nominal.text.text() and "12.900 ns" in dialog.nominal.text.text()
    dialog.il_tolerance.setValue(0.2)
    dialog.tolerances.delay_tolerance.setValue(0.5)
    dialog.tolerances.delay_unit.set_value("ns/ud")
    eut = dialog.build()
    assert (eut.id, eut.group_id, eut.model_id, eut.serial_number) == ("LE7777.001", "sucoflex_118", "hs_sucoflex_118_a", "SN-77")
    assert eut.cable_tolerances == {"perdidas_insercion_db": 0.2, "retardo_grupo": 0.5, "retardo_grupo_unidad": "ns/ud"}
    assert eut.values == {"longitud_m": 3.0}
    dialog._save()
    assert dialog.saved_id == "LE7777.001" and (library.services_folder / "LE7777.001" / "eut.yaml").is_file()
    reloaded = Library.load(library.root)
    assert reloaded.euts["LE7777.001"].cable_tolerances == {"perdidas_insercion_db": 0.2, "retardo_grupo": 0.5, "retardo_grupo_unidad": "ns/ud"} and "LE7777.001" not in reloaded.equipment
    # an existing reference cannot be used again; editing keeps it
    other = EutDialog(reloaded)
    other.reference.setText("LE2333.001")
    assert "Ya existe «LE2333.001»" in other.reference_note.text()
    edit = EutDialog(reloaded, reloaded.euts["LE7777.001"])
    assert edit.reference.isReadOnly() and edit.model.currentData() == "hs_sucoflex_118_a" and edit.il_tolerance.value() == pytest.approx(0.2) and edit.tolerances.delay_unit.value() == "ns/ud"


def test_groups_in_the_catalog_view(qapp, library):
    view = CatalogView(library)
    dialog = GroupDialog(library, library.groups["sucoflex_118"])
    data = dialog.build()
    assert data.id == "sucoflex_118" and data.connectors == ["N", "SMA", "3.5 mm"] and data.category == "cable_coaxial"
    view.close()


def test_launching_in_a_service(qapp, library):
    dialog = LaunchTestDialog(library, service="LE2333.001_2026_10")
    service = library.services["LE2333.001_2026_10"]
    assert dialog.current_service() is service and dialog.current_eut_id() == "LE2333.001" and not dialog.folders.isEnabled()
    assert [dialog.procedure.itemData(i) for i in range(dialog.procedure.count())] == ["cable_sucoflex_526s"]  # its group
    assert [dialog.setup.itemData(i) for i in range(dialog.setup.count())] == ["cable_35_nmd"]  # compatible with the EUT
    assert dialog.current_folder() == service.tests_folder
    issues = [dialog.issues.item(i).text() for i in range(dialog.issues.count())]
    assert any(text.startswith("No compatible: «") and "familias incompatibles" in text for text in issues)
    # without a service: every template, the folder chosen
    dialog.service.setCurrentIndex(0)
    assert dialog.current_service() is None and dialog.folders.isEnabled() and dialog.procedure.count() == len(library.procedures)
    dialog.close()


def test_repeating_and_reporting_in_a_service(qapp, library, tmp_path):
    service = library.services["LE2333.001_2026_10"]
    window = TestWindow(
        library, library.procedures["cable_sucoflex_526s"], service.tests_folder, "Ensayo del servicio", "prueba", True,
        today=TODAY, setup="cable_35_nmd", eut="LE2333.001", service=service,
    )
    assert f"<b>Servicio:</b> {service.reference}" in window.plan_label.text()
    window.start()
    wait_for(lambda: not window.running)
    record = window.record
    assert record.status == "completado" and record.folder.parent == service.tests_folder and record.service == service.reference
    load_ambient_conditions(library, record, tph_workbook(tmp_path / "tph.xlsx", record.started, record.finished))
    # the certificate: in the folder of the service, its first version
    dialog = CertificateDialog(library, record)
    assert dialog.reference.text() == service.reference
    assert dialog.path.text() == str(service.certificate_folder / f"{service.reference}.docx")
    assert dialog.version.text().startswith("Versión 1 del informe · servicio LE2333.001_2026_10")
    dialog.close()
    # the services view shows the test; it is repeated with its configuration
    main = MainWindow(library)
    view = main.services_view
    view.select(("servicio", service.reference))
    assert view.tests.rowCount() == 1 and view.tests.item(0, 0).text() == "Ensayo del servicio"
    view.tests.selectRow(0)
    assert view.action_repeat.isEnabled() and view.action_open.isEnabled()
    repeated = main.open_test_folder(record.folder)  # what «Repetir ensayo» does, without the operator
    repeated.automatic, repeated.today = True, TODAY  # in the month of the service (in another one: another service)
    repeated.start()
    wait_for(lambda: not repeated.running)
    assert repeated.record.id != record.id and repeated.record.folder.parent == service.tests_folder
    assert repeated.record.repetition == {"ensayo": record.id, "avisos": []}
    view.reload()
    assert view.tests.rowCount() == 2
    for item in (window, main):
        item.close()
