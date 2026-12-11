"""Test templates (the «test templates» of ELEKTRA).

A test template calls a **hardware setup** (which gives the bench, its paths
and the frequency points) and defines the **EUT** to calibrate (whose model
gives the S-parameter specifications for pass / fail, or the nominal values
of a directional coupler). It says how to measure: algorithm (one per kind
of hardware setup template), ports of the EUT on each path (or the port
pairs of a coupler), trace settings (IFBW and averaging, and the smoothing
used to display the traces, for all traces or per trace), source power,
calibration, verification, uncertainty and export.

Launching a template in a folder makes a test: the record of that
measurement (``procedures/record.py``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_serializer, field_validator, model_validator

from calelektra.antennas.settings import AntennaSettings
from calelektra.lisn.settings import LisnSettings
from calelektra.catalog.model import LEGACY_COUPLER_PORTS
from calelektra.core.fields import FrequencyRangeField
from calelektra.core.units import format_frequency, parse_frequency

ALGORITHMS = {
    "vna_2_puertos": "Camino RF — 2 puertos — Reflexión y transmisión (parámetros S → .s2p)",
    "vna_transmision": "Camino RF — 2 puertos — Transmisión (parámetro S21 → .csv)",
    "vna_1_puerto": "Medida de impedancia — Reflexión en 1 puerto (parámetro S11 → .s1p)",
    "vna_acoplador": "Acoplador direccional — 4 puertos — Reflexión y transmisión (parámetros S → .s2p por par)",
    "vna_sonda_corriente": "Sonda de corriente en su JIG — 2 puertos — Pérdida de inserción y factor V/I (parámetros S → .s2p)",
    "vna_antena": "Antena — factor de antena en espacio libre: TAM, SAM, dos idénticas, ECSM, celda TEM o cuadros (parámetros S → .s2p por medida)",
    "vna_lisn": "LISN — línea a línea respecto a tierra: impedancia (módulo y fase), factor de división de tensión y aislamiento (parámetros S → .s1p / .s2p por medida)",
}
CALIBRATION_METHODS = {
    "automatico": "Automático según el setup (TOSM si los planos se pueden unir; si no, UOSM; OSM en 1 puerto; normalización si el setup es de transmisión)",
    "TOSM": "TOSM (through conocido, unión directa de los planos)",
    "UOSM": "UOSM (through desconocido)",
    "OSM": "OSM de 1 puerto",
    "normalizacion": "Normalización de transmisión (through entre los planos)",
    "existente": "Usar la calibración activa del VNA",
}
TRACES = {
    "vna_2_puertos": ("S11", "S21", "S12", "S22"),
    "vna_transmision": ("S21",),
    "vna_1_puerto": ("S11",),
    "vna_acoplador": ("S11", "S21", "S12", "S22"),
    "vna_sonda_corriente": ("S11", "S21", "S12", "S22"),
    "vna_antena": ("S11", "S21", "S12", "S22"),
    "vna_lisn": ("S11", "S21", "S12", "S22"),  # with one path, only S11
}
PLANES_NEEDED = {"vna_2_puertos": 2, "vna_transmision": 2, "vna_1_puerto": 1, "vna_acoplador": 2, "vna_sonda_corriente": 2, "vna_antena": 2, "vna_lisn": 2}
# the algorithms that also admit a setup with fewer paths: a LISN with one (its impedance only; an ECSS LISN, 0.24)
PLANES_ALLOWED = {"vna_lisn": (1, 2)}


def planes_allowed(algorithm: str) -> tuple[int, ...]:
    return PLANES_ALLOWED.get(algorithm, (PLANES_NEEDED[algorithm],))
COUPLER_PORTS = ("In", "Out", "Coupl. Fwd", "Coupl. Rev")  # directional coupler: input, output, coupled forward and reverse
# as the laboratory: main line, coupling Fwd, coupling Rev and isolation (coupling + directivity, at Coupl. Rev)
DEFAULT_COUPLER_PAIRS = (("In", "Out"), ("In", "Coupl. Fwd"), ("Out", "Coupl. Rev"), ("In", "Coupl. Rev"))
# keys of earlier formats: the frequencies are now given by the hardware setup and
# the specifications by the model of the EUT
OBSOLETE_SWEEP_KEYS = ("modo", "tipo", "mode", "inicio", "fin", "definicion", "puntos", "paso", "fichero_lista")
OBSOLETE_TEMPLATE_KEYS = ("plantillas_compatibles", "especificaciones")
# the group delay and the VSWR are always smoothed over 1 % of the points (``core/networks.py``)
OBSOLETE_REPORT_KEYS = ("apertura_retardo", "suavizado_pct")
# the IFBW and the averaging are those of all the traces: per trace there is only the display smoothing (0.10.3)
OBSOLETE_TRACE_KEYS = ("ifbw", "promedios")


class _Section(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="allow")


def _without_obsolete_trace_keys(traces: Any) -> Any:
    """Per-trace settings without IFBW and averaging (earlier versions); the traces left empty are dropped."""
    if not isinstance(traces, dict):
        return traces
    kept = {}
    for name, own in traces.items():
        if isinstance(own, dict):
            own = {key: value for key, value in own.items() if key not in OBSOLETE_TRACE_KEYS}
            if not own:
                continue
        kept[name] = own
    return kept


# display smoothing (0.18): per transmission line of the EUT and per column, RL (reflections) and TL (transmissions)
SMOOTHING_LINES: dict[str, dict[str, str]] = {
    "vna_acoplador": {"principal": "Línea principal", "acoplamiento": "Líneas de acoplamiento", "aislamiento": "Aislamiento"},
}
DEFAULT_SMOOTHING_LINES = {"dut": "Medida del DUT"}
SMOOTHING_COLUMNS: dict[str, tuple[str, ...]] = {
    "vna_2_puertos": ("rl", "tl"), "vna_transmision": ("tl",), "vna_1_puerto": ("rl",), "vna_acoplador": ("rl", "tl"),
    "vna_sonda_corriente": ("rl", "tl"), "vna_antena": ("rl", "tl"), "vna_lisn": ("rl", "tl"),
}  # fmt: skip


def smoothing_lines(algorithm: str | None) -> dict[str, str]:
    """The rows of the smoothing of an algorithm: the lines of a directional coupler, or the measurement of the DUT."""
    return SMOOTHING_LINES.get(str(algorithm), DEFAULT_SMOOTHING_LINES)


class LineSmoothing(_Section):
    """Display smoothing (% of the points) of the reflections (RL) and of the transmissions (TL) of a line."""

    rl_pct: float = Field(default=0.0, alias="rl_pct", ge=0, le=100)
    tl_pct: float = Field(default=0.0, alias="tl_pct", ge=0, le=100)


class TraceSettings(_Section):
    """Display smoothing of one trace (before 0.18); empty, that of «all traces»."""

    smoothing_pct: float | None = Field(default=None, alias="suavizado_pct", ge=0, le=100)

    @model_validator(mode="before")
    @classmethod
    def _drop_obsolete(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k not in OBSOLETE_TRACE_KEYS}
        return data


class SweepSettings(_Section):
    """Source power, IFBW and averaging of all the traces, and the display smoothing.

    The smoothing only changes how the traces are displayed; measurement,
    pass / fail and exported files use the traces as measured. Since 0.18 it
    is given per transmission line of the EUT (``suavizado_lineas``: the main
    line, the coupling lines and the isolation of a coupler; the measurement of
    the DUT otherwise) and per column, RL and TL. ``suavizado_activo: false``
    shows the traces as measured, the VSWR and the group delay too (otherwise
    always averaged over 1 % of the points, as the laboratory). Before 0.18 it
    was given for all the traces or per S-parameter (``suavizado_pct``,
    ``por_traza``, ``trazas``): read, turned into lines, and not written again.
    """

    power_dbm: float = Field(default=-10.0, alias="potencia_dbm")
    if_bandwidth: float = Field(default=1e3, alias="ifbw")
    averages: int = Field(default=1, alias="promedios", ge=1)
    smoothing_enabled: bool = Field(default=True, alias="suavizado_activo")
    lines: dict[str, LineSmoothing] = Field(default_factory=dict, alias="suavizado_lineas")
    # before 0.18: of all the traces, or of each S-parameter
    smoothing_pct: float = Field(default=0.0, alias="suavizado_pct", ge=0, le=100, exclude=True)
    per_trace: bool = Field(default=False, alias="por_traza", exclude=True)
    traces: dict[str, TraceSettings] = Field(default_factory=dict, alias="trazas", exclude=True)

    @model_validator(mode="before")
    @classmethod
    def _drop_frequencies(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = {k: v for k, v in data.items() if k not in OBSOLETE_SWEEP_KEYS}
            for key in ("trazas", "traces"):
                if key in data:
                    data[key] = _without_obsolete_trace_keys(data[key])
        return data

    @field_validator("if_bandwidth", mode="before")
    @classmethod
    def _ifbw(cls, value: Any) -> float:
        return parse_frequency(value)

    @field_serializer("if_bandwidth")
    def _ifbw_out(self, value: float) -> str:
        return format_frequency(value, decimal=".")

    def _legacy(self, name: str) -> float:
        """Display smoothing of an S-parameter as templates before 0.18 gave it."""
        own = self.traces.get(name) if self.per_trace else None
        return own.smoothing_pct if own and own.smoothing_pct is not None else self.smoothing_pct

    def adopt_legacy(self, algorithm: str | None) -> None:
        """The smoothing of before 0.18 (all the traces or per S-parameter) as that of the lines of ``algorithm``."""
        if self.lines or not (self.smoothing_pct or self.traces):
            return
        rl = max(self._legacy("S11"), self._legacy("S22"))
        tl = max(self._legacy("S21"), self._legacy("S12"))
        if rl or tl:
            self.lines = {line: LineSmoothing(rl_pct=rl, tl_pct=tl) for line in smoothing_lines(algorithm)}

    def line(self, line: str) -> tuple[float, float]:
        """(RL %, TL %) of a line; 0 with the smoothing off."""
        own = self.lines.get(line)
        if not self.smoothing_enabled or own is None:
            return 0.0, 0.0
        return own.rl_pct, own.tl_pct

    def trace(self, name: str) -> tuple[float, int, float]:
        """IFBW and averaging (those of all the traces) and display smoothing (% of the points) of an S-parameter of
        the measurement of the DUT: its RL or its TL."""
        rl, tl = self.line(next(iter(self.lines), "dut")) if self.lines else (0.0, 0.0)
        return self.if_bandwidth, self.averages, rl if name in ("S11", "S22") else tl

    def smoothing(self, traces: tuple[str, ...]) -> dict[str, float]:
        """Display smoothing of each S-parameter of the measurement of the DUT (only those with smoothing)."""
        values = {name: self.trace(name)[2] for name in traces}
        return {name: pct for name, pct in values.items() if pct > 0}

    def line_smoothing(self, algorithm: str | None) -> dict[str, tuple[float, float]]:
        """(RL %, TL %) of each line of the algorithm (those with smoothing)."""
        found = {line: self.line(line) for line in smoothing_lines(algorithm)}
        return {line: values for line, values in found.items() if any(values)}


class CalibrationSettings(_Section):
    method: Literal["automatico", "TOSM", "UOSM", "OSM", "normalizacion", "existente"] = Field(default="automatico", alias="metodo")
    save_on_vna: bool = Field(default=False, alias="guardar_en_vna")
    vna_cal_name: str = Field(default="CALELEKTRA_{ensayo}", alias="nombre_en_vna")


class VerificationSettings(_Section):
    active: bool = Field(default=True, alias="activa")
    s21_tolerance_db: float = Field(default=0.1, alias="tolerancia_s21_db", gt=0)
    s11_max_db: float = Field(default=-30.0, alias="s11_max_db")


class UncertaintySettings(_Section):
    """Uncertainty of the traces, from the uncertainty data file of the VNA (``calelektra.uncertainty``)."""

    active: bool = Field(default=True, alias="activa")
    coverage_factor: float = Field(default=2.0, alias="k", gt=0)
    trace_noise: bool = Field(default=True, alias="ruido_traza")
    temperature_stability: bool = Field(default=True, alias="estabilidad_temperatura")


class CableTolerances(_Section):
    """Acceptance criteria of a coaxial cable on its specification (``procedures/cable_specs.py``).

    Without them the limits of the insertion loss and the VSWR are the nominal values; the group delay is only
    evaluated with a tolerance. «ud» is the length of the specification of the cable (``longitud_normalizacion_k``).
    """

    insertion_loss_db: float | None = Field(default=None, alias="perdidas_insercion_db", ge=0)  # IL_max = A(f) + t
    insertion_loss_unit: Literal["dB", "dB/ud"] = Field(default="dB", alias="perdidas_insercion_unidad")  # dB/ud: t · L/ud
    vswr_pct: float | None = Field(default=None, alias="vswr_pct", ge=0)  # VSWR_max = VSWR_cable · (1 + t/100)
    # on the VSWR of the assembled cable (the laboratory) or on that of each connector, before the sum
    vswr_on: Literal["cable", "conectores"] = Field(default="cable", alias="vswr_sobre")
    group_delay: float | None = Field(default=None, alias="retardo_grupo", ge=0)  # |τ(f) − τ₀| ≤ t
    group_delay_unit: Literal["ns", "ns/ud"] = Field(default="ns", alias="retardo_grupo_unidad")  # ns/ud: t · L/ud

    @property
    def given(self) -> bool:
        return self.insertion_loss_db is not None or self.vswr_pct is not None or self.group_delay is not None


DEFAULT_REPORT_TEMPLATE = "informes/certificado_cable.docx"
REPORT_TEMPLATES = {  # the Word template of the library for each algorithm with a certificate
    "vna_2_puertos": DEFAULT_REPORT_TEMPLATE,
    "vna_acoplador": "informes/certificado_acoplador.docx",
    "vna_sonda_corriente": "informes/certificado_sonda_corriente.docx",
    "vna_antena": "informes/certificado_antena.docx",
    "vna_lisn": "informes/certificado_lisn.docx",
}
ATTENUATOR_REPORT_TEMPLATE = "informes/certificado_atenuador.docx"  # a 2-port test of an attenuator (0.19)
JIG_REPORT_TEMPLATE = "informes/certificado_jig.docx"  # a 2-port test of a JIG of calibration (0.21)


class ReportSettings(_Section):
    """Calibration certificate of a cable or a coupler (``procedures/report.py``): what the test record does not say."""

    template: str | None = Field(default=None, alias="plantilla")  # Word template, relative to the library
    procedure: str | None = Field(default=None, alias="procedimiento")  # code of the calibration procedure of the lab
    interval: str | None = Field(default=None, alias="intervalo")  # calibration interval of the EUT (Anual, Bienal…)
    frequencies: int | list[str] | None = Field(default=None, alias="frecuencias")  # rows of the tables: number or list
    ambient_sensor: str | None = Field(default=None, alias="sonda_ambiental")  # equipment of the probe of the conditions

    @model_validator(mode="before")
    @classmethod
    def _drop_obsolete(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k not in OBSOLETE_REPORT_KEYS}
        return data

    @field_validator("frequencies", mode="before")
    @classmethod
    def _frequencies(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)):
            return [str(item) for item in value]
        return value

    @property
    def template_path(self) -> str:
        return self.template or DEFAULT_REPORT_TEMPLATE


class ExportSettings(_Section):
    data_format: Literal["RI", "MA", "DB"] = Field(default="RI", alias="formato")
    frequency_unit: Literal["HZ", "KHZ", "MHZ", "GHZ"] = Field(default="HZ", alias="unidad_frecuencia")
    filename: str = Field(default="{dut}_{fecha}", alias="nombre_fichero")
    csv: bool = True


class ProcedureTemplate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="allow")

    format: str = Field(default="calelektra/procedimiento@0.3", alias="formato")
    id: str
    name: str = Field(alias="nombre")
    version: str = "1.0"
    status: str | None = Field(default=None, alias="estado")
    description: str | None = Field(default=None, alias="descripcion")
    algorithm: Literal["vna_2_puertos", "vna_transmision", "vna_1_puerto", "vna_acoplador", "vna_sonda_corriente", "vna_antena", "vna_lisn"] = Field(
        alias="algoritmo"
    )
    group_id: str | None = Field(default=None, alias="grupo")  # the group of its EUT (catalogo/grupos/)
    # frequencies of the test: those of the hardware setup, reduced to this range (never widened)
    test_range: FrequencyRangeField | None = Field(default=None, alias="rango_ensayo")
    # acceptance criteria of a directional coupler: tolerance of the coupling, directivity, IL, isolation, RL
    # the additional tolerances on the extreme values of the specification of a coupler (0.18): «tolerancias_adicionales»
    coupler_criteria: dict[str, Any] = Field(default_factory=dict, alias="criterios_acoplador")
    # the additional tolerances on the extreme values of the specification of an attenuator (0.19): «tolerancias_adicionales»
    attenuator_criteria: dict[str, Any] = Field(default_factory=dict, alias="criterios_atenuador")
    # a current probe (0.21): «tolerancia_db» (± dB around the nominal curve), «factor» (V/I or I/V), «sentido_rev»
    probe_criteria: dict[str, Any] = Field(default_factory=dict, alias="criterios_sonda")
    # the calibration of a JIG (0.21): the additional tolerances on its specification («tolerancias_adicionales»)
    jig_criteria: dict[str, Any] = Field(default_factory=dict, alias="criterios_jig")
    # the calibration of an antenna (0.23): standard, method, geometry, meters of distance, height and angle, budget
    antenna: AntennaSettings | None = Field(default=None, alias="antena")
    # the calibration of a LISN (0.24): lines, mains terminal, voltage division factor, isolation and tolerances
    lisn: LisnSettings | None = Field(default=None, alias="lisn")
    # preferred hardware setup (the one chosen by default among those compatible) and EUT by default
    setup_id: str | None = Field(default=None, alias="hardware_setup")
    eut_id: str | None = Field(default=None, alias="eut")
    # ports of the EUT on P1, P2… (empty: the order of its category, e.g. A, B of a cable)
    eut_ports: list[str] = Field(default_factory=list, alias="puertos_eut")
    # directional coupler: port pairs measured, (port on P1, port on P2); empty: In–Out, In–Coupl. Fwd, Out–Coupl. Fwd
    pairs: list[tuple[str, str]] = Field(default_factory=list, alias="pares")
    sweep: SweepSettings = Field(default_factory=SweepSettings, alias="barrido")
    calibration: CalibrationSettings = Field(default_factory=CalibrationSettings, alias="calibracion")
    verification: VerificationSettings = Field(default_factory=VerificationSettings, alias="verificacion")
    uncertainty: UncertaintySettings = Field(default_factory=UncertaintySettings, alias="incertidumbre")
    cable_tolerances: CableTolerances = Field(default_factory=CableTolerances, alias="tolerancias_cable")  # cable by formula
    report: ReportSettings = Field(default_factory=ReportSettings, alias="informe")  # calibration certificate
    export: ExportSettings = Field(default_factory=ExportSettings, alias="exportacion")
    options: dict[str, Any] = Field(default_factory=dict, alias="opciones")

    _source_path: Path | None = PrivateAttr(default=None)

    @model_validator(mode="before")
    @classmethod
    def _drop_obsolete(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k not in OBSOLETE_TEMPLATE_KEYS}
        return data

    @model_validator(mode="after")
    def _smoothing_of_the_lines(self) -> "ProcedureTemplate":
        self.sweep.adopt_legacy(self.algorithm)  # the smoothing per trace of before 0.18, per line
        if self.algorithm == "vna_antena" and self.antenna is None:
            self.antenna = AntennaSettings()
        if self.algorithm == "vna_lisn" and self.lisn is None:
            self.lisn = LisnSettings()
        return self

    @field_validator("version", mode="before")
    @classmethod
    def _version_as_text(cls, value: Any) -> str:
        return str(value)

    @field_validator("pairs", mode="before")
    @classmethod
    def _current_port_names(cls, value: Any) -> Any:
        """Pairs written with the names of the ports before 0.8.3 (ENTRADA, SALIDA…)."""
        if isinstance(value, list):
            return [[LEGACY_COUPLER_PORTS.get(port, port) for port in pair] if isinstance(pair, (list, tuple)) else pair for pair in value]
        return value

    @property
    def source_path(self) -> Path | None:
        return self._source_path

    def set_source_path(self, path: Path | None) -> None:
        self._source_path = path

    @property
    def traces(self) -> tuple[str, ...]:
        return TRACES[self.algorithm]

    def measured_pairs(self) -> list[tuple[str, str]]:
        """Port pairs of a directional coupler test (the default ones if the template does not say)."""
        if self.algorithm != "vna_acoplador":
            return []
        return [tuple(pair) for pair in self.pairs] or list(DEFAULT_COUPLER_PAIRS)  # type: ignore[misc]

    def to_yaml_dict(self) -> dict[str, Any]:
        data = self.model_dump(by_alias=True, exclude_none=True, mode="json")
        tolerances = data.get("tolerancias_cable") or {}
        for key, default in (("vswr_sobre", "cable"), ("perdidas_insercion_unidad", "dB"), ("retardo_grupo_unidad", "ns")):
            if tolerances.get(key) == default:  # the defaults
                tolerances.pop(key)
        if not tolerances:
            data.pop("tolerancias_cable", None)
        if data.get("informe") == ReportSettings().model_dump(by_alias=True, exclude_none=True, mode="json"):
            data.pop("informe", None)
        if self.antenna is not None:
            data["antena"] = self.antenna.to_yaml_dict()
        if self.lisn is not None:
            data["lisn"] = self.lisn.to_yaml_dict()
        return data
