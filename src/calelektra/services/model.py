"""A service: one calibration of an EUT, identified by the reference of its document (``LE2333.001_2026_10``).

The library keeps the equipment under calibration outside the inventory, one folder per LE reference::

    servicios/
      LE2333.001/                 the EUT (its LE reference, written by the operator)
        eut.yaml                  its identification, group, own values (``catalog.model.Eut``)
        2026_10/                  a service: the calibration of October 2026, document LE2333.001_2026_10
          servicio.yaml           data of the first page of the report, dates, state, versions of the report
          ensayos/<ensayo>/       its tests (measured or imported), each with its template and its setup
          certificado/            LE2333.001_2026_10.docx, and LE2333.001_2026_10_v2.docx for a second version

The customer is not stored: only the identification of the equipment. A second calibration in the same month is
not another service: its measurements go to the same folder and the report is issued again as a new version.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from calelektra.catalog.model import FORMAT_VERSION, CatalogItem

SERVICES_FOLDER = Path("servicios")
EUT_FILE = "eut.yaml"
SERVICE_FILE = "servicio.yaml"
TESTS_SUBFOLDER = "ensayos"
CERTIFICATE_SUBFOLDER = "certificado"
LE_PATTERN = re.compile(r"^LE\d{4}\.\d{3}$")  # the usual LE reference: LEXXXX.NNN
PERIOD_PATTERN = re.compile(r"^\d{4}_(0[1-9]|1[0-2])$")  # AAAA_MM
SAFE_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")  # usable as a folder name
SERVICE_STATES = {"abierto": "Abierto", "en_curso": "En curso", "en_revision": "En revisión", "cerrado": "Cerrado"}
COVER_KEYS = ("referencia", "referencia_documento", "denominacion", "fabricante", "modelo", "numero_serie")


def period_of(day: date) -> str:
    """``AAAA_MM`` of a day (the folder of the service of that month)."""
    return f"{day:%Y_%m}"


def document_reference(eut_reference: str, period: str) -> str:
    """Reference of the document of a service: ``LE2333.001`` + ``2026_10`` → ``LE2333.001_2026_10``."""
    return f"{eut_reference}_{period}"


def valid_reference(reference: str) -> str | None:
    """Why an LE reference cannot be used (``None`` if it can); the usual form LEXXXX.NNN is not enforced."""
    reference = reference.strip()
    if not reference:
        return "Indique la referencia LE del EUT"
    if not SAFE_REFERENCE.match(reference):
        return "La referencia solo puede tener letras, números, «.», «_» y «-» (es el nombre de su carpeta)"
    return None


class ReportVersion(BaseModel):
    """A version of the report of a service: the first one and those issued again (same measurements folder)."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    version: int
    issued: date = Field(alias="fecha")
    file: str = Field(alias="fichero")  # relative to the folder of the service
    test: str | None = Field(default=None, alias="ensayo")  # the test it reports (its folder, relative to the service)
    note: str | None = Field(default=None, alias="nota")


class Service(CatalogItem):
    format: str = Field(default=f"calelektra/servicio@{FORMAT_VERSION}", alias="formato")
    reference: str = Field(alias="referencia")  # of the document: LE2333.001_2026_10
    eut: str  # LE reference of the EUT
    period: str = Field(alias="periodo")  # AAAA_MM
    status: Literal["abierto", "en_curso", "en_revision", "cerrado"] = Field(default="abierto", alias="estado")
    opened: date | None = Field(default=None, alias="apertura")
    closed: date | None = Field(default=None, alias="cierre")
    cover: dict[str, str] = Field(default_factory=dict, alias="portada")  # first page of the report, as issued
    reports: list[ReportVersion] = Field(default_factory=list, alias="informes")
    notes: str | None = Field(default=None, alias="notas")

    @field_validator("period")
    @classmethod
    def _period(cls, value: str) -> str:
        if not PERIOD_PATTERN.match(str(value)):
            raise ValueError(f"periodo «{value}»: debe ser AAAA_MM")
        return str(value)

    @property
    def id(self) -> str:
        return self.reference

    @property
    def folder(self) -> Path | None:
        return self.source_path.parent if self.source_path else None

    @property
    def tests_folder(self) -> Path | None:
        return self.folder / TESTS_SUBFOLDER if self.folder else None

    @property
    def certificate_folder(self) -> Path | None:
        return self.folder / CERTIFICATE_SUBFOLDER if self.folder else None

    @property
    def status_name(self) -> str:
        return SERVICE_STATES.get(self.status, self.status)

    @property
    def month(self) -> str:
        """``10/2026`` from ``2026_10``."""
        year, month = self.period.split("_")
        return f"{month}/{year}"

    @property
    def last_report(self) -> ReportVersion | None:
        return max(self.reports, key=lambda r: r.version) if self.reports else None

    def next_version(self) -> int:
        return (self.last_report.version + 1) if self.reports else 1

    def report_name(self, version: int) -> str:
        """``LE2333.001_2026_10`` for the first version, ``LE2333.001_2026_10_v2`` for the next ones."""
        return self.reference if version <= 1 else f"{self.reference}_v{version}"

    def to_yaml_dict(self) -> dict[str, Any]:
        data = self.model_dump(by_alias=True, exclude_none=True, mode="json")
        if not data.get("informes"):
            data.pop("informes", None)
        return data
