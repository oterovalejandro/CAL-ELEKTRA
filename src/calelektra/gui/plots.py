"""Charts of S-parameters (pyqtgraph) and the dialogs that use them.

Units of the charts: VSWR (reflections) with the magnitude in dB of the
transmissions, magnitude (dB) or phase (°); the chart of the 1-port impedance
measurement shows the impedance instead (Ω, dBΩ, phase). A directional coupler
is shown in two charts (``CouplerPlots``): the reflection of each port and the
transmission of each measured pair, with its nominal values; ``ResultPlots``
shows one chart or the other after the algorithm of the test.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.library import Library
from calelektra.catalog.model import Equipment
from calelektra.core.frequency import FrequencyRange
from calelektra.core.networks import (
    SMOOTHING_PCT,
    gamma_to_impedance,
    group_delay,
    smoothed,
    step_delay,
)
from calelektra.core.touchstone import TouchstoneError, read_touchstone
from calelektra.core.units import UnitError, parse_frequency
from calelektra.gui import style
from calelektra.gui.frequency_input import install_frequency_completion
from calelektra.instruments.base import InstrumentError
from calelektra.instruments.dummy_vna import DummyVna
from calelektra.instruments.factory import open_vna
from calelektra.instruments.simulation import touchstone_model
from calelektra.procedures.coupler import (
    CouplerSpecification,
    coupler_traces,
    current_pair_name,
    pair_ports,
    return_loss_sources,
    transmission_symbol,
)
from calelektra.procedures.model import COUPLER_PORTS
from calelektra.procedures.processing import smooth
from calelektra.procedures.specs import SpecCurve
from calelektra.uncertainty.impedance import Z0, impedance_uncertainty
from calelektra.uncertainty.traces import TraceUncertainty

TRACE_COLORS = {"S11": "#2b7bb9", "S21": "#c0392b", "S12": "#d98a00", "S22": "#2e8b57"}
DATASET_COLORS = ["#2b7bb9", "#c0392b", "#2e8b57", "#d98a00", "#7b5ea7", "#4f8a8b", "#8d6e63"]
# several 2-port data sets (e.g. the port pairs of a coupler): one colour per data set, one line style per parameter
TRACE_STYLES = {"S21": Qt.PenStyle.SolidLine, "S12": Qt.PenStyle.DashDotLine, "S11": Qt.PenStyle.DashLine, "S22": Qt.PenStyle.DotLine}
PORT_COLORS = dict(zip(COUPLER_PORTS, ("#2b7bb9", "#c0392b", "#2e8b57", "#d98a00")))
SPEC_COLOR = "#34495e"  # a nominal value that applies to several traces
# units of the charts of S-parameters: VSWR of the reflections with the magnitude of the transmissions (second
# axis), magnitude or phase. The impedance is another quantity: only in the chart of the 1-port impedance measurement.
S_MODES = {"vswr_db": "VSWR, Magnitud (dB)", "db": "Magnitud (dB)", "fase": "Fase (°)"}
# the phase of the transmissions as time: the group delay (−dφ/dω, the laboratory's: over 1 % of the points) and U_φ/(360°·f)
DELAY_MODES = {"retardo": "Retardo de grupo (ns)"}
# the VSWR and the group delay are always smoothed over 1 % of the points, as in the certificates (``core/networks.py``);
# the smoothing of the template (settings of the traces) is that of the other units
FIXED_SMOOTHING = f"El VSWR y el retardo de grupo se suavizan siempre: media móvil del {SMOOTHING_PCT:g} % de los puntos"
IMPEDANCE_MODES = {"z": "Impedancia (Ω)", "z_db": "Impedancia (dBΩ)", "z_fase": "Fase (°)"}  # its uncertainty: uncertainty/impedance.py

BAND_ALPHA = 60  # opacity (0–255) of the uncertainty band of a trace

pg.setConfigOptions(antialias=True, background="w", foreground="#2c3e50")


def _db(values: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore"):
        return 20 * np.log10(np.maximum(np.abs(values), 1e-15))


def vswr(gamma_magnitude: np.ndarray | float) -> np.ndarray:
    """VSWR of a reflection of magnitude |Γ| (NaN from |Γ| = 1)."""
    g = np.asarray(gamma_magnitude, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(g < 1, (1 + g) / (1 - g), np.nan)


def vswr_band(gamma_magnitude: np.ndarray, u_db: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """VSWR at |Γ| ∓ its expanded uncertainty in dB (the band is not symmetric)."""
    return vswr(gamma_magnitude * 10 ** (-u_db / 20)), vswr(gamma_magnitude * 10 ** (u_db / 20))


def smoothed_vswr(
    gamma_magnitude: np.ndarray, u_db: np.ndarray | None = None
) -> tuple[np.ndarray, tuple[np.ndarray, np.ndarray] | None]:
    """VSWR averaged over 1 % of the points, as the laboratory, and the band of each point around it."""
    point = vswr(gamma_magnitude)
    y = smoothed(point)
    if u_db is None:
        return y, None
    low, high = vswr_band(gamma_magnitude, u_db)
    return y, (y - (point - low), y + (high - point))


def _template_smoothing(mode: str, reflection: bool) -> bool:
    """Whether the smoothing of the template applies to a trace in ``mode`` (not to the VSWR nor to the delay)."""
    return not (mode == "retardo" or (mode == "vswr_db" and reflection))


def smoothing_tip(smoothing: dict, fixed: bool = True) -> str:
    if not fixed:
        return "La plantilla de ensayo desactiva el suavizado: las trazas se muestran tal como se midieron, el VSWR y el retardo también"
    template = (
        "Suavizado de la plantilla de ensayo: solo cambia la visualización, no los datos"
        if smoothing
        else "La plantilla de ensayo no define suavizado (ajustes de trazas)"
    )
    return f"{template}. {FIXED_SMOOTHING}"


def shown_vswr(
    gamma_magnitude: np.ndarray, u_db: np.ndarray | None, fixed: bool = True
) -> tuple[np.ndarray, tuple[np.ndarray, np.ndarray] | None]:
    """The VSWR as the charts show it: averaged over 1 % of the points, or as measured with the smoothing off."""
    if fixed:
        return smoothed_vswr(gamma_magnitude, u_db)
    y = vswr(gamma_magnitude)
    return y, (vswr_band(gamma_magnitude, u_db) if u_db is not None else None)


def shown_delay(frequencies: np.ndarray, values: np.ndarray, fixed: bool = True) -> np.ndarray:
    """The group delay (s): averaged over 1 % of the points, or between consecutive points with the smoothing off."""
    return group_delay(frequencies, values) if fixed else step_delay(frequencies, values)


def band_segments(y: np.ndarray, u: np.ndarray, wrap: bool = False) -> list[slice]:
    """Runs of points where the band can be drawn: ``u`` finite and, for a wrapped phase, no ±180° jump."""
    valid = np.isfinite(y) & np.isfinite(u)
    breaks = np.zeros(len(y), dtype=bool)  # True: the point does not connect to the previous one
    if wrap and len(y) > 1:
        breaks[1:] = np.abs(np.diff(y)) > 180
    segments, start = [], None
    for k in range(len(y)):
        if not valid[k] or (breaks[k] and start is not None):
            if start is not None and k - start >= 2:
                segments.append(slice(start, k))
            start = k if valid[k] else None
        elif start is None:
            start = k
    if start is not None and len(y) - start >= 2:
        segments.append(slice(start, len(y)))
    return segments


def add_band(target, x: np.ndarray, y: np.ndarray, low: np.ndarray, high: np.ndarray, color: str, wrap: bool = False) -> None:
    """Shaded zone between ``low`` and ``high`` behind the trace ``y`` (``x`` in view coordinates: log10 with a logarithmic axis).

    ``target`` is a ``PlotWidget`` or a ``ViewBox`` (the second axis).
    """
    brush = pg.mkColor(color)
    brush.setAlpha(BAND_ALPHA)
    for segment in band_segments(y, high - low, wrap):
        upper = pg.PlotCurveItem(x[segment], high[segment])
        lower = pg.PlotCurveItem(x[segment], low[segment])
        fill = pg.FillBetweenItem(upper, lower, brush=brush, pen=pg.mkPen(None))
        fill.setZValue(-5)
        target.addItem(fill)


def _is_reflection(parameter: str) -> bool:
    return parameter[1] == parameter[2]


class SParameterPlot(QWidget):
    """S-parameters of one or several data sets, with their specifications and uncertainty.

    Units (``S_MODES``): VSWR of the reflections with the magnitude in dB of
    the transmissions on a second axis, magnitude (dB) or phase (°); and the
    group delay of the transmissions (ns, ``DELAY_MODES``). The chart
    of the 1-port impedance measurement shows the impedance instead
    (``set_impedance``): |Z| in Ω or dBΩ and the phase of Z. ``result``: the
    chart of a test, whose «Especificaciones» and «Suavizado» boxes are always
    shown (disabled when there is nothing to show).
    """

    def __init__(self, parent: QWidget | None = None, result: bool = False):
        super().__init__(parent)
        self.datasets: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        self.visible: dict[str, bool] = {}
        self.limits: list[SpecCurve] = []
        self.smoothing: dict[str, float] = {}  # trace (S11…) → % of the points; display only
        self.fixed_smoothing = True  # the VSWR and the group delay over 1 % (off: the smoothing of the template is off)
        self.uncertainty: dict[str, dict[str, tuple[np.ndarray, np.ndarray]]] = {}  # data set → trace → (U dB, U °)
        self.coverage_factor = 2.0
        self.result = result
        self.impedance = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        controls = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.setToolTip("Unidades de la gráfica")
        self._fill_modes()
        self.mode.currentIndexChanged.connect(lambda _i: self.redraw())
        self.log_x = QCheckBox("Frecuencia logarítmica")
        self.log_x.toggled.connect(lambda _on: self.redraw())
        self.show_limits = QCheckBox("Especificaciones")
        self.show_limits.setChecked(True)
        self.show_limits.toggled.connect(lambda _on: self.redraw())
        self.show_limits.setVisible(False)
        self.smooth_box = QCheckBox("Suavizado")
        self.smooth_box.setChecked(True)
        self.smooth_box.toggled.connect(lambda _on: self.redraw())
        self.smooth_box.setVisible(False)
        self.uncertainty_box = QCheckBox("Incertidumbre")
        self.uncertainty_box.setChecked(True)
        self.uncertainty_box.toggled.connect(lambda _on: self.redraw())
        self.uncertainty_box.setVisible(False)
        controls.addWidget(self.mode)
        controls.addWidget(self.log_x)
        controls.addWidget(self.show_limits)
        controls.addWidget(self.smooth_box)
        controls.addWidget(self.uncertainty_box)
        controls.addStretch(1)
        layout.addLayout(controls)
        traces = QHBoxLayout()
        self.trace_boxes = QHBoxLayout()
        traces.addLayout(self.trace_boxes)
        traces.addStretch(1)
        layout.addLayout(traces)
        self.plot = pg.PlotWidget()
        self.plot.showGrid(x=True, y=True, alpha=0.25)
        self.plot.setLabel("bottom", "Frecuencia", units="Hz")
        self.legend = self.plot.addLegend(offset=(10, 10))
        # second axis (right): magnitude of the transmissions next to the VSWR of the reflections
        item = self.plot.getPlotItem()
        self.right = pg.ViewBox()
        item.scene().addItem(self.right)
        item.getAxis("right").linkToView(self.right)
        self.right.setXLink(item.vb)
        item.vb.sigResized.connect(self._sync_right)
        item.hideAxis("right")
        layout.addWidget(self.plot, 1)
        self.empty = pg.TextItem("Sin datos", color="#8a94a3", anchor=(0.5, 0.5))
        self.redraw()

    def _sync_right(self) -> None:
        main = self.plot.getPlotItem().vb
        self.right.setGeometry(main.sceneBoundingRect())
        self.right.linkedViewChanged(main, self.right.XAxis)

    def _fill_modes(self) -> None:
        modes = IMPEDANCE_MODES if self.impedance else {**S_MODES, **DELAY_MODES}
        current = self.mode.currentData()
        self.mode.blockSignals(True)
        self.mode.clear()
        for key, text in modes.items():
            self.mode.addItem(text, key)
        default = "z" if self.impedance else "db"
        self.mode.setCurrentIndex(self.mode.findData(current if current in modes else default))
        self.mode.blockSignals(False)

    def set_impedance(self, impedance: bool) -> None:
        """Impedance (|Z| in Ω or dBΩ, phase of Z) instead of S-parameters: the 1-port impedance measurement."""
        if impedance != self.impedance:
            self.impedance = impedance
            self._fill_modes()
            self.redraw()

    def clear(self) -> None:
        self.datasets.clear()
        self.visible.clear()
        self.limits = []
        self.smoothing = {}
        self.uncertainty = {}
        self.redraw()

    def set_uncertainty(self, name: str, traces: Mapping[str, Any], coverage_factor: float = 2.0) -> None:
        """Expanded uncertainty of the traces of data set ``name``: ``TraceUncertainty`` or (U dB, U °) per trace."""
        self.uncertainty[name] = uncertainty_bands(traces)
        self.coverage_factor = coverage_factor
        self.uncertainty_box.setText(f"Incertidumbre (k={coverage_factor:g})")
        self.redraw()

    def set_smoothing(self, smoothing: dict[str, float], fixed: bool = True) -> None:
        """Display smoothing per trace (% of the points); the data sets are not changed. ``fixed``: the VSWR and the
        group delay over 1 % of the points (False: the template turns the smoothing off)."""
        self.smoothing = {name: pct for name, pct in smoothing.items() if pct > 0}
        self.fixed_smoothing = fixed
        self.smooth_box.setText(smoothing_text(self.smoothing))
        self.redraw()

    def set_limits(self, curves: list[SpecCurve]) -> None:
        self.limits = list(curves)
        self.redraw()

    def set_data(self, name: str, frequencies: np.ndarray, s: np.ndarray, log_x: bool | None = None) -> None:
        if s.ndim == 1:
            s = s[:, None, None]
        self.datasets[name] = (np.asarray(frequencies, dtype=float), np.asarray(s))
        if log_x is not None:
            self.log_x.blockSignals(True)
            self.log_x.setChecked(bool(log_x))
            self.log_x.blockSignals(False)
        self.redraw()

    def _traces(self) -> list[tuple[str, str, str, np.ndarray, np.ndarray, str]]:
        """(trace key, data set, parameter, f, values, colour) of every parameter of every data set."""
        traces = []
        several = len(self.datasets) > 1
        for index, (dataset, (f, s)) in enumerate(self.datasets.items()):
            n = s.shape[1]
            for i in range(n):
                for j in range(n):
                    if not np.isfinite(s[:, i, j]).any():
                        continue  # not measured (e.g. all but S21 in the transmission test)
                    name = f"S{i + 1}{j + 1}"
                    label = f"{dataset} · {name}" if several else name
                    color = DATASET_COLORS[index % len(DATASET_COLORS)] if several else TRACE_COLORS.get(name, "#555")
                    traces.append((label, dataset, name, f, s[:, i, j], color))
        return traces

    def _sync_boxes(self, mode: str) -> None:
        """«Especificaciones», «Suavizado» and «Incertidumbre»: shown, and usable, when they apply."""
        impedance = mode in IMPEDANCE_MODES
        delay_limits = any(curve.quantity == "retardo_ns" for curve in self.limits)
        limits = bool(self.limits) and not impedance and (mode not in DELAY_MODES or delay_limits)
        self.show_limits.setVisible(bool(self.limits) or self.result)
        self.show_limits.setEnabled(limits)
        if limits and mode in DELAY_MODES:
            self.show_limits.setToolTip("Retardo nominal τ₀ ± la tolerancia del retardo de grupo (pasa / falla); discontinuas")
        elif limits:
            self.show_limits.setToolTip("Curvas de los ficheros de especificación del modelo del EUT (pasa / falla); discontinuas")
        elif self.limits and mode in DELAY_MODES:
            self.show_limits.setToolTip("La plantilla no fija tolerancia del retardo de grupo: no hay límites que dibujar sobre el retardo")
        elif self.limits:
            self.show_limits.setToolTip("Las especificaciones son de los parámetros S: no se dibujan sobre la impedancia")
        else:
            self.show_limits.setToolTip("El modelo del EUT no tiene especificaciones S")
        self.smooth_box.setVisible(bool(self.smoothing) or self.result)
        self.smooth_box.setEnabled(bool(self.smoothing))
        self.smooth_box.setToolTip(smoothing_tip(self.smoothing, self.fixed_smoothing))
        self.uncertainty_box.setVisible(bool(self.uncertainty))
        if impedance:
            tip = (
                "Zona sombreada: incertidumbre expandida de Z, calculada a partir de la de S11 (Z0 = 50 Ω); "
                "cerca del abierto o del cortocircuito no es simétrica"
            )
        elif mode in DELAY_MODES:
            tip = "Zona sombreada: incertidumbre del retardo de grupo, U_φ / (360°·f), con la de la fase de la transmisión"
        else:
            tip = "Zona sombreada: valor ± incertidumbre expandida de cada punto, calculada con el fichero de incertidumbres del VNA"
        self.uncertainty_box.setToolTip(tip)

    def redraw(self) -> None:
        item = self.plot.getPlotItem()
        self.plot.clear()
        self.right.clear()
        self.legend.clear()
        while self.trace_boxes.count():
            widget = self.trace_boxes.takeAt(0).widget()
            if widget:
                widget.deleteLater()
        mode = self.mode.currentData()
        self._sync_boxes(mode)
        traces = self._traces()
        if mode in IMPEDANCE_MODES:
            traces = [trace for trace in traces if _is_reflection(trace[2])]  # the impedance seen at a port
        elif mode in DELAY_MODES:
            traces = [trace for trace in traces if not _is_reflection(trace[2])]  # the delay of a transmission
        reflections = any(_is_reflection(trace[2]) for trace in traces)
        transmissions = any(not _is_reflection(trace[2]) for trace in traces)
        split = mode == "vswr_db" and reflections and transmissions  # transmissions on the second axis
        left = {
            "vswr_db": (f"VSWR, suavizado {SMOOTHING_PCT:g} %" if self.fixed_smoothing else "VSWR") if reflections else "Magnitud (dB)",
            "db": "Magnitud (dB)",
            "fase": "Fase (°)",
            "z": "Impedancia |Z|",
            "z_db": "Impedancia |Z| (dBΩ)",
            "z_fase": "Fase de Z (°)",
            "retardo": f"Retardo de grupo (ns), suavizado {SMOOTHING_PCT:g} %" if self.fixed_smoothing else "Retardo de grupo (ns)",
        }[mode]
        self.plot.setLabel("left", left, units="Ω" if mode == "z" else None)
        if split:
            item.showAxis("right")
            item.setLabel("right", "Magnitud (dB)")
        else:
            item.hideAxis("right")
        if not traces:
            self.plot.setLogMode(x=False, y=False)
            self.plot.addItem(self.empty)
            self.empty.setPos(0.5, 0.5)
            return
        log_x = self.log_x.isChecked() and all(f[0] > 0 for f, _ in self.datasets.values())
        self.plot.setLogMode(x=log_x, y=False)
        smoothing = self.smoothing if self.smooth_box.isChecked() else {}
        bands = self.uncertainty_box.isChecked()
        for label, dataset, parameter, f, values, color in traces:
            reflection = _is_reflection(parameter)
            if parameter in smoothing and _template_smoothing(mode, reflection):
                values = smooth(values, smoothing[parameter])
            self.visible.setdefault(label, True)
            box = QCheckBox(label)
            box.setChecked(self.visible[label])
            box.setStyleSheet(f"QCheckBox {{ color: {color}; font-weight: 600; }}")
            box.toggled.connect(lambda on, key=label: self._toggle(key, on))
            self.trace_boxes.addWidget(box)
            if not self.visible[label]:
                continue
            y, band = self._values(mode, dataset, parameter, values, bands, f)
            x = np.maximum(f, 1e-3)
            second = split and not reflection
            if band is not None:
                add_band(self.right if second else self.plot, np.log10(x) if log_x else x, y, *band, color, wrap=mode in ("fase", "z_fase"))
            style = TRACE_STYLES.get(parameter, Qt.PenStyle.SolidLine) if len(self.datasets) > 1 else Qt.PenStyle.SolidLine
            self._curve(second, x, y, pg.mkPen(color, width=2, style=style), label, log_x)
        self._draw_limits(mode, log_x, split)
        if split:
            self.right.enableAutoRange(axis=pg.ViewBox.YAxis)
            self._sync_right()

    def _values(
        self, mode: str, dataset: str, parameter: str, values: np.ndarray, bands: bool, frequencies: np.ndarray
    ) -> tuple[np.ndarray, tuple[np.ndarray, np.ndarray] | None]:
        """The trace in the units of ``mode`` and its uncertainty band (lower, upper)."""
        u = self.uncertainty.get(dataset, {}).get(parameter) if bands else None
        if u is not None and len(u[0]) != len(values):
            u = None
        if mode == "retardo":
            y = shown_delay(frequencies, values, self.fixed_smoothing) * 1e9
            with np.errstate(divide="ignore", invalid="ignore"):
                spread = np.where(frequencies > 0, u[1] / (360.0 * frequencies) * 1e9, np.nan) if u is not None else None
            return y, ((y - spread, y + spread) if spread is not None else None)
        if mode == "vswr_db" and _is_reflection(parameter):
            return shown_vswr(np.abs(values), u[0] if u is not None else None, self.fixed_smoothing)
        if mode in ("vswr_db", "db"):
            y = _db(values)
            if u is None:
                return y, None
            low, high = y - u[0], y + u[0]
            if _is_reflection(parameter):  # cut where |Γ| would reach 1, as in VSWR: a tiny reflection has a U of thousands of dB
                with np.errstate(invalid="ignore"):
                    high = np.where(high < 0, high, np.nan)
                low = np.where(np.isfinite(high), low, np.nan)
            return y, (low, high)
        if mode == "fase":
            y = np.degrees(np.angle(values))
            return y, ((y - u[1], y + u[1]) if u is not None else None)
        found = impedance_uncertainty(values, u[0], u[1], "dB", Z0) if u is not None else None  # from that of S11
        with np.errstate(divide="ignore", invalid="ignore"):
            z = gamma_to_impedance(values, Z0)
            if mode == "z":
                y = np.abs(z)
                return y, ((y - found.magnitude_minus, y + found.magnitude_plus) if found else None)
            if mode == "z_db":
                y = 20 * np.log10(np.abs(z))
                return y, ((y - found.magnitude_db_minus, y + found.magnitude_db_plus) if found else None)
            y = np.degrees(np.angle(z))
            return y, ((y - found.phase_minus, y + found.phase_plus) if found else None)

    def _curve(self, second: bool, x: np.ndarray, y: np.ndarray, pen, name: str | None, log_x: bool) -> None:
        if not second:
            self.plot.plot(x, y, pen=pen, name=name)
            return
        curve = pg.PlotDataItem(x, y, pen=pen, name=name)
        curve.setLogMode(log_x, False)
        self.right.addItem(curve)
        if name:
            self.legend.addItem(curve, name)

    def _draw_limits(self, mode: str, log_x: bool, split: bool) -> None:
        quantity = {"vswr_db": "magnitud_db", "db": "magnitud_db", "fase": "fase_grados", "retardo": "retardo_ns"}.get(mode)
        if not self.limits or quantity is None or not self.show_limits.isChecked():
            return
        low = min((f[0] for f, _ in self.datasets.values()), default=None)
        high = max((f[-1] for f, _ in self.datasets.values()), default=None)
        names = {curve.name for curve in self.limits}
        for curve in self.limits:
            if curve.quantity != quantity:
                continue
            f, values = curve.frequencies, curve.values
            if low is not None and high is not None:
                inside = (f >= low * (1 - 1e-9)) & (f <= high * (1 + 1e-9))
                f, values = f[inside], values[inside]
            if log_x:
                keep = f > 0
                f, values = f[keep], values[keep]
            if not len(f):
                continue
            reflection = _is_reflection(curve.parameter)
            if quantity == "retardo_ns":
                reflection = False

            def convert(v: np.ndarray, reflection: bool = reflection) -> np.ndarray:
                if quantity == "fase_grados":
                    return (v + 180.0) % 360.0 - 180.0
                return vswr(10 ** (v / 20)) if mode == "vswr_db" and reflection else v

            second = split and not reflection
            pen = pg.mkPen(TRACE_COLORS.get(curve.parameter, "#555"), width=1.6, style=Qt.PenStyle.DashLine)
            label = f"Espec. {curve.parameter}" + (f" ({curve.name})" if len(names) > 1 else "")
            if curve.criterion == "tolerancia" and curve.tolerance:
                self._curve(second, f, convert(values + curve.tolerance), pen, f"{label} ± {curve.tolerance:g}", log_x)
                self._curve(second, f, convert(values - curve.tolerance), pen, None, log_x)
            else:
                self._curve(second, f, convert(values), pen, label, log_x)

    def _toggle(self, key: str, on: bool) -> None:
        self.visible[key] = on
        self.redraw()


def uncertainty_bands(traces: Mapping[str, Any]) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """(U dB, U °) per trace from ``TraceUncertainty`` or (U dB, U °) pairs."""
    bands = {}
    for parameter, trace in traces.items():
        if isinstance(trace, TraceUncertainty):
            bands[parameter] = (trace.magnitude_db, trace.phase_deg)
        else:
            bands[parameter] = (np.asarray(trace[0], dtype=float), np.asarray(trace[1], dtype=float))
    return bands


def smoothing_text(smoothing: dict[str, float]) -> str:
    details = ", ".join(f"{name} {pct:g} %" for name, pct in smoothing.items())
    return f"Suavizado ({details})" if details else "Suavizado"


@dataclass
class ChartTrace:
    label: str
    frequencies: np.ndarray
    values: np.ndarray  # in the units of the chart
    band: tuple[np.ndarray, np.ndarray] | None  # uncertainty: lower and upper values
    color: str
    source: str  # where it comes from (tooltip)


@dataclass
class ChartLine:
    """A nominal value drawn on a chart (dashed)."""

    label: str | None
    frequencies: np.ndarray
    values: np.ndarray
    color: str


class TraceChart(QWidget):
    """One chart of the coupler: a heading, a check box per trace and the plot."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.visible: dict[str, bool] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.heading = QLabel()
        layout.addWidget(self.heading)
        traces = QHBoxLayout()
        self.trace_boxes = QHBoxLayout()
        traces.addLayout(self.trace_boxes)
        traces.addStretch(1)
        layout.addLayout(traces)
        self.plot = pg.PlotWidget()
        self.plot.showGrid(x=True, y=True, alpha=0.25)
        self.plot.setLabel("bottom", "Frecuencia", units="Hz")
        self.legend = self.plot.addLegend(offset=(10, 10))
        layout.addWidget(self.plot, 1)
        self.empty = pg.TextItem("Sin datos", color="#8a94a3", anchor=(0.5, 0.5))
        self._last: tuple = ("", "", [], [], False, False)
        self.draw("", "", [], [], False)

    def labels(self) -> list[str]:
        return [self.trace_boxes.itemAt(i).widget().text() for i in range(self.trace_boxes.count())]

    def draw(self, heading: str, axis: str, traces: list[ChartTrace], lines: list[ChartLine], log_x: bool, wrap: bool = False) -> None:
        self._last = (heading, axis, traces, lines, log_x, wrap)
        self.heading.setText(f"<b>{heading}</b>")
        self.plot.setLabel("left", axis)
        self.plot.clear()
        self.legend.clear()
        while self.trace_boxes.count():
            widget = self.trace_boxes.takeAt(0).widget()
            if widget:
                widget.deleteLater()
        if not traces:
            self.plot.setLogMode(x=False, y=False)
            self.plot.addItem(self.empty)
            self.empty.setPos(0.5, 0.5)
            return
        self.plot.setLogMode(x=log_x, y=False)
        for trace in traces:
            self.visible.setdefault(trace.label, True)
            box = QCheckBox(trace.label)
            box.setChecked(self.visible[trace.label])
            box.setToolTip(trace.source)
            box.setStyleSheet(f"QCheckBox {{ color: {trace.color}; font-weight: 600; }}")
            box.toggled.connect(lambda on, key=trace.label: self._toggle(key, on))
            self.trace_boxes.addWidget(box)
            if not self.visible[trace.label]:
                continue
            x = np.maximum(trace.frequencies, 1e-3)
            if trace.band is not None:
                add_band(self.plot, np.log10(x) if log_x else x, trace.values, *trace.band, trace.color, wrap=wrap)
            self.plot.plot(x, trace.values, pen=pg.mkPen(trace.color, width=2), name=trace.label)
        for line in lines:
            pen = pg.mkPen(line.color, width=1.6, style=Qt.PenStyle.DashLine)
            self.plot.plot(line.frequencies, line.values, pen=pen, name=line.label, connect="finite")  # no line where there is no limit

    def _toggle(self, key: str, on: bool) -> None:
        self.visible[key] = on
        self.draw(*self._last)




LINE_NAMES = {"principal": "Línea principal", "acoplamiento": "Líneas de acoplamiento", "aislamiento": "Aislamiento"}


def pair_line(name: str) -> str:
    """The line of a coupler that a pair of ports measures: the main line, a coupling line or the isolation."""
    return {"IL": "principal", "I": "aislamiento"}.get(transmission_symbol(name) or "", "acoplamiento")


class CouplerPlots(QWidget):
    """Directional coupler: the reflection of each port, the transmission of each measured pair and the directivity.

    The data sets are the measured pairs (``In-Out``…: first port on P1,
    second on P2). The reflection of In and Out comes from the In–Out pair
    (each of them is measured in two pairs) and that of the other ports from
    the first pair that measures them (``procedures/coupler.py``); the
    transmission of a pair is its S21. Units: VSWR of each port with the TL
    (dB) of each pair, RL and TL (dB) or phase (°). The nominal values of the
    coupler (``set_nominal_values``) are drawn as dashed lines. The third chart
    is the directivity, which is not measured: the isolation minus the coupling
    Rev (dB), with U = √(U_I² + U_C²) and the minimum directivity. Same interface
    as ``SParameterPlot`` for the test window and the explorer.
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.datasets: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        self.limits: list[SpecCurve] = []  # S2P specifications do not apply: the coupler has its nominal values
        self.spec: CouplerSpecification | None = None
        self.nominal_range: FrequencyRange | None = None
        self.smoothing: dict[str, tuple[float, float]] = {}  # line of the coupler → (RL %, TL %); display only
        self.fixed_smoothing = True
        self.uncertainty: dict[str, dict[str, tuple[np.ndarray, np.ndarray]]] = {}
        self.coverage_factor = 2.0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        controls = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.setToolTip("Unidades de las gráficas")
        for key, text in S_MODES.items():
            self.mode.addItem(text, key)
        self.mode.setCurrentIndex(self.mode.findData("db"))
        self.mode.currentIndexChanged.connect(lambda _i: self.redraw())
        self.log_x = QCheckBox("Frecuencia logarítmica")
        self.log_x.toggled.connect(lambda _on: self.redraw())
        self.show_limits = QCheckBox("Especificaciones")
        self.show_limits.setChecked(True)
        self.show_limits.toggled.connect(lambda _on: self.redraw())
        self.smooth_box = QCheckBox("Suavizado")
        self.smooth_box.setChecked(True)
        self.smooth_box.toggled.connect(lambda _on: self.redraw())
        self.uncertainty_box = QCheckBox("Incertidumbre")
        self.uncertainty_box.setChecked(True)
        self.uncertainty_box.setToolTip("Zona sombreada: valor ± incertidumbre expandida de cada punto (la del parámetro S del que sale cada traza)")
        self.uncertainty_box.toggled.connect(lambda _on: self.redraw())
        self.uncertainty_box.setVisible(False)
        for widget in (self.mode, self.log_x, self.show_limits, self.smooth_box, self.uncertainty_box):
            controls.addWidget(widget)
        controls.addStretch(1)
        layout.addLayout(controls)
        self.reflection = TraceChart()
        self.transmission = TraceChart()
        self.directivity = TraceChart()
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.reflection)
        splitter.addWidget(self.transmission)
        splitter.addWidget(self.directivity)
        layout.addWidget(splitter, 1)
        self.redraw()

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        return QSize(super().sizeHint().width(), 900)  # the three charts in view in the explorer

    def clear(self) -> None:
        self.datasets.clear()
        self.limits = []
        self.spec = None
        self.nominal_range = None
        self.smoothing = {}
        self.uncertainty = {}
        self.redraw()

    def set_data(self, name: str, frequencies: np.ndarray, s: np.ndarray, log_x: bool | None = None) -> None:
        self.datasets[current_pair_name(name)] = (np.asarray(frequencies, dtype=float), np.asarray(s))
        if log_x is not None:
            self.log_x.blockSignals(True)
            self.log_x.setChecked(bool(log_x))
            self.log_x.blockSignals(False)
        self.redraw()

    def set_uncertainty(self, name: str, traces: Mapping[str, Any], coverage_factor: float = 2.0) -> None:
        """Expanded uncertainty of the S-parameters of pair ``name``: ``TraceUncertainty`` or (U dB, U °) per parameter."""
        self.uncertainty[current_pair_name(name)] = uncertainty_bands(traces)
        self.coverage_factor = coverage_factor
        self.uncertainty_box.setText(f"Incertidumbre (k={coverage_factor:g})")
        self.redraw()

    def set_smoothing(self, smoothing: dict, fixed: bool = True) -> None:
        """Display smoothing of each line of the coupler (0.18): line → (RL %, TL %), the reflections of the ports with
        the RL of the line of their measurement, the transmissions with its TL. Before 0.18, per S-parameter (S11 → RL,
        S21 → TL, of every line). ``fixed``: the VSWR over 1 % of the points."""
        if smoothing and all(not isinstance(value, (tuple, list)) for value in smoothing.values()):
            rl = max(float(smoothing.get("S11", 0)), float(smoothing.get("S22", 0)))
            tl = max(float(smoothing.get("S21", 0)), float(smoothing.get("S12", 0)))
            smoothing = {line: (rl, tl) for line in LINE_NAMES}
        self.smoothing = {line: (float(rl), float(tl)) for line, (rl, tl) in smoothing.items() if rl or tl}
        self.fixed_smoothing = fixed
        details = ", ".join(f"{LINE_NAMES.get(line, line)} RL {rl:g} % · TL {tl:g} %" for line, (rl, tl) in self.smoothing.items())
        self.smooth_box.setText(f"Suavizado ({details})" if details else "Suavizado")
        self.redraw()

    def set_limits(self, curves: list[SpecCurve]) -> None:
        self.limits = list(curves)

    def set_nominal_values(self, spec: CouplerSpecification | None) -> None:
        """The specification of the coupler (the pass / fail) and the range where it applies."""
        self.spec = spec
        self.nominal_range = spec.nominal_range if spec is not None else None
        self.redraw()

    def _pairs(self) -> dict[str, tuple[np.ndarray, np.ndarray]]:
        """The data sets that are port pairs of the coupler (2 × 2 S matrices)."""
        pairs = {}
        for name, (f, s) in self.datasets.items():
            first, second = pair_ports(name)
            if first in COUPLER_PORTS and second in COUPLER_PORTS and s.ndim == 3 and s.shape[1:] == (2, 2):
                pairs[name] = (f, s)
        return pairs

    def _convert(
        self, mode: str, name: str, parameter: str, values: np.ndarray, reflection: bool
    ) -> tuple[np.ndarray, tuple[np.ndarray, np.ndarray] | None]:
        """A trace in the units of ``mode`` (losses in dB, VSWR or phase) and its uncertainty band."""
        rl, tl = self.smoothing.get(pair_line(name), (0.0, 0.0))
        pct = rl if reflection else tl
        if self.smooth_box.isChecked() and pct and _template_smoothing(mode, reflection):
            values = smooth(values, pct)
        u = self.uncertainty.get(name, {}).get(parameter) if self.uncertainty_box.isChecked() else None
        if u is not None and len(u[0]) != len(values):
            u = None
        if mode == "fase":
            y = np.degrees(np.angle(values))
            return y, ((y - u[1], y + u[1]) if u is not None else None)
        if mode == "vswr_db" and reflection:
            return shown_vswr(np.abs(values), u[0] if u is not None else None, self.fixed_smoothing)
        y = -_db(values)
        return y, ((y - u[0], y + u[0]) if u is not None else None)

    def reflection_traces(self, mode: str | None = None) -> list[ChartTrace]:
        """Return loss, VSWR or phase of the reflection of each port measured."""
        mode = mode or self.mode.currentData()
        pairs = self._pairs()
        traces = []
        for port, (name, index) in return_loss_sources(list(pairs)).items():
            f, s = pairs[name]
            parameter = f"S{index + 1}{index + 1}"
            values, band = self._convert(mode, name, parameter, s[:, index, index], reflection=True)
            source = f"{port}: {parameter} de la medida {name} ({port} en P{index + 1})"
            traces.append(ChartTrace(f"{port} ({name}, {parameter})", f, values, band, PORT_COLORS.get(port, "#555"), source))
        return traces

    def transmission_traces(self, mode: str | None = None) -> list[ChartTrace]:
        """Transmission loss or phase of each pair: its S21, from the port on P1 to the port on P2."""
        mode = mode or self.mode.currentData()
        traces = []
        for index, (name, (f, s)) in enumerate(self._pairs().items()):
            first, second = pair_ports(name)
            symbol = transmission_symbol(name)
            values, band = self._convert(mode, name, "S21", s[:, 1, 0], reflection=False)
            label = f"{first} → {second}" + (f" · {symbol}" if symbol else "")
            source = f"Medida {name}: S21, de {first} (P1) a {second} (P2)"
            traces.append(ChartTrace(label, f, values, band, DATASET_COLORS[index % len(DATASET_COLORS)], source))
        return traces

    def directivity_traces(self) -> list[ChartTrace]:
        """The directivity (dB): the isolation minus the coupling at the same port (``coupler_traces``), with its U."""
        pairs = self._pairs()
        if not pairs:
            return []
        f = next(iter(pairs.values()))[0]
        if any(len(g) != len(f) or not np.allclose(g, f) for g, _ in pairs.values()):
            return []
        uncertainty = self.uncertainty if self.uncertainty_box.isChecked() else {}
        trace = coupler_traces(f, {name: s for name, (_, s) in pairs.items()}, uncertainty).get("dir")
        if trace is None:
            return []
        u = trace.uncertainty
        band = (trace.values - u, trace.values + u) if np.isfinite(u).any() else None
        return [ChartTrace("Directividad", f, trace.values, band, PORT_COLORS[COUPLER_PORTS[3]], f"Directividad = {trace.source}")]

    def _span(self) -> np.ndarray | None:
        """Frequencies where the nominal values apply: the measured range inside the nominal range of the coupler."""
        pairs = self._pairs()
        if not pairs:
            return None
        low = min(f[0] for f, _ in pairs.values())
        high = max(f[-1] for f, _ in pairs.values())
        if self.nominal_range is not None:
            low, high = max(low, self.nominal_range.start), min(high, self.nominal_range.stop)
        return np.array([low, high]) if high > low else None

    def nominal_lines(self, mode: str | None = None) -> tuple[list[ChartLine], list[ChartLine]]:
        """Dashed lines of the specification, by frequency: VSWR (or RL) of the ports on the first chart; IL, coupling
        window and isolation (as losses) on the second one."""
        mode = mode or self.mode.currentData()
        span = self._span()
        if mode == "fase" or span is None or self.spec is None or not self.show_limits.isChecked():
            return [], []
        if self.log_x.isChecked() and span[0] <= 0:
            return [], []
        grid = np.geomspace(span[0], span[1], 801) if self.log_x.isChecked() else np.linspace(span[0], span[1], 801)
        limits = self.spec.limits(grid)
        reflection = []
        for key, label in (("vswr_main", "línea principal (In, Out)"), ("vswr_coupled", "líneas acopladas")):
            values = limits[key]
            if not np.isfinite(values).any():
                continue
            if mode == "vswr_db":
                reflection.append(ChartLine(f"Espec. VSWR {label}", grid, values, SPEC_COLOR))
            else:
                with np.errstate(divide="ignore", invalid="ignore"):
                    reflection.append(ChartLine(f"Espec. RL {label}", grid, -20 * np.log10((values - 1) / (values + 1)), SPEC_COLOR))
        transmission = []
        drawn = set()
        for name, trace in zip(self._pairs(), self.transmission_traces(mode)):
            symbol = transmission_symbol(name)
            if symbol is None or symbol in drawn:
                continue
            drawn.add(symbol)
            if symbol == "IL" and np.isfinite(limits["il_low"]).any():
                transmission.append(ChartLine("Espec. IL máx.", grid, -limits["il_low"], trace.color))
            elif symbol == "C" and np.isfinite(limits["cpl_low"]).any():
                transmission.append(ChartLine("Espec. acoplamiento mín. – máx.", grid, -limits["cpl_high"], trace.color))
                transmission.append(ChartLine(None, grid, -limits["cpl_low"], trace.color))
            elif symbol == "I" and np.isfinite(limits["iso_high"]).any():
                transmission.append(ChartLine("Espec. aislamiento mín.", grid, -limits["iso_high"], trace.color))
        return reflection, transmission

    def _sync_boxes(self, mode: str) -> None:
        nominal = self.spec is not None
        self.show_limits.setEnabled(nominal and mode != "fase")
        self.show_limits.setToolTip(
            "Especificación del acoplador (pasa / falla) dentro de su rango nominal, por bandas; discontinuas"
            if nominal
            else "Sin especificación: el acoplador no la tiene o el ensayo no la guardó"
        )
        self.smooth_box.setEnabled(bool(self.smoothing))
        self.smooth_box.setToolTip(smoothing_tip(self.smoothing, self.fixed_smoothing))
        self.uncertainty_box.setVisible(bool(self.uncertainty))

    def redraw(self) -> None:
        mode = self.mode.currentData()
        self._sync_boxes(mode)
        pairs = self._pairs()
        log_x = self.log_x.isChecked() and bool(pairs) and all(f[0] > 0 for f, _ in pairs.values())
        reflection_lines, transmission_lines = self.nominal_lines(mode)
        reflection = {
            "vswr_db": (f"VSWR de cada puerto (suavizado {SMOOTHING_PCT:g} %)" if self.fixed_smoothing else "VSWR de cada puerto", "VSWR"),
            "db": ("Pérdidas de retorno (RL) de cada puerto", "RL (dB)"),
            "fase": ("Fase de la reflexión de cada puerto", "Fase (°)"),
        }[mode]
        transmission = (
            ("Fase de la transmisión de cada medida", "Fase (°)") if mode == "fase" else ("Pérdidas de transmisión (TL) de cada medida", "TL (dB)")
        )
        wrap = mode == "fase"
        self.reflection.draw(*reflection, self.reflection_traces(mode), reflection_lines, log_x, wrap)
        self.transmission.draw(*transmission, self.transmission_traces(mode), transmission_lines, log_x, wrap)
        directivity = self.directivity_traces()
        self.directivity.setVisible(bool(directivity))
        self.directivity.draw(
            "Directividad (aislamiento − acoplamiento Rev; no se mide)", "Directividad (dB)", directivity, self.directivity_lines(log_x), log_x
        )

    def directivity_lines(self, log_x: bool) -> list[ChartLine]:
        """The minimum directivity of the specification (dashed)."""
        span = self._span()
        if span is None or self.spec is None or not self.show_limits.isChecked() or (log_x and span[0] <= 0):
            return []
        grid = np.geomspace(span[0], span[1], 801) if log_x else np.linspace(span[0], span[1], 801)
        values = self.spec.limits(grid)["dir_low"]
        return [ChartLine("Espec. directividad mín.", grid, values, SPEC_COLOR)] if np.isfinite(values).any() else []


ANTENNA_COLORS = ("#1f5fbf", "#c2410c", "#15803d", "#7c3aed")


class AntennaPlots(QWidget):
    """An antenna (0.23): its factor with the expanded uncertainty (and those of the other antennas of the three
    antenna method), its realized gain and, below, the S-parameters of each measurement of the method. The same
    interface as ``SParameterPlot`` for the measurements; ``set_antenna`` draws the result of the evaluation."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Vertical)
        charts = QWidget()
        row = QHBoxLayout(charts)
        row.setContentsMargins(0, 0, 0, 0)
        self.factor = TraceChart()
        self.gain = TraceChart()
        row.addWidget(self.factor, 3)
        row.addWidget(self.gain, 2)
        self.s_parameters = SParameterPlot(result=True)
        splitter.addWidget(charts)
        splitter.addWidget(self.s_parameters)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)
        self.results = None
        self.clear()

    def clear(self) -> None:
        self.results = None
        self.factor.draw("Factor de antena", "dB(1/m)", [], [], False)
        self.gain.draw("Ganancia realizada", "dBi", [], [], False)
        self.gain.setVisible(True)
        self.s_parameters.clear()

    # the measurements: as the chart of S-parameters
    @property
    def datasets(self) -> dict[str, tuple[np.ndarray, np.ndarray]]:
        """The measurements shown (as ``SParameterPlot.datasets``: the view of the tests asks for them)."""
        return self.s_parameters.datasets

    def set_data(self, name: str, frequencies: np.ndarray, s: np.ndarray, log_x: bool | None = None) -> None:
        self.s_parameters.set_data(name, frequencies, s, log_x)

    def set_uncertainty(self, name: str, traces: Mapping[str, Any], coverage_factor: float = 2.0) -> None:
        self.s_parameters.set_uncertainty(name, traces, coverage_factor)

    def set_smoothing(self, smoothing: dict[str, float], fixed: bool = True) -> None:
        self.s_parameters.set_smoothing(smoothing, fixed)

    def set_limits(self, curves: list[SpecCurve]) -> None:
        self.s_parameters.set_limits(curves)

    def set_impedance(self, impedance: bool) -> None:
        self.s_parameters.set_impedance(impedance)

    def set_antenna(self, results, log_x: bool = False) -> None:
        """The factor of each antenna (the AUC with its band U) and the gain of the AUC."""
        self.results = results
        if results is None:
            self.clear()
            return
        f = results.frequencies
        u = results.expanded
        traces = []
        for index, (name, values) in enumerate(results.factors.items()):
            band = (values - u, values + u) if name == "AUC" and np.isfinite(u).any() else None
            label = results.labels.get(name, name)
            traces.append(ChartTrace(label, f, values, band, ANTENNA_COLORS[index % len(ANTENNA_COLORS)], f"Factor de antena: {label}"))
        heading = f"Factor de antena — {results.settings.method_name} ({results.settings.standard_name})"
        self.factor.draw(heading, results.unit, traces, self.spec_lines(results), log_x)
        if results.gain is not None:
            band = (results.gain - u, results.gain + u) if np.isfinite(u).any() else None
            self.gain.draw("Ganancia realizada de la AUC", "dBi", [ChartTrace("AUC", f, results.gain, band, ANTENNA_COLORS[0], "G = 20·lg f − 29,77 − F_a")], [], log_x)
            self.gain.setVisible(True)
        else:
            self.gain.setVisible(False)


    @staticmethod
    def spec_lines(results) -> list[ChartLine]:
        """The specification of the manufacturer (0.23.1): the declared factor and its limits, dashed."""
        spec = getattr(results, "spec", None)
        if spec is None:
            return []
        f = results.frequencies
        nominal = spec.nominal(f)
        if not np.isfinite(nominal).any():
            return []
        limits = spec.limits(f)
        return [
            ChartLine(f"Espec. factor {spec.adjective}", f, nominal, "#6b7280"),
            ChartLine(f"Espec. límites ({spec.tolerance_text()})", f, limits["af_low"], SPEC_COLOR),
            ChartLine(None, f, limits["af_high"], SPEC_COLOR),
        ]


# the lines of a LISN (0.24): a colour per line, lighter with the mains terminal short-circuited
LISN_COLORS = {"L1": "#1f5fbf", "L2": "#c2410c", "L3": "#15803d", "N": "#7c3aed"}
LISN_SHORT_COLORS = {"L1": "#7aa7e8", "L2": "#f0a070", "L3": "#7fc79a", "N": "#b79af0"}


class LisnPlots(QWidget):
    """A LISN (0.24): the impedance of each line — its magnitude and its phase, with the nominal of its standard (or of
    its CSV) and the limits —, the voltage division factor and the isolation of each line and, below, the S-parameters
    of each measurement. The same interface as ``SParameterPlot`` for the measurements; ``set_lisn`` draws the result."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Vertical)
        impedance = QWidget()
        row = QHBoxLayout(impedance)
        row.setContentsMargins(0, 0, 0, 0)
        self.magnitude = TraceChart()
        self.phase = TraceChart()
        row.addWidget(self.magnitude, 1)
        row.addWidget(self.phase, 1)
        self.second = QWidget()
        row = QHBoxLayout(self.second)
        row.setContentsMargins(0, 0, 0, 0)
        self.division = TraceChart()
        self.isolation = TraceChart()
        row.addWidget(self.division, 1)
        row.addWidget(self.isolation, 1)
        self.s_parameters = SParameterPlot(result=True)
        splitter.addWidget(impedance)
        splitter.addWidget(self.second)
        splitter.addWidget(self.s_parameters)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 3)
        splitter.setStretchFactor(2, 1)  # the S-parameters of every measurement: below, smaller
        layout.addWidget(splitter, 1)
        self.results = None
        self.clear()

    def clear(self) -> None:
        self.results = None
        self.magnitude.draw("Impedancia |Z|", "Ω", [], [], False)
        self.phase.draw("Fase de Z", "°", [], [], False)
        self.division.draw("Factor de división de tensión", "dB", [], [], False)
        self.isolation.draw("Aislamiento", "dB", [], [], False)
        self.division.setVisible(True)
        self.isolation.setVisible(True)
        self.second.setVisible(True)
        self.s_parameters.clear()

    @property
    def datasets(self) -> dict[str, tuple[np.ndarray, np.ndarray]]:
        return self.s_parameters.datasets

    def set_data(self, name: str, frequencies: np.ndarray, s: np.ndarray, log_x: bool | None = None) -> None:
        self.s_parameters.set_data(name, frequencies, s, log_x)

    def set_uncertainty(self, name: str, traces: Mapping[str, Any], coverage_factor: float = 2.0) -> None:
        self.s_parameters.set_uncertainty(name, traces, coverage_factor)

    def set_smoothing(self, smoothing: dict[str, float], fixed: bool = True) -> None:
        self.s_parameters.set_smoothing(smoothing, fixed)

    def set_limits(self, curves: list[SpecCurve]) -> None:
        self.s_parameters.set_limits(curves)

    def set_impedance(self, impedance: bool) -> None:
        self.s_parameters.set_impedance(impedance)

    def set_lisn(self, results, log_x: bool = True) -> None:
        """The impedance, the division factor and the isolation of each line (``procedures/lisn.py``)."""
        self.results = results
        if results is None:
            self.clear()
            return
        f = results.frequencies
        spec = results.spec
        magnitude, phase, division, isolation = [], [], [], []
        for line, result in results.lines.items():
            for state, z in result.impedance.items():
                short = state == "cortocircuito"
                color = (LISN_SHORT_COLORS if short else LISN_COLORS).get(line, "#555")
                label = f"{line}{' (red en cc)' if short else ''}"
                u = result.impedance_u.get(state)
                band_z = (np.abs(z) - u.magnitude_minus, np.abs(z) + u.magnitude_plus) if u is not None else None
                band_p = (np.degrees(np.angle(z)) - u.phase_minus, np.degrees(np.angle(z)) + u.phase_plus) if u is not None else None
                source = f"S11 de la medida «{line} Z{' cc' if short else ''}»"
                magnitude.append(ChartTrace(label, f, np.abs(z), band_z, color, source))
                phase.append(ChartTrace(label, f, np.degrees(np.angle(z)), band_p, color, source))
            if result.division is not None:
                band = (result.division - result.division_u, result.division + result.division_u) if result.division_u is not None and np.isfinite(result.division_u).any() else None
                division.append(ChartTrace(line, f, result.division, band, LISN_COLORS.get(line, "#555"), "Compensación y medida (CISPR 16-1-2 A.8)" if results.division_method == "compensacion" else "20·lg|(1 + S11)/S21|"))
            if result.isolation is not None:
                band = (result.isolation - result.isolation_u, result.isolation + result.isolation_u) if result.isolation_u is not None and np.isfinite(result.isolation_u).any() else None
                isolation.append(ChartTrace(line, f, result.isolation, band, LISN_COLORS.get(line, "#555"), "20·lg|V1/V2| (CISPR 16-1-2 4.8)"))
        z_low, z_high = spec.magnitude_limits(f)
        p_low, p_high = spec.phase_limits(f)
        nominal = spec.nominal_magnitude(f)
        z_lines = [ChartLine("Nominal", f, nominal, "#6b7280")] if np.isfinite(nominal).any() else []
        if np.isfinite(z_low).any():
            z_lines += [ChartLine("Límites", f, z_low, SPEC_COLOR), ChartLine(None, f, z_high, SPEC_COLOR)]
        nominal_phase = spec.nominal_phase(f)
        p_lines = [ChartLine("Nominal", f, nominal_phase, "#6b7280")] if np.isfinite(nominal_phase).any() else []
        if np.isfinite(p_low).any():
            p_lines += [ChartLine("Límites", f, p_low, SPEC_COLOR), ChartLine(None, f, p_high, SPEC_COLOR)]
        heading = f"Impedancia |Z| — {spec.nominal_text()}"
        self.magnitude.draw(heading, "Ω", magnitude, z_lines, log_x)
        self.phase.draw("Fase de Z", "°", phase, p_lines, log_x)
        vdf_nominal = spec.division_nominal(f)
        v_lines = [ChartLine("Nominal de la red", f, vdf_nominal, "#6b7280")] if np.isfinite(vdf_nominal).any() else []
        v_low, v_high = spec.division_limits(f)
        if np.isfinite(v_low).any():
            v_lines += [ChartLine("Límites", f, v_low, SPEC_COLOR), ChartLine(None, f, v_high, SPEC_COLOR)]
        self.division.draw("Factor de división de tensión" if division else "Factor de división de tensión — no se mide", "dB", division, v_lines, log_x)
        limit = spec.isolation_limit(f)
        i_lines = [ChartLine("FD + A", f, limit, SPEC_COLOR)] if np.isfinite(limit).any() else []
        self.isolation.draw("Aislamiento" if isolation else "Aislamiento — no se mide", "dB", isolation, i_lines if isolation else [], log_x)
        self.division.setVisible(True)  # the four charts in their places, even when one is not measured
        self.isolation.setVisible(True)
        self.second.setVisible(bool(division or isolation))  # without a receiver port (ECSS): only the impedance


class ResultPlots(QStackedWidget):
    """Chart of the result of a test: S-parameters (the impedance for the 1-port impedance measurement) or,
    for a directional coupler, its two charts."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.s_parameters = SParameterPlot(result=True)
        self.coupler = CouplerPlots()
        self.antenna = AntennaPlots()
        self.lisn = LisnPlots()
        self.addWidget(self.s_parameters)
        self.addWidget(self.coupler)
        self.addWidget(self.antenna)
        self.addWidget(self.lisn)

    def for_algorithm(self, algorithm: str | None) -> SParameterPlot | CouplerPlots | AntennaPlots | LisnPlots:
        """Show (and return) the chart of the algorithm of a test."""
        plot = {"vna_acoplador": self.coupler, "vna_antena": self.antenna, "vna_lisn": self.lisn}.get(str(algorithm), self.s_parameters)
        if plot is self.s_parameters:
            plot.set_impedance(algorithm == "vna_1_puerto")
        self.setCurrentWidget(plot)
        self.updateGeometry()
        return plot

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        return self.currentWidget().sizeHint()  # the page shown, not the largest one

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        return self.currentWidget().minimumSizeHint()

    def clear(self) -> None:
        self.s_parameters.clear()
        self.coupler.clear()
        self.antenna.clear()
        self.lisn.clear()


class SParameterDialog(QDialog):
    """S-parameters of the Touchstone file of an equipment (or of any file)."""

    def __init__(self, library: Library | None, equipment: Equipment | None, parent: QWidget | None = None, path: Path | None = None):
        super().__init__(parent)
        self.resize(980, 600)
        layout = QVBoxLayout(self)
        try:
            if equipment is not None and library is not None:
                data = library.touchstone_of(equipment)
                title = equipment.id
                reference = equipment.s_parameters.reference if equipment.s_parameters else ""
                source = equipment.s_parameters.file if equipment.s_parameters else ""
            else:
                assert path is not None
                data = read_touchstone(path)
                title, reference, source = path.name, "", str(path)
        except (TouchstoneError, AssertionError) as exc:
            self.setWindowTitle("Parámetros S")
            layout.addWidget(QLabel(f"No se pueden leer los datos S: {exc}"))
            return
        self.setWindowTitle(f"Parámetros S — {title}")
        header = style.PageHeader(
            f"Parámetros S — {title}",
            f"{Path(source).name}{' — ' + reference if reference else ''} · {data.n_ports} puertos · {len(data.frequencies)} puntos · {data.frequency_range}",
        )
        layout.addWidget(header)
        self.plot = SParameterPlot()
        self.plot.set_data(title, data.frequencies, data.s, log_x=bool(data.frequencies[0] > 0))
        layout.addWidget(self.plot, 1)


class VnaCheckDialog(QDialog):
    """Functional check of a VNA through the high-level interface (raw sweep, no calibration)."""

    def __init__(self, library: Library, equipment: Equipment, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.setWindowTitle(f"Comprobación funcional — {equipment.id}")
        self.resize(1150, 700)
        self.vna = None
        layout = QVBoxLayout(self)
        try:
            self.vna = open_vna(equipment, library)
        except InstrumentError as exc:
            layout.addWidget(QLabel(str(exc)))
            return

        form_widget = QWidget()
        form = QFormLayout(form_widget)
        rng = self.vna.frequency_range
        self.start = QLineEdit(f"{max(rng.start, 1e6) / 1e6:g} MHz")
        self.stop = QLineEdit(f"{min(rng.stop, 18e9) / 1e9:g} GHz")
        self.points = QSpinBox()
        self.points.setRange(2, self.vna.max_points or 100001)
        self.points.setValue(401)
        self.sweep_type = QComboBox()
        self.sweep_type.addItems(["lineal", "logaritmico"])
        self.ifbw = QLineEdit("1 kHz")
        for edit in (self.start, self.stop, self.ifbw):
            install_frequency_completion(edit)
        self.power = QDoubleSpinBox()
        self.power.setRange(-100, 30)
        self.power.setValue(-10)
        self.power.setSuffix(" dBm")
        self.device = QComboBox()
        self.device.addItem("Through plano P1–P2", "THROUGH")
        for standard, text in (("OPEN", "Abierto"), ("SHORT", "Cortocircuito"), ("MATCH", "Carga adaptada")):
            self.device.addItem(f"{text} en P1", standard)
        for other in library.equipment.values():
            if other.s_parameters is not None:
                self.device.addItem(f"Red S2P: {other.id}", other.id)
        sweep_button = QPushButton("Conectar y barrer")
        sweep_button.setObjectName("primary")
        sweep_button.clicked.connect(self.sweep)
        self.status = QLabel()
        self.status.setWordWrap(True)
        mode = "SIMULACIÓN (medida en bruto, sin calibrar)" if self.vna.simulated else "equipo real (medida con la corrección activa del VNA)"
        form.addRow(QLabel(f"<b>{self.vna.name}</b><br>{mode}<br>Especificación: {rng}, {self.vna.port_count} puertos"))
        form.addRow("Inicio", self.start)
        form.addRow("Fin", self.stop)
        form.addRow("Puntos", self.points)
        form.addRow("Tipo de barrido", self.sweep_type)
        form.addRow("IFBW", self.ifbw)
        form.addRow("Potencia", self.power)
        if self.vna.simulated:
            form.addRow("Conectado (simulación)", self.device)
        form.addRow(sweep_button)
        form.addRow(self.status)

        self.plot = SParameterPlot()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Registro de operaciones de alto nivel enviadas al VNA")
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(self.plot)
        right.addWidget(self.log)
        right.setStretchFactor(0, 3)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(form_widget)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter)

    def sweep(self) -> None:
        vna = self.vna
        assert vna is not None
        try:
            start, stop = parse_frequency(self.start.text()), parse_frequency(self.stop.text())
            ifbw = parse_frequency(self.ifbw.text())
            if not vna.connected:
                vna.connect()
                vna.identify()
            device = self.device.currentData()
            if isinstance(vna, DummyVna):
                if device == "THROUGH":
                    vna.connect_through((1, 2))
                elif device in ("OPEN", "SHORT", "MATCH"):
                    vna.connect_standard(device, 1)
                else:
                    data = self.library.touchstone_of(self.library.equipment[device])
                    vna.connect_network(touchstone_model(data), (1, 2), device)
            vna.configure_sweep(start, stop, self.points.value(), self.sweep_type.currentText())
            vna.set_if_bandwidth(ifbw)
            vna.set_power(self.power.value())
            vna.single_sweep()
            frequencies = vna.frequencies()
            ports = tuple(range(1, min(vna.port_count, 2) + 1))
            data = vna.read_s_matrix(ports)
        except (InstrumentError, UnitError, ValueError, TouchstoneError) as exc:
            self.status.setText(f"<span style='color:#c0392b'>{exc}</span>")
            self._show_log()
            return
        self.plot.set_data("VNA", frequencies, data, log_x=self.sweep_type.currentText() == "logaritmico")
        self.status.setText(f"<span style='color:#2e8b57'>Barrido completado: {len(frequencies)} puntos ({vna.calibration_status()})</span>")
        self._show_log()

    def _show_log(self) -> None:
        if self.vna is not None:
            self.log.setPlainText("\n".join(str(entry) for entry in self.vna.log))
            self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        if self.vna is not None and self.vna.connected:
            self.vna.disconnect()
        super().closeEvent(event)
