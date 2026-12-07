"""Calibration certificate of a test, a cable or a directional coupler (``procedures/report.py``): reference, date and file."""

from __future__ import annotations

import html
from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, QSettings, Qt, QUrl
from PySide6.QtGui import QCursor, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from calelektra.catalog.library import Library
from calelektra.gui import style
from calelektra.gui.icons import icon
from calelektra.gui.test_common import SETTINGS, load_conditions, notify
from calelektra.procedures.record import TestRecord
from calelektra.procedures.report import (
    ReportError,
    certificate_problem,
    default_certificate_path,
    generate_certificate,
    prepare_certificate,
)


class CertificateDialog(QDialog):
    """Reference, date of the report and file of the certificate, with what is missing in the data of the test."""

    def __init__(self, library: Library, record: TestRecord, parent: QWidget | None = None):
        super().__init__(parent)
        self.library = library
        self.record = record
        self.saved: Path | None = None
        self.conditions_loaded = False  # the record changed: loaded from the dialog
        self.certificate = prepare_certificate(library, record)  # ReportError if the test cannot give one
        self.setWindowTitle("Certificado de calibración")
        self.resize(640, 420)
        layout = QVBoxLayout(self)
        context = self.certificate.context
        layout.addWidget(
            style.PageHeader(
                "Certificado de calibración",
                f"{context['eut']['instrumento']} · {context['eut']['referencia']} · resultado {context['resultado_final']}",
            )
        )
        form = QFormLayout()
        self.service = library.service_of_record(record)
        self.reference = QLineEdit(self.certificate.reference)
        self.reference.setToolTip(
            "«Ref.» del encabezado y título del documento: la referencia del servicio"
            if self.service is not None
            else "«Ref.» del encabezado y título del documento (por defecto: referencia del EUT_año_mes)"
        )
        self.report_date = QDateEdit(QDate.currentDate())
        self.report_date.setCalendarPopup(True)
        self.report_date.setDisplayFormat("dd/MM/yyyy")
        self.path = QLineEdit(str(default_certificate_path(record, self.certificate.reference, self.service)))
        self._path_edited = False
        self.path.textEdited.connect(self._path_changed)
        browse = QPushButton("Examinar…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        form.addRow("Referencia", self.reference)
        if self.service is not None:
            version = self.service.next_version()
            issued = f" (el servicio ya tiene {len(self.service.reports)})" if self.service.reports else ""
            self.version = QLabel(f"Versión {version} del informe{issued} · servicio {self.service.reference}, {self.service.status_name.lower()}")
            form.addRow("Versión", self.version)
        form.addRow("Fecha del informe", self.report_date)
        form.addRow("Fichero", row)
        tables = "línea principal y líneas secundarias" if "principal" in context else "Fwd y Rev"
        rows = len(context.get("principal") or context.get("fwd") or [])
        form.addRow("Plantilla", QLabel(f"{self.certificate.template.name} · {rows} frecuencias por tabla ({tables})"))
        layout.addLayout(form)
        self.reference.textChanged.connect(self._reference_changed)
        # the ambient conditions come from the workbook of the TPH probe, the one that completes the uncertainty
        self.conditions_button = QPushButton(icon("condiciones", style.PRIMARY.name()), "Cargar el Excel de la sonda TPH…")
        self.conditions_button.setToolTip(
            "Las condiciones ambientales (mínimo y máximo durante el ensayo) se calculan del .xlsx de la sonda, "
            "el mismo con el que se completa la incertidumbre"
        )
        self.conditions_button.clicked.connect(lambda: self.load_conditions())
        self.warnings = QLabel()
        self.warnings.setWordWrap(True)
        layout.addWidget(self.conditions_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.warnings, 1)
        self._show_warnings()
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        generate = QPushButton("Generar")
        generate.setObjectName("primary")
        generate.setDefault(True)
        generate.clicked.connect(self.generate)
        buttons.addWidget(cancel)
        buttons.addWidget(generate)
        layout.addLayout(buttons)

    def _show_warnings(self) -> None:
        self.conditions_button.setVisible(self.record.conditions.get("estado") != "cargadas")
        if self.certificate.warnings:
            items = "".join(f"<li>{html.escape(text)}</li>" for text in self.certificate.warnings)
            self.warnings.setText(f"<b>Avisos</b><ul style='margin-left:-20px'>{items}</ul>")
            self.warnings.setStyleSheet(f"color: {style.WARNING.name()};")
        else:
            self.warnings.setText("Todos los datos del certificado están en el ensayo y en la biblioteca.")
            self.warnings.setStyleSheet("")

    def load_conditions(self, path: str | Path | None = None) -> bool:
        """Ambient conditions and complete uncertainty of the test from the workbook of the TPH probe."""
        if not load_conditions(self, self.library, self.record, path):
            return False
        self.conditions_loaded = True
        self.certificate = prepare_certificate(self.library, self.record, self.reference.text())
        self._show_warnings()
        return True

    def _path_changed(self) -> None:
        self._path_edited = True

    def _reference_changed(self, text: str) -> None:
        if not self._path_edited:
            self.path.setText(str(default_certificate_path(self.record, text.strip() or self.certificate.reference, self.service)))

    def _browse(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(self, "Certificado de calibración", self.path.text(), "Documento de Word (*.docx)")
        if filename:
            self.path.setText(filename if filename.lower().endswith(".docx") else f"{filename}.docx")
            self._path_edited = True

    def generate(self) -> Path | None:
        selected = self.report_date.date()
        QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))  # the charts take a few seconds
        try:
            path, certificate = generate_certificate(
                self.library,
                self.record,
                Path(self.path.text().strip()),
                reference=self.reference.text(),
                report_date=date(selected.year(), selected.month(), selected.day()),
            )
        except (ReportError, OSError) as exc:
            QMessageBox.warning(self, "Certificado de calibración", str(exc))
            return None
        finally:
            QApplication.restoreOverrideCursor()
        self.certificate = certificate
        self.saved = path
        QSettings(*SETTINGS).setValue("carpeta_certificados", str(path.parent))
        self.accept()
        return path


def make_certificate(parent: QWidget, library: Library, record: TestRecord, path: str | Path | None = None) -> Path | None:
    """The certificate of a test: from the dialog or, with ``path``, directly with the defaults.

    The dialog can load the ambient conditions (the record changes even if the certificate is not made).
    """
    problem = certificate_problem(record)
    if problem:
        notify(parent, "Certificado de calibración", problem, warning=True)
        return None
    try:
        if path is not None:
            QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
            try:
                saved, certificate = generate_certificate(library, record, Path(path))
            finally:
                QApplication.restoreOverrideCursor()
            warnings = certificate.warnings
        else:
            dialog = CertificateDialog(library, record, parent)
            if dialog.exec() != QDialog.DialogCode.Accepted or dialog.saved is None:
                return None
            saved, warnings = dialog.saved, dialog.certificate.warnings
    except ReportError as exc:
        notify(parent, "Certificado de calibración", str(exc), warning=True)
        return None
    text = f"Certificado guardado en {saved}."
    if warnings:
        text += "\n\nRevíselo antes de emitirlo:\n" + "\n".join(f"• {warning}" for warning in warnings)
    box = notify(parent, "Certificado de calibración", text, warning=bool(warnings))
    opener = box.addButton("Abrir", QMessageBox.ButtonRole.ActionRole)
    opener.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(saved))))
    return saved
