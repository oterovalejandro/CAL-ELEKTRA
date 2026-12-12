"""Typed fields that each equipment category declares (``campos``).

A category says *which* fields describe its equipment (type, unit, level,
whether they are mandatory). Models give the values common to a model and
units (equipment) give their own values or override the model where allowed.

Setups read these fields to decide whether an equipment is compatible with a
measurement; procedures read them while the measurement runs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from calelektra.core.bands import BandValues
from calelektra.core.connectors import FAMILIES, Connector, ConnectorError, family_key
from calelektra.core.frequency import FrequencyRange
from calelektra.core.issues import Issue, Severity
from calelektra.core.units import UnitError, format_frequency, parse_frequency

FieldType = Literal[
    "texto",
    "numero",
    "numero_bandas",
    "entero",
    "booleano",
    "opcion",
    "multiopcion",
    "lista",
    "frecuencia",
    "rango_frecuencia",
    "rango_numero",
    "conector",
    "familia_conector",
    "fecha",
]
FieldLevel = Literal["grupo", "modelo", "equipo", "ambos"]

TYPE_NAMES = {
    "texto": "texto",
    "numero": "número",
    "numero_bandas": "número por bandas de frecuencia",
    "entero": "entero",
    "booleano": "sí / no",
    "opcion": "opción",
    "multiopcion": "varias opciones",
    "lista": "lista",
    "frecuencia": "frecuencia",
    "rango_frecuencia": "rango de frecuencia",
    "rango_numero": "rango numérico",
    "conector": "conector",
    "familia_conector": "familia de conector",
    "fecha": "fecha",
}
# ``grupo``: what a family shares (the model of a group does not ask it again; a model may still give it);
# ``modelo``: the group or the model; ``equipo``: each unit (an equipment of the inventory or an EUT); ``ambos``: any.
# An EUT may also give its own value of a model field (its own nominal values: ``eut`` below).
LEVEL_NAMES = {"grupo": "grupo", "modelo": "grupo o modelo", "equipo": "unidad", "ambos": "grupo, modelo o unidad"}
GROUP_LEVELS = ("grupo", "modelo", "ambos")  # what a group may give


class FieldError(ValueError):
    pass


class FieldSpec(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="allow")

    label: str = Field(alias="etiqueta")
    type: FieldType = Field(alias="tipo")
    level: FieldLevel = Field(default="ambos", alias="nivel")
    required: bool = Field(default=False, alias="obligatorio")
    unit: str | None = Field(default=None, alias="unidad")
    options: list[str] | None = Field(default=None, alias="opciones")
    option_labels: dict[str, str] = Field(default_factory=dict, alias="etiquetas_opciones")  # what the forms show of each option
    default: Any = Field(default=None, alias="por_defecto")
    minimum: float | None = Field(default=None, alias="minimo")
    maximum: float | None = Field(default=None, alias="maximo")
    group: str = Field(default="General", alias="grupo")
    description: str | None = Field(default=None, alias="descripcion")
    in_form: bool = Field(default=True, alias="en_formulario")  # False: kept in the YAML, not asked (a datum of the simulation)
    # a «texto» whose value is the id of a model of this category (the reference JIG of a group of current probes, 0.21)
    model_category: str | None = Field(default=None, alias="modelos_de")
    _model_source: Any = PrivateAttr(default=None)  # the library gives the models of ``model_category``

    def model_choices(self) -> list[tuple[str, str]]:
        """(id, name) of the models of ``model_category`` in the library (the choices of its editor)."""
        return list(self._model_source()) if callable(self._model_source) else []

    def allowed_in(self, where: str) -> bool:
        """Can the value be given at this level: ``grupo``, ``modelo``, ``equipo`` or ``eut`` (any field)?

        A group gives its fields and those of the models; a model, its own and those of the group (a model
        without group, or one that overrides it).
        """
        if where == "eut":
            return True
        if where in ("grupo", "modelo"):
            return self.level in GROUP_LEVELS
        return self.level in ("ambos", where)


@dataclass(frozen=True)
class NumberRange:
    low: float
    high: float

    def __str__(self) -> str:
        return f"{self.low:g} – {self.high:g}"


def _number(value: Any, spec: FieldSpec) -> float:
    if isinstance(value, bool):
        raise FieldError("se esperaba un número")
    try:
        number = float(str(value).replace(",", ".")) if isinstance(value, str) else float(value)
    except (TypeError, ValueError) as exc:
        raise FieldError(f"«{value}» no es un número") from exc
    if spec.minimum is not None and number < spec.minimum:
        raise FieldError(f"{number:g} es menor que el mínimo {spec.minimum:g}")
    if spec.maximum is not None and number > spec.maximum:
        raise FieldError(f"{number:g} es mayor que el máximo {spec.maximum:g}")
    return number


def coerce(spec: FieldSpec, value: Any) -> Any:
    """Normalise a YAML/GUI value to its Python type; ``None`` stays ``None``."""
    if value is None or (isinstance(value, str) and not value.strip() and spec.type != "texto"):
        return None
    kind = spec.type
    try:
        if kind == "texto":
            return str(value)
        if kind == "numero":
            return _number(value, spec)
        if kind == "numero_bandas":
            bands = BandValues.parse(value)
            for number in bands.values:
                _number(number, spec)  # its limits
            return bands
        if kind == "entero":
            number = _number(value, spec)
            if number != int(number):
                raise FieldError(f"{number:g} no es un entero")
            return int(number)
        if kind == "booleano":
            if isinstance(value, bool):
                return value
            text = str(value).strip().lower()
            if text in ("si", "sí", "true", "1", "yes"):
                return True
            if text in ("no", "false", "0"):
                return False
            raise FieldError(f"«{value}» no es sí/no")
        if kind == "opcion":
            text = str(value)
            if spec.options and text not in spec.options:
                raise FieldError(f"«{text}» no es una opción válida ({', '.join(spec.options)})")
            return text
        if kind in ("multiopcion", "lista"):
            items = [value] if isinstance(value, str) else list(value)
            items = [str(item) for item in items]
            if kind == "multiopcion" and spec.options:
                unknown = [item for item in items if item not in spec.options]
                if unknown:
                    raise FieldError(f"opciones no válidas: {', '.join(unknown)}")
            return items
        if kind == "frecuencia":
            return parse_frequency(value)
        if kind == "rango_frecuencia":
            return FrequencyRange.parse(value)
        if kind == "rango_numero":
            if isinstance(value, NumberRange):
                return value
            low, high = value
            low, high = _number(low, spec), _number(high, spec)
            if high < low:
                raise FieldError("el máximo es menor que el mínimo")
            return NumberRange(low, high)
        if kind == "conector":
            return Connector.parse(value)
        if kind == "familia_conector":
            return family_key(str(value))
        if kind == "fecha":
            if isinstance(value, date):
                return value
            return date.fromisoformat(str(value))
    except (UnitError, ConnectorError, ValueError, TypeError) as exc:
        if isinstance(exc, FieldError):
            raise
        raise FieldError(str(exc)) from exc
    raise FieldError(f"tipo de campo desconocido: {kind}")


def to_yaml(spec: FieldSpec, value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, FrequencyRange):
        return value.to_yaml()
    if isinstance(value, NumberRange):
        return [value.low, value.high]
    if isinstance(value, Connector):
        return value.to_yaml()
    if isinstance(value, BandValues):
        return value.to_yaml()
    if spec.type == "frecuencia":
        return format_frequency(value, decimal=".")
    if isinstance(value, date):
        return value.isoformat()
    return value


def display(spec: FieldSpec, value: Any) -> str:
    if value is None:
        return "—"
    if spec.type == "booleano":
        return "Sí" if value else "No"
    if spec.type in ("multiopcion", "lista"):
        return ", ".join(spec.option_labels.get(str(item), str(item)) for item in value) if value else "—"
    if spec.type == "opcion" and spec.option_labels:  # the text of the option (0.24), not its key
        return spec.option_labels.get(str(value), str(value))
    if spec.type == "frecuencia":
        return format_frequency(value)
    if spec.type == "familia_conector":
        return FAMILIES.get(value, value)
    if spec.type == "fecha":
        return f"{value:%d/%m/%Y}"
    if isinstance(value, float):
        text = f"{value:g}"
    else:
        text = str(value)
    if spec.unit and spec.type in ("numero", "numero_bandas", "entero", "rango_numero"):
        text += f" {spec.unit}"
    return text


@dataclass
class ResolvedField:
    key: str
    spec: FieldSpec
    value: Any
    source: str | None  # "equipo" | "eut" | "modelo" | "grupo" | "defecto" | None

    @property
    def text(self) -> str:
        return display(self.spec, self.value)


def resolve(
    specs: dict[str, FieldSpec],
    model_values: dict[str, Any],
    equipment_values: dict[str, Any] | None = None,
    group_values: dict[str, Any] | None = None,
) -> dict[str, ResolvedField]:
    """Effective value of every field: equipment (if allowed) → model (if allowed) → group → default."""
    return resolve_layers(specs, [("equipo", equipment_values), ("modelo", model_values), ("grupo", group_values)])


def resolve_layers(specs: dict[str, FieldSpec], layers: list[tuple[str, dict[str, Any] | None]]) -> dict[str, ResolvedField]:
    """Effective value of every field: the first layer that gives it (where its level allows it), then the default.

    Layers: ``equipo`` (a unit of the inventory), ``eut`` (an equipment under calibration: any field), ``modelo``
    and ``grupo``; the source of each value is the name of its layer (or ``defecto``).
    """
    resolved: dict[str, ResolvedField] = {}
    for key, spec in specs.items():
        value, source = None, None
        for where, values in layers:
            values = values or {}
            if key in values and values[key] is not None and spec.allowed_in(where):
                try:
                    value, source = coerce(spec, values[key]), where
                except FieldError:
                    value, source = None, None
                if value is not None:
                    break
        if value is None and spec.default is not None:
            try:
                value, source = coerce(spec, spec.default), "defecto"
            except FieldError:
                value, source = None, None
        resolved[key] = ResolvedField(key, spec, value, source)
    return resolved


def validate_values(
    specs: dict[str, FieldSpec], values: dict[str, Any], where: str, owner: str, source: str | None = None
) -> list[Issue]:
    """Check the values given by a model (``where="modelo"``) or an equipment (``"equipo"``)."""
    issues: list[Issue] = []

    def add(severity: Severity, code: str, message: str) -> None:
        issues.append(Issue(severity, code, f"{owner}: {message}", source=source))

    for key, value in values.items():
        spec = specs.get(key)
        if spec is None:
            add(Severity.WARNING, "campo.desconocido", f"el campo «{key}» no está definido en la categoría")
            continue
        if not spec.allowed_in(where):
            other = "equipo" if where in ("modelo", "grupo") else "modelo"
            add(Severity.WARNING, "campo.nivel", f"«{spec.label}» se define en el {other}, no en el {where}; se ignora")
            continue
        try:
            coerce(spec, value)
        except FieldError as exc:
            add(Severity.ERROR, "campo.valor", f"«{spec.label}»: {exc}")
    return issues


def missing_required(
    specs: dict[str, FieldSpec], resolved: dict[str, ResolvedField], owner: str, levels: tuple[str, ...]
) -> list[Issue]:
    issues = []
    for key, spec in specs.items():
        if spec.required and spec.level in levels and resolved.get(key) is not None and resolved[key].value is None:
            issues.append(
                Issue(Severity.ERROR, "campo.obligatorio", f"{owner}: falta el campo obligatorio «{spec.label}»")
            )
    return issues
