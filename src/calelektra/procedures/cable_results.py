"""Results of a two-port (a cable) by direction, as its calibration certificate gives them.

* Fwd, from port 1 to port 2: VSWR of port 1 (S11), insertion loss S21 and the group delay of S21.
* Rev, from port 2 to port 1: VSWR of port 2 (S22), insertion loss S12 and the group delay of S12.

At each frequency, with the expanded uncertainties of the traces
(``uncertainty/traces.py``: magnitude in dB and phase in degrees, all with the
same coverage factor):

    VSWR = (1 + ρ)/(1 − ρ),  ρ = |Sii|      U_ρ = ρ·ln10/20·U_dB(Sii)     U_VSWR = 2·U_ρ/(1 − ρ)²
    IL   = 20·log10|Sji|  (dB, negative)     U_IL = U_dB(Sji)
    τ_g  = −dφ/dω of Sji (``group_delay``)   U_τ = U_φ(Sji) / (360°·f)

U_dB(Sii) is that of the level of Sii itself (S22 in Rev). The VSWR shown
(charts, tables, figures) and the group delay are smoothed as the laboratory
does: a moving average over 1 % of the points (``core/networks.py``), of the
VSWR and of the delay between consecutive points; the verdict and the margins
are those of each measured point.

and the limits of the specification of the cable, when it has one, inside its
nominal range: VSWR_max(f), −IL_max(f) and, with a tolerance of the group
delay, τ₀ ± t_τ. The algorithms are in
``docs/10_algoritmos_de_incertidumbre.md``.

The table of the certificate (``report_rows``) has a row per report
frequency, with the values of the nearest measured point: the smoothed VSWR
and group delay, the insertion loss and the uncertainties of the point.

An attenuator (0.19, ``attenuator.py``) gives the same results with the limits
of its specification: the VSWR of both ports, the window of the attenuation
(−A_max ≤ S21 ≤ −A_min in the sign of the S-parameters: ``insertion_loss_limit``
and ``insertion_loss_high``) and no limit of the group delay, a
characterization. Its CSV and its summary give the attenuation in positive dB.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from calelektra.core.networks import (
    SMOOTHING_PCT,
    group_delay,
    smoothed,
    smoothing_points,
)
from calelektra.core.units import format_frequency, parse_frequency
from calelektra.procedures.cable_specs import CableSpecification, vswr_of_gamma
from calelektra.procedures.results import db, write_csv

DIRECTIONS = {"Fwd": ("S11", "S21"), "Rev": ("S22", "S12")}  # reflection of the port, transmission
INDEX = {"S11": (0, 0), "S21": (1, 0), "S12": (0, 1), "S22": (1, 1)}
PORT = {"S11": 1, "S22": 2}
DEFAULT_REPORT_POINTS = 21
LN10_20 = math.log(10) / 20


def results_csv_path(result_path: Path) -> Path:
    """``<result>_fwd_rev.csv`` next to the result Touchstone file."""
    return result_path.with_name(f"{result_path.stem}_fwd_rev.csv")


def _bands(uncertainty: Mapping[str, Any] | None, parameter: str, points: int) -> tuple[np.ndarray, np.ndarray]:
    """(U dB, U °) of a trace from a ``TraceUncertainty`` or a pair of arrays; NaN without uncertainty."""
    trace = (uncertainty or {}).get(parameter)
    if trace is None:
        return np.full(points, np.nan), np.full(points, np.nan)
    if hasattr(trace, "magnitude_db"):
        return np.asarray(trace.magnitude_db, dtype=float), np.asarray(trace.phase_deg, dtype=float)
    return np.asarray(trace[0], dtype=float), np.asarray(trace[1], dtype=float)


@dataclass
class DirectionResults:
    name: str  # Fwd | Rev
    reflection: str  # S11 | S22
    transmission: str  # S21 | S12
    vswr: np.ndarray  # of each point: the verdict
    vswr_smoothed: np.ndarray  # over 1 % of the points: charts, tables and figures
    vswr_u: np.ndarray
    vswr_limit: np.ndarray  # NaN without specification
    insertion_loss_db: np.ndarray  # 20·log10|Sji|, negative
    insertion_loss_u: np.ndarray
    insertion_loss_limit: np.ndarray  # −IL_max(f), negative; NaN without specification
    group_delay_ns: np.ndarray  # the delay between consecutive points, over 1 % of the points
    group_delay_u_ns: np.ndarray
    group_delay_low: np.ndarray  # τ₀ − t_τ; NaN without a tolerance of the group delay
    group_delay_high: np.ndarray  # τ₀ + t_τ
    phase_deg: np.ndarray  # of the transmission, wrapped (figures of the certificate)
    phase_u_deg: np.ndarray
    insertion_loss_high: np.ndarray | None = None  # −A_min(f) of an attenuator, negative; None or NaN without it

    @property
    def loss_high(self) -> np.ndarray:
        return self.insertion_loss_high if self.insertion_loss_high is not None else np.full(len(self.vswr), np.nan)

    @property
    def port(self) -> int:
        return PORT[self.reflection]

    def passes(self) -> np.ndarray:
        """At each point: within both limits (True), out of one (False); where there is no limit it counts as within."""
        vswr_ok = ~(self.vswr > self.vswr_limit)
        loss_ok = ~(self.insertion_loss_db < self.insertion_loss_limit) & ~(self.insertion_loss_db > self.loss_high)
        delay_ok = ~((self.group_delay_ns < self.group_delay_low) | (self.group_delay_ns > self.group_delay_high))
        return vswr_ok & loss_ok & delay_ok

    def summary(self, frequencies: np.ndarray) -> dict[str, Any]:
        def worst(values: np.ndarray, largest: bool) -> tuple[float, int] | None:
            finite = np.isfinite(values)
            if not finite.any():
                return None
            index = int(np.nanargmax(values) if largest else np.nanargmin(values))
            return float(values[index]), index

        def largest(values: np.ndarray, digits: int) -> float | None:
            finite = values[np.isfinite(values)]
            return round(float(finite.max()), digits) if len(finite) else None

        data: dict[str, Any] = {"puerto": self.port, "reflexion": self.reflection, "transmision": self.transmission}
        found = worst(self.vswr, True)
        if found:
            data["vswr_max"] = round(found[0], 4)
            data["frecuencia_vswr_max"] = format_frequency(frequencies[found[1]], decimal=".")
        found = worst(self.insertion_loss_db, False)
        if found:
            data["perdida_insercion_peor_db"] = round(found[0], 4)
        delay = self.group_delay_ns[np.isfinite(self.group_delay_ns)]
        if len(delay):
            data["retardo_grupo_ns"] = {"media": round(float(delay.mean()), 4), "min": round(float(delay.min()), 4), "max": round(float(delay.max()), 4)}
        loss_margin = self.insertion_loss_db - self.insertion_loss_limit
        if np.isfinite(self.loss_high).any():  # an attenuator: the window of the attenuation
            high = self.loss_high - self.insertion_loss_db
            loss_margin = np.where(np.isnan(loss_margin), high, np.where(np.isnan(high), loss_margin, np.minimum(loss_margin, high)))
        margins = {
            "margen_vswr": self.vswr_limit - self.vswr,
            "margen_perdida_insercion_db": loss_margin,
            "margen_retardo_grupo_ns": np.minimum(self.group_delay_ns - self.group_delay_low, self.group_delay_high - self.group_delay_ns),
        }
        for key, values in margins.items():
            found = worst(values, False)
            if found:
                data[key] = round(found[0], 4)
        for key, values, digits in (
            ("U_vswr_max", self.vswr_u, 4),
            ("U_perdida_insercion_max_db", self.insertion_loss_u, 4),
            ("U_retardo_grupo_max_ns", self.group_delay_u_ns, 4),
        ):
            value = largest(values, digits)
            if value is not None:
                data[key] = value
        return data


@dataclass
class CableResults:
    frequencies: np.ndarray
    directions: dict[str, DirectionResults]
    coverage_factor: float = 2.0
    attenuator: bool = False  # the results of an attenuator: attenuation in positive dB in the CSV and the summary

    @classmethod
    def compute(
        cls,
        frequencies: np.ndarray,
        s: np.ndarray,
        uncertainty: Mapping[str, Any] | None = None,
        spec: CableSpecification | None = None,
        coverage_factor: float = 2.0,
        attenuator: Any = None,
        temperature_u: float | None = None,
    ) -> CableResults:
        """From the S-parameters (points, 2, 2), their uncertainty per trace and the specification of the cable (or
        ``attenuator``, the ``AttenuatorSpecification`` of an attenuator, with ``temperature_u``: the expanded
        uncertainty of its attenuation for the temperature, added in quadrature)."""
        f = np.asarray(frequencies, dtype=float)
        s = np.asarray(s)
        points = len(f)
        inside = spec._inside(f) if spec is not None else np.zeros(points, dtype=bool)
        vswr_limit = np.full(points, np.nan)
        loss_limit = np.full(points, np.nan)
        loss_high = np.full(points, np.nan)
        delay_low = np.full(points, np.nan)
        delay_high = np.full(points, np.nan)
        if attenuator is not None:
            spec = None
            limits = attenuator.limits(f)
            vswr_limit, loss_limit, loss_high = limits["vswr"], -limits["att_high"], -limits["att_low"]
        if spec is not None and spec.has_return_loss:
            vswr_limit = np.where(inside, spec.max_vswr(f), np.nan)
        if spec is not None and spec.has_attenuation:
            loss_limit = np.where(inside, -spec.max_insertion_loss(f), np.nan)
        if spec is not None and spec.has_delay:
            low, high = spec.delay_limits()
            delay_low, delay_high = np.where(inside, low, np.nan), np.where(inside, high, np.nan)
        directions = {}
        with np.errstate(divide="ignore", invalid="ignore"):
            for name, (reflection, transmission) in DIRECTIONS.items():
                rho = np.abs(s[:, INDEX[reflection][0], INDEX[reflection][1]])
                u_reflection_db, _ = _bands(uncertainty, reflection, points)  # at the level of Sii
                u_rho = rho * LN10_20 * u_reflection_db
                values = s[:, INDEX[transmission][0], INDEX[transmission][1]]
                u_transmission_db, u_transmission_deg = _bands(uncertainty, transmission, points)
                directions[name] = DirectionResults(
                    name=name,
                    reflection=reflection,
                    transmission=transmission,
                    vswr=vswr_of_gamma(rho),
                    vswr_smoothed=smoothed(vswr_of_gamma(rho)),
                    vswr_u=2 * u_rho / (1 - rho) ** 2,
                    vswr_limit=vswr_limit,
                    insertion_loss_db=db(values),
                    insertion_loss_u=np.sqrt(u_transmission_db**2 + float(temperature_u) ** 2) if temperature_u else u_transmission_db,
                    insertion_loss_limit=loss_limit,
                    group_delay_ns=group_delay(f, values) * 1e9,
                    group_delay_u_ns=np.where(f > 0, u_transmission_deg / (360.0 * f) * 1e9, np.nan),
                    group_delay_low=delay_low,
                    group_delay_high=delay_high,
                    phase_deg=np.degrees(np.angle(values)),
                    phase_u_deg=u_transmission_deg,
                    insertion_loss_high=loss_high,
                )
        return cls(f, directions, coverage_factor, attenuator is not None)

    @property
    def smoothing(self) -> int:
        """Points of the moving average of the VSWR and of the group delay (1 % of the sweep)."""
        return smoothing_points(len(self.frequencies))

    def summary(self) -> dict[str, Any]:
        """``resultados.sentidos`` of the record."""
        data: dict[str, Any] = {name: direction.summary(self.frequencies) for name, direction in self.directions.items()}
        if self.attenuator:  # the attenuation in positive dB; the group delay, a characterization
            for name, direction in self.directions.items():
                values = data[name]
                worst = values.pop("perdida_insercion_peor_db", None)
                attenuation = -direction.insertion_loss_db[np.isfinite(direction.insertion_loss_db)]
                if len(attenuation):
                    values["atenuacion_db"] = {"min": round(float(attenuation.min()), 4), "max": round(float(attenuation.max()), 4)}
                elif worst is not None:
                    values["atenuacion_db"] = {"max": -worst}
                for old, new in (("margen_perdida_insercion_db", "margen_atenuacion_db"), ("U_perdida_insercion_max_db", "U_atenuacion_max_db")):
                    if old in values:
                        values[new] = values.pop(old)
        data["suavizado_pct"] = SMOOTHING_PCT
        data["suavizado_puntos"] = self.smoothing
        return data

    def write_csv(self, path: Path) -> Path:
        k = f"k={self.coverage_factor:g}"
        header, columns = ["Frecuencia (Hz)"], [self.frequencies]
        if self.attenuator:
            for name, d in self.directions.items():
                header += [
                    f"VSWR puerto {d.port} ({name})",
                    f"VSWR puerto {d.port} ({name}, suavizado {SMOOTHING_PCT:g} %)",
                    f"U VSWR puerto {d.port} ({name}, {k})",
                    f"Límite VSWR ({name})",
                    f"Atenuación {d.transmission} ({name}, dB)",
                    f"U atenuación {d.transmission} ({name}, dB, {k})",
                    f"Límite inferior atenuación ({name}, dB)",
                    f"Límite superior atenuación ({name}, dB)",
                    f"Retardo de grupo {d.transmission} ({name}, ns, suavizado {SMOOTHING_PCT:g} %, caracterización)",
                    f"U retardo de grupo {d.transmission} ({name}, ns, {k})",
                ]
                columns += [
                    d.vswr, d.vswr_smoothed, d.vswr_u, d.vswr_limit, -d.insertion_loss_db, d.insertion_loss_u, -d.loss_high, -d.insertion_loss_limit,
                    d.group_delay_ns, d.group_delay_u_ns,
                ]
            write_csv(path, header, columns)
            return path
        for name, d in self.directions.items():
            header += [
                f"VSWR puerto {d.port} ({name})",
                f"VSWR puerto {d.port} ({name}, suavizado {SMOOTHING_PCT:g} %)",
                f"U VSWR puerto {d.port} ({name}, {k})",
                f"Límite VSWR ({name})",
                f"Pérdida de inserción {d.transmission} ({name}, dB)",
                f"U pérdida de inserción {d.transmission} ({name}, dB, {k})",
                f"Límite pérdida de inserción ({name}, dB)",
                f"Retardo de grupo {d.transmission} ({name}, ns, suavizado {SMOOTHING_PCT:g} %)",
                f"U retardo de grupo {d.transmission} ({name}, ns, {k})",
            ]
            columns += [
                d.vswr, d.vswr_smoothed, d.vswr_u, d.vswr_limit, d.insertion_loss_db, d.insertion_loss_u, d.insertion_loss_limit, d.group_delay_ns, d.group_delay_u_ns,
            ]
            if np.isfinite(d.group_delay_low).any():  # with a tolerance of the group delay
                header += [f"Límite inferior retardo de grupo ({name}, ns)", f"Límite superior retardo de grupo ({name}, ns)"]
                columns += [d.group_delay_low, d.group_delay_high]
        write_csv(path, header, columns)
        return path

    def report_rows(self, nominal: list[float]) -> dict[str, list[dict[str, Any]]]:
        """Rows of the tables of the certificate: at each report frequency, the values of the nearest measured point.

        The VSWR and the group delay are the smoothed ones, as in the certificates of the laboratory; ``pasa``,
        the verdict of the point.
        """
        f = self.frequencies
        rows: dict[str, list[dict[str, Any]]] = {name: [] for name in self.directions}
        for target in nominal:
            index = int(np.argmin(np.abs(f - target)))
            for name, d in self.directions.items():
                rows[name].append(
                    {
                        "frecuencia": float(target),
                        "frecuencia_medida": float(f[index]),
                        "vswr": float(d.vswr_smoothed[index]),
                        "u_vswr": float(d.vswr_u[index]),
                        "limite_vswr": float(d.vswr_limit[index]),
                        "perdida_insercion": float(d.insertion_loss_db[index]),
                        "u_perdida_insercion": float(d.insertion_loss_u[index]),
                        "limite_perdida_insercion": float(d.insertion_loss_limit[index]),
                        "limite_perdida_insercion_max": float(d.loss_high[index]),  # an attenuator: −A_min
                        "retardo_grupo": float(d.group_delay_ns[index]),
                        "u_retardo_grupo": float(d.group_delay_u_ns[index]),
                        "limite_retardo_min": float(d.group_delay_low[index]),
                        "limite_retardo_max": float(d.group_delay_high[index]),
                        "pasa": bool(d.passes()[index]),
                    }
                )
        return rows


def report_frequencies(setting: int | list[Any] | None, start: float, stop: float, logarithmic: bool = False) -> list[float]:
    """Frequencies of the rows of the certificate.

    A number n (21 by default): n frequencies from ``start`` to ``stop``,
    equally spaced in a linear sweep and logarithmically spaced in a
    logarithmic one, rounded to two significant digits except the first and the
    last (21 points from 10 MHz to 26.5 GHz: 10 MHz, 1.3 GHz, 2.7 GHz, 4 GHz…
    26.5 GHz; logarithmic: …, 23 kHz, 340 MHz, 1.4 GHz…). A list
    (``[10 MHz, 1.3 GHz, …]``): those inside [start, stop].
    """
    if isinstance(setting, (list, tuple)):
        values = sorted(parse_frequency(value) for value in setting)
        return [value for value in values if start * (1 - 1e-9) <= value <= stop * (1 + 1e-9)]
    count = int(setting or DEFAULT_REPORT_POINTS)
    if count < 2 or stop <= start:
        return [start]
    spaced = np.geomspace(start, stop, count) if logarithmic and start > 0 else np.linspace(start, stop, count)
    values = [float(value) for value in spaced]
    rounded = [values[0]] + [float(f"{value:.2g}") for value in values[1:-1]] + [values[-1]]
    return list(dict.fromkeys(rounded))
