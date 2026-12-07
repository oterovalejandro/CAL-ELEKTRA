"""GUI of the import of measurement files: the dialog, the test window that imports and the actions (offscreen)."""

from __future__ import annotations

import os
from datetime import datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from conftest import TODAY
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from calelektra.gui.import_measurements import ImportMeasurementsDialog
from calelektra.gui.main_window import MainWindow
from calelektra.gui.test_window import TestWindow
from calelektra.procedures.engine import (
    IMPORT_STEPS,
    RUN_STEPS,
    STEPS,
    AutoOperator,
    ProcedureRunner,
)
from calelektra.procedures.importing import IMPORT_ALGORITHMS

MEASURED = datetime(2026, 10, 19, 10, 30)


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def wait_for(predicate, timeout_ms: int = 30_000) -> None:
    waited = 0
    while not predicate() and waited < timeout_ms:
        QTest.qWait(20)
        waited += 20
    assert predicate(), "tiempo de espera agotado"


def measured_files(library, template_id: str) -> dict:
    record = ProcedureRunner(library, library.procedures[template_id], AutoOperator(), today=TODAY, seed=1).run().record
    return {m["nombre"]: record.folder / m["fichero"] for m in record.measurements}


def rows(table) -> list[list[str]]:
    return [[table.item(r, c).text() for c in range(table.columnCount())] for r in range(table.rowCount())]


def test_the_import_dialog(qapp, library, tmp_path):
    files = measured_files(library, "acoplador_2_18ghz_20db")
    dialog = ImportMeasurementsDialog(library, "acoplador_2_18ghz_20db", library.tests_folder, measured=MEASURED)
    importable = sorted(p.name for p in library.procedures.values() if p.algorithm in IMPORT_ALGORITHMS)
    assert sorted(dialog.procedure.itemText(i) for i in range(dialog.procedure.count())) == importable
    assert not dialog.automatic.isVisibleTo(dialog) and dialog.accept_button.text() == "Importar medidas"
    assert [row[:2] for row in rows(dialog.table)] == [[f"Par {n}", "— sin fichero —"] for n in ("In – Out", "In – Coupl. Fwd", "Out – Coupl. Rev", "In – Coupl. Rev")]
    assert not dialog.accept_button.isEnabled() and "Falta el fichero de la medida del par In – Out" in dialog.status.text()
    # the files, assigned by the names of their ports
    assigned = dialog.add_files(list(files.values()))
    assert assigned == files and dialog.imports() == files
    table = rows(dialog.table)
    assert [row[1] for row in table] == [path.name for path in files.values()]
    assert table[0][2].startswith("2 puertos, 321 puntos, 2 GHz – 18 GHz · CAL-ELEKTRA,VNA-01")
    assert dialog.accept_button.isEnabled() and "Las medidas se importarán en un ensayo nuevo" in dialog.status.text()
    issues = [dialog.issues.item(i).text() for i in range(dialog.issues.count())]
    assert any("tienen datos simulados" in text for text in issues)
    # the time of the measurement: the one given, or that of the files (their «Fecha» comment: today)
    assert dialog.measured() == MEASURED and dialog.when_origin.text() == "Indicada por el operador"
    dialog.from_files.setChecked(True)
    assert dialog.measured() is None and dialog.when_origin.text().startswith("De los ficheros")
    assert dialog.measured_start().date() == datetime.now().date()
    # the calibrations are checked on that day: KIT-N-01 expired on 05/11/2026
    if datetime.now().date() > datetime(2026, 11, 5).date():
        assert not dialog.accept_button.isEnabled() and "KIT-N-01" in dialog.status.text()
    dialog.from_files.setChecked(False)
    dialog.when.setDateTime(MEASURED)
    assert dialog.accept_button.isEnabled()
    # one file without the names of its ports: to the selected row; another template keeps nothing of these
    dialog.remove_file()  # no row selected
    dialog.table.selectRow(1)
    dialog.remove_file()
    assert "In-Coupl. Fwd" not in dialog.imports() and not dialog.accept_button.isEnabled()
    other = tmp_path / "medida.s2p"
    other.write_bytes(files["In-Coupl. Fwd"].read_bytes())
    assert dialog.add_files([other]) == {"In-Coupl. Fwd": other}
    dialog.procedure.setCurrentIndex(dialog.procedure.findData("cable_coaxial_n"))
    assert [row[0] for row in rows(dialog.table)] == ["Medida del EUT"] and dialog.imports() == {}
    dialog.add_files([files["In-Out"]])
    assert dialog.imports() == {"DUT": files["In-Out"]}
    dialog.close()


def test_importing_in_the_test_window(qapp, library):
    files = measured_files(library, "cable_coaxial_n")
    procedure = library.procedures["cable_coaxial_n"]
    window = TestWindow(library, procedure, library.tests_folder, "Cable importado", "prueba", imports=files, measured=MEASURED)
    steps = [window.steps.item(i).text() for i in range(window.steps.count())]
    assert steps == [STEPS[key] for key in IMPORT_STEPS] and window.start_button.text() == "Importar y postprocesar"
    assert window.badge.text() == "Listo para importar" and window.start_button.isEnabled()
    chips = [window.chips.itemAt(i).widget().text() for i in range(window.chips.count())]
    assert chips == ["MEDIDA IMPORTADA"]
    window.start()
    wait_for(lambda: not window.running)
    record = window.record
    assert record.status == "completado" and record.imported and record.verdict == "PASA"
    assert all(window.step_items[key].text().startswith(STEPS[key]) for key in IMPORT_STEPS)
    assert window.progress.value() == 1000 and window.start_button.text() == "Repetir importación"
    chips = [window.chips.itemAt(i).widget().text() for i in range(window.chips.count())]
    assert "MEDIDA IMPORTADA" in chips and "SIMULADO" in chips
    results = {window.results.item(r, 0).text(): window.results.item(r, 1).text() for r in range(window.results.rowCount())}
    assert results["Fichero importado"].startswith(f"{files['DUT'].name} → importados/{files['DUT'].name}, SHA-256 ")
    assert results["Hora de la medida"] == "19/10/2026 10:30:00, indicada por el operador"
    assert results["Calibración"].endswith("(declarada por la plantilla y su hardware setup (medida importada: CAL-ELEKTRA no la ha hecho))")
    assert "Medidas importadas:" in window.plan_label.text() and set(window.plot.datasets) == {"DUT"}
    assert window.save_button.isEnabled() and window.certificate_button.isEnabled()
    # repeated: imported again from the copies kept with the test
    first = record
    window.start()
    wait_for(lambda: not window.running)
    assert window.record.id != first.id and window.record.title == "Cable importado (repetición)"
    assert window.record.started == MEASURED and window.record.results == first.results
    # an imported test opened again keeps its flow; a measured one, the flow of a measurement
    opened = TestWindow(library, record=library.load_test(first.folder))
    assert opened.flow == IMPORT_STEPS and opened.start_button.text() == "Repetir importación"
    measured = TestWindow(library, record=library.load_test(next(iter(files.values())).parent))
    assert measured.flow == RUN_STEPS and measured.start_button.text() == "Repetir ensayo"
    for test in (window, opened, measured):
        test.close()


def test_the_import_actions(qapp, library):
    window = MainWindow(library)
    window.show()
    qapp.processEvents()
    menu = next(action.menu() for action in window.menuBar().actions() if action.text() == "&Ensayo")
    assert "Importar medidas…" in [action.text() for action in menu.actions()]
    assert window.tests_view.action_import in window.tests_view.ribbon_actions()
    view = window.procedures_view
    assert view.action_import in view.ribbon_actions()
    view.reload("lisn_cispr16")
    view._update_actions()
    assert view.action_import.isEnabled()
    opened = []
    window.import_measurements = lambda **kwargs: opened.append(kwargs)  # the dialog is modal: only the call
    view.action_import.trigger()
    window.tests_view.action_import.trigger()
    assert opened[0] == {"procedure_id": "lisn_cispr16"} and list(opened[1]) == ["folder"]
    window.close()
