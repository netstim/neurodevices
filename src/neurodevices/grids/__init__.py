"""Cortical arrays: ECoG strips and grids, one ``devices/grids/<id>.toml`` per model.

The family is ``grids`` (its folders and key); each device is a cortical array, a strip or a
grid.

Standard library only. ``devices/grids/SCHEMA.md`` is the field reference. Meshes are in
:mod:`neurodevices.grids.mesh`, placement onto measured contacts in
:mod:`neurodevices.grids.place` (both need numpy).
"""

from neurodevices.grids.spec import (
    DRAWABLE,
    EDGES,
    ORDERS,
    SCHEMA_VERSION,
    ArraySpecError,
    Contact,
    CorticalArray,
    Edge,
    Layout,
    Order,
    Outline,
    Sheet,
    Tail,
    all_arrays,
    array_from_toml,
    arrays_dir,
    find_array,
    get_array,
    grid_cells,
    load_arrays,
    lookup_keys,
)

__all__ = [
    "DRAWABLE",
    "EDGES",
    "ORDERS",
    "SCHEMA_VERSION",
    "ArraySpecError",
    "Contact",
    "CorticalArray",
    "Edge",
    "Layout",
    "Order",
    "Outline",
    "Sheet",
    "Tail",
    "all_arrays",
    "array_from_toml",
    "arrays_dir",
    "find_array",
    "get_array",
    "grid_cells",
    "load_arrays",
    "lookup_keys",
]
