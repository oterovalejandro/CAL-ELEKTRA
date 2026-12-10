"""The files of the antenna factor: ``.afcal``, a CSV separated by tabs with three columns (0.23.1).

    Freq(Hz)	AF(dB)	Unc(dB)
    30000000	13.280	0.800

- **Freq(Hz)**: the frequency in Hz;
- **AF(dB)**: the antenna factor in dB(1/m) (a loop: dB(S/m) or dB(pT/µV), as its calibration says);
- **Unc(dB)**: the expanded uncertainty U with k = 2 of a calibration (the certificate of a standard antenna, the
  result of a test), or the tolerance ± declared by the manufacturer in the specification of a model.

The same format for the certificate of a standard antenna (``factor_antena`` of the unit), the specification of the
manufacturer (``especificacion_factor_antena`` of the model) and the result of a test (``<ensayo>.afcal``). Between the
points the factor and Unc are interpolated linearly in frequency; outside the file there is no value (NaN). The
reader is lenient (tabs, «;» or «,»; decimal point or comma; a header in Hz, kHz, MHz or GHz; a fourth column with k;
lines that start with «#»), the writer always writes the three columns.
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

AFCAL_SUFFIX = ".afcal"
AFCAL_COLUMNS = ("Freq(Hz)", "AF(dB)", "Unc(dB)")
AFCAL_COVERAGE = 2.0  # the Unc of a calibration: expanded, k = 2
FREQUENCY_SCALES = {"hz": 1.0, "khz": 1e3, "mhz": 1e6, "ghz": 1e9}


class AntennaDataError(ValueError):
    pass


@dataclass
class AntennaFactorData:
    frequencies: np.ndarray  # Hz
    factor_db: np.ndarray  # dB(1/m)
    expanded_db: np.ndarray  # Unc: U (k = 2) of a calibration, or the tolerance ± of a specification
    coverage: np.ndarray  # k of each point
    comments: list[str] = field(default_factory=list)

    @property
    def standard_db(self) -> np.ndarray:
        return self.expanded_db / self.coverage

    @property
    def span(self) -> tuple[float, float] | None:
        return (float(self.frequencies[0]), float(self.frequencies[-1])) if len(self.frequencies) else None

    def factor(self, f) -> np.ndarray:
        return self._interpolate(self.factor_db, f)

    def unc(self, f) -> np.ndarray:
        """Unc interpolated: U of a calibration or the tolerance of a specification."""
        return self._interpolate(self.expanded_db, f)

    def standard_uncertainty(self, f) -> np.ndarray:
        return self._interpolate(self.standard_db, f)

    def _interpolate(self, values: np.ndarray, f) -> np.ndarray:
        f = np.asarray(f, dtype=float)
        if len(self.frequencies) == 1:  # a single point: only at its frequency
            return np.where(np.isclose(f, self.frequencies[0], rtol=1e-9), values[0], np.nan)
        return np.interp(f, self.frequencies, values, left=np.nan, right=np.nan)

    def covers(self, start: float, stop: float) -> bool:
        return bool(len(self.frequencies)) and self.frequencies[0] <= start * (1 + 1e-9) and stop <= self.frequencies[-1] * (1 + 1e-9)


def _number(text: str) -> float:
    return float(text.strip().replace(",", "."))


def parse_antenna_factor(text: str) -> AntennaFactorData:
    comments, rows = [], []
    lines = [line for line in text.splitlines() if line.strip()]
    for line in lines:
        if line.lstrip().startswith("#"):
            comments.append(line.lstrip("# ").rstrip())
    body = [line for line in lines if not line.lstrip().startswith("#")]
    if not body:
        raise AntennaDataError("El fichero no tiene datos")
    first_line = body[0]
    delimiter = "\t" if "\t" in first_line else (";" if ";" in first_line else ",")
    reader = list(csv.reader(io.StringIO("\n".join(body)), delimiter=delimiter))
    header = [cell.strip().lower() for cell in reader[0]]
    scale = 1.0
    if any(ch.isalpha() for ch in "".join(header)):
        first = header[0].replace(" ", "")
        for unit, factor in FREQUENCY_SCALES.items():
            if first.endswith(unit) or first.endswith(f"({unit})") or first.endswith(f"[{unit}]"):
                scale = factor
        data = reader[1:]
    else:
        data = reader
    for row in data:
        cells = [cell for cell in row if cell.strip()]
        if len(cells) < 2:
            continue
        try:
            values = [_number(cell) for cell in cells[:4]]
        except ValueError as exc:
            raise AntennaDataError(f"Fila no numérica: {' '.join(row)}") from exc
        rows.append(values + [math.nan] * (4 - len(values)))
    if not rows:
        raise AntennaDataError("El fichero no tiene filas de datos")
    table = np.array(rows, dtype=float)
    table = table[np.argsort(table[:, 0])]
    if len(np.unique(table[:, 0])) != len(table):
        raise AntennaDataError("Hay frecuencias repetidas")
    coverage = np.where(np.isfinite(table[:, 3]), table[:, 3], AFCAL_COVERAGE)
    return AntennaFactorData(table[:, 0] * scale, table[:, 1], table[:, 2], coverage, comments)


def read_antenna_factor(path: Path) -> AntennaFactorData:
    try:
        return parse_antenna_factor(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise AntennaDataError(f"No se puede leer «{path}»: {exc}") from exc


def _hertz(value: float) -> str:
    return str(int(round(value))) if abs(value - round(value)) < 1e-6 else f"{value:.9g}"


def afcal_text(f, factor_db, unc_db) -> str:
    """The text of a .afcal: the header and a row per point with a factor and its Unc (the others are left out)."""
    lines = ["\t".join(AFCAL_COLUMNS)]
    for fi, af, u in zip(np.asarray(f, float), np.asarray(factor_db, float), np.asarray(unc_db, float)):
        if np.isfinite(fi) and np.isfinite(af) and np.isfinite(u):
            lines.append(f"{_hertz(float(fi))}\t{af:.3f}\t{u:.3f}")
    return "\n".join(lines) + "\n"


def write_afcal(path: Path, f, factor_db, unc_db) -> Path:
    """Write a .afcal (tabs, three columns, decimal point)."""
    path = Path(path)
    path.write_text(afcal_text(f, factor_db, unc_db), encoding="utf-8")
    return path


def write_antenna_factor(path: Path, f, factor_db, expanded_db, coverage: float = AFCAL_COVERAGE, comments: list[str] | None = None) -> Path:
    """The same as ``write_afcal`` (the k is always 2 and the format has no comments)."""
    _ = coverage, comments
    return write_afcal(path, f, factor_db, expanded_db)
