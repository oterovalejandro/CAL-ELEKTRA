"""The form of an antenna factor (0.23.1): a table Frecuencia | AF | Unc that reads and writes ``.afcal`` files
(``antennas/data.py``: a CSV separated by tabs with Freq(Hz), AF(dB) and Unc(dB)).

Two uses: the specification of the criteria (``especificacion_factor_antena``: Unc is the tolerance ±), that of the
manufacturer in the model of an antenna or (0.23.2) an own one of an EUT, for example the factor of its initial
calibration with a tolerance, with where it comes from (``referencia_especificacion_factor``, the field «Origen»);
and the calibrated factor of a standard antenna in its unit (``factor_antena``: Unc is the expanded uncertainty U with
k = 2 of its certificate). The dialogs save the table in ``catalogo/factores_antena/<modelo o equipo>.afcal`` or, an
EUT, in ``servicios/<LE>/especificacion_factor_antena.afcal`` (``save_afcal``).

The frequency column accepts «30 MHz» or a number in Hz (k, M, G complete the unit, ``FrequencyDelegate``); rows can
be pasted from a spreadsheet or a .afcal (Ctrl+V: columns separated by tabs, «;» or «,», with or without the header).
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

from calelektra.antennas.data import (
    AFCAL_COLUMNS,
    AFCAL_SUFFIX,
    AntennaDataError,
    AntennaFactorData,
    afcal_text,
    parse_antenna_factor,
    read_antenna_factor,
)
from calelektra.catalog.fields import FieldError
from calelektra.core.units import UnitError, format_frequency, parse_frequency
from calelektra.gui import style
from calelektra.gui.frequency_input import FrequencyDelegate
from calelektra.gui.icons import icon
from calelektra.gui.plots import add_band

SPECIFICATION = "especificacion"  # Unc: the tolerance ± of the manufacturer
CALIBRATED = "calibrado"  # Unc: U (k = 2) of a certificate
UNC_HEADINGS = {SPECIFICATION: "Tolerancia ± (dB)", CALIBRATED: "U, k = 2 (dB)"}
UNC_TIPS = {
    SPECIFICATION: "Unc(dB) del .afcal: la tolerancia ± que declara el fabricante (los límites son AF ± Unc ± la tolerancia adicional de la plantilla)",
    CALIBRATED: "Unc(dB) del .afcal: la incertidumbre expandida U (k = 2) del certificado de la antena",
}
NOTES = {
    SPECIFICATION: (
        "El factor de antena que declara el fabricante y su tolerancia: los criterios de aceptación al calibrar una antena de "
        "este modelo (el factor medido debe quedar dentro de AF ± tolerancia, más la tolerancia adicional de la plantilla de "
        "ensayo); un EUT puede tener los suyos, que mandan. Entre los puntos se interpola linealmente; fuera de ellos no se "
        "evalúa. Se guarda como fichero .afcal (Freq(Hz), AF(dB) y Unc(dB) separados por tabuladores); se puede importar un "
        ".afcal o pegar filas de una hoja de cálculo."
    ),
    CALIBRATED: (
        "El factor de antena de su certificado con su incertidumbre expandida (k = 2): el de una antena patrón (STA) del método "
        "de la antena patrón. Se guarda como fichero .afcal (Freq(Hz), AF(dB) y Unc(dB) separados por tabuladores); se puede "
        "importar el .afcal de su calibración o pegar filas de una hoja de cálculo."
    ),
}
COLOR = "#1f5fbf"


def _number(text: str) -> float:
    return float(text.strip().replace(",", "."))


def _frequency(hz: float) -> str:
    """«30,60625 MHz»: all the digits of the file (a frequency of a sweep has more than six)."""
    return format_frequency(hz, significant=10)


def _cell(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}".rstrip("0").rstrip(".").replace(".", ",") if np.isfinite(value) else ""


class AntennaFactorEditor(QWidget):
    """The table of an antenna factor with its buttons, its state and a chart of AF ± Unc."""

    changed = Signal()

    def __init__(self, mode: str = SPECIFICATION, unit: str = "dB(1/m)", parent: QWidget | None = None, note: str | None = None):
        super().__init__(parent)
        self.mode = mode
        self.unit = unit
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.note = QLabel(note or NOTES[mode])
        self.note.setObjectName("pageSubtitle")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.origin = QLineEdit()  # where the criteria come from (0.23.2): the certificate writes it
        self.origin.setPlaceholderText("p. ej. hoja de datos del fabricante, rev. B; o la calibración inicial (LE9701.001_2025_03)")
        self.origin.setToolTip("De dónde sale la especificación: el certificado lo escribe en los criterios de aceptación")
        self.origin.textEdited.connect(lambda _text: self.changed.emit())
        origin_form = QFormLayout()
        origin_form.addRow("Origen", self.origin)
        if mode == SPECIFICATION:
            layout.addLayout(origin_form)
        else:
            self.origin.hide()
        buttons = QHBoxLayout()
        self.add_button = QPushButton(icon("nuevo", style.PRIMARY.name()), "Añadir fila")
        self.add_button.clicked.connect(lambda: self.add_row())
        self.remove_button = QPushButton(icon("eliminar", style.PRIMARY.name()), "Quitar filas")
        self.remove_button.clicked.connect(self.remove_rows)
        self.import_button = QPushButton(icon("importar", style.PRIMARY.name()), "Importar .afcal…")
        self.import_button.setToolTip("Un fichero .afcal (o un CSV con frecuencia, factor e incertidumbre o tolerancia): llena la tabla")
        self.import_button.clicked.connect(lambda: self.import_file())
        self.export_button = QPushButton(icon("exportar", style.PRIMARY.name()), "Exportar .afcal…")
        self.export_button.clicked.connect(lambda: self.export_file())
        self.common_button = QPushButton(icon("editar", style.PRIMARY.name()), "Tolerancia común…")
        self.common_button.setToolTip("La misma tolerancia ± en todas las filas (p. ej. tras importar el factor de una calibración)")
        self.common_button.clicked.connect(self._ask_common_unc)
        self.common_button.setVisible(mode == SPECIFICATION)
        for button in (self.add_button, self.remove_button, self.common_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(self.import_button)
        buttons.addWidget(self.export_button)
        layout.addLayout(buttons)
        self.table = QTableWidget(0, 3)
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
        layout.addWidget(self.plot)
        self.set_unit(unit)
        self._refresh()

    # ── content ──────────────────────────────────────────────────────────────
    def set_unit(self, unit: str) -> None:
        """The unit of the factor: dB(1/m), or dB(S/m) of a loop."""
        self.unit = unit
        self.table.setHorizontalHeaderLabels(["Frecuencia", f"AF ({unit})", UNC_HEADINGS[self.mode]])
        tips = ("Freq(Hz) del .afcal: «30 MHz» o un número en Hz", f"AF(dB) del .afcal: el factor de antena en {unit}", UNC_TIPS[self.mode])
        for column, tip in enumerate(tips):
            self.table.horizontalHeaderItem(column).setToolTip(tip)
        self.plot.setLabel("left", f"AF ({unit})")
        self._refresh()

    def load_data(self, data: AntennaFactorData | None) -> None:
        self._loading = True
        self.table.setRowCount(0)
        if data is not None:
            for f, af, unc in zip(data.frequencies, data.factor_db, data.expanded_db):
                self.add_row(_frequency(float(f)), _cell(float(af)), _cell(float(unc)))
        self._loading = False
        self._refresh()

    def load_values(self, frequencies, factor_db, unc_db) -> None:
        """The table with these points (Hz, dB, dB)."""
        self.set_rows([(_frequency(float(f)), _cell(float(a)), _cell(float(u))) for f, a, u in zip(frequencies, factor_db, unc_db)])

    def set_common_unc(self, value: float) -> None:
        """The same Unc (the tolerance ±) in every row."""
        self._loading = True
        for row in range(self.table.rowCount()):
            self.table.setItem(row, 2, QTableWidgetItem(_cell(float(value))))
        self._loading = False
        self._refresh()
        self.changed.emit()

    def _ask_common_unc(self) -> None:
        value, ok = QInputDialog.getDouble(self, "Tolerancia común", "Tolerancia ± (dB) de todas las filas:", 1.0, 0.0, 100.0, 2)
        if ok:
            self.set_common_unc(value)

    def reference(self) -> str | None:
        """The text of «Origen» (None if it is empty)."""
        return self.origin.text().strip() or None

    def set_reference(self, text: str | None) -> None:
        self.origin.setText(str(text or ""))

    def set_rows(self, rows: list[tuple[str, str, str]]) -> None:
        """The table with these rows (texts as typed)."""
        self._loading = True
        self.table.setRowCount(0)
        for row in rows:
            self.add_row(*row)
        self._loading = False
        self._refresh()

    def load_file(self, path: str | Path) -> None:
        """``AntennaDataError`` if it cannot be read."""
        self.load_data(read_antenna_factor(Path(path)))

    def add_row(self, frequency: str = "", factor: str = "", unc: str = "") -> None:
        row = self.table.rowCount()
        loading, self._loading = self._loading, True
        self.table.insertRow(row)
        for column, text in enumerate((frequency, factor, unc)):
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

    def rows(self) -> list[tuple[str, str, str]]:
        def text(row: int, column: int) -> str:
            item = self.table.item(row, column)
            return item.text().strip() if item is not None else ""

        return [(text(r, 0), text(r, 1), text(r, 2)) for r in range(self.table.rowCount())]

    def is_empty(self) -> bool:
        return not any(any(cell for cell in row) for row in self.rows())

    def values(self) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        """Frequencies (Hz), AF and Unc sorted by frequency; None if the table is empty (``FieldError`` if a row is
        wrong: a frequency, a number, a negative Unc or a repeated frequency)."""
        points = []
        for number, (frequency, factor, unc) in enumerate(self.rows(), start=1):
            if not (frequency or factor or unc):
                continue
            try:
                f = parse_frequency(frequency)  # «30 MHz», «1,5 GHz» or a number in Hz
            except (UnitError, ValueError) as exc:
                raise FieldError(f"Fila {number}: frecuencia no válida «{frequency}»") from exc
            if f <= 0:
                raise FieldError(f"Fila {number}: la frecuencia debe ser mayor que 0")
            try:
                af = _number(factor)
            except ValueError as exc:
                raise FieldError(f"Fila {number}: factor de antena no válido «{factor}»") from exc
            try:
                u = _number(unc)
            except ValueError as exc:
                raise FieldError(f"Fila {number}: falta {'la tolerancia' if self.mode == SPECIFICATION else 'la incertidumbre'} (Unc)") from exc
            if u < 0 or not np.isfinite(u) or not np.isfinite(af):
                raise FieldError(f"Fila {number}: Unc debe ser un número positivo")
            points.append((f, af, u))
        if not points:
            return None
        table = np.array(sorted(points), dtype=float)
        repeated = table[1:, 0][np.isclose(np.diff(table[:, 0]), 0.0, rtol=0, atol=1e-6)]
        if repeated.size:
            raise FieldError(f"Frecuencia repetida: {format_frequency(float(repeated[0]))}")
        return table[:, 0], table[:, 1], table[:, 2]

    def text(self) -> str:
        """The table as the text of a .afcal (``FieldError`` if a row is wrong)."""
        values = self.values()
        return afcal_text(*values) if values is not None else "\t".join(AFCAL_COLUMNS) + "\n"

    def save_afcal(self, path: str | Path) -> Path | None:
        """Write the table as a .afcal (None if it is empty; ``FieldError`` if a row is wrong)."""
        values = self.values()
        if values is None:
            return None
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(afcal_text(*values), encoding="utf-8")
        return path

    # ── files and the clipboard ──────────────────────────────────────────────
    def import_file(self, path: str | Path | None = None) -> bool:
        if path is None:
            filename, _ = QFileDialog.getOpenFileName(self, "Importar factor de antena", "", f"Factor de antena (*{AFCAL_SUFFIX} *.csv *.txt);;Todos (*)")
            if not filename:
                return False
            path = filename
        try:
            self.load_file(path)
        except AntennaDataError as exc:
            QMessageBox.warning(self, "Importar factor de antena", f"No se puede leer «{Path(path).name}»: {exc}")
            return False
        self.changed.emit()
        return True

    def export_file(self, path: str | Path | None = None) -> Path | None:
        try:
            text = self.text()
        except FieldError as exc:
            QMessageBox.warning(self, "Exportar factor de antena", str(exc))
            return None
        if path is None:
            filename, _ = QFileDialog.getSaveFileName(self, "Exportar factor de antena", "", f"Factor de antena (*{AFCAL_SUFFIX})")
            if not filename:
                return None
            path = filename if filename.lower().endswith(AFCAL_SUFFIX) else filename + AFCAL_SUFFIX
        Path(path).write_text(text, encoding="utf-8")
        return Path(path)

    def paste_text(self, text: str) -> int:
        """Rows pasted from a spreadsheet or a .afcal at the end of the table (with or without the header); returns
        how many (0 if the text is not a table of frequency, factor and Unc)."""
        try:
            data = parse_antenna_factor(text)
            rows = [(_frequency(float(f)), _cell(float(a)), _cell(float(u))) for f, a, u in zip(data.frequencies, data.factor_db, data.expanded_db)]
        except AntennaDataError:
            rows = []
            for line in text.splitlines():  # frequencies with their unit («30 MHz»)
                cells = [cell.strip() for cell in line.replace(";", "\t").split("\t") if cell.strip()]
                if len(cells) >= 3:
                    try:
                        f = parse_frequency(cells[0])
                    except UnitError:
                        continue
                    rows.append((_frequency(f), cells[1], cells[2]))
        if not rows:
            return 0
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
            self.state.setText("Sin puntos: " + ("el modelo no tiene especificación del factor de antena (no se evalúa pasa / falla)." if self.mode == SPECIFICATION else "sin factor de antena calibrado."))
            return
        f, af, unc = values
        unc_text = f"± {_cell(float(unc.min()), 2)} dB" if np.isclose(unc.min(), unc.max()) else f"± {_cell(float(unc.min()), 2)} a ± {_cell(float(unc.max()), 2)} dB"
        what = "tolerancia" if self.mode == SPECIFICATION else "U (k = 2)"
        span = f"de {format_frequency(float(f[0]))} a {format_frequency(float(f[-1]))}" if len(f) > 1 else f"a {format_frequency(float(f[0]))}"
        self.state.setText(f"{len(f)} punto{'s' if len(f) != 1 else ''} {span}; AF de {_cell(float(af.min()), 2)} a {_cell(float(af.max()), 2)} {self.unit}; {what} {unc_text}")
        log_x = bool(len(f) > 1 and f[0] > 0 and f[-1] / f[0] > 20)
        self.plot.setLogMode(x=log_x, y=False)
        x = np.log10(f) if log_x else f
        if len(f) > 1:
            add_band(self.plot, x, af, af - unc, af + unc, COLOR)
        self.plot.plot(f, af, pen=pg.mkPen(COLOR, width=2), symbol="o", symbolSize=5, symbolBrush=COLOR)


__all__ = ["AntennaFactorEditor", "CALIBRATED", "SPECIFICATION"]
