"""Groups of the catalog, EUTs and services: compatible setups, range of the test, repetitions and report versions."""

from __future__ import annotations

from datetime import date

import pytest
from conftest import TODAY, tph_workbook

from calelektra.catalog.library import Library, LibraryError
from calelektra.catalog.model import Calibration, Eut
from calelektra.core.frequency import FrequencyRange
from calelektra.procedures.engine import AutoOperator, ProcedureRunner, compatible_setups, prepare_run
from calelektra.procedures.record_uncertainty import load_ambient_conditions
from calelektra.procedures.repetition import saved_configuration
from calelektra.procedures.report import generate_certificate
from calelektra.services.model import ReportVersion, Service, document_reference, period_of, valid_reference


def test_groups_share_the_fields_of_their_models(library):
    group = library.groups["sucoflex_118"]
    assert (group.category, group.criterion, group.connectors) == ("cable_coaxial", "familia", ["N", "SMA", "3.5 mm"])
    model = library.models["hs_sucoflex_118_a"]
    assert model.group_id == "sucoflex_118" and "hs_sucoflex_118_a" in [m.id for m in library.models_of_group("sucoflex_118")]
    eut = library.euts["LE9101.005"]
    assert library.group_of(eut) is group and library.group_of(model) is group
    assert [e.id for e in library.euts_of_group("sucoflex_118")] == ["LE9101.005"]
    # what the family shares comes from the group; the connectors of the assembly, from the model
    assert library.field(eut, "k1_atenuacion") == pytest.approx(0.15) and library.field(eut, "retardo_ns_m") == pytest.approx(4.3)
    assert library.frequency_range_of(eut).range == FrequencyRange(0.0, 18e9)


def test_an_eut_is_not_in_the_inventory(library):
    assert not set(library.euts) & set(library.equipment)
    eut = library.unit("LE2333.001")
    assert isinstance(eut, Eut) and eut.reference == eut.id == "LE2333.001" and eut.folder == library.services_folder / "LE2333.001"
    assert library.identity_of(eut) == ("Huber+Suhner", "SF526S/11PC35/11PC35/2500mm", "Huber+Suhner SF526S/11PC35/11PC35/2500mm")
    assert eut.identification() == {
        "referencia": "LE2333.001",
        "denominacion": "Cable Sucoflex 526s 3.5mm-3.5mm",
        "fabricante": "Huber+Suhner",
        "modelo": "SF526S/11PC35/11PC35/2500mm",
        "numero_serie": "682138001",
    }
    assert library.unit("VNA-01") is library.equipment["VNA-01"] and library.unit("NO-EXISTE") is None


def test_references_and_periods_of_the_services():
    assert period_of(date(2026, 3, 9)) == "2026_03" and document_reference("LE2333.001", "2026_10") == "LE2333.001_2026_10"
    assert valid_reference("LE2333.001") is None and valid_reference("CAB-DUT-0001") is None  # LEXXXX.NNN is the usual form
    assert valid_reference(" ") == "Indique la referencia LE del EUT" and "nombre de su carpeta" in valid_reference("LE 1/2")
    with pytest.raises(ValueError, match="AAAA_MM"):
        Service(reference="LE2333.001_2026_13", eut="LE2333.001", period="2026_13")
    service = Service(reference="LE2333.001_2026_10", eut="LE2333.001", period="2026_10")
    assert service.month == "10/2026" and service.next_version() == 1
    assert service.report_name(1) == "LE2333.001_2026_10" and service.report_name(2) == "LE2333.001_2026_10_v2"


def test_a_service_per_eut_and_month(library):
    eut = Eut(id="LE9999.001", name="Cable de prueba", manufacturer="Fabricante", designation="Modelo X", serial_number="S-1", group_id="sucoflex_118")
    library.save_eut(eut)
    assert (library.services_folder / "LE9999.001" / "eut.yaml").is_file()
    service = library.open_service(eut, date(2026, 11, 3))
    assert service.reference == "LE9999.001_2026_11" and service.status == "abierto" and service.opened == date(2026, 11, 3)
    assert service.folder == library.services_folder / "LE9999.001" / "2026_11"
    assert service.cover == {
        "referencia": "LE9999.001",
        "referencia_documento": "LE9999.001_2026_11",
        "denominacion": "Cable de prueba",
        "fabricante": "Fabricante",
        "modelo": "Modelo X",
        "numero_serie": "S-1",
    }
    # a second calibration in the same month is the same service; another month, another one
    assert library.open_service(eut, date(2026, 11, 28)) is service
    december = library.open_service(eut, date(2026, 12, 1))
    assert december.reference == "LE9999.001_2026_12"
    reloaded = Library.load(library.root)
    assert [s.reference for s in reloaded.services_of("LE9999.001")] == ["LE9999.001_2026_12", "LE9999.001_2026_11"]  # its history
    assert reloaded.euts["LE9999.001"].group_id == "sucoflex_118"
    # without a model of the catalog, the EUT gives what the models give: the connectors of the assembly
    assert sorted(i.message for i in reloaded.load_issues) == [
        "EUT «LE9999.001»: falta el campo obligatorio «Conector extremo A»",
        "EUT «LE9999.001»: falta el campo obligatorio «Conector extremo B»",
        "EUT «LE9999.001»: falta el campo obligatorio «Longitud»",
    ]


def test_setups_compatible_with_a_template_and_an_eut(library):
    procedure = library.procedures["cable_sucoflex_526s"]
    # by the group: the connector families of the family (3.5 mm, SMA, N) against the planes of the setups
    by_group = {m.setup.id: m for m in compatible_setups(library, procedure, today=TODAY)}
    assert {"cable_35_nmd", "cable_vna_292", "cable_N_18G"} <= {i for i, m in by_group.items() if m.compatible}
    # by the EUT: its connectors and their genders (3.5 mm male at both ends)
    by_eut = compatible_setups(library, procedure, "LE2333.001", today=TODAY)
    assert [m.setup.id for m in by_eut if m.compatible] == ["cable_35_nmd"] and by_eut[0].preferred and by_eut[0].usable
    reasons = {m.setup.id: m.reasons for m in by_eut}
    assert "familias incompatibles: N 50 Ω con 3,5 mm" in reasons["cable_N_18G"][0]
    assert "mismo género (macho): hace falta un adaptador" in reasons["cable_vna_292"][0]
    # an N cable of the 2.92 mm group is not of this template
    plan = prepare_run(library, library.procedures["cable_292_mascara"], TODAY, eut="LE9101.001")
    assert "ensayo.grupo" in [i.code for i in plan.issues]


def test_range_of_the_test_inside_that_of_the_setup(library):
    procedure = library.procedures["cable_sucoflex_118"]
    assert procedure.test_range == FrequencyRange(30e6, 18e9)
    plan = prepare_run(library, procedure, TODAY)
    assert plan.ok and plan.frequency_plan is not None
    assert plan.frequency_plan.start >= 30e6 - 1 and plan.frequency_plan.stop <= 18e9 + 1
    # a narrower range of the template: the points of the setup inside it
    procedure.test_range = FrequencyRange(1e9, 6e9)
    plan = prepare_run(library, procedure, TODAY)
    assert plan.ok and (plan.frequency_plan.start, plan.frequency_plan.stop) == (1e9, 6e9)
    assert plan.frequency_plan.note.startswith("Reducidas al rango de ensayo 1 GHz – 6 GHz")
    # outside the setup: no point to measure
    procedure.test_range = FrequencyRange(30e9, 40e9)
    assert "ensayo.rango_ensayo" in [i.code for i in prepare_run(library, procedure, TODAY).issues]


def run_in_service(library: Library, service: Service, tmp_path, seed: int = 1):
    procedure = library.procedures["cable_sucoflex_526s"]
    record = ProcedureRunner(library, procedure, AutoOperator(), today=TODAY, seed=seed, eut="LE2333.001", service=service).run().record
    load_ambient_conditions(library, record, tph_workbook(tmp_path / f"tph_{seed}.xlsx", record.started, record.finished))
    return record


def test_tests_and_reports_of_a_service(library, tmp_path):
    service = library.services["LE2333.001_2026_10"]
    assert service.status == "abierto" and library.open_service(library.euts["LE2333.001"], TODAY) is service
    record = run_in_service(library, service, tmp_path)
    assert record.folder.parent == service.tests_folder and record.service == service.reference
    assert library.service_of_record(record) is service and service.status == "en_curso"
    assert [r.id for r in library.tests_of_service(service)] == [record.id]
    # the first report: the reference and the first page of the service, in its folder
    path, certificate = generate_certificate(library, record, report_date=date(2026, 10, 27))
    assert path == service.certificate_folder / "LE2333.001_2026_10.docx" and path.is_file()
    assert certificate.reference == "LE2333.001_2026_10" and certificate.context["version_informe"] == "1"
    assert certificate.context["eut"]["serie"] == "682138001" and certificate.context["eut"]["referencia"] == "LE2333.001"
    assert record.results["certificado"]["fichero"] == "../../certificado/LE2333.001_2026_10.docx"
    assert service.status == "en_revision" and [(r.version, r.file) for r in service.reports] == [(1, "certificado/LE2333.001_2026_10.docx")]
    # a second calibration in the same month: its measurements in the same folder, a second version of the report
    second = run_in_service(library, service, tmp_path, seed=2)
    assert second.folder.parent == service.tests_folder
    path, certificate = generate_certificate(library, second, report_date=date(2026, 10, 30))
    assert path.name == "LE2333.001_2026_10_v2.docx" and certificate.context["version_informe"] == "2"
    assert any("ya tiene el informe v1" in warning for warning in certificate.warnings)
    reloaded = Library.load(library.root).services["LE2333.001_2026_10"]
    assert [(r.version, r.issued, r.test) for r in reloaded.reports] == [
        (1, date(2026, 10, 27), f"ensayos/{record.folder.name}"),
        (2, date(2026, 10, 30), f"ensayos/{second.folder.name}"),
    ]
    assert reloaded.status == "en_revision"


def test_repeating_with_the_saved_configuration(library, tmp_path):
    service = library.services["LE2333.001_2026_10"]
    record = run_in_service(library, service, tmp_path)
    configuration = saved_configuration(library, record, TODAY)
    assert configuration.procedure.id == "cable_sucoflex_526s" and configuration.eut_id == "LE2333.001"
    assert configuration.service is service and configuration.folder == service.tests_folder and configuration.notices == []
    assert configuration.setup.id == "cable_35_nmd"
    # newer versions in the library: it repeats with the saved ones and says so
    procedure = library.procedures["cable_sucoflex_526s"]
    old = procedure.version
    procedure.version = "2.0"
    procedure.description = "Revisada después del ensayo"
    library.save_procedure(procedure)
    setup = library.setups["cable_35_nmd"]
    setup.notes = "Cambio después del ensayo"
    library.save_setup(setup)
    configuration = saved_configuration(library, record, TODAY)
    assert configuration.procedure.version == old
    assert configuration.notices == [
        f"Hay una versión nueva de la plantilla de ensayo «{procedure.name}» (v2.0): se repite con la guardada en el ensayo (v{old})",
        f"Hay una versión nueva del hardware setup «{setup.name}»: se repite con el guardado en el ensayo",
    ]
    repeated = ProcedureRunner(
        library, configuration.procedure, AutoOperator(), today=TODAY, seed=3, setup=configuration.setup, eut=configuration.eut_id,
        service=configuration.service, repetition={"ensayo": record.id, "avisos": configuration.notices},
    ).run().record
    assert repeated.status == "completado" and repeated.folder.parent == service.tests_folder
    assert repeated.repetition == {"ensayo": record.id, "avisos": configuration.notices}
    log = (repeated.folder / "registro.txt").read_text(encoding="utf-8")
    assert f"Repetición del ensayo {record.id}" in log and configuration.notices[0] in log
    # in another month it is another calibration: the service of that month
    later = saved_configuration(library, record, date(2026, 12, 2))
    assert later.service.reference == "LE2333.001_2026_12" and later.folder == later.service.tests_folder
    assert later.notices[-1] == "El servicio LE2333.001_2026_10 es de 10/2026: la repetición es otra calibración y va al servicio LE2333.001_2026_12"
    # without the template, in the test or in the library, there is nothing to repeat
    record.template, record.procedure = {}, {"id": "no_existe"}
    with pytest.raises(LibraryError, match="no guarda su plantilla"):
        saved_configuration(library, record)


def test_closing_the_service_of_an_own_equipment(library):
    twin = library.equipment["CAB-PT-NMD-01"]  # an own cable calibrated by the laboratory: LE1941.002
    eut = Eut(id=twin.reference, name="Cable de puerto", group_id="cable_coaxial_292", serial_number=twin.serial_number)
    library.save_eut(eut)
    assert library.inventory_twin(eut) is twin
    service = library.open_service(eut, date(2026, 11, 10))
    service.reports.append(ReportVersion(version=1, issued=date(2026, 11, 12), file="certificado/LE1941.002_2026_11.docx"))
    previous = twin.calibration.due if twin.calibration else None
    assert library.close_service(service, date(2026, 11, 13)) is twin
    assert service.status == "cerrado" and service.closed == date(2026, 11, 13)
    assert twin.calibration == Calibration(
        certificate="LE1941.002_2026_11", laboratory=twin.calibration.laboratory, issued=date(2026, 11, 12), due=previous
    )
    reloaded = Library.load(library.root)
    assert reloaded.equipment["CAB-PT-NMD-01"].calibration.certificate == "LE1941.002_2026_11"
    assert reloaded.services["LE1941.002_2026_11"].status == "cerrado"
    # a second calibration in its month opens it again: another version of the report
    assert library.open_service(eut, date(2026, 11, 20)) is service and (service.status, service.closed) == ("abierto", None)
    library.close_service(service, date(2026, 11, 21))
    record = ProcedureRunner(library, library.procedures["cable_292_mascara"], AutoOperator(), today=TODAY, seed=1).run().record
    record.service = service.reference
    configuration = saved_configuration(library, record)
    assert configuration.service is service and service.status == "abierto"
    assert configuration.notices[-1] == "El servicio LE1941.002_2026_11 estaba cerrado: se abre otra vez y su informe tendrá otra versión"
    # a customer's equipment has no twin in the inventory
    assert library.close_service(library.services["LE2333.001_2026_10"]) is None
