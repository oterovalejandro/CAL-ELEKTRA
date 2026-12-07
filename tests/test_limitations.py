"""Limitations of use (docs/20): a port, a parameter with its whole trace (or in a range), a range of frequencies."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest
from conftest import TODAY, tph_workbook

from calelektra.catalog.library import Library
from calelektra.catalog.model import Eut
from calelektra.core.frequency import FrequencyRange
from calelektra.procedures.engine import AutoOperator, ProcedureRunner
from calelektra.procedures.limitations import (
    CABLE_PARAMETERS,
    COUPLER_PARAMETERS,
    UsageLimitation,
    apply_limitations,
    excluded_points,
    limitation_proposals,
    limitations_of,
    passing_range,
    proposals,
    with_limitations,
)
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.report import generate_certificate
from calelektra.services.model import ReportVersion
from calelektra.setups.analysis import Severity, analyze_setup


def test_the_three_kinds_and_their_texts():
    port = UsageLimitation.model_validate({"tipo": "puerto", "puerto": "Coupl. Rev", "motivo": "conector dañado."})
    assert port.text("vna_acoplador") == "No utilizar el puerto Coupl. Rev (conector dañado)." and port.short() == "Puerto Coupl. Rev"
    parameter = UsageLimitation(kind="parametro", parameter="iso", span=[1e9, 2e9])
    assert parameter.span == ["1 GHz", "2 GHz"] and parameter.frequency_range == FrequencyRange(1e9, 2e9)
    assert parameter.text("vna_acoplador") == (
        "Aislamiento entre 1 GHz y 2 GHz: parámetro no garantizado; no utilizar el equipo en medidas que dependan de él."
    )
    whole = UsageLimitation(kind="parametro", parameter="perdida_fwd")
    assert whole.text("vna_2_puertos").startswith("Pérdida de inserción Fwd: parámetro no garantizado")
    span = UsageLimitation(kind="rango_frecuencia", span=["900 MHz", "6 GHz"], reason="fuera de él no cumple")
    assert span.text() == "Uso limitado al rango de frecuencias de 900 MHz a 6 GHz (fuera de él no cumple)."
    assert span.short() == "Rango 900 MHz – 6 GHz"
    assert span.to_yaml() == {"tipo": "rango_frecuencia", "rango": ["900 MHz", "6 GHz"], "motivo": "fuera de él no cumple"}
    # what is missing or wrong
    assert UsageLimitation(kind="rango_frecuencia").problem() == "Falta el rango de frecuencias"
    assert UsageLimitation(kind="parametro").problem() == "Falta el parámetro"
    assert UsageLimitation(kind="parametro", parameter="iso").problem("vna_2_puertos") == "«iso» no es un parámetro de este ensayo"
    with pytest.raises(ValueError, match="el fin del rango debe ser mayor"):
        UsageLimitation(kind="rango_frecuencia", span=["6 GHz", "1 GHz"])
    with pytest.raises(ValueError, match="rango no válido"):
        UsageLimitation(kind="rango_frecuencia", span=["1 GHz", "mucho"])
    # those of a record or an equipment: the wrong ones are left out
    assert limitations_of([port.to_yaml(), {"tipo": "otro"}, span]) == [port, span]


def test_points_left_out_by_each_limitation():
    f = np.array([1e9, 2e9, 3e9, 4e9])
    port = excluded_points(f, [UsageLimitation(kind="puerto", port="Coupl. Rev")], COUPLER_PARAMETERS)
    assert set(port) == {"vswr_cpl_rev", "cpl_rev", "iso", "dir"} and all(mask.all() for mask in port.values())
    parameter = excluded_points(f, [UsageLimitation(kind="parametro", parameter="iso", span=["2 GHz", "3 GHz"])], COUPLER_PARAMETERS)
    assert list(parameter) == ["iso"] and parameter["iso"].tolist() == [False, True, True, False]
    span = excluded_points(f, [UsageLimitation(kind="rango_frecuencia", span=["1 GHz", "3 GHz"])], CABLE_PARAMETERS)
    assert set(span) == set(CABLE_PARAMETERS) and span["retardo"].tolist() == [False, False, False, True]


def test_verdict_and_proposals():
    limitation = UsageLimitation(kind="puerto", port="2")
    assert with_limitations("PASA", [limitation]) == "PASA_CON_LIMITACIONES"
    assert with_limitations("PASA_CON_LIMITACIONES", []) == "PASA"
    assert with_limitations("FALLA", [limitation]) == "FALLA" and with_limitations("NO_EVALUADO", [limitation]) == "NO_EVALUADO"
    f = np.linspace(1e9, 10e9, 10)
    passes = np.array([False, True, True, True, False, True, True, True, True, False])
    assert passing_range(f, passes) == FrequencyRange(6e9, 9e9)  # the widest
    assert passing_range(f, passes, f <= 7e9) == FrequencyRange(2e9, 4e9)
    assert passing_range(f, np.zeros(10, dtype=bool)) is None
    found = proposals("vna_acoplador", f, {"dir": ~passes, "iso": np.zeros(10, dtype=bool)})
    assert [item.short("vna_acoplador") for item in found] == ["Directividad", "Rango 6 GHz – 9 GHz"]
    assert proposals("vna_acoplador", f, {"dir": np.zeros(10, dtype=bool)}) == []


def failing_cable(library: Library, tmp_path):
    """The example cable with a VSWR of its connectors of 1.0 above 18 GHz: it fails from 18 GHz to 26.5 GHz."""
    record = ProcedureRunner(library, library.procedures["cable_sucoflex_526s"], AutoOperator(), today=TODAY, seed=1).run().record
    load_ambient_conditions(library, record, tph_workbook(tmp_path / "tph.xlsx", record.started, record.finished))
    spec = {key: value for key, value in record.cable_specification.items() if key not in ("vswr_max", "rl_min_db", "vswr_cable")}
    spec["vswr_conector_a"] = spec["vswr_conector_b"] = [{"hasta": "18 GHz", "valor": 1.12}, {"hasta": "26.5 GHz", "valor": 1.0}]
    record.cable_specification = spec
    assert apply_limitations(library, record, []) == "FALLA"
    return record


def test_limitations_of_a_cable(library, tmp_path):
    record = failing_cable(library, tmp_path)
    found = limitation_proposals(record)
    assert [item.short("vna_2_puertos") for item in found] == ["VSWR del puerto 1 (Fwd)", "VSWR del puerto 2 (Rev)", "Rango 10 MHz – 18 GHz"]
    # the range of use: the points above are not evaluated
    assert apply_limitations(library, record, [found[-1]]) == "PASA_CON_LIMITACIONES"
    loss, vswr = record.spec_results
    assert loss["resultado"] == vswr["resultado"] == "PASA"
    assert all(p["limitados"] > 0 and p["fallos"] == 0 for p in vswr["parametros"])
    # the VSWR of both ports, with its whole trace: not evaluated; the insertion loss is
    assert apply_limitations(library, record, found[:2]) == "PASA_CON_LIMITACIONES"
    loss, vswr = record.spec_results
    assert loss["resultado"] == "PASA" and vswr["resultado"] == "LIMITADO"
    assert [p["resultado"] for p in vswr["parametros"]] == ["LIMITADO", "LIMITADO"] and "limitación de uso" in " ".join(vswr["detalle"])
    # the certificate of the cable lists them
    path, certificate = generate_certificate(library, record, report_date=date(2026, 12, 7))
    assert certificate.context["limitaciones"][0].startswith("VSWR del puerto 1 (Fwd): parámetro no garantizado")
    assert certificate.context["resultado_final"] == "PASA CON LIMITACIONES"
    from docx import Document

    text = "\n".join(paragraph.text for paragraph in Document(str(path)).paragraphs)
    restricted = (
        "Debido a una no conformidad detectada en la calibración del equipo su uso queda restringido a: medidas que no "
        "dependan del VSWR del puerto 1 (Fwd) ni del VSWR del puerto 2 (Rev)."
    )
    assert certificate.context["comentarios"][0] == restricted and restricted in text  # a comment, as the laboratory
    assert "Limitaciones de uso:" not in text and "Resultado final: PASA CON LIMITACIONES" in text
    # with a port that does not cover the failures: it still fails, and the certificate says so
    assert apply_limitations(library, record, [UsageLimitation(kind="puerto", port="2")]) == "FALLA"
    _, certificate = generate_certificate(library, record, report_date=date(2026, 12, 7))
    assert certificate.context["limitaciones_titulo"].startswith("Limitaciones de uso consideradas en la evaluación (el equipo no cumple")
    assert certificate.context["resultado_final"] == "FALLA"
    assert certificate.context["comentarios"][0].endswith("su uso queda restringido a: el puerto 1.")


def test_the_inventory_and_the_setups_apply_the_limitations_of_an_equipment(library):
    adapter = library.equipment["ADP-NN-01"]
    assert library.frequency_range_of(adapter).range == FrequencyRange(0, 18e9)
    adapter.limitations = [{"tipo": "rango_frecuencia", "rango": ["1 GHz", "8 GHz"], "origen": "LE1234.000_2026_11"}]
    usable = library.frequency_range_of(adapter)
    assert usable.range == FrequencyRange(1e9, 8e9) and "Limitación de uso (LE1234.000_2026_11): 1 GHz – 8 GHz" in usable.sources
    analysis = analyze_setup(library.setups["acoplador_N_9G"], library, TODAY)  # 900 MHz – 9 GHz: no longer covered
    assert not analysis.ok and any(i.code == "equipo.limitacion_rango" and i.severity is Severity.INFO for i in analysis.issues)
    # a limited parameter: a warning; a port that must not be used, in a connection of the setup: an error
    adapter.limitations = [{"tipo": "parametro", "parametro": "perdida_fwd", "nombre_parametro": "Pérdida de inserción"}]
    analysis = analyze_setup(library.setups["acoplador_N_9G"], library, TODAY)
    [warning] = [i for i in analysis.issues if i.code == "equipo.limitacion_parametro"]
    assert warning.severity is Severity.WARNING and "Pérdida de inserción: parámetro no garantizado" in warning.message and analysis.ok
    adapter.limitations = [{"tipo": "puerto", "puerto": "B", "origen": "LE1234.000_2026_11"}]
    analysis = analyze_setup(library.setups["acoplador_N_9G"], library, TODAY)
    errors = [i for i in analysis.issues if i.code == "equipo.limitacion_puerto" and i.severity is Severity.ERROR]
    assert errors and "«ADP-NN-01» tiene una limitación de uso (LE1234.000_2026_11): no se puede utilizar su puerto B" in errors[0].message
    assert not analysis.ok


def test_closing_a_service_passes_the_limitations_to_the_inventory(library, tmp_path):
    twin = library.equipment["CAB-PT-NMD-01"]  # an own cable calibrated by the laboratory: LE1941.002
    eut = Eut(id=twin.reference, name="Cable de puerto", group_id="cable_coaxial_292", serial_number=twin.serial_number)
    library.save_eut(eut)
    service = library.open_service(eut, date(2026, 11, 10))
    record = ProcedureRunner(
        library, library.procedures["cable_292_mascara"], AutoOperator(), today=TODAY, seed=1, eut=eut.id, service=service
    ).run().record
    limitation = UsageLimitation(kind="rango_frecuencia", span=["10 MHz", "18 GHz"], reason="fuera de él no cumple")
    record.limitations = [limitation.to_yaml()]
    library.save_test(record)
    service.reports.append(
        ReportVersion(version=1, issued=date(2026, 11, 12), file="certificado/LE1941.002_2026_11.docx", test=f"ensayos/{record.folder.name}")
    )
    assert library.reported_test(service).folder == record.folder
    library.close_service(service, date(2026, 11, 13))
    [kept] = limitations_of(Library.load(library.root).equipment["CAB-PT-NMD-01"].limitations)
    assert kept.span == ["10 MHz", "18 GHz"] and kept.since == date(2026, 11, 12) and kept.source == "LE1941.002_2026_11"
    assert library.frequency_range_of(twin).range.stop == 18e9
    # a new calibration without limitations removes them
    record.limitations = []
    library.save_test(record)
    library.open_service(eut, date(2026, 11, 20))
    library.close_service(service, date(2026, 11, 21))
    assert twin.limitations == []
