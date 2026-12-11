"""TypeScript declarations of the npm package's JSON documents, from the build's JSON Schemas.

The index documents (``leads.json``, ``grids/arrays.json``, ``coils/coils.json``) are described
by ``src/neurodevices/schema/*.schema.json``; :func:`declarations` turns the schema of each
packaged family into TypeScript, so the types cannot drift from the schemas. It reads the subset
of JSON Schema those files use: ``type`` (one or a list), ``const``, ``enum``, ``oneOf``,
``anyOf``, ``$ref`` into ``$defs``, ``items`` (a tuple when ``minItems`` equals ``maxItems``),
``properties`` with ``required``, and ``additionalProperties``. Anything else raises
``ValueError`` rather than being guessed. The package's own ``manifest.json`` has no schema; its
type is :data:`MANIFEST_TYPES`, kept in step by hand with :func:`build_npm.build_package`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

#: Per family: its schema file, the name of the root type, and the names of the ``$defs`` that
#: become named types (any other definition is written inline).
FAMILY_TYPES: Mapping[str, tuple[str, str, Mapping[str, str]]] = {
    "leads": (
        "leads.schema.json",
        "LeadLibrary",
        {"lead": "Lead", "marker": "LeadMarker", "piece": "MarkerPiece"},
    ),
    "grids": ("arrays.schema.json", "ArrayLibrary", {"array": "CorticalArray"}),
    "coils": ("coils.schema.json", "CoilLibrary", {"coil": "Coil"}),
}

_KNOWN = {
    "$schema", "title", "description", "type", "const", "enum", "oneOf", "anyOf", "$ref",
    "$defs", "items", "minItems", "maxItems", "properties", "required", "additionalProperties",
    # Constraints TypeScript cannot state; they narrow the values, not the type.
    "pattern", "minimum", "exclusiveMinimum", "minLength", "uniqueItems",
}  # fmt: skip
_IDENTIFIER = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_LONGEST_TUPLE = 4

MANIFEST_TYPES = """\
/** One device family of the package (manifest.json, "families"). */
export interface PackageFamily {
  /** The family's index document, a path in the package. */
  index: string;
  /** The index's format and its version ("neurodevices.leads", 2). */
  format: string;
  format_version: number;
  /** The version of the family's device file schema. */
  schema_version: number;
  /** Bumped when the family's mesh or placement code changes what is drawn. */
  geometry_version: number;
  /** How many devices the index lists. */
  count: number;
  /** neurodevices.data_digest(family) of the data the files were built from. */
  data_digest: string;
  /** The index's content_hash. */
  content_hash: string;
  /** The family's mesh files: their format, its version (null: none), the facets around a
   * full circle, the folder that holds them, and how many there are. */
  mesh: {
    format: string;
    version: number | null;
    resolution: number;
    folder: string;
    count: number;
  };
  /** Placement cases every port of the family's placement code must reproduce. */
  fixtures: string[];
}

/** One file of the package (manifest.json, "files"). */
export interface PackageFile {
  path: string;
  sha256: string;
  bytes: number;
  /** The file's path in the neurodevices build it was copied from; null for a file the
   * package itself adds (package.json, README.md, LICENSE, index.d.ts). */
  build: string | null;
}

/** The package's manifest.json (format "neurodevices.npm"). */
export interface PackageManifest {
  format: "neurodevices.npm";
  format_version: 1;
  name: string;
  /** The package's version: neurodevices_version, written the way npm writes versions. */
  version: string;
  neurodevices_version: string;
  families: {
    leads?: PackageFamily;
    grids?: PackageFamily;
    coils?: PackageFamily;
  };
  /** sha256 of one line "<sha256> <bytes> <path>\\n" per entry of files, in order. */
  files_sha256: string;
  /** Every file of the package but manifest.json, sorted by path. */
  files: PackageFile[];
}
"""


def _literal(value: Any) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(_literal(v) for v in value) + "]"
    if isinstance(value, bool | int | float | str) or value is None:
        return json.dumps(value)
    raise ValueError(f"no TypeScript literal for {value!r}")


def _union(parts: list[str]) -> str:
    unique = list(dict.fromkeys(parts))
    return unique[0] if len(unique) == 1 else " | ".join(unique)


class _Writer:
    def __init__(self, defs: Mapping[str, Any], names: Mapping[str, str]) -> None:
        self.defs = defs
        self.names = names

    def type(self, schema: Mapping[str, Any], indent: str) -> str:
        if unknown := sorted(set(schema) - _KNOWN):
            raise ValueError(f"JSON Schema keywords not supported: {unknown}")
        if "$ref" in schema:
            name = str(schema["$ref"]).removeprefix("#/$defs/")
            if name not in self.defs:
                raise ValueError(f"unresolved $ref {schema['$ref']}")
            return self.names.get(name) or self.type(self.defs[name], indent)
        if "const" in schema:
            return _literal(schema["const"])
        if "enum" in schema:
            return _union([_literal(v) for v in schema["enum"]])
        for key in ("oneOf", "anyOf"):
            if key in schema:
                return _union([self.type(s, indent) for s in schema[key]])
        types = schema.get("type")
        if types is None:
            return "unknown"
        if isinstance(types, str):
            types = [types]
        return _union([self._of(t, schema, indent) for t in types])

    def _of(self, kind: str, schema: Mapping[str, Any], indent: str) -> str:
        if kind in ("number", "integer"):
            return "number"
        if kind in ("string", "boolean", "null"):
            return kind
        if kind == "array":
            item = self.type(schema.get("items", {}), indent)
            n = schema.get("minItems")
            if n is not None and n == schema.get("maxItems") and 0 < n <= _LONGEST_TUPLE:
                return "[" + ", ".join([item] * n) + "]"
            return f"({item})[]" if " | " in item else f"{item}[]"
        if kind == "object":
            return self.object(schema, indent)
        raise ValueError(f"JSON Schema type not supported: {kind!r}")

    def object(self, schema: Mapping[str, Any], indent: str) -> str:
        inner = indent + "  "
        required = set(schema.get("required", ()))
        lines = []
        for key, sub in schema.get("properties", {}).items():
            name = key if _IDENTIFIER.match(key) else json.dumps(key)
            optional = "" if key in required else "?"
            if description := sub.get("description"):
                lines.append(f"{inner}/** {description} */")
            lines.append(f"{inner}{name}{optional}: {self.type(sub, inner)};")
        extra = schema.get("additionalProperties")
        if isinstance(extra, Mapping):
            lines.append(f"{inner}[key: string]: {self.type(extra, inner)};")
        elif extra is None and "properties" in schema:
            lines.append(f"{inner}[key: string]: unknown;")
        if not lines:
            return "Record<string, never>" if extra is False else "Record<string, unknown>"
        return "{\n" + "\n".join(lines) + f"\n{indent}}}"


def _declare(name: str, schema: Mapping[str, Any], writer: _Writer) -> str:
    doc = schema.get("description") or schema.get("title")
    head = f"/** {doc} */\n" if doc else ""
    body = writer.type({k: v for k, v in schema.items() if k != "$defs"}, "")
    if body.startswith("{\n"):
        return f"{head}export interface {name} {body}\n"
    return f"{head}export type {name} = {body};\n"


def family_declarations(schema: Mapping[str, Any], root: str, names: Mapping[str, str]) -> str:
    """The TypeScript of one index document's schema: the root type and the named ``$defs``."""
    defs = schema.get("$defs", {})
    if missing := sorted(set(names) - set(defs)):
        raise ValueError(f"the schema has no $defs {missing}")
    writer = _Writer(defs, names)
    parts = [_declare(root, schema, writer)]
    parts += [_declare(names[d], defs[d], writer) for d in names]
    return "\n".join(parts)


def declarations(schemas: Mapping[str, Mapping[str, Any]], header: str) -> str:
    """``index.d.ts``: ``header`` (a comment), :data:`MANIFEST_TYPES`, then each family of
    ``schemas`` (family name to its parsed schema), in :data:`FAMILY_TYPES` order."""
    parts = [header.rstrip("\n") + "\n", MANIFEST_TYPES]
    for family, (_, root, names) in FAMILY_TYPES.items():
        if family in schemas:
            parts.append(family_declarations(schemas[family], root, names))
    return "\n".join(parts)
