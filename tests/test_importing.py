"""Import of measurement files (``procedures/importing.py``): the post-processing of measurements made elsewhere.

The files are those that a simulated measurement writes (the result files of CAL-ELEKTRA), so the import of a
cable, a directional coupler and a LISN must give the results of the measurement; the R&S header is that of the
files of the calibration of KIT-N-02 (``catalogo/patrones/KIT-N-02/`` of the example library).
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from conftest import E5061B_VALID_DAY, TODAY, tph_workbook

from calelektra.core.touchstone import Touchstone, read_touchstone, write_touchstone
from calelektra.procedures.engine import (
    IMPORT_STEPS,
    AutoOperator,
    ProcedureRunner,
    prepare_run,
)
from calelektra.procedures.importing import (
    DECLARED_NOTE,
    TIME_ORIGINS,
    ImportRunner,
    assign_files,
    file_created,
    file_identification,
    file_issues,
    import_sources,
    measurement_times,
    ports_in_name,
    read_measurement_file,
    sweep_mode,
)
from calelektra.procedures.package import summary_text
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate

MEASURED = datetime(2026, 10, 19, 10, 30)
RS_HEADER = ["Rohde & Schwarz Vector Network Analyzer", "Rohde-Schwarz,ZNB43-2Port,1334333092101683,4.21", "Created: UTC 09/15/2026, 11:47:42 AM"]


def measured_run(library, template_id: str, today=TODAY):
    return ProcedureRunner(library, library.procedures[template_id], AutoOperator(), today=today, seed=1).run()


def result_files(record) -> dict[str, Path]:
    return {m["nombre"]: record.folder / m["fichero"] for m in record.measurements}


def verdicts(record) -> list[tuple[str, str]]:
    return [(entry["nombre"], entry["resultado"]) for entry in record.spec_results]


def test_a_cable_imported_gives_the_results_of_its_measurement(library, tmp_path):
    measured = measured_run(library, "cable_coaxial_n")
    source = result_files(measured.record)["DUT"]
    procedure = library.procedures["cable_coaxial_n"]
    result = ImportRunner(library, procedure, {"DUT": source}, MEASURED, folder=tmp_path / "importados", name="Cable importado").run()
    record = result.record
    assert record.status == "completado" and record.imported and record.message.startswith("Medidas importadas y postprocesadas — PASA")
    assert [step.key for step in record.steps] == list(IMPORT_STEPS)
    assert np.allclose(result.data["DUT"], measured.data["DUT"], rtol=1e-8, atol=1e-12)
    assert record.results == measured.record.results and verdicts(record) == verdicts(measured.record) == [("Atenuación frente a la referencia", "PASA")]
    assert record.uncertainty["estado"] == "pendiente" and record.uncertainty["dia_comprobacion"] == "2026-10-19"
    # the time of the measurement is the start and the end of the test
    assert record.started == record.finished == MEASURED and record.importation["hora_medida"] == TIME_ORIGINS["operador"]
    # the file, kept with its SHA-256
    entry = record.importation["ficheros"][0]
    assert entry["fichero"] == f"importados/{source.name}" and (record.folder / entry["fichero"]).read_bytes() == source.read_bytes()
    assert entry["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest() and entry["fichero"] in record.files
    assert (entry["medida"], entry["puertos"], entry["zr_ohm"], entry["puntos"]) == ("DUT", 2, 50.0, 268)
    # declared: the calibration of the setup and the settings of the template; no verification
    calibration = record.calibration
    assert (calibration["metodo"], calibration["kit"], calibration["origen"]) == ("UOSM", "KIT-N-01", DECLARED_NOTE)
    assert "estado_vna" not in calibration and record.verification["realizada"] is False
    sweep = record.sweep
    assert (sweep["modo"], sweep["puntos"], sweep["ifbw"], sweep["promedios"]) == ("lista", 268, measured.record.sweep["ifbw"], 2)
    assert sweep["lista"] == measured.record.sweep["lista"]  # the frequencies of the setup: its list kept
    # a result file of the simulated VNA: the test is simulated too
    assert record.simulated and record.instrument["importado"] and record.instrument["identificacion"].startswith("CAL-ELEKTRA,VNA-01")
    assert entry["simulado"] is True
    exported = read_touchstone(record.folder / record.measurements[0]["fichero"])
    assert any(c.startswith("Medida importada de «") for c in exported.comments) and "DATOS SIMULADOS (VNA simulado): NO es una medida real" in exported.comments
    # saved and read again, in its summary and its log
    saved = library.load_test(record.folder)
    assert saved.imported and saved.importation == record.importation
    summary = summary_text(saved)
    assert "Medidas importadas (ficheros medidos fuera de CAL-ELEKTRA" in summary and entry["sha256"] in summary
    assert "## Ficheros importados" in (record.folder / "registro.txt").read_text(encoding="utf-8")


def test_a_coupler_imported_pair_by_pair(library, tmp_path):
    measured = measured_run(library, "acoplador_2_18ghz_20db")
    files = result_files(measured.record)
    procedure = library.procedures["acoplador_2_18ghz_20db"]
    plan = prepare_run(library, procedure, TODAY)
    assert [m.name for m in plan.measurements] == ["In-Out", "In-Coupl. Fwd", "Out-Coupl. Rev", "In-Coupl. Rev"]
    assigned = assign_files(plan.measurements, reversed(list(files.values())))  # by the names of their ports
    assert assigned == files
    result = ImportRunner(library, procedure, assigned, MEASURED, folder=tmp_path).run()
    record = result.record
    assert record.status == "completado" and record.verdict == "PASA" and record.results == measured.record.results
    assert record.nominal_values == measured.record.nominal_values and verdicts(record) == verdicts(measured.record)
    assert [e["medida"] for e in record.importation["ficheros"]] == list(files)
    assert [m["nombre"] for m in record.measurements] == list(files)
    # a pair without its file
    incomplete = {name: path for name, path in assigned.items() if name != "In-Out"}
    failed = ImportRunner(library, procedure, incomplete, MEASURED, folder=tmp_path).run().record
    assert failed.status == "error" and failed.message == "Falta el fichero de la medida del par In – Out"
    assert [(s.key, s.status) for s in failed.steps][1:] == [("importacion", "error")]
    # a pair with other frequencies
    data = read_touchstone(files["In-Out"])
    shorter = tmp_path / "ACP_In-Out.s2p"
    write_touchstone(shorter, Touchstone(2, data.frequencies[:-1], data.s[:-1]))
    failed = ImportRunner(library, procedure, {**assigned, "In-Out": shorter}, MEASURED, folder=tmp_path).run().record
    assert failed.status == "error" and "no tiene las frecuencias de" in failed.message


def test_an_impedance_imported_on_the_day_of_its_measurement(library, tmp_path):
    measured = measured_run(library, "carga_n_impedancia", E5061B_VALID_DAY)
    s1p = result_files(measured.record)["DUT"]
    procedure = library.procedures["carga_n_impedancia"]
    day = datetime.combine(E5061B_VALID_DAY, MEASURED.time())
    record = ImportRunner(library, procedure, {"DUT": s1p}, day, folder=tmp_path).run().record
    assert record.status == "completado" and record.results == measured.record.results
    assert record.uncertainty["medidas"][0]["impedancia"] == measured.record.uncertainty["medidas"][0]["impedancia"]  # the U of Z
    assert record.sweep["modo"] == "logaritmico" and record.calibration["metodo"] == "OSM"
    # after the end of the calibration of the E5061B (30/07/2026), its measurements cannot be post-processed
    late = ImportRunner(library, procedure, {"DUT": s1p}, datetime(2026, 8, 3, 9, 0), folder=tmp_path).run().record
    assert late.status == "error" and "VNA-BF-01" in late.message and "30/07/2026" in late.message
    # an .s2p: the reflection at the port of the VNA of the setup
    gamma = read_touchstone(s1p)
    s = np.zeros((len(gamma.frequencies), 2, 2), dtype=complex)
    s[:, 0, 0], s[:, 1, 1], s[:, 1, 0] = gamma.s[:, 0, 0], 0.5, 0.1
    two = tmp_path / "lisn.s2p"
    write_touchstone(two, Touchstone(2, gamma.frequencies, s, comments=["Keysight Technologies,E5061B,MY12345678,A.03.10"]))
    result = ImportRunner(library, procedure, {"DUT": two}, day, folder=tmp_path).run()
    assert result.record.status == "completado" and np.allclose(result.data["DUT"][:, 0, 0], gamma.s[:, 0, 0])
    assert result.record.importation["ficheros"][0]["puertos_usados"] == [1] and not result.record.simulated
    assert result.record.instrument["identificacion"] == "Keysight Technologies,E5061B,MY12345678,A.03.10"
    # another reference impedance
    other = tmp_path / "lisn75.s1p"
    write_touchstone(other, Touchstone(1, gamma.frequencies, gamma.s, reference_impedance=75.0))
    failed = ImportRunner(library, procedure, {"DUT": other}, day, folder=tmp_path).run().record
    assert failed.status == "error" and "está referido a 75 Ω y el VNA del setup mide con 50 Ω" in failed.message


def test_what_the_files_say(library, tmp_path):
    """The R&S header of the files of the kit calibration; the frequencies, the VNA and the time of the measurement."""
    rs = read_measurement_file(library.root / "catalogo" / "patrones" / "KIT-N-02" / "OPENM resultados.s1p")
    assert rs.identification == "Rohde-Schwarz,ZNB43-2Port,1334333092101683,4.21"
    utc = datetime(2026, 9, 15, 11, 47, 42, tzinfo=UTC).astimezone().replace(tzinfo=None)
    assert rs.created == utc and rs.time == utc and rs.time_origin == "ficheros" and not rs.simulated
    assert file_identification(RS_HEADER + ["freq[Hz]\tmag:S12\tang:S12"]) == RS_HEADER[1]
    assert file_created(["Date: Monday, October 19, 2026 10:30:00"]) == MEASURED  # Keysight
    assert file_created(["Fecha: 2026-10-19 10:30:00"]) == MEASURED  # CAL-ELEKTRA
    assert file_identification(["Medida del cable", "freq, S11, S21"]) is None and file_created(["Fecha de entrega: mañana"]) is None
    # the start and the end of several files; the one given by the operator keeps their span
    first, second = tmp_path / "a.s2p", tmp_path / "b.s2p"
    f = np.linspace(1e9, 2e9, 11)
    for path, minute in ((first, 30), (second, 42)):
        write_touchstone(path, Touchstone(2, f, np.zeros((11, 2, 2), complex), comments=[f"Fecha: 2026-10-19 10:{minute}:00"]))
    files = [read_measurement_file(first), read_measurement_file(second)]
    assert measurement_times(files) == (MEASURED, datetime(2026, 10, 19, 10, 42), "ficheros")
    assert measurement_times(files, datetime(2026, 10, 20, 8, 0)) == (datetime(2026, 10, 20, 8, 0), datetime(2026, 10, 20, 8, 12), "operador")
    # sweeps
    assert sweep_mode(f) == "lineal" and sweep_mode(np.geomspace(9e3, 30e6, 201).round()) == "logaritmico"
    assert sweep_mode(np.r_[np.linspace(1e6, 1e9, 10), np.linspace(1.5e9, 18e9, 34)]) == "lista"
    # a file of another VNA, and one with other frequencies than the setup
    plan = prepare_run(library, library.procedures["cable_coaxial_n"], TODAY)
    s = np.tile(np.array([[0.05, 0.9], [0.9, 0.05]], complex), (11, 1, 1))
    other = tmp_path / "otro.s2p"
    write_touchstone(other, Touchstone(2, f, s, comments=["Keysight Technologies,E5071C,MY46100000,A.11.10"]))
    messages = [(i.severity.name, i.message) for i in file_issues(library, plan, {"DUT": read_measurement_file(other)})]
    assert messages == [
        ("WARNING", "Las frecuencias de los ficheros (11 puntos, 1 GHz – 2 GHz) no son las del hardware setup "
                    f"({plan.frequency_plan.describe()}): se postprocesan las de los ficheros"),
        ("WARNING", "«otro.s2p» lo escribió «Keysight Technologies,E5071C,MY46100000,A.11.10» y el VNA del setup es «VNA-01» (ZNB43)"),
    ]  # fmt: skip
    rs_file = tmp_path / "rs.s2p"
    write_touchstone(rs_file, Touchstone(2, f, s, comments=RS_HEADER))
    messages = [i.message for i in file_issues(library, plan, {"DUT": read_measurement_file(rs_file)})]
    assert "«rs.s2p» lo escribió el VNA nº 1334333092101683" not in " ".join(messages)  # the ZNB43 of the setup: serial 101683
    record = ImportRunner(library, library.procedures["cable_coaxial_n"], {"DUT": rs_file}, folder=tmp_path).run().record
    assert record.status == "completado" and record.started == utc and record.importation["hora_medida"] == TIME_ORIGINS["ficheros"]
    assert record.sweep["modo"] == "lineal" and "lista" not in record.sweep and record.instrument["identificacion"] == RS_HEADER[1]
    one_port = tmp_path / "uno.s1p"
    write_touchstone(one_port, Touchstone(1, f, s[:, :1, :1]))
    issues = file_issues(library, plan, {"DUT": read_measurement_file(one_port)})
    assert [i.message for i in issues] == ["«uno.s1p» tiene 1 puerto(s): la medida necesita un .s2p"]


def test_files_assigned_by_their_names():
    pairs = ["In-Out", "In-Coupl. Fwd", "Out-Coupl. Fwd", "In-Coupl. Rev"]
    assert ports_in_name("LE9301.001_20261019-103000_In-Coupl_Fwd.s2p") == ["In", "Coupl. Fwd"]
    assert ports_in_name("acoplador entrada salida.s2p") == ["In", "Out"]
    assert ports_in_name("ACP OUT CPL FWD.s2p") == ["Out", "Coupl. Fwd"]
    assert ports_in_name("lisn.s1p") == []
    names = ["acp_in_out.s2p", "ACP IN CPL REV.s2p", "acp_out_cfwd.s2p", "otro.s2p", "in-out (2).s2p"]
    assert {k: v.name for k, v in assign_files(pairs, names).items()} == {
        "In-Out": "acp_in_out.s2p",
        "In-Coupl. Rev": "ACP IN CPL REV.s2p",
        "Out-Coupl. Fwd": "acp_out_cfwd.s2p",
    }
    assert assign_files(["DUT"], ["cable.s2p"]) == {"DUT": Path("cable.s2p")} and assign_files(["DUT"], ["a.s2p", "b.s2p"]) == {}


def test_imported_tests_get_their_ambient_conditions_and_certificate(library, tmp_path):
    """The TPH probe covers the time of the measurement (not that of the import); the certificate is that of the measurement."""
    measured = measured_run(library, "cable_sucoflex_526s")
    load_ambient_conditions(library, measured.record, tph_workbook(tmp_path / "medida.xlsx", measured.record.started, measured.record.finished))
    procedure = library.procedures["cable_sucoflex_526s"]
    record = ImportRunner(library, procedure, result_files(measured.record), MEASURED, folder=tmp_path / "importados").run().record
    with pytest.raises(ValueError):
        load_ambient_conditions(library, record, tmp_path / "medida.xlsx")  # the probe at the time of the other test
    load_ambient_conditions(library, record, tph_workbook(tmp_path / "tph.xlsx", MEASURED, MEASURED))
    assert record.uncertainty["estado"] == "completa" and record.results["sentidos"] == measured.record.results["sentidos"]
    _path, certificate = generate_certificate(library, record)
    _path, reference = generate_certificate(library, measured.record)
    assert certificate.context["fwd"] == reference.context["fwd"] and certificate.context["rev"] == reference.context["rev"]
    assert certificate.context["fecha_calibracion"] == "19/10/2026"
    # imported again from the copies kept with the test (a template changed since: its current version)
    files, start = import_sources(record)
    assert start == MEASURED and all(path.parent == record.folder / "importados" for path in files.values())
    again = ImportRunner(library, procedure, files, start, folder=tmp_path / "importados").run().record
    assert again.status == "completado" and again.results == {k: v for k, v in record.results.items() if k != "certificado"} and again.id != record.id
