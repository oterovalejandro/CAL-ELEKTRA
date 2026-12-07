from datetime import date

from calelektra.core.frequency import FrequencyRange
from calelektra.core.issues import Severity
from calelektra.setups.analysis import analyze_setup
from calelektra.setups.model import ConfiguredSetup, Segment

from conftest import TODAY, setup_with_dut


def codes(analysis, severity=None):
    return {i.code for i in analysis.issues if severity is None or i.severity is severity}


def test_cable_alarm_names_limiting_equipment(library):
    analysis = analyze_setup(setup_with_dut(library, "cable_N_26G_alarma", "LE9101.001"), library, TODAY)
    assert not analysis.ok and not analysis.covered
    coverage = analysis.segments[0].coverage
    assert coverage.effective == FrequencyRange(100e3, 18e9)
    limiting = {i.equipment_id for i in analysis.issues if i.code == "rango.limite_superior"}
    assert limiting == {"CAB-PT-N-01", "CAB-PT-N-02", "KIT-N-01"}
    assert analysis.role_severity["P1-1"] is Severity.ERROR  # the cable of path P1
    assert "rango.dut" in codes(analysis, Severity.WARNING)


def test_cable_ok_but_kit_calibration_due_soon(library):
    analysis = analyze_setup(library.setups["cable_N_18G"], library, TODAY)
    assert analysis.ok and analysis.covered
    assert "calibracion.proxima" in codes(analysis, Severity.WARNING)


def test_expired_calibration_blocks(library):
    analysis = analyze_setup(library.setups["cable_N_18G"], library, date(2026, 12, 1))
    assert "calibracion.caducada" in codes(analysis, Severity.ERROR)


def test_lisn_lower_limit_and_low_frequency_vna(library):
    setup = library.setups["lisn_impedancia_VNA-01"]
    analysis = analyze_setup(setup, library, TODAY)
    lower = [i for i in analysis.issues if i.code == "rango.limite_inferior"]
    assert [i.equipment_id for i in lower] == ["VNA-01"]
    setup.assignments["vna"] = "VNA-BF-01"
    assert analyze_setup(setup, library, TODAY).covered


def test_nsa_segments_and_gaps(library):
    setup = library.setups["sac_nsa_3m"]
    analysis = analyze_setup(setup, library, TODAY)
    assert analysis.ok and analysis.covered
    assert [s.segment.name for s in analysis.segments] == ["Bicónicas", "Log-periódicas"]

    setup.segments[1].range = FrequencyRange(300e6, 1e9)
    gaps = [i for i in analyze_setup(setup, library, TODAY).issues if i.code == "segmento.hueco"]
    assert gaps and "200 MHz – 300 MHz" in gaps[0].message


def test_per_segment_role_missing_in_segment(library):
    setup = library.setups["sac_nsa_3m"]
    del setup.segments[1].assignments["antena_rx"]
    analysis = analyze_setup(setup, library, TODAY)
    missing = [i for i in analysis.issues if i.code == "rol.sin_asignar"]
    assert missing and missing[0].role == "antena_rx" and missing[0].segment == "Log-periódicas"


def test_role_checks(library):
    setup = ConfiguredSetup(
        id="x",
        name="x",
        template="acoplador_4p",
        required_range=FrequencyRange(2e9, 18e9),
        paths={"P1": ["TPH-01"], "P2": ["NO-EXISTE"], "P3": ["CAB-PT-N-02"]},  # wrong category, missing, no such path
        assignments={
            "vna": "VNA-01",
            "kit_cal": ["KIT-N-01", "KIT-292-01"],  # only one allowed
            "dut": "NO-EXISTE-2",
            "rol_raro": "VNA-01",
        },  # no loads: the free ports of the coupler go on those of the kit (0.17)
    )
    analysis = analyze_setup(setup, library, TODAY)
    found = codes(analysis)
    expected = {"equipo.categoria", "rol.multiple", "equipo.inexistente", "rol.desconocido", "camino.desconocido"}
    assert expected <= found
    wrong = next(i for i in analysis.issues if i.code == "equipo.categoria")
    assert wrong.role == "P1-1" and "Camino P1 · 1" in wrong.message
    # a cable under calibration is of the category of the cables of the paths, but not of the laboratory
    with_eut = ConfiguredSetup(
        id="y", name="y", template="acoplador_4p", required_range=FrequencyRange(2e9, 18e9), paths={"P1": ["LE9101.001"]}, assignments={"vna": "VNA-01"}
    )
    eut = next(i for i in analyze_setup(with_eut, library, TODAY).issues if i.code == "equipo.eut")
    assert eut.role == "P1-1" and "es un equipo bajo calibración (EUT)" in eut.message


def test_cable_without_s_parameters_is_an_error(library):
    cable = library.equipment["CAB-PT-N-01"]
    cable.s_parameters = None
    analysis = analyze_setup(library.setups["cable_N_18G"], library, TODAY)
    assert "datos_s.faltan" in codes(analysis, Severity.ERROR)


def test_manual_tripod_is_reported(library):
    setup = library.setups["sac_svswr_3m"]
    setup.assignments["soporte_tx"] = "TRIP-01"
    analysis = analyze_setup(setup, library, TODAY)
    assert "posicionador.manual" in codes(analysis, Severity.INFO)
    assert analysis.ok


def test_unknown_template():
    from calelektra.catalog.library import Library

    setup = ConfiguredSetup(id="x", name="x", template="nada", required_range=FrequencyRange(1, 2))
    analysis = analyze_setup(setup, Library("."), TODAY)
    assert "setup.plantilla" in codes(analysis)


def test_segment_outside_required_range(library):
    setup = library.setups["sac_svswr_3m"]
    setup.segments = [Segment(name="todo", range=FrequencyRange(500e6, 18e9))]
    analysis = analyze_setup(setup, library, TODAY)
    assert "segmento.fuera" in codes(analysis, Severity.WARNING)


def test_each_equipment_takes_one_place(library):
    setup = library.setups["sac_nsa_3m"]
    setup.segments[1].assignments["antena_tx"] = "BIC-01"  # the same role in another segment: allowed
    analysis = analyze_setup(setup, library, TODAY)
    assert "equipo.repetido" not in codes(analysis)
    setup.segments[0].assignments["antena_rx"] = "BIC-01"  # TX and RX antenna at once: not allowed
    repeated = [i for i in analyze_setup(setup, library, TODAY).issues if i.code == "equipo.repetido"]
    assert len(repeated) == 1 and repeated[0].segment == "Bicónicas" and "«Antena TX», «Antena RX»" in repeated[0].message
    assert setup.used_outside("antena_tx") >= {"PATH-TX-01", "VNA-01", "BIC-01"}  # BIC-01 is also the RX antenna now

    as_eut = analyze_setup(setup_with_dut(library, "cable_N_18G", "CAB-PT-N-02"), library, TODAY)  # the EUT is in a path
    [issue] = [i for i in as_eut.issues if i.code == "equipo.repetido"]
    assert "«CAB-PT-N-02» está asignado más de una vez en el setup («Camino P2 · 1», «DUT»)" in issue.message
    cable = library.setups["cable_N_18G"]
    cable.assignments["kit_cal"] = "CAB-PT-N-01"  # a cable of a path in a role
    assert "equipo.repetido" in codes(analyze_setup(cable, library, TODAY), Severity.ERROR)
