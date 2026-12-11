"""Device names as lookup keys, the same in every family: the normalised form, the vendor
renames of ``devices/vendors.toml`` and an index of devices by key. Standard library only."""

from __future__ import annotations

import functools
import re
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from importlib import resources
from typing import Any, Protocol, TypeVar

from neurodevices._loader import SpecError

#: The schema version ``devices/vendors.toml`` states.
VENDORS_SCHEMA_VERSION = 1
_VENDORS = "devices/vendors.toml"


def normalize_name(name: str) -> str:
    """A model name as a lookup key: lowercase, every run of other characters one ``_``.

    ``"Medtronic 3389"``, ``"medtronic_3389"`` and ``"Medtronic_3389"`` share a key.
    """
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def parse_vendor_renames(data: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    """Validate ``devices/vendors.toml``'s content: its ``renames``, ``(old, new)`` pairs.
    Raises :class:`~neurodevices._loader.SpecError` naming the file."""
    version = data.get("schema_version")
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or version != VENDORS_SCHEMA_VERSION
    ):
        raise SpecError(f"{_VENDORS}: schema_version must be {VENDORS_SCHEMA_VERSION}")
    if unknown := sorted(set(data) - {"schema_version", "renames"}):
        raise SpecError(f"{_VENDORS}: unknown key(s) {unknown}")
    raw = data.get("renames")
    if not isinstance(raw, list) or not all(
        isinstance(pair, list)
        and len(pair) == 2
        and all(isinstance(name, str) and name.strip() for name in pair)
        and pair[0] != pair[1]
        for pair in raw
    ):
        raise SpecError(f"{_VENDORS}: renames must be a list of [old, new] vendor names")
    return tuple((old, new) for old, new in raw)


@functools.cache
def vendor_renames() -> tuple[tuple[str, str], ...]:
    """``devices/vendors.toml``: ``(old, new)`` vendor names, as ``("St. Jude", "Abbott")``."""
    file = resources.files("neurodevices").joinpath(*_VENDORS.split("/"))
    text = file.read_text(encoding="utf-8")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SpecError(f"{_VENDORS}: not valid TOML: {exc}") from exc
    return parse_vendor_renames(data)


def rename_vendors(name: str) -> str:
    """``name`` with every old vendor name replaced by the current one (:func:`vendor_renames`):
    ``"St. Jude Directed 6172 (short)"`` -> ``"Abbott Directed 6172 (short)"``."""
    for old, new in vendor_renames():
        name = name.replace(old, new)
    return name


def name_keys(names: Sequence[str], renames: Iterable[tuple[str, str]] | None = None) -> list[str]:
    """The lookup keys of a device known by ``names`` (its display name first): each name and
    the display name with every renamed vendor spelled the old way, normalised, without
    repeats. ``renames`` defaults to :func:`vendor_renames`."""
    pairs = vendor_renames() if renames is None else renames
    first = names[0]
    old_names = [first.replace(new, old) for old, new in pairs if new in first]
    return list(dict.fromkeys(normalize_name(n) for n in [*names, *old_names]))


class _Device(Protocol):
    @property
    def id(self) -> str: ...


D = TypeVar("D", bound=_Device)


def index_by_key(
    items: Iterable[D], keys_of: Callable[[D], list[str]], error: type[ValueError], noun: str
) -> dict[str, D]:
    """Each of ``items`` under every one of its ``keys_of``. Raises ``error`` when one key
    would name two (``noun``: the devices' plural, for the message)."""
    index: dict[str, D] = {}
    for item in items:
        for key in keys_of(item):
            other = index.setdefault(key, item)
            if other is not item:
                raise error(f"{noun} {other.id!r} and {item.id!r} both answer to {key!r}")
    return index
