"""The antenna settings of a test template (``antena``): standard, method, geometry, meters and budget (0.23).

The measurements of each method, each one between the two calibrated planes (PR1 on P1 transmits, PR2 on P2
receives):

- three antennas (TAM): 2→1, 3→1 and 3→2; 1 is the AUC (the EUT), 2 the antenna of the role ``antena_tx`` and 3 that of
  ``antena_aux`` of the setup: the factors of the three come out;
- standard antenna (SAM): the transmitting antenna ``antena_tx`` and, in the same place, the STA (``antena_aux``, with
  its certificate) and then the AUC;
- two identical antennas: the twin of the AUC (``antena_aux``) transmits to it;
- ECSM: V_D (the T-connector on P2) and V_L (the output of the matching unit of the monopole on P2), the dummy antenna
  of capacitance C_a between them;
- TEM cell: the output of the cell on P2 (its field) and the loop on P2 (the cell ended in 50 Ω);
- two coaxial loops: the transmitting loop (``antena_tx``) on P1, the AUC on P2.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from calelektra.antennas.budget import BudgetRow
from calelektra.antennas.defaults import METHODS, RADIATED_METHODS, STANDARD_METHODS, STANDARDS, default_budget, default_meters
from calelektra.antennas.instruments import Meter

TRANSMIT_ROLE = "antena_tx"  # antenna 2 of the TAM, the transmitting antenna of the SAM, the transmitting loop
AUXILIARY_ROLE = "antena_aux"  # antenna 3 of the TAM, the STA of the SAM, the twin of two identical antennas
EUT = "dut"
# (name, role of the antenna on PR1, role of the antenna on PR2)
MEASUREMENT_PLANS: dict[str, list[tuple[str, str | None, str | None]]] = {
    "tam": [("2→1", TRANSMIT_ROLE, EUT), ("3→1", AUXILIARY_ROLE, EUT), ("3→2", AUXILIARY_ROLE, TRANSMIT_ROLE)],
    "sam": [("STA", TRANSMIT_ROLE, AUXILIARY_ROLE), ("AUC", TRANSMIT_ROLE, EUT)],
    "identicas": [("Gemela→AUC", AUXILIARY_ROLE, EUT)],
    "ecsm": [("Directa", None, None), ("Antena", None, EUT)],
    "celda_tem": [("Celda", None, None), ("Cuadro", None, EUT)],
    "cuadros": [("Cuadros", TRANSMIT_ROLE, EUT)],
}
TAM_NAMES = {EUT: "1", TRANSMIT_ROLE: "2", AUXILIARY_ROLE: "3"}  # the numbers of the antennas in CISPR 16-1-6 Eq. 31
ROLE_NEEDS: dict[str, tuple[str, ...]] = {  # the roles of antennas of the setup each method needs
    "tam": (TRANSMIT_ROLE, AUXILIARY_ROLE),
    "sam": (TRANSMIT_ROLE, AUXILIARY_ROLE),
    "identicas": (AUXILIARY_ROLE,),
    "ecsm": (),
    "celda_tem": (),
    "cuadros": (TRANSMIT_ROLE,),
}
ROLE_NAMES = {
    ("tam", TRANSMIT_ROLE): "antena 2",
    ("tam", AUXILIARY_ROLE): "antena 3",
    ("sam", TRANSMIT_ROLE): "antena emisora",
    ("sam", AUXILIARY_ROLE): "antena patrón (STA)",
    ("identicas", AUXILIARY_ROLE): "antena gemela",
    ("cuadros", TRANSMIT_ROLE): "cuadro emisor",
}
NEAR_FIELD = {"corregir": "Corregir (e0 del dipolo, CISPR C.31 / ARP958 D.2)", "incertidumbre": "Sin corregir: a la incertidumbre", "omitir": "No considerar"}
PHASE_CENTRE = {"corregir": "Corregir (d entre centros de fase)", "incertidumbre": "Sin corregir: a la incertidumbre", "omitir": "No considerar"}
LOOP_FORMULAS = {"promediada": "ARP958 ec. 12 (promediada en el cuadro receptor, 1 m)", "eje": "ARP958 6.1 (en el eje, RS101/RE101)"}


def default_distance(standard: str, method: str, kind: str | None = None) -> float:
    """The separation of the methods of the standards: ARP958 at 1 m; CISPR 16-1-6: biconicals at 10 m (9.2.4),
    LPDA at 2,5 m (9.4.2), horns at 3 m (9.5) and the SAM in a FAR at 5 m (9.2)."""
    if standard == "arp958" or method == "cuadros":
        return 1.0
    if method == "sam":
        return 5.0
    if kind in ("log_periodica", "hibrida"):
        return 2.5
    if kind in ("bocina", "bocina_estandar", "espiral_logaritmica"):
        return 3.0
    return 10.0


class AntennaSettings(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    standard: Literal["cispr_16_1_6", "arp958"] = Field(default="cispr_16_1_6", alias="norma")
    method: Literal["tam", "sam", "identicas", "ecsm", "celda_tem", "cuadros"] = Field(default="tam", alias="metodo")
    distance_m: float | None = Field(default=None, alias="distancia_m", gt=0)  # between the reference points (or apertures)
    height_m: float | None = Field(default=None, alias="altura_m", gt=0)  # of the antennas, for the operator
    polarization: Literal["V", "H"] = Field(default="V", alias="polarizacion")
    near_field: Literal["corregir", "incertidumbre", "omitir"] = Field(default="corregir", alias="campo_cercano")
    phase_centre: Literal["corregir", "incertidumbre", "omitir"] = Field(default="corregir", alias="centro_fase")
    lpda_correction: bool = Field(default=True, alias="correccion_lpda")  # ARP958 D.1, LPDA calibrated at 1 m tip to tip
    circular_to_linear: bool = Field(default=False, alias="circular_a_lineal")  # +3,01 dB: a circular antenna for linear fields
    capacitance_pf: float | None = Field(default=None, alias="capacidad_pf", gt=0)  # ECSM: C_a; None, Eq. 4 with the rod
    divider: bool = Field(default=False, alias="divisor")  # ECSM: the dummy antenna of G.2.6 gives h_e (F_ac = V_D − V_L)
    housing_m: float = Field(default=0.0, alias="altura_carcasa_m", ge=0)  # ECSM: h_b, half of it added to h_e (Eq. 6)
    septum_m: float | None = Field(default=None, alias="septo_m", gt=0)  # TEM cell: b, from the septum to the wall
    loop_formula: Literal["promediada", "eje"] = Field(default="promediada", alias="formula_cuadros")
    loop_distance_m: float | None = Field(default=None, alias="distancia_cuadros_m", gt=0)  # between the centres
    flux_units: bool = Field(default=False, alias="unidades_b")  # loops: dB(pT/µV) instead of dB(S/m)
    additional_tolerance_db: float = Field(default=0.0, alias="tolerancia_adicional_db", ge=0)  # on that of the manufacturer (0.23.1)
    meters: dict[str, Meter] = Field(default_factory=default_meters, alias="medidores")
    budget: list[BudgetRow] = Field(default_factory=list, alias="presupuesto")  # empty: that of the method by default

    @model_validator(mode="before")
    @classmethod
    def _defaults_of_the_meters(cls, data: Any) -> Any:
        if isinstance(data, dict):
            for key in ("campo_cercano", "centro_fase", "near_field", "phase_centre"):
                if data.get(key) is False or data.get(key) == "no":  # «no» without quotes is a boolean in YAML
                    data = {**data, key: "omitir"}
        if isinstance(data, dict) and isinstance(data.get("medidores"), dict):
            meters = {key: meter.to_yaml_dict() for key, meter in default_meters().items()}
            meters.update(data["medidores"])  # a meter not written keeps the one by default
            data = {**data, "medidores": meters}
        return data

    @property
    def radiated(self) -> bool:
        return self.method in RADIATED_METHODS

    @property
    def method_name(self) -> str:
        return METHODS[self.method]

    @property
    def standard_name(self) -> str:
        return STANDARDS[self.standard]

    def problems(self) -> list[str]:
        """What does not fit: a method that the standard does not have."""
        if self.method not in STANDARD_METHODS[self.standard]:
            names = ", ".join(METHODS[m] for m in STANDARD_METHODS[self.standard])
            return [f"«{self.method_name}» no es un método de {self.standard_name} (métodos: {names})"]
        return []

    def distance(self, kind: str | None = None) -> float:
        if self.method == "cuadros":
            return self.loop_distance_m or 1.0
        return self.distance_m or default_distance(self.standard, self.method, kind)

    def near_field_applied(self) -> bool:
        return self.radiated and self.near_field == "corregir"

    def budget_rows(self, kind: str | None = None) -> list[BudgetRow]:
        return list(self.budget) or default_budget(self.method, self.standard, kind)

    def measurements(self) -> list[tuple[str, str | None, str | None]]:
        return MEASUREMENT_PLANS[self.method]

    def role_name(self, role: str) -> str:
        return ROLE_NAMES.get((self.method, role), role)

    def to_yaml_dict(self) -> dict[str, Any]:
        data = self.model_dump(by_alias=True, exclude_none=True, mode="json")
        data["medidores"] = {key: meter.to_yaml_dict() for key, meter in self.meters.items()}
        data["presupuesto"] = [row.to_yaml_dict() for row in self.budget]
        if not data["presupuesto"]:
            data.pop("presupuesto")
        return data
