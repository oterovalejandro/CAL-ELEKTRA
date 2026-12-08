"""Paths of a hardware setup: from each VNA port to the port of the DUT.

A setup template declares the VNA ports it uses (``caminos``: P1, P2…). Each
configured setup fills every path with an ordered list of equipment from the
VNA towards the DUT (measurement cables, adapters, chamber paths,
preamplifiers…). The path extends the reference plane of its port: the
plane (PR1, PR2…) is at the DUT-side end of the path, so its connector says
which DUT connectors the setup can calibrate. An empty path leaves the
plane on the VNA port. The element that ends a path after the plane (e.g.
the antenna of a chamber path, ``final``) is an ordinary role of the
template.

Orientation of each element: directional equipment (ports IN / OUT) follows
the direction of the path (``sentido``: tx from the VNA, rx towards the
VNA); two-port passive equipment is connected by its first port on the VNA
side unless only the other one mates with the previous connector
(automatic) or the setup says ``invertido``.

To check and run a setup, :func:`expand` turns the paths into ordinary
roles (``P1-1``, ``P1-2``…), connections (``vna.P1 – P1-1.A``, ``P1-1.B –
P1-2.A``…, present in every state: the paths stay connected) and reference
planes. In the connection states of the template, the endpoint ``P1`` is
the DUT-side end of path P1 and ``dut.#1``, ``dut.#2``… are the ports of the
DUT measured on P1, P2… (the order of its category, or the one given by the
test template).

The ports of the DUT left free in a measurement (``terminaciones`` of the
template: the two other ports of a directional coupler) go to the loads of the
cal kit of the setup, not to loads of the setup. A configured setup can put
transitions (adapters) on a port of the DUT for when it is free
(``transiciones``: the port of the DUT → its adapters, from the DUT); they are
roles ``T-<port>-1``… connected in the state of the measurement, and the load
of the kit goes at their other end (:class:`Termination`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from calelektra.core.connectors import Connector, interface_family, mating_issue
from calelektra.core.issues import Issue, Severity
from calelektra.setups.model import (
    Connection,
    ConfiguredSetup,
    ConnectionState,
    PathDefinition,
    Role,
    SetupTemplate,
    transition_place,
)

if TYPE_CHECKING:
    from calelektra.catalog.library import Library
    from calelektra.catalog.model import Equipment

DIRECTIONAL_PORTS = frozenset({"IN", "OUT"})
DUT_PORT = re.compile(r"^#(\d+)$")


def element_role(path_key: str, index: int) -> str:
    """Role key of the ``index``-th equipment (1, 2…) of a path, e.g. ``P1-2``."""
    return f"{path_key}-{index}"


def plane_name(path_key: str, vna_port: int) -> str:
    return f"PR{vna_port}"


def vna_role_of(template: SetupTemplate) -> str | None:
    return next((key for key, role in template.roles.items() if "vna" in role.categories), None)


def dut_role_of(template: SetupTemplate | None) -> str | None:
    if template is None:
        return None
    return next((key for key, role in template.roles.items() if role.is_dut), None)


def admitted_dut_connector(end: Connector | None) -> Connector | None:
    """Connector of a DUT port that mates directly with the end of a path."""
    if end is None:
        return None
    return Connector(interface_family(end.family), end.mating_gender())  # a VNA port with NMD: a standard DUT connector


def _mates(a: Connector | None, b: Connector | None) -> bool:
    if a is None or b is None:
        return False
    issue = mating_issue(a, b)
    return issue is None or issue[0] is not Severity.ERROR


@dataclass
class PathElement:
    index: int  # 1, 2… from the VNA
    role: str  # role key of the expanded setup, e.g. P1-1
    equipment_id: str
    equipment: Equipment | None
    category: str | None
    vna_side: str | None  # port towards the VNA
    dut_side: str | None  # port towards the DUT
    vna_connector: Connector | None
    dut_connector: Connector | None
    reversed: bool = False  # connected by its second port on the VNA side
    automatic: bool = False  # orientation chosen from the connectors

    def text(self) -> str:
        sides = f" ({self.vna_side}→{self.dut_side})" if self.vna_side and self.dut_side else ""
        return f"{self.equipment_id}{sides}"


@dataclass
class ResolvedPath:
    """A path of a configured setup with its equipment, orientation and connectors."""

    key: str  # P1
    definition: PathDefinition
    vna_port: int
    vna_role: str | None
    vna_connector: Connector | None  # connector of the VNA port
    elements: list[PathElement] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.definition.display(self.key)

    @property
    def plane(self) -> str:
        return plane_name(self.key, self.vna_port)

    @property
    def end_endpoint(self) -> str:
        """Endpoint (``role.port``) of the DUT-side end of the path: where the reference plane is."""
        last = self.elements[-1] if self.elements else None
        if last is not None:
            return f"{last.role}.{last.dut_side}" if last.dut_side else last.role
        return f"{self.vna_role or 'vna'}.P{self.vna_port}"

    @property
    def end_connector(self) -> Connector | None:
        return self.elements[-1].dut_connector if self.elements else self.vna_connector

    @property
    def dut_connector(self) -> Connector | None:
        """DUT connector that the setup can calibrate on this path."""
        return admitted_dut_connector(self.end_connector)

    def chain(self) -> list[tuple[str, str]]:
        """Connections from the VNA port to the end of the path."""
        connections = []
        previous = f"{self.vna_role or 'vna'}.P{self.vna_port}"
        for element in self.elements:
            if element.vna_side is None or element.dut_side is None:
                previous = element.role
                continue
            connections.append((previous, f"{element.role}.{element.vna_side}"))
            previous = f"{element.role}.{element.dut_side}"
        return connections

    def describe(self) -> str:
        """«P1 (2,92 mm (K) macho) → CAB-PT-292-01 (A→B) → PR1: 2,92 mm (K) hembra»."""
        port = f"P{self.vna_port}" + (f" ({self.vna_connector.label()})" if self.vna_connector else "")
        parts = [port, *(element.text() for element in self.elements)]
        end = self.end_connector
        return " → ".join(parts) + f" → {self.plane}" + (f": {end.label()}" if end else "")

    def to_record(self, library: Library) -> dict[str, Any]:
        """Section of the test record (and of the hardware setup snapshot) that describes the path."""
        entry: dict[str, Any] = {
            "etiqueta": self.label,
            "puerto_vna": self.vna_port,
            "conector_puerto_vna": self.vna_connector.label() if self.vna_connector else None,
            "plano": self.plane,
            "conector_plano": self.end_connector.label() if self.end_connector else None,
            "conector_dut_admitido": self.dut_connector.label() if self.dut_connector else None,
            "elementos": [],
        }
        if self.definition.sense != "ambos":
            entry["sentido"] = self.definition.sense
        for element in self.elements:
            item: dict[str, Any] = {"posicion": element.index, "id": element.equipment_id}
            equipment = element.equipment
            if equipment is not None:
                item["modelo"] = library.identity_of(equipment)[2]
                item["categoria"] = element.category
                if equipment.serial_number:
                    item["numero_serie"] = equipment.serial_number
                if equipment.calibration is not None:
                    item["certificado"] = equipment.calibration.certificate
                    if equipment.calibration.due:
                        item["calibracion_vence"] = equipment.calibration.due.isoformat()
                if equipment.s_parameters is not None:
                    item["datos_s"] = equipment.s_parameters.file.replace("\\", "/").rsplit("/", 1)[-1]
            item["lado_vna"] = element.vna_side
            item["lado_dut"] = element.dut_side
            item["conector_lado_vna"] = element.vna_connector.label() if element.vna_connector else None
            item["conector_lado_dut"] = element.dut_connector.label() if element.dut_connector else None
            if element.reversed:
                item["invertido"] = True
            entry["elementos"].append({k: v for k, v in item.items() if v is not None})
        if self.definition.final:
            entry["final"] = self.definition.final
        return {k: v for k, v in entry.items() if v is not None}


def describe_path_record(entry: dict[str, Any]) -> str:
    """Text of a path kept in a test record (``caminos``), like :meth:`ResolvedPath.describe`."""
    port = f"P{entry.get('puerto_vna', '?')}" + (f" ({entry['conector_puerto_vna']})" if entry.get("conector_puerto_vna") else "")
    parts = [port]
    for element in entry.get("elementos", []):
        sides = f" ({element['lado_vna']}→{element['lado_dut']})" if element.get("lado_vna") and element.get("lado_dut") else ""
        parts.append(f"{element.get('id')}{sides}")
    plane = str(entry.get("plano", "PR?")) + (f": {entry['conector_plano']}" if entry.get("conector_plano") else "")
    text = " → ".join([*parts, plane])
    if entry.get("conector_dut_admitido"):
        text += f" · DUT: {entry['conector_dut_admitido']}"
    if entry.get("final"):
        text += f" · termina en el rol «{entry['final']}»"
    return text


def resolve_paths(template: SetupTemplate, setup: ConfiguredSetup, library: Library) -> list[ResolvedPath]:
    """The paths of the template filled with the equipment of the setup."""
    vna_role = vna_role_of(template)
    vna_ids = setup.ids_for(vna_role) if vna_role else []
    vna = library.unit(vna_ids[0]) if vna_ids else None
    paths = []
    for key, definition in template.paths.items():
        port = definition.port_number(key)
        vna_connector = library.port_connector(vna, f"P{port}") if vna is not None else None
        path = ResolvedPath(key, definition, port, vna_role, vna_connector)
        previous = vna_connector
        for index, item in enumerate(setup.paths.get(key, []), start=1):
            element = _resolve_element(path, index, item.equipment, item.reversed, previous, library)
            path.elements.append(element)
            previous = element.dut_connector
        paths.append(path)
    return paths


def _resolve_element(
    path: ResolvedPath, index: int, equipment_id: str, reversed_: bool, previous: Connector | None, library: Library
) -> PathElement:
    role = element_role(path.key, index)
    equipment = library.unit(equipment_id)
    element = PathElement(index, role, equipment_id, equipment, None, None, None, None, None)
    if equipment is None:
        return element  # reported by the role checks
    element.category = library.category_id_of(equipment)
    ports = [port.name for port in library.ports_of(equipment)]
    if len(ports) != 2:
        path.issues.append(
            Issue(
                Severity.ERROR,
                "camino.puertos",
                f"«{equipment_id}» ({path.label}, posición {index}) tiene {len(ports)} puertos: en un camino solo van "
                "equipos de 2 puertos (cables, adaptadores, paths, preamplificadores…)",
                role=role,
                equipment_id=equipment_id,
            )
        )
        return element
    first, second = ports
    if set(ports) == DIRECTIONAL_PORTS:
        sense = path.definition.sense
        element.vna_side, element.dut_side = ("OUT", "IN") if sense == "rx" else ("IN", "OUT")
        if sense == "ambos":
            path.issues.append(
                Issue(
                    Severity.WARNING,
                    "camino.direccional",
                    f"«{equipment_id}» es direccional (IN → OUT) y {path.label} no indica el sentido de la señal en la plantilla: "
                    "se conecta con la entrada hacia el VNA",
                    role=role,
                    equipment_id=equipment_id,
                )
            )
        if reversed_:
            path.issues.append(
                Issue(
                    Severity.WARNING,
                    "camino.invertido",
                    f"«{equipment_id}» es direccional: su orientación la da el sentido de {path.label}, no «invertido»",
                    role=role,
                    equipment_id=equipment_id,
                )
            )
    elif reversed_:
        element.vna_side, element.dut_side, element.reversed = second, first, True
    else:
        a, b = library.port_connector(equipment, first), library.port_connector(equipment, second)
        if previous is not None and not _mates(previous, a) and _mates(previous, b):
            element.vna_side, element.dut_side, element.reversed, element.automatic = second, first, True, True
        else:
            element.vna_side, element.dut_side = first, second
    element.vna_connector = library.port_connector(equipment, element.vna_side)
    element.dut_connector = library.port_connector(equipment, element.dut_side)
    return element


@dataclass
class Termination:
    """A free port of the DUT on a load of the cal kit, through its transitions (if any)."""

    port: str  # of the DUT: Coupl. Fwd
    endpoint: str  # of the DUT in the expanded setup: dut.Coupl. Fwd
    dut_connector: Connector | None
    elements: list[PathElement] = field(default_factory=list)  # transitions from the DUT («vna_side»: towards the DUT)
    kit: Equipment | None = None

    @property
    def end_endpoint(self) -> str:
        """Where the load goes: the far end of the last transition, or the port of the DUT."""
        last = self.elements[-1] if self.elements else None
        return f"{last.role}.{last.dut_side}" if last is not None and last.dut_side else self.endpoint

    @property
    def end_connector(self) -> Connector | None:
        return self.elements[-1].dut_connector if self.elements else self.dut_connector

    @property
    def load_connector(self) -> Connector | None:
        """The connector of the load that mates with the end (that of the kit: the same family, the other gender)."""
        return admitted_dut_connector(self.end_connector)

    def text(self) -> str:
        """«Coupl. Fwd (N hembra) → ADP-NN-03 → carga del kit «KIT-N-01» (N macho)»."""
        connector = f" ({self.dut_connector.label()})" if self.dut_connector else ""
        parts = [f"{self.port}{connector}", *(element.equipment_id for element in self.elements)]
        load = self.load_connector
        kit = f" «{self.kit.id}»" if self.kit is not None else ""
        parts.append(f"carga del kit{kit}" + (f" ({load.label()})" if load else ""))
        return " → ".join(parts)


@dataclass
class ExpandedSetup:
    """A configured setup with its paths as roles, connections and reference planes."""

    template: SetupTemplate  # expanded: path roles, chains in every state, reference planes
    setup: ConfiguredSetup  # expanded: path equipment assigned to the path roles
    paths: list[ResolvedPath]
    dut_ports: list[str] = field(default_factory=list)  # DUT ports measured on P1, P2… (``dut.#1``…)
    other_issues: list[Issue] = field(default_factory=list)
    terminations: list[Termination] = field(default_factory=list)  # the free ports of the DUT on the kit loads
    # transitions between a port of the DUT and its plane, from the DUT (``dut.port`` → elements; 0.21)
    port_transitions: dict[str, list[PathElement]] = field(default_factory=dict)

    @property
    def issues(self) -> list[Issue]:
        return [issue for path in self.paths for issue in path.issues] + self.other_issues

    def path(self, key: str) -> ResolvedPath | None:
        return next((p for p in self.paths if p.key == key), None)

    def path_of_role(self, role: str) -> ResolvedPath | None:
        return next((p for p in self.paths if any(e.role == role for e in p.elements)), None)

    def dut_connectors(self) -> dict[str, Connector | None]:
        """Path → DUT connector that the setup can calibrate there."""
        return {path.key: path.dut_connector for path in self.paths}

    def dut_connectors_text(self) -> str:
        parts = []
        for path in self.paths:
            connector = path.dut_connector
            parts.append(f"{path.plane}: {connector.label() if connector else 'sin definir'}")
        return "; ".join(parts)

    def plane_of(self, endpoint: str, state: str) -> str | None:
        """The reference plane that a port (``dut.Salida``) reaches in a connection state, directly or through its
        transitions (the output of a current probe goes to PR2, not to the plane of its order)."""
        ends = {path.end_endpoint: path.plane for path in self.paths}
        linked = {endpoint} | {
            f"{element.role}.{side}" for element in self.port_transitions.get(endpoint, []) for side in (element.vna_side, element.dut_side) if side
        }
        connections = self.template.connection_states.get(state)
        for connection in connections.connections if connections is not None else []:
            if connection.a in linked and connection.b in ends:
                return ends[connection.b]
            if connection.b in linked and connection.a in ends:
                return ends[connection.a]
        return None


def default_dut_ports(library: Library, dut: Equipment | None, role: Role | None = None) -> list[str]:
    """Ports of the DUT in the order of its category (those with a connector first); without it, those of the
    categories of its role when they all have the same ones (a directional coupler: In, Out, Coupl. Fwd, Coupl. Rev)."""
    if dut is None:
        if role is None:
            return []
        lists = {tuple(p.name for p in category.port_defs({})) for category in map(library.categories.get, role.categories) if category}
        return list(lists.pop()) if len(lists) == 1 else []
    ports = library.ports_of(dut)
    return [p.name for p in ports if p.connector_field] + [p.name for p in ports if not p.connector_field]


def expand(
    template: SetupTemplate, setup: ConfiguredSetup, library: Library, dut_ports: list[str] | None = None
) -> ExpandedSetup:
    """Template and setup with the paths turned into roles, connections and reference planes."""
    paths = resolve_paths(template, setup, library)
    dut_role = dut_role_of(template)
    dut_ids = setup.ids_for(dut_role) if dut_role else []
    dut = library.unit(dut_ids[0]) if dut_ids else None
    ports = list(dut_ports) if dut_ports else default_dut_ports(library, dut, template.roles.get(dut_role) if dut_role else None)
    roles: dict[str, Role] = {}
    vna_role = vna_role_of(template)
    for key, role in template.roles.items():
        roles[key] = role
        if key == vna_role:
            roles.update(_path_roles(paths))
    if vna_role is None:
        roles.update(_path_roles(paths))
    ends = {path.key: path.end_endpoint for path in paths}
    chains = [connection for path in paths for connection in path.chain()]

    def endpoint(text: str) -> str:
        if text in ends:
            return ends[text]
        role, _, port = text.partition(".")
        match = DUT_PORT.match(port)
        if role == dut_role and match:
            index = int(match.group(1)) - 1
            return f"{role}.{ports[index]}" if 0 <= index < len(ports) else text
        return text

    terminations, transition_roles, transition_issues = _terminations(template, setup, library, dut_role, dut, ports, endpoint)
    roles.update(transition_roles)
    # transitions of a port of the DUT towards its plane (the adapter of the output of a current probe, 0.21)
    terminated = {termination.endpoint for termination in terminations}
    plane_paths = {path.end_endpoint: path for path in paths}
    towards: dict[str, Connector | None] = {}  # port of the DUT → the connector of the plane it goes to
    for state in template.connection_states.values():
        for c in state.connections:
            a, b = endpoint(c.a), endpoint(c.b)
            for own, other in ((a, b), (b, a)):
                role, _, port = own.partition(".")
                if role == dut_role and other in plane_paths:
                    towards.setdefault(port, plane_paths[other].end_connector)
    to_planes, plane_roles, plane_issues = _port_transitions(template, setup, library, dut_role, dut, ports, terminated, towards)
    roles.update(plane_roles)
    plane_ends = set(ends.values())
    states = {}
    for name, state in template.connection_states.items():
        connections = [Connection(a=a, b=b) for a, b in chains]
        for c in state.connections:
            a, b = endpoint(c.a), endpoint(c.b)
            own = a if a in to_planes and b in plane_ends else (b if b in to_planes and a in plane_ends else None)
            if own is None:
                connections.append(Connection(a=a, b=b, kind=c.kind))
                continue
            previous = own
            for element in to_planes[own]:  # the port of the DUT, its transitions, the plane
                if element.vna_side is None or element.dut_side is None:
                    break
                connections.append(Connection(a=previous, b=f"{element.role}.{element.vna_side}"))
                previous = f"{element.role}.{element.dut_side}"
            connections.append(Connection(a=previous, b=b if own == a else a))
        if template.terminations is not None and name == template.terminations.state:
            connections += [Connection(a=a, b=b) for termination in terminations for a, b in _termination_chain(termination)]
        states[name] = ConnectionState(description=state.description, connections=connections)
    planes = {path.plane: {"en": [path.end_endpoint], "puerto_vna": path.vna_port, "camino": path.key} for path in paths}
    expanded_template = template.model_copy(update={"roles": roles, "connection_states": states, "reference_planes": planes})
    expanded_template.set_source_path(template.source_path)
    expanded_setup = setup.model_copy(deep=True)
    expanded_setup.set_source_path(setup.source_path)
    for path in paths:
        for element in path.elements:
            expanded_setup.assignments[element.role] = element.equipment_id
    for termination in terminations:
        for element in termination.elements:
            expanded_setup.assignments[element.role] = element.equipment_id
    for elements in to_planes.values():
        for element in elements:
            expanded_setup.assignments[element.role] = element.equipment_id
    unknown = [
        Issue(Severity.WARNING, "camino.desconocido", f"La plantilla no tiene el camino «{key}»; sus equipos se ignoran")
        for key in setup.paths
        if key not in template.paths
    ]
    used = {termination.port for termination in terminations} | {own.partition(".")[2] for own in to_planes}
    if setup.transitions and template.terminations is None and not to_planes:
        unknown.append(
            Issue(Severity.WARNING, "terminacion.desconocida", "La plantilla no deja puertos libres en las cargas del kit: las transiciones se ignoran")
        )
    elif dut is not None:
        for port in setup.transitions:
            if port not in used and port in ports:
                unknown.append(Issue(Severity.WARNING, "terminacion.desconocida", f"Las transiciones del puerto «{port}» no se usan en las medidas"))
    return ExpandedSetup(expanded_template, expanded_setup, paths, ports, unknown + transition_issues + plane_issues, terminations, to_planes)


def _terminations(
    template: SetupTemplate, setup: ConfiguredSetup, library: Library, dut_role: str | None, dut: Equipment | None, ports: list[str], endpoint
) -> tuple[list[Termination], dict[str, Role], list[Issue]]:
    """The free ports of the DUT of this measurement, their transitions (as roles) and the kit of their loads."""
    definition = template.terminations
    if definition is None or dut_role is None:
        return [], {}, []
    kit_ids = setup.ids_for(definition.kit) if definition.kit else []
    kit = library.unit(kit_ids[0]) if kit_ids else None
    found: list[Termination] = []
    roles: dict[str, Role] = {}
    issues: list[Issue] = []
    for text in definition.ports:
        resolved = endpoint(text)
        role, _, port = resolved.partition(".")
        if not port or port.startswith("#") or role not in template.roles:
            continue  # the DUT has fewer ports
        if role == dut_role:
            owner = dut
        else:  # a port of another equipment: the output of the JIG of a current probe (0.21)
            ids = setup.ids_for(role)
            owner = library.unit(ids[0]) if ids else None
        connector = library.port_connector(owner, port) if owner is not None else None
        termination = Termination(port, resolved, connector, kit=kit)
        holder = ResolvedPath(
            transition_place(port, 0)[:-2],
            PathDefinition(categories=list(definition.categories), label=f"Transición de {port}"),
            0,
            None,
            connector,
        )
        previous = connector
        for index, item in enumerate(setup.transitions.get(port, []), start=1):
            element = _resolve_element(holder, index, item.equipment, item.reversed, previous, library)
            termination.elements.append(element)
            previous = element.dut_connector
            roles[element.role] = Role(
                categories=list(definition.categories),
                label=f"Transición de {port} · {index}",
                description=f"Equipo {index} entre el puerto {port} del DUT (cuando queda libre) y la carga del kit",
            )
        issues.extend(holder.issues)
        found.append(termination)
    return found, roles, issues


def _port_transitions(
    template: SetupTemplate,
    setup: ConfiguredSetup,
    library: Library,
    dut_role: str | None,
    dut: Equipment | None,
    ports: list[str],
    terminated: set[str],
    towards: dict[str, Connector | None] | None = None,
) -> tuple[dict[str, list[PathElement]], dict[str, Role], list[Issue]]:
    """The transitions of the setup on the ports of the DUT that go to a plane (not to a load of the kit), from the DUT:
    the adapter between the BNC output of a current probe and the N plane of PR2 (0.21). ``dut.port`` → its elements.
    Without the DUT (the setup alone, in its editor) they are oriented from the plane they go to (``towards``: port →
    the connector of that plane)."""
    if dut_role is None or not setup.transitions:
        return {}, {}, []
    categories = list(template.terminations.categories) if template.terminations is not None else ["adaptador"]
    found: dict[str, list[PathElement]] = {}
    roles: dict[str, Role] = {}
    issues: list[Issue] = []
    for port in ports:
        items = setup.transitions.get(port, [])
        own = f"{dut_role}.{port}"
        if not items or own in terminated:
            continue
        plane = (towards or {}).get(port)
        if dut is None and plane is None:
            continue
        connector = library.port_connector(dut, port) if dut is not None else None
        holder = ResolvedPath(
            transition_place(port, 0)[:-2], PathDefinition(categories=categories, label=f"Transición de {port}"), 0, None, connector
        )
        if dut is None:
            elements = _from_plane(holder, items, plane, library)
        else:
            previous = connector
            elements = []
            for index, item in enumerate(items, start=1):
                element = _resolve_element(holder, index, item.equipment, item.reversed, previous, library)
                elements.append(element)
                previous = element.dut_connector
        for index, element in enumerate(elements, start=1):
            roles[element.role] = Role(
                categories=categories,
                label=f"Transición de {port} · {index}",
                description=f"Equipo {index} entre el puerto {port} del DUT y su plano de referencia",
            )
        issues.extend(holder.issues)
        found[own] = elements
    return found, roles, issues


def _from_plane(holder: ResolvedPath, items: list, plane: Connector | None, library: Library) -> list[PathElement]:
    """The transitions of a port of the DUT oriented from the plane they go to, when the DUT is not known: each one mates
    with the next one towards the plane (the BNC side of an N – BNC adapter towards the probe). In the order from the
    DUT, as with it; «invertido» keeps its meaning (its second port towards the DUT)."""
    elements: list[PathElement] = []
    following = plane
    for index in range(len(items), 0, -1):
        item = items[index - 1]
        element = _resolve_element(holder, index, item.equipment, False, following, library)  # its «vna_side» mates with the plane
        if element.equipment is not None and element.vna_side is not None and element.dut_side is not None:
            first, second = (port.name for port in library.ports_of(element.equipment))
            towards_dut = second if item.reversed else element.dut_side
            element.vna_side, element.dut_side = towards_dut, first if towards_dut == second else second
            element.reversed = element.vna_side == second
            element.automatic = element.reversed and not item.reversed
            element.vna_connector = library.port_connector(element.equipment, element.vna_side)
            element.dut_connector = library.port_connector(element.equipment, element.dut_side)
            following = element.vna_connector
        else:
            following = None
        elements.insert(0, element)
    return elements


def _termination_chain(termination: Termination) -> list[tuple[str, str]]:
    """Connections from the port of the DUT through its transitions (the load of the kit is not a role)."""
    connections, previous = [], termination.endpoint
    for element in termination.elements:
        if element.vna_side is None or element.dut_side is None:
            break
        connections.append((previous, f"{element.role}.{element.vna_side}"))
        previous = f"{element.role}.{element.dut_side}"
    return connections


def _path_roles(paths: list[ResolvedPath]) -> dict[str, Role]:
    roles = {}
    for path in paths:
        for element in path.elements:
            roles[element.role] = Role(
                categories=list(path.definition.categories),
                label=f"{path.label} · {element.index}",
                description=f"Equipo {element.index} de {path.label}, desde el VNA",
            )
    return roles



def termination_issues(expanded: ExpandedSetup, library: Library, title: str = "") -> list[Issue]:
    """The loads that the free ports of the DUT need from the kit: of its family and the other gender, one per port.

    ``title``: the measurement (a pair of ports of a coupler), at the start of each message.
    """
    from calelektra.core.connectors import FAMILIES, GENDERS

    if not expanded.terminations:
        return []
    prefix = f"{title}: " if title else ""  # only in the errors: the warnings are the same in every pair
    kit = expanded.terminations[0].kit
    if kit is None:
        ports = ", ".join(termination.port for termination in expanded.terminations)
        return [
            Issue(
                Severity.WARNING,
                "terminacion.kit",
                "Los puertos libres del DUT se terminan con las cargas de 50 Ω del kit de calibración: "
                "sin kit asignado no se comprueba que las tenga",
            )
        ]
    issues: list[Issue] = []
    family = library.field(kit, "familia_conector")
    loads = library.kit_loads(kit)
    needed: dict[str, tuple[str, list[str]]] = {}  # gender → (connector of the load, ports)
    for termination in expanded.terminations:
        load = termination.load_connector
        if load is None or not load.coaxial:
            continue
        end = termination.end_connector
        if family and interface_family(str(family)) != interface_family(load.family):
            issues.append(
                Issue(
                    Severity.ERROR,
                    "terminacion.familia",
                    f"{prefix}el puerto libre {termination.port} queda en {end.label() if end else '?'} y el kit «{kit.id}» es de "
                    f"{FAMILIES.get(str(family), family)}: añada una transición en ese puerto (setup, «Transiciones»)",
                    equipment_id=kit.id,
                )
            )
            continue
        needed.setdefault(load.gender, (load.label(), []))[1].append(termination.port)
    for gender, (label, ports) in needed.items():
        have = loads.get(gender, 0)
        if have == 0:
            issues.append(
                Issue(
                    Severity.ERROR,
                    "terminacion.carga",
                    f"{prefix}{' y '.join(ports)} necesita{'n' if len(ports) > 1 else ''} una carga {label} y el kit «{kit.id}» "
                    f"no tiene ninguna {GENDERS.get(gender, gender)} en uso: añada una transición o use otro kit",
                    equipment_id=kit.id,
                )
            )
        elif have < len(ports):
            issues.append(
                Issue(
                    Severity.WARNING,
                    "terminacion.cargas",
                    f"Los {len(ports)} puertos libres de cada medida necesitan cargas {label} y el kit «{kit.id}» tiene "
                    f"{have}: ponga otra carga de 50 Ω de ese conector",
                    equipment_id=kit.id,
                )
            )
    return issues
