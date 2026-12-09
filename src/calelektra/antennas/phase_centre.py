"""Phase centres of LPDA (and hybrid) antennas and of horns (CISPR 16-1-6 7.5 and Annex E).

LPDA: the distance from the tip to the phase centre at f is interpolated between the shortest and the longest
dipoles (Eq. 55), with the length of the element resonant at f, l_f = 0,9·λ/2; with a curved taper, in two segments
split by a demarcation element (Eq. 57); inside a radome, from the design frequencies and the length of the active
part (Eq. 56). The separation of a pair between their phase centres is (Eq. 54)

    d_phase = d + (d_1f − d_1P) + (d_2f − d_2P),

d the distance between the reference points (the marks of the manufacturer or the mid-point between the shortest
and the longest dipoles), d_iP the distance from the tip to the reference point. Out of the band of the elements the
phase centre stays at the shortest or the longest one.

Horns: the distance is measured between the apertures and the phase centre is a distance Δ behind each one (by
bands, as declared by the manufacturer or measured, e.g. with ``drh_phase_centre``, Eq. 58): d_phase = d + Δ1 + Δ2.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from calelektra.antennas.factor import C0, LPDA_RESONANCE_FACTOR, as_array


def resonant_length(f_hz) -> np.ndarray:
    """Length of the dipole nominally resonant at f: 0,9·λ/2 (in m; «0,9·150/f_MHz» of CISPR 16-1-6)."""
    return LPDA_RESONANCE_FACTOR * C0 / (2 * as_array(f_hz))


@dataclass
class LpdaGeometry:
    """Geometry of the elements of an LPDA, distances from the tip of the antenna (m).

    ``reference_m``: from the tip to the reference point (the mark of the manufacturer); None, the mid-point between
    the shortest and the longest dipoles. ``demarcation``: (length, distance from the tip) of the element where the
    taper changes (two segments, Eq. 57). With a radome (``radome``) only the design frequencies and the length of the
    active part are known: (f_min Hz, f_max Hz, length m, distance from the tip to the element of f_max m).
    """

    shortest_m: float | None = None  # l_min
    longest_m: float | None = None  # l_max
    shortest_distance_m: float | None = None  # d_min (tip → shortest dipole)
    longest_distance_m: float | None = None  # d_max (tip → longest dipole)
    reference_m: float | None = None  # d_P
    demarcation: tuple[float, float] | None = None  # (l_d, d_d)
    radome: tuple[float, float, float, float] | None = None  # (f_min, f_max, d_LPDA, tip → f_max element)

    @property
    def complete(self) -> bool:
        if self.radome is not None:
            return True
        return None not in (self.shortest_m, self.longest_m, self.shortest_distance_m, self.longest_distance_m)

    @property
    def reference_distance(self) -> float:
        """d_P: the mark, or the mid-point between the shortest and the longest dipoles (CISPR 16-1-6 7.5.2.1)."""
        if self.reference_m is not None:
            return float(self.reference_m)
        if self.radome is not None:
            _, _, length, front = self.radome
            return front + length / 2
        return (float(self.shortest_distance_m) + float(self.longest_distance_m)) / 2

    def tip_to_phase_centre(self, f_hz) -> np.ndarray:
        """d_f: distance from the tip to the phase centre at f (Eq. 55, 56 or 57)."""
        f = as_array(f_hz)
        if self.radome is not None:
            f_min, f_max, length, front = self.radome
            fraction = (1 / f_max - 1 / f) / (1 / f_max - 1 / f_min)
            return front + np.clip(fraction, 0.0, 1.0) * length
        if not self.complete:
            raise ValueError("Faltan las longitudes o las distancias de los dipolos de la LPDA")
        if self.demarcation is None:
            return _interpolated(f, self.shortest_m, self.longest_m, self.shortest_distance_m, self.longest_distance_m)
        l_d, d_d = self.demarcation
        segment_a = _interpolated(f, self.shortest_m, l_d, self.shortest_distance_m, d_d)  # above f_d
        segment_b = _interpolated(f, l_d, self.longest_m, d_d, self.longest_distance_m)  # below f_d
        f_d = LPDA_RESONANCE_FACTOR * C0 / (2 * l_d)  # Eq. 57
        return np.where(f >= f_d, segment_a, segment_b)

    def offset(self, f_hz) -> np.ndarray:
        """d_f − d_P: how much farther the phase centre is than the reference point (m)."""
        return self.tip_to_phase_centre(f_hz) - self.reference_distance


def _interpolated(f: np.ndarray, l_min, l_max, d_min, d_max) -> np.ndarray:
    """Eq. 55: d_f = (l_f − l_min)·(d_max − d_min)/(l_max − l_min) + d_min, kept between d_min and d_max."""
    l_f = np.clip(resonant_length(f), l_min, l_max)
    return (l_f - l_min) * (d_max - d_min) / (l_max - l_min) + d_min


def phase_distance(distance_m, offset_1_m, offset_2_m) -> np.ndarray:
    """d_phase = d + (d_1f − d_1P) + (d_2f − d_2P) (Eq. 54), or d + Δ1 + Δ2 for horns."""
    return as_array(distance_m) + as_array(offset_1_m) + as_array(offset_2_m)


def phase_centre_error_db(distance_m, error_m) -> np.ndarray:
    """Error of the SIL for an error Δd of the separation: 20·lg((d + Δd)/d) dB (CISPR 16-1-6 7.5.2.2, E.2)."""
    d = as_array(distance_m)
    return 20 * np.log10((d + as_array(error_m)) / d)


def drh_phase_centre(distances_m, transmission_db, search_m: tuple[float, float] = (-0.5, 1.0)) -> float:
    """Distance correction d_x of a pair of identical horns at one frequency (CISPR 16-1-6 7.5.3.2, Eq. 58), in m.

    With the transmissions 20·lg|S21| = 10·lg(P2(d)/P1) measured at several separations d between the apertures,
    √(P2/P1)·(d + d_x) is constant when d_x is the sum of the distances from the apertures to the phase centres:
    d_x minimizes, in the least-squares sense, the spread of 10·lg(P2/P1) + 20·lg(d + d_x) around its mean (the
    phase centre of each horn is d_x/2 behind its aperture).
    """
    d = as_array(distances_m)
    level = as_array(transmission_db)
    if len(d) < 3:
        raise ValueError("Se necesitan al menos tres distancias")

    def spread(dx: float) -> float:
        if np.any(d + dx <= 0):
            return math.inf
        values = level + 20 * np.log10(d + dx)
        return float(np.sum((values - values.mean()) ** 2))

    low, high = search_m
    grid = np.linspace(low, high, 301)
    best = float(grid[int(np.argmin([spread(x) for x in grid]))])
    a, b = best - (high - low) / 300, best + (high - low) / 300
    golden = (math.sqrt(5) - 1) / 2
    for _ in range(60):  # golden-section refinement around the best point of the grid
        c, e = b - golden * (b - a), a + golden * (b - a)
        if spread(c) < spread(e):
            b = e
        else:
            a = c
    return (a + b) / 2
