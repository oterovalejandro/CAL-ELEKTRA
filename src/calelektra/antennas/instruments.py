"""The meters of distance, height and angle of an antenna calibration (not in the inventory).

Each meter is a list of components of uncertainty that the laboratory fills in (its calibration certificate, its
resolution, how it is read, how it is placed on the reference points…), each with its type:

- ``expandida``: an expanded uncertainty U with its coverage factor k → u = U/k;
- ``normal``: a standard deviation (type A, or a standard uncertainty) → u = s;
- ``rectangular``: a semi-range a (limits ±a, all values equally likely) → u = a/√3;
- ``triangular``: a semi-range a, values near the centre more likely → u = a/√6;
- ``en_u``: a semi-range a, values near the limits more likely (U-shaped) → u = a/√2;
- ``resolucion``: the resolution r of a reading (an interval of width r) → u = r/(2√3).

The standard uncertainty of the meter is the root sum of squares, u = √Σ u_i², in m (distance and height) or in
degrees (angle). ``budget.py`` derives its contribution in dB from the geometry of the pair and the antennas.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ComponentKind = Literal["expandida", "normal", "rectangular", "triangular", "en_u", "resolucion"]
COMPONENT_KINDS: dict[str, str] = {
    "expandida": "Incertidumbre expandida U (k)",
    "normal": "Desviación típica (normal)",
    "rectangular": "Semiintervalo ±a (rectangular)",
    "triangular": "Semiintervalo ±a (triangular)",
    "en_u": "Semiintervalo ±a (en U)",
    "resolucion": "Resolución r",
}
DIVISORS: dict[str, float] = {
    "normal": 1.0,
    "rectangular": math.sqrt(3),
    "triangular": math.sqrt(6),
    "en_u": math.sqrt(2),
    "resolucion": 2 * math.sqrt(3),
}
METERS: dict[str, tuple[str, str]] = {  # key: (label, unit)
    "distancia": ("Medidor de distancia", "m"),
    "altura": ("Medidor de altura", "m"),
    "angulo": ("Medidor de ángulo", "°"),
}


class _Model(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class MeterComponent(_Model):
    """One component of the uncertainty of a meter, in its unit (m or °)."""

    name: str = Field(alias="nombre")
    value: float = Field(default=0.0, alias="valor", ge=0)
    kind: ComponentKind = Field(default="rectangular", alias="tipo")
    coverage: float = Field(default=2.0, alias="k", gt=0)  # only for «expandida»

    @property
    def divisor(self) -> float:
        return self.coverage if self.kind == "expandida" else DIVISORS[self.kind]

    @property
    def standard(self) -> float:
        return self.value / self.divisor


class Meter(_Model):
    """A meter of distance, height or angle: what it is and the components of its uncertainty."""

    description: str = Field(default="", alias="descripcion")
    components: list[MeterComponent] = Field(default_factory=list, alias="componentes")

    @property
    def standard(self) -> float:
        """u = √Σ u_i² (m or °)."""
        return math.sqrt(sum(component.standard**2 for component in self.components))

    def to_yaml_dict(self) -> dict:
        return self.model_dump(by_alias=True, mode="json")


def meter_text(key: str, meter: Meter) -> str:
    label, unit = METERS[key]
    return f"{label}: u = {meter.standard:.4g} {unit}"
