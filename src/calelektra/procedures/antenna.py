"""The test of an antenna (``vna_antena``, 0.23): its measurements, what the operator is asked, the simulated bench,
the antenna factor of the method and its uncertainty budget (``calelektra.antennas``; ``docs/24``).

The VNA is calibrated at the connectors of the antennas (the planes PR1 and PR2, as any 2-port test) and each
measurement is one .s2p. The method of the test template (``antena``) gives the measurements and the equation:
TAM (three pairs), SAM (the STA and the AUC in the same place), two identical antennas, ECSM (V_D and V_L), TEM cell
(the output of the cell and the loop) or two coaxial loops.
"""

from __future__ import annotations

import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from calelektra.antennas import factor as af
from calelektra.antennas.budget import AntennaInfo, BudgetContext, BudgetResult, BudgetRow, Measurement, evaluate_budget
from calelektra.antennas.data import AFCAL_COVERAGE, AntennaDataError, AntennaFactorData, read_antenna_factor, write_afcal
from calelektra.antennas.defaults import ANTENNA_TYPES, METHOD_TYPES, PHASE_CENTRE_TYPES, typical_beamwidths, typical_phase_uncertainty
from calelektra.antennas.phase_centre import LpdaGeometry
from calelektra.antennas.settings import AUXILIARY_ROLE, EUT, TAM_NAMES, TRANSMIT_ROLE, AntennaSettings
from calelektra.catalog.library import Library
from calelektra.catalog.model import Equipment
from calelektra.core.bands import BandValues
from calelektra.core.units import format_frequency
from calelektra.procedures.antenna_spec import AntennaFactorSpec, evaluate_antenna_spec, resolve_spec, result_unit, spec_from_record

CIRCULAR_TYPES = ("espiral_logaritmica",)
LPDA_TYPES = ("log_periodica", "hibrida")
MAGNETIC_METHODS = ("celda_tem", "cuadros")


def _number(library: Library, equipment: Equipment | None, key: str) -> float | None:
    if equipment is None:
        return None
    value = library.field(equipment, key)
    try:
        return float(value) if value is not None and not isinstance(value, BandValues) else None
    except (TypeError, ValueError):
        return None


def _bands(library: Library, equipment: Equipment | None, key: str) -> BandValues | None:
    if equipment is None:
        return None
    value = library.field(equipment, key)
    if isinstance(value, BandValues):
        return value
    if isinstance(value, (int, float)):
        return BandValues.single(float(value))
    return None


def antenna_kind(library: Library, equipment: Equipment | None) -> str | None:
    value = library.field(equipment, "tipo") if equipment is not None else None
    return str(value) if value else None


def lpda_geometry(library: Library, equipment: Equipment | None) -> LpdaGeometry | None:
    """The dipoles of an LPDA (or a hybrid), or its radome; None without them."""
    if equipment is None:
        return None
    get = lambda key: _number(library, equipment, key)  # noqa: E731
    demarcation = (get("lpda_l_demarcacion_m"), get("lpda_d_demarcacion_m"))
    geometry = LpdaGeometry(
        get("lpda_l_min_m"),
        get("lpda_l_max_m"),
        get("lpda_d_min_m"),
        get("lpda_d_max_m"),
        get("lpda_d_referencia_m"),
        demarcation if None not in demarcation else None,  # type: ignore[arg-type]
    )
    if not geometry.complete:
        length = get("lpda_longitud_activa_m")
        band = library.frequency_range_of(equipment).range
        if length is None or band is None:
            return None
        geometry.radome = (band.start, band.stop, length, get("lpda_d_frontal_m") or 0.0)
    return geometry


def antenna_info(library: Library, name: str, equipment: Equipment | None) -> AntennaInfo:
    """What the budget and the factor need of an antenna: its type, beamwidths and phase centre (its own data or
    those of its model, and the typical ones of its type where they say nothing)."""
    kind = antenna_kind(library, equipment) or "biconica"
    typical_e, typical_h = typical_beamwidths(kind)

    def curve(key: str, typical):
        bands = _bands(library, equipment, key)
        if bands is None:
            return typical

        def values(f: np.ndarray) -> np.ndarray:
            own = bands.at(np.asarray(f, dtype=float))
            if typical is None:
                return np.where(np.isfinite(own), own, 360.0)
            return np.where(np.isfinite(own), own, typical(f))

        return values

    offset = None
    if kind in LPDA_TYPES:
        geometry = lpda_geometry(library, equipment)
        if geometry is not None:
            offset = geometry.offset
    elif kind in PHASE_CENTRE_TYPES:
        bands = _bands(library, equipment, "centro_fase_m")
        if bands is not None:
            offset = lambda f, b=bands: np.nan_to_num(b.at(np.asarray(f, dtype=float)))  # noqa: E731
    uncertainty = curve("incertidumbre_centro_fase_m", typical_phase_uncertainty(kind)) if kind in PHASE_CENTRE_TYPES else None
    circular = bool(library.field(equipment, "polarizacion_circular")) if equipment is not None else False
    return AntennaInfo(
        name,
        kind,
        curve("ancho_haz_e_deg", typical_e),
        curve("ancho_haz_h_deg", typical_h),
        circular or kind in CIRCULAR_TYPES,
        offset,
        uncertainty,
    )


def standard_data(library: Library, equipment: Equipment | None) -> AntennaFactorData | None:
    """The certificate of a standard antenna: its file of the antenna factor (``factor_antena``)."""
    path = library.field(equipment, "factor_antena") if equipment is not None else None
    if not path:
        return None
    return read_antenna_factor(library.root / str(path))


# ── the plan of the test ───────────────────────────────────────────────────────────────────────────────────────
@dataclass
class AntennaPlan:
    settings: AntennaSettings
    kind: str | None  # type of the AUC
    antennas: dict[str, Equipment] = field(default_factory=dict)  # role of the setup → antenna (antena_tx, antena_aux)
    standard: AntennaFactorData | None = None  # the certificate of the STA (SAM)
    capacitance_pf: float | None = None  # ECSM: C_a
    rod_height_m: float | None = None  # ECSM: h
    loops: dict[str, Any] = field(default_factory=dict)  # two loops: transmit_diameter, receive_diameter, distance, turns
    spec: AntennaFactorSpec | None = None  # the antenna factor declared by the manufacturer of the AUC (0.23.1)

    @property
    def method(self) -> str:
        return self.settings.method

    def equipment_of(self, role: str | None, eut: Equipment | None) -> Equipment | None:
        if role is None:
            return None
        return eut if role == EUT else self.antennas.get(role)


def prepare_antenna(
    library: Library,
    settings: AntennaSettings,
    setup,
    dut: Equipment | None,
    frequency_range,
    error: Callable[[str, str], None],
    warning: Callable[[str, str], None],
) -> AntennaPlan:
    """Resolve and check what the method needs: the antennas of the setup, the STA, the rod, the cell, the loops."""
    for problem in settings.problems():
        error(problem, "ensayo.antena")
    kind = antenna_kind(library, dut)
    plan = AntennaPlan(settings, kind)
    method = settings.method
    if dut is not None:
        if kind is None:
            error(f"«{dut.id}» no es una antena (sin tipo de antena)", "ensayo.antena")
        elif kind not in METHOD_TYPES[method]:
            admitted = ", ".join(ANTENNA_TYPES[k] for k in METHOD_TYPES[method])
            error(f"«{settings.method_name}» no calibra antenas «{ANTENNA_TYPES.get(kind, kind)}» (sí: {admitted})", "ensayo.antena")
    for role in (TRANSMIT_ROLE, AUXILIARY_ROLE):
        ids = setup.ids_for(role) if setup is not None else []
        unit = library.unit(ids[0]) if ids else None
        needed = role in _roles_needed(method)
        if unit is None:
            if needed:
                error(f"«{settings.method_name}» necesita la {settings.role_name(role)}: asígnela en el rol «{role}» del hardware setup", "ensayo.antena")
            continue
        if needed:
            plan.antennas[role] = unit
    if method == "identicas" and dut is not None and AUXILIARY_ROLE in plan.antennas:
        twin = plan.antennas[AUXILIARY_ROLE]
        if library.model_of(twin) is None or library.model_of(dut) is None or library.model_of(twin).id != library.model_of(dut).id:
            warning(f"La antena gemela «{twin.id}» no es del mismo modelo que «{dut.id}»: el método de dos antenas idénticas no vale (ARP958 3.2); use el de tres antenas", "ensayo.antena")
    if method == "sam" and AUXILIARY_ROLE in plan.antennas:
        sta = plan.antennas[AUXILIARY_ROLE]
        if library.field(sta, "factor_antena") is None:
            error(f"La antena patrón «{sta.id}» no tiene fichero de su factor de antena (campo «factor_antena»)", "ensayo.antena")
        else:
            try:
                plan.standard = standard_data(library, sta)
            except AntennaDataError as exc:
                error(f"El factor de antena de la antena patrón «{sta.id}»: {exc}", "ensayo.antena")
        if plan.standard is not None and frequency_range is not None and not plan.standard.covers(frequency_range.start, frequency_range.stop):
            warning(f"El factor de antena de «{sta.id}» no cubre {frequency_range}: fuera de su fichero no hay resultado", "ensayo.antena")
        if dut is not None and antenna_kind(library, sta) != kind:
            warning(f"La antena patrón «{sta.id}» no es del mismo tipo que la AUC: CISPR 16-1-6 pide una STA de dimensiones parecidas (8.3.3)", "ensayo.antena")
    if method == "ecsm":
        plan.rod_height_m = _number(library, dut, "longitud_varilla_m")
        radius = _number(library, dut, "radio_varilla_m")
        plan.capacitance_pf = settings.capacitance_pf
        if plan.capacitance_pf is None and plan.rod_height_m and radius:
            plan.capacitance_pf = float(af.rod_capacitance_pf(plan.rod_height_m, radius))
        if plan.capacitance_pf is None:
            error("El ECSM necesita la capacidad de la antena ficticia: en la plantilla o con la varilla del modelo (longitud y radio)", "ensayo.antena")
        if plan.rod_height_m is None and not settings.divider:
            error("El ECSM necesita la longitud de la varilla del modelo para su altura efectiva (o una antena ficticia con divisor)", "ensayo.antena")
    if method == "celda_tem" and settings.septum_m is None:
        error("La celda TEM necesita la distancia del septo a la pared (b) en la plantilla de ensayo", "ensayo.antena")
    if method == "cuadros":
        transmit = plan.antennas.get(TRANSMIT_ROLE)
        plan.loops = {
            "transmit_diameter": _number(library, transmit, "diametro_cuadro_m"),
            "receive_diameter": _number(library, dut, "diametro_cuadro_m"),
            "turns": _number(library, transmit, "espiras") or 1.0,
            "distance": settings.distance(kind),
            "formula": settings.loop_formula,
        }
        for key, label in (("transmit_diameter", "del cuadro emisor"), ("receive_diameter", "del cuadro a calibrar")):
            if plan.loops[key] is None and (key != "transmit_diameter" or transmit is not None) and (key != "receive_diameter" or dut is not None):
                error(f"Falta el diámetro {label} (campo «diametro_cuadro_m» de su modelo)", "ensayo.antena")
    if settings.standard == "arp958" and settings.radiated and abs(settings.distance(kind) - 1.0) > 1e-6:
        warning(f"ARP958 calibra a 1 m y la plantilla dice {settings.distance(kind):g} m", "ensayo.antena")
    if dut is not None:  # the specification of the manufacturer: the criteria of acceptance (0.23.1)
        try:
            plan.spec = resolve_spec(library, dut, settings.additional_tolerance_db, result_unit(method, settings.flux_units))
        except AntennaDataError as exc:
            error(f"La especificación del factor de antena de «{dut.id}»: {exc}", "ensayo.antena")
        if plan.spec is not None and frequency_range is not None and not plan.spec.data.covers(frequency_range.start, frequency_range.stop):
            span = plan.spec.span
            declared = f"de {format_frequency(span[0])} a {format_frequency(span[1])}" if span else "sin puntos"
            warning(f"La especificación del factor de antena de «{dut.id}» ({declared}) no cubre {frequency_range}: fuera de ella no se evalúa", "ensayo.antena")
    return plan


def _roles_needed(method: str) -> tuple[str, ...]:
    from calelektra.antennas.settings import ROLE_NEEDS

    return ROLE_NEEDS[method]


# ── what the operator is asked ─────────────────────────────────────────────────────────────────────────────────
def _decimal(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def prompt_text(plan: AntennaPlan, name: str, transmit: str | None, receive: str | None, eut: Equipment | None) -> tuple[str, str, list[str]]:
    """Title, text and details of the request of one measurement."""
    s = plan.settings
    eut_id = eut.id if eut is not None else "AUC"

    def who(role: str | None) -> str:
        if role == EUT:
            return f"la AUC «{eut_id}»"
        equipment = plan.antennas.get(role or "")
        label = s.role_name(role or "")
        return f"la {label} «{equipment.id}»" if equipment is not None else f"la {label}"

    distance = _decimal(s.distance(plan.kind))
    reference = "entre las aperturas" if plan.kind in ("bocina", "bocina_estandar") else "entre sus puntos de referencia"
    position = f"enfrentadas a {distance} m {reference}"
    if s.height_m:
        position += f", a {_decimal(s.height_m)} m de altura"
    position += f", polarización {'vertical' if s.polarization == 'V' else 'horizontal'}"
    details = [
        f"Distancia con «{s.meters['distancia'].description or 'medidor de distancia'}», altura con «{s.meters['altura'].description or 'medidor de altura'}», ejes y polarización con «{s.meters['angulo'].description or 'medidor de ángulo'}»",
    ]
    method = s.method
    if method == "tam":
        title = f"Par {name} (antenas {name.replace('→', ' → ')})"
        text = f"Coloque {who(transmit)} en PR1 (emisora) y {who(receive)} en PR2 (receptora), {position}; alinee sus ejes de puntería."
    elif method == "sam":
        if receive == EUT:
            title = "AUC en el sitio de la antena patrón"
            text = f"Sustituya la antena patrón por {who(receive)} en PR2, en el mismo sitio (centro a ±10 mm), sin mover la emisora ni cambiar la potencia."
        else:
            title = "Antena patrón (STA)"
            text = f"Coloque {who(transmit)} en PR1 y {who(receive)} en PR2, {position}; marque la posición de la STA para la AUC."
    elif method == "identicas":
        title = "Dos antenas idénticas"
        text = f"Coloque {who(transmit)} en PR1 y {who(receive)} en PR2, {position}; alinee sus ejes."
    elif method == "ecsm":
        c = f"{_decimal(round(plan.capacitance_pf, 2))} pF" if plan.capacitance_pf else "C_a"
        if receive is None:
            title = "V_D: conector en T"
            text = f"Conecte el conector en T en PR1 con la antena ficticia de {c} en la entrada de la varilla del monopolo «{eut_id}»; la salida A de la T en PR2 y la salida del monopolo en una carga de 50 Ω."
        else:
            title = "V_L: salida del monopolo"
            text = f"Sin tocar la fuente ni la antena ficticia, pase PR2 a la salida del monopolo «{eut_id}» y ponga la carga de 50 Ω en la salida A de la T."
        details = ["La misma longitud y tipo de cable entre la T y V_D que entre la salida del monopolo y V_L (5.1.2.3.2)"]
    elif method == "celda_tem":
        if receive is None:
            title = "Salida de la celda TEM"
            text = f"Entrada de la celda en PR1 y su salida en PR2; el cuadro «{eut_id}» en el centro de la celda, entre las placas, con su salida en 50 Ω."
        else:
            title = "Cuadro en la celda TEM"
            text = f"Pase PR2 a la salida del cuadro «{eut_id}» y termine la salida de la celda con 50 Ω, sin mover el cuadro."
        details = ["Por debajo de la primera resonancia de la celda; el cuadro apantallado (gírelo 180° para el rechazo del campo eléctrico)"]
    else:
        title = "Dos cuadros coaxiales"
        text = f"Coloque {who(transmit)} en PR1 y {who(receive)} en PR2, coaxiales, a {_decimal(s.distance(plan.kind))} m entre sus centros, sobre soportes dieléctricos."
    return title, text, details


# ── the simulated bench ────────────────────────────────────────────────────────────────────────────────────────
def _seed(text: str) -> float:
    return (zlib.crc32(text.encode()) % 1000) / 1000.0


def true_factor(library: Library, equipment: Equipment | None, f: np.ndarray) -> np.ndarray:
    """The antenna factor the simulated bench gives an antenna: the certificate of a standard antenna, or a model of
    its type with a small variation of its own (each unit is a little different)."""
    f = np.asarray(f, dtype=float)
    try:
        data = standard_data(library, equipment)
    except AntennaDataError:
        data = None
    if data is not None:
        values = data.factor(f)
        if np.all(np.isfinite(values)):
            return values
    kind = antenna_kind(library, equipment) or "biconica"
    mhz = f / 1e6
    if kind in ("biconica", "dipolo", "omnidireccional_svswr"):
        gain = 1.5 - 10 * np.log10(1 + (70 / mhz) ** 4)
    elif kind in LPDA_TYPES:
        gain = 6.5 - 10 * np.log10(1 + (180 / mhz) ** 6)
    elif kind in ("bocina", "bocina_estandar"):
        gain = 6.0 + 6.0 * np.log10(np.clip(mhz / 1000, 1e-3, None)) / np.log10(18)
    elif kind == "espiral_logaritmica":
        gain = np.full(len(f), 3.0)
    else:
        gain = np.zeros(len(f))
    seed = _seed(equipment.id if equipment is not None else "AUC")
    ripple = 0.25 * np.sin(2 * np.pi * (np.log10(mhz) * 3.1 + seed))
    return af.factor_from_gain(gain, f) + ripple


def _reflection(f: np.ndarray, seed: float, level: float = 0.3) -> np.ndarray:
    phase = 2 * np.pi * (f / 37e6 + seed)
    return level * (0.75 + 0.25 * np.cos(2 * np.pi * np.log10(f) + seed)) * np.exp(1j * phase)


def simulated_network(library: Library, plan: AntennaPlan, name: str, transmit: str | None, receive: str | None, eut: Equipment | None) -> Callable[[np.ndarray], np.ndarray]:
    """S of the measurement as the simulated bench sees it (between the planes)."""
    s = plan.settings
    method = s.method

    def network(f: np.ndarray) -> np.ndarray:
        f = np.asarray(f, dtype=float)
        out = np.zeros((len(f), 2, 2), dtype=complex)
        tx = plan.equipment_of(transmit, eut)
        rx = plan.equipment_of(receive, eut)
        if method in ("tam", "sam", "identicas"):
            info_tx = antenna_info(library, "tx", tx)
            info_rx = antenna_info(library, "rx", rx)
            distance = s.distance(plan.kind)
            d = distance + sum(info.phase_offset(f) if info.phase_offset is not None else 0.0 for info in (info_tx, info_rx))
            k = af.free_space_constant(f, d, near_field=True)
            sil = true_factor(library, tx, f) + true_factor(library, rx, f) + k + 0.05 * np.sin(f / 13e6 + _seed(name))
            s21 = 10 ** (-sil / 20) * np.exp(-1j * af.wavenumber(f) * d)
            out[:, 0, 0] = _reflection(f, _seed(tx.id if tx else "tx"))
            out[:, 1, 1] = _reflection(f, _seed(rx.id if rx else "rx"))
        elif method == "ecsm":
            direct = 0.66 * np.exp(-1j * f / 1e8)
            fac = 9.5 + 0.4 * np.sin(np.log10(f) * 2.3)  # an active monopole: about 9,5 dB(1/m)
            h_e = af.rod_effective_height(plan.rod_height_m or 1.0, f)
            l_h = 0.0 if s.divider else af.height_correction(h_e, s.housing_m)
            s21 = direct if receive is None else direct * 10 ** (-(fac + l_h) / 20)
            out[:, 0, 0] = 0.05 + 0j
            out[:, 1, 1] = 0.08 + 0j
        elif method == "celda_tem":
            cell = 0.95 * np.exp(-1j * f / 2e7)
            factor_h = -40.0 + 0.5 * np.sin(np.log10(f) * 1.7)  # an active loop: about −40 dB(S/m)
            s21 = cell if receive is None else cell * 10 ** (-(factor_h + 20 * np.log10(af.ETA0 * (s.septum_m or 0.5))) / 20)
            out[:, 0, 0] = 0.06 + 0j
            out[:, 1, 1] = 0.1 + 0j
        else:
            loops = plan.loops
            h_per_ampere = af.loop_field_per_ampere(f, loops.get("transmit_diameter") or 0.145, loops.get("receive_diameter") or 0.6, loops.get("distance") or 1.0, loops.get("turns") or 1.0, str(loops.get("formula") or "promediada"))
            s11 = -0.98 * np.exp(1j * 2 * np.pi * f / 4e8)  # a small loop: almost a short circuit
            factor_h = -40.0 + 0.5 * np.sin(np.log10(f) * 1.7)
            s21 = h_per_ampere * (1 - s11) / (af.Z0 * 10 ** (factor_h / 20))
            out[:, 0, 0] = s11
            out[:, 1, 1] = 0.1 + 0j
        out[:, 1, 0] = s21
        out[:, 0, 1] = s21
        return out

    return network


# ── the result: antenna factor and budget ──────────────────────────────────────────────────────────────────────
@dataclass
class AntennaResults:
    frequencies: np.ndarray
    settings: AntennaSettings
    factors: dict[str, np.ndarray]  # antenna name → F_a (dB(1/m), or dB(S/m) / dB(pT/µV) of a loop)
    labels: dict[str, str]  # antenna name → «AUC LE9701.001», «2 LPDA-01»…
    budget: BudgetResult
    gain: np.ndarray | None  # of the AUC (dBi), radiated methods
    vswr: np.ndarray | None  # of the AUC
    unit: str = "dB(1/m)"
    notes: list[str] = field(default_factory=list)
    spec: AntennaFactorSpec | None = None  # the specification of the manufacturer (0.23.1)

    @property
    def auc(self) -> np.ndarray:
        return self.factors["AUC"]

    @property
    def expanded_k2(self) -> np.ndarray:
        """U with k = 2: the Unc of a .afcal (whatever the k of the template)."""
        return self.budget.combined_db * AFCAL_COVERAGE

    def evaluation(self) -> list[dict]:
        """The factor of the AUC against the specification (empty without one)."""
        return evaluate_antenna_spec(self, self.spec) if self.spec is not None else []

    @property
    def expanded(self) -> np.ndarray:
        return self.budget.expanded_db

    def summary(self) -> dict[str, Any]:
        f = self.frequencies

        def extremes(values: np.ndarray) -> dict[str, float] | None:
            finite = np.isfinite(values)
            if not finite.any():
                return None
            low, high = int(np.nanargmin(values)), int(np.nanargmax(values))
            return {"min": round(float(values[low]), 3), "f_min": float(f[low]), "max": round(float(values[high]), 3), "f_max": float(f[high])}

        data: dict[str, Any] = {
            "norma": self.settings.standard,
            "metodo": self.settings.method,
            "unidad": self.unit,
            "factor": {name: extremes(values) for name, values in self.factors.items()},
            "U": extremes(self.expanded),
            "k": self.budget.coverage,
        }
        if self.gain is not None:
            data["ganancia_dbi"] = extremes(self.gain)
        if self.vswr is not None:
            data["vswr"] = extremes(self.vswr)
        if self.notes:
            data["notas"] = list(self.notes)
        if self.spec is not None:
            nominal = self.spec.nominal(f)
            with np.errstate(invalid="ignore"):
                data["desviacion_especificacion"] = extremes(self.auc - nominal)
        data["presupuesto"] = budget_summary(self.budget)
        return data


def budget_summary(budget: BudgetResult) -> list[dict[str, Any]]:
    """Each row: its kind, where it acts, its coefficient and its contribution (minimum, maximum) in dB."""
    rows = []
    for line in budget.lines:
        values = np.asarray(line.standard_db, dtype=float)
        finite = values[np.isfinite(values)]
        rows.append(
            {
                "id": line.row.id,
                "nombre": line.row.name,
                "tipo": line.row.kind,
                "coeficiente": round(line.coefficient, 4),
                "entrada": line.input_text,
                "derivacion": line.sensitivity_text,
                "u_min_db": round(float(finite.min()), 4) if finite.size else None,
                "u_max_db": round(float(finite.max()), 4) if finite.size else None,
            }
        )
    return rows


def evaluate_antenna(
    library: Library,
    plan: AntennaPlan,
    eut: Equipment | None,
    measurements: list[tuple[str, str | None, str | None]],
    f: np.ndarray,
    data: dict[str, np.ndarray],
    vna_uncertainty: dict[str, np.ndarray] | None = None,
    coverage: float = 2.0,
) -> AntennaResults:
    """The factor of the AUC (and of the others in the TAM) and its uncertainty from the measured S."""
    s = plan.settings
    method = s.method
    f = np.asarray(f, dtype=float)
    infos: dict[str, AntennaInfo] = {EUT: antenna_info(library, "AUC", eut)}
    for role, equipment in plan.antennas.items():
        infos[role] = antenna_info(library, TAM_NAMES.get(role, role) if method == "tam" else role, equipment)
    if method == "sam" and plan.standard is not None and AUXILIARY_ROLE in infos:
        sta = infos[AUXILIARY_ROLE]
        sta.name = "STA"
        sta.standard_factor = plan.standard.factor
        sta.standard_uncertainty = plan.standard.standard_uncertainty
    distance = s.distance(plan.kind)
    corrected = s.phase_centre == "corregir"
    notes: list[str] = []

    def phase_distance(transmit: str | None, receive: str | None) -> np.ndarray:
        d = np.full(len(f), distance, dtype=float)
        if not corrected:
            return d
        for role in (transmit, receive):
            info = infos.get(role or "")
            if info is not None and info.phase_offset is not None:
                d = d + info.phase_offset(f)
        return d

    budget_measurements: list[Measurement] = []
    sil: dict[str, np.ndarray] = {}
    for name, transmit, receive in measurements:
        if name not in data:
            continue
        sm = data[name]
        sil[name] = af.insertion_loss(sm[:, 1, 0])
        vna_u = vna_uncertainty.get(name) if vna_uncertainty else None
        budget_measurements.append(
            Measurement(
                name, f, sm[:, 0, 0], sm[:, 1, 0], sm[:, 1, 1], infos.get(transmit or ""), infos.get(receive or ""), distance,
                phase_distance(transmit, receive) if s.radiated else None, vna_u, placement=(method == "sam"),
            )
        )
    near = s.near_field_applied()
    factors: dict[str, np.ndarray] = {}
    labels: dict[str, str] = {}
    unit = "dB(1/m)"
    eut_label = eut.id if eut is not None else "AUC"
    if method == "tam":
        pairs = []
        for name, transmit, receive in measurements:
            k = af.free_space_constant(f, phase_distance(transmit, receive), near)
            pairs.append(af.PairSil(TAM_NAMES[transmit], TAM_NAMES[receive], sil[name], k))
        solved = af.three_antenna(pairs)
        factors["AUC"] = solved["1"]
        labels["AUC"] = f"1 — AUC «{eut_label}»"
        for role, number in ((TRANSMIT_ROLE, "2"), (AUXILIARY_ROLE, "3")):
            factors[number] = solved[number]
            equipment = plan.antennas.get(role)
            labels[number] = f"{number} — «{equipment.id}»" if equipment is not None else number
    elif method == "sam":
        sta_factor = plan.standard.factor(f) if plan.standard is not None else np.full(len(f), np.nan)
        value = af.standard_antenna(sta_factor, sil["AUC"], sil["STA"])
        if corrected:  # the phase centres of the AUC and of the STA are not in the same place
            k_auc = af.free_space_constant(f, phase_distance(TRANSMIT_ROLE, EUT), near)
            k_sta = af.free_space_constant(f, phase_distance(TRANSMIT_ROLE, AUXILIARY_ROLE), near)
            if np.any(np.abs(k_auc - k_sta) > 1e-9):
                notes.append("Corregida la diferencia entre los centros de fase de la AUC y de la STA")
            value = value - (k_auc - k_sta)
        factors["AUC"] = value
        labels["AUC"] = f"AUC «{eut_label}»"
    elif method == "identicas":
        name, transmit, receive = measurements[0]
        k = af.free_space_constant(f, phase_distance(transmit, receive), near)
        factors["AUC"] = af.identical_antennas(sil[name], k)
        labels["AUC"] = f"AUC «{eut_label}» (y su gemela)"
    elif method == "ecsm":
        h = plan.rod_height_m or 1.0
        l_h = np.zeros(len(f)) if s.divider else af.height_correction(af.rod_effective_height(h, f), s.housing_m)
        factors["AUC"] = af.ecsm_factor(data["Directa"][:, 1, 0], data["Antena"][:, 1, 0], l_h)
        labels["AUC"] = f"AUC «{eut_label}»"
        if s.housing_m:
            notes.append(f"Altura efectiva con la mitad de la unidad de adaptación ({_decimal(s.housing_m)} m, ec. 6)")
    elif method == "celda_tem":
        factors["AUC"] = af.tem_cell_factor(data["Celda"][:, 1, 0], data["Cuadro"][:, 1, 0], s.septum_m or 0.5)
        labels["AUC"] = f"AUC «{eut_label}»"
        unit = "dB(S/m)"
    else:
        loops = plan.loops
        h_per_ampere = af.loop_field_per_ampere(
            f, loops["transmit_diameter"], loops["receive_diameter"], loops["distance"], loops.get("turns") or 1.0, str(loops.get("formula"))
        )
        factors["AUC"] = af.loop_pair_factor(data["Cuadros"][:, 0, 0], data["Cuadros"][:, 1, 0], h_per_ampere)
        labels["AUC"] = f"AUC «{eut_label}»"
        unit = "dB(S/m)"
    if method in MAGNETIC_METHODS and s.flux_units:
        factors = {name: af.magnetic_to_flux_factor(values) for name, values in factors.items()}
        unit = "dB(pT/µV)"
    if s.standard == "arp958" and s.lpda_correction and method in ("tam", "identicas"):
        correction = af.arp958_lpda_correction(f)
        roles = {"AUC": EUT, "2": TRANSMIT_ROLE, "3": AUXILIARY_ROLE}
        for name in list(factors):
            if infos.get(roles.get(name, EUT), infos[EUT]).kind in LPDA_TYPES + CIRCULAR_TYPES:
                factors[name] = factors[name] + correction
                if name == "AUC":
                    notes.append("Corrección residual del centro de fase de ARP958 D.1 (+0,85 − 0,6·f_MHz/800 dB, de 200 MHz a 1 GHz)")
    if s.circular_to_linear and infos[EUT].circular:
        factors = {name: values + af.CIRCULAR_TO_LINEAR_DB for name, values in factors.items()}
        notes.append("Factor para campos de polarización lineal: +3,01 dB (polarización circular)")
    pairs = budget_measurements
    if method in ("ecsm", "celda_tem"):
        pairs = budget_measurements[-1:]
    ctx = BudgetContext(
        method, f, budget_measurements, pairs, s.meters, s.polarization, s.near_field, s.phase_centre, infos[EUT],
        capacitance_pf=np.full(len(f), plan.capacitance_pf) if plan.capacitance_pf else None,
        septum_m=s.septum_m, loops=dict(plan.loops),
    )
    budget = evaluate_budget(s.budget_rows(plan.kind), ctx, coverage)
    gain = af.gain_from_factor(factors["AUC"], f) if s.radiated else None
    vswr = None
    auc = next((m for m in budget_measurements if m.rx is infos[EUT]), None)
    if auc is not None:
        rho = np.abs(auc.s22)
        vswr = (1 + rho) / (1 - np.clip(rho, None, 0.999999))
    return AntennaResults(f, s, factors, labels, budget, gain, vswr, unit, notes, plan.spec)


# ── files ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _csv(value: float, digits: int = 3) -> str:
    return "" if not np.isfinite(value) else f"{value:.{digits}f}"


def write_factor_csv(path: Path, results: AntennaResults) -> Path:
    """f, the factor of each antenna, U (k) of the AUC, its gain and VSWR."""
    f = results.frequencies
    names = list(results.factors)
    header = ["frecuencia_hz"] + [f"factor_{name}_{results.unit}" for name in names] + [f"U_db_k{results.budget.coverage:g}"]
    if results.gain is not None:
        header.append("ganancia_dbi")
    if results.vswr is not None:
        header.append("vswr")
    lines = [";".join(header)]
    for i, fi in enumerate(f):
        row = [f"{fi:.6g}"] + [_csv(results.factors[name][i]) for name in names] + [_csv(results.expanded[i])]
        if results.gain is not None:
            row.append(_csv(results.gain[i]))
        if results.vswr is not None:
            row.append(_csv(results.vswr[i]))
        lines.append(";".join(row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


RESULT_AFCAL = "_factor_antena.afcal"  # <stem>_factor_antena.afcal, in the folder of the test


def result_afcal_name(files) -> str | None:
    """The .afcal of the result of a test among its files: not the copies of its specification («especificaciones/…»,
    which may be an «especificacion_factor_antena.afcal» of an EUT) nor of the standard antenna («patron/…»)."""
    return next((name for name in files if "/" not in name and name.endswith(RESULT_AFCAL)), None)


def write_factor_afcal(path: Path, results: AntennaResults) -> Path:
    """The factor of the AUC as a .afcal: Freq(Hz), AF(dB) and Unc(dB) = U with k = 2 (``antennas/data.py``)."""
    return write_afcal(path, results.frequencies, results.auc, results.expanded_k2)


def write_budget_csv(path: Path, results: AntennaResults) -> Path:
    """The contribution u_i (dB) of each row at each frequency, u_c and U."""
    budget = results.budget
    header = ["frecuencia_hz"] + [line.row.id for line in budget.lines] + ["u_c_db", f"U_db_k{budget.coverage:g}"]
    lines = [";".join(header)]
    for i, fi in enumerate(results.frequencies):
        row = [f"{fi:.6g}"] + [_csv(float(line.standard_db[i]), 4) for line in budget.lines] + [_csv(float(budget.combined_db[i]), 4), _csv(float(budget.expanded_db[i]), 4)]
        lines.append(";".join(row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


FILE_SUFFIXES = {"2→1": "par_2-1", "3→1": "par_3-1", "3→2": "par_3-2", "Gemela→AUC": "gemela-auc"}


def antenna_file_suffix(name: str) -> str:
    """The suffix of the .s2p of a measurement: «par_2-1», «sta», «auc», «directa»…"""
    return FILE_SUFFIXES.get(name, name.lower().replace(" ", "_"))


def antenna_record(plan: AntennaPlan, results: AntennaResults, eut: Equipment | None) -> dict[str, Any]:
    """What the test record keeps: the settings used, the antennas of the method and the results."""
    s = plan.settings
    data: dict[str, Any] = {
        "ajustes": s.to_yaml_dict(),
        "tipo_auc": plan.kind,
        "distancia_m": s.distance(plan.kind) if s.method not in ("ecsm", "celda_tem") else None,
        "antenas": {role: equipment.id for role, equipment in plan.antennas.items()},
        "etiquetas": dict(results.labels),
        "presupuesto_usado": [row.to_yaml_dict() for row in s.budget_rows(plan.kind)],
        "medidores_u": {key: meter.standard for key, meter in s.meters.items()},
    }
    if plan.standard is not None:
        data["patron"] = {"comentarios": list(plan.standard.comments)}
    if plan.spec is not None:  # the engine adds the copy kept with the test
        data["especificacion"] = plan.spec.to_record()
    if plan.capacitance_pf is not None:
        data["capacidad_pf"] = round(plan.capacitance_pf, 3)
    if plan.rod_height_m is not None:
        data["longitud_varilla_m"] = plan.rod_height_m
    if plan.loops:
        data["cuadros"] = {key: value for key, value in plan.loops.items() if value is not None}
    data["resultados"] = results.summary()
    return {key: value for key, value in data.items() if value is not None}


def antenna_results_from_record(library: Library, record) -> AntennaResults:
    """The results of a test of an antenna again, from its files: the measurements (.s2p), the uncertainty of their
    traces (``…_incertidumbre.csv``), the settings and the budget it used and the copy of the certificate of the STA."""
    from calelektra.core.touchstone import read_touchstone
    from calelektra.procedures.results import read_uncertainty_csv

    entry = record.antenna
    folder = record.folder
    if not entry or folder is None:
        raise ValueError("El ensayo no es de una antena o no tiene carpeta")
    settings = AntennaSettings.model_validate(entry["ajustes"])
    if entry.get("presupuesto_usado"):
        settings.budget = [BudgetRow.model_validate(row) for row in entry["presupuesto_usado"]]
    eut = library.unit(record.dut_id) if record.dut_id else None
    antennas = {role: library.unit(unit_id) for role, unit_id in (entry.get("antenas") or {}).items()}
    plan = AntennaPlan(settings, entry.get("tipo_auc"), {role: unit for role, unit in antennas.items() if unit is not None})
    standard = (entry.get("patron") or {}).get("fichero")
    if standard:
        plan.standard = read_antenna_factor(folder / standard)
    spec = entry.get("especificacion") or {}
    if spec.get("fichero") and (folder / spec["fichero"]).is_file():  # the copy kept with the test (0.23.1)
        plan.spec = spec_from_record(folder / spec["fichero"], spec)
    plan.capacitance_pf = entry.get("capacidad_pf")
    plan.rod_height_m = entry.get("longitud_varilla_m")
    plan.loops = dict(entry.get("cuadros") or {})
    data: dict[str, np.ndarray] = {}
    f = None
    for measurement in record.measurements:
        touchstone = read_touchstone(folder / measurement["fichero"])
        data[measurement["nombre"]] = touchstone.s
        f = touchstone.frequencies
    if f is None:
        raise ValueError("El ensayo no tiene medidas")
    template = record.launched_template()
    k = template.uncertainty.coverage_factor if template is not None else 2.0
    vna: dict[str, np.ndarray] = {}
    for item in (record.uncertainty or {}).get("medidas", []):
        if item.get("fichero"):
            traces = read_uncertainty_csv(folder / item["fichero"])
            if "S21" in traces:
                vna[item["medida"]] = traces["S21"][0] / k
    return evaluate_antenna(library, plan, eut, settings.measurements(), f, data, vna, k)


def refresh_antenna_results(library: Library, record) -> str:
    """Evaluate the antenna factor and its budget again (new uncertainty of the VNA with the ambient conditions) and
    rewrite its CSV files."""
    results = antenna_results_from_record(library, record)
    folder = record.folder
    for name in record.files:
        if name.endswith("_factor_antena.csv"):
            write_factor_csv(folder / name, results)
        elif name == result_afcal_name(record.files):  # not the copy of the specification of an EUT (0.23.2)
            write_factor_afcal(folder / name, results)
        elif name.endswith("_presupuesto.csv"):
            write_budget_csv(folder / name, results)
    summary = results.summary()
    record.antenna["resultados"] = summary
    if isinstance(record.results, dict) and "antena" in record.results:
        record.results["antena"] = summary
    if results.spec is not None:  # the margins do not change with the uncertainty, the record keeps them anyway
        from calelektra.procedures.coupler import coupler_verdict

        entries = results.evaluation()
        record.spec_results = entries
        record.verdict = coupler_verdict(entries) if entries else "SIN_ESPECIFICACIONES"
    u = summary.get("U") or {}
    return f"U (k = {results.budget.coverage:g}) del factor de antena hasta {u.get('max', float('nan')):.2f} dB" if u else "factor de antena recalculado"


def frequency_text(f: float) -> str:
    return format_frequency(f)


def vna_standard_uncertainty(uncertainty: dict[str, Any] | None, coverage: float) -> dict[str, np.ndarray]:
    """u of 20·lg|S21| of each measurement from the uncertainty of its traces (expanded with the k of the template)."""
    out: dict[str, np.ndarray] = {}
    for name, traces in (uncertainty or {}).items():
        trace = traces.get("S21") if isinstance(traces, dict) else None
        if trace is not None:
            out[name] = np.asarray(trace.magnitude_db, dtype=float) / coverage
    return out


__all__ = [
    "AntennaPlan",
    "antenna_results_from_record",
    "refresh_antenna_results",
    "antenna_file_suffix",
    "antenna_record",
    "AntennaResults",
    "antenna_info",
    "evaluate_antenna",
    "prepare_antenna",
    "prompt_text",
    "simulated_network",
    "true_factor",
    "vna_standard_uncertainty",
    "write_budget_csv",
    "result_afcal_name",
    "write_factor_afcal",
    "write_factor_csv",
]
