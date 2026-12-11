"""What every family's loader shares: typed reads whose errors name the file and the key, the
checks of a device file's header, and reading a folder of device files. Standard library only."""

from __future__ import annotations

import math
import re
import tomllib
from collections.abc import Mapping
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any, cast


class SpecError(ValueError):
    """A device or data file that does not load; the message names the file."""


#: A device id: lowercase letters and digits joined by single ``_``.
ID_RE = re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*")


class Reader:
    """Typed access to one parsed file; every error is an ``error`` that starts with ``name``."""

    def __init__(self, name: str, error: type[ValueError]) -> None:
        self.name = name
        self.error = error

    def fail(self, what: str) -> ValueError:
        return self.error(f"{self.name}: {what}")

    def table(
        self, where: str, value: Any, keys: tuple[frozenset[str], frozenset[str]]
    ) -> Mapping[str, Any]:
        """``value`` as a table of the ``(required, optional)`` ``keys``."""
        if not isinstance(value, dict):
            raise self.fail(f"{where} must be a table, not {value!r}")
        required, optional = keys
        if unknown := sorted(set(value) - required - optional):
            raise self.fail(
                f"{where}: unknown key(s) {unknown}; known: {sorted(required | optional)}"
            )
        if missing := sorted(required - set(value)):
            raise self.fail(f"{where}: missing key(s) {missing}")
        return value

    def text(self, key: str, raw: Any) -> str:
        if not isinstance(raw, str) or not raw.strip():
            raise self.fail(f"{key} must be a non-empty string, not {raw!r}")
        return raw

    def integer(self, key: str, raw: Any, minimum: int | None = None) -> int:
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise self.fail(f"{key} must be an integer, not {raw!r}")
        if minimum is not None and raw < minimum:
            raise self.fail(f"{key} must be at least {minimum}, not {raw}")
        return raw

    def number(self, key: str, raw: Any) -> float:
        if isinstance(raw, bool) or not isinstance(raw, int | float):
            raise self.fail(f"{key} must be a number, not {raw!r}")
        if not math.isfinite(raw):
            raise self.fail(f"{key} must be finite, not {raw!r}")
        return float(raw)

    def positive(self, key: str, raw: Any) -> float:
        value = self.number(key, raw)
        if value <= 0.0:
            raise self.fail(f"{key} must be positive, not {value!r}")
        return value

    def non_negative(self, key: str, raw: Any) -> float:
        value = self.number(key, raw)
        if value < 0.0:
            raise self.fail(f"{key} must not be negative, not {value!r}")
        return value

    def choice(self, key: str, raw: Any, choices: tuple[str, ...]) -> str:
        if raw not in choices:
            raise self.fail(f"{key} must be one of {list(choices)}, not {raw!r}")
        return cast(str, raw)

    def schema_version(self, data: Mapping[str, Any], version: int) -> None:
        """``data``'s ``schema_version`` is the integer ``version``."""
        found = data.get("schema_version")
        if isinstance(found, bool) or not isinstance(found, int) or found != version:
            raise self.fail(f"schema_version must be {version}, not {found!r}")


def check_header(
    r: Reader,
    device_id: str,
    data: Mapping[str, Any],
    keys: tuple[frozenset[str], frozenset[str]],
    family: str,
    version: int,
) -> None:
    """A device file's id, its top-level keys (``(required, optional)``), ``schema_version``
    and ``family``."""
    if ID_RE.fullmatch(device_id) is None:
        raise r.fail("an id is lowercase letters and digits joined by single '_'")
    required, optional = keys
    if unknown := sorted(set(data) - required - optional):
        raise r.fail(f"unknown key(s) {unknown}; known keys: {sorted(required | optional)}")
    if missing := sorted(required - set(data)):
        raise r.fail(f"missing key(s) {missing}")
    r.schema_version(data, version)
    if data["family"] != family:
        raise r.fail(f"family must be {family!r}, not {data['family']!r}")


def read_toml(path: Traversable | Path, error: type[ValueError]) -> dict[str, Any]:
    """The parsed TOML file ``path``; ``error`` naming the file when it is not valid TOML."""
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise error(f"{path.name}: not valid TOML: {exc}") from exc


def device_files(
    directory: Traversable | Path, skip: frozenset[str] = frozenset()
) -> list[Traversable | Path]:
    """The ``<id>.toml`` files of a device folder, sorted by name, without hidden ones and those
    named in ``skip``. Subfolders and other files are passed over."""
    return sorted(
        (
            path
            for path in directory.iterdir()
            if path.name.endswith(".toml")
            and not path.name.startswith(".")
            and path.name not in skip
            and path.is_file()
        ),
        key=lambda p: p.name,
    )
