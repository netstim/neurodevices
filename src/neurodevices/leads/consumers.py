"""Tool-specific tables over the leads: ``consumers/leads/<tool>.toml``.

What a tool does with a lead but is not the lead's geometry lives here, keyed by lead id:
OSS-DBS's class name and the parameters a tool sends it from the device file
(``ossdbs.toml``), Lead-DBS 4.0's DiODe solver and model order (``leaddbs4.toml``), Lead-DBS
3.2.1's file names and its template corrections (``leaddbs3.toml``). Each file has its own
``table_version`` and lists only the leads it says something about; a lead without a table
gets the defaults the parser documents. Every table is validated against the packaged leads on
load.
"""

from __future__ import annotations

import functools
import math
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib import resources
from types import MappingProxyType
from typing import Any, Literal, TypeVar, cast

from neurodevices._sources import source_kind
from neurodevices.leads.spec import Lead, LeadSpecError, leads

__all__ = [
    "OSSDBS_OVERRIDABLE",
    "TABLE_VERSIONS",
    "DiodeSolver",
    "LeadDBS3Correction",
    "LeadDBS3Model",
    "LeadDBS3Table",
    "LeadDBS4Table",
    "OssdbsOverride",
    "leaddbs3",
    "leaddbs4",
    "ossdbs_names",
    "ossdbs_overrides",
    "parse_leaddbs3",
    "parse_leaddbs4",
    "parse_ossdbs",
    "parse_ossdbs_overrides",
]

_T = TypeVar("_T")

#: The ``table_version`` each consumer file states.
TABLE_VERSIONS = {"leaddbs3.toml": 1, "leaddbs4.toml": 1, "ossdbs.toml": 1}

#: The OSS-DBS ``CustomParameters`` an ``ossdbs.toml`` override may name: each is one value of
#: the device file (``contact_spacing`` the gap of a lead with one gap throughout).
OSSDBS_OVERRIDABLE = frozenset({"tip_length", "contact_length", "contact_spacing", "lead_diameter"})

DiodeSolver = Literal["auto", "medtronic"]
_DIODE_SOLVERS: tuple[DiodeSolver, ...] = ("auto", "medtronic")


@dataclass(frozen=True)
class OssdbsOverride:
    """One OSS-DBS parameter a tool sends from the device file instead of OSS-DBS's own default
    for the lead's class: the device file has a primary source the default contradicts."""

    #: The ``CustomParameters`` key, one of :data:`OSSDBS_OVERRIDABLE`.
    parameter: str
    #: Why, in one line: the device file's value and OSS-DBS's default.
    reason: str
    #: The primary source, in the form of a lead's ``source`` item (``SCHEMA.md``).
    source: str


@dataclass(frozen=True)
class LeadDBS3Correction:
    """How Lead-DBS 3.2.1's template of a lead differs from the device file, which holds the
    corrected lead. ``leaddbs3.toml``'s header comment gives the full rule."""

    #: The diameter 3.2.1 states.
    v3_lead_diameter: float
    #: The corrected diameter: the device file's ``lead_diameter``.
    lead_diameter: float
    #: Why, with the primary source.
    reason: str
    #: 3.2.1's contacts and mesh turned this far about the axis, counterclockwise seen from the
    #: proximal end.
    roll_deg: float = 0.0
    #: How much longer the inactive tip is than 3.2.1's.
    shift_mm: float = 0.0
    #: The diameter 3.2.1's mesh is drawn at, where it is not ``v3_lead_diameter``.
    v3_mesh_diameter: float | None = None
    #: 1-based: the device's contact ``k`` is where 3.2.1 has contact ``contact_from[k - 1]``.
    #: Empty when the numbering is 3.2.1's.
    contact_from: tuple[int, ...] = ()
    #: 3.2.1's stated ``tip_diameter``, where it differs from the device file's tip; 3.2.1's
    #: mesh does not use it.
    v3_tip_diameter: float | None = None

    @property
    def contacts_moved(self) -> bool:
        """Whether 3.2.1's contacts sit elsewhere against the four markers than the device
        file's: a turn or a renumbering. A new diameter or a longer tip alone moves none."""
        return bool(self.roll_deg or self.contact_from)

    def __post_init__(self) -> None:
        if self.contact_from and sorted(self.contact_from) != list(
            range(1, len(self.contact_from) + 1)
        ):
            raise LeadSpecError(f"contact_from {self.contact_from} is not a renumbering")
        if self.contact_from and self.roll_deg:
            raise LeadSpecError("a correction either turns the segments or renumbers them")


@dataclass(frozen=True)
class LeadDBS3Model:
    """A lead as Lead-DBS 3.2.1 knows it."""

    #: 3.2.1's file stem (``<matfname>.mat``); the lead's id unless the table says otherwise.
    matfname: str
    #: Whether 3.2.1's ``ea_resolve_elspec.m`` defines the model; ``False`` unless the table
    #: says so.
    in_3_2_1: bool
    #: 3.2.1's display name, where it differs from the device's ``name``.
    name_3_2_1: str | None = None
    correction: LeadDBS3Correction | None = None


@dataclass(frozen=True)
class LeadDBS3Table:
    """``consumers/leads/leaddbs3.toml``."""

    #: Every lead, by id; a lead the file has no table for has the defaults.
    models: Mapping[str, LeadDBS3Model]


@dataclass(frozen=True)
class LeadDBS4Table:
    """``consumers/leads/leaddbs4.toml``."""

    #: Every lead id once, in the order Lead-DBS 4.0 lists them: the file's ``model_order``,
    #: then every lead it leaves out, by id.
    model_order: tuple[str, ...]
    #: The DiODe solver of each directional lead that has one, by id.
    diode_solver: Mapping[str, DiodeSolver]


class _Table:
    """Typed access to one consumer file; every error names the file and the table."""

    def __init__(self, filename: str, data: Mapping[str, Any], by_id: Mapping[str, Lead]):
        self.filename = filename
        self.data = data
        self.by_id = by_id
        want = TABLE_VERSIONS[filename]
        version = data.get("table_version")
        if isinstance(version, bool) or not isinstance(version, int) or version != want:
            raise self.fail(f"table_version must be {want}, not {version!r}")

    def fail(self, what: str) -> LeadSpecError:
        return LeadSpecError(f"{self.filename}: {what}")

    def tables(self, top_level: set[str]) -> dict[str, tuple[Lead, Mapping[str, Any]]]:
        """Each per-lead table with its lead; refuses an unknown id or top-level key."""
        out: dict[str, tuple[Lead, Mapping[str, Any]]] = {}
        for key, value in self.data.items():
            if key == "table_version" or key in top_level:
                continue
            if not isinstance(value, dict):
                raise self.fail(f"unknown top-level key {key!r}")
            if key not in self.by_id:
                raise self.fail(f"[{key}] names no lead")
            out[key] = (self.by_id[key], value)
        return out

    def fields(
        self, lead: Lead, table: Mapping[str, Any], required: set[str], optional: set[str]
    ) -> None:
        if unknown := sorted(set(table) - required - optional):
            raise self.fail(f"[{lead.id}]: unknown key(s) {unknown}")
        if missing := sorted(required - set(table)):
            raise self.fail(f"[{lead.id}]: missing key(s) {missing}")

    def text(self, where: str, value: Any) -> str:
        if not isinstance(value, str) or not value.strip():
            raise self.fail(f"{where} must be a non-empty string, not {value!r}")
        return value

    def number(self, where: str, value: Any) -> float:
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise self.fail(f"{where} must be a number, not {value!r}")
        if not math.isfinite(value):
            raise self.fail(f"{where} must be finite, not {value!r}")
        return float(value)


def _read(filename: str) -> dict[str, Any]:
    path = resources.files("neurodevices").joinpath("consumers", "leads", filename)
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise LeadSpecError(f"consumers/leads/{filename}: not valid TOML: {exc}") from exc


def _by_id(items: tuple[Lead, ...]) -> dict[str, Lead]:
    return {lead.id: lead for lead in items}


def _ossdbs(
    data: Mapping[str, Any], items: tuple[Lead, ...]
) -> tuple[dict[str, str], dict[str, Mapping[str, OssdbsOverride]]]:
    t = _Table("ossdbs.toml", data, _by_id(items))
    names: dict[str, str] = {}
    overrides: dict[str, Mapping[str, OssdbsOverride]] = {}
    for lead_id, (lead, table) in t.tables(set()).items():
        t.fields(lead, table, {"ossdbs_name"}, {"overrides"})
        names[lead_id] = t.text(f"[{lead_id}] ossdbs_name", table["ossdbs_name"])
        if "overrides" in table:
            overrides[lead_id] = _ossdbs_overrides(t, lead, table["overrides"])
    return names, overrides


def _ossdbs_overrides(t: _Table, lead: Lead, raw: Any) -> Mapping[str, OssdbsOverride]:
    where = f"[{lead.id}.overrides]"
    if not isinstance(raw, dict) or not raw:
        raise t.fail(f"{where} must be a non-empty table")
    out: dict[str, OssdbsOverride] = {}
    for parameter, entry in raw.items():
        at = f"{where} {parameter}"
        if parameter not in OSSDBS_OVERRIDABLE:
            raise t.fail(f"{at}: not one of {sorted(OSSDBS_OVERRIDABLE)}")
        if parameter == "contact_spacing" and not isinstance(lead.contact_spacing, float):
            raise t.fail(f"{at}: the lead's gaps differ, so no one value is its contact_spacing")
        if not isinstance(entry, dict) or set(entry) != {"reason", "source"}:
            raise t.fail(f"{at} must be {{ reason = ..., source = ... }}, not {entry!r}")
        source = t.text(f"{at} source", entry["source"])
        try:
            source_kind(source)
        except ValueError as exc:
            raise t.fail(f"{at}: {exc}") from exc
        out[parameter] = OssdbsOverride(
            parameter=parameter, reason=t.text(f"{at} reason", entry["reason"]), source=source
        )
    return MappingProxyType(out)


def parse_ossdbs(data: Mapping[str, Any], items: tuple[Lead, ...]) -> Mapping[str, str]:
    """Validate ``ossdbs.toml``'s content against ``items``: lead id -> OSS-DBS class name."""
    return MappingProxyType(_ossdbs(data, items)[0])


def parse_ossdbs_overrides(
    data: Mapping[str, Any], items: tuple[Lead, ...]
) -> Mapping[str, Mapping[str, OssdbsOverride]]:
    """Validate ``ossdbs.toml``'s content against ``items``: lead id -> its overrides by
    parameter, for the leads that have any."""
    return MappingProxyType(_ossdbs(data, items)[1])


def parse_leaddbs4(data: Mapping[str, Any], items: tuple[Lead, ...]) -> LeadDBS4Table:
    """Validate ``leaddbs4.toml``'s content against ``items``.

    ``model_order`` lists lead ids at most once each; the leads it leaves out follow, by id. A
    lead without a table has no DiODe solver.
    """
    t = _Table("leaddbs4.toml", data, _by_id(items))
    listed = data.get("model_order", [])
    if (
        not isinstance(listed, list)
        or not all(isinstance(lead_id, str) and lead_id in t.by_id for lead_id in listed)
        or len(set(listed)) != len(listed)
    ):
        raise t.fail("model_order must list lead ids, each at most once")
    order = [*listed, *sorted(set(t.by_id) - set(listed))]
    solvers: dict[str, DiodeSolver] = {}
    for lead_id, (lead, table) in t.tables({"model_order"}).items():
        t.fields(lead, table, set(), {"diode_solver"})
        if "diode_solver" in table:
            solver = table["diode_solver"]
            if solver not in _DIODE_SOLVERS:
                raise t.fail(f"[{lead_id}] diode_solver must be one of {_DIODE_SOLVERS}")
            if not lead.directional:
                raise t.fail(f"[{lead_id}] diode_solver on a lead that is not directional")
            solvers[lead_id] = cast(DiodeSolver, solver)
    return LeadDBS4Table(model_order=tuple(order), diode_solver=MappingProxyType(solvers))


_CORRECTION_KEYS = {
    "v3_lead_diameter",
    "lead_diameter",
    "reason",
    "roll_deg",
    "shift_mm",
    "v3_mesh_diameter",
    "contact_from",
    "v3_tip_diameter",
}


def _correction(t: _Table, lead: Lead, raw: Any) -> LeadDBS3Correction:
    where = f"[{lead.id}.correction]"
    if not isinstance(raw, dict):
        raise t.fail(f"{where} must be a table")
    if unknown := sorted(set(raw) - _CORRECTION_KEYS):
        raise t.fail(f"{where}: unknown key(s) {unknown}")
    if missing := sorted({"v3_lead_diameter", "lead_diameter", "reason"} - set(raw)):
        raise t.fail(f"{where}: missing key(s) {missing}")
    for key, default in (("roll_deg", 0.0), ("shift_mm", 0.0), ("contact_from", [])):
        if key in raw and raw[key] == default:
            raise t.fail(f"{where} {key} = {default!r} is the default; leave it out")
    contact_from = raw.get("contact_from", [])
    if not isinstance(contact_from, list) or not all(
        isinstance(k, int) and not isinstance(k, bool) for k in contact_from
    ):
        raise t.fail(f"{where} contact_from must be a list of contact numbers")

    def number(key: str) -> float:
        return t.number(f"{where} {key}", raw[key])

    def optional(key: str) -> float | None:
        return number(key) if key in raw else None

    v3_lead_diameter, lead_diameter = number("v3_lead_diameter"), number("lead_diameter")
    reason = t.text(f"{where} reason", raw["reason"])
    roll, shift = optional("roll_deg") or 0.0, optional("shift_mm") or 0.0
    mesh, tip = optional("v3_mesh_diameter"), optional("v3_tip_diameter")
    try:
        correction = LeadDBS3Correction(
            v3_lead_diameter=v3_lead_diameter,
            lead_diameter=lead_diameter,
            reason=reason,
            roll_deg=roll,
            shift_mm=shift,
            v3_mesh_diameter=mesh,
            contact_from=tuple(contact_from),
            v3_tip_diameter=tip,
        )
    except LeadSpecError as exc:  # the correction's own checks, unprefixed
        raise t.fail(f"{where} {exc}") from exc
    if correction.lead_diameter != lead.lead_diameter:
        raise t.fail(
            f"{where} lead_diameter {correction.lead_diameter} is not the device file's "
            f"{lead.lead_diameter}: the device file holds the corrected lead"
        )
    tip_now = lead.tip_diameter or lead.lead_diameter
    if correction.v3_tip_diameter is not None and not 0.0 < correction.v3_tip_diameter != tip_now:
        raise t.fail(
            f"{where} v3_tip_diameter {correction.v3_tip_diameter} must be positive and differ "
            f"from the device file's tip ({tip_now})"
        )
    if correction.shift_mm and lead.tip_is_contact:
        raise t.fail(f"{where} a tip that is a contact cannot be lengthened")
    return correction


def parse_leaddbs3(data: Mapping[str, Any], items: tuple[Lead, ...]) -> LeadDBS3Table:
    """Validate ``leaddbs3.toml``'s content against ``items``.

    A lead without a table, or a key a table leaves out, has the default: ``matfname`` the id,
    ``in_3_2_1`` false, no ``name_3_2_1``, no correction. A table that states a default is
    refused, so the file lists only what differs.
    """
    t = _Table("leaddbs3.toml", data, _by_id(items))
    tables = t.tables(set())
    models: dict[str, LeadDBS3Model] = {}
    none: Mapping[str, Any] = {}
    for lead_id, lead in t.by_id.items():
        table = tables[lead_id][1] if lead_id in tables else none
        if lead_id in tables:
            t.fields(lead, table, set(), {"matfname", "in_3_2_1", "name_3_2_1", "correction"})
            if not table:
                raise t.fail(f"[{lead_id}] is empty; leave it out")
        matfname = table.get("matfname", lead_id)
        if "matfname" in table and t.text(f"[{lead_id}] matfname", matfname) == lead_id:
            raise t.fail(f"[{lead_id}] matfname is set only where it differs from the id")
        in_3_2_1 = table.get("in_3_2_1", False)
        if not isinstance(in_3_2_1, bool):
            raise t.fail(f"[{lead_id}] in_3_2_1 must be true or false, not {in_3_2_1!r}")
        if "in_3_2_1" in table and not in_3_2_1:
            raise t.fail(f"[{lead_id}] in_3_2_1 = false is the default; leave it out")
        name = table.get("name_3_2_1")
        if name is not None and t.text(f"[{lead_id}] name_3_2_1", name) == lead.name:
            raise t.fail(f"[{lead_id}] name_3_2_1 is set only where it differs from the name")
        correction = (
            None if "correction" not in table else _correction(t, lead, table["correction"])
        )
        if not in_3_2_1 and (lead.directional or lead.levels or correction is not None):
            raise t.fail(
                f"[{lead_id}] a directional, levelled or corrected lead needs in_3_2_1 = true: "
                "a lead 3.2.1 lacks has no 3.2.1 template, and a directional one cannot be derived"
            )
        models[lead_id] = LeadDBS3Model(
            matfname=matfname, in_3_2_1=in_3_2_1, name_3_2_1=name, correction=correction
        )
    owners: dict[str, str] = {}
    for lead_id, model in models.items():
        if (other := owners.setdefault(model.matfname, lead_id)) != lead_id:
            raise t.fail(f"[{other}] and [{lead_id}] share the matfname {model.matfname!r}")
    return LeadDBS3Table(models=MappingProxyType(dict(sorted(models.items()))))


def _packaged(filename: str, parse: Callable[[Mapping[str, Any], tuple[Lead, ...]], _T]) -> _T:
    return parse(_read(filename), leads())


@functools.cache
def ossdbs_names() -> Mapping[str, str]:
    """``consumers/leads/ossdbs.toml``: lead id -> OSS-DBS class name, for the leads OSS-DBS
    models; a lead without a table has no class."""
    return _packaged("ossdbs.toml", parse_ossdbs)


@functools.cache
def ossdbs_overrides() -> Mapping[str, Mapping[str, OssdbsOverride]]:
    """``consumers/leads/ossdbs.toml``: for each lead that has any, the OSS-DBS parameters a
    tool sends from the device file instead of OSS-DBS's defaults, by parameter."""
    return _packaged("ossdbs.toml", parse_ossdbs_overrides)


@functools.cache
def leaddbs4() -> LeadDBS4Table:
    """``consumers/leads/leaddbs4.toml``."""
    return _packaged("leaddbs4.toml", parse_leaddbs4)


@functools.cache
def leaddbs3() -> LeadDBS3Table:
    """``consumers/leads/leaddbs3.toml``."""
    return _packaged("leaddbs3.toml", parse_leaddbs3)
