"""Directional couplers in 0.18 (docs/20): the coupling as minimum and maximum or nominal ± tolerance, the additional
tolerances of the template, couplers without group, the file of specifications of the laboratory and the display
smoothing per line (RL, TL)."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest
import yaml
from conftest import TODAY
from PySide6.QtWidgets import QApplication

from calelektra.catalog.model import Eut
from calelektra.catalog.specifications import coupler_values_from_rf, export_specifications
from calelektra.core.frequency import FrequencyRange
from calelektra.gui.coupler_spec import CouplerSpecTable
from calelektra.gui.equipment_dialogs import ModelDialog
from calelektra.gui.plots import CouplerPlots, SParameterPlot, pair_line
from calelektra.gui.procedures_view import ProceduresView
from calelektra.gui.template_widgets import TraceEditor
from calelektra.procedures.conformity import tolerance_comments
from calelektra.procedures.coupler import CouplerSpecification, coupler_tolerances
from calelektra.procedures.engine import prepare_run
from calelektra.procedures.model import ProcedureTemplate, SweepSettings

LABORATORY_FILE = """
dispositivo: "Acoplador de prueba"
rango_mhz: [900, 9000]
tolerancia_db: 0.0
acoplamiento:
  - {f_mhz: [900, 1050], min: 33.0, max: 37.5}
  - {f_mhz: [1050, 8000], min: 31.0, max: 37.5}
  - {f_mhz: [8000, 9000], min: 31.0, max: 37.0}
perdida_insercion:
  - {f_mhz: [900, 3450], max: 0.20}
  - {f_mhz: [3450, 7500], max: 0.25}
  - {f_mhz: [7500, 9000], max: 0.30}
directividad:
  - {f_mhz: [900, 1950], min: 22.0}
  - {f_mhz: [2500, 9000], min: 14.0}
vswr_linea_principal:
  - {f_mhz: [900, 9000], max: 1.4985}
vswr_puertos_acoplados:
  - {f_mhz: [900, 6000], max: 1.4326}
  - {f_mhz: [6000, 9000], max: 1.4985}
"""


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_the_coupling_as_minimum_and_maximum_or_as_nominal_and_tolerance(qapp, library):
    table = CouplerSpecTable({key: spec for key, spec in library.categories["acoplador"].fields.items()})
    table.load(library.models["acoplador_n_20db"].values)
    columns = {key: table.table.isColumnHidden(2 + index) for index, key in enumerate(table.keys)}
    assert table.mode == "nominal" and table.nominal.text() == "20"
    assert columns["acoplamiento_min_db"] and columns["acoplamiento_max_db"] and not columns["tolerancia_acoplamiento_db"]
    values = table.values()
    assert values["acoplamiento_nominal_db"] == 20 and values["tolerancia_acoplamiento_db"] == 1
    assert values["acoplamiento_min_db"] is None and values["acoplamiento_max_db"] is None
    table.nominal.setText("")
    with pytest.raises(Exception, match="hace falta el acoplamiento nominal"):
        table.values()
    # minimum and maximum: the tolerance is not kept
    table.set_mode("minmax")
    table.set_cell(0, "acoplamiento_min_db", "19")
    table.set_cell(0, "acoplamiento_max_db", "21")
    values = table.values()
    assert (values["acoplamiento_min_db"], values["acoplamiento_max_db"], values["tolerancia_acoplamiento_db"]) == (19, 21, None)
    assert table.table.isColumnHidden(2 + table.keys.index("tolerancia_acoplamiento_db"))
    assert "líneas acopladas" in table.table.horizontalHeaderItem(2 + table.keys.index("vswr_acoplados_max")).text()


def test_the_template_only_adds_tolerances_on_the_extreme_values():
    fields = {"acoplamiento_nominal_db": 20, "tolerancia_acoplamiento_db": 1, "perdidas_insercion_max_db": 1.2, "directividad_min_db": 12,
              "vswr_linea_principal_max": 1.5, "vswr_acoplados_max": 1.4}  # fmt: skip
    tolerances = {"perdida_insercion_db": 0.1, "acoplamiento_db": 0.5, "directividad_db": 2, "vswr_pct": 10}
    spec = CouplerSpecification.from_fields(fields, tolerances, FrequencyRange(2e9, 18e9))
    limits = {key: float(values[0]) for key, values in spec.limits(np.array([5e9])).items()}
    assert limits["cpl_low"] == pytest.approx(-21.5) and limits["cpl_high"] == pytest.approx(-18.5)  # 20 ± 1, ± 0.5 more
    assert limits["il_low"] == pytest.approx(-1.3) and limits["dir_low"] == pytest.approx(10)
    assert limits["iso_high"] == pytest.approx(-(19 + 12 - 0.5 - 2))  # coupling + directivity: both tolerances
    assert limits["vswr_main"] == pytest.approx(1.65) and limits["vswr_coupled"] == pytest.approx(1.54)
    record = spec.to_record()
    assert record["tolerancias_adicionales"] == tolerances and CouplerSpecification.from_record(record).tolerances == tolerances
    assert dict(spec.criteria_lines())["Tolerancias adicionales"] == [
        "0.1 dB sobre la pérdida de inserción", "0.5 dB sobre el acoplamiento", "2 dB sobre la directividad", "10 % sobre el VSWR",
    ]  # fmt: skip
    spec.manufacturer = dict(fields)
    comments = tolerance_comments(spec)
    assert len(comments) == 4 and comments[3].endswith("una tolerancia de 10 % sobre el VSWR, distinta a la declarada por el fabricante.")
    # the single tolerance of 0.16 – 0.17: on the coupling and the insertion loss (so on the isolation too)
    assert coupler_tolerances({"tolerancia_adicional_db": 0.3}) == {"perdida_insercion_db": 0.3, "acoplamiento_db": 0.3, "directividad_db": 0.0, "vswr_pct": 0.0}


def test_the_card_of_the_template_and_the_values_of_before(qapp, library):
    template = library.procedures["acoplador_0_9_9ghz_35db"].model_copy(deep=True)
    template.coupler_criteria = {"directividad_min_db": 40, "tolerancia_adicional_db": 0.2}  # a template of 0.17
    library.procedures["acoplador_0_9_9ghz_35db"] = template
    plan = prepare_run(library, template, TODAY)
    assert any(i.code == "ensayo.criterios" and "directividad_min_db" in i.message for i in plan.issues)
    assert plan.coupler_spec.directivity_min.values[0] == 22  # that of the model
    view = ProceduresView(library)
    view.reload(select="acoplador_0_9_9ghz_35db")
    editor = view.editor
    assert set(editor.coupler_tolerances) == {"perdida_insercion_db", "acoplamiento_db", "directividad_db", "vswr_pct"}
    assert editor.coupler_tolerances["acoplamiento_db"].value() == pytest.approx(0.2)
    editor.refresh_check()
    assert "ya no se usan" in editor.coupler_info.text()
    editor.coupler_tolerances["vswr_pct"].setValue(5)
    built = editor.build().coupler_criteria
    assert built == {"tolerancias_adicionales": {"perdida_insercion_db": 0.2, "acoplamiento_db": 0.2, "vswr_pct": 5.0}}


def test_a_coupler_without_group(qapp, library):
    model = library.models["zgbdc35_93hp"].model_copy(deep=True)
    model.group_id = None
    model.values["rango_frecuencia"] = ["900 MHz", "9 GHz"]
    library.models[model.id] = model
    dialog = ModelDialog(library, model)
    assert dialog.group.currentData() is None and "rango_frecuencia" in dialog.form.editors  # it gives its range
    assert dialog.build().group_id is None
    eut = Eut.model_validate({"referencia": "LE9399.001", "denominacion": "Acoplador", "modelo_catalogo": model.id})
    library.euts[eut.id] = eut
    assert library.category_id_of(eut) == "acoplador" and library.group_of(eut) is None
    assert library.field(eut, "acoplamiento_nominal_db") == 35
    plan = prepare_run(library, library.procedures["acoplador_0_9_9ghz_35db"], TODAY, eut=eut.id)
    assert plan.dut.id == eut.id and plan.coupler_spec is not None
    assert any(i.code == "ensayo.grupo" and "no es de ningún grupo" in i.message for i in plan.issues)
    # the template editor offers it with the EUT of the group of the template
    from calelektra.gui.procedures_view import ProcedureEditor

    editor = ProcedureEditor(library)
    editor.load(library.procedures["acoplador_0_9_9ghz_35db"])
    assert editor.eut.findData(eut.id) >= 0 and editor.eut.findData("LE9302.001") >= 0 and editor.eut.findData("LE9301.001") < 0


def test_the_file_of_specifications_of_the_laboratory(library, tmp_path):
    path = export_specifications(library, library.models["zgbdc35_93hp"], tmp_path / "zgbdc.yaml", date(2026, 12, 7))
    text = path.read_text(encoding="utf-8")
    assert 'dispositivo: "Mini-Circuits ZGBDC35-93HP+"' in text and "rango_mhz: [900, 9000]" in text
    assert "  - {f_mhz: [900, 1050], min: 33.0, max: 37.5}" in text and "  - {f_mhz: [6000, 9000], max: 0.3}" in text
    assert "vswr_puertos_acoplados:\n  - {f_mhz: [900, 6000], max: 1.4326}" in text
    data = yaml.safe_load(text)
    assert data["perdida_insercion"][0] == {"f_mhz": [900, 900], "max": 0.2}  # a band that only reaches the start
    # read back: the same values as the model
    values = coupler_values_from_rf(data)
    model = library.models["zgbdc35_93hp"].values
    for key in ("acoplamiento_min_db", "acoplamiento_max_db", "perdidas_insercion_max_db", "directividad_min_db", "vswr_acoplados_max"):
        assert CouplerSpecification.from_fields({key: values[key]}).limits(np.array([1e9]))  # valid
        assert BandsEqual(values[key], model[key]), key
    # a file of the laboratory: its bands up to their end, a gap without value
    other = coupler_values_from_rf(yaml.safe_load(LABORATORY_FILE))
    assert other["perdidas_insercion_max_db"][0] == {"hasta": "3.45 GHz", "valor": 0.2}
    assert other["directividad_min_db"][1] == {"hasta": "2.5 GHz", "valor": None}  # not declared from 1.95 to 2.5 GHz
    assert other["vswr_linea_principal_max"] == 1.4985 and other["rango_frecuencia"] == ["900 MHz", "9 GHz"]
    with pytest.raises(ValueError, match="no tiene especificaciones"):
        coupler_values_from_rf({"dispositivo": "x"})


def BandsEqual(a, b) -> bool:  # noqa: N802
    from calelektra.gui.coupler_spec import same_values

    return same_values(a, b)


def test_the_model_imports_a_file_of_the_laboratory(qapp, library, tmp_path):
    path = tmp_path / "lab.yaml"
    path.write_text(LABORATORY_FILE, encoding="utf-8")
    dialog = ModelDialog(library, library.models["zgbdc35_93hp"])
    assert dialog.import_specifications(path)
    values = dialog.build().values
    assert values["perdidas_insercion_max_db"][0] == {"hasta": "3.45 GHz", "valor": 0.2} and values["vswr_linea_principal_max"] == 1.4985


def test_the_smoothing_per_line(qapp, library):
    # a template of before 0.18: per S-parameter → per line, RL and TL
    old = SweepSettings.model_validate({"suavizado_pct": 0, "por_traza": True, "trazas": {"S11": {"suavizado_pct": 2}, "S21": {"suavizado_pct": 1}}})
    old.adopt_legacy("vna_acoplador")
    assert {line: (s.rl_pct, s.tl_pct) for line, s in old.lines.items()} == {"principal": (2, 1), "acoplamiento": (2, 1), "aislamiento": (2, 1)}
    template = ProcedureTemplate.model_validate({**library.procedures["cable_292_mascara"].to_yaml_dict()})
    assert template.sweep.smoothing(template.traces) == {"S11": 1.0, "S22": 1.0}
    assert "trazas" not in template.to_yaml_dict()["barrido"] and "por_traza" not in template.to_yaml_dict()["barrido"]
    # the editor: a row per line of a coupler, RL and TL; the smoothing can be turned off
    editor = TraceEditor()
    editor.set_algorithm("vna_acoplador")
    assert [editor.table.verticalHeaderItem(row).text() for row in range(editor.table.rowCount())] == [
        "Línea principal", "Líneas de acoplamiento", "Aislamiento",
    ]  # fmt: skip
    editor.load(SweepSettings(ifbw="1 kHz", suavizado_lineas={"aislamiento": {"rl_pct": 0, "tl_pct": 3}}))
    editor.table.item(0, 0).setText("2")
    values = editor.values()
    assert values["suavizado_lineas"] == {"principal": {"rl_pct": 2.0, "tl_pct": 0.0}, "aislamiento": {"rl_pct": 0.0, "tl_pct": 3.0}}
    editor.enabled.setChecked(False)
    assert editor.values()["suavizado_activo"] is False and not editor.table.isEnabled()
    editor.set_algorithm("vna_transmision")
    assert editor.table.rowCount() == 1 and editor.table.isColumnHidden(0) and not editor.table.isColumnHidden(1)
    # the coupler chart: the reflections with the RL of the line of their measurement, the transmissions with its TL
    assert (pair_line("In-Out"), pair_line("Out-Coupl. Rev"), pair_line("In-Coupl. Rev")) == ("principal", "acoplamiento", "aislamiento")
    plots = CouplerPlots()
    f = np.linspace(1e9, 2e9, 401)
    s = np.zeros((401, 2, 2), dtype=complex)
    s[:, 0, 0] = 0.1 * (1 + 0.5 * np.sin(np.arange(401)))
    s[:, 1, 0] = 0.9
    plots.set_data("In-Out", f, s)
    plots.set_smoothing({"principal": (0.0, 0.0)}, fixed=False)  # off: the VSWR as measured
    [trace] = plots.reflection_traces("vswr_db")[:1]
    assert np.allclose(trace.values, (1 + np.abs(s[:, 0, 0])) / (1 - np.abs(s[:, 0, 0])))
    plots.set_smoothing({"principal": (0.0, 0.0)}, fixed=True)
    assert not np.allclose(plots.reflection_traces("vswr_db")[0].values, trace.values)  # 1 % as the laboratory
    plot = SParameterPlot(result=True)
    plot.set_smoothing({}, fixed=False)
    assert plot.plot.getAxis("left").labelText in ("VSWR", "Magnitud (dB)")
