"""The networks of the LISN (artificial mains networks, AMN) of each standard (0.24, ``docs/25``).

A LISN is calibrated line by line with respect to ground (the reference ground or its metal enclosure): for each line,
its impedance at the EUT terminal with the receiver port in 50 Ω and, if it has a receiver (signal output) port, the
voltage division factor between the EUT terminal and that port and (CISPR) the isolation between the mains terminal
and that port.

- **CISPR 16-1-2** (4.2 to 4.6, 4.8 and table 4): V-AMN 50 Ω ‖ (50 µH + 5 Ω), 9 kHz – 150 kHz (4.3); 50 Ω ‖ 50 µH,
  0,15 – 30 MHz (4.4); both combined, 9 kHz – 30 MHz (note of 4.3); 50 Ω ‖ (5 µH + 1 Ω), 0,15 – 108 MHz (4.5); and
  the V-AMN of 150 Ω (4.6). |Z| within ±20 % and the phase within ±11,5° of the nominal (the 150 Ω one: (150 ± 20) Ω
  with a phase of at most 20°). The nominal values of its tables 1 to 3 are those of the circuit 50 Ω ‖ (R + jωL),
  computed here. The isolation: a minimum FD, 40 dB or rising linearly with lg f from 0 dB in the lowest band, plus
  the attenuation A of the internal 10 dB attenuator (equation 1).
- **MIL-STD-461G** (4.3.6, figures 6 and 7; appendix A, figures A-2 and A-3): the 50 µH LISN — 5 Ω and 8 µF from the
  power source side of the 50 µH inductor to ground, 0,25 µF and 1 kΩ to the 50 Ω signal output port — and the
  alternative 5 µH LISN (1 µF and 0,1 µF): |Z| within ±20 %, no phase requirement. Measured with the signal output in
  50 Ω and the power input unterminated. The voltage drop of the coupling capacitor (CE102, figure A-11) is the
  voltage division factor.
- **ECSS-E-ST-20-07C Rev.1** (5.2.4, figure 5-2): per lead x µH and y Ω (2 µH and 0,1 Ω if not specified) to the
  source side, decoupled to the enclosure by 470 nF – 10 µF, and 50 Ω from the EUT side to the enclosure. No receiver
  port (the conducted emissions are measured with current probes) and no tolerance: that of the test plan (EMEVP) or
  of the laboratory. Measured with the power input unterminated.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

STANDARDS: dict[str, str] = {
    "cispr_16_1_2": "CISPR 16-1-2",
    "mil_std_461": "MIL-STD-461G",
    "ecss_e_st_20_07": "ECSS-E-ST-20-07C",
}
CISPR_TOLERANCE_PCT = 20.0  # |Z| (CISPR 16-1-2 4.3 to 4.5; MIL-STD-461G figure 7)
CISPR_TOLERANCE_DEG = 11.5  # phase (CISPR 16-1-2 4.3 to 4.5)


@dataclass(frozen=True)
class Circuit:
    """One line of a LISN between its EUT terminal (E), the source side of its line inductance (K) and its receiver
    port (R), with respect to ground (the reference ground or the enclosure)."""

    inductance: float  # H, from E to K
    resistance: float = 0.0  # Ω, in series with the inductance
    source_capacitor: float | None = None  # F, from K to ground (None: K is at ground, the ideal V-AMN)
    source_resistance: float = 0.0  # Ω, in series with that capacitor
    termination: float = 50.0  # Ω: the receiver (CISPR, MIL) or the resistor to the enclosure (ECSS)
    coupling_capacitor: float | None = None  # F, from E to the receiver (None: direct)
    bleed: float | None = None  # Ω, from the receiver to ground (the 1 kΩ of MIL-STD-461G)
    receiver_port: bool = True  # the termination is the 50 Ω receiver port (no: an internal resistor, ECSS)

    def line_branch(self, f) -> np.ndarray:
        """Z of the branch from E to ground through the line inductance (and the source-side capacitor)."""
        w = 2 * np.pi * np.asarray(f, dtype=float)
        z = self.resistance + 1j * w * self.inductance
        if self.source_capacitor:
            with np.errstate(divide="ignore"):
                z = z + self.source_resistance + 1 / (1j * w * self.source_capacitor)
        return z

    def receiver_load(self) -> float:
        """The termination of the receiver with the bleed resistor in parallel."""
        if self.bleed:
            return self.termination * self.bleed / (self.termination + self.bleed)
        return self.termination

    def measurement_branch(self, f) -> np.ndarray:
        """Z of the branch from E to ground through the coupling capacitor and the termination."""
        w = 2 * np.pi * np.asarray(f, dtype=float)
        z = np.full(w.shape, self.receiver_load(), dtype=complex)
        if self.coupling_capacitor:
            with np.errstate(divide="ignore"):
                z = z + 1 / (1j * w * self.coupling_capacitor)
        return z

    def impedance(self, f) -> np.ndarray:
        """Z at the EUT terminal with respect to ground (the receiver port in 50 Ω, the mains terminal open)."""
        line, measurement = self.line_branch(f), self.measurement_branch(f)
        return line * measurement / (line + measurement)

    def division(self, f) -> np.ndarray:
        """The nominal voltage division factor 20·lg|V_E/V_R| (dB) of the circuit, without an internal attenuator."""
        if not self.receiver_port:
            return np.full(np.shape(f), np.nan)
        return 20 * np.log10(np.abs(self.measurement_branch(f) / self.receiver_load()))


@dataclass(frozen=True)
class Network:
    """A network of a standard: its circuit (or a resistive nominal), its range, its tolerances and its isolation."""

    id: str
    standard: str
    name: str
    clause: str
    span: tuple[float, float]  # Hz: where the standard specifies it
    circuit: Circuit
    tolerance_pct: float | None = CISPR_TOLERANCE_PCT  # |Z| ± % (None: none in the standard)
    tolerance_deg: float | None = CISPR_TOLERANCE_DEG  # phase ± ° around the nominal (None: none)
    resistive: float | None = None  # a resistive nominal (the 150 Ω V-AMN)
    tolerance_ohm: float | None = None  # |Z| ± Ω (the 150 Ω V-AMN)
    phase_limit_deg: float | None = None  # |phase| ≤ (the 150 Ω V-AMN)
    isolation: tuple[tuple[float, float, float, float], ...] = ()  # (f1, f2, FD at f1, FD at f2): linear with lg f
    pieces: tuple[tuple[float, float, str], ...] = ()  # a combination: the networks of each band
    division_nominal: bool = False  # its nominal division factor is that of its circuit (MIL-STD-461G figure A-11)

    @property
    def standard_name(self) -> str:
        return STANDARDS.get(self.standard, self.standard)

    @property
    def receiver_port(self) -> bool:
        return self.circuit.receiver_port

    def nominal(self, f) -> np.ndarray:
        """The nominal impedance (complex, Ω) at ``f``: that of its circuit, of each band of a combination, or the
        resistive one."""
        f = np.asarray(f, dtype=float)
        if self.resistive is not None:
            return np.full(f.shape, complex(self.resistive))
        if self.pieces:
            z = np.full(f.shape, np.nan, dtype=complex)
            for low, high, network in self.pieces:
                band = (f >= low * (1 - 1e-9)) & (f <= high * (1 + 1e-9))
                z[band] = NETWORKS[network].nominal(f[band])
            return z
        return self.circuit.impedance(f)

    def inside(self, f) -> np.ndarray:
        f = np.asarray(f, dtype=float)
        return (f >= self.span[0] * (1 - 1e-9)) & (f <= self.span[1] * (1 + 1e-9))

    def isolation_minimum(self, f) -> np.ndarray:
        """FD (dB) of table 4 of CISPR 16-1-2 at ``f`` (NaN where none is required)."""
        f = np.asarray(f, dtype=float)
        out = np.full(f.shape, np.nan)
        for f1, f2, d1, d2 in self.isolation:
            band = (f >= f1 * (1 - 1e-9)) & (f <= f2 * (1 + 1e-9))
            out[band] = d1 + (d2 - d1) * np.log10(f[band] / f1) / np.log10(f2 / f1)
        return out

    def division(self, f) -> np.ndarray:
        """The nominal voltage division factor (dB) where the standard gives it (MIL-STD-461G), else NaN."""
        if not self.division_nominal:
            return np.full(np.shape(f), np.nan)
        return self.circuit.division(f)

    def with_circuit(self, **changes) -> Network:
        return replace(self, circuit=replace(self.circuit, **changes))


def _network(*args, **kwargs) -> Network:
    return Network(*args, **kwargs)


NETWORKS: dict[str, Network] = {
    network.id: network
    for network in (
        _network(
            "cispr_50uh_5ohm", "cispr_16_1_2", "V-AMN 50 Ω ‖ (50 µH + 5 Ω)", "CISPR 16-1-2 4.3", (9e3, 150e3),
            Circuit(50e-6, 5.0), isolation=((9e3, 50e3, 0.0, 40.0), (50e3, 30e6, 40.0, 40.0)),
        ),
        _network(
            "cispr_50uh", "cispr_16_1_2", "V-AMN 50 Ω ‖ 50 µH", "CISPR 16-1-2 4.4", (150e3, 30e6), Circuit(50e-6),
            isolation=((150e3, 30e6, 40.0, 40.0),),
        ),
        _network(
            "cispr_50uh_5ohm_ab", "cispr_16_1_2", "V-AMN 50 Ω ‖ (50 µH + 5 Ω) y 50 Ω ‖ 50 µH", "CISPR 16-1-2 4.3 y 4.4",
            (9e3, 30e6), Circuit(50e-6, 5.0), isolation=((9e3, 50e3, 0.0, 40.0), (50e3, 30e6, 40.0, 40.0)),
            pieces=((9e3, 150e3, "cispr_50uh_5ohm"), (150e3, 30e6, "cispr_50uh")),
        ),
        _network(
            "cispr_5uh_1ohm", "cispr_16_1_2", "V-AMN 50 Ω ‖ (5 µH + 1 Ω)", "CISPR 16-1-2 4.5", (150e3, 108e6),
            Circuit(5e-6, 1.0), isolation=((150e3, 3e6, 0.0, 40.0), (3e6, 108e6, 40.0, 40.0)),
        ),
        _network(
            "cispr_150ohm", "cispr_16_1_2", "V-AMN de 150 Ω", "CISPR 16-1-2 4.6", (150e3, 30e6), Circuit(0.0, 150.0),
            tolerance_pct=None, tolerance_deg=None, resistive=150.0, tolerance_ohm=20.0, phase_limit_deg=20.0,
        ),
        _network(
            "mil_50uh", "mil_std_461", "LISN de 50 µH", "MIL-STD-461G 4.3.6, figuras 6 y 7", (10e3, 100e6),
            Circuit(50e-6, 0.0, 8e-6, 5.0, 50.0, 0.25e-6, 1000.0), tolerance_deg=None, division_nominal=True,
        ),
        _network(
            "mil_5uh", "mil_std_461", "LISN de 5 µH", "MIL-STD-461G A.4.3.6, figuras A-2 y A-3", (100e3, 100e6),
            Circuit(5e-6, 0.0, 1e-6, 0.0, 50.0, 0.1e-6, 1000.0), tolerance_deg=None, division_nominal=True,
        ),
        _network(
            "ecss", "ecss_e_st_20_07", "LISN x µH, y Ω y 50 Ω a la envolvente", "ECSS-E-ST-20-07C 5.2.4, figura 5-2",
            (10e3, 100e6), Circuit(2e-6, 0.1, 10e-6, 0.0, 50.0, None, None, receiver_port=False),
            tolerance_pct=None, tolerance_deg=None,
        ),
    )
}
# the values of «red_nominal» of the libraries of before 0.24 (CISPR 16-1-2)
LEGACY_NETWORKS = {"50Ω‖(50µH+5Ω)": "cispr_50uh_5ohm_ab", "50Ω‖50µH": "cispr_50uh", "50Ω‖5µH+1Ω": "cispr_5uh_1ohm"}
NETWORK_NAMES = {key: f"{network.standard_name}: {network.name}" for key, network in NETWORKS.items()}


def network_for(value: str | None, inductance_uh: float | None = None, resistance_ohm: float | None = None, capacitor_uf: float | None = None) -> Network | None:
    """The network of ``red_nominal`` (an id of ``NETWORKS`` or a name of before 0.24); an ECSS one with the x µH,
    y Ω and source capacitor of the test plan when given."""
    if not value:
        return None
    network = NETWORKS.get(str(value)) or NETWORKS.get(LEGACY_NETWORKS.get(str(value), ""))
    if network is None:
        return None
    if network.standard == "ecss_e_st_20_07":
        changes = {}
        if inductance_uh is not None:
            changes["inductance"] = float(inductance_uh) * 1e-6
        if resistance_ohm is not None:
            changes["resistance"] = float(resistance_ohm)
        if capacitor_uf is not None:
            changes["source_capacitor"] = float(capacitor_uf) * 1e-6
        if changes:
            network = network.with_circuit(**changes)
    return network


def insertion_loss(z) -> np.ndarray:
    """MIL-STD-461G A.5.5: the loss of a 50 Ω source loaded by the LISN, 20·lg[2·Z/(Z + 50)] (dB)."""
    z = np.asarray(z, dtype=complex)
    return 20 * np.log10(np.abs(2 * z / (z + 50.0)))


def pad_resistors(attenuation_db: float, z0: float = 50.0) -> tuple[float, float]:
    """The series and shunt resistors of a matched T attenuator of ``attenuation_db``."""
    k = 10 ** (attenuation_db / 20)
    return z0 * (k - 1) / (k + 1), 2 * z0 * k / (k**2 - 1)


__all__ = [
    "CISPR_TOLERANCE_DEG",
    "CISPR_TOLERANCE_PCT",
    "Circuit",
    "LEGACY_NETWORKS",
    "NETWORKS",
    "NETWORK_NAMES",
    "Network",
    "STANDARDS",
    "insertion_loss",
    "network_for",
    "pad_resistors",
]
