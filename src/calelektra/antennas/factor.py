"""Antenna factor (AF) of each calibration method: free space, no ground plane and no height scan.

Notation as CISPR 16-1-6 (``docs/24_calibracion_de_antenas.md``):

- ``F_a``: antenna factor in dB(1/m), E/V with the antenna on a 50 Ω receiver;
- ``A``: site insertion loss (SIL) of a pair of antennas, in dB: the received voltage with the cables joined
  directly over that with the antennas. With the VNA calibrated at the connectors of the antennas (the reference
  planes, as any 2-port test) it is ``A = −20·lg|S21|``;
- ``K``: site constant of a pair, in dB(m²): ``K = 20·lg(Z0·c / (η0·f)) − 20·lg e0`` with e0 the normalized field
  (1/m): ``1/d`` in the far field, ``|1 − j/(βd) − 1/(βd)²| / d`` with the near field (CISPR 16-1-6 C.31; the
  effective distance of SAE ARP958 D.2 is ``1/e0``). In free space ``A(i, j) = F_a(i) + F_a(j) + K(i, j)``.

Methods: three antennas (TAM, CISPR Eq. 31, ARP958 C1), standard antenna (SAM, CISPR Eq. 51), two identical
antennas (ARP958 Eq. 6 and 7), ECSM of monopoles (CISPR Eq. 2 to 6, ARP958 5.2), loops in a TEM cell (CISPR Eq.
11 and 12) and pairs of coaxial loops (ARP958 6 and 7, Eq. 11 to 13). The constants are those of physics (c, μ0,
η0 = μ0·c); the standards round them (39,8, 29,77, 9,73, 377 Ω): differences below 0,01 dB.

Frequencies in Hz, distances in m, everything vectorized with numpy.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

C0 = 299_792_458.0  # speed of light, m/s
MU0 = 1.25663706212e-6  # magnetic constant, H/m (CODATA 2018)
ETA0 = MU0 * C0  # impedance of free space, 376,73 Ω
Z0 = 50.0  # reference impedance of the receiver, Ω

K_CONSTANT_DB = 20 * math.log10(Z0 * C0 / (ETA0 * 1e6))  # 31,995 dB: K = this − 20·lg f_MHz − 20·lg e0 («39,8» of CISPR)
GAIN_CONSTANT_DB = 20 * math.log10(C0 / 1e6) - 10 * math.log10(4 * math.pi * ETA0 / Z0)  # 29,774 dB: F_a = 20·lg f_MHz − this − G
ARP958_ED_MAX_1M_DB = 16.9  # E_D^max of ARP958 at 1 m in free space (C1); the exact value is 16,92 dB
CIRCULAR_TO_LINEAR_DB = 10 * math.log10(2)  # 3,01 dB: a circularly polarized antenna for linearly polarized fields
MAGNETIC_FLUX_OFFSET_DB = 20 * math.log10(MU0 * 1e6)  # 1,98 dB: dB(pT/µV) = dB(S/m) + this (B = µ0·H)
ROD_CAPACITANCE_PF_M = 55.6  # pF/m of CISPR 16-1-6 Eq. 4 and ARP958 Eq. 10b (1/(60·c), rounded as the standards)
LPDA_RESONANCE_FACTOR = 0.9  # length of the element resonant at f: 0,9·λ/2 (CISPR 16-1-6 Eq. 55)


def as_array(value) -> np.ndarray:
    return np.asarray(value, dtype=float)


def wavelength(f_hz) -> np.ndarray:
    return C0 / as_array(f_hz)


def wavenumber(f_hz) -> np.ndarray:
    """β = 2π/λ, in rad/m."""
    return 2 * np.pi * as_array(f_hz) / C0


def db20(value) -> np.ndarray:
    """20·lg|value| (NaN where the value is 0 or not finite)."""
    magnitude = np.abs(np.asarray(value))
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 20 * np.log10(magnitude)
    return np.where(np.isfinite(out), out, np.nan)


def insertion_loss(s21) -> np.ndarray:
    """SIL A = −20·lg|S21| in dB, with S21 measured between the calibrated planes."""
    return -db20(s21)


# ── the field of the pair and the site constant ─────────────────────────────────────────────────────────────────
def near_field_term(f_hz, distance_m) -> np.ndarray:
    """|1 − j/(βd) − 1/(βd)²| = √(1 − 1/(βd)² + 1/(βd)⁴): the near field of an electric dipole, broadside."""
    x = wavenumber(f_hz) * as_array(distance_m)
    return np.sqrt(1 - 1 / x**2 + 1 / x**4)


def field_e0(distance_m, f_hz=None, near_field: bool = False) -> np.ndarray:
    """Normalized field e0 of a pair, in 1/m: 1/d, or with the near field (CISPR 16-1-6 C.31)."""
    d = as_array(distance_m)
    if not near_field:
        return 1 / d
    return near_field_term(f_hz, d) / d


def effective_distance(distance_m, f_hz) -> np.ndarray:
    """Effective distance r of SAE ARP958 D.2 (the near field of the separation d): r = d / √(1 − 1/(βd)² + 1/(βd)⁴)."""
    return 1 / field_e0(distance_m, f_hz, True)


def site_constant(f_hz, e0) -> np.ndarray:
    """K = 20·lg(Z0·c/(η0·f)) − 20·lg e0, in dB(m²)."""
    return K_CONSTANT_DB - 20 * np.log10(as_array(f_hz) / 1e6) - 20 * np.log10(as_array(e0))


def free_space_constant(f_hz, distance_m, near_field: bool = False) -> np.ndarray:
    """K of a pair of antennas at the distance d (between their phase centres or reference points), in free space."""
    return site_constant(f_hz, field_e0(distance_m, f_hz, near_field))


def near_field_correction(f_hz, distance_m) -> np.ndarray:
    """K with the near field minus K in the far field, dB: −20·lg|1 − j/(βd) − 1/(βd)²| (negative below λ/2π)."""
    return -20 * np.log10(near_field_term(f_hz, distance_m))


def constant_derivative(f_hz, distance_m, near_field: bool = False) -> np.ndarray:
    """∂K/∂d in dB/m: (20/ln 10)·(1/d), plus the change of the near-field term."""
    d = as_array(distance_m)
    far = 20 / math.log(10) / d
    if not near_field:
        return far * np.ones_like(as_array(f_hz))
    beta = wavenumber(f_hz)
    x = beta * d
    g2 = 1 - 1 / x**2 + 1 / x**4
    return far - 20 / math.log(10) * beta * (1 / x**3 - 2 / x**5) / g2


# ── antenna factor and gain ─────────────────────────────────────────────────────────────────────────────────────
def gain_from_factor(factor_db, f_hz) -> np.ndarray:
    """Realized gain in dBi of an antenna with the factor F_a (CISPR 16-1-6 C.2.1): G = 20·lg f_MHz − 29,77 − F_a."""
    return 20 * np.log10(as_array(f_hz) / 1e6) - GAIN_CONSTANT_DB - as_array(factor_db)


def factor_from_gain(gain_dbi, f_hz) -> np.ndarray:
    """F_a = 20·lg f_MHz − 29,77 − G (ARP958 Eq. 7 and 8: 20·lg(9,73/λ) − G)."""
    return 20 * np.log10(as_array(f_hz) / 1e6) - GAIN_CONSTANT_DB - as_array(gain_dbi)


# ── methods ─────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class PairSil:
    """SIL A and site constant K of a pair of antennas (``tx`` transmits, ``rx`` receives)."""

    tx: str
    rx: str
    sil_db: np.ndarray
    constant_db: np.ndarray

    @property
    def antennas(self) -> frozenset[str]:
        return frozenset((self.tx, self.rx))


def three_antenna(pairs: Iterable[PairSil]) -> dict[str, np.ndarray]:
    """F_a of the three antennas from their three pairs (CISPR 16-1-6 Eq. 31; SAE ARP958 C1 at 1 m).

    F_a(i) = ½·[A(i,j) + A(i,k) − A(j,k) − K(i,j) − K(i,k) + K(j,k)], each pair with its own K (its distance and
    phase centres). The antennas are reciprocal: A(i,j) = A(j,i), whichever transmits.
    """
    pairs = list(pairs)
    antennas = sorted({name for pair in pairs for name in pair.antennas})
    if len(antennas) != 3 or len(pairs) != 3 or len({pair.antennas for pair in pairs}) != 3:
        raise ValueError("El método de las tres antenas necesita los tres pares de tres antenas")
    factors = {}
    for name in antennas:
        own = [pair for pair in pairs if name in pair.antennas]
        other = next(pair for pair in pairs if name not in pair.antennas)
        total = own[0].sil_db + own[1].sil_db - other.sil_db - own[0].constant_db - own[1].constant_db + other.constant_db
        factors[name] = 0.5 * total
    return factors


def standard_antenna(standard_factor_db, sil_auc_db, sil_standard_db) -> np.ndarray:
    """F_a(AUC) = F_a(STA) + [V_STA − V_AUC] (CISPR 16-1-6 Eq. 51): with the SIL, F_a(STA) + A_AUC − A_STA.

    The STA and the AUC are measured in the same place, with the same transmitting antenna and setting.
    """
    return as_array(standard_factor_db) + as_array(sil_auc_db) - as_array(sil_standard_db)


def identical_antennas(sil_db, constant_db) -> np.ndarray:
    """F_a of each of two identical antennas: ½·(A − K) (SAE ARP958 Eq. 6 and 7 with r = 1/e0)."""
    return 0.5 * (as_array(sil_db) - as_array(constant_db))


def arp958_gain(sil_db, f_hz, distance_m) -> np.ndarray:
    """The «1 m gain» G (dBi) of two identical antennas, ARP958 Eq. 6: 10·lg(4π·r/λ) + 20·lg(V_R/V_T)/2."""
    return 10 * np.log10(4 * np.pi * as_array(distance_m) / wavelength(f_hz)) - 0.5 * as_array(sil_db)


def arp958_three_antenna(f_hz, sil_12, sil_13, sil_23, ed_max_db: float = ARP958_ED_MAX_1M_DB) -> dict[str, np.ndarray]:
    """ARP958 C1 as written (1 m, far field): AF_1 = 10·lg f_M − 24,46 + 0,5·(E_D^max + A_1 + A_2 − A_3)…"""
    base = 10 * np.log10(as_array(f_hz) / 1e6) - 24.46 + 0.5 * ed_max_db
    a1, a2, a3 = as_array(sil_12), as_array(sil_13), as_array(sil_23)
    return {"1": base + 0.5 * (a1 + a2 - a3), "2": base + 0.5 * (a1 + a3 - a2), "3": base + 0.5 * (a2 + a3 - a1)}


def arp958_lpda_correction(f_hz) -> np.ndarray:
    """Residual phase-centre correction of an LPDA calibrated at 1 m tip to tip with an identical one (ARP958 D.1):
    0,85 − 0,6·f_MHz/800 dB, from 200 MHz (0,7 dB) to 1 GHz (0,1 dB); 0 outside that range."""
    f_mhz = as_array(f_hz) / 1e6
    inside = (f_mhz >= 200 - 1e-9) & (f_mhz <= 1000 + 1e-9)
    return np.where(inside, 0.85 - 0.6 * f_mhz / 800, 0.0)


def tip_correction(distance_m, phase_centre_m) -> np.ndarray:
    """Field at the tip of an LPDA from the field at its phase centre (ARP958 D.1): 20·lg((r + P)/r) dB."""
    r = as_array(distance_m)
    return 20 * np.log10((r + as_array(phase_centre_m)) / r)


def distance_correction(phase_distance_m, distance_m) -> np.ndarray:
    """ΔE = 20·lg(d_phase/d) (CISPR 16-1-6 A.1): the field at d from the field measured at d_phase."""
    return 20 * np.log10(as_array(phase_distance_m) / as_array(distance_m))


# ── monopoles: equivalent capacitance substitution method (ECSM) ───────────────────────────────────────────────
def rod_effective_height(height_m, f_hz) -> np.ndarray:
    """h_e = (λ/2π)·tan(πh/λ) (CISPR 16-1-6 Eq. 3); h/2 at low frequency."""
    lam = wavelength(f_hz)
    return lam / (2 * np.pi) * np.tan(np.pi * as_array(height_m) / lam)


def rod_capacitance_pf(height_m, radius_m, f_hz=None) -> np.ndarray:
    """C_a = 55,6·h / (ln(h/a) − 1) · tan(2πh/λ)/(2πh/λ), in pF (CISPR 16-1-6 Eq. 4, ARP958 Eq. 10b)."""
    h = as_array(height_m)
    base = ROD_CAPACITANCE_PF_M * h / (np.log(h / as_array(radius_m)) - 1)
    if f_hz is None:
        return base
    x = 2 * np.pi * h / wavelength(f_hz)
    return base * np.tan(x) / x


def height_correction(effective_height_m, housing_height_m: float = 0.0) -> np.ndarray:
    """L_h = 20·lg(h_e + h_b/2) in dB(m) (CISPR 16-1-6 Eq. 5 and 6): −6 dB(m) for a 1 m rod."""
    return 20 * np.log10(as_array(effective_height_m) + housing_height_m / 2)


def ecsm_factor(s21_direct, s21_antenna, height_correction_db) -> np.ndarray:
    """F_ac = V_D − V_L − L_h (CISPR 16-1-6 Eq. 2): V_D with the VNA at the T-connector, V_L at the matching unit."""
    return db20(s21_direct) - db20(s21_antenna) - as_array(height_correction_db)


def capacitance_error_db(capacitance_pf, error_pf) -> np.ndarray:
    """Error of F_ac for a capacitance C_a + ε (CISPR 16-1-6 G.7): 20·lg(C_a/(C_a + ε)) dB."""
    c = as_array(capacitance_pf)
    return 20 * np.log10(c / (c + as_array(error_pf)))


def effective_height_error_db(relative_error) -> np.ndarray:
    """Error of L_h for h_e·(1 + x) (CISPR 16-1-6 G.10): 20·lg(1 + x) dB; 0,34 dB for 4 %."""
    return 20 * np.log10(1 + as_array(relative_error))


# ── loops ──────────────────────────────────────────────────────────────────────────────────────────────────────
def tem_cell_factor(s21_cell, s21_loop, septum_m) -> np.ndarray:
    """Magnetic antenna factor of a loop in a TEM cell, dB(S/m) (CISPR 16-1-6 Eq. 11 and 12).

    E = V/b with V the voltage at the output of the cell (into 50 Ω) and H = E/η0; with the VNA the same incident wave
    gives V (``s21_cell``, the output of the cell on P2) and the voltage of the loop (``s21_loop``, the cell ended in
    50 Ω): F_H = 20·lg|S21_cell| − 20·lg|S21_loop| − 20·lg(η0·b).
    """
    return db20(s21_cell) - db20(s21_loop) - 20 * np.log10(ETA0 * as_array(septum_m))


def tem_cell_power_factor(s11_cell, s21_loop, septum_m, cell_impedance: float = Z0) -> np.ndarray:
    """The same from the net power at the input of the cell (Eq. 11, E = √(P_net·Z0)/b) and the loop on P2:
    F_H = 10·lg(1 − |S11|²) + 10·lg(Z_c/Z0) − 20·lg|S21_loop| − 20·lg(η0·b)."""
    s11 = np.abs(np.asarray(s11_cell))
    return (
        10 * np.log10(1 - s11**2) + 10 * np.log10(cell_impedance / Z0) - db20(s21_loop) - 20 * np.log10(ETA0 * as_array(septum_m))
    )


def loop_field_per_ampere(
    f_hz,
    transmit_diameter_m: float,
    receive_diameter_m: float,
    distance_m: float,
    transmit_turns: float = 1.0,
    formula: str = "promediada",
) -> np.ndarray:
    """H/I (1/m) of a transmitting loop at a coaxial receiving loop.

    - ``promediada`` (ARP958 Eq. 12, loops at 1 m): averaged over the receiving loop, with the retardation term:
      H/I = (1/2π)·π·(d_t²/4)·n_t·√(1 + (2πf/c)²·R²) / R³, R² = L² + (d_t/2)² + (d_r/2)²;
    - ``eje`` (ARP958 6.1, RS101 / RE101 loops at 12 cm or 5 cm): on the axis, at the centre of the receiving loop,
      quasi-static: H/I = n_t·a² / (2·(a² + L²)^{3/2}), a = d_t/2.
    """
    f = as_array(f_hz)
    if formula == "eje":
        a = transmit_diameter_m / 2
        return np.full_like(f, transmit_turns * a**2 / (2 * (a**2 + distance_m**2) ** 1.5))
    if formula != "promediada":
        raise ValueError(f"Fórmula del campo de los cuadros desconocida: {formula}")
    r2 = distance_m**2 + (transmit_diameter_m / 2) ** 2 + (receive_diameter_m / 2) ** 2
    area = np.pi * transmit_diameter_m**2 / 4
    return area * transmit_turns / (2 * np.pi) * np.sqrt(1 + (2 * np.pi * f / C0) ** 2 * r2) / r2**1.5


def loop_pair_factor(s11_transmit, s21, field_per_ampere) -> np.ndarray:
    """Magnetic antenna factor of the receiving loop, dB(S/m) (ARP958 Eq. 13, AF = 20·lg(H/V)).

    The current of the transmitting loop is that of its port, at the calibrated plane: I = a1·(1 − S11)/√Z0; the
    voltage of the receiving loop on 50 Ω, V = b2·√Z0: H/V = (H/I)·(1 − S11)/(Z0·S21).
    """
    return 20 * np.log10(as_array(field_per_ampere)) + db20(1 - np.asarray(s11_transmit)) - db20(s21) - 20 * math.log10(Z0)


def small_loop_factor(f_hz, turns: float, radius_m: float, winding_resistance: float, winding_inductance: float, load: float = Z0):
    """Theoretical factor of a small loop on a load, dB(pT/µV) (ARP958 Eq. 11, Tables 1 and 2):
    B/V = √((1 + R_w/R_L)² + (2πf·L_w/R_L)²) / (2πf·N·A)."""
    w = 2 * np.pi * as_array(f_hz)
    area = np.pi * radius_m**2
    ratio = np.sqrt((1 + winding_resistance / load) ** 2 + (w * winding_inductance / load) ** 2) / (w * turns * area)
    return 20 * np.log10(ratio) + 120.0  # T/V → pT/µV


def helmholtz_field_per_ampere(turns: float, radius_m: float) -> float:
    """H/I = 8/(5√5)·N/r (1/m) at the centre of a pair of Helmholtz coils (CISPR 16-1-6 H.1)."""
    return 8 / (5 * math.sqrt(5)) * turns / radius_m


def magnetic_to_flux_factor(factor_s_per_m) -> np.ndarray:
    """dB(S/m) → dB(pT/µV)."""
    return as_array(factor_s_per_m) + MAGNETIC_FLUX_OFFSET_DB
