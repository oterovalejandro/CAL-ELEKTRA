"""The form of the impedance curve of a LISN (0.24, ``docs/25`` §3): a table Frecuencia | |Z| | Fase | Tol. |Z| | Tol.
fase that reads and writes the CSV of ``lisn/data.py`` (Freq(Hz), Z(ohm), Fase(deg), TolZ(%), TolFase(deg)).

The specification of the impedance of a LISN (``especificacion_impedancia``): the curve that the manufacturer
declares in the model (or a group), or an own one of an EUT, for example its initial calibration, with where it
comes from (``referencia_especificacion_impedancia``, the field «Origen»). The phase and the tolerances are optional
(without them, those of the standard of its network or of the test plan). The dialogs save the table in
``catalogo/impedancias_lisn/<modelo>.csv`` or, an EUT, in ``servicios/<LE>/especificacion_impedancia.csv``.

The frequency column accepts «150 kHz» or a number in Hz (``FrequencyDelegate``); rows can be pasted from a
spreadsheet or a CSV (Ctrl+V: columns separated by tabs, «;» or «,», with or without the header).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Signal
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.fields import FieldError
from calelektra.core.units import UnitError, format_frequency, parse_frequency
from calelektra.gui import style
from calelektra.gui.frequency_input import FrequencyDelegate
from calelektra.gui.icons import icon
from calelektra.gui.plots import add_band
from calelektra.lisn.data import CURVE_COLUMNS, CURVE_SUFFIX, CurveDataError, ImpedanceCurve, curve_text, parse_impedance_curve, read_impedance_curve

HEADINGS = ["Frecuencia", "|Z| (Ω)", "Fase (°)", "Tol. |Z| ± (%)", "Tol. fase ± (°)"]
TIPS = [
    "Freq(Hz) del CSV: «150 kHz» o un número en Hz",
    "Z(ohm): el módulo de la impedancia nominal en el terminal EUT respecto a tierra",
    "Fase(deg): opcional; sin ella la fase no se evalúa",
    "TolZ(%): opcional; sin ella, la de la norma de su red, la del equipo o la del plan de ensayo (plantilla)",
    "TolFase(deg): opcional; sin ella, la de la norma, la del equipo o la de la plantilla",
]
NOTE = (
    "La impedancia nominal de cada línea en el terminal EUT respecto a tierra, con su fase y sus tolerancias (opcionales: sin "
    "ellas, las de la norma de su red, las del equipo o las del plan de ensayo). Manda sobre la red nominal de la norma. Entre "
    "los puntos se interpola linealmente con lg f; fuera de ellos no se evalúa. Se guarda como CSV (Freq(Hz), Z(ohm), "
    "Fase(deg), TolZ(%), TolFase(deg)); se puede importar un CSV o pegar filas de una hoja de cálculo."
)
COLOR = "#1f5fbf"


def _number(text: str) -> float:
    text = text.strip().replace(",", ".")
    return float(text) if text else float("nan")


def _frequency(hz: float) -> str:
    return format_frequency(hz, significant=10)


def _cell(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}".rstrip("0").rstrip(".").replace(".", ",") if np.isfinite(value) else ""


class ImpedanceCurveEditor(QWidget):
    """The table of an impedance curve with its buttons, its state and a chart of |Z| ± its tolerance."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None, note: str | None = None):
        super().__init__(parent)
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.note = QLabel(note or NOTE)
        self.note.setObjectName("pageSubtitle")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.origin = QLineEdit()
        self.origin.setPlaceholderText("p. ej. hoja de datos del fabricante; o la calibración inicial (LE9201.001_2025_03)")
        self.origin.setToolTip("De dónde sale la curva: el certificado lo escribe en los criterios de aceptación")
        self.origin.textEdited.connect(lambda _text: self.changed.emit())
        origin_form = QFormLayout()
        origin_form.addRow("Origen", self.origin)
        layout.addLayout(origin_form)
        buttons = QHBoxLayout()
        self.add_button = QPushButton(icon("nuevo", style.PRIMARY.name()), "Añadir fila")
        self.add_button.clicked.connect(lambda: self.add_row())
        self.remove_button = QPushButton(icon("eliminar", style.PRIMARY.name()), "Quitar filas")
        self.remove_button.clicked.connect(self.remove_rows)
        self.common_button = QPushButton(icon("editar", style.PRIMARY.name()), "Tolerancia común…")
        self.common_button.setToolTip("La misma tolerancia ± de |Z| (y de la fase) en todas las filas")
        self.common_button.clicked.connect(self._ask_common_tolerance)
        self.import_button = QPushButton(icon("importar", style.PRIMARY.name()), "Importar CSV…")
        self.import_button.setToolTip("Un CSV con frecuencia, |Z| y, opcionales, fase y tolerancias: llena la tabla")
        self.import_button.clicked.connect(lambda: self.import_file())
        self.export_button = QPushButton(icon("exportar", style.PRIMARY.name()), "Exportar CSV…")
        self.export_button.clicked.connect(lambda: self.export_file())
        for button in (self.add_button, self.remove_button, self.common_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(self.import_button)
        buttons.addWidget(self.export_button)
        layout.addLayout(buttons)
        self.table = QTableWidget(0, len(HEADINGS))
        self.table.setHorizontalHeaderLabels(HEADINGS)
        for column, tip in enumerate(TIPS):
            self.table.horizontalHeaderItem(column).setToolTip(tip)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setItemDelegateForColumn(0, FrequencyDelegate(self.table))
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(190)
        self.table.itemChanged.connect(lambda _item: self._edited())
        self.table.installEventFilter(self)
        layout.addWidget(self.table)
        self.state = QLabel()
        self.state.setWordWrap(True)
        layout.addWidget(self.state)
        self.plot = pg.PlotWidget()
        self.plot.setMinimumHeight(170)
        self.plot.setMaximumHeight(230)
        self.plot.showGrid(x=True, y=True, alpha=0.25)
        self.plot.setLabel("bottom", "Frecuencia", units="Hz")
        self.plot.setLabel("left", "|Z| (Ω)")
        layout.addWidget(self.plot)
        self._refresh()

    # ── content ──────────────────────────────────────────────────────────────
    def load_curve(self, curve: ImpedanceCurve | None) -> None:
        rows = []
        if curve is not None:
            for f, z, phase, tz, tp in zip(curve.frequencies, curve.magnitude, curve.phase_deg, curve.tolerance_pct, curve.tolerance_deg):
                rows.append((_frequency(float(f)), _cell(float(z)), _cell(float(phase), 2), _cell(float(tz), 2), _cell(float(tp), 2)))
        self.set_rows(rows)

    def load_file(self, path: str | Path) -> None:
        """``CurveDataError`` if it cannot be read."""
        self.load_curve(read_impedance_curve(Path(path)))

    def reference(self) -> str | None:
        return self.origin.text().strip() or None

    def set_reference(self, text: str | None) -> None:
        self.origin.setText(str(text or ""))

    def set_rows(self, rows: list[tuple[str, ...]]) -> None:
        self._loading = True
        self.table.setRowCount(0)
        for row in rows:
            self.add_row(*row)
        self._loading = False
        self._refresh()

    def add_row(self, *texts: str) -> None:
        row = self.table.rowCount()
        loading, self._loading = self._loading, True
        self.table.insertRow(row)
        cells = list(texts) + [""] * (len(HEADINGS) - len(texts))
        for column, text in enumerate(cells[: len(HEADINGS)]):
            self.table.setItem(row, column, QTableWidgetItem(text))
        self._loading = loading
        if not loading:
            self.table.setCurrentCell(row, 0)
            self._refresh()

    def remove_rows(self) -> None:
        rows = sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True)
        if not rows and self.table.currentRow() >= 0:
            rows = [self.table.currentRow()]
        for row in rows:
            self.table.removeRow(row)
        self._refresh()

    def set_common_tolerance(self, magnitude_pct: float | None, phase_deg: float | None = None) -> None:
        self._loading = True
        for row in range(self.table.rowCount()):
            if magnitude_pct is not None:
                self.table.setItem(row, 3, QTableWidgetItem(_cell(float(magnitude_pct), 2)))
            if phase_deg is not None:
                self.table.setItem(row, 4, QTableWidgetItem(_cell(float(phase_deg), 2)))
        self._loading = False
        self._refresh()
        self.changed.emit()

    def _ask_common_tolerance(self) -> None:
        value, ok = QInputDialog.getDouble(self, "Tolerancia común", "Tolerancia ± de |Z| (%) de todas las filas:", 20.0, 0.0, 100.0, 1)
        if not ok:
            return
        phase, ok = QInputDialog.getDouble(self, "Tolerancia común", "Tolerancia ± de la fase (°) de todas las filas (0: sin ella):", 11.5, 0.0, 90.0, 1)
        self.set_common_tolerance(value, phase if ok and phase > 0 else None)

    def rows(self) -> list[tuple[str, ...]]:
        def text(row: int, column: int) -> str:
            item = self.table.item(row, column)
            return item.text().strip() if item is not None else ""

        return [tuple(text(r, c) for c in range(len(HEADINGS))) for r in range(self.table.rowCount())]

    def is_empty(self) -> bool:
        return not any(any(cell for cell in row) for row in self.rows())

    def values(self) -> tuple[np.ndarray, ...] | None:
        """Frequencies (Hz), |Z|, phase, TolZ and TolFase sorted by frequency (NaN where empty); None if the table is
        empty (``FieldError`` if a row is wrong)."""
        points = []
        for number, row in enumerate(self.rows(), start=1):
            if not any(row):
                continue
            try:
                f = parse_frequency(row[0])
            except (UnitError, ValueError) as exc:
                raise FieldError(f"Fila {number}: frecuencia no válida «{row[0]}»") from exc
            if f <= 0:
                raise FieldError(f"Fila {number}: la frecuencia debe ser mayor que 0")
            try:
                values = [_number(cell) for cell in row[1:]]
            except ValueError as exc:
                raise FieldError(f"Fila {number}: número no válido") from exc
            if not np.isfinite(values[0]) or values[0] < 0:
                raise FieldError(f"Fila {number}: falta |Z| o es negativo")
            if any(np.isfinite(v) and v < 0 for v in values[2:]):
                raise FieldError(f"Fila {number}: las tolerancias deben ser positivas")
            points.append((f, *values))
        if not points:
            return None
        table = np.array(sorted(points, key=lambda p: p[0]), dtype=float)
        repeated = table[1:, 0][np.isclose(np.diff(table[:, 0]), 0.0, rtol=0, atol=1e-6)]
        if repeated.size:
            raise FieldError(f"Frecuencia repetida: {format_frequency(float(repeated[0]))}")
        return tuple(table[:, i] for i in range(5))

    def text(self) -> str:
        values = self.values()
        return curve_text(*values) if values is not None else "\t".join(CURVE_COLUMNS) + "\n"

    def save_csv(self, path: str | Path) -> Path | None:
        """Write the table as the CSV of the curve (None if it is empty; ``FieldError`` if a row is wrong)."""
        values = self.values()
        if values is None:
            return None
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(curve_text(*values), encoding="utf-8")
        return path

    # ── files and the clipboard ──────────────────────────────────────────────
    def import_file(self, path: str | Path | None = None) -> bool:
        if path is None:
            filename, _ = QFileDialog.getOpenFileName(self, "Importar curva de impedancia", "", f"Curva de impedancia (*{CURVE_SUFFIX} *.txt);;Todos (*)")
            if not filename:
                return False
            path = filename
        try:
            self.load_file(path)
        except CurveDataError as exc:
            QMessageBox.warning(self, "Importar curva de impedancia", f"No se puede leer «{Path(path).name}»: {exc}")
            return False
        self.changed.emit()
        return True

    def export_file(self, path: str | Path | None = None) -> Path | None:
        try:
            text = self.text()
        except FieldError as exc:
            QMessageBox.warning(self, "Exportar curva de impedancia", str(exc))
            return None
        if path is None:
            filename, _ = QFileDialog.getSaveFileName(self, "Exportar curva de impedancia", "", f"Curva de impedancia (*{CURVE_SUFFIX})")
            if not filename:
                return None
            path = filename if filename.lower().endswith(CURVE_SUFFIX) else filename + CURVE_SUFFIX
        Path(path).write_text(text, encoding="utf-8")
        return Path(path)

    def paste_text(self, text: str) -> int:
        """Rows pasted from a spreadsheet or a CSV at the end of the table; returns how many (0 if it is not a curve)."""
        try:
            curve = parse_impedance_curve(text)
        except CurveDataError:
            return 0
        rows = [
            (_frequency(float(f)), _cell(float(z)), _cell(float(p), 2), _cell(float(tz), 2), _cell(float(tp), 2))
            for f, z, p, tz, tp in zip(curve.frequencies, curve.magnitude, curve.phase_deg, curve.tolerance_pct, curve.tolerance_deg)
        ]
        self._loading = True
        if self.is_empty():
            self.table.setRowCount(0)
        for row in rows:
            self.add_row(*row)
        self._loading = False
        self._refresh()
        self.changed.emit()
        return len(rows)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 (Qt API)
        if watched is self.table and event.type() == event.Type.KeyPress and event.matches(QKeySequence.StandardKey.Paste):
            text = QGuiApplication.clipboard().text()
            if text and ("\t" in text or "\n" in text or ";" in text) and self.paste_text(text):
                return True
        return super().eventFilter(watched, event)

    # ── state and chart ──────────────────────────────────────────────────────
    def _edited(self) -> None:
        if self._loading:
            return
        self._refresh()
        self.changed.emit()

    def _refresh(self) -> None:
        self.plot.clear()
        try:
            values = self.values()
        except FieldError as exc:
            self.state.setText(f"<span style='color:#c0392b'>{exc}</span>")
            return
        if values is None:
            self.state.setText("Sin puntos: la impedancia nominal es la de la red de la norma (campo «Red nominal»).")
            return
        f, z, phase, tz, tp = values
        span = f"de {format_frequency(float(f[0]))} a {format_frequency(float(f[-1]))}" if len(f) > 1 else f"a {format_frequency(float(f[0]))}"
        parts = [f"{len(f)} punto{'s' if len(f) != 1 else ''} {span}; |Z| de {_cell(float(z.min()), 2)} a {_cell(float(z.max()), 2)} Ω"]
        parts.append("con fase" if np.isfinite(phase).any() else "sin fase (no se evalúa)")
        parts.append("con tolerancias propias" if np.isfinite(tz).any() else "tolerancias de la norma o de la plantilla")
        self.state.setText("; ".join(parts))
        log_x = bool(len(f) > 1 and f[0] > 0 and f[-1] / f[0] > 20)
        self.plot.setLogMode(x=log_x, y=False)
        x = np.log10(f) if log_x else f
        if len(f) > 1 and np.isfinite(tz).any():
            t = np.nan_to_num(tz)
            add_band(self.plot, x, z, z * (1 - t / 100), z * (1 + t / 100), COLOR)
        self.plot.plot(f, z, pen=pg.mkPen(COLOR, width=2), symbol="o", symbolSize=5, symbolBrush=COLOR)


__all__ = ["ImpedanceCurveEditor"]
