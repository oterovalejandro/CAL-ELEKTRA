"""The simulated bench of a LISN (0.24): one line of its network, solved by nodal analysis for each measurement.

Nodes of the line (with respect to ground, the reference ground or the enclosure):

- E: the EUT terminal; K: the source side of the line inductance; M: the mains (power input) terminal;
- Ri: the receiver side of the coupling capacitor; R: the receiver (RF) port, after the internal attenuator.

The network of the standard (``networks.Circuit``) with what a real LISN adds and its nominal network leaves out: a
filter of the mains side (an inductor from K to M and a capacitor from M to ground, which gives the isolation), a
decoupling capacitor at K when the nominal has K at ground, the internal attenuator of the receiver port and a small
spread of each unit and line. The ports of the VNA connect to nodes through 1 mΩ (two ports on the same node: the T
of the compensation of the voltage division factor); the other nodes are open or terminated.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from calelektra.lisn.networks import Circuit, pad_resistors

Z0 = 50.0
LINK = 1e-3  # Ω: a port of the VNA on its node
GROUND = "G"


@dataclass
class LisnBench:
    """One line of a simulated LISN."""

    circuit: Circuit
    attenuator_db: float = 0.0  # inside the LISN, before its receiver port
    spread: float = 1.0  # of the inductance and of the termination: each unit and line differ a little
    mains_inductance: float = 250e-6  # the filter of the mains side (a CISPR V-AMN: its nominal has K at ground)
    mains_capacitor: float = 4e-6
    decoupling: float = 100e-6  # F, from K to ground when the nominal has K at ground
    mains_esl: float = 10e-9  # H, of the mains capacitor: at high frequencies the mains terminal is not a short
    stray: float = 1.2e-12  # F, from the mains terminal to the EUT terminal: what limits the isolation

    def elements(self) -> list[tuple[str, str, object]]:
        """(node, node, impedance function of f)."""
        c = self.circuit
        elements: list[tuple[str, str, object]] = []
        elements.append(("E", "K", lambda w: c.resistance + 1j * w * c.inductance * self.spread + 1e-6))
        if c.source_capacitor:  # MIL-STD-461G, ECSS: the power input terminal is the source side of the inductance
            elements.append(("K", GROUND, lambda w: c.source_resistance + 1 / (1j * w * c.source_capacitor) + 1e-6))
            elements.append(("K", "M", lambda w: np.full(np.shape(w), 1e-4, dtype=complex)))
        else:  # CISPR: K decoupled to ground and a filter towards the mains terminal
            elements.append(("K", GROUND, lambda w: 1 / (1j * w * self.decoupling) + 1e-6))
            elements.append(("K", "M", lambda w: 1j * w * self.mains_inductance + 0.05))
            elements.append(("M", GROUND, lambda w: 1 / (1j * w * self.mains_capacitor) + 1j * w * self.mains_esl + 0.01))
        elements.append(("M", "E", lambda w: 1 / (1j * w * self.stray)))
        if not c.receiver_port:  # ECSS: the 50 Ω resistor to the enclosure
            elements.append(("E", GROUND, lambda w: np.full(np.shape(w), c.termination * self.spread, dtype=complex)))
            return elements
        if c.coupling_capacitor:
            elements.append(("E", "Ri", lambda w: 1 / (1j * w * c.coupling_capacitor) + 1e-6))
        else:
            elements.append(("E", "Ri", lambda w: np.full(np.shape(w), 1e-6, dtype=complex)))
        if c.bleed:
            elements.append(("Ri", GROUND, lambda w: np.full(np.shape(w), c.bleed, dtype=complex)))
        if self.attenuator_db > 0:
            series, shunt = pad_resistors(self.attenuator_db)
            elements.append(("Ri", "X", lambda w: np.full(np.shape(w), series, dtype=complex)))
            elements.append(("X", GROUND, lambda w: np.full(np.shape(w), shunt, dtype=complex)))
            elements.append(("X", "R", lambda w: np.full(np.shape(w), series, dtype=complex)))
        else:
            elements.append(("Ri", "R", lambda w: np.full(np.shape(w), 1e-6, dtype=complex)))
        return elements

    def sparameters(self, f, ports: list[str], loads: dict[str, complex] | None = None) -> np.ndarray:
        """S (Z0 = 50 Ω) of the VNA ports on the nodes ``ports`` with the ``loads`` (node → impedance to ground)."""
        f = np.asarray(f, dtype=float)
        w = 2 * np.pi * f
        elements = self.elements()
        port_nodes = [f"P{index}" for index in range(1, len(ports) + 1)]
        elements += [(port, node, lambda w: np.full(np.shape(w), LINK, dtype=complex)) for port, node in zip(port_nodes, ports)]
        for node, impedance in (loads or {}).items():
            elements.append((node, GROUND, lambda w, z=impedance: np.full(np.shape(w), z, dtype=complex)))
        nodes = sorted({n for a, b, _z in elements for n in (a, b) if n != GROUND})
        index = {node: i for i, node in enumerate(nodes)}
        y = np.zeros((len(f), len(nodes), len(nodes)), dtype=complex)
        for a, b, z in elements:
            admittance = 1 / z(w)
            for node in (a, b):
                if node != GROUND:
                    y[:, index[node], index[node]] += admittance
            if a != GROUND and b != GROUND:
                y[:, index[a], index[b]] -= admittance
                y[:, index[b], index[a]] -= admittance
        z_matrix = np.linalg.inv(y)
        chosen = [index[port] for port in port_nodes]
        z_ports = z_matrix[:, chosen][:, :, chosen]
        identity = np.eye(len(ports))
        return (z_ports - Z0 * identity) @ np.linalg.inv(z_ports + Z0 * identity)

    # the measurements of a line
    def measurement(self, kind: str, f, mains: str = "abierta", two_ports: bool = True) -> np.ndarray:
        """S of a measurement: impedancia, compensacion, division, aislamiento or referencia (``docs/25`` §4)."""
        loads: dict[str, complex] = {}
        if mains == "cortocircuito":
            loads["M"] = LINK
        receiver = self.circuit.receiver_port
        if kind == "impedancia":
            if two_ports and receiver:
                return self.sparameters(f, ["E", "R"], loads)
            if receiver:
                loads["R"] = Z0  # the receiver port on a 50 Ω load
            return self.sparameters(f, ["E"], loads)
        if kind == "compensacion":  # the T on the EUT terminal: port 2 reads its voltage
            return self.sparameters(f, ["E", "E"], {"R": Z0, **loads})
        if kind == "division":  # the T on the EUT terminal with its third arm on 50 Ω, port 2 on the receiver port
            return self.sparameters(f, ["E", "R"], {"E": Z0, **loads})
        if kind == "aislamiento":  # the source on the mains terminal, the EUT terminal on 50 Ω
            return self.sparameters(f, ["M", "R"], {"E": Z0})
        if kind == "referencia":  # the source (with its adapter) on a 50 Ω load: V1 of CISPR 16-1-2 4.8.2
            n = len(np.atleast_1d(f))
            s = np.zeros((n, 2, 2), dtype=complex)
            through = 10 ** (-0.02 / 20) * np.exp(-1j * 2 * np.pi * np.asarray(f, dtype=float) * 0.2e-9)
            s[:, 1, 0] = s[:, 0, 1] = through
            s[:, 0, 0] = s[:, 1, 1] = 0.005
            return s
        raise ValueError(f"Medida de LISN desconocida: {kind}")


def impedance_of(s11) -> np.ndarray:
    """Z = Z0·(1 + Γ)/(1 − Γ)."""
    s11 = np.asarray(s11, dtype=complex)
    with np.errstate(divide="ignore", invalid="ignore"):
        return Z0 * (1 + s11) / (1 - s11)


__all__ = ["LisnBench", "impedance_of"]
