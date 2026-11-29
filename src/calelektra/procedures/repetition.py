"""Repeating a test with the same configuration: the test template and the hardware setup it kept.

A test keeps the template and the hardware setup as they were launched (``plantilla_ensayo.yaml`` and
``hardware_setup.yaml``). Repeating it uses those copies with the same EUT and, if it has one, in the same
service; if the template or the setup have a newer version in the library, the repetition says so (it does not
use it). The equipment of the setup is checked again on the day of the repetition (its calibrations). A
repetition in another month is another calibration: it goes to the service of that month (opened if needed).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from calelektra.catalog.library import Library, LibraryError
from calelektra.procedures.model import ProcedureTemplate
from calelektra.procedures.record import SETUP_SNAPSHOT, TestRecord
from calelektra.services.model import Service, period_of
from calelektra.setups.model import ConfiguredSetup
from calelektra.setups.paths import dut_role_of


@dataclass
class SavedConfiguration:
    """What a repetition uses: the kept template and setup, the EUT, the service and where the new test goes."""

    procedure: ProcedureTemplate
    setup: ConfiguredSetup | str | None
    eut_id: str | None
    service: Service | None
    folder: Path
    notices: list[str] = field(default_factory=list)  # newer versions in the library


def _without_dut(library: Library, setup: ConfiguredSetup) -> dict:
    """The setup without the EUT assigned to its DUT role (a test assigns its own)."""
    data = setup.to_yaml_dict()
    role = dut_role_of(library.resolved_template(setup.template))
    if role:
        (data.get("asignaciones") or {}).pop(role, None)
    return data


def saved_setup(library: Library, record: TestRecord) -> ConfiguredSetup | None:
    """The hardware setup kept by a test (``hardware_setup.yaml``), or ``None`` if it does not keep it."""
    path = record.folder / SETUP_SNAPSHOT if record.folder else None
    if path is None or not path.is_file():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        setup = ConfiguredSetup.model_validate(data["setup"])
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError):
        return None
    current = library.setups.get(setup.id)
    setup.set_source_path(current.source_path if current is not None else None)  # its frequency list, beside it
    return setup


def saved_configuration(library: Library, record: TestRecord, day: date | None = None) -> SavedConfiguration:
    """The configuration of a test, to repeat it on ``day`` (``LibraryError`` if it does not keep its template).

    Without ``day`` (an imported test: its measurements keep their time), in the same service and folder.
    """
    procedure = record.launched_template() or library.procedures.get(record.template_id or "")
    if procedure is None:
        raise LibraryError(f"El ensayo «{record.title}» no guarda su plantilla de ensayo y ya no está en la biblioteca")
    notices: list[str] = []
    current = library.procedures.get(procedure.id)
    if current is None:
        notices.append(f"La plantilla de ensayo «{procedure.name}» ya no está en la biblioteca: se repite con la guardada en el ensayo")
    elif current.to_yaml_dict() != procedure.to_yaml_dict():
        notices.append(
            f"Hay una versión nueva de la plantilla de ensayo «{current.name}» (v{current.version}): "
            f"se repite con la guardada en el ensayo (v{procedure.version})"
        )
    setup: ConfiguredSetup | str | None = saved_setup(library, record)
    if isinstance(setup, ConfiguredSetup):
        current_setup = library.setups.get(setup.id)
        if current_setup is None:
            notices.append(f"El hardware setup «{setup.name}» ya no está en la biblioteca: se repite con el guardado en el ensayo")
        elif _without_dut(library, current_setup) != _without_dut(library, setup):
            notices.append(f"Hay una versión nueva del hardware setup «{current_setup.name}»: se repite con el guardado en el ensayo")
    else:
        setup = record.setup.get("id")  # a test that does not keep its setup: the current one
    service = library.service_of_record(record)
    folder = record.folder.parent if record.folder is not None else library.tests_folder
    eut_id = record.dut.get("id") or record.dut_id
    eut = library.euts.get(service.eut if service is not None else eut_id or "")  # the EUT of the service
    if service is not None and day is not None and eut is not None and service.period != period_of(day):
        previous = service
        service = library.open_service(eut, day)
        assert service.tests_folder is not None
        folder = service.tests_folder
        notices.append(f"El servicio {previous.reference} es de {previous.month}: la repetición es otra calibración y va al servicio {service.reference}")
    elif service is not None and service.status == "cerrado" and eut is not None:  # a second calibration in its month
        year, month = (int(part) for part in service.period.split("_"))
        service = library.open_service(eut, date(year, month, 1))
        notices.append(f"El servicio {service.reference} estaba cerrado: se abre otra vez y su informe tendrá otra versión")
    return SavedConfiguration(procedure, setup, eut_id, service, folder, notices)
