"""The impedance curve of the specification of a LISN as a CSV file (0.24, ``docs/25`` §3).

    Freq(Hz)	Z(ohm)	Fase(deg)	TolZ(%)	TolFase(deg)
    9000	5.22	26.55	20	11.5
    150000	34.29	46.70	20	11.5

- **Freq(Hz)**: the frequency (the header can say kHz, MHz or GHz);
- **Z(ohm)**: the nominal magnitude of the impedance at the EUT terminal with respect to ground;
- **Fase(deg)**: its nominal phase (optional: without it the phase is not evaluated);
- **TolZ(%)** and **TolFase(deg)**: the tolerances ± (optional: without them, those of the standard of its network or
  of its group).

Columns separated by tabs, «;» or «,», decimal point or comma; lines that start with «#» are comments. Between the
points the magnitude and the phase are interpolated linearly in lg f; outside the file there is no value (NaN). The
writer always writes the five columns (empty where there is no value).
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

CURVE_COLUMNS = ("Freq(Hz)", "Z(ohm)", "Fase(deg)", "TolZ(%)", "TolFase(deg)")
CURVE_SUFFIX = ".csv"
FREQUENCY_SCALES = {"hz": 1.0, "khz": 1e3, "mhz": 1e6, "ghz": 1e9}


class CurveDataError(ValueError):
    pass


@dataclass
class ImpedanceCurve:
    frequencies: np.ndarray  # Hz
    magnitude: np.ndarray  # Ω
    phase_deg: np.ndarray  # ° (NaN: not given)
    tolerance_pct: np.ndarray  # ± % (NaN: that of the standard)
    tolerance_deg: np.ndarray  # ± ° (NaN: that of the standard)
    comments: list[str] = field(default_factory=list)

    @property
    def span(self) -> tuple[float, float] | None:
        return (float(self.frequencies[0]), float(self.frequencies[-1])) if len(self.frequencies) else None

    @property
    def has_phase(self) -> bool:
        return bool(np.isfinite(self.phase_deg).any())

    def _interpolate(self, values: np.ndarray, f) -> np.ndarray:
        f = np.asarray(f, dtype=float)
        if len(self.frequencies) == 1:  # a single point: only at its frequency
            return np.where(np.isclose(f, self.frequencies[0], rtol=1e-9), values[0], np.nan)
        known = np.isfinite(values)
        if not known.any():
            return np.full(f.shape, np.nan)
        x = np.log10(self.frequencies[known])
        with np.errstate(divide="ignore", invalid="ignore"):
            out = np.interp(np.log10(f), x, values[known], left=np.nan, right=np.nan)
        out[(f < self.frequencies[0] * (1 - 1e-9)) | (f > self.frequencies[-1] * (1 + 1e-9))] = np.nan
        return out

    def magnitude_at(self, f) -> np.ndarray:
        return self._interpolate(self.magnitude, f)

    def phase_at(self, f) -> np.ndarray:
        return self._interpolate(self.phase_deg, f)

    def tolerance_pct_at(self, f) -> np.ndarray:
        return self._interpolate(self.tolerance_pct, f)

    def tolerance_deg_at(self, f) -> np.ndarray:
        return self._interpolate(self.tolerance_deg, f)

    def nominal(self, f) -> np.ndarray:
        """The complex nominal (without the phase, the magnitude as a real number)."""
        magnitude, phase = self.magnitude_at(f), self.phase_at(f)
        return magnitude * np.exp(1j * np.radians(np.nan_to_num(phase)))

    def covers(self, start: float, stop: float) -> bool:
        return bool(len(self.frequencies)) and self.frequencies[0] <= start * (1 + 1e-9) and stop <= self.frequencies[-1] * (1 + 1e-9)


def _is_number(text: str) -> bool:
    try:
        float(text.strip().replace(",", "."))
    except ValueError:
        return False
    return True


def _number(text: str) -> float:
    text = text.strip().replace(",", ".")
    return float(text) if text else math.nan


def parse_impedance_curve(text: str) -> ImpedanceCurve:
    comments: list[str] = []
    lines = [line for line in text.splitlines() if line.strip()]
    for line in lines:
        if line.lstrip().startswith("#"):
            comments.append(line.lstrip("# ").rstrip())
    body = [line for line in lines if not line.lstrip().startswith("#")]
    if not body:
        raise CurveDataError("El fichero no tiene datos")
    first = body[0]
    delimiter = "\t" if "\t" in first else (";" if ";" in first else ",")
    reader = list(csv.reader(io.StringIO("\n".join(body)), delimiter=delimiter))
    header = [cell.strip().lower() for cell in reader[0]]
    scale = 1.0
    if header and not _is_number(header[0]):  # a header (not «1e6»: a number in scientific notation)
        unit = header[0].replace(" ", "")
        for name, factor in FREQUENCY_SCALES.items():
            if unit.endswith((name, f"({name})", f"[{name}]")):
                scale = factor
        data = reader[1:]
    else:
        data = reader
    rows = []
    for row in data:
        cells = [cell for cell in row]
        if len([cell for cell in cells if cell.strip()]) < 2:
            continue
        try:
            values = [_number(cell) for cell in cells[:5]]
        except ValueError as exc:
            raise CurveDataError(f"Fila no numérica: {' '.join(row)}") from exc
        values += [math.nan] * (5 - len(values))
        if not (np.isfinite(values[0]) and np.isfinite(values[1])):
            raise CurveDataError(f"Fila sin frecuencia o sin |Z|: {' '.join(row)}")
        if values[0] <= 0 or values[1] < 0:
            raise CurveDataError(f"Frecuencia o |Z| no válidos: {' '.join(row)}")
        rows.append(values)
    if not rows:
        raise CurveDataError("El fichero no tiene filas de datos")
    table = np.array(rows, dtype=float)
    table = table[np.argsort(table[:, 0])]
    if len(np.unique(table[:, 0])) != len(table):
        raise CurveDataError("Hay frecuencias repetidas")
    return ImpedanceCurve(table[:, 0] * scale, table[:, 1], table[:, 2], table[:, 3], table[:, 4], comments)


def read_impedance_curve(path: Path) -> ImpedanceCurve:
    try:
        return parse_impedance_curve(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise CurveDataError(f"No se puede leer «{path}»: {exc}") from exc


def _cell(value: float, digits: int) -> str:
    return "" if not np.isfinite(value) else f"{value:.{digits}f}"


def _hertz(value: float) -> str:
    return str(round(value)) if abs(value - round(value)) < 1e-6 else f"{value:.9g}"


def curve_text(f, magnitude, phase=None, tolerance_pct=None, tolerance_deg=None) -> str:
    n = len(f)
    nan = np.full(n, np.nan)
    columns = [np.asarray(f, float), np.asarray(magnitude, float)] + [
        np.asarray(values, float) if values is not None else nan for values in (phase, tolerance_pct, tolerance_deg)
    ]
    lines = ["\t".join(CURVE_COLUMNS)]
    for fi, z, ph, tz, tp in zip(*columns):
        if np.isfinite(fi) and np.isfinite(z):
            lines.append("\t".join((_hertz(float(fi)), _cell(z, 3), _cell(ph, 3), _cell(tz, 2), _cell(tp, 2))))
    return "\n".join(lines) + "\n"


def write_impedance_curve(path: Path, f, magnitude, phase=None, tolerance_pct=None, tolerance_deg=None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(curve_text(f, magnitude, phase, tolerance_pct, tolerance_deg), encoding="utf-8")
    return path


__all__ = [
    "CURVE_COLUMNS",
    "CurveDataError",
    "ImpedanceCurve",
    "curve_text",
    "parse_impedance_curve",
    "read_impedance_curve",
    "write_impedance_curve",
]
