"""The specification of the antenna factor of the AUC (0.23.1 and 0.23.2, ``docs/24`` §6).

The criteria are an antenna factor with its tolerance: a ``.afcal`` (``antennas/data.py``: Freq(Hz), AF(dB), Unc(dB),
separated by tabs) whose Unc is the tolerance ± (``especificacion_factor_antena``). The manufacturer declares one in
the model (its form writes ``catalogo/factores_antena/<modelo>.afcal``); an EUT can have its own (0.23.2: its form
writes ``servicios/<LE>/especificacion_factor_antena.afcal``), for example the factor of its initial calibration with
a tolerance (``spec_from_calibration``), and then it is the one used. ``referencia_especificacion_factor`` says where
they come from. The test template adds ``antena.tolerancia_adicional_db`` (t_A). At each frequency of the test
inside the file:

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

SPEC_FIELD = "especificacion_factor_antena"  # of the model or of an EUT: the .afcal of the criteria
REFERENCE_FIELD = "referencia_especificacion_factor"  # where the criteria come from (a datasheet, the initial calibration)
CALIBRATED_FIELD = "factor_antena"  # of a unit (a standard antenna): the .afcal of its certificate
SPEC_FOLDER = "catalogo/factores_antena"  # where the forms of the catalog write them
EUT_SPEC_FILE = "especificacion_factor_antena.afcal"  # that of an EUT, in its folder servicios/<LE>/ (0.23.2)
OWN_ORIGINS = ("eut", "equipo")  # the EUT (or the unit) has its own criteria
TRACE = "af"
LIMITS = ("af_low", "af_high")
PARAMETER = "factor de antena"  # in the comments of the certificate


def _comma(value: float, digits: int = 2) -> str:
    text = f"{value:.{digits}f}".rstrip("0").rstrip(".") if digits else f"{value:.0f}"
    return text.replace(".", ",")


@dataclass
class AntennaFactorSpec:
    """The antenna factor of the criteria (``data``: AF and its tolerance in Unc) and the additional tolerance of the
    test template, in the unit of the result of the test. It is the one declared by the manufacturer (``origin``
    «modelo» or «grupo») or one of the EUT itself (0.23.2, ``origin`` «eut» or «equipo»: for example the factor of its
    initial calibration with a tolerance)."""

    data: AntennaFactorData
    path: Path  # the file read: in the library, or the copy kept with the test
    model: str | None = None  # the model of the AUC
    additional_db: float = 0.0  # t_A of the test template
    unit: str = "dB(1/m)"  # of the result (that of the file, but dB(pT/µV) for a loop in those units)
    offset_db: float = 0.0  # from the unit of the file to that of the result
    origin: str = "modelo"  # modelo | grupo | eut | equipo
    owner: str | None = None  # the EUT (or the unit) whose own criteria they are
    reference: str | None = None  # where they come from: «hoja de datos rev. B», «calibración inicial (LE…_2025_03)»

    @property
    def own(self) -> bool:
        return self.origin in OWN_ORIGINS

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
        """The smallest and largest tolerance of the file."""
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

    # the words of each origin
    @property
    def adjective(self) -> str:
        return "de referencia" if self.own else "declarado"

    def column_title(self) -> str:
        """The heading of the column of the tables: «Factor declarado» or «Factor de referencia»."""
        return f"Factor {self.adjective}"

    def source_text(self) -> str:
        """«el factor declarado por el fabricante» or «el factor de referencia del EUT «LE9701.001»»."""
        if self.own:
            return f"el factor de referencia del EUT «{self.owner}»" if self.owner else "el factor de referencia del EUT"
        return "el factor declarado por el fabricante"

    def title(self) -> str:
        """The sentence before the criteria in the certificate."""
        if self.own:
            owner = f" «{self.owner}»" if self.owner else ""
            return f"Respecto al factor de antena de referencia del EUT{owner} y su tolerancia:"
        return "Respecto al factor de antena declarado por el fabricante y su tolerancia:"

    def criterion(self) -> Criterion:
        return Criterion("factor_antena", "Factor de antena", self.unit, (("AUC", TRACE),), LIMITS, "ventana")

    def criterion_text(self) -> str:
        text = f"factor de antena {self.adjective} {self.tolerance_text(additional=False)}"
        if self.additional_db:
            text += f" y {_comma(self.additional_db)} dB de tolerancia adicional"
        return text

    def criteria_lines(self) -> list[tuple[str, list[str]]]:
        """What the certificate writes in «Criterios de aceptación»."""
        span = self.span
        where = f"de {format_frequency(span[0])} a {format_frequency(span[1])}" if span and span[0] != span[1] else (f"a {format_frequency(span[0])}" if span else "")
        points = len(self.data.frequencies)
        detail = f"{where}, {points} punto{'s' if points != 1 else ''} interpolados linealmente en frecuencia, en {self.unit}"
        if self.own:
            owner = f" «{self.owner}»" if self.owner else ""
            first = f"Factor de antena de referencia del EUT{owner}" + (f" ({self.reference})" if self.reference else "") + f" {detail}"
            tolerance = f"Tolerancia: {self.tolerance_text(additional=False)}"
        else:
            model = f" (modelo «{self.model}»)" if self.model else ""
            first = f"Factor de antena declarado por el fabricante{model}" + (f", {self.reference}," if self.reference else "") + f" {detail}"
            tolerance = f"Tolerancia declarada: {self.tolerance_text(additional=False)}"
        lines = [first, tolerance]
        if self.additional_db:
            lines.append(f"Tolerancia adicional de la plantilla de ensayo: {_comma(self.additional_db)} dB")
        lines.append(f"Límites: factor {self.adjective} {self.tolerance_text()}; fuera de sus frecuencias no se evalúa")
        return [("Factor de antena", lines)]

    def describe(self) -> str:
        """One line for the forms: where it comes from, its points, its span and its tolerance."""
        span = self.span
        where = f"de {format_frequency(span[0])} a {format_frequency(span[1])}" if span and span[0] != span[1] else (f"a {format_frequency(span[0])}" if span else "sin puntos")
        points = len(self.data.frequencies)
        who = (f"propia del EUT «{self.owner}»" if self.owner else "propia del EUT") if self.own else (f"del fabricante (modelo «{self.model}»)" if self.model else "del fabricante")
        text = f"Especificación {who}: {points} punto{'s' if points != 1 else ''} {where}, tolerancia {self.tolerance_text(additional=False)}"
        return text + (f" · {self.reference}" if self.reference else "")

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
            "origen": self.origin,
            "propietario": self.owner,
            "referencia": self.reference,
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
    """The .afcal of the specification of ``equipment``: its own or that of its model (None without one)."""
    value = library.field(equipment, SPEC_FIELD) if equipment is not None else None
    return library.root / str(value) if value else None


def offset_for(unit: str) -> float:
    """The file of a loop is in dB(S/m): to a result in dB(pT/µV)."""
    return af.MAGNETIC_FLUX_OFFSET_DB if unit == "dB(pT/µV)" else 0.0


def load_spec(
    path: Path,
    model: str | None,
    additional_db: float,
    unit: str,
    origin: str = "modelo",
    owner: str | None = None,
    reference: str | None = None,
) -> AntennaFactorSpec:
    """``AntennaDataError`` if the file cannot be read."""
    data = read_antenna_factor(path)
    return AntennaFactorSpec(data, Path(path), model, float(additional_db or 0.0), unit, offset_for(unit), origin or "modelo", owner, reference or None)


def spec_from_record(path: Path, entry: dict[str, Any]) -> AntennaFactorSpec:
    """The specification kept with a test (``antena.especificacion`` of its record and its copy)."""
    return load_spec(
        path, entry.get("modelo"), float(entry.get("tolerancia_adicional_db") or 0.0), entry.get("unidad") or "dB(1/m)",
        entry.get("origen") or "modelo", entry.get("propietario"), entry.get("referencia"),
    )


def resolve_spec(library: Library, eut: Equipment | None, additional_db: float, unit: str) -> AntennaFactorSpec | None:
    """The specification of the AUC: its own (the EUT, 0.23.2) or that of its model (``AntennaDataError`` if it cannot
    be read)."""
    if eut is None:
        return None
    resolved = library.fields_of(eut).get(SPEC_FIELD)
    if resolved is None or not resolved.value:
        return None
    origin = resolved.source or "modelo"
    model = library.model_of(eut)
    reference = library.field(eut, REFERENCE_FIELD)
    owner = eut.id if origin in OWN_ORIGINS else None
    return load_spec(library.root / str(resolved.value), model.id if model is not None else None, additional_db, unit, origin, owner, str(reference) if reference else None)


def eut_spec_reference(library: Library, eut_id: str) -> str:
    """Where the form of an EUT writes its own specification, relative to the library: servicios/<LE>/…afcal."""
    return (library.eut_folder(eut_id) / EUT_SPEC_FILE).relative_to(library.root).as_posix()


# ── the criteria of an EUT from one of its calibrations (0.23.2) ──────────────────────────────────────────────────
def antenna_calibrations(library: Library, eut_id: str) -> list[tuple[Any, Path]]:
    """The tests of antennas whose AUC is ``eut_id`` and that have the .afcal of their result, the most recent first."""
    from calelektra.procedures.antenna import result_afcal_name

    found = []
    for record in library.tests():
        if record.dut_id != eut_id or not record.is_antenna or record.folder is None:
            continue
        name = result_afcal_name(record.files)  # its result, not the copy of its criteria
        if name and (record.folder / name).is_file():
            found.append((record, record.folder / name))
    return found


def calibration_reference(record) -> str:
    """«calibración del 10/12/2026 (LE9701.001_2026_12)»: the origin of criteria taken from a test."""
    when = f"{record.started:%d/%m/%Y}" if getattr(record, "started", None) else "—"
    document = getattr(record, "service", None)
    return f"calibración del {when}" + (f" ({document})" if document else "")


def spec_from_calibration(path: Path, tolerance_db: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The factor measured in a test (its .afcal) as criteria: the same frequencies and AF, Unc = the tolerance."""
    data = read_antenna_factor(path)
    return data.frequencies, data.factor_db, np.full(len(data.frequencies), float(tolerance_db))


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
    "EUT_SPEC_FILE",
    "REFERENCE_FIELD",
    "antenna_calibrations",
    "calibration_reference",
    "eut_spec_reference",
    "spec_from_calibration",
    "spec_from_record",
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
