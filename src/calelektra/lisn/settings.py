"""The LISN settings of a test template (``lisn``) and the measurements of each line (0.24, ``docs/25``).

Each line of the LISN is calibrated on its own with respect to ground (the reference ground or the enclosure): the
LISN selects the line on its receiver port (a switch, manual or remote) and terminates the others in 50 Ω. With a
hardware setup of two paths (PR1 on the EUT terminal, PR2 on the receiver port):

- **impedance** (CISPR 16-1-2 4.2; MIL-STD-461G 4.3.6; ECSS-E-ST-20-07C 5.2.4): S11 at the EUT terminal of the line
  with the receiver port in 50 Ω (PR2) and the mains terminal open or short-circuited (``red``); S21 too;
- **voltage division factor** (CISPR 16-1-2 4.11 and A.8, figure A.6): the compensation (the T at the EUT terminal,
  PR2 reads its voltage, the receiver port in 50 Ω) and then the measurement (PR2 on the receiver port, the free arm of
  the T in 50 Ω): VDF = 20·lg|S21_comp/S21_div|; or calculated from the impedance measurement, 20·lg|(1 + S11)/S21|;
- **isolation** (CISPR 16-1-2 4.8, table 4 and figure H.1): PR1 on the mains terminal of the line, its EUT terminal in
  50 Ω, PR2 on the receiver port; the reference V1, once (the source with its adapter on 50 Ω: PR1 to PR2):
  isolation = 20·lg|S21_ref/S21_aisl| ≥ FD + A.

With one path (an ECSS LISN has no receiver port; or only the impedance) each line has only its impedance.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

KINDS = {
    "impedancia": "Impedancia",
    "compensacion": "Compensación del factor de división",
    "division": "Factor de división de tensión",
    "aislamiento": "Aislamiento",
    "referencia": "Referencia del aislamiento",
}
MAINS_STATES = {"abierta": "Borne de red abierto", "cortocircuito": "Borne de red en cortocircuito", "ambas": "Abierto y en cortocircuito"}
MAINS_TEXT = {"abierta": "red abierta", "cortocircuito": "red en cortocircuito"}
DIVISION_METHODS = {
    "compensacion": "Con compensación: T en el terminal EUT (CISPR 16-1-2 A.8, figura A.6)",
    "calculado": "Calculado de la medida de impedancia: 20·lg|(1 + S11)/S21|",
}
ISOLATION_MODES = {"norma": "Según la norma (CISPR 16-1-2: sí)", "si": "Sí", "no": "No"}
REFERENCE_NAME = "Referencia aislamiento"
LINES = ("L1", "L2", "L3", "N")


@dataclass(frozen=True)
class LisnMeasurement:
    """One measurement of a line (or the reference of the isolation)."""

    kind: str  # impedancia | compensacion | division | aislamiento | referencia
    line: str | None = None
    mains: str = "abierta"  # the mains terminal in an impedance measurement: abierta | cortocircuito

    @property
    def name(self) -> str:
        if self.kind == "referencia":
            return REFERENCE_NAME
        if self.kind == "impedancia":
            return f"{self.line} Z" + (" cc" if self.mains == "cortocircuito" else "")
        return f"{self.line} " + {"compensacion": "compensación", "division": "división", "aislamiento": "aislamiento"}[self.kind]

    @property
    def suffix(self) -> str:
        """For the names of the files: «L1_Z», «L1_Zcc», «L1_comp», «L1_div», «L1_aisl», «aisl_ref»."""
        if self.kind == "referencia":
            return "aisl_ref"
        if self.kind == "impedancia":
            return f"{self.line}_Z" + ("cc" if self.mains == "cortocircuito" else "")
        return f"{self.line}_" + {"compensacion": "comp", "division": "div", "aislamiento": "aisl"}[self.kind]

    @property
    def title(self) -> str:
        if self.kind == "referencia":
            return "Referencia V1 del aislamiento"
        if self.kind == "impedancia":
            return f"Línea {self.line} — impedancia ({MAINS_TEXT[self.mains]})"
        return f"Línea {self.line} — {KINDS[self.kind].lower()}"

    def to_record(self) -> dict[str, Any]:
        entry: dict[str, Any] = {"nombre": self.name, "tipo": self.kind}
        if self.line:
            entry["linea"] = self.line
        if self.kind == "impedancia":
            entry["red"] = self.mains
        return entry

    @classmethod
    def from_record(cls, entry: dict[str, Any]) -> LisnMeasurement:
        return cls(str(entry.get("tipo", "impedancia")), entry.get("linea"), str(entry.get("red", "abierta")))


def measurement_of(name: str) -> LisnMeasurement | None:
    """The measurement of a name («L1 Z cc», «N división», «Referencia aislamiento») or of a file suffix («L1_Zcc»)."""
    text = str(name).strip()
    if text in (REFERENCE_NAME, "aisl_ref"):
        return LisnMeasurement("referencia")
    line, _, rest = text.replace("_", " ").partition(" ")
    if line not in LINES:
        return None
    rest = rest.strip()
    found = {
        "Z": LisnMeasurement("impedancia", line),
        "Z cc": LisnMeasurement("impedancia", line, "cortocircuito"),
        "Zcc": LisnMeasurement("impedancia", line, "cortocircuito"),
        "compensación": LisnMeasurement("compensacion", line),
        "comp": LisnMeasurement("compensacion", line),
        "división": LisnMeasurement("division", line),
        "div": LisnMeasurement("division", line),
        "aislamiento": LisnMeasurement("aislamiento", line),
        "aisl": LisnMeasurement("aislamiento", line),
    }
    return found.get(rest)


class _Section(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class LisnTolerances(_Section):
    impedance_pct: float | None = Field(default=None, alias="impedancia_pct", ge=0)  # ± % of |Z|
    phase_deg: float | None = Field(default=None, alias="fase_deg", ge=0)  # ± ° of the phase

    @property
    def given(self) -> bool:
        return self.impedance_pct is not None or self.phase_deg is not None


class DivisionSettings(_Section):
    active: bool = Field(default=True, alias="activa")
    method: Literal["compensacion", "calculado"] = Field(default="compensacion", alias="metodo")
    tolerance_db: float | None = Field(default=None, alias="tolerancia_db", ge=0)  # ± dB around the nominal; none: a calibration


class IsolationSettings(_Section):
    mode: Literal["norma", "si", "no"] = Field(default="norma", alias="medir")  # norma: when the standard requires it (CISPR)
    reference: bool = Field(default=True, alias="referencia")  # V1 of CISPR 16-1-2 4.8.2: the source with its adapter on 50 Ω

    @field_validator("mode", mode="before")
    @classmethod
    def _yes_no(cls, value: Any) -> Any:
        if value is True:  # «medir: sí» of YAML is a boolean
            return "si"
        if value is False:
            return "no"
        return value


class LisnSettings(_Section):
    """``lisn`` of a test template: the lines, the state of the mains terminal, the division factor and the isolation."""

    lines: list[str] = Field(default_factory=list, alias="lineas")  # empty: all the lines of the EUT
    mains: Literal["abierta", "cortocircuito", "ambas"] = Field(default="abierta", alias="red")
    division: DivisionSettings = Field(default_factory=DivisionSettings, alias="division")
    isolation: IsolationSettings = Field(default_factory=IsolationSettings, alias="aislamiento")
    # where neither the specification nor the equipment give one (ECSS: the tolerance of the test plan)
    tolerances: LisnTolerances = Field(default_factory=LisnTolerances, alias="tolerancias")
    additional: LisnTolerances = Field(default_factory=LisnTolerances, alias="tolerancias_adicionales")  # on top of the tolerance

    @field_validator("lines", mode="before")
    @classmethod
    def _lines(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [part.strip() for part in value.replace(";", ",").split(",") if part.strip()]
        return value

    @field_validator("mains", mode="before")
    @classmethod
    def _mains(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)) and set(value) == {"abierta", "cortocircuito"}:
            return "ambas"
        if isinstance(value, (list, tuple)) and len(value) == 1:
            return value[0]
        return value

    @property
    def mains_states(self) -> list[str]:
        return ["abierta", "cortocircuito"] if self.mains == "ambas" else [self.mains]

    def isolation_measured(self, required_by_standard: bool) -> bool:
        return self.isolation.mode == "si" or (self.isolation.mode == "norma" and required_by_standard)

    def chosen_lines(self, available: list[str]) -> tuple[list[str], list[str]]:
        """The lines to calibrate (those of the template that the EUT has, in its order) and those it does not have."""
        if not self.lines:
            return list(available), []
        missing = [line for line in self.lines if available and line not in available]
        chosen = [line for line in (available or self.lines) if line in self.lines]
        return chosen, missing

    def measurements(self, lines: list[str], receiver: bool, isolation: bool) -> list[LisnMeasurement]:
        """The measurements of the test: ``receiver``, the setup has PR2 for the receiver port; ``isolation``, measured."""
        plan: list[LisnMeasurement] = []
        if receiver and isolation and self.isolation.reference:
            plan.append(LisnMeasurement("referencia"))
        for line in lines:
            plan.extend(LisnMeasurement("impedancia", line, state) for state in self.mains_states)
            if receiver and self.division.active and self.division.method == "compensacion":
                plan += [LisnMeasurement("compensacion", line), LisnMeasurement("division", line)]
            if receiver and isolation:
                plan.append(LisnMeasurement("aislamiento", line))
        return plan

    def to_yaml_dict(self) -> dict[str, Any]:
        data = self.model_dump(by_alias=True, exclude_none=True, mode="json")
        for key in ("tolerancias", "tolerancias_adicionales"):
            if not data.get(key):
                data.pop(key, None)
        if not data.get("lineas"):
            data.pop("lineas", None)
        return data


__all__ = [
    "DIVISION_METHODS",
    "ISOLATION_MODES",
    "KINDS",
    "LINES",
    "MAINS_STATES",
    "MAINS_TEXT",
    "REFERENCE_NAME",
    "DivisionSettings",
    "IsolationSettings",
    "LisnMeasurement",
    "LisnSettings",
    "LisnTolerances",
    "measurement_of",
]
