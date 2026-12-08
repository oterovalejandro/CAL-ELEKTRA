"""Directional couplers in 0.17 (docs/20): bands kept up to their frequency, the specification of a model in one table,
the own tolerances of an equipment and their comment, the comments of the uncertainty, the certificate of a failed
test without ambient conditions, the directivity chart and the export of the specifications."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest
import yaml
from conftest import TODAY, tph_workbook
from PySide6.QtWidgets import QApplication

from calelektra.catalog.specifications import SPECIFICATION_FORMAT, export_specifications, specifications_document
from calelektra.core.bands import BandValues
from calelektra.gui.certificate_dialog import CertificateDialog
from calelektra.gui.coupler_spec import CouplerSpecTable, same_values, specification_rows
from calelektra.gui.equipment_dialogs import ModelDialog
from calelektra.gui.plots import CouplerPlots
from calelektra.gui.services_view import EutDialog
from calelektra.procedures.conformity import limitation_comment, uncertainty_comment
from calelektra.procedures.coupler import CouplerSpecification
from calelektra.procedures.coupler_report import coupler_results
from calelektra.procedures.engine import AutoOperator, ProcedureRunner
from calelektra.procedures.limitations import UsageLimitation
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate

TEMPLATE = "acoplador_0_9_9ghz_35db"
TOLERANCE = (
    "Para la evaluación del cumplimiento de los criterios de aceptación, en el rango de frecuencia de 1.05 GHz a 9 GHz, se ha "
    "tenido en cuenta una tolerancia de 30 dB mínimo sobre el acoplamiento, distinta a la declarada por el fabricante."
)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def run(library, template=None, ambient=None):
    procedure = template or library.procedures[TEMPLATE]
    record = ProcedureRunner(library, procedure, AutoOperator(), today=TODAY, seed=1).run().record
    if ambient is not None:
        load_ambient_conditions(library, record, tph_workbook(ambient / "tph.xlsx", record.started, record.finished))
    return record


def test_bands_are_kept_up_to_their_frequency():
    # the rule of 0.15 again (0.17): a value declared at a frequency holds from the previous one up to it
    bands = BandValues.parse("0,2 hasta 900 MHz; 0,25 hasta 6 GHz; 0,3 hasta 9 GHz")
    assert list(bands.at([0.9e9, 1e9, 6e9, 6.1e9, 9e9, 9.1e9])[:5]) == [0.2, 0.25, 0.25, 0.3, 0.3] and np.isnan(bands.at([9.1e9])[0])
    with pytest.raises(ValueError):
        BandValues.parse([{"en": "900 MHz", "valor": 0.2}])  # the values at single frequencies of 0.16 are gone
    # a band without value: the manufacturer does not declare it there
    gap = BandValues.parse("— hasta 1 GHz; 1,43 hasta 6 GHz; 1,5 hasta 9 GHz")
    assert np.isnan(gap.at([0.5e9])[0]) and gap.at([2e9])[0] == 1.43
    assert gap.to_yaml()[0] == {"hasta": "1 GHz", "valor": None} and str(gap).startswith("— hasta 1 GHz")
    with pytest.raises(ValueError, match="ninguna banda tiene valor"):
        BandValues.parse("— hasta 1 GHz")


def test_the_specification_of_a_model_in_one_table(qapp, library):
    model = library.models["zgbdc35_93hp"]
    rows = specification_rows(model.values)
    assert [upper for upper, _ in rows] == [0.9e9, 1.05e9, 3e9, 6e9, 8e9, 9e9]  # the edges of every value
    assert [cells["acoplamiento_min_db"] for _, cells in rows] == [33, 33, 31, 31, 31, 31]
    table = CouplerSpecTable({key: library.categories["acoplador"].fields[key] for key in ("acoplamiento_min_db", "vswr_acoplados_max")})
    table.keys = ["acoplamiento_min_db", "perdidas_insercion_max_db", "vswr_linea_principal_max", "vswr_acoplados_max"]
    table.table.setColumnCount(2 + len(table.keys))
    table.load(model.values)
    values = table.values()
    assert values["vswr_linea_principal_max"] == 1.4985  # the same in every band: one number
    assert same_values(values["acoplamiento_min_db"], model.values["acoplamiento_min_db"])
    assert values["perdidas_insercion_max_db"] == [{"hasta": "900 MHz", "valor": 0.2}, {"hasta": "6 GHz", "valor": 0.25}, {"hasta": "9 GHz", "valor": 0.3}]
    table.set_cell(0, "vswr_acoplados_max", "0,9")  # below the minimum of its field
    with pytest.raises(Exception, match="VSWR máximo de las líneas acopladas"):
        table.values()


def test_the_dialog_of_a_coupler_model(qapp, library, tmp_path):
    model = library.models["zgbdc35_93hp"]
    dialog = ModelDialog(library, model)
    # a coupler: its specification by bands in a table; no S-parameter specifications, no state, no variant
    assert dialog.coupler_card.isVisibleTo(dialog) and not dialog.specs_card.isVisibleTo(dialog)
    assert not dialog.identity_form.isRowVisible(dialog.variant) and not dialog.identity_form.isRowVisible(dialog.status)
    assert "acoplamiento_min_db" not in dialog.form.editors and dialog.coupler_table.table.rowCount() == 6
    assert same_values(dialog.build().values["directividad_min_db"], model.values["directividad_min_db"])
    dialog.coupler_table.set_cell(5, "directividad_min_db", "9")  # 8 dB → 9 dB from 8 to 9 GHz
    built = dialog.build()
    assert built.values["directividad_min_db"][-1] == {"hasta": "9 GHz", "valor": 9.0} and built.s_specifications == []
    assert built.values["vswr_linea_principal_max"] == 1.4985 and built.values["conector_entrada"] == model.values["conector_entrada"]
    # its specifications, to a YAML file: the RF part in the format of the files of the laboratory (0.18)
    path = dialog.export_specifications(tmp_path / "zgbdc.yaml")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["formato"] == SPECIFICATION_FORMAT and data["modelo"] == "zgbdc35_93hp" and data["categoria"] == "acoplador"
    assert data["directividad"][-1] == {"f_mhz": [8000, 9000], "min": 9.0} and "especificaciones" not in data
    assert data["rango_mhz"] == [900, 9000] and data["origen"]["rango_frecuencia"] == "grupo"
    assert data["origen"]["acoplamiento_nominal_db"] == "modelo" and data["origen"]["acoplamiento_min_db"] == "modelo"
    # a model of another category keeps its S-parameter specifications, its variant and its state
    cable = ModelDialog(library, library.models["cable_coaxial_n"])
    assert cable.specs_card.isVisibleTo(cable) and not cable.coupler_card.isVisibleTo(cable)
    assert cable.identity_form.isRowVisible(cable.variant)
    # the specifications of a cable of the inventory: its own, those of its model and its group
    document = specifications_document(library, library.equipment["CAB-PT-N-01"], date(2026, 12, 7))
    assert document["equipo"] == "CAB-PT-N-01" and document["exportado"] == "2026-12-07" and "especificaciones" not in document
    # in the format of the files of the laboratory, as every category since 0.20
    assert document["dispositivo"] and document["tolerancia_db"] == 0.0 and document["origen"]


def test_own_tolerances_of_a_coupler_and_their_comment(qapp, library, tmp_path):
    eut = library.euts["LE9302.001"]
    dialog = EutDialog(library, eut)
    spec = dialog.coupler_spec
    # the RF parameters of its model, to see; its own tolerances, if wanted
    assert spec is not None and spec.model_table.table.rowCount() == 6 and not spec.own.isChecked()
    assert spec.model_table.cell(2, "acoplamiento_min_db") == "31" and not spec.own_table.isVisibleTo(dialog)
    assert all(value is None for value in spec.values().values())
    spec.own.setChecked(True)
    assert spec.own_table.cell(2, "acoplamiento_min_db") == "31"  # starts from those of the model
    for row in range(2, 6):
        spec.own_table.set_cell(row, "acoplamiento_min_db", "30")  # 30 dB instead of 31 dB from 1.05 to 9 GHz
    built = dialog.build()
    assert built.values["acoplamiento_min_db"] == [{"hasta": "1.05 GHz", "valor": 33.0}, {"hasta": "9 GHz", "valor": 30.0}]
    assert "directividad_min_db" not in built.values  # the same as the model: not kept
    library.save_eut(built)
    assert EutDialog(library, library.euts["LE9302.001"]).coupler_spec.own.isChecked()
    # the test is evaluated with them; the record keeps those of the manufacturer
    record = run(library, ambient=tmp_path)
    spec = CouplerSpecification.from_record(record.nominal_values)
    assert spec.coupling_min.values == [33.0, 30.0] and spec.origin["acoplamiento_min_db"] == "equipo"
    assert record.nominal_values["fabricante"]["acoplamiento_min_db"][-1] == {"hasta": "9 GHz", "valor": 31}
    _, certificate = generate_certificate(library, record, report_date=date(2026, 12, 7))
    context = certificate.context
    assert context["comentarios"][0] == TOLERANCE
    criteria = {item["nombre"]: item["lineas"] for item in context["criterios"]}
    assert "31 dB mínimo en el rango 1050 MHz a 9000 MHz" in criteria["Acoplamiento"]  # those declared by the manufacturer
    assert context["secundaria"][-1]["limite_acoplamiento"] == "-30.0, -37.0 dB"  # the tables: those evaluated


def test_criteria_of_the_eut_and_the_uncertainty(library, tmp_path):
    """Criteria of the EUT other than its model: a comment; a value that passes only without U: another."""
    eut = library.euts["LE9302.001"].model_copy(deep=True)
    eut.values["perdidas_insercion_max_db"] = 0.12  # the simulated coupler: 70 % of it
    library.save_eut(eut)
    record = run(library, ambient=tmp_path)
    assert record.verdict == "PASA" and record.nominal_values["origen"]["perdidas_insercion_max_db"] == "equipo"
    results = coupler_results(record)
    il = results.traces["il_fwd"]
    margin = il.values + 0.12  # IL in the sign of S21: ≥ −0.12 dB
    assert (margin >= 0).all() and ((margin - il.uncertainty) < 0).any()  # it would fail with the uncertainty
    _, certificate = generate_certificate(library, record, report_date=date(2026, 12, 7))
    comments = certificate.context["comentarios"]
    assert any(c.startswith("Para la evaluación") and "0.12 dB máximo sobre la pérdida de inserción" in c for c in comments)
    assert (
        "No se tiene en cuenta la incertidumbre en la evaluación del cumplimiento de los criterios de aceptación de la pérdida de inserción."
        in comments
    )
    assert uncertainty_comment(["Acoplamiento", "Directividad"]).endswith("del acoplamiento y de la directividad.")
    assert limitation_comment([UsageLimitation(kind="rango_frecuencia", span=["1 GHz", "8 GHz"])], "vna_acoplador").endswith(
        "su uso queda restringido a: el rango de frecuencias de 1 GHz a 8 GHz."
    )


def test_certificate_of_a_failed_coupler_without_ambient_conditions(qapp, library):
    eut = library.euts["LE9302.001"].model_copy(deep=True)
    eut.values["acoplamiento_min_db"] = 36  # the simulated coupler: 35 dB
    library.save_eut(eut)
    record = run(library)
    assert record.verdict == "FALLA" and record.conditions.get("estado") != "cargadas"
    dialog = CertificateDialog(library, record)  # the dialog of a coupler (it failed with the tables of a cable)
    assert dialog.certificate.context["resultado_final"] == "FALLA" and dialog.conditions_button.isVisibleTo(dialog) is not None
    assert any("Faltan las condiciones ambientales" in warning for warning in dialog.certificate.warnings)
    path = dialog.generate()
    assert path is not None and path.is_file() and dialog.certificate.context["ambiente"]["temperatura"]["min"] == "—"


def test_the_directivity_chart(qapp, library):
    record = run(library)
    results = coupler_results(record)
    plots = CouplerPlots()
    for name, s in [(m["nombre"], None) for m in record.measurements]:
        from calelektra.core.touchstone import read_touchstone

        data = read_touchstone(record.folder / next(m["fichero"] for m in record.measurements if m["nombre"] == name))
        plots.set_data(name, data.frequencies, data.s)
    plots.set_nominal_values(results.spec)
    [trace] = plots.directivity_traces()
    assert trace.label == "Directividad" and np.allclose(trace.values, results.traces["dir"].values)
    lines = plots.directivity_lines(False)
    assert lines and lines[0].label == "Espec. directividad mín." and np.nanmax(lines[0].values) == 22
    assert plots.directivity.isVisibleTo(plots)


def test_export_the_specifications_of_an_eut(library, tmp_path):
    eut = library.euts["LE9302.001"]
    path = export_specifications(library, eut, tmp_path / "eut.yaml", date(2026, 12, 7))
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["equipo"] == "LE9302.001" and data["fabricante"] == "Mini-Circuits" and data["designacion"] == "ZGBDC35-93HP+"
    assert data["origen"]["vswr_acoplados_max"] == "modelo" and "conector_entrada" not in data["origen"]
    assert data["vswr_puertos_acoplados"] == [{"f_mhz": [900, 6000], "max": 1.4326}, {"f_mhz": [6000, 9000], "max": 1.4985}]
