"""Limitations of use of a calibrated equipment: a port, a parameter with its whole trace, a frequency range.

A calibration that does not pass everywhere can still leave the equipment
usable with limitations (``limitaciones`` of the test record):

* ``puerto``: a port must not be used (its quantities are not evaluated);
* ``parametro``: a quantity, with its whole trace (or in a ``rango``), is not
  guaranteed: it is not evaluated and the measurements that depend on it
  must not be made with the equipment;
* ``rango_frecuencia``: the equipment is used only in ``rango`` (the points
  outside are not evaluated).

What is not evaluated because of a limitation does not fail: the verdict is
``PASA_CON_LIMITACIONES`` when the rest passes. The certificate lists them
(«Limitaciones de uso») and closing the service passes them to the equipment
of the inventory (``Equipment.limitations``), where the analysis of the
setups applies them: the range of use cuts the effective range, a limited
port in use is an error and a limited parameter a warning.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal, Mapping

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator

from calelektra.core.frequency import FrequencyRange
from calelektra.core.units import UnitError, format_frequency, parse_frequency

KINDS = {"puerto": "Puerto", "parametro": "Parámetro", "rango_frecuencia": "Rango de frecuencias"}

# The quantities that a limitation can name, per algorithm: key → (name, ports it depends on)
COUPLER_PARAMETERS: dict[str, tuple[str, tuple[str, ...]]] = {
    "vswr_in": ("VSWR del puerto In", ("In",)),
    "vswr_out": ("VSWR del puerto Out", ("Out",)),
    "vswr_cpl_fwd": ("VSWR del puerto Coupl. Fwd", ("Coupl. Fwd",)),
    "vswr_cpl_rev": ("VSWR del puerto Coupl. Rev", ("Coupl. Rev",)),
    "il_fwd": ("Pérdida de inserción Fwd", ("In", "Out")),
    "il_rev": ("Pérdida de inserción Rev", ("In", "Out")),
    "cpl_fwd": ("Acoplamiento Fwd", ("In", "Coupl. Fwd")),
    "cpl_rev": ("Acoplamiento Rev", ("Out", "Coupl. Rev")),
    "iso": ("Aislamiento", ("In", "Coupl. Rev")),
    "dir": ("Directividad", ("In", "Out", "Coupl. Rev")),
    "delay": ("Desfase de grupo de la línea principal", ("In", "Out")),
}
CABLE_PARAMETERS: dict[str, tuple[str, tuple[str, ...]]] = {
    "vswr_fwd": ("VSWR del puerto 1 (Fwd)", ("1",)),
    "vswr_rev": ("VSWR del puerto 2 (Rev)", ("2",)),
    "perdida_fwd": ("Pérdida de inserción Fwd", ("1", "2")),
    "perdida_rev": ("Pérdida de inserción Rev", ("1", "2")),
    "retardo": ("Retardo de grupo", ("1", "2")),
}
ATTENUATOR_PARAMETERS: dict[str, tuple[str, tuple[str, ...]]] = {  # 0.19: the traces of procedures/attenuator.py
    "vswr_fwd": ("VSWR del puerto 1 (Fwd)", ("1",)),
    "vswr_rev": ("VSWR del puerto 2 (Rev)", ("2",)),
    "atenuacion_fwd": ("Atenuación Fwd", ("1", "2")),
    "atenuacion_rev": ("Atenuación Rev", ("1", "2")),
    "retardo": ("Retardo de grupo", ("1", "2")),
}
PROBE_PARAMETERS: dict[str, tuple[str, tuple[str, ...]]] = {  # 0.21: a current probe (its factor follows its insertion loss)
    "perdida_fwd": ("Pérdida de inserción y factor Fwd", ()),
    "perdida_rev": ("Pérdida de inserción y factor Rev", ()),
}
JIG_PARAMETERS: dict[str, tuple[str, tuple[str, ...]]] = {  # 0.21: a JIG of calibration of current probes
    "vswr_fwd": ("VSWR del puerto 1 (Fwd)", ("1",)),
    "vswr_rev": ("VSWR del puerto 2 (Rev)", ("2",)),
    "perdida_fwd": ("Pérdida de inserción Fwd", ("1", "2")),
    "perdida_rev": ("Pérdida de inserción Rev", ("1", "2")),
}
ATTENUATOR = "atenuador"  # the key of the tables of an attenuator: a 2-port test of the category «atenuador»
PROBE = "vna_sonda_corriente"  # a current probe in its JIG (its algorithm)
JIG = "jig"  # a 2-port test of a JIG
PARAMETERS = {
    "vna_acoplador": COUPLER_PARAMETERS, "vna_2_puertos": CABLE_PARAMETERS, ATTENUATOR: ATTENUATOR_PARAMETERS,
    PROBE: PROBE_PARAMETERS, JIG: JIG_PARAMETERS,
}  # fmt: skip
PORTS = {"vna_acoplador": ("In", "Out", "Coupl. Fwd", "Coupl. Rev"), "vna_2_puertos": ("1", "2"), ATTENUATOR: ("1", "2"), PROBE: (), JIG: ("1", "2")}


def limitation_key(record) -> str | None:
    """The key of the parameters and ports of a test: its algorithm, «atenuador» for an attenuator (0.19), «jig» for a
    JIG (0.21)."""
    if getattr(record, "is_attenuator", False):
        return ATTENUATOR
    if getattr(record, "is_jig", False):
        return JIG
    return record.algorithm


def _frequency(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) else parse_frequency(str(value))


class UsageLimitation(BaseModel):
    """A limitation of use (``limitaciones`` of a test record and of an equipment)."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    kind: Literal["puerto", "parametro", "rango_frecuencia"] = Field(alias="tipo")
    port: str | None = Field(default=None, alias="puerto")
    parameter: str | None = Field(default=None, alias="parametro")  # key: iso, vswr_cpl_rev, perdida_fwd…
    parameter_name: str | None = Field(default=None, alias="nombre_parametro")  # as the certificate names it
    span: list[str] | None = Field(default=None, alias="rango")  # [«1 GHz», «8 GHz»]
    reason: str | None = Field(default=None, alias="motivo")
    since: date | None = Field(default=None, alias="desde")  # date of the calibration that sets it
    source: str | None = Field(default=None, alias="origen")  # the certificate or the test

    @field_validator("span", mode="before")
    @classmethod
    def _span(cls, value: Any) -> Any:
        if value is None:
            return None
        items = list(value)
        if len(items) != 2:
            raise ValueError("el rango son dos frecuencias: inicio y fin")
        texts = [format_frequency(float(item), decimal=".") if isinstance(item, (int, float)) else str(item) for item in items]
        try:
            low, high = (_frequency(item) for item in texts)
        except (UnitError, ValueError) as exc:
            raise ValueError(f"rango no válido: {exc}") from exc
        if high <= low:
            raise ValueError("el fin del rango debe ser mayor que el inicio")
        return texts

    @property
    def frequency_range(self) -> FrequencyRange | None:
        if not self.span:
            return None
        low, high = (_frequency(item) for item in self.span)
        return FrequencyRange(low, high)

    def name_of_parameter(self, algorithm: str | None = None) -> str:
        if self.parameter_name:
            return self.parameter_name
        for table in ([PARAMETERS[algorithm]] if algorithm in PARAMETERS else list(PARAMETERS.values())):
            if self.parameter in table:
                return table[self.parameter][0]
        return str(self.parameter or "")

    def text(self, algorithm: str | None = None) -> str:
        """The sentence of the certificate."""
        span = self.frequency_range
        between = f" entre {format_frequency(span.start, decimal='.')} y {format_frequency(span.stop, decimal='.')}" if span else ""
        reason = f" ({self.reason.strip().rstrip('.')})" if self.reason and self.reason.strip() else ""
        if self.kind == "puerto":
            return f"No utilizar el puerto {self.port}{reason}."
        if self.kind == "parametro":
            name = self.name_of_parameter(algorithm)
            return f"{name}{between}: parámetro no garantizado; no utilizar el equipo en medidas que dependan de él{reason}."
        assert span is not None
        return f"Uso limitado al rango de frecuencias de {format_frequency(span.start, decimal='.')} a {format_frequency(span.stop, decimal='.')}{reason}."

    def short(self, algorithm: str | None = None) -> str:
        """For lists and the setups: «Puerto Coupl. Rev», «Aislamiento (1 GHz – 2 GHz)», «Rango 1 GHz – 8 GHz»."""
        span = self.frequency_range
        dash = f"{format_frequency(span.start)} – {format_frequency(span.stop)}" if span else ""
        if self.kind == "puerto":
            return f"Puerto {self.port}"
        if self.kind == "parametro":
            return self.name_of_parameter(algorithm) + (f" ({dash})" if dash else "")
        return f"Rango {dash}"

    def to_yaml(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True, exclude_none=True, mode="json")

    def problem(self, algorithm: str | None = None) -> str | None:
        """What is missing (None if complete)."""
        if self.kind == "puerto" and not (self.port or "").strip():
            return "Falta el puerto"
        if self.kind == "parametro" and not self.parameter:
            return "Falta el parámetro"
        if self.kind == "rango_frecuencia" and self.frequency_range is None:
            return "Falta el rango de frecuencias"
        if algorithm in PARAMETERS and self.kind == "parametro" and self.parameter not in PARAMETERS[algorithm]:
            return f"«{self.parameter}» no es un parámetro de este ensayo"
        return None


def limitations_of(data: Any) -> list[UsageLimitation]:
    """The limitations kept in a record or an equipment (dicts or models); the wrong ones are left out."""
    found = []
    for item in data or []:
        if isinstance(item, UsageLimitation):
            found.append(item)
            continue
        try:
            found.append(UsageLimitation.model_validate(item))
        except ValueError:
            continue
    return found


def excluded_points(
    frequencies: np.ndarray, limitations: list[UsageLimitation], parameters: Mapping[str, tuple[str, tuple[str, ...]]]
) -> dict[str, np.ndarray]:
    """Parameter → points not evaluated because of the limitations (only the parameters with some)."""
    f = np.asarray(frequencies, dtype=float)
    found: dict[str, np.ndarray] = {}
    for key, (_name, ports) in parameters.items():
        mask = np.zeros(len(f), dtype=bool)
        for limitation in limitations:
            span = limitation.frequency_range
            if limitation.kind == "puerto" and limitation.port in ports:
                mask[:] = True
            elif limitation.kind == "parametro" and limitation.parameter == key:
                mask |= (f >= span.start * (1 - 1e-12)) & (f <= span.stop * (1 + 1e-12)) if span else True
            elif limitation.kind == "rango_frecuencia" and span is not None:
                mask |= (f < span.start * (1 - 1e-12)) | (f > span.stop * (1 + 1e-12))
        if mask.any():
            found[key] = mask
    return found


def with_limitations(verdict: str | None, limitations: list[UsageLimitation]) -> str | None:
    """``PASA_CON_LIMITACIONES`` for a test that passes with limitations of use."""
    if limitations and verdict in ("PASA", "PASA_CON_LIMITACIONES"):
        return "PASA_CON_LIMITACIONES"
    if not limitations and verdict == "PASA_CON_LIMITACIONES":
        return "PASA"
    return verdict


def passing_range(frequencies: np.ndarray, passes: np.ndarray, inside: np.ndarray | None = None) -> FrequencyRange | None:
    """The widest range of consecutive points that pass (inside ``inside``): the proposal of a range of use."""
    f = np.asarray(frequencies, dtype=float)
    ok = np.asarray(passes, dtype=bool) & (np.asarray(inside, dtype=bool) if inside is not None else True)
    best: tuple[int, int] | None = None
    start = None
    for index, value in enumerate(list(ok) + [False]):
        if value and start is None:
            start = index
        elif not value and start is not None:
            if best is None or f[index - 1] - f[start] > f[best[1]] - f[best[0]]:
                best = (start, index - 1)
            start = None
    if best is None or best[1] == best[0]:
        return None
    return FrequencyRange(float(f[best[0]]), float(f[best[1]]))


def proposals(
    algorithm: str, frequencies: np.ndarray, failing: Mapping[str, np.ndarray], inside: np.ndarray | None = None
) -> list[UsageLimitation]:
    """Limitations that would cover the failures: each failing parameter, and the widest range where all pass.

    ``failing``: parameter → points that fail.
    """
    parameters = PARAMETERS.get(algorithm, {})
    found: list[UsageLimitation] = []
    f = np.asarray(frequencies, dtype=float)
    any_fail = np.zeros(len(f), dtype=bool)
    for key, mask in failing.items():
        mask = np.asarray(mask, dtype=bool)
        if not mask.any():
            continue
        any_fail |= mask
        name = parameters.get(key, (key, ()))[0]
        found.append(UsageLimitation(kind="parametro", parameter=key, parameter_name=name, reason="no cumple la especificación"))
    if any_fail.any():
        span = passing_range(f, ~any_fail, inside)
        if span is not None:
            found.append(
                UsageLimitation(
                    kind="rango_frecuencia",
                    span=[format_frequency(span.start, decimal="."), format_frequency(span.stop, decimal=".")],
                    reason="fuera de él no cumple la especificación",
                )
            )
    return found


# ── a test with limitations ─────────────────────────────────────────────────
def _cable_data(record):
    """(frequencies, S, specification, traces) of a cable test; None without its specification."""
    from calelektra.procedures.cable_specs import CableSpecification
    from calelektra.procedures.report import _measurement

    spec = CableSpecification.from_record(record.cable_specification)
    if spec is None:
        return None
    frequencies, s, _uncertainty = _measurement(record)
    template = record.launched_template()
    traces = template.traces if template is not None else ("S11", "S21", "S12", "S22")
    return frequencies, s, spec, traces


def _attenuator_data(record):
    """(frequencies, traces, specification) of an attenuator test; None without its specification."""
    from calelektra.procedures.attenuator import AttenuatorSpecification, attenuator_traces
    from calelektra.procedures.report import _measurement

    spec = AttenuatorSpecification.from_record(record.attenuator_specification)
    if spec is None:
        return None
    frequencies, s, uncertainty = _measurement(record)
    return frequencies, attenuator_traces(frequencies, s, uncertainty), spec


def _probe_data(record):
    """(frequencies, traces, specification) of a test of a current probe; None without its specification."""
    from calelektra.procedures.probe import ProbeSpecification, probe_traces
    from calelektra.procedures.report import _measurement

    spec = ProbeSpecification.from_record(record.probe_specification)
    if spec is None or not spec.evaluable:
        return None
    frequencies, s, uncertainty = _measurement(record)
    return frequencies, probe_traces(frequencies, s, spec, uncertainty), spec


def _jig_data(record):
    """(frequencies, traces, specification) of a test of a JIG; None without its specification."""
    from calelektra.procedures.jig import JigSpecification, jig_traces
    from calelektra.procedures.report import _measurement

    spec = JigSpecification.from_record(record.jig_specification)
    if spec is None:
        return None
    frequencies, s, uncertainty = _measurement(record)
    return frequencies, jig_traces(frequencies, s, uncertainty), spec


def limitation_proposals(record) -> list[UsageLimitation]:
    """The limitations that would cover the failures of a test (``ReportError`` if its measurements cannot be read)."""
    algorithm = record.algorithm
    if getattr(record, "is_probe", False):
        from calelektra.procedures.probe import probe_failures

        data = _probe_data(record)
        if data is None:
            return []
        frequencies, traces, spec = data
        return proposals(PROBE, frequencies, probe_failures(frequencies, traces, spec), spec.inside(frequencies))
    if getattr(record, "is_jig", False):
        from calelektra.procedures.jig import jig_failures

        data = _jig_data(record)
        if data is None:
            return []
        frequencies, traces, spec = data
        return proposals(JIG, frequencies, jig_failures(frequencies, traces, spec), spec.inside(frequencies))
    if getattr(record, "is_attenuator", False):
        from calelektra.procedures.attenuator import attenuator_failures

        data = _attenuator_data(record)
        if data is None:
            return []
        frequencies, traces, spec = data
        return proposals(ATTENUATOR, frequencies, attenuator_failures(frequencies, traces, spec), spec.inside(frequencies))
    if algorithm == "vna_acoplador":
        from calelektra.procedures.coupler import coupler_failures
        from calelektra.procedures.coupler_report import coupler_results

        results = coupler_results(record)
        if results.spec is None:
            return []
        failing = coupler_failures(results.frequencies, results.traces, results.spec)
        return proposals(algorithm, results.frequencies, failing, results.spec.inside(results.frequencies))
    if algorithm == "vna_2_puertos":
        data = _cable_data(record)
        if data is None:
            return []
        frequencies, s, spec, _traces = data
        return proposals(algorithm, frequencies, spec.failing_points(frequencies, s), spec._inside(frequencies))
    return []


def apply_limitations(library, record, limitations: list[UsageLimitation]) -> str | None:
    """Keep the limitations in the test and evaluate it again with them; returns the new verdict.

    What they leave out is not evaluated (``LIMITADO``, ``limitados``); the verdict is PASA_CON_LIMITACIONES
    when the rest passes. The tests of other algorithms keep their evaluation and only get the verdict.
    """
    algorithm = record.algorithm
    key = limitation_key(record)
    for limitation in limitations:
        problem = limitation.problem(key)
        if problem:
            raise ValueError(f"{limitation.short(key)}: {problem}")
    record.limitations = [limitation.to_yaml() for limitation in limitations]
    verdict = record.verdict
    if key in (PROBE, JIG) and (record.probe_specification or record.jig_specification):
        from calelektra.procedures.coupler import coupler_verdict

        data = _probe_data(record) if key == PROBE else _jig_data(record)
        if data is not None:
            frequencies, traces, spec = data
            excluded = excluded_points(frequencies, limitations, PARAMETERS[key])
            if key == PROBE:
                from calelektra.procedures.probe import evaluate_probe

                record.spec_results = evaluate_probe(frequencies, traces, spec, excluded)
            else:
                from calelektra.procedures.jig import evaluate_jig

                record.spec_results = evaluate_jig(frequencies, traces, spec, excluded)
            verdict = coupler_verdict(record.spec_results)
    elif key == ATTENUATOR and record.attenuator_specification:
        from calelektra.procedures.attenuator import evaluate_attenuator
        from calelektra.procedures.coupler import coupler_verdict

        data = _attenuator_data(record)
        if data is not None:
            frequencies, traces, spec = data
            excluded = excluded_points(frequencies, limitations, ATTENUATOR_PARAMETERS)
            record.spec_results = evaluate_attenuator(frequencies, traces, spec, excluded)
            verdict = coupler_verdict(record.spec_results)
    elif algorithm == "vna_acoplador" and record.nominal_values:
        from calelektra.procedures.coupler import coupler_verdict, evaluate_coupler
        from calelektra.procedures.coupler_report import coupler_results

        results = coupler_results(record)
        if results.spec is not None:
            excluded = excluded_points(results.frequencies, limitations, COUPLER_PARAMETERS)
            record.spec_results = evaluate_coupler(results.frequencies, results.traces, results.spec, excluded)
            verdict = coupler_verdict(record.spec_results)
    elif algorithm == "vna_2_puertos" and record.cable_specification:
        from calelektra.procedures.cable_specs import GROUP_DELAY, RETURN_LOSS
        from calelektra.procedures.specs import entries_verdict

        data = _cable_data(record)
        if data is not None:
            frequencies, s, spec, traces = data
            excluded = excluded_points(frequencies, limitations, CABLE_PARAMETERS)
            names = {spec.insertion_loss_name, RETURN_LOSS, GROUP_DELAY}  # those of the cable; the S2P specifications stay
            kept = [entry for entry in record.spec_results if entry.get("nombre") not in names]
            cable = spec.evaluate(frequencies, s, traces, excluded)
            record.spec_results = kept + cable
            verdict = entries_verdict(record.spec_results)
    record.verdict = with_limitations(verdict, limitations)
    library.save_test(record)
    return record.verdict
