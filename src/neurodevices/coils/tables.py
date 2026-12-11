"""Flat tables of the TMS coils, as CSV and JSON (``docs/formats.md``).

``coils.csv``: one row per coil (:data:`COIL_COLUMNS`), its identity and its drawing.
``coil_values.csv``: one row per statement (:data:`VALUE_COLUMNS`), the long format: every
value with its unit, source class, document and the words it was read from. Conflicting values
are separate rows; nothing is merged. ``coil_field_models.csv``: one row per field-model pointer
(:data:`FIELD_MODEL_COLUMNS`). Standard library only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from neurodevices.coils.spec import Coil, Document

__all__ = [
    "COIL_COLUMNS",
    "FIELD_MODEL_COLUMNS",
    "VALUE_COLUMNS",
    "coil_rows",
    "document_entries",
    "field_model_rows",
    "value_rows",
]

#: ``coils.csv``: name and meaning of each column, in order.
COIL_COLUMNS: tuple[tuple[str, str], ...] = (
    ("id", "the coil file's id"),
    ("name", "display name"),
    ("vendor", "manufacturer"),
    ("models", "the manufacturer's model names, ' | '-separated"),
    ("catalogue_numbers", "the manufacturer's part numbers, ' | '-separated"),
    ("status", "current, legacy or unknown"),
    ("shape", "the winding's layout (SCHEMA.md)"),
    ("cooling", "as the sources state; empty when none does"),
    ("sham", "none or placebo; empty when no source states it"),
    ("face", "flat, bent or concave; empty when no source states it"),
    ("handle", "in-plane or orthogonal; empty when no source states it"),
    ("core", "air or ferromagnetic; empty when no source states it"),
    ("stimulators", "the stimulators a source lists the coil for, ' | '-separated"),
    ("source_classes", "the classes of the coil's values, ' | '-separated"),
    ("num_values", "statements in coil_values.csv"),
    ("field_models", "pointers in coil_field_models.csv"),
    ("drawn", "true: the coil has a schematic drawing"),
    ("drawing_source", "the document whose values the drawing uses; empty without a drawing"),
    ("drawing_reason", "why the drawing uses that document, or why there is none"),
    ("conventions", "the drawing's drawn values: key=value mm (convention), ' | '-separated"),
    ("note", "the coil file's note"),
)

#: ``coil_values.csv``: name and meaning of each column, in order.
VALUE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("coil_id", "the coil file's id"),
    ("key", "what the value is (SCHEMA.md, 'Value keys')"),
    ("value", "as stated: a number in the key's unit, or the printed text"),
    ("unit", "the key's unit; empty for a count or text"),
    ("source_class", "manufacturer, regulatory, measured or compiled"),
    ("source", "the document's id (coils.json 'documents')"),
    ("where", "page, table or column in the document"),
    ("quote", "the words the value was read from, verbatim"),
    ("variant", "the model the value is stated for, when the file covers several"),
    ("drawing", "true: the schematic drawing uses this value"),
    ("note", "the statement's note"),
)

#: ``coil_field_models.csv``: name and meaning of each column, in order.
FIELD_MODEL_COLUMNS: tuple[tuple[str, str], ...] = (
    ("coil_id", "the coil file's id"),
    ("project", "who published the model and what it is"),
    ("format", "ccd, tcd or nifti"),
    ("licence", "as found; the model is not part of this collection"),
    ("repository", "where it is published"),
    ("commit", "the commit the path and hash were read at"),
    ("path", "the file's path in the repository"),
    ("sha256", "the file's sha256, as published"),
    ("bytes", "the file's size"),
    ("reference", "the publication that describes the model"),
    ("unit", "the coil unit the model was made from"),
    ("note", "the pointer's note"),
)


def coil_rows(coils: Sequence[Coil]) -> list[dict[str, Any]]:
    """One row per coil, :data:`COIL_COLUMNS`."""
    rows = []
    for c in coils:
        conventions = [
            f"{key}={c.drawn_values[key]:g} mm ({c.drawn[key]})" for key in sorted(c.drawn)
        ]
        rows.append(
            {
                "id": c.id,
                "name": c.name,
                "vendor": c.vendor,
                "models": list(c.models),
                "catalogue_numbers": list(c.catalogue_numbers),
                "status": c.status,
                "shape": c.shape,
                "cooling": c.cooling,
                "sham": c.sham,
                "face": c.face,
                "handle": c.handle,
                "core": c.core,
                "stimulators": list(c.stimulators),
                "source_classes": list(c.source_classes),
                "num_values": len(c.statements),
                "field_models": len(c.field_models),
                "drawn": c.geometry is not None,
                "drawing_source": c.drawing_source,
                "drawing_reason": c.drawing_reason,
                "conventions": conventions,
                "note": c.note,
            }
        )
    return rows


def value_rows(coils: Sequence[Coil]) -> list[dict[str, Any]]:
    """One row per statement, in coil then file order, :data:`VALUE_COLUMNS`."""
    return [
        {
            "coil_id": c.id,
            "key": s.key,
            "value": s.value,
            "unit": s.unit,
            "source_class": s.source_class,
            "source": s.source,
            "where": s.where,
            "quote": s.quote,
            "variant": s.variant,
            "drawing": c.used(s),
            "note": s.note,
        }
        for c in coils
        for s in c.statements
    ]


def field_model_rows(coils: Sequence[Coil]) -> list[dict[str, Any]]:
    """One row per field-model pointer, :data:`FIELD_MODEL_COLUMNS`."""
    return [
        {"coil_id": c.id, **{name: getattr(f, name) for name, _ in FIELD_MODEL_COLUMNS[1:]}}
        for c in coils
        for f in c.field_models
    ]


def document_entries(docs: Mapping[str, Document]) -> dict[str, dict[str, Any]]:
    """The documents, by id, as ``coils.json`` lists them."""
    return {
        d.id: {
            "class": d.source_class,
            "title": d.title,
            "url": d.url,
            "accessed": d.accessed,
            "sha256": d.sha256,
            "note": d.note,
        }
        for d in sorted(docs.values(), key=lambda d: d.id)
    }
