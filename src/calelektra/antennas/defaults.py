"""Budgets and meters by default (examples to be adjusted by the laboratory) and typical data of each type of antenna.

The values of the «valor» rows are typical magnitudes of the published examples (CISPR 16-1-6 7.2.3, 9 and Annex E;
NPL GPG 73), not those of a laboratory: each test template keeps its own budget, which the laboratory edits.
"""

from __future__ import annotations

import math

import numpy as np

from calelektra.antennas.budget import BudgetRow, Curve, constant_curve
from calelektra.antennas.instruments import Meter, MeterComponent

ANTENNA_TYPES: dict[str, str] = {
    "biconica": "Bicónica",
    "log_periodica": "Log-periódica (LPDA)",
    "hibrida": "Híbrida (bicónica + LPDA)",
    "bocina": "Bocina de doble cresta (DRH)",
    "bocina_estandar": "Bocina de ganancia estándar",
    "dipolo": "Dipolo",
    "espiral_logaritmica": "Espiral logarítmica cónica",
    "monopolo": "Monopolo (varilla)",
    "cuadro": "Cuadro (lazo magnético)",
    "omnidireccional_svswr": "Omnidireccional (S_VSWR)",
}
GROUP_NAMES: dict[str, str] = {  # the antennas go in groups by type (0.23.2): the name of each group
    "biconica": "Antenas bicónicas",
    "log_periodica": "Antenas log-periódicas (LPDA)",
    "hibrida": "Antenas híbridas (bicónica + LPDA)",
    "bocina": "Antenas de bocina de doble cresta (DRH)",
    "bocina_estandar": "Bocinas de ganancia estándar",
    "dipolo": "Dipolos",
    "espiral_logaritmica": "Espirales logarítmicas cónicas",
    "monopolo": "Monopolos (varilla)",
    "cuadro": "Cuadros (lazos magnéticos)",
    "omnidireccional_svswr": "Antenas omnidireccionales (S_VSWR)",
}


def group_id_for(kind: str) -> str:
    """The id of the group of the antennas of a type: «antenas_log_periodica»."""
    return f"antenas_{kind}"


METHODS: dict[str, str] = {
    "tam": "Tres antenas (TAM)",
    "sam": "Antena patrón (SAM)",
    "identicas": "Dos antenas idénticas",
    "ecsm": "Sustitución por capacidad equivalente (ECSM)",
    "celda_tem": "Celda TEM",
    "cuadros": "Dos cuadros coaxiales",
}
STANDARDS: dict[str, str] = {"cispr_16_1_6": "CISPR 16-1-6 (EN 55016-1-6)", "arp958": "SAE ARP958"}
STANDARD_METHODS: dict[str, tuple[str, ...]] = {
    "cispr_16_1_6": ("tam", "sam", "ecsm", "celda_tem"),
    "arp958": ("identicas", "tam", "ecsm", "cuadros"),
}
METHOD_TYPES: dict[str, tuple[str, ...]] = {  # the types of antenna each method calibrates
    "tam": ("biconica", "log_periodica", "hibrida", "bocina", "bocina_estandar", "dipolo", "espiral_logaritmica", "omnidireccional_svswr"),
    "sam": ("biconica", "log_periodica", "hibrida", "bocina", "bocina_estandar", "dipolo", "espiral_logaritmica", "omnidireccional_svswr"),
    "identicas": ("biconica", "log_periodica", "hibrida", "bocina", "bocina_estandar", "dipolo", "espiral_logaritmica"),
    "ecsm": ("monopolo",),
    "celda_tem": ("cuadro",),
    "cuadros": ("cuadro",),
}
RADIATED_METHODS = ("tam", "sam", "identicas")
PHASE_CENTRE_TYPES = ("log_periodica", "hibrida", "bocina", "bocina_estandar")


# ── typical beamwidths (full, at −3 dB) and phase centres, when the model does not declare them ────────────────
def _horn_beamwidth(f: np.ndarray) -> np.ndarray:
    """A double-ridged horn of 1 GHz to 18 GHz: about 60° at 1 GHz, narrowing with the frequency."""
    return np.clip(60 * (np.asarray(f, dtype=float) / 1e9) ** -0.45, 12, 80)


def _hybrid(low: float, high: float) -> Curve:
    """Below 200 MHz the biconical part, above the LPDA part (360°: omnidirectional)."""

    def curve(f: np.ndarray) -> np.ndarray:
        return np.where(np.asarray(f, dtype=float) < 200e6, low, high)

    return curve


def typical_beamwidths(kind: str) -> tuple[Curve | None, Curve | None]:
    """(E plane, H plane) of a type of antenna; None: omnidirectional in that plane."""
    if kind in ("biconica", "dipolo", "omnidireccional_svswr", "monopolo"):
        return constant_curve(80.0), None
    if kind == "log_periodica":
        return constant_curve(65.0), constant_curve(110.0)
    if kind == "hibrida":
        return _hybrid(80.0, 65.0), _hybrid(360.0, 110.0)
    if kind == "bocina":
        return _horn_beamwidth, _horn_beamwidth
    if kind == "bocina_estandar":
        return constant_curve(25.0), constant_curve(25.0)
    if kind == "espiral_logaritmica":
        return constant_curve(70.0), constant_curve(70.0)
    if kind == "cuadro":
        return constant_curve(90.0), constant_curve(90.0)  # cos θ
    return constant_curve(80.0), None


def lpda_phase_uncertainty(f: np.ndarray) -> np.ndarray:
    """Semi-range of the interpolated phase centre of an LPDA: 50 mm around 200 MHz to 15 mm around 1 GHz
    (CISPR 16-1-6 7.5.2.2, NOTE 1), linear in 1/f."""
    f = np.asarray(f, dtype=float)
    x = (1 / f - 1 / 1e9) / (1 / 200e6 - 1 / 1e9)
    return np.clip(0.015 + (0.05 - 0.015) * x, 0.015, 0.05)


def typical_phase_uncertainty(kind: str) -> Curve | None:
    if kind in ("log_periodica", "hibrida"):
        return lpda_phase_uncertainty
    if kind in ("bocina", "bocina_estandar"):
        return constant_curve(0.05)  # the example of CISPR 16-1-6 E.2: 0,1 m ± 0,05 m
    return None


# ── meters ─────────────────────────────────────────────────────────────────────────────────────────────────────
def default_meters() -> dict[str, Meter]:
    return {
        "distancia": Meter(
            descripcion="Medidor láser de distancia",
            componentes=[
                MeterComponent(nombre="Calibración del medidor", valor=0.0015, tipo="expandida", k=2),
                MeterComponent(nombre="Resolución", valor=0.001, tipo="resolucion"),
                MeterComponent(nombre="Colocación en los puntos de referencia", valor=0.005, tipo="rectangular"),
                MeterComponent(nombre="Repetibilidad de la lectura", valor=0.002, tipo="normal"),
            ],
        ),
        "altura": Meter(
            descripcion="Medidor de altura (láser o cinta)",
            componentes=[
                MeterComponent(nombre="Calibración del medidor", valor=0.001, tipo="expandida", k=2),
                MeterComponent(nombre="Resolución", valor=0.001, tipo="resolucion"),
                MeterComponent(nombre="Referencia del suelo y del eje de la antena", valor=0.005, tipo="rectangular"),
            ],
        ),
        "angulo": Meter(
            descripcion="Inclinómetro digital y láser de alineación",
            componentes=[
                MeterComponent(nombre="Calibración del medidor", valor=0.1, tipo="expandida", k=2),
                MeterComponent(nombre="Resolución", valor=0.1, tipo="resolucion"),
                MeterComponent(nombre="Alineación de los ejes de puntería", valor=1.0, tipo="rectangular"),
            ],
        ),
    }


# ── budgets ────────────────────────────────────────────────────────────────────────────────────────────────────
def _row(id: str, name: str, kind: str = "valor", acts_on: str = "fa", value: float | None = None, distribution: str = "rectangular", k: float = 1.0, **parameters) -> BudgetRow:
    return BudgetRow(id=id, nombre=name, tipo=kind, actua_en=acts_on, valor=value, distribucion=distribution, k=k, parametros=parameters)


def _radiated_common(method: str) -> list[BudgetRow]:
    sam = method == "sam"
    rows = [
        _row("vna", "Instrumentación: VNA (|S21|)", "vna", "sil", value=0.1, distribution="normal", k=2),
        _row("desadaptacion", "Desadaptación (antenas y adaptación efectiva del VNA)", "desadaptacion", "sil", perdida_retorno_fuente_db=35.0, perdida_retorno_carga_db=35.0),
        _row("conector", "Repetibilidad de los conectores", acts_on="sil", value=0.05, distribution="normal", k=1),
        _row("cables", "Flexión y movimiento de los cables", acts_on="sil", value=0.05),
        _row("distancia", "Distancia de separación", "distancia", "k"),
        _row("altura", "Altura (desalineación vertical)", "altura", "k"),
        _row("apuntamiento_azimut", "Apuntamiento en azimut", "apuntamiento", "k", plano="horizontal"),
        _row("apuntamiento_elevacion", "Apuntamiento en elevación", "apuntamiento", "k", plano="vertical"),
        _row("polarizacion", "Alineación de la polarización", "polarizacion", "k"),
        _row("centro_fase", "Centro de fase", "centro_fase", "k"),
    ]
    if not sam:  # in the SAM the STA and the AUC are at the same place: the near field cancels (their coupling stays)
        rows.append(_row("campo_cercano", "Campo cercano", "campo_cercano", "k", fraccion_residual=0.2))
    if sam:
        rows += [
            _row("emplazamiento", "Diferencia de reflexiones del emplazamiento y los soportes (STA / AUC)", value=0.1),
            _row("diseno", "Diferencia de diseño entre la STA y la AUC", value=0.2),
            _row("acoplamiento", "Diferencia de acoplamiento y campo cercano entre la STA y la AUC", value=0.1),
        ]
    else:
        rows += [
            _row("emplazamiento", "Imperfección del emplazamiento y reflexiones de los soportes", acts_on="sil", value=0.3),
            _row("acoplamiento", "Acoplamiento mutuo entre las antenas", acts_on="k", value=0.1),
        ]
    rows += [
        _row("polarizacion_cruzada", "Polarización cruzada de las antenas", value=0.05),
        _row("repetibilidad", "Repetibilidad del montaje (tipo A)", value=0.1, distribution="normal", k=1),
    ]
    if sam:
        rows.insert(0, _row("factor_patron", "Factor de antena de la antena patrón (STA)", "factor_patron", "fa", value=0.3, distribution="normal", k=1))
    if method == "identicas":
        rows.insert(-1, _row("identidad", "Diferencia entre las dos antenas «idénticas»", value=0.2))
    return rows


def default_budget(method: str, standard: str = "cispr_16_1_6", kind: str | None = None) -> list[BudgetRow]:
    """The budget by default of a method (and type of antenna): the rows the laboratory adjusts."""
    if method in RADIATED_METHODS:
        rows = _radiated_common(method)
        if kind not in PHASE_CENTRE_TYPES:
            rows = [row for row in rows if row.id != "centro_fase"]
        if standard == "arp958" and kind in ("log_periodica", "hibrida", "espiral_logaritmica"):
            rows.insert(-1, _row("correccion_lpda", "Corrección del centro de fase de ARP958 D.1 (residual)", value=0.2))
        return rows
    if method == "ecsm":
        return [
            _row("vna", "Instrumentación: VNA (|S21| de V_D y V_L)", "vna", "sil", value=0.07, distribution="normal", k=2),
            _row("desadaptacion", "Desadaptación en V_D y V_L", "desadaptacion", "sil", perdida_retorno_fuente_db=35.0, perdida_retorno_carga_db=35.0),
            _row("capacidad", "Capacidad de la antena ficticia C_a", "capacidad", "fa", error_pf=0.6),
            _row("altura_efectiva", "Altura efectiva h_e", "altura_efectiva", "fa", error_pct=4.0),
            _row("amplificador", "Estabilidad de la ganancia del amplificador", value=0.05, distribution="normal", k=1),
            _row("repetibilidad", "Repetibilidad de ΔV (tipo A)", value=0.02, distribution="normal", k=1),
        ]
    if method == "celda_tem":
        return [
            _row("vna", "Instrumentación: VNA (|S21| de la celda y del cuadro)", "vna", "sil", value=0.1, distribution="normal", k=2),
            _row("desadaptacion", "Desadaptación", "desadaptacion", "sil", perdida_retorno_fuente_db=35.0, perdida_retorno_carga_db=35.0),
            _row("septo", "Altura del septo b", "septo", "fa", error_m=0.002),
            _row("impedancia", "Impedancia de la celda en la posición del cuadro (2 %)", value=round(10 * math.log10(1.02), 3)),
            _row("uniformidad", "Uniformidad del campo en el área del cuadro", value=0.2),
            _row("campo_e", "Rechazo del campo eléctrico (giro de 180°)", value=0.1),
            _row("posicion", "Posición del cuadro en la celda", value=0.1),
            _row("repetibilidad", "Repetibilidad (tipo A)", value=0.05, distribution="normal", k=1),
        ]
    if method == "cuadros":
        return [
            _row("vna", "Instrumentación: VNA (|S21|)", "vna", "sil", value=0.1, distribution="normal", k=2),
            _row("corriente", "Corriente del cuadro emisor (S11)", "corriente", "sil", incertidumbre_s11=0.01),
            _row("distancia", "Distancia entre los cuadros", "distancia_cuadros", "k"),
            _row("diametro", "Diámetro de los cuadros", "diametro_cuadros", "k", error_m=0.001),
            _row("apuntamiento_azimut", "Coaxialidad de los cuadros (azimut)", "apuntamiento", "k", plano="horizontal"),
            _row("apuntamiento_elevacion", "Coaxialidad de los cuadros (elevación)", "apuntamiento", "k", plano="vertical"),
            _row("modelo", "Modelo del campo (ecuación 12) y corriente uniforme", value=0.1),
            _row("repetibilidad", "Repetibilidad (tipo A)", value=0.05, distribution="normal", k=1),
        ]
    raise ValueError(f"Método de calibración de antenas desconocido: {method}")
