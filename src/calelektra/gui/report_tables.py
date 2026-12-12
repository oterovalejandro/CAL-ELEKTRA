"""The tables of the certificate in the test window (tab «Tabla»): Fwd and Rev of a cable or an attenuator, main and
secondary lines of a coupler.

The rows are those of the certificate (``procedures/report.py``,
``procedures/coupler_report.py``): one per report frequency of the template
(``informe.frecuencias``, 21 by default), with the values of the nearest
measured point, the VSWR (and the group delay of a cable) smoothed over 1 % of
the points, and the formats of the certificate. Those of a coupler add the
insertion loss Rev and the directivity, which the certificate does not show.
"""

from __future__ import annotations

import numpy as np

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.library import Library
from calelektra.core.units import format_frequency
from calelektra.gui import style
from calelektra.gui.icons import icon
from calelektra.procedures.record import TestRecord
from calelektra.procedures.report import ReportError, report_tables

# the columns of the tables of the certificate: key of the row and header (on several lines, as in the certificate)
COLUMNS = (
    ("frecuencia", "Frecuencia"),
    ("vswr", "VSWR\npuerto {port}"),
    ("u_vswr", "Incertidumbre\nVSWR"),
    ("limite_vswr", "Límite\nVSWR"),
    ("perdida", "Pérdida de\ninserción\n{direction} (dB)"),
    ("u_perdida", "Incertidumbre\npérdida de\ninserción (dB)"),
    ("limite_perdida", "Límite\npérdida de\ninserción (dB)"),
    ("retardo", "Desfase de\ngrupo (ns)"),
    ("u_retardo", "Incertidumbre\ndesfase de\ngrupo (ns)"),
)
DIRECTIONS = {
    "fwd": ("Fwd", 1, "VSWR del puerto 1 (S11), pérdida de inserción y desfase de grupo de S21"),
    "rev": ("Rev", 2, "VSWR del puerto 2 (S22), pérdida de inserción y desfase de grupo de S12"),
}
CABLE_TABLES = {
    key: (name, f"<b>{name}</b> · {text}", tuple((column, header.format(port=port, direction=name)) for column, header in COLUMNS))
    for key, (name, port, text) in DIRECTIONS.items()
}
COUPLER_TABLES = {
    "principal": (
        "Línea principal",
        "<b>Línea principal</b> · VSWR de In y Out, pérdida de inserción Fwd y Rev y desfase de grupo (par In – Out)",
        (
            ("frecuencia", "Frecuencia"),
            ("vswr_in", "VSWR\npuerto In"),
            ("u_vswr_in", "Incertidumbre\nVSWR In"),
            ("vswr_out", "VSWR\npuerto Out"),
            ("u_vswr_out", "Incertidumbre\nVSWR Out"),
            ("limite_vswr", "Límite\nVSWR"),
            ("perdida", "Pérdida de\ninserción Fwd"),
            ("u_perdida", "Incertidumbre\npérdida Fwd"),
            ("perdida_rev", "Pérdida de\ninserción Rev"),
            ("u_perdida_rev", "Incertidumbre\npérdida Rev"),
            ("limite_perdida", "Límite\npérdida de\ninserción"),
            ("retardo", "Desfase de\ngrupo"),
            ("u_retardo", "Incertidumbre\ndesfase de\ngrupo"),
        ),
    ),
    "secundaria": (
        "Líneas secundarias",
        "<b>Líneas secundarias</b> · acoplamiento Fwd y Rev y directividad (aislamiento − acoplamiento Rev; no se mide)",
        (
            ("frecuencia", "Frecuencia"),
            ("cpl_fwd", "Acoplamiento\nFwd"),
            ("u_cpl_fwd", "Incertidumbre\nacoplamiento\nFwd"),
            ("cpl_rev", "Acoplamiento\nRev"),
            ("u_cpl_rev", "Incertidumbre\nacoplamiento\nRev"),
            ("limite_acoplamiento", "Límite\nacoplamiento"),
            ("directividad", "Directividad"),
            ("u_directividad", "Incertidumbre\ndirectividad"),
            ("limite_directividad", "Límite\ndirectividad"),
        ),
    ),
}
ATTENUATOR_COLUMNS = (  # 0.19: the attenuation in positive dB and its window; the group delay, a characterization
    ("frecuencia", "Frecuencia"),
    ("vswr", "VSWR\npuerto {port}"),
    ("u_vswr", "Incertidumbre\nVSWR"),
    ("limite_vswr", "Límite\nVSWR"),
    ("atenuacion", "Atenuación\n{direction} (dB)"),
    ("u_atenuacion", "Incertidumbre\natenuación (dB)"),
    ("limite_atenuacion", "Límite\natenuación (dB)"),
    ("retardo", "Desfase de\ngrupo (ns)\ncaracterización"),
    ("u_retardo", "Incertidumbre\ndesfase de\ngrupo (ns)"),
)
ATTENUATOR_TABLES = {
    key: (
        name,
        f"<b>{name}</b> · VSWR del puerto {port}, atenuación de {'S21' if port == 1 else 'S12'} y, si la plantilla lo pide, desfase de grupo (caracterización, sin límite)",
        tuple((column, header.format(port=port, direction=name)) for column, header in ATTENUATOR_COLUMNS),
    )
    for key, (name, port, _text) in DIRECTIONS.items()
}
PROBE_COLUMNS = (  # a current probe (0.21): the insertion loss and the factor, linear and in dB
    ("frecuencia", "Frecuencia"),
    ("perdida", "Pérdida de\ninserción\n{direction} (dB)"),
    ("u_perdida", "Incertidumbre\npérdida de\ninserción (dB)"),
    ("limite_perdida", "Límites\npérdida de\ninserción (dB)"),
    ("factor", "{factor}\n({unit})"),
    ("u_factor", "Incertidumbre\n({unit})"),
    ("limite_factor", "Límites\n({unit})"),
    ("factor_db", "{factor}\n({unit_db})"),
    ("u_factor_db", "Incertidumbre\n({unit_db})"),
    ("limite_factor_db", "Límites\n({unit_db})"),
)
JIG_COLUMNS = (  # a JIG (0.21): the VSWR of the port and the insertion loss of its thru
    ("frecuencia", "Frecuencia"),
    ("vswr", "VSWR\npuerto {port}"),
    ("u_vswr", "Incertidumbre\nVSWR"),
    ("limite_vswr", "Límite\nVSWR"),
    ("perdida", "Pérdida de\ninserción\n{direction} (dB)"),
    ("u_perdida", "Incertidumbre\npérdida de\ninserción (dB)"),
    ("limite_perdida", "Límite\npérdida de\ninserción (dB)"),
)
JIG_TABLES = {
    key: (name, f"<b>{name}</b> · VSWR del puerto {port} y pérdida de inserción de {'S21' if port == 1 else 'S12'}", tuple((column, header.format(port=port, direction=name)) for column, header in JIG_COLUMNS))
    for key, (name, port, _text) in DIRECTIONS.items()
}


def _lower_first(text: str) -> str:
    """«factor V/I» in a sentence: only its first letter in lower case."""
    return text[:1].lower() + text[1:]


def probe_tables_layout(factor: str, unit: str, unit_db: str) -> dict:
    """The tables of a current probe with its factor (V/I: the only one since 0.22) and its units."""
    return {
        key: (
            name,
            f"<b>{name}</b> · pérdida de inserción de {'S21' if port == 1 else 'S12'} y {_lower_first(factor)}, en lineal y en dB",
            tuple((column, header.format(direction=name, factor=factor, unit=unit, unit_db=unit_db)) for column, header in PROBE_COLUMNS),
        )
        for key, (name, port, _text) in DIRECTIONS.items()
    }


ROW_HEIGHT = 24


ANTENNA_TABLES = {
    "factor": (
        "factor",
        "Tabla — Factor de antena de la antena calibrada",
        (("f", "Frecuencia"), ("af", "F_a"), ("u", "U (dB)"), ("esp", "F_a declarado"), ("lim", "Límites"), ("g", "Ganancia (dBi)"), ("vswr", "VSWR")),
    ),
    "presupuesto": (
        "presupuesto",
        "Tabla — Presupuesto de incertidumbre del factor de antena",
        (("fuente", "Fuente"), ("actua", "Actúa en"), ("entrada", "Entrada"), ("derivacion", "Derivación"), ("c", "Coef."), ("u1", "u_i 1"), ("u2", "u_i 2"), ("u3", "u_i 3")),
    ),
}


LISN_IMPEDANCE_COLUMNS = (
    ("f", "Frecuencia"), ("z", "|Z| (Ω)"), ("uz", "Incertidumbre\n|Z| (Ω)"), ("limz", "Límites\n|Z| (Ω)"),
    ("fase", "Fase (°)"), ("ufase", "Incertidumbre\nfase (°)"), ("limfase", "Límites\nfase (°)"),
)  # fmt: skip
LISN_DIVISION_COLUMNS = (
    ("f", "Frecuencia"), ("fdt", "Factor de\ndivisión (dB)"), ("ufdt", "Incertidumbre\n(dB)"), ("fdtnom", "Nominal de\nla red (dB)"),
    ("aisl", "Aislamiento\n(dB)"), ("uaisl", "Incertidumbre\n(dB)"), ("limaisl", "FD + A\n(dB)"),
)  # fmt: skip


def lisn_tables_layout(impedance: list[dict], division: list[dict]) -> dict:
    """A LISN (0.24): a table per line (and state of the mains terminal) of the impedance and one per line of the
    division factor and the isolation, as the certificate."""
    layout = {}
    for table in impedance:
        key = f"z_{table['linea']}_{table['red']}"
        layout[key] = (table["titulo"], f"<b>Tabla {table['numero']}</b> — {table['titulo']}", LISN_IMPEDANCE_COLUMNS)
    for table in division:
        key = f"fdt_{table['linea']}"
        columns = LISN_DIVISION_COLUMNS if table.get("aislamiento", True) else LISN_DIVISION_COLUMNS[:4]  # without the isolation
        layout[key] = (table["titulo"], f"<b>Tabla {table['numero']}</b> — {table['titulo']}", columns)
    return layout


class ReportTablesView(QWidget):
    """The tables of the certificate of a test at its frequencies, one under the other (a cable or a coupler)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        top = QHBoxLayout()
        self.note = QLabel()
        self.note.setObjectName("pageSubtitle")
        self.note.setWordWrap(True)
        self.copy_button = QPushButton(icon("duplicar", style.PRIMARY.name()), "Copiar tablas")
        self.copy_button.setToolTip("Copia las dos tablas, separadas por tabuladores, para pegarlas en Excel")
        self.copy_button.clicked.connect(self.copy)
        top.addWidget(self.note, 1)
        top.addWidget(self.copy_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)
        content = QWidget()
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.titles: dict[str, QLabel] = {}
        self.tables: dict[str, QTableWidget] = {}
        self.layout_kind = ""
        self.columns: dict[str, tuple[tuple[str, str], ...]] = {}
        self.names: dict[str, str] = {}
        self._build(CABLE_TABLES, "cable")
        self.content_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        self.clear("Las tablas Fwd y Rev aparecen al terminar la medida")

    def _build(self, tables: dict, kind: str) -> None:
        """The tables of a cable or of a coupler (rebuilt when the kind of test changes)."""
        if kind == self.layout_kind:
            return
        for widget in [*self.titles.values(), *self.tables.values()]:
            self.content_layout.removeWidget(widget)
            widget.hide()  # until it is deleted (later, in the event loop)
            widget.deleteLater()
        self.titles, self.tables, self.columns, self.names = {}, {}, {}, {}
        for index, (key, (name, text, columns)) in enumerate(tables.items()):
            title = QLabel(text)
            table = style.make_table([header for _key, header in columns])
            table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
            table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectItems)
            table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            table.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
            header = table.horizontalHeader()
            header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
            header.setMinimumSectionSize(90)
            if kind.startswith(("sonda", "lisn")) or kind == "antena":  # windows, «+U / −U», sources of a budget: as wide as their contents
                header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
                header.setStretchLastSection(True)
            else:
                header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.content_layout.insertWidget(2 * index, title)
            self.content_layout.insertWidget(2 * index + 1, table)
            self.titles[key], self.tables[key], self.columns[key], self.names[key] = title, table, columns, name
            self._fit(table)
        self.layout_kind = kind

    def clear(self, message: str) -> None:
        self.note.setText(message)
        for table in self.tables.values():
            table.setRowCount(0)
            self._fit(table)
        self.copy_button.setEnabled(False)

    def show_record(self, library: Library, record: TestRecord) -> bool:
        """Fill the tables from the test; a message instead if it has no measurement to give them."""
        if record.algorithm == "vna_acoplador":
            return self._show_coupler(library, record)
        if record.is_antenna:
            return self._show_antenna(library, record)
        if record.is_lisn:
            return self._show_lisn(library, record)
        if record.is_attenuator:
            return self._show_attenuator(library, record)
        if record.is_probe:
            return self._show_probe(library, record)
        if record.is_jig:
            return self._show_jig(library, record)
        self._build(CABLE_TABLES, "cable")
        try:
            tables = report_tables(library, record)
        except ReportError as exc:
            self.clear(str(exc))
            return False
        if isinstance(tables.settings.frequencies, list):
            source = f"{len(tables.nominal)} frecuencias de la lista del informe"
        else:
            spacing = "logarítmicamente" if tables.logarithmic else "igualmente"
            span = f"{format_frequency(tables.span.start)} a {format_frequency(tables.span.stop)}"
            source = f"{len(tables.nominal)} frecuencias {spacing} espaciadas de {span}"
        notes = [
            f"Las tablas del certificado: {source}, con los valores del punto medido más cercano.",
            f"VSWR y desfase de grupo suavizados al 1 %; la pérdida de inserción y las incertidumbres (k = {tables.k:g}) son las del punto.",
        ]
        if not tables.uncertainty:
            notes.append("El ensayo no tiene incertidumbre calculada.")
        elif record.uncertainty.get("estado") == "pendiente":
            notes.append("Incertidumbre pendiente: sin la componente de temperatura hasta cargar las condiciones ambientales.")
        if tables.spec is None:
            notes.append("Sin límites: el modelo del cable no tiene especificación por fórmula.")
        self.note.setText(" ".join(notes))
        for key, table in self.tables.items():
            self._fill(key, tables.rows.get(key, []))
        self.copy_button.setEnabled(True)
        return True

    def _show_lisn(self, library: Library, record: TestRecord) -> bool:
        """A LISN (0.24): the impedance of each line and its division factor and isolation, as the certificate."""
        from calelektra.procedures.lisn_report import lisn_tables

        try:
            tables = lisn_tables(library, record)
        except ReportError as exc:
            self._build(CABLE_TABLES, "cable")
            self.clear(str(exc))
            return False
        layout = lisn_tables_layout(tables.impedance, tables.division)
        self._build(layout, "lisn:" + ",".join(layout))
        spacing = "logarítmicamente" if tables.logarithmic else "igualmente"
        notes = [
            f"Las tablas del certificado: {len(tables.nominal)} frecuencias {spacing} espaciadas de {format_frequency(tables.span.start)} a "
            f"{format_frequency(tables.span.stop)}, con los valores del punto medido más cercano; U con k = {tables.k:g}.",
        ]
        if not record.uncertainty:
            notes.append("El ensayo no tiene incertidumbre calculada.")
        elif record.uncertainty.get("estado") == "pendiente":
            notes.append("Incertidumbre pendiente: sin la componente de temperatura hasta cargar las condiciones ambientales.")
        if not tables.results.spec.evaluable:
            notes.append("Sin límites: la LISN no tiene tolerancias.")
        self.note.setText(" ".join(notes))
        for table in tables.impedance:
            self._fill(f"z_{table['linea']}_{table['red']}", table["filas"])
        for table in tables.division:
            self._fill(f"fdt_{table['linea']}", table["filas"])
        self.copy_button.setEnabled(True)
        return True

    def _show_antenna(self, library: Library, record: TestRecord) -> bool:
        """An antenna (0.23): its factor with U, gain and VSWR, and the uncertainty budget at three frequencies."""
        from calelektra.procedures.antenna_report import antenna_tables

        self._build(ANTENNA_TABLES, "antena")
        try:
            tables = antenna_tables(library, record)
        except ReportError as exc:
            self.clear(str(exc))
            return False
        results = tables.results
        spacing = "logarítmicamente" if tables.logarithmic else "igualmente"
        notes = [
            f"Las tablas del certificado: {len(tables.nominal)} frecuencias {spacing} espaciadas de {format_frequency(tables.span.start)} a "
            f"{format_frequency(tables.span.stop)}, con los valores del punto medido más cercano.",
            f"{results.settings.method_name} ({results.settings.standard_name}); factor en {results.unit}, U con k = {tables.k:g}.",
            "Presupuesto (en el registro del ensayo, no en el certificado): la contribución u_i de cada fuente al factor de antena (ya multiplicada por su coeficiente), a tres frecuencias.",
        ]
        if record.uncertainty.get("estado") == "pendiente":
            notes.append("Incertidumbre del VNA pendiente: sin la componente de temperatura hasta cargar las condiciones ambientales.")
        if results.spec is not None:
            notes.append(f"Límites: {results.spec.source_text()} {results.spec.tolerance_text()}; resultado {record.verdict or '—'}.")
        else:
            notes.append("Ni el EUT ni su modelo tienen especificación del factor de antena: sin límites.")
        self.note.setText(" ".join(notes))
        table = self.tables["factor"]
        headers = [header for _key, header in self.columns["factor"]]
        headers[1] = f"F_a ({results.unit})"
        headers[3] = f"F_a {results.spec.adjective if results.spec is not None else 'declarado'} ({results.unit})"
        table.setHorizontalHeaderLabels(headers)
        for column, (name, _header) in enumerate(self.columns["factor"]):
            hidden = (name == "g" and results.gain is None) or (name == "vswr" and results.vswr is None) or (name in ("esp", "lim") and results.spec is None)
            table.setColumnHidden(column, hidden)
        self._fill("factor", tables.rows["factor"])
        budget = self.tables["presupuesto"]
        headers = [header for _key, header in self.columns["presupuesto"]]
        f = results.frequencies
        for n, value in enumerate(tables.budget_frequencies, start=1):
            headers[-4 + n] = f"u_i (dB) a {format_frequency(f[int(np.argmin(np.abs(f - value)))])}"
        budget.setHorizontalHeaderLabels(headers)
        self._fill("presupuesto", tables.rows["presupuesto"])
        self.copy_button.setEnabled(True)
        return True

    def _show_attenuator(self, library: Library, record: TestRecord) -> bool:
        from calelektra.procedures.attenuator_report import attenuator_tables

        self._build(ATTENUATOR_TABLES, "atenuador")
        try:
            tables = attenuator_tables(library, record)
        except ReportError as exc:
            self.clear(str(exc))
            return False
        spacing = "logarítmicamente" if tables.logarithmic else "igualmente"
        notes = [
            f"Las tablas del certificado: {len(tables.nominal)} frecuencias {spacing} espaciadas en el rango de uso "
            f"({format_frequency(tables.span.start)} a {format_frequency(tables.span.stop)}), con los valores del punto medido más cercano.",
            f"VSWR y desfase de grupo suavizados al 1 %; la atenuación y las incertidumbres (k = {tables.k:g}) son las del punto.",
        ]
        if tables.results.temperature_u is not None:
            notes.append(f"La incertidumbre de la atenuación incluye la de la temperatura (± {tables.results.temperature_u:.3f} dB).")
        if not tables.delay:
            notes.append("El desfase de grupo no se caracteriza (la plantilla de ensayo no lo pide).")
        if not tables.results.has_uncertainty:
            notes.append("El ensayo no tiene incertidumbre calculada.")
        if tables.results.spec is None:
            notes.append("Sin límites: el atenuador no tiene especificación.")
        self.note.setText(" ".join(notes))
        for key in self.tables:
            self._fill(key, tables.rows.get(key, []))
            for column, (name, _header) in enumerate(self.columns[key]):  # the group delay, only characterized
                self.tables[key].setColumnHidden(column, name in ("retardo", "u_retardo") and not tables.delay)
        self.copy_button.setEnabled(True)
        return True

    def _show_probe(self, library: Library, record: TestRecord) -> bool:
        """A current probe (0.21): the insertion loss and the factor of each direction (Rev, if the template asks for it)."""
        from calelektra.procedures.probe_report import probe_tables

        try:
            tables = probe_tables(library, record)
        except ReportError as exc:
            self._build(probe_tables_layout("Factor V/I", "V/A", "dB(V/A)"), "sonda")
            self.clear(str(exc))
            return False
        spec = tables.results.spec
        factor, unit, unit_db = (spec.factor_name, spec.factor_unit, spec.factor_db_unit) if spec is not None else ("Factor V/I", "V/A", "dB(V/A)")
        self._build(probe_tables_layout(factor, unit, unit_db), f"sonda {factor}")
        spacing = "logarítmicamente" if tables.logarithmic else "igualmente"
        notes = [
            f"Las tablas del certificado: {len(tables.nominal)} frecuencias {spacing} espaciadas en el rango de uso "
            f"({format_frequency(tables.span.start)} a {format_frequency(tables.span.stop)}), con los valores del punto medido más cercano.",
            f"El {_lower_first(factor)} sale de la pérdida de inserción con k = {spec.k:g}; su incertidumbre en lineal es asimétrica "
            f"(+U / −U) y en dB es la de la pérdida de inserción (k = {tables.k:g})." if spec is not None else "",
        ]
        if spec is not None and not spec.rev:
            notes.append("Solo Fwd: la plantilla de ensayo no pide el sentido Rev.")
        if not tables.results.has_uncertainty:
            notes.append("El ensayo no tiene incertidumbre calculada.")
        if spec is None or not spec.evaluable:
            notes.append("Sin límites: la sonda no tiene relación V/I nominal o tolerancia de aceptación.")
        self.note.setText(" ".join(note for note in notes if note))
        for key in self.tables:
            self._fill(key, tables.rows.get(key, []))
            shown = key == "fwd" or bool(tables.rows.get(key))  # Rev, only when the template asks for it
            self.titles[key].setVisible(shown)
            self.tables[key].setVisible(shown)
        self.copy_button.setEnabled(True)
        return True

    def _show_jig(self, library: Library, record: TestRecord) -> bool:
        """A JIG (0.21): the VSWR of each port and the insertion loss of its thru."""
        from calelektra.procedures.jig_report import jig_tables

        self._build(JIG_TABLES, "jig")
        try:
            tables = jig_tables(library, record)
        except ReportError as exc:
            self.clear(str(exc))
            return False
        spacing = "logarítmicamente" if tables.logarithmic else "igualmente"
        notes = [
            f"Las tablas del certificado: {len(tables.nominal)} frecuencias {spacing} espaciadas en el rango de uso "
            f"({format_frequency(tables.span.start)} a {format_frequency(tables.span.stop)}), con los valores del punto medido más cercano.",
            f"VSWR suavizado al 1 %; la pérdida de inserción y las incertidumbres (k = {tables.k:g}) son las del punto.",
        ]
        if not tables.results.has_uncertainty:
            notes.append("El ensayo no tiene incertidumbre calculada.")
        if tables.results.spec is None:
            notes.append("Sin límites: el JIG no tiene especificación.")
        self.note.setText(" ".join(notes))
        for key in self.tables:
            self._fill(key, tables.rows.get(key, []))
        self.copy_button.setEnabled(True)
        return True

    def _show_coupler(self, library: Library, record: TestRecord) -> bool:
        from calelektra.procedures.coupler_report import coupler_tables

        self._build(COUPLER_TABLES, "acoplador")
        try:
            tables = coupler_tables(library, record)
        except ReportError as exc:
            self.clear(str(exc))
            return False
        spacing = "logarítmicamente" if tables.logarithmic else "igualmente"
        notes = [
            f"Las tablas del certificado: {len(tables.nominal)} frecuencias {spacing} espaciadas en el rango de uso "
            f"({format_frequency(tables.span.start)} a {format_frequency(tables.span.stop)}), con los valores del punto medido más cercano.",
            f"VSWR suavizado al 1 %; las incertidumbres son expandidas (k = {tables.k:g}); N/A: sin incertidumbre (nivel fuera del fichero del VNA).",
        ]
        if not tables.results.has_uncertainty:
            notes.append("El ensayo no tiene incertidumbre calculada.")
        if tables.results.spec is None:
            notes.append("Sin límites: el acoplador no tiene especificación.")
        self.note.setText(" ".join(notes))
        self._fill("principal", tables.main)
        self._fill("secundaria", tables.secondary)
        self.copy_button.setEnabled(True)
        return True

    def _fill(self, key: str, rows: list[dict[str, str]]) -> None:
        table, columns = self.tables[key], self.columns[key]
        table.setRowCount(0)
        for row in rows:
            index = table.rowCount()
            table.insertRow(index)
            failed = row.get("pasa") == "FALLA"
            tip = f"Punto medido: {row.get('frecuencia_medida', '')}"
            if failed:
                tip += ". Fuera de un límite (con el valor del punto, sin suavizar)"
            for column, (name, _header) in enumerate(columns):
                item = QTableWidgetItem(row.get(name, ""))
                item.setTextAlignment((Qt.AlignmentFlag.AlignRight if column else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter)
                if failed:
                    item.setForeground(style.ERROR)
                item.setToolTip(tip)
                table.setItem(index, column, item)
        self._fit(table)

    @staticmethod
    def _fit(table: QTableWidget) -> None:
        """All the rows visible: the page scrolls, not the table."""
        height = table.horizontalHeader().sizeHint().height() + ROW_HEIGHT * max(table.rowCount(), 1)
        table.setFixedHeight(height + 2 * table.frameWidth() + table.horizontalScrollBar().sizeHint().height())

    def text(self) -> str:
        """Both tables as tab-separated text, each with its title."""
        blocks = []
        for key, table in self.tables.items():
            name = self.names[key]
            columns = [column for column in range(table.columnCount()) if not table.isColumnHidden(column)]  # as shown
            headers = [table.horizontalHeaderItem(column).text().replace("\n", " ") for column in columns]
            lines = [name, "\t".join(headers)]
            for row in range(table.rowCount()):
                lines.append("\t".join(table.item(row, column).text() if table.item(row, column) else "" for column in columns))
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text())
