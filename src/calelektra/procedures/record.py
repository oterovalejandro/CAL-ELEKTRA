"""Test («ensayo»): the record of one measurement launched from a test template.

A test template is launched in a folder chosen by the user; the run is
saved as ``<carpeta>/<ensayo>/ensayo.yaml`` next to its files: results
(.s2p/.s1p, CSV), copies of the frequency list and of the specification files
used, and the instrument log. The record keeps the template as launched, the
hardware setup with its frequency definition and its paths (the equipment of
each VNA port in order, how it is connected, the reference plane and the DUT
connector it admits), every equipment with its certificate, the VNA
calibration, the verification, the measurements and their files, the
uncertainty of the traces, the pass / fail evaluation and the verdict, so a
calibration can be traced back. A test can also post-process measurement files
made elsewhere (``importacion``: the files, kept with their SHA-256, and where
the time of the measurement comes from).
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from calelektra.procedures.model import ProcedureTemplate

RECORD_FILE = "ensayo.yaml"
SETUP_SNAPSHOT = "hardware_setup.yaml"  # hardware setup (with its template and equipment) as launched
TEMPLATE_SNAPSHOT = "plantilla_ensayo.yaml"  # test template as launched
STATUS_NAMES = {
    "en_curso": "En curso",
    "completado": "Completado",
    "verificacion_fallida": "Completado (verificación fallida)",
    "abortado": "Abortado",
    "error": "Error",
}


class StepRecord(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    key: str = Field(alias="paso")
    name: str = Field(alias="nombre")
    status: str = Field(alias="estado")  # ok | aviso | error | omitido | abortado
    detail: str = Field(default="", alias="detalle")
    finished: datetime | None = Field(default=None, alias="hora")


class TestRecord(BaseModel):
    __test__ = False  # not a pytest test class
    model_config = ConfigDict(populate_by_name=True, extra="allow")

    format: str = Field(default="calelektra/ensayo@0.3", alias="formato")
    id: str
    name: str | None = Field(default=None, alias="nombre")
    status: str = Field(default="en_curso", alias="estado")
    message: str | None = Field(default=None, alias="mensaje")
    simulated: bool = Field(default=False, alias="simulado")
    operator: str | None = Field(default=None, alias="operador")
    started: datetime = Field(alias="inicio")
    finished: datetime | None = Field(default=None, alias="fin")
    verdict: str | None = Field(default=None, alias="veredicto")  # PASA | PASA_CON_LIMITACIONES | FALLA | NO_EVALUADO | SIN_ESPECIFICACIONES
    procedure: dict[str, Any] = Field(default_factory=dict, alias="procedimiento")  # id, name, version, algorithm
    template: dict[str, Any] = Field(default_factory=dict, alias="plantilla")  # test template as launched
    setup: dict[str, Any] = Field(default_factory=dict)  # hardware setup: id, name, required range, frequencies, paths
    paths: list[dict[str, Any]] = Field(default_factory=list, alias="caminos")  # each path resolved (setups/paths.py)
    dut: dict[str, Any] = Field(default_factory=dict)  # EUT with its model, serial number and certificate
    equipment: list[dict[str, Any]] = Field(default_factory=list, alias="equipos")
    frequency_range: list[str] = Field(default_factory=list, alias="rango")
    sweep: dict[str, Any] = Field(default_factory=dict, alias="barrido")
    instrument: dict[str, Any] = Field(default_factory=dict, alias="instrumento")
    calibration: dict[str, Any] = Field(default_factory=dict, alias="calibracion")
    verification: dict[str, Any] = Field(default_factory=dict, alias="verificacion")
    specifications: list[dict[str, Any]] = Field(default_factory=list, alias="especificaciones")  # of the EUT model, as used
    spec_results: list[dict[str, Any]] = Field(default_factory=list, alias="evaluacion")  # pass / fail per specification
    nominal_values: dict[str, Any] = Field(default_factory=dict, alias="valores_nominales")  # of a coupler, as used
    cable_specification: dict[str, Any] = Field(default_factory=dict, alias="especificacion_cable")  # cable by formula, as used
    attenuator_specification: dict[str, Any] = Field(default_factory=dict, alias="especificacion_atenuador")  # as used (0.19)
    probe_specification: dict[str, Any] = Field(default_factory=dict, alias="especificacion_sonda")  # a current probe (0.21)
    jig_specification: dict[str, Any] = Field(default_factory=dict, alias="especificacion_jig")  # a JIG: its own or the one of a probe test
    antenna: dict[str, Any] = Field(default_factory=dict, alias="antena")  # an antenna (0.23): settings, antennas and results
    lisn: dict[str, Any] = Field(default_factory=dict, alias="lisn")  # a LISN (0.24): settings, lines, measurements and specification
    conditions: dict[str, Any] = Field(default_factory=dict, alias="condiciones")  # ambient temperature…
    uncertainty: dict[str, Any] = Field(default_factory=dict, alias="incertidumbre")  # file, k and summary per trace
    results: dict[str, Any] = Field(default_factory=dict, alias="resultados")
    limitations: list[dict[str, Any]] = Field(default_factory=list, alias="limitaciones")  # of use (procedures/limitations.py)
    measurements: list[dict[str, Any]] = Field(default_factory=list, alias="medidas")  # name, file, format, ports of the EUT
    importation: dict[str, Any] = Field(default_factory=dict, alias="importacion")  # imported measurement files (procedures/importing.py)
    service: str | None = Field(default=None, alias="servicio")  # reference of the document of its service (LE…_AAAA_MM)
    repetition: dict[str, Any] = Field(default_factory=dict, alias="repeticion")  # repeated test and newer versions found
    files: list[str] = Field(default_factory=list, alias="ficheros")
    steps: list[StepRecord] = Field(default_factory=list, alias="pasos")

    _folder: Path | None = PrivateAttr(default=None)

    @property
    def folder(self) -> Path | None:
        return self._folder

    def set_folder(self, folder: Path | None) -> None:
        self._folder = folder

    @property
    def status_name(self) -> str:
        return STATUS_NAMES.get(self.status, self.status)

    @property
    def title(self) -> str:
        return self.name or self.id

    @property
    def imported(self) -> bool:
        """The measurements were imported from files (not measured by CAL-ELEKTRA)."""
        return bool(self.importation)

    @property
    def dut_id(self) -> str | None:
        return self.dut.get("id") or self.template.get("eut")

    @property
    def template_id(self) -> str | None:
        return self.procedure.get("id") or self.template.get("id")

    @property
    def algorithm(self) -> str | None:
        return self.procedure.get("algoritmo") or self.template.get("algoritmo")

    @property
    def is_attenuator(self) -> bool:
        """A 2-port test of an attenuator (0.19): its EUT is of the category «atenuador»."""
        return self.algorithm == "vna_2_puertos" and (self.dut.get("categoria") == "atenuador" or bool(self.attenuator_specification))

    @property
    def is_probe(self) -> bool:
        """A test of a current probe in its JIG (0.21)."""
        return self.algorithm == "vna_sonda_corriente"

    @property
    def is_antenna(self) -> bool:
        return self.algorithm == "vna_antena"

    @property
    def is_lisn(self) -> bool:
        """A calibration of a LISN line by line (0.24)."""
        return self.algorithm == "vna_lisn"

    @property
    def is_jig(self) -> bool:
        """A 2-port test of a JIG of calibration of current probes (0.21): its EUT is of the category «jig»."""
        return self.algorithm == "vna_2_puertos" and (self.dut.get("categoria") == "jig" or bool(self.jig_specification))

    def launched_template(self) -> ProcedureTemplate | None:
        """The test template as it was launched (``None`` if the record does not keep it)."""
        if not self.template:
            return None
        try:
            return ProcedureTemplate.model_validate(self.template)
        except ValueError:
            return None

    def to_yaml_dict(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True, exclude_none=True, mode="json")
