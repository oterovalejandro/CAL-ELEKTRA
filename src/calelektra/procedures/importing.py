"""Import of measurement files: post-processing of measurements made elsewhere (``docs/17``).

Once the hardware setup and the test template are defined, the measurements of the EUT can come from
Touchstone files (measured with the VNA of the setup by other software, or earlier) instead of the VNA.
The import is a test like the others: it creates the record of the test and runs the same post-processing
as a measurement,

    validación → importación de las medidas → incertidumbre → evaluación pasa / falla → exportación → cierre

so a cable (``vna_2_puertos`` and ``vna_transmision``), a directional coupler (``vna_acoplador``, one
file per pair of ports), a LISN or another impedance (``vna_1_puerto``) and a current probe
(``vna_sonda_corriente``: the probe in its JIG and, optional, the JIG without probe, its check) get their
uncertainty, pass / fail, result files, tables and certificate as if they had been measured. What the files
cannot say is declared by the template and its setup, and the record says so:

* the frequencies are those of the files (a warning if they are not those of the hardware setup); the
  IFBW, power and averaging of the record are those of the template;
* the calibration is that of the setup (method, kit, planes), declared: CAL-ELEKTRA did not make it, and
  there is no verification (with a probe, neither the thru with the JIG);
* the VNA is that of the setup (its uncertainty file); the identification in the comments of the file
  (``*IDN?`` of the instrument, as R&S and Keysight write it) is kept and compared with it;
* the time of the measurement (start and end of the test, for the ambient conditions of the TPH probe
  and the date of the certificate) is that of the files (the «Created» or «Date» comment, otherwise the
  modification time) or the one given by the operator; the calibration dates of the equipment are checked
  on that day;
* the files are kept with the test (``importados/``) with their SHA-256.

The traces taken are those of the algorithm (as a measurement reads them): an ``.s2p`` gives the four of a
2-port test or S21 of a transmission test; for 1 port an ``.s1p``, or the reflection at the VNA port of the
setup from a file of more ports. The reference impedance of the files must be that of the VNA.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from calelektra.catalog.library import Library
from calelektra.core.issues import Issue, Severity, has_errors
from calelektra.core.touchstone import Touchstone, TouchstoneError, read_touchstone
from calelektra.core.units import format_frequency
from calelektra.procedures.coupler import pair_name
from calelektra.antennas.settings import MEASUREMENT_PLANS
from calelektra.lisn.settings import measurement_of
from calelektra.procedures.antenna import antenna_file_suffix
from calelektra.procedures.engine import (
    IMPORT_STEPS,
    AutoOperator,
    PlannedMeasurement,
    ProcedureRunner,
    RunListener,
    RunPlan,
    StepError,
)
from calelektra.procedures.model import TRACES, ProcedureTemplate

IMPORT_ALGORITHMS = ("vna_2_puertos", "vna_transmision", "vna_acoplador", "vna_1_puerto", "vna_sonda_corriente", "vna_antena", "vna_lisn")
JIG_FILE = "JIG"  # a current probe: the file of its JIG without probe (optional), the check of the JIG
OPTIONAL_FILES = (JIG_FILE,)
IMPORT_FOLDER = "importados"
FILE_PATTERNS = ("*.s1p", "*.s2p", "*.s3p", "*.s4p")
TIME_ORIGINS = {
    "operador": "indicada por el operador",
    "ficheros": "de los ficheros (comentario de fecha)",
    "modificacion": "fecha de modificación de los ficheros",
}
DECLARED_NOTE = "declarada por la plantilla y su hardware setup (medida importada: CAL-ELEKTRA no la ha hecho)"

# «Rohde-Schwarz,ZNB43-2Port,1334333092101683,4.21»: the answer to *IDN? (manufacturer, model, serial, firmware)
_IDN = re.compile(r"^\s*([A-Za-z][^,]*),\s*([^,]+),\s*([^,]*),\s*([^,]*)$")
# «Created: UTC 09/15/2026, 11:47:42 AM» (R&S), «Date: Monday, September 15, 2026 11:47:42» (Keysight),
# «Fecha: 2026-09-15 11:47:42» (the result files of CAL-ELEKTRA)
_DATE = re.compile(r"^\s*(?:created|date|fecha)\s*:\s*(?P<utc>UTC\s+)?(?P<text>.+?)\s*$", re.IGNORECASE)
_DATE_FORMATS = (
    "%m/%d/%Y, %I:%M:%S %p",
    "%m/%d/%Y %I:%M:%S %p",
    "%m/%d/%Y, %H:%M:%S",
    "%m/%d/%Y %H:%M:%S",
    "%A, %B %d, %Y %H:%M:%S",
    "%B %d, %Y %H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
)


# ── files ──────────────────────────────────────────────────────────────────
def file_identification(comments: Iterable[str]) -> str | None:
    """The identification of the instrument written in the comments of a Touchstone file (its ``*IDN?``)."""
    for comment in comments:
        text = comment.strip()
        if text.lower().startswith(("vna:", "instrumento:")):  # the result files of CAL-ELEKTRA
            return text.partition(":")[2].strip() or None
        if _IDN.match(text) and not text.lower().startswith(("freq", "frecuencia")):
            return text
    return None


def file_simulated(comments: Iterable[str]) -> bool:
    """A result file of CAL-ELEKTRA with simulated data (measured with the simulated VNA)."""
    return any("DATOS SIMULADOS" in comment.upper() for comment in comments)


def file_created(comments: Iterable[str]) -> datetime | None:
    """When the file was written, from its comments (local time; ``UTC`` dates are converted)."""
    for comment in comments:
        match = _DATE.match(comment)
        if not match:
            continue
        text = match["text"].strip()
        for pattern in _DATE_FORMATS:
            try:
                value = datetime.strptime(text, pattern)
            except ValueError:
                continue
            if match["utc"]:
                value = value.replace(tzinfo=UTC).astimezone().replace(tzinfo=None)
            return value
    return None


@dataclass
class MeasurementFile:
    """A measurement file to import: its data, the instrument that wrote it and when."""

    path: Path
    data: Touchstone
    identification: str | None
    created: datetime | None  # from its comments
    sha256: str
    simulated: bool = False  # simulated data (a result file of CAL-ELEKTRA with the simulated VNA)

    @property
    def time(self) -> datetime:
        """Time of the measurement: that of its comments, otherwise the modification of the file."""
        if self.created is not None:
            return self.created
        return datetime.fromtimestamp(self.path.stat().st_mtime).replace(microsecond=0)

    @property
    def time_origin(self) -> str:
        return "ficheros" if self.created is not None else "modificacion"

    def describe(self) -> str:
        f = self.data.frequencies
        text = f"{self.data.n_ports} puerto{'s' if self.data.n_ports > 1 else ''}, {len(f)} puntos, {format_frequency(f[0])} – {format_frequency(f[-1])}"
        if self.data.reference_impedance != 50.0:
            text += f", {self.data.reference_impedance:g} Ω"
        return text


def read_measurement_file(path: str | Path) -> MeasurementFile:
    """Read a Touchstone file to import (``TouchstoneError`` if it cannot be read)."""
    path = Path(path)
    data = read_touchstone(path)
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise TouchstoneError(f"No se puede leer {path}: {exc}") from exc
    return MeasurementFile(path, data, file_identification(data.comments), file_created(data.comments), digest, file_simulated(data.comments))


def measurement_times(files: Iterable[MeasurementFile], given: datetime | None = None) -> tuple[datetime, datetime, str]:
    """Start and end of the measurements and where they come from (``TIME_ORIGINS``).

    From the files: the first and the last. A start given by the operator keeps the span of the files.
    """
    files = list(files)
    times = sorted(f.time for f in files)
    span = times[-1] - times[0] if times else timedelta(0)
    if given is not None:
        given = given.replace(microsecond=0)
        return given, given + span, "operador"
    if not times:
        now = datetime.now().replace(microsecond=0)
        return now, now, "operador"
    origin = "ficheros" if all(f.created is not None for f in files) else "modificacion"
    return times[0], times[-1], origin


# ── which file is which measurement ────────────────────────────────────────
_PORT_WORDS = (
    ("Coupl. Fwd", r"(?:coupl\w*|cpl|acopl\w*|coup)\s*(?:fwd|forward|directo|dir)|cfwd|fwd"),
    ("Coupl. Rev", r"(?:coupl\w*|cpl|acopl\w*|coup)\s*(?:rev|reverse|inverso|inv)|crev|rev"),
    ("In", r"in|input|entrada"),
    ("Out", r"out|output|salida"),
)


def ports_in_name(name: str) -> list[str]:
    """The ports of a coupler named in a file name, in their order («…_In-Coupl_Fwd.s2p» → In, Coupl. Fwd)."""
    text = " " + re.sub(r"[^0-9a-z]+", " ", Path(name).stem.lower()) + " "
    found: list[tuple[int, str]] = []
    taken = [False] * len(text)
    for port, pattern in _PORT_WORDS:
        for match in re.finditer(rf"(?<= )(?:{pattern})(?= )", text):
            if any(taken[match.start() : match.end()]):
                continue
            taken[match.start() : match.end()] = [True] * (match.end() - match.start())
            found.append((match.start(), port))
    ports: list[str] = []
    for _position, port in sorted(found):
        if not ports or ports[-1] != port:
            ports.append(port)
    return ports


def import_names(plan: RunPlan) -> list[str]:
    """The files of an import: one per measurement of the plan and, for a current probe, that of its JIG without probe
    (optional: without it the JIG is not checked)."""
    names = [measurement.name for measurement in plan.measurements]
    return names + [JIG_FILE] if plan.is_probe else names


ANTENNA_NAMES = {name for plan in MEASUREMENT_PLANS.values() for name, _tx, _rx in plan}


def _names_the_jig(path: Path) -> bool:
    """«…_jig.s2p», «JIG sin sonda.s2p»: the word «jig» in the name."""
    return re.search(r"(?:^|[^a-z])jig(?:[^a-z]|$)", path.stem.lower()) is not None


def assign_files(measurements: list[PlannedMeasurement] | list[str], paths: Iterable[str | Path]) -> dict[str, Path]:
    """Automatic assignment of files to the measurements of a test.

    One measurement («DUT»): the file, if there is only one. A current probe («DUT» and «JIG»): the file whose name
    says «jig» is that of the JIG without probe (as CAL-ELEKTRA exports it: «…_jig.s2p»), the other one that of the
    probe. The pairs of a coupler: by the names of their ports in the file names (the last two named, in order:
    «…_In-Out.s2p» is the pair In – Out).
    """
    names = [m.name if isinstance(m, PlannedMeasurement) else m for m in measurements]
    paths = [Path(p) for p in paths]
    if names == ["DUT"]:
        return {"DUT": paths[0]} if len(paths) == 1 else {}
    if names == ["DUT", JIG_FILE]:
        jig = [path for path in paths if _names_the_jig(path)]
        others = [path for path in paths if not _names_the_jig(path)]
        assigned = {JIG_FILE: jig[0]} if len(jig) == 1 else {}
        if len(others) == 1:
            assigned["DUT"] = others[0]
        return assigned
    assigned: dict[str, Path] = {}
    if names and all(measurement_of(name) is not None for name in names):  # a LISN (0.24): «…_L1_Zcc.s2p», «…_N_div.s2p»
        for path in paths:
            stem = _normalized(path.stem)
            matches = [
                (len(token), name)
                for name in names
                for token in {_normalized(measurement_of(name).suffix), _normalized(name)}  # type: ignore[union-attr]
                if token and stem.endswith(token) and name not in assigned
            ]
            if matches:
                assigned[max(matches)[1]] = path
        return assigned
    if names and all(name in ANTENNA_NAMES for name in names):  # an antenna (0.23): by the name of each measurement
        if len(names) == 1:
            return {names[0]: paths[0]} if len(paths) == 1 else {}
        for path in paths:
            stem = _normalized(path.stem)
            matches = [
                (len(token), name)
                for name in names
                for token in {_normalized(antenna_file_suffix(name)), _normalized(name)}
                if token and stem.endswith(token) and name not in assigned
            ]
            if matches:
                assigned[max(matches)[1]] = path
        return assigned
    for path in paths:
        ports = ports_in_name(path.name)
        if len(ports) < 2:
            continue
        name = pair_name(ports[-2], ports[-1])
        if name in names and name not in assigned:
            assigned[name] = path
    return assigned


# ── checks and data ────────────────────────────────────────────────────────
def _vna_reference(library: Library, plan: RunPlan) -> float:
    value = library.field(plan.vna, "impedancia_ref_ohm") if plan.vna is not None else None
    return float(value) if value is not None else 50.0


def _normalized(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.lower())


def _ports_of_file(plan: RunPlan, data: Touchstone) -> list[int] | None:
    """The ports of the file that give the measurement (0-based), or ``None`` if it does not have them."""
    ports = list(plan.ports)
    needed = 1 if plan.procedure.algorithm == "vna_1_puerto" or (plan.procedure.algorithm == "vna_lisn" and len(ports) == 1) else 2
    if data.n_ports == needed:
        return list(range(needed))
    if data.n_ports > needed and len(ports) == needed and max(ports) <= data.n_ports:
        return [p - 1 for p in ports]
    return None


def measurement_data(plan: RunPlan, data: Touchstone) -> np.ndarray:
    """The S matrix of the measurement from a file: the traces of the algorithm, the others NaN (as measured)."""
    ports = _ports_of_file(plan, data)
    if ports is None:
        raise StepError(f"«{data.path.name if data.path else 'fichero'}» no tiene los puertos de la medida")
    s = data.s[:, ports][:, :, ports]
    measured = np.full(s.shape, np.nan, dtype=complex)
    for name in TRACES[plan.procedure.algorithm]:
        i, j = int(name[1]) - 1, int(name[2]) - 1
        if i < s.shape[1] and j < s.shape[2]:  # a LISN with one path: only S11
            measured[:, i, j] = s[:, i, j]
    return measured


def file_issues(library: Library, plan: RunPlan, files: Mapping[str, MeasurementFile | None]) -> list[Issue]:
    """What prevents importing the files for the measurements of the plan (errors) and what to keep in mind."""
    issues: list[Issue] = []

    def error(message: str) -> None:
        issues.append(Issue(Severity.ERROR, "importacion", message))

    def warning(message: str) -> None:
        issues.append(Issue(Severity.WARNING, "importacion", message))

    algorithm = plan.procedure.algorithm
    if algorithm not in IMPORT_ALGORITHMS:
        error(f"El algoritmo «{algorithm}» no admite medidas importadas")
        return issues
    reference = _vna_reference(library, plan)
    first: MeasurementFile | None = None
    for measurement in plan.measurements:
        title = "" if measurement.name == "DUT" else f" de la medida {measurement.title}" if plan.is_lisn or plan.is_antenna else f" del par {measurement.title}"
        file = files.get(measurement.name)
        if file is None:
            error(f"Falta el fichero de la medida{title or ' del EUT'}")
            continue
        name = file.path.name
        if _ports_of_file(plan, file.data) is None:
            one = algorithm == "vna_1_puerto" or (algorithm == "vna_lisn" and len(plan.ports) == 1)
            needed = "un .s1p (o un fichero con el puerto " + str(plan.ports[0]) + " del VNA)" if one else "un .s2p"
            error(f"«{name}»{title} tiene {file.data.n_ports} puerto(s): la medida necesita {needed}")
            continue
        if abs(file.data.reference_impedance - reference) > 1e-9:
            error(f"«{name}» está referido a {file.data.reference_impedance:g} Ω y el VNA del setup mide con {reference:g} Ω")
        if first is None:
            first = file
        elif len(file.data.frequencies) != len(first.data.frequencies) or not np.allclose(file.data.frequencies, first.data.frequencies, rtol=1e-9, atol=1e-3):
            error(f"«{name}»{title} no tiene las frecuencias de «{first.path.name}»: todas las medidas del ensayo deben tener las mismas")
    if first is None:
        return issues
    f = first.data.frequencies
    plan_f = plan.frequency_plan
    if plan_f is not None and not same_frequencies(plan_f.frequencies, f):
        warning(
            f"Las frecuencias de los ficheros ({len(f)} puntos, {format_frequency(f[0])} – {format_frequency(f[-1])}) no son las del "
            f"hardware setup ({plan_f.describe()}): se postprocesan las de los ficheros"
        )
        if f[0] < plan_f.start * (1 - 1e-9) or f[-1] > plan_f.stop * (1 + 1e-9):
            warning(f"Los ficheros salen del rango de frecuencias del hardware setup ({plan_f.range})")
    if plan.is_probe:
        jig = files.get(JIG_FILE)
        if jig is None:
            warning("Sin el fichero del JIG sin sonda: no se comprueban su VSWR ni su thru (no habrá «_jig.s2p» ni comprobación del JIG)")
        elif jig.data.n_ports != 2:
            error(f"«{jig.path.name}» (JIG sin sonda) tiene {jig.data.n_ports} puerto(s): el JIG necesita un .s2p (sus extremos A y B)")
        elif abs(jig.data.reference_impedance - reference) > 1e-9:
            error(f"«{jig.path.name}» está referido a {jig.data.reference_impedance:g} Ω y el VNA del setup mide con {reference:g} Ω")
    given = [f for f in files.values() if f is not None]
    simulated = [f.path.name for f in given if f.simulated]
    if simulated:
        warning(f"{_names(simulated)} {'tiene' if len(simulated) == 1 else 'tienen'} datos simulados (VNA simulado de CAL-ELEKTRA): el ensayo será simulado")
    if plan.vna is not None:
        model = library.model_of(plan.vna)
        designation = _normalized(model.designation) if model is not None and model.designation else ""
        own = _normalized(plan.vna.serial_number or "")
        by_identification: dict[str, list[str]] = {}
        for file in given:
            if file.identification and not file.simulated:
                by_identification.setdefault(file.identification, []).append(file.path.name)
        for identification, names in by_identification.items():
            match = _IDN.match(identification)
            serial = _normalized(match.group(3)) if match else ""
            written = f"{_names(names)} lo{'s' if len(names) > 1 else ''} escribió"
            if designation and designation not in _normalized(identification):
                warning(f"{written} «{identification}» y el VNA del setup es «{plan.vna.id}» ({model.designation})")
            elif match and own and serial and own not in serial and serial not in own:
                warning(f"{written} el VNA nº {match.group(3).strip()} y el del setup («{plan.vna.id}») es el nº {plan.vna.serial_number}")
    return issues


def _names(names: list[str]) -> str:
    quoted = [f"«{name}»" for name in names]
    return quoted[0] if len(quoted) == 1 else ", ".join(quoted[:-1]) + " y " + quoted[-1]


def same_frequencies(a: np.ndarray, b: np.ndarray) -> bool:
    return len(a) == len(b) and bool(np.allclose(a, b, rtol=1e-9, atol=1e-3))


def sweep_mode(frequencies: np.ndarray) -> str:
    """Linear, logarithmic or a list of frequencies (steps equal within 2 %)."""
    f = np.asarray(frequencies, dtype=float)
    if len(f) < 3:
        return "lineal"
    steps = np.diff(f)
    if np.max(np.abs(steps - steps.mean())) <= 0.02 * steps.mean():
        return "lineal"
    if f[0] > 0:
        ratios = np.diff(np.log(f))
        if np.max(np.abs(ratios - ratios.mean())) <= 0.02 * ratios.mean():
            return "logaritmico"
    return "lista"


# ── the run ────────────────────────────────────────────────────────────────
class ImportRunner(ProcedureRunner):
    """Post-processing of measurement files with a test template: the record of a test, as if measured.

    ``files``: measurement name («DUT», or the pairs of a coupler: «In-Out»…) → Touchstone file;
    ``measured``: start of the measurement (default: from the files). The calibration dates of the
    equipment are checked on the day of the measurement (``today``, by default).
    """

    completed_text = "Medidas importadas y postprocesadas"

    def __init__(
        self,
        library: Library,
        procedure: ProcedureTemplate,
        files: Mapping[str, str | Path],
        measured: datetime | None = None,
        listener: RunListener | None = None,
        operator_name: str | None = None,
        today=None,
        folder: Path | None = None,
        name: str | None = None,
        setup=None,
        eut=None,
        service=None,
        repetition: dict | None = None,
    ):
        super().__init__(library, procedure, AutoOperator(), listener, operator_name, today, None, folder, name, setup, eut, service, repetition)
        self.sources = {key: Path(path) for key, path in files.items()}
        self.files: dict[str, MeasurementFile] = {}
        self.read_errors: dict[str, str] = {}
        for key, path in self.sources.items():
            try:
                self.files[key] = read_measurement_file(path)
            except TouchstoneError as exc:
                self.read_errors[key] = str(exc)
        self.start, self.end, self.time_origin = measurement_times(self.files.values(), measured)
        if self.today is None:
            self.today = self.start.date()

    def steps(self) -> list[str]:
        return list(IMPORT_STEPS)

    def _new_record(self):
        if not self.name:
            self.name = f"{self.eut_id or self.procedure.id} {self.start:%Y-%m-%d %H%M%S}"
        record = super()._new_record()
        record.started = self.start
        return record

    def _end_time(self) -> datetime:
        return self.end

    def _step_importacion(self) -> tuple[str, str]:
        assert self.plan is not None and self.result is not None
        plan, result, record = self.plan, self.result, self.result.record
        for key, message in self.read_errors.items():
            raise StepError(f"Medida {key.replace('-', ' – ')}: {message}")
        issues = file_issues(self.library, plan, self.files)
        for issue in issues:
            self._log(issue.message, "error" if issue.severity is Severity.ERROR else "aviso")
        if has_errors(issues):
            errors = [i.message for i in issues if i.severity is Severity.ERROR]
            raise StepError(errors[0] + (f" (y {len(errors) - 1} errores más)" if len(errors) > 1 else ""))
        entries: list[dict] = []
        used: dict[str, Path] = {}
        for measurement in plan.measurements:
            self._check_stop()
            file = self.files[measurement.name]
            s = measurement_data(plan, file.data)
            result.frequencies, result.data[measurement.name] = file.data.frequencies, s
            self.listener.data(measurement.name, file.data.frequencies, s)
            entry: dict = {
                "medida": measurement.name,
                "fichero": self._keep_import(file.path, measurement.name, used),
                "original": file.path.name,
                "sha256": file.sha256,
                "puertos": file.data.n_ports,
                "zr_ohm": file.data.reference_impedance,
                "puntos": len(file.data.frequencies),
            }
            if file.data.n_ports > len(_ports_of_file(plan, file.data) or []):
                entry["puertos_usados"] = [p + 1 for p in _ports_of_file(plan, file.data) or []]
            if file.identification:
                entry["identificacion"] = file.identification
            if file.created is not None:
                entry["creado"] = file.created.isoformat(timespec="seconds")
            if file.simulated:
                entry["simulado"] = True
            entries.append(entry)
            self._log(f"Medida {measurement.title}: «{file.path.name}» ({file.describe()})")
        jig_text = ""
        if plan.is_probe and JIG_FILE in self.files:  # the JIG without probe: its check, as measured (``_step_jig``)
            file = self.files[JIG_FILE]
            jig_s = file.data.s[:, :2, :2]
            check = self._check_jig(file.data.frequencies, jig_s)
            entries.append(
                {
                    "medida": JIG_FILE,
                    "fichero": self._keep_import(file.path, JIG_FILE, used),
                    "original": file.path.name,
                    "sha256": file.sha256,
                    "puertos": file.data.n_ports,
                    "zr_ohm": file.data.reference_impedance,
                    "puntos": len(file.data.frequencies),
                    **({"identificacion": file.identification} if file.identification else {}),
                    **({"creado": file.created.isoformat(timespec="seconds")} if file.created is not None else {}),
                    **({"simulado": True} if file.simulated else {}),
                }
            )
            state = "sin límites" if check["correcto"] is None else ("dentro de sus límites" if check["correcto"] else "FUERA DE SUS LÍMITES")
            jig_text = f"; JIG «{check['equipo']}» {state}"
            self._log(f"JIG sin sonda: «{file.path.name}» ({file.describe()}): {state}, {self._jig_values(check)}", "aviso" if check["correcto"] is False else "info")
        assert result.frequencies is not None
        record.importation = {
            "fecha": datetime.now().isoformat(timespec="seconds"),
            "hora_medida": TIME_ORIGINS[self.time_origin],
            "ficheros": entries,
        }
        identifications = sorted({e["identificacion"] for e in entries if e.get("identificacion")})
        assert plan.vna is not None
        record.simulated = any(file.simulated for file in self.files.values())
        record.instrument = {
            "vna": plan.vna.id,
            "identificacion": "; ".join(identifications) or "— (no consta en los ficheros)",
            "driver": "importación de ficheros de medida",
            "simulado": record.simulated,
            "importado": True,
        }
        if record.simulated:
            self._log("DATOS SIMULADOS: los ficheros importados no son una medida real", "aviso")
        record.calibration = self._declared_calibration()
        record.sweep = self._imported_sweep(result.frequencies)
        record.verification = {"realizada": False, "motivo": "Medida importada: la calibración no la ha hecho CAL-ELEKTRA"}
        f = result.frequencies
        record.frequency_range = [format_frequency(f[0], decimal="."), format_frequency(f[-1], decimal=".")]
        warnings = [i for i in issues if i.severity is Severity.WARNING]
        count = len(plan.measurements)
        detail = (f"{count} ficheros" if count > 1 else f"«{entries[0]['original']}»") + f": {len(f)} puntos, {format_frequency(f[0])} – {format_frequency(f[-1])}"
        detail += jig_text + f"; medida del {self.start:%d/%m/%Y %H:%M} ({TIME_ORIGINS[self.time_origin]})"
        if warnings:
            detail += f" ({len(warnings)} avisos)"
        return ("aviso" if warnings else "ok"), detail

    def _keep_import(self, source: Path, measurement: str, used: dict[str, Path]) -> str:
        """Copy of an imported file in ``importados/`` of the test (with the name of the measurement if two share a name)."""
        record = self.result.record  # type: ignore[union-attr]
        assert record.folder is not None
        name = source.name
        if name in used and used[name] != source:
            name = re.sub(r"[^\w-]+", "_", measurement).strip("_") + "_" + source.name
        used[name] = source
        target = record.folder / IMPORT_FOLDER / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        relative = f"{IMPORT_FOLDER}/{name}"
        if relative not in record.files:
            record.files.append(relative)
        return relative

    def _declared_calibration(self) -> dict:
        """The calibration of the setup, declared (``origen``): the import does not know how the files were corrected."""
        assert self.plan is not None
        if self.procedure.calibration.method == "existente":
            return {"metodo": "existente", "origen": DECLARED_NOTE}
        design = self.plan.design
        assert design is not None and design.method is not None
        method, kit = design.method, design.kit
        calibration = {
            "metodo": method,
            "motivo": design.reason,
            "puertos": list(design.ports),
            "planos": {plane.name: (plane.connector.label() if plane.connector else "—") for plane in design.planes},
            "kit": kit.id if kit and method != "normalizacion" else None,
            "kit_en_vna": design.kit_name if method != "normalizacion" else None,
            "etiqueta_kit_vna": design.kit_label if method != "normalizacion" else None,
            "certificado_kit": kit.calibration.certificate if kit and kit.calibration and method != "normalizacion" else None,
            "through": design.through.id if design.through else None,
            "origen": DECLARED_NOTE,
        }
        return {key: value for key, value in calibration.items() if value is not None or key == "kit"}

    def _imported_sweep(self, f: np.ndarray) -> dict:
        """The frequencies of the files; IFBW, power and averaging are those of the template (declared)."""
        assert self.plan is not None
        sweep = self.procedure.sweep
        plan_f = self.plan.frequency_plan
        same = plan_f is not None and same_frequencies(plan_f.frequencies, f)
        mode = plan_f.mode if same and plan_f is not None else sweep_mode(f)
        record = {
            "modo": mode,
            "inicio": format_frequency(f[0], decimal="."),
            "fin": format_frequency(f[-1], decimal="."),
            "puntos": len(f),
            "ifbw": format_frequency(sweep.if_bandwidth, decimal="."),
            "potencia_dbm": sweep.power_dbm,
            "promedios": sweep.averages,
            "suavizado_activo": sweep.smoothing_enabled,
            "origen": "ficheros importados" + ("" if same else " (no son las frecuencias del hardware setup)") + "; IFBW, potencia y promedios: los de la plantilla",
        }
        if mode == "lineal" and len(f) > 1:
            record["paso"] = format_frequency(f[1] - f[0], decimal=".")
        if same and plan_f is not None and plan_f.list_path is not None:
            record["lista"] = self._keep_file(plan_f.list_path, "listas")
        if sweep.smoothing_enabled and sweep.lines:
            record["suavizado_lineas"] = self._trace_settings()
        return record

    def _comments(self, extra: list[str]) -> list[str]:
        assert self.result is not None
        files = self.result.record.importation.get("ficheros", [])
        names = ", ".join(f"«{entry['original']}»" for entry in files)
        lines = super()._comments(extra)
        lines.insert(1, f"Medida importada de {names}: calibración y ajustes del barrido declarados por la plantilla")
        return lines

    def _step_cierre(self) -> tuple[str, str]:
        return "ok", "Medidas importadas; ensayo registrado"

    def _write_log(self, path: Path) -> None:
        lines = ["CAL-ELEKTRA — registro del ensayo (medidas importadas)", "", "## Ensayo", *self._log_lines, "", "## Ficheros importados"]
        record = self.result.record if self.result is not None else None
        for entry in record.importation.get("ficheros", []) if record is not None else []:
            lines.append(f"{entry['medida']}: {entry['original']} → {entry['fichero']} (SHA-256 {entry['sha256']})")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def import_sources(record) -> tuple[dict[str, Path], datetime]:
    """The files kept by an imported test and the start of its measurement: to import them again."""
    folder = record.folder
    files = {entry["medida"]: folder / entry["fichero"] for entry in record.importation.get("ficheros", []) if folder is not None}
    return files, record.started


def describe_import(record) -> list[tuple[str, str]]:
    """Rows of the import of a test (for the results and the summary)."""
    rows: list[tuple[str, str]] = []
    importation = record.importation
    if not importation:
        return rows
    for entry in importation.get("ficheros", []):
        name = "Fichero importado" + ("" if entry.get("medida") == "DUT" else f" ({str(entry.get('medida')).replace('-', ' – ')})")
        text = f"{entry.get('original')} → {entry.get('fichero')}, SHA-256 {str(entry.get('sha256', ''))[:16]}…"
        if entry.get("identificacion"):
            text += f", {entry['identificacion']}"
        rows.append((name, text))
    rows.append(("Hora de la medida", f"{record.started:%d/%m/%Y %H:%M:%S}, {importation.get('hora_medida', '—')}"))
    rows.append(("Importado el", str(importation.get("fecha", "—")).replace("T", " ")))
    return rows
