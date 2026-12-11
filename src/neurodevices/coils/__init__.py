"""TMS coils: one ``devices/coils/<id>.toml`` per model, the documents they cite in
``devices/coils/_documents.toml``.

Standard library only. ``devices/coils/SCHEMA.md`` is the field reference. Every value is a
statement with its source class and document; conflicting statements stay side by side. The
schematic drawing (:mod:`neurodevices.coils.mesh`, numpy) shows the casing outline and the
windings as rings where a manufacturer document states them: it is a schematic, not a field
model.
"""

from neurodevices.coils.spec import (
    CASING_FORMS,
    COOLINGS,
    CORES,
    DOCUMENTS_FILE,
    DRAWN_KEYS,
    FACES,
    HANDLES,
    KEYS,
    SCHEMA_VERSION,
    SHAMS,
    SHAPES,
    SOURCE_CLASSES,
    STATUSES,
    Casing,
    Coil,
    CoilSpecError,
    Document,
    FieldModel,
    Geometry,
    KeyInfo,
    Statement,
    Wing,
    all_coils,
    coil_from_toml,
    coils_dir,
    documents,
    documents_from_toml,
    find_coil,
    get_coil,
    load_coils,
    lookup_keys,
)

__all__ = [
    "CASING_FORMS",
    "COOLINGS",
    "CORES",
    "DOCUMENTS_FILE",
    "DRAWN_KEYS",
    "FACES",
    "HANDLES",
    "KEYS",
    "SCHEMA_VERSION",
    "SHAMS",
    "SHAPES",
    "SOURCE_CLASSES",
    "STATUSES",
    "Casing",
    "Coil",
    "CoilSpecError",
    "Document",
    "FieldModel",
    "Geometry",
    "KeyInfo",
    "Statement",
    "Wing",
    "all_coils",
    "coil_from_toml",
    "coils_dir",
    "documents",
    "documents_from_toml",
    "find_coil",
    "get_coil",
    "load_coils",
    "lookup_keys",
]
