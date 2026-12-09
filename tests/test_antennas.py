"""Antenna factor and its uncertainty (0.23): the formulas against the examples of CISPR 16-1-6 and SAE ARP958."""

from __future__ import annotations

import math

import numpy as np
import pytest

from calelektra.antennas import budget as B
from calelektra.antennas import defaults as D
from calelektra.antennas import factor as F
from calelektra.antennas import phase_centre as P
from calelektra.antennas.instruments import Meter, MeterComponent


# ── constants and the site constant ───────────────────────────────────────────────────────────────────────────
def test_constants_are_those_of_the_standards():
    assert F.K_CONSTANT_DB == pytest.approx(20 * math.log10(39.8), abs=0.01)  # CISPR 16-1-6 Eq. 23: 20·lg(39,8/f_MHz)
    assert F.GAIN_CONSTANT_DB == pytest.approx(29.77, abs=0.01)  # F_a = 20·lg f − 29,77 − G
    assert F.ETA0 == pytest.approx(376.73, abs=0.01)
    # ARP958 C1: 10·lg f − 24,46 + E_D^max/2 is −K/2 of 1 m (far field)
    f = np.array([100e6, 1e9])
    assert 10 * np.log10(f / 1e6) - 24.46 + F.ARP958_ED_MAX_1M_DB / 2 == pytest.approx(-F.free_space_constant(f, 1.0) / 2, abs=0.02)
    assert 20 * math.log10(9.73) == pytest.approx(10 * math.log10(4 * math.pi * F.ETA0 / F.Z0), abs=0.001)


def test_near_field_of_arp958_d2():
    """At 1 m the far-field equation gives an AF too low by about 7 dB at 20 MHz and 4 dB at 30 MHz (D.2)."""
    shift = -F.near_field_correction(np.array([20e6, 30e6, 1e9]), 1.0) / 2
    assert shift[0] == pytest.approx(7.21, abs=0.01)
    assert shift[1] == pytest.approx(3.44, abs=0.01)
    assert abs(shift[2]) < 0.01
    x = 2 * math.pi * 30e6 / F.C0  # βd at 1 m
    assert F.effective_distance(1.0, 30e6) == pytest.approx(1 / math.sqrt(1 - 1 / x**2 + 1 / x**4), rel=1e-12)


def test_derivative_of_the_site_constant():
    f = np.array([30e6, 100e6, 1e9])
    for near in (False, True):
        step = 1e-6
        numeric = (F.free_space_constant(f, 2.5 + step, near) - F.free_space_constant(f, 2.5 - step, near)) / (2 * step)
        assert F.constant_derivative(f, 2.5, near) == pytest.approx(numeric, rel=1e-6)
    # CISPR 16-1-6 Annex E: 0,01 m at 2,5 m or 3 m → about 0,03 dB; 10 mm at 10 m → 0,017 dB… per antenna pair
    assert 0.01 * F.constant_derivative(1e9, 2.5) == pytest.approx(0.035, abs=0.001)
    assert 0.01 * F.constant_derivative(1e9, 3.0) == pytest.approx(0.029, abs=0.001)


# ── methods ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_identical_antennas_is_arp958_eq_6_and_7():
    f = np.array([200e6, 500e6, 1e9])
    sil = np.array([22.0, 27.0, 31.0])
    gain = F.arp958_gain(sil, f, 1.0)
    eq7 = 20 * np.log10(9.73 / F.wavelength(f)) - gain
    assert F.identical_antennas(sil, F.free_space_constant(f, 1.0)) == pytest.approx(eq7, abs=0.001)
    # the example of ARP958 3.5.2: 1 m gain of 10 dB at 200 MHz → AF1 = 16 − 10 = 6 dB
    assert F.factor_from_gain(10.0, 200e6) == pytest.approx(6.0, abs=0.3)
    # with the near field (D.2), r instead of d: the same as (A − K)/2 with e0 = 1/r
    g_near = F.arp958_gain(sil, f, F.effective_distance(1.0, f))
    eq7_near = 20 * np.log10(9.73 / F.wavelength(f)) - g_near
    assert F.identical_antennas(sil, F.free_space_constant(f, 1.0, True)) == pytest.approx(eq7_near, abs=0.001)


def test_three_antenna_method_cispr_and_arp958():
    f = np.array([200e6, 600e6])
    true = {"1": np.array([12.0, 20.0]), "2": np.array([10.0, 21.0]), "3": np.array([14.0, 19.5])}
    distances = {("2", "1"): 2.5, ("3", "1"): 2.52, ("3", "2"): 2.49}  # each pair with its own K (CISPR Eq. 31)
    pairs = []
    for (tx, rx), d in distances.items():
        k = F.free_space_constant(f, d, True)
        pairs.append(F.PairSil(tx, rx, true[tx] + true[rx] + k, k))
    solved = F.three_antenna(pairs)
    for name in true:
        assert solved[name] == pytest.approx(true[name], abs=1e-9)
    # ARP958 C1 (1 m, E_D^max = 16,9 dB) is the same with K of 1 m in the far field
    k1 = F.free_space_constant(f, 1.0)
    a12, a13, a23 = (true["1"] + true["2"] + k1, true["1"] + true["3"] + k1, true["2"] + true["3"] + k1)
    c1 = F.arp958_three_antenna(f, a12, a13, a23)
    assert c1["1"] == pytest.approx(true["1"], abs=0.02)
    assert c1["3"] == pytest.approx(true["3"], abs=0.02)
    with pytest.raises(ValueError):
        F.three_antenna(pairs[:2])


def test_standard_antenna_method():
    f = np.array([100e6])
    k = F.free_space_constant(f, 5.0)
    sta, auc, tx = np.array([9.5]), np.array([11.2]), np.array([8.0])
    assert F.standard_antenna(sta, tx + auc + k, tx + sta + k) == pytest.approx(auc)


def test_gain_and_factor_are_inverse():
    f = np.array([30e6, 1e9, 18e9])
    assert F.gain_from_factor(F.factor_from_gain(np.array([1.5, 6.0, 12.0]), f), f) == pytest.approx([1.5, 6.0, 12.0])
    assert F.CIRCULAR_TO_LINEAR_DB == pytest.approx(3.01, abs=0.01)


def test_arp958_lpda_correction():
    c = F.arp958_lpda_correction(np.array([150e6, 200e6, 600e6, 1e9, 2e9]))
    assert c == pytest.approx([0.0, 0.7, 0.4, 0.1, 0.0])


# ── monopoles and loops ───────────────────────────────────────────────────────────────────────────────────────
def test_ecsm_of_a_1_m_rod():
    """CISPR 16-1-6 5.1.2: a 1 m rod, radius 3,6 mm: h_e = 0,5 m, L_h = −6 dB(m), C_a = 12 pF."""
    assert F.rod_effective_height(1.0, 1e6) == pytest.approx(0.5, abs=1e-4)
    assert F.height_correction(0.5) == pytest.approx(-6.02, abs=0.01)
    assert F.rod_capacitance_pf(1.0, 0.0036) == pytest.approx(12.0, abs=0.05)
    assert F.rod_capacitance_pf(1.0, 0.0036, 30e6) > F.rod_capacitance_pf(1.0, 0.0036)  # Annex G: up near resonance
    # NOTE 1 of 5.1.2.5: a housing of 0,1 m lowers the AF about 0,8 dB
    assert F.height_correction(0.5, 0.1) - F.height_correction(0.5) == pytest.approx(0.83, abs=0.02)
    # G.7 and G.10: 12,6 pF instead of 10 pF → about 2,0 dB; 4 % of h_e → 0,34 dB
    assert F.capacitance_error_db(10.0, 2.6) == pytest.approx(-2.0, abs=0.01)
    assert F.effective_height_error_db(0.04) == pytest.approx(0.34, abs=0.005)
    s21_d, s21_l = np.array([0.5]), np.array([0.25])
    assert F.ecsm_factor(s21_d, s21_l, -6.02) == pytest.approx(20 * math.log10(2) + 6.02)


def test_loops_of_arp958():
    # 7.3: transmit loop 0,145 m, receive loop 0,61 m, 1 m: H = 2,13·10⁻⁴ A/m and AF 48,5 dB(S/m) at 100 Hz
    h_per_ampere = F.loop_field_per_ampere(np.array([100.0]), 0.145, 0.61, 1.0, 1)
    assert h_per_ampere * 9.34e-2 == pytest.approx(2.13e-4, rel=0.005)
    assert 20 * np.log10(h_per_ampere * 9.34e-2 / 8.0e-7) == pytest.approx(48.51, abs=0.02)
    # 6.1.1: RS01 loop (10 turns, 0,06 m radius) at 12 cm: 139,4 dBpT for 1 A
    axis = F.loop_field_per_ampere(np.array([300.0]), 0.12, 0.133, 0.12, 10, formula="eje")
    assert 20 * np.log10(F.MU0 * axis * 1e12) == pytest.approx(139.4, abs=0.05)
    # Tables 1 and 2: factors of the RE101 loop and of the 4 cm loop on 50 Ω (±0,1 dB of the rounding)
    t1 = F.small_loop_factor(np.array([30.0, 300.0, 1e3, 1e5]), 36, 0.0665, 10, 340e-6)
    assert t1 == pytest.approx([82.1, 62.1, 51.6, 23.0], abs=0.1)
    t2 = F.small_loop_factor(np.array([30.0, 300.0, 1e5]), 51, 0.02, 4, 2e-6)
    assert t2 == pytest.approx([99.1, 79.1, 28.6], abs=0.1)
    # with the VNA: current from S11 at the plane, voltage from S21
    s11, s21 = np.array([0.6 + 0.2j]), np.array([1e-3])
    expected = 20 * np.log10(h_per_ampere * abs(1 - s11) / (50 * abs(s21)))
    assert F.loop_pair_factor(s11, s21, h_per_ampere) == pytest.approx(expected)
    assert F.magnetic_to_flux_factor(0.0) == pytest.approx(1.98, abs=0.01)
    assert F.helmholtz_field_per_ampere(10, 0.5) == pytest.approx(8 / (5 * math.sqrt(5)) * 20)


def test_tem_cell():
    b = 0.4575
    s21_cell, s21_loop = np.array([0.9]), np.array([0.01])
    expected = 20 * math.log10(0.9 / 0.01) - 20 * math.log10(F.ETA0 * b)
    assert F.tem_cell_factor(s21_cell, s21_loop, b) == pytest.approx(expected)
    # with the net power: a matched cell (S11 = 0) whose output voltage equals the incident wave
    assert F.tem_cell_power_factor(np.array([0.0]), s21_loop, b) == pytest.approx(F.tem_cell_factor(np.array([1.0]), s21_loop, b))


# ── phase centres ─────────────────────────────────────────────────────────────────────────────────────────────
def test_lpda_phase_centre():
    g = P.LpdaGeometry(shortest_m=0.14, longest_m=0.75, shortest_distance_m=0.02, longest_distance_m=0.57)
    f = np.array([100e6, 200e6, 1e9, 2e9])
    d_f = g.tip_to_phase_centre(f)
    l_200 = 0.9 * F.C0 / (2 * 200e6)
    assert d_f[1] == pytest.approx((l_200 - 0.14) * 0.55 / 0.61 + 0.02)  # Eq. 55
    assert d_f[0] == pytest.approx(0.57) and d_f[3] == pytest.approx(0.02)  # kept at the longest / shortest dipole
    assert g.reference_distance == pytest.approx(0.295)  # the mid-point (7.5.2.1)
    assert P.phase_distance(2.5, g.offset(200e6), g.offset(200e6)) == pytest.approx(2.5 + 2 * (d_f[1] - 0.295))
    # two segments (Eq. 57): above f_d the short segment
    two = P.LpdaGeometry(0.14, 0.75, 0.02, 0.57, demarcation=(0.4, 0.2))
    f_d = 0.9 * F.C0 / (2 * 0.4)
    assert two.tip_to_phase_centre(np.array([f_d * 1.01]))[0] < 0.2 < two.tip_to_phase_centre(np.array([f_d * 0.99]))[0]
    # radome (Eq. 56): the phase centre goes from the front to the end of the active part
    radome = P.LpdaGeometry(radome=(200e6, 1e9, 0.5, 0.03))
    assert radome.tip_to_phase_centre(np.array([1e9, 200e6])) == pytest.approx([0.03, 0.53])


def test_drh_phase_centre_and_errors():
    d = np.array([1.0, 1.5, 2.0, 3.0])
    level = 3.0 - 20 * np.log10(d + 0.24)
    assert P.drh_phase_centre(d, level) == pytest.approx(0.24, abs=1e-4)
    # CISPR 16-1-6 7.5.2.2 / E.2: 20·lg((d + Δd)/d)
    assert P.phase_centre_error_db(3.0, 0.1) == pytest.approx(20 * math.log10(3.1 / 3.0))


# ── meters and budget ─────────────────────────────────────────────────────────────────────────────────────────
def test_meter_components():
    meter = Meter(
        componentes=[
            MeterComponent(nombre="Calibración", valor=0.002, tipo="expandida", k=2),
            MeterComponent(nombre="Resolución", valor=0.001, tipo="resolucion"),
            MeterComponent(nombre="Colocación", valor=0.003, tipo="rectangular"),
            MeterComponent(nombre="Repetibilidad", valor=0.001, tipo="normal"),
        ]
    )
    expected = math.sqrt(0.001**2 + (0.001 / (2 * math.sqrt(3))) ** 2 + (0.003 / math.sqrt(3)) ** 2 + 0.001**2)
    assert meter.standard == pytest.approx(expected)


def test_pattern_and_quadratic_rms():
    # CISPR 16-1-6 E.2: a DRH with φ_HP = 10° (half beamwidth): 1° of each antenna → 20·lg cos²(4,5°) = 0,05 dB
    p = B.pattern_coefficient(20.0)
    assert 2 * p * 1.0**2 == pytest.approx(-40 * math.log10(math.cos(math.radians(4.5))), rel=0.01)
    assert B.pattern_coefficient(360.0) == 0.0
    # a loop: θ_3 = 45°, the pattern of cos θ
    assert B.pattern_coefficient(90.0) == pytest.approx(B.POLARIZATION_COEFFICIENT)
    # polarization: 2° of each antenna (4° between them) → 0,02 dB
    assert B.POLARIZATION_COEFFICIENT * 4.0**2 == pytest.approx(-20 * math.log10(math.cos(math.radians(4))), rel=0.01)
    # one normal variable: √3·a·u²; Monte Carlo check of the root mean square of a·x²
    rng = np.random.default_rng(1)
    x = rng.normal(0, 0.7, 400_000)
    rms = float(np.sqrt(np.mean((0.02 * x**2) ** 2)))
    assert B.quadratic_rms([np.array([0.02])], [0.7])[0] == pytest.approx(rms, rel=0.01)
    assert B.quadratic_rms([np.array([0.02])], [0.7])[0] == pytest.approx(math.sqrt(3) * 0.02 * 0.49)


def _lpda(name: str) -> B.AntennaInfo:
    e, h = D.typical_beamwidths("log_periodica")
    return B.AntennaInfo(name, "log_periodica", e, h, phase_uncertainty=D.typical_phase_uncertainty("log_periodica"))


def _measurements(f, sils, names=(("2", "1"), ("3", "1"), ("3", "2")), vna_u=0.05):
    out = []
    for (tx, rx), sil in zip(names, sils):
        s21 = np.full(len(f), 10 ** (-sil / 20), dtype=complex)
        out.append(B.Measurement(f"{tx}→{rx}", f, np.full(len(f), 0.3 + 0j), s21, np.full(len(f), 0.25 + 0j), _lpda(tx), _lpda(rx), 2.5, None, np.full(len(f), vna_u)))
    return out


def test_tam_budget_weights_are_those_of_cispr_eq_34_to_36():
    f = np.array([200e6, 1e9])
    ms = _measurements(f, (30.0, 31.0, 29.0))
    rows = [B.BudgetRow(id="v", nombre="v", tipo="valor", actua_en="sil", valor=0.3, distribucion="rectangular")]
    ctx = B.BudgetContext("tam", f, ms, ms, D.default_meters())
    res = B.evaluate_budget(rows, ctx)
    assert res.lines[0].coefficient == pytest.approx(math.sqrt(3) / 2)  # Eq. 36
    assert res.combined_db == pytest.approx(math.sqrt(3) / 2 * 0.3 / math.sqrt(3))
    # the VNA of each pair, ½ each (Eq. 34)
    rows = [B.BudgetRow(id="vna", nombre="vna", tipo="vna", actua_en="sil")]
    res = B.evaluate_budget(rows, ctx)
    assert res.combined_db == pytest.approx(0.5 * math.sqrt(3 * 0.05**2))
    # distance: |∂K/∂d|·u_d of each pair
    rows = [B.BudgetRow(id="d", nombre="d", tipo="distancia", actua_en="k")]
    res = B.evaluate_budget(rows, B.BudgetContext("tam", f, ms, ms, D.default_meters(), near_field="omitir"))
    u_d = D.default_meters()["distancia"].standard
    assert res.combined_db == pytest.approx(math.sqrt(3) / 2 * 20 / (2.5 * math.log(10)) * u_d)


def test_sam_budget_counts_each_measurement_and_the_standard():
    f = np.array([100e6])
    sta = B.AntennaInfo("STA", "biconica", *D.typical_beamwidths("biconica"), standard_uncertainty=B.constant_curve(0.25))
    auc = B.AntennaInfo("AUC", "biconica", *D.typical_beamwidths("biconica"))
    tx = B.AntennaInfo("TX", "biconica", *D.typical_beamwidths("biconica"))
    one = lambda name, rx: B.Measurement(name, f, np.array([0.3 + 0j]), np.array([0.01 + 0j]), np.array([0.3 + 0j]), tx, rx, 5.0, None, np.array([0.05]), placement=True)
    ms = [one("STA", sta), one("AUC", auc)]
    ctx = B.BudgetContext("sam", f, ms, ms, D.default_meters(), antenna=auc)
    rows = [B.BudgetRow(id="sta", nombre="sta", tipo="factor_patron"), B.BudgetRow(id="vna", nombre="vna", tipo="vna", actua_en="sil")]
    res = B.evaluate_budget(rows, ctx)
    assert res.lines[0].standard_db == pytest.approx([0.25])  # Eq. 52, c_F = 1
    assert res.lines[1].standard_db == pytest.approx([math.sqrt(2) * 0.05])  # c_V = 1, two measurements
    # the placement: only the receiving antenna moves, distance error of each placement
    rows = [B.BudgetRow(id="d", nombre="d", tipo="distancia", actua_en="k")]
    res = B.evaluate_budget(rows, B.BudgetContext("sam", f, ms, ms, D.default_meters(), near_field="omitir", antenna=auc))
    u_d = D.default_meters()["distancia"].standard
    assert res.combined_db == pytest.approx(math.sqrt(2) * 20 / (5.0 * math.log(10)) * u_d)


def test_default_budgets_of_every_method():
    f = np.array([1e6, 10e6])
    for method in D.METHODS:
        rows = D.default_budget(method, kind=D.METHOD_TYPES[method][0])
        assert rows and len({row.id for row in rows}) == len(rows)
        for row in rows:
            assert row.kind in B.ROW_KINDS
            assert B.BudgetRow.model_validate(row.to_yaml_dict()) == row
    # an ECSM budget: the example values give contributions as CISPR 16-1-6 Table 4
    ms = [B.Measurement(name, f, np.zeros(2, complex), np.full(2, 0.5 + 0j), np.zeros(2, complex), vna_u_db=np.full(2, 0.035)) for name in ("Directa", "Antena")]
    ctx = B.BudgetContext("ecsm", f, ms, ms[1:], D.default_meters(), capacitance_pf=np.full(2, 11.0))
    rows = [B.BudgetRow(id="c", nombre="c", tipo="capacidad", parametros={"error_pf": 1.3}), B.BudgetRow(id="h", nombre="h", tipo="altura_efectiva")]
    res = B.evaluate_budget(rows, ctx)
    assert res.lines[0].standard_db[0] == pytest.approx(0.63, abs=0.01)  # 1,09 dB rectangular
    assert res.lines[1].standard_db[0] == pytest.approx(0.20, abs=0.01)  # 0,34 dB rectangular
