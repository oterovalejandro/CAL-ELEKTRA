"""The antenna factor of an antenna with its uncertainty: the file of a standard antenna (its certificate) and the
results of a calibration (CSV, ``;`` separated, decimal point or comma).

    # comments
    frecuencia_hz;factor_db_m;U_db;k
    30000000;13,2;0,6;2

The frequency may be given in Hz, kHz, MHz or GHz (the header says it: ``frecuencia_mhz``…). Between the points the
factor and U are interpolated linearly in frequency; outside the file there is no value (NaN).
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

FREQUENCY_SCALES = {"hz": 1.0, "khz": 1e3, "mhz": 1e6, "ghz": 1e9}


class AntennaDataError(ValueError):
    pass


@dataclass
class AntennaFactorData:
    frequencies: np.ndarray  # Hz
    factor_db: np.ndarray  # dB(1/m)
    expanded_db: np.ndarray  # U (dB)
    coverage: np.ndarray  # k of each point
    comments: list[str] = field(default_factory=list)

    @property
    def standard_db(self) -> np.ndarray:
        return self.expanded_db / self.coverage

    def factor(self, f) -> np.ndarray:
        return self._interpolate(self.factor_db, f)

    def standard_uncertainty(self, f) -> np.ndarray:
        return self._interpolate(self.standard_db, f)

    def _interpolate(self, values: np.ndarray, f) -> np.ndarray:
        f = np.asarray(f, dtype=float)
        out = np.interp(f, self.frequencies, values, left=np.nan, right=np.nan)
        return out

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
    delimiter = ";" if ";" in body[0] else ("\t" if "\t" in body[0] else ",")
    reader = list(csv.reader(io.StringIO("\n".join(body)), delimiter=delimiter))
    header = [cell.strip().lower() for cell in reader[0]]
    scale = 1.0
    first = header[0] if header else ""
    if any(ch.isalpha() for ch in "".join(header)):
        for unit, factor in FREQUENCY_SCALES.items():
            if first.endswith(unit) or first.endswith(f"({unit})") or first == f"f_{unit}":
                scale = factor
        data = reader[1:]
    else:
        data = reader
    for row in data:
        if len(row) < 2:
            continue
        try:
            values = [_number(cell) for cell in row[:4]]
        except ValueError as exc:
            raise AntennaDataError(f"Fila no numérica: {';'.join(row)}") from exc
        rows.append(values + [np.nan] * (4 - len(values)))
    if not rows:
        raise AntennaDataError("El fichero no tiene filas de datos")
    table = np.array(rows, dtype=float)
    order = np.argsort(table[:, 0])
    table = table[order]
    coverage = np.where(np.isfinite(table[:, 3]), table[:, 3], 2.0)
    expanded = np.where(np.isfinite(table[:, 2]), table[:, 2], np.nan)
    return AntennaFactorData(table[:, 0] * scale, table[:, 1], expanded, coverage, comments)


def read_antenna_factor(path: Path) -> AntennaFactorData:
    try:
        return parse_antenna_factor(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise AntennaDataError(f"No se puede leer «{path}»: {exc}") from exc


def write_antenna_factor(path: Path, f, factor_db, expanded_db, coverage: float = 2.0, comments: list[str] | None = None) -> Path:
    lines = [f"# {comment}" for comment in comments or []]
    lines.append("frecuencia_hz;factor_db_m;U_db;k")
    for fi, af, u in zip(np.asarray(f, float), np.asarray(factor_db, float), np.asarray(expanded_db, float)):
        lines.append(f"{fi:.6g};{af:.3f};{u:.3f};{coverage:g}")
    path = Path(path)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
