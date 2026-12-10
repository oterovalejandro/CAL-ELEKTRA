"""The specification of the antenna factor of the AUC (0.23.1, ``docs/24`` §6).

The manufacturer declares the antenna factor of the model with its tolerance: a ``.afcal`` (``antennas/data.py``:
Freq(Hz), AF(dB), Unc(dB), separated by tabs) whose Unc is the tolerance ± (``especificacion_factor_antena`` of the
model, written by its form in ``catalogo/factores_antena/<modelo>.afcal``). The test template adds
``antena.tolerancia_adicional_db`` (t_A). At each frequency of the test inside the file:

    AF_esp(f) − T(f) − t_A  ≤  AF(f)  ≤  AF_esp(f) + T(f) + t_A

with AF_esp and T interpolated linearly in frequency between the points of the file; outside the file the factor is
not evaluated (a file of a single point, only at its frequency). As in every certificate the verdict uses the value
of each point and not value ± U: a point that passes only without its uncertainty gives the comment of
``conformity.uncertainty_comment``.

The file of a loop is in dB(S/m); a test template in dB(pT/µV) converts it (+1,98 dB, B = µ0·H).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from calelektra.antennas import factor as af
from calelektra.antennas.data import (
    AntennaDataError,
    AntennaFactorData,
    read_antenna_factor,
)
from calelektra.catalog.library import Library
from calelektra.catalog.model import Equipment
from calelektra.core.units import format_frequency
from calelektra.procedures.conformity import (
    TOLERANCE_SENTENCE,
    depends_on_uncertainty,
    uncertainty_comment,
)
from calelektra.procedures.coupler import (
    CouplerTrace,
    Criterion,
    _margin,
    evaluate_points,
)

SPEC_FIELD = "especificacion_factor_antena"  # of the model: the .afcal of the manufacturer
CALIBRATED_FIELD = "factor_antena"  # of a unit (a standard antenna): the .afcal of its certificate
SPEC_FOLDER = "catalogo/factores_antena"  # where the forms write them
TRACE = "af"
LIMITS = ("af_low", "af_high")
PARAMETER = "factor de antena"  # in the comments of the certificate


def _comma(value: float, digits: int = 2) -> str:
    text = f"{value:.{digits}f}".rstrip("0").rstrip(".") if digits else f"{value:.0f}"
    return text.replace(".", ",")


@dataclass
class AntennaFactorSpec:
    """The antenna factor declared by the manufacturer (``data``: AF and its tolerance in Unc) and the additional
    tolerance of the test template, in the unit of the result of the test."""

    data: AntennaFactorData
    path: Path  # the file read: in the library, or the copy kept with the test
    model: str | None = None  # the model that declares it
    additional_db: float = 0.0  # t_A of the test template
    unit: str = "dB(1/m)"  # of the result (that of the file, but dB(pT/µV) for a loop in those units)
    offset_db: float = 0.0  # from the unit of the file to that of the result

    def nominal(self, f) -> np.ndarray:
        return self.data.factor(f) + self.offset_db

    def tolerance(self, f) -> np.ndarray:
        """T + t_A at ``f`` (NaN outside the file)."""
        return self.data.unc(f) + self.additional_db

    def inside(self, f) -> np.ndarray:
        return np.isfinite(self.nominal(f)) & np.isfinite(self.tolerance(f))

    def limits(self, f) -> dict[str, np.ndarray]:
        nominal, tolerance = self.nominal(f), self.tolerance(f)
        return {"af_low": nominal - tolerance, "af_high": nominal + tolerance}

    @property
    def span(self) -> tuple[float, float] | None:
        return self.data.span

    def declared_tolerance(self) -> tuple[float, float]:
        """The smallest and largest tolerance of the manufacturer in the file."""
        values = self.data.expanded_db[np.isfinite(self.data.expanded_db)]
        return (float(values.min()), float(values.max())) if values.size else (float("nan"), float("nan"))

    def tolerance_text(self, additional: bool = True) -> str:
        """«± 1,5 dB», «± 1 dB a ± 2 dB» (with t_A if ``additional``)."""
        low, high = self.declared_tolerance()
        extra = self.additional_db if additional else 0.0
        if not np.isfinite(low):
            return "—"
        if np.isclose(low, high):
            return f"± {_comma(low + extra)} dB"
        return f"± {_comma(low + extra)} dB a ± {_comma(high + extra)} dB"

    def criterion(self) -> Criterion:
        return Criterion("factor_antena", "Factor de antena", self.unit, (("AUC", TRACE),), LIMITS, "ventana")

    def criterion_text(self) -> str:
        text = f"factor de antena declarado {self.tolerance_text(additional=False)}"
        if self.additional_db:
            text += f" y {_comma(self.additional_db)} dB de tolerancia adicional"
        return text

    def criteria_lines(self) -> list[tuple[str, list[str]]]:
        """What the certificate writes in «Criterios de aceptación»."""
        span = self.span
        where = f"de {format_frequency(span[0])} a {format_frequency(span[1])}" if span and span[0] != span[1] else (f"a {format_frequency(span[0])}" if span else "")
        points = len(self.data.frequencies)
        lines = [
            (
                f"Factor de antena declarado por el fabricante{f' (modelo «{self.model}»)' if self.model else ''} {where}, "
                f"{points} punto{'s' if points != 1 else ''} interpolados linealmente en frecuencia, en {self.unit}"
            ),
            f"Tolerancia declarada: {self.tolerance_text(additional=False)}",
        ]
        if self.additional_db:
            lines.append(f"Tolerancia adicional de la plantilla de ensayo: {_comma(self.additional_db)} dB")
        lines.append(f"Límites: factor declarado {self.tolerance_text()}; fuera de las frecuencias declaradas no se evalúa")
        return [("Factor de antena", lines)]

    def tolerance_comments(self) -> list[str]:
        """The additional tolerance of the template, as the other certificates say it."""
        if not self.additional_db or self.span is None:
            return []
        low, high = self.span
        span = format_frequency(low, decimal=".") if np.isclose(low, high) else f"{format_frequency(low, decimal='.')} a {format_frequency(high, decimal='.')}"
        return [TOLERANCE_SENTENCE.format(span=span, value=f"{self.additional_db:g} dB adicionales", parameter="el factor de antena")]

    def to_record(self, kept: str | None = None) -> dict[str, Any]:
        low, high = self.declared_tolerance()
        data: dict[str, Any] = {
            "fichero": kept or self.path.name,
            "modelo": self.model,
            "unidad": self.unit,
            "tolerancia_adicional_db": self.additional_db,
            "puntos": len(self.data.frequencies),
            "rango_hz": list(self.span) if self.span else None,
            "tolerancia_db": {"min": round(low, 4), "max": round(high, 4)} if np.isfinite(low) else None,
        }
        if self.offset_db:
            data["conversion_db"] = round(self.offset_db, 4)
        return {key: value for key, value in data.items() if value is not None}


def spec_path(library: Library, equipment: Equipment | None) -> Path | None:
    """The .afcal of the specification of the model of ``equipment`` (None without one)."""
    value = library.field(equipment, SPEC_FIELD) if equipment is not None else None
    return library.root / str(value) if value else None


def offset_for(unit: str) -> float:
    """The file of a loop is in dB(S/m): to a result in dB(pT/µV)."""
    return af.MAGNETIC_FLUX_OFFSET_DB if unit == "dB(pT/µV)" else 0.0


def load_spec(path: Path, model: str | None, additional_db: float, unit: str) -> AntennaFactorSpec:
    """``AntennaDataError`` if the file cannot be read."""
    data = read_antenna_factor(path)
    return AntennaFactorSpec(data, Path(path), model, float(additional_db or 0.0), unit, offset_for(unit))


def resolve_spec(library: Library, eut: Equipment | None, additional_db: float, unit: str) -> AntennaFactorSpec | None:
    """The specification of the AUC: the .afcal of its model (``AntennaDataError`` if it cannot be read)."""
    path = spec_path(library, eut)
    if path is None:
        return None
    model = library.model_of(eut) if eut is not None else None
    return load_spec(path, model.id if model is not None else None, additional_db, unit)


def result_unit(method: str, flux_units: bool) -> str:
    """The unit of the factor a method gives (that of ``evaluate_antenna``)."""
    if method in ("celda_tem", "cuadros"):
        return "dB(pT/µV)" if flux_units else "dB(S/m)"
    return "dB(1/m)"


def spec_trace(results) -> CouplerTrace:
    """The factor of the AUC with its expanded uncertainty, as the criteria evaluate it."""
    return CouplerTrace(TRACE, "Factor de antena", results.unit, np.asarray(results.auc, dtype=float), np.asarray(results.expanded, dtype=float), "AUC")


def evaluate_antenna_spec(results, spec: AntennaFactorSpec) -> list[dict]:
    """The entry of the record (``evaluacion``) of the factor of the AUC against the specification."""
    f = np.asarray(results.frequencies, dtype=float)
    return evaluate_points(
        f, {TRACE: spec_trace(results)}, spec.limits(f), spec.inside(f), (spec.criterion(),), lambda _key: spec.criterion_text(),
        missing="no hay factor de la AUC",
    )


def uncertainty_parameters(results, spec: AntennaFactorSpec) -> list[str]:
    """[«factor de antena»] if a point passes with its value but not with value ± U."""
    f = np.asarray(results.frequencies, dtype=float)
    limits = spec.limits(f)
    trace = spec_trace(results)
    with np.errstate(invalid="ignore"):
        margins = _margin(trace.values, [limits[key] for key in LIMITS], "ventana")
    return [PARAMETER] if depends_on_uncertainty(margins, trace.uncertainty, spec.inside(f)).any() else []


def spec_uncertainty_comment(results, spec: AntennaFactorSpec | None) -> str | None:
    return uncertainty_comment(uncertainty_parameters(results, spec)) if spec is not None else None


__all__ = [
    "AntennaDataError",
    "AntennaFactorSpec",
    "CALIBRATED_FIELD",
    "SPEC_FIELD",
    "SPEC_FOLDER",
    "evaluate_antenna_spec",
    "load_spec",
    "resolve_spec",
    "result_unit",
    "spec_path",
    "spec_uncertainty_comment",
    "uncertainty_parameters",
]
