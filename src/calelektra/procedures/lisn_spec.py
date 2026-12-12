"""The specification of a LISN (0.24, ``docs/25`` §3).

The nominal impedance at the EUT terminal of each line with respect to ground is

- the curve of a CSV (``lisn/data.py``: Freq(Hz), Z(ohm), Fase(deg), TolZ(%), TolFase(deg)) of the field
  ``especificacion_impedancia``: that of the EUT (its own, e.g. its initial calibration: ``servicios/<LE>/
  especificacion_impedancia.csv``), of its model or of its group (``catalogo/impedancias_lisn/<id>.csv``);
- or the network of its standard (``red_nominal``: ``lisn/networks.py``), the ECSS one with the x µH, y Ω and the
  capacitor of the model.

The tolerances ± of |Z| (%) and of the phase (°): those of each point of the CSV; else those of the equipment
(``tolerancia_impedancia_pct``, ``tolerancia_fase_deg``: EUT → model → group); else those of the standard (CISPR
16-1-2: 20 % and 11,5°; MIL-STD-461G: 20 % and no phase; the 150 Ω V-AMN: ±20 Ω and |φ| ≤ 20°); else those of the
test template (``lisn.tolerancias``: the test plan of an ECSS LISN). The template adds ``lisn.tolerancias_adicionales``.

    |Z_nom|·(1 − t/100) ≤ |Z| ≤ |Z_nom|·(1 + t/100),   φ_nom − t_φ ≤ φ ≤ φ_nom + t_φ

The isolation (CISPR 16-1-2 4.8, equation 1): 20·lg|V1/V2| ≥ FD(f) + A, A the internal attenuator of the receiver
port (``atenuador_interno_db``). The nominal voltage division factor is that of the circuit of the network plus A;
it is only evaluated with ``lisn.division.tolerancia_db`` (the factor is a calibration: a correction of the
measurements of conducted emissions).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from calelektra.catalog.library import Library
from calelektra.catalog.model import Equipment
from calelektra.lisn.data import CurveDataError, ImpedanceCurve, read_impedance_curve
from calelektra.lisn.networks import NETWORKS, STANDARDS, Network, network_for

SPEC_FIELD = "especificacion_impedancia"  # a CSV of the curve: of the EUT, of its model or of its group
REFERENCE_FIELD = "referencia_especificacion_impedancia"  # where the curve comes from (a datasheet, the initial calibration)
NETWORK_FIELD = "red_nominal"
STANDARD_FIELD = "norma"
ATTENUATOR_FIELD = "atenuador_interno_db"
TOLERANCE_FIELDS = ("tolerancia_impedancia_pct", "tolerancia_fase_deg")
ECSS_FIELDS = ("inductancia_uh", "resistencia_ohm", "condensador_uf")
LINES_FIELD = "lineas"
RECEIVER_FIELD = "puerto_receptor"
SPEC_FOLDER = "catalogo/impedancias_lisn"  # where the forms of the catalog write the curves
EUT_SPEC_FILE = "especificacion_impedancia.csv"  # that of an EUT, in its folder servicios/<LE>/
OWN_ORIGINS = ("eut", "equipo")
DEFAULT_NETWORKS = {"cispr_16_1_2": "cispr_50uh_5ohm_ab", "mil_std_461": "mil_50uh", "ecss_e_st_20_07": "ecss"}
ORIGIN_TEXT = {
    "eut": "curva propia del EUT",
    "equipo": "curva propia del equipo",
    "modelo": "curva declarada por el fabricante (modelo)",
    "grupo": "curva del grupo",
    "norma": "red nominal de la norma",
}


def _float(value: Any) -> float | None:
    try:
        return None if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class LisnSpecification:
    """What the impedance, the isolation and the division factor of each line of the LISN are evaluated against."""

    network: Network | None = None
    curve: ImpedanceCurve | None = None
    origin: str = "norma"  # of the nominal: eut | equipo | modelo | grupo (a CSV) | norma (the network)
    path: Path | None = None  # the CSV
    reference: str | None = None  # where the CSV comes from
    standard: str | None = None  # of its group: cispr_16_1_2 | mil_std_461 | ecss_e_st_20_07
    tolerance_pct: float | None = None  # of |Z| where the CSV does not give one (equipment, standard or template)
    tolerance_deg: float | None = None
    tolerance_source: str = ""  # «del equipo», «de la norma», «de la plantilla»
    additional_pct: float = 0.0
    additional_deg: float = 0.0
    attenuator_db: float = 0.0  # inside the LISN, before its receiver port (A of CISPR 16-1-2 4.8)
    division_tolerance_db: float | None = None
    receiver_port: bool = True
    problems: list[str] = field(default_factory=list)

    # ── the nominal impedance and its limits ──
    @property
    def standard_name(self) -> str:
        return STANDARDS.get(self.standard or (self.network.standard if self.network else ""), self.standard or "—")

    @property
    def has_nominal(self) -> bool:
        return self.curve is not None or self.network is not None

    @property
    def span(self) -> tuple[float, float] | None:
        if self.curve is not None:
            return self.curve.span
        return self.network.span if self.network is not None else None

    def inside(self, f) -> np.ndarray:
        f = np.asarray(f, dtype=float)
        span = self.span
        if span is None:
            return np.zeros(f.shape, dtype=bool)
        return (f >= span[0] * (1 - 1e-9)) & (f <= span[1] * (1 + 1e-9))

    def nominal_magnitude(self, f) -> np.ndarray:
        f = np.asarray(f, dtype=float)
        if self.curve is not None:
            return self.curve.magnitude_at(f)
        if self.network is not None:
            return np.where(self.inside(f), np.abs(self.network.nominal(f)), np.nan)
        return np.full(f.shape, np.nan)

    def nominal_phase(self, f) -> np.ndarray:
        f = np.asarray(f, dtype=float)
        if self.curve is not None:
            return self.curve.phase_at(f)
        if self.network is not None:
            return np.where(self.inside(f), np.degrees(np.angle(self.network.nominal(f))), np.nan)
        return np.full(f.shape, np.nan)

    @property
    def resistive(self) -> bool:
        """The 150 Ω V-AMN: (150 ± 20) Ω and |φ| ≤ 20° (CISPR 16-1-2 4.6)."""
        return self.curve is None and self.network is not None and self.network.resistive is not None

    def tolerance_pct_at(self, f) -> np.ndarray:
        """± % of |Z| (without the additional of the template): that of the CSV, else the one in force."""
        f = np.asarray(f, dtype=float)
        base = np.full(f.shape, np.nan if self.tolerance_pct is None else float(self.tolerance_pct))
        if self.curve is not None:
            own = self.curve.tolerance_pct_at(f)
            base = np.where(np.isfinite(own), own, base)
        return base

    def tolerance_deg_at(self, f) -> np.ndarray:
        f = np.asarray(f, dtype=float)
        base = np.full(f.shape, np.nan if self.tolerance_deg is None else float(self.tolerance_deg))
        if self.curve is not None:
            own = self.curve.tolerance_deg_at(f)
            base = np.where(np.isfinite(own), own, base)
        return base

    def magnitude_limits(self, f) -> tuple[np.ndarray, np.ndarray]:
        f = np.asarray(f, dtype=float)
        if self.resistive:
            assert self.network is not None and self.network.resistive is not None
            nominal = float(self.network.resistive)
            window = float(self.network.tolerance_ohm or 0.0) + nominal * self.additional_pct / 100
            inside = self.inside(f)
            return np.where(inside, nominal - window, np.nan), np.where(inside, nominal + window, np.nan)
        nominal = self.nominal_magnitude(f)
        t = self.tolerance_pct_at(f) + self.additional_pct
        return nominal * (1 - t / 100), nominal * (1 + t / 100)

    def phase_limits(self, f) -> tuple[np.ndarray, np.ndarray]:
        f = np.asarray(f, dtype=float)
        if self.resistive:
            assert self.network is not None
            limit = float(self.network.phase_limit_deg or 0.0) + self.additional_deg
            inside = self.inside(f)
            return np.where(inside, -limit, np.nan), np.where(inside, limit, np.nan)
        nominal = self.nominal_phase(f)
        t = self.tolerance_deg_at(f) + self.additional_deg
        return nominal - t, nominal + t

    @property
    def evaluable(self) -> bool:
        """Its impedance has limits somewhere (a nominal and a tolerance)."""
        if not self.has_nominal:
            return False
        if self.resistive:
            return True
        points = self.curve.frequencies if self.curve is not None else np.geomspace(*self.network.span, 5)  # type: ignore[union-attr]
        low, _high = self.magnitude_limits(points)
        p_low, _p_high = self.phase_limits(points)
        return bool(np.isfinite(low).any() or np.isfinite(p_low).any())

    # ── the isolation and the division factor ──
    def isolation_limit(self, f) -> np.ndarray:
        """FD(f) + A (CISPR 16-1-2 table 4, equation 1); NaN where the standard requires none."""
        f = np.asarray(f, dtype=float)
        if self.network is None or not self.network.isolation:
            return np.full(f.shape, np.nan)
        return self.network.isolation_minimum(f) + self.attenuator_db

    @property
    def isolation_required(self) -> bool:
        return self.network is not None and bool(self.network.isolation) and self.receiver_port

    def division_nominal(self, f) -> np.ndarray:
        """The VDF of the circuit of the network plus the internal attenuator (NaN without a network or receiver)."""
        f = np.asarray(f, dtype=float)
        if self.network is None or not self.receiver_port or not self.network.receiver_port:
            return np.full(f.shape, np.nan)
        return self.network.circuit.division(f) + self.attenuator_db

    def division_limits(self, f) -> tuple[np.ndarray, np.ndarray]:
        f = np.asarray(f, dtype=float)
        if self.division_tolerance_db is None:
            nan = np.full(f.shape, np.nan)
            return nan, nan
        nominal = self.division_nominal(f)
        return nominal - self.division_tolerance_db, nominal + self.division_tolerance_db

    # ── texts ──
    def nominal_text(self) -> str:
        if self.curve is not None:
            name = self.path.name if self.path is not None else "CSV"
            text = f"{ORIGIN_TEXT.get(self.origin, self.origin)} ({name}"
            return text + (f"; {self.reference})" if self.reference else ")")
        if self.network is not None:
            return f"{self.network.name} ({self.network.clause})"
        return "sin especificación"

    def tolerance_text(self) -> str:
        """«±20 % en |Z| y ±11,5° en la fase (de la norma)», with the additional ones of the template."""
        if self.resistive:
            assert self.network is not None
            text = f"(150 ± {self.network.tolerance_ohm:g}) Ω y |φ| ≤ {self.network.phase_limit_deg:g}°"
        else:
            parts = []
            csv_pct = self.curve is not None and np.isfinite(self.curve.tolerance_pct).any()
            csv_deg = self.curve is not None and np.isfinite(self.curve.tolerance_deg).any()
            if csv_pct:
                parts.append("la tolerancia de |Z| de cada punto del CSV")
            elif self.tolerance_pct is not None:
                parts.append(f"±{_n(self.tolerance_pct)} % en |Z|")
            if csv_deg:
                parts.append("la tolerancia de la fase de cada punto del CSV")
            elif self.tolerance_deg is not None:
                parts.append(f"±{_n(self.tolerance_deg)}° en la fase")
            if not parts:
                return "sin tolerancia: solo se caracteriza"
            text = " y ".join(parts)
            if self.tolerance_source and not (csv_pct and csv_deg):
                text += f" ({self.tolerance_source})"
        extra = []
        if self.additional_pct:
            extra.append(f"{_n(self.additional_pct)} % en |Z|")
        if self.additional_deg:
            extra.append(f"{_n(self.additional_deg)}° en la fase")
        if extra:
            text += "; más las tolerancias adicionales de la plantilla: " + " y ".join(extra)
        return text

    def criteria_lines(self, isolation: bool = True, division: bool = True) -> list[tuple[str, str]]:
        """(criterion, text) for the certificate and the summary of the test (``isolation``, ``division``: measured)."""
        lines = [("Impedancia nominal", self.nominal_text()), ("Tolerancia", self.tolerance_text())]
        if self.isolation_required and isolation:
            lines.append(("Aislamiento", "FD de la tabla 4 de CISPR 16-1-2" + (f" + A = {_n(self.attenuator_db)} dB del atenuador interno" if self.attenuator_db else "")))
        if self.division_tolerance_db is not None and division:
            lines.append(("Factor de división de tensión", f"nominal de la red ± {_n(self.division_tolerance_db)} dB"))
        return lines

    # ── the record ──
    def to_record(self, kept: str | None = None, isolation: bool = True, division: bool = True) -> dict[str, Any]:
        entry: dict[str, Any] = {"origen": self.origin, "norma": self.standard}
        if self.network is not None:
            entry["red"] = self.network.id
            entry["red_nombre"] = self.network.name
            circuit = self.network.circuit
            entry["circuito"] = {
                "inductancia_uh": round(circuit.inductance * 1e6, 6),
                "resistencia_ohm": circuit.resistance,
                **({"condensador_uf": round(circuit.source_capacitor * 1e6, 6)} if circuit.source_capacitor else {}),
            }
        if kept or self.path is not None:
            entry["fichero"] = kept or (self.path.name if self.path is not None else None)
        if self.reference:
            entry["referencia"] = self.reference
        for key, value in (
            ("tolerancia_impedancia_pct", self.tolerance_pct),
            ("tolerancia_fase_deg", self.tolerance_deg),
            ("division_tolerancia_db", self.division_tolerance_db),
        ):
            if value is not None:
                entry[key] = value
        if self.tolerance_source:
            entry["origen_tolerancias"] = self.tolerance_source
        if self.additional_pct or self.additional_deg:
            entry["tolerancias_adicionales"] = {"impedancia_pct": self.additional_pct, "fase_deg": self.additional_deg}
        entry["atenuador_interno_db"] = self.attenuator_db
        entry["puerto_receptor"] = self.receiver_port
        entry["criterios"] = [{"criterio": name, "texto": text} for name, text in self.criteria_lines(isolation, division)]
        return entry

    @classmethod
    def from_record(cls, entry: dict[str, Any] | None, folder: Path | None = None) -> LisnSpecification | None:
        if not entry:
            return None
        network = None
        if entry.get("red") in NETWORKS:
            network = NETWORKS[entry["red"]]
            circuit = entry.get("circuito") or {}
            if network.standard == "ecss_e_st_20_07" and circuit:
                network = network_for(network.id, circuit.get("inductancia_uh"), circuit.get("resistencia_ohm"), circuit.get("condensador_uf"))
        curve = None
        path = None
        if entry.get("fichero") and folder is not None and entry.get("origen") != "norma":
            path = folder / str(entry["fichero"])
            try:
                curve = read_impedance_curve(path)
            except CurveDataError:
                curve = None
        additional = entry.get("tolerancias_adicionales") or {}
        return cls(
            network=network,
            curve=curve,
            origin=str(entry.get("origen", "norma")),
            path=path,
            reference=entry.get("referencia"),
            standard=entry.get("norma"),
            tolerance_pct=_float(entry.get("tolerancia_impedancia_pct")),
            tolerance_deg=_float(entry.get("tolerancia_fase_deg")),
            tolerance_source=str(entry.get("origen_tolerancias", "")),
            additional_pct=float(additional.get("impedancia_pct") or 0.0),
            additional_deg=float(additional.get("fase_deg") or 0.0),
            attenuator_db=float(entry.get("atenuador_interno_db") or 0.0),
            division_tolerance_db=_float(entry.get("division_tolerancia_db")),
            receiver_port=bool(entry.get("puerto_receptor", True)),
        )


def _n(value: float) -> str:
    return f"{float(value):g}".replace(".", ",")


def lisn_standard(library: Library, dut: Equipment | None) -> str | None:
    """The standard of the LISN: the field ``norma`` (of its group) or that of its network."""
    if dut is None:
        return None
    value = library.field(dut, STANDARD_FIELD)
    if value:
        return str(value)
    network = network_for(library.field(dut, NETWORK_FIELD))
    return network.standard if network is not None else None


def lisn_network(library: Library, dut: Equipment | None) -> Network | None:
    """The network of ``red_nominal`` (the ECSS one with the parameters of the model), or the default of its standard."""
    if dut is None:
        return None
    ecss = [_float(library.field(dut, key)) for key in ECSS_FIELDS]
    network = network_for(library.field(dut, NETWORK_FIELD), *ecss)
    if network is None:
        standard = lisn_standard(library, dut)
        network = network_for(DEFAULT_NETWORKS.get(str(standard), ""), *ecss)
    return network


def lisn_lines(library: Library, dut: Equipment | None) -> list[str]:
    value = library.field(dut, LINES_FIELD) if dut is not None else None
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",") if part.strip()]
    return [str(line) for line in value or []]


def has_receiver_port(library: Library, dut: Equipment | None, network: Network | None) -> bool:
    """An ECSS LISN has no receiver port: its 50 Ω are inside (``puerto_receptor: false`` or its network)."""
    value = library.field(dut, RECEIVER_FIELD) if dut is not None else None
    if value is not None:
        return bool(value)
    return network.receiver_port if network is not None else True


def resolve_lisn_spec(library: Library, dut: Equipment | None, settings) -> LisnSpecification:
    """The specification of the LISN ``dut`` with the tolerances of the test template (``settings``: ``LisnSettings``)."""
    spec = LisnSpecification()
    if dut is None:
        return spec
    spec.standard = lisn_standard(library, dut)
    spec.network = lisn_network(library, dut)
    spec.receiver_port = has_receiver_port(library, dut, spec.network)
    spec.attenuator_db = _float(library.field(dut, ATTENUATOR_FIELD)) or 0.0
    resolved = library.fields_of(dut).get(SPEC_FIELD)
    if resolved is not None and resolved.value:
        path = library.root / str(resolved.value)
        try:
            spec.curve = read_impedance_curve(path)
            spec.path = path
            spec.origin = resolved.source or "modelo"
            reference = library.field(dut, REFERENCE_FIELD)
            spec.reference = str(reference) if reference else None
        except CurveDataError as exc:
            spec.problems.append(f"La curva de impedancia «{resolved.value}» no se puede leer ({exc}): se usa la red nominal")
    if spec.curve is None and spec.network is None:
        spec.problems.append("Sin curva de impedancia ni red nominal: la impedancia solo se caracteriza")
    # each tolerance: of the equipment (EUT → model → group), else of its standard (also for a curve of a CSV without
    # them), else of the test template (the test plan of an ECSS LISN)
    network = spec.network
    sources = []
    for index, key in enumerate(TOLERANCE_FIELDS):
        own = _float(library.field(dut, key))
        standard = (network.tolerance_pct if index == 0 else network.tolerance_deg) if network is not None else None
        template = None
        if settings is not None:
            template = settings.tolerances.impedance_pct if index == 0 else settings.tolerances.phase_deg
        value, source = next(
            ((v, s) for v, s in ((own, "del equipo"), (standard, f"de {network.standard_name}" if network else ""), (template, "de la plantilla de ensayo")) if v is not None),
            (None, ""),
        )
        if index == 0:
            spec.tolerance_pct = value
        else:
            spec.tolerance_deg = value
        if source and source not in sources:
            sources.append(source)
    spec.tolerance_source = " y ".join(sources)
    if settings is not None:
        spec.additional_pct = float(settings.additional.impedance_pct or 0.0)
        spec.additional_deg = float(settings.additional.phase_deg or 0.0)
        spec.division_tolerance_db = settings.division.tolerance_db
    return spec


def eut_spec_reference(library: Library, eut_id: str) -> str:
    """Where the form of an EUT writes its own curve, relative to the library: servicios/<LE>/especificacion_impedancia.csv."""
    return (library.eut_folder(eut_id) / EUT_SPEC_FILE).relative_to(library.root).as_posix()


__all__ = [
    "ATTENUATOR_FIELD",
    "DEFAULT_NETWORKS",
    "EUT_SPEC_FILE",
    "LisnSpecification",
    "NETWORK_FIELD",
    "REFERENCE_FIELD",
    "SPEC_FIELD",
    "SPEC_FOLDER",
    "STANDARD_FIELD",
    "TOLERANCE_FIELDS",
    "curve_from_calibration",
    "eut_spec_reference",
    "has_receiver_port",
    "lisn_calibrations",
    "lisn_lines",
    "lisn_network",
    "lisn_standard",
    "resolve_lisn_spec",
]


# ── the curve of an EUT from one of its calibrations ─────────────────────────────────────────────────────────────
def lisn_calibrations(library: Library, eut_id: str) -> list[tuple[Any, Path]]:
    """The tests of LISN whose EUT is ``eut_id`` and that have their ``…_impedancia.csv``, the most recent first."""
    found = []
    for record in library.tests():
        if record.dut_id != eut_id or not record.is_lisn or record.folder is None:
            continue
        name = next((name for name in record.files if name.endswith("_impedancia.csv") and "/" not in name), None)
        if name and (record.folder / name).is_file():
            found.append((record, record.folder / name))
    return found


def curve_from_calibration(path: Path, tolerance_pct: float | None, tolerance_deg: float | None = None) -> tuple[np.ndarray, ...]:
    """The impedance measured in a test (its ``…_impedancia.csv``) as a curve: the mean of its lines with the mains
    terminal open (|Z| and phase), with the same tolerances in every point."""
    from calelektra.procedures.results import read_csv_columns

    header, columns = read_csv_columns(path)
    f = columns[0]
    magnitudes = [columns[i] for i, name in enumerate(header) if name.startswith("|Z| ") and " cc " not in name and "nominal" not in name and "mín" not in name and "máx" not in name]
    phases = [columns[i] for i, name in enumerate(header) if name.startswith("Fase ") and " cc " not in name and "nominal" not in name and "mín" not in name and "máx" not in name]
    if not magnitudes:
        raise CurveDataError(f"«{path.name}» no tiene el |Z| de ninguna línea")
    magnitude = np.mean(magnitudes, axis=0)
    phase = np.mean(phases, axis=0) if phases else np.full(len(f), np.nan)
    n = len(f)
    tz = np.full(n, np.nan if tolerance_pct is None else float(tolerance_pct))
    tp = np.full(n, np.nan if tolerance_deg is None else float(tolerance_deg))
    return f, magnitude, phase, tz, tp
