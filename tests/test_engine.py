"""End-to-end launches of the test templates with the simulated VNA."""

import numpy as np
import pytest
import yaml

from calelektra.setups.model import PathItem
from calelektra.core.touchstone import read_touchstone
from calelektra.instruments.dummy_vna import DummyVna
from calelektra.catalog.model import Category
from calelektra.procedures.coupler import (
    CouplerSpecification,
    current_pair_name,
    pair_transmission_losses,
    port_return_losses,
    return_loss_sources,
    transmission_symbol,
)
from calelektra.procedures.model import ProcedureTemplate
from calelektra.procedures.engine import AutoOperator, ProcedureRunner, RunListener, prepare_run, suitable_setups
from calelektra.procedures.results import read_csv_columns

from conftest import E5061B_VALID_DAY, TODAY


class Recorder(RunListener):
    def __init__(self):
        self.steps, self.names = [], []

    def step_changed(self, key, status, detail=""):
        self.steps.append((key, status))

    def data(self, name, frequencies, s):
        self.names.append(name)


def run(library, procedure, answers=None, today=TODAY, **kw):
    operator = AutoOperator(answers)
    listener = Recorder()
    template = library.procedures[procedure] if isinstance(procedure, str) else procedure
    runner = ProcedureRunner(library, template, operator, listener, "prueba", today, seed=3, **kw)
    return runner.run(), operator, listener


def template_with(library, procedure_id, **changes):
    return library.procedures[procedure_id].model_copy(deep=True, update=changes)


def test_vna_only_cable_calibration_exports_s2p(library):
    result, operator, listener = run(library, "cable_292_mascara")
    record = result.record
    assert record.status == "completado" and record.simulated and record.verdict == "PASA"
    assert record.calibration["metodo"] == "UOSM" and record.calibration["kit"] == "KIT-292-01"
    assert record.verification["correcta"]
    assert [key for key, status in listener.steps if status not in ("en_curso",)] == [
        "validacion", "conexion", "configuracion", "calibracion", "verificacion", "medida", "incertidumbre", "evaluacion", "exportacion", "cierre",
    ]
    assert {"hardware_setup.yaml", "plantilla_ensayo.yaml"} <= set(record.files)  # as launched
    s2p = record.folder / next(f for f in record.files if f.endswith(".s2p"))
    data = read_touchstone(s2p)
    # the frequencies are those of the hardware setup: 50 MHz – 40 GHz, step 50 MHz
    assert data.n_ports == 2 and len(data.frequencies) == 800
    assert data.frequencies[0] == pytest.approx(50e6) and data.frequencies[-1] == pytest.approx(40e9)
    assert any("SIMULADOS" in line for line in data.comments)
    assert any("sin suavizar" in line for line in data.comments)
    assert np.allclose(data.s[:, 1, 0], data.s[:, 0, 1], atol=1e-3)  # a cable is reciprocal
    # prompts name the plane, the kit and the gender of the standards (fields of the equipment)
    first = operator.requests[0].message
    assert "KIT-292-01" in first and "hembra" in first and "puerto P1" in first
    assert (record.folder / "ensayo.yaml").exists() and (record.folder / "registro.txt").exists()
    assert [t.folder for t in library.tests()] == [record.folder]
    # the record keeps the template as launched, the setup with its frequencies and the EUT
    assert record.template["hardware_setup"] == "cable_vna_292" and record.template["eut"] == "LE9101.002"
    assert record.setup["frecuencias"] == {"modo": "lineal", "definicion": "paso", "puntos": 801, "paso": "50 MHz"}
    assert record.dut["id"] == "LE9101.002" and record.dut_id == "LE9101.002"


def test_per_trace_smoothing_and_unsmoothed_data(library, monkeypatch):
    calls = []
    original = DummyVna.single_sweep

    def single_sweep(vna):
        calls.append((vna.if_bandwidth, vna.averages))
        return original(vna)

    monkeypatch.setattr(DummyVna, "single_sweep", single_sweep)
    result, _, _ = run(library, "cable_292_mascara")
    record = result.record
    # every sweep, the DUT's too, with the IFBW and averaging of all the traces; S11 and S22 are shown smoothed
    assert calls and set(calls) == {(1e3, 1)}
    assert record.sweep["suavizado_activo"] is True and record.sweep["suavizado_lineas"]["dut"] == {"rl_pct": 1.0, "tl_pct": 0.0}
    # smoothing is only for display: the exported S11 is the measured one
    data = read_touchstone(next(record.folder / f for f in record.files if f.endswith(".s2p")))
    assert np.allclose(data.s, result.data["DUT"], rtol=1e-6, atol=1e-9)


def test_specifications_of_the_eut_model(library):
    result, _, _ = run(library, "cable_292_mascara")
    record = result.record
    assert [r["resultado"] for r in record.spec_results] == ["PASA", "PASA"]
    assert all(r["margen_minimo"] > 0 for r in record.spec_results)
    assert [s["fichero"] for s in record.specifications] == ["especificaciones/cable_292_0m5_mascara.s2p"] * 2
    assert (record.folder / "especificaciones" / "cable_292_0m5_mascara.s2p").is_file()
    assert "especificaciones/cable_292_0m5_mascara.s2p" in record.files
    data = read_touchstone(next(record.folder / f for f in record.files if f.endswith(".s2p")))
    assert any("Veredicto" in line and "PASA" in line for line in data.comments)


def test_longer_cable_fails_the_specification_of_its_model(library):
    result, _, listener = run(library, "cable_292_insertable")
    record = result.record
    assert record.status == "completado" and record.verdict == "FALLA"
    assert record.calibration["metodo"] == "TOSM"
    insertion, return_loss = record.spec_results
    assert insertion["resultado"] == "FALLA" and insertion["margen_minimo"] < 0
    assert insertion["parametros"][0]["parametro"] == "S21" and insertion["parametros"][0]["fallos"] > 0
    assert return_loss["resultado"] == "PASA"
    assert ("evaluacion", "aviso") in listener.steps


def test_frequency_list_of_the_setup_and_tolerance_spec(library):
    result, _, _ = run(library, "cable_coaxial_n")
    record = result.record
    assert record.status == "completado" and record.verdict == "PASA"
    assert record.sweep["modo"] == "lista" and record.sweep["puntos"] == 268
    assert record.sweep["lista"] == "listas/puntos_cable_N.csv"
    assert (record.folder / "listas" / "puntos_cable_N.csv").is_file()
    data = read_touchstone(next(record.folder / f for f in record.files if f.endswith(".s2p")))
    assert len(data.frequencies) == 268 and data.frequencies[0] == pytest.approx(30e6)


def test_impedance_in_one_port_at_the_end_of_the_path(library):
    result, operator, listener = run(library, "carga_n_impedancia", today=E5061B_VALID_DAY)
    record = result.record
    assert record.status == "completado" and record.verdict == "SIN_ESPECIFICACIONES"
    assert record.calibration["metodo"] == "OSM" and record.calibration["planos"] == {"PR1": "N 50 Ω hembra"}
    assert record.sweep["modo"] == "logaritmico" and record.sweep["puntos"] == 201
    assert record.sweep["inicio"] == "9 kHz" and record.sweep["fin"] == "30 MHz"
    assert set(record.results) == {"perdidas_retorno_min_db", "z_min_ohm", "z_max_ohm"}  # generic impedance of one port
    assert sum(name.endswith(".s1p") for name in record.files) == 1 and listener.names == ["DUT"]
    assert record.measurements == [{"nombre": "DUT", "fichero": record.files[0], "formato": "touchstone", "puertos_eut": {"P1": "P"}}]
    [path] = record.paths
    assert [e["id"] for e in path["elementos"]] == ["CAB-PT-BF-01"] and path["plano"] == "PR1"
    prompt = next(r for r in operator.requests if r.step == "medida")
    assert "P (N 50 Ω macho) en PR1 (extremo B de «CAB-PT-BF-01», N 50 Ω hembra)" in prompt.message


def test_lisn_of_one_path_measures_the_impedance_of_each_line(library):
    """ECSS-E-ST-20-07C (0.24): no receiver port; each line on the pins of the adapter of the terminals (PR1)."""
    result, operator, listener = run(library, "lisn_ecss", today=E5061B_VALID_DAY)
    record = result.record
    assert record.status == "completado" and record.verdict == "PASA" and record.calibration["metodo"] == "OSM"
    assert record.calibration["planos"] == {"PR1": "Bornes de 4 mm macho"}
    assert listener.names == ["L1 Z", "N Z"] and [m["nombre"] for m in record.measurements] == ["L1 Z", "N Z"]
    assert all(m["fichero"].endswith(".s1p") for m in record.measurements)
    [path] = record.paths
    assert [e["id"] for e in path["elementos"]] == ["CAB-PT-BF-01", "ADP-LISN-BOR-01"]
    measured = [r for r in operator.requests if r.step == "medida"]
    assert [r.title for r in measured] == ["Línea L1 — impedancia (red abierta) (1/2)", "Línea N — impedancia (red abierta) (2/2)"]
    assert "Seleccione la línea L1 en la LISN «LE9205.001» con su conmutador" in measured[0].message
    calibration = next(r for r in operator.requests if r.step == "calibracion")
    assert "en la forma de la toma, las clavijas al aire" in calibration.message  # the pins of the adapter: not coaxial
    # its curve: that of its model (a CSV) with the tolerance of the test plan, from 100 kHz
    spec = record.lisn["especificacion"]
    assert spec["origen"] == "modelo" and spec["fichero"] == "especificaciones/lisn_ecss_2uh.csv" and spec["tolerancia_impedancia_pct"] == 20
    assert record.sweep["inicio"] == "100 kHz" and [e["nombre"] for e in record.spec_results] == ["Impedancia (módulo)"]


def test_record_keeps_the_paths_of_the_setup(library):
    result, _, _ = run(library, "cable_292_insertable")
    record = result.record
    assert record.setup["caminos"] == {"P1": ["CAB-PT-292-01"], "P2": ["CAB-PT-292-02"]}
    assert record.setup["conectores_dut_admitidos"] == "PR1: 2,92 mm (K) hembra; PR2: 2,92 mm (K) macho"
    first, second = record.paths
    assert first["conector_puerto_vna"] == "NMD 2,92 mm macho" and first["conector_plano"] == "2,92 mm (K) macho"
    [element] = first["elementos"]
    assert element["id"] == "CAB-PT-292-01" and element["lado_vna"] == "A" and element["lado_dut"] == "B"
    assert element["datos_s"] == "CAB-PT-292-01.s2p" and second["conector_dut_admitido"] == "2,92 mm (K) macho"
    cable = next(e for e in record.equipment if e["id"] == "CAB-PT-292-02")
    assert cable["rol"] == "P2-1" and cable["camino"] == "P2" and cable["posicion"] == 1 and cable["rol_nombre"] == "Camino P2 · 1"
    snapshot = yaml.safe_load((record.folder / "hardware_setup.yaml").read_text(encoding="utf-8"))
    assert snapshot["formato"] == "calelektra/hardware_setup_ensayo@0.4" and snapshot["setup"]["caminos"]["P1"] == ["CAB-PT-292-01"]
    assert snapshot["caminos"][1]["elementos"][0]["id"] == "CAB-PT-292-02"
    data = read_touchstone(record.folder / record.measurements[0]["fichero"])
    assert any(line.startswith("Camino P1: P1 (NMD 2,92 mm macho) → CAB-PT-292-01 (A→B) → PR1") for line in data.comments)


def test_eut_ports_on_each_path_can_be_chosen(library):
    template = template_with(library, "cable_292_insertable", eut_ports=["B", "A"])
    plan = prepare_run(library, template, TODAY)
    assert not plan.ok  # B (male) cannot go on PR1 (male)
    assert any("mismo género" in i.message for i in plan.issues)
    template = template_with(library, "cable_292_insertable", eut_ports=["C"])
    assert any("no tiene los puertos C" in i.message for i in prepare_run(library, template, TODAY).issues)


def test_transmission_with_normalization_exports_s21_to_csv(library):
    result, operator, listener = run(library, "transmision_coaxial_n")
    record = result.record
    assert record.status == "completado" and record.calibration["metodo"] == "normalizacion"
    assert record.calibration["through"] == "ADP-NN-01" and record.calibration["kit"] is None
    titles = [r.title for r in operator.requests]
    assert titles[0] == "Normalización de transmisión: through «ADP-NN-01»" and not any("Abierto" in title for title in titles)
    assert record.verification["comprobaciones"][0]["comprobacion"] == "|S21| del through normalizado"
    [measurement] = record.measurements
    assert measurement["formato"] == "csv_s21" and measurement["fichero"].endswith("_S21.csv")
    assert not [f for f in record.files if "/" not in f and f.endswith((".s2p", ".s1p"))]  # no Touchstone result
    header, columns = read_csv_columns(record.folder / measurement["fichero"])
    assert header == ["Frecuencia (Hz)", "S21 (dB)", "S21 (°)", "U S21 (dB, k=2)", "U S21 (°, k=2)"] and len(columns[0]) == 401
    s = result.data["DUT"]
    assert np.all(np.isfinite(s[:, 1, 0])) and np.all(np.isnan(s[:, 0, 0]))  # only S21 is measured
    assert list(result.uncertainty["DUT"]) == ["S21"]
    assert any("normalización de transmisión" in warning for warning in record.uncertainty["avisos"])
    assert [entry["parametros"][0]["parametro"] for entry in record.spec_results] == ["S21"]  # the S12 of the spec is not evaluated
    assert set(record.results) == {"perdidas_insercion_db", "retardo_ns"}


def test_directional_coupler_by_port_pairs(library):
    result, operator, listener = run(library, "acoplador_2_18ghz_20db")
    record = result.record
    assert record.status == "completado" and record.verdict == "PASA"
    assert listener.names[-4:] == ["In-Out", "In-Coupl. Fwd", "Out-Coupl. Rev", "In-Coupl. Rev"]
    prompts = [r for r in operator.requests if r.step == "medida"]
    assert [p.title for p in prompts] == [
        "Par In – Out (1/4)", "Par In – Coupl. Fwd (2/4)", "Par Out – Coupl. Rev (3/4)", "Par In – Coupl. Rev (4/4)",
    ]
    # the free ports on the loads of the kit (0.17: the setup has no loads of its own)
    assert "Coupl. Fwd (N 50 Ω hembra) en la carga de 50 Ω del kit «KIT-N-01» (N 50 Ω macho)" in prompts[0].message
    assert "Out (N 50 Ω hembra) en PR2" in prompts[0].message and "LOAD-N" not in prompts[0].message
    assert [m["puertos_eut"] for m in record.measurements] == [
        {"P1": "In", "P2": "Out"}, {"P1": "In", "P2": "Coupl. Fwd"}, {"P1": "Out", "P2": "Coupl. Rev"}, {"P1": "In", "P2": "Coupl. Rev"},
    ]
    assert record.measurements[0]["puertos_en_carga"] == ["Coupl. Fwd", "Coupl. Rev"]
    assert any(name.endswith("_In-Coupl_Fwd.s2p") for name in record.files)  # file names without spaces
    assert sum(name.endswith(".s2p") for name in record.files) == 4
    entries = {entry["nombre"]: entry for entry in record.spec_results}
    assert set(entries) == {
        "VSWR de la línea principal", "VSWR de las líneas acopladas", "Pérdida de inserción", "Acoplamiento",
        "Aislamiento (acoplamiento + directividad)", "Directividad",
    }
    assert entries["Acoplamiento"]["criterio"].startswith("20 dB ± 1 dB") and all(e["resultado"] == "PASA" for e in entries.values())
    assert entries["VSWR de la línea principal"]["criterio"] == "≤ 1.50:1"
    assert [p["parametro"] for p in entries["Acoplamiento"]["parametros"]] == ["Fwd", "Rev"]
    coupling = record.results["cpl_fwd"]
    assert -21 <= coupling["min"] <= coupling["max"] <= -19  # S21, in the sign of the measurement
    assert record.results["directividad_minima"]["valor_db"] >= 12
    header, _ = read_csv_columns(record.folder / next(f for f in record.files if f.endswith("_acoplador.csv")))
    assert header[:3] == ["Frecuencia (Hz)", "VSWR puerto In", "U VSWR puerto In (k=2)"]
    assert "Directividad (dB)" in header and "Límite inferior acoplamiento (dB)" in header
    assert {m["medida"] for m in record.uncertainty["medidas"]} == {"In-Out", "In-Coupl. Fwd", "Out-Coupl. Rev", "In-Coupl. Rev"}
    # the specification used is kept, to draw it on the charts and in the certificate
    spec = CouplerSpecification.from_record(record.nominal_values)
    assert spec.nominal_coupling == 20 and spec.coupling_tolerance.values == [1.0] and spec.nominal_range is not None


def test_coupler_with_the_specification_of_its_model_by_bands(library):
    result, _, _ = run(library, "acoplador_0_9_9ghz_35db")
    record = result.record
    assert record.status == "completado" and record.verdict == "PASA"
    assert record.dut["id"] == "LE9302.001" and record.setup["id"] == "acoplador_N_9G"
    spec = CouplerSpecification.from_record(record.nominal_values)
    assert spec.coupling_min.values == [33.0, 31.0] and spec.directivity_min.bands[0] == (900e6, 22.0)
    entries = {entry["clave"]: entry for entry in record.spec_results}
    assert entries["perdida_insercion"]["criterio"] == (
        "0.20 dB máximo a 900 MHz, 0.25 dB máximo en el rango 900 MHz a 6000 MHz, 0.30 dB máximo en el rango 6000 MHz a 9000 MHz"
    )
    assert entries["vswr_acoplados"]["criterio"] == "≤ 1.43:1 (900-6000 MHz) y ≤ 1.50:1 (6000-9000 MHz)"  # as certificate LE0487.043
    limits = spec.limits(np.array([0.9e9, 1e9, 3e9, 3.5e9, 5e9, 8.6e9]))
    assert np.allclose(limits["dir_low"], [22, 20, 20, 14, 14, 8])  # each band up to its frequency (not to the midpoint)
    # every value of the criteria comes from the model: no tolerance other than that of the manufacturer
    assert record.nominal_values["origen"]["directividad_min_db"] == "modelo" and "fabricante" not in record.nominal_values


def test_return_loss_of_each_coupler_port_comes_from_one_pair():
    names = ["In-Coupl. Fwd", "Out-Coupl. Fwd", "Out-In", "Coupl. Fwd-Coupl. Rev"]
    # In and Out are in two pairs each: their RL comes from the pair between them, whatever its order
    assert return_loss_sources(names) == {
        "In": ("Out-In", 1), "Out": ("Out-In", 0), "Coupl. Fwd": ("In-Coupl. Fwd", 1), "Coupl. Rev": ("Coupl. Fwd-Coupl. Rev", 1),
    }
    assert return_loss_sources(["In-Coupl. Fwd", "Out-Coupl. Fwd"])["In"] == ("In-Coupl. Fwd", 0)  # without that pair
    f = np.linspace(1e9, 2e9, 3)
    data = {name: np.zeros((len(f), 2, 2), dtype=complex) for name in names}
    data["Out-In"][:, 0, 0], data["Out-In"][:, 1, 1] = 0.1, 0.01  # RL 20 dB at Out, 40 dB at In
    data["In-Coupl. Fwd"][:, 0, 0] = 0.5  # the other measurement of In does not count
    data["Out-In"][:, 1, 0] = 0.9
    losses = port_return_losses(data)
    assert np.allclose(losses["In"], 40) and np.allclose(losses["Out"], 20)
    assert np.allclose(pair_transmission_losses(data)["Out-In"], -20 * np.log10(0.9))
    assert transmission_symbol("Out-In") == "IL" and transmission_symbol("Coupl. Fwd-Coupl. Rev") is None
    assert current_pair_name("ENTRADA-ACOPLADO") == "In-Coupl. Fwd" and current_pair_name("In-Out") == "In-Out"  # records before 0.8.3


def test_coupler_ports_with_their_names_before_0_8_3(library):
    category = library.categories["acoplador"].to_yaml_dict()
    old_names = {"In": "ENTRADA", "Out": "SALIDA", "Coupl. Fwd": "ACOPLADO", "Coupl. Rev": "AISLADO"}
    category["puertos"] = [{**port, "nombre": old_names[port["nombre"]]} for port in category["puertos"]]
    assert [port.name for port in Category.model_validate(category).ports] == ["In", "Out", "Coupl. Fwd", "Coupl. Rev"]
    template = library.procedures["acoplador_2_18ghz_20db"].to_yaml_dict()
    template["pares"] = [["ENTRADA", "SALIDA"], ["ENTRADA", "AISLADO"]]
    assert ProcedureTemplate.model_validate(template).measured_pairs() == [("In", "Out"), ("In", "Coupl. Rev")]


def test_coupler_pairs_are_checked(library):
    template = template_with(library, "acoplador_2_18ghz_20db", pairs=[("In", "In"), ("Out", "OTRO")])
    plan = prepare_run(library, template, TODAY)
    assert not plan.ok and sum("no válido" in i.message for i in plan.issues) == 2
    # the free ports go on the loads of the kit, through the transitions of the setup: those of every pair are checked
    library.setups["acoplador_N_18G"].transitions = {"Coupl. Rev": [PathItem(equipment="ADP-THRU-N-01")]}  # N hembra – N hembra
    plan = prepare_run(library, library.procedures["acoplador_2_18ghz_20db"], TODAY)
    assert any(i.message.startswith("Par In – Coupl. Fwd: ") and "ADP-THRU-N-01" in i.message and "mismo género" in i.message for i in plan.issues)
    assert not plan.ok and [e.equipment_id for t in plan.measurements[0].expanded.terminations for e in t.elements] == ["ADP-THRU-N-01"]
    # a kit without the loads that the free ports need: an error, pair by pair
    library.setups["acoplador_N_18G"].transitions = {}
    library.models[library.equipment["KIT-N-01"].model_id].values["generos_disponibles"] = ["hembra"]  # its standards: female only
    plan = prepare_run(library, library.procedures["acoplador_2_18ghz_20db"], TODAY)
    errors = [i for i in plan.issues if i.code == "terminacion.carga"]
    assert errors and "necesitan una carga N 50 Ω macho" in errors[0].message and "no tiene ninguna macho en uso" in errors[0].message


def test_each_launch_is_a_new_record_in_the_chosen_folder(library):
    folder = library.tests_folder / "2026" / "Cliente"
    first, _, _ = run(library, "cable_292_mascara", folder=folder, name="Cable 2001")
    second, _, _ = run(library, "cable_292_mascara", folder=folder, name="Cable 2001")
    assert first.record.folder == folder / "Cable_2001" and second.record.folder == folder / "Cable_2001_2"
    assert {t.folder for t in library.tests(folder)} == {first.record.folder, second.record.folder}
    assert library.load_test(first.record.folder).template_id == "cable_292_mascara"


def test_setup_range_must_be_covered(library):
    template = template_with(library, "lisn_cispr16", setup_id="lisn_impedancia_VNA-01")
    result, operator, _ = run(library, template)
    assert result.status == "error" and operator.requests == []
    assert "no cubre el rango requerido (9 kHz – 30 MHz)" in result.record.message


def test_template_needs_setup_and_eut(library):
    plan = prepare_run(library, template_with(library, "cable_292_mascara", eut_id=None), TODAY)
    assert not plan.ok and any("EUT" in i.message for i in plan.issues)
    plan = prepare_run(library, template_with(library, "cable_292_mascara", setup_id=None), TODAY)
    assert not plan.ok and any("hardware setup" in i.message for i in plan.issues)
    plan = prepare_run(library, template_with(library, "cable_292_mascara", setup_id="no_existe"), TODAY)
    assert not plan.ok and any("no_existe" in i.message for i in plan.issues)


def test_invalid_eut_for_the_setup_is_not_run(library):
    template = template_with(library, "cable_292_mascara", setup_id="cable_vna_N_alarma", eut_id="LE9101.001")
    result, operator, _ = run(library, template)
    assert result.status == "error" and "es del grupo «Cable coaxial N 50 Ω» y la plantilla de ensayo es del grupo" in result.record.message
    template = template_with(library, "cable_292_mascara", setup_id="cable_vna_N_alarma", eut_id="LE9101.001", group_id="cable_coaxial_n")
    result, operator, _ = run(library, template)
    assert result.status == "error" and "familias incompatibles" in result.record.message
    assert operator.requests == []


def test_algorithm_and_vna_limits(library):
    assert {s.id for s in suitable_setups(library, "vna_1_puerto")} == {"lisn_impedancia_VNA-01", "lisn_impedancia_VNA-BF", "impedancia_N_VNA-BF", "lisn_bornes_1p_VNA-BF"}
    assert {s.id for s in suitable_setups(library, "vna_lisn")} == {
        "lisn_impedancia_VNA-01", "lisn_impedancia_VNA-BF", "impedancia_N_VNA-BF", "lisn_bornes_1p_VNA-BF",
        "lisn_schuko_2p_VNA-BF", "lisn_cee_2p_VNA-BF", "lisn_raqueta_2p_VNA-BF", "lisn_bornes_2p_VNA-BF",
    }  # fmt: skip
    assert "cable_vna_292" in {s.id for s in suitable_setups(library, "vna_2_puertos")}
    assert {s.id for s in suitable_setups(library, "vna_transmision")} == {"transmision_N_18G"}
    assert {s.id for s in suitable_setups(library, "vna_acoplador")} == {"acoplador_N_18G", "acoplador_N_9G"}
    plan = prepare_run(library, template_with(library, "cable_292_mascara", setup_id="lisn_impedancia_VNA-BF"), TODAY)
    assert not plan.ok and any("no sirve para «Camino RF — 2 puertos — Reflexión y transmisión" in i.message for i in plan.issues)
    plan = prepare_run(library, template_with(library, "cable_coaxial_n", setup_id="sac_nsa_3m"), TODAY)
    assert any("no tiene todavía algoritmo de ensayo" in i.message for i in plan.issues)
    template = library.procedures["cable_292_mascara"].model_copy(deep=True)
    template.sweep.if_bandwidth = 1e9
    plan = prepare_run(library, template, TODAY)
    assert any("IFBW de 1 GHz fuera del rango" in i.message for i in plan.issues)


def test_operator_can_stop_the_test(library):
    result, _, listener = run(library, "cable_292_mascara", answers=lambda p: "3/" not in p.title)
    assert result.status == "abortado"
    assert ("calibracion", "abortado") in listener.steps
    assert result.record.files == ["hardware_setup.yaml", "plantilla_ensayo.yaml", "registro.txt"]
