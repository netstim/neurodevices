"""Build the files other tools read: ``python -m neurodevices.build OUT``.

Writes into ``OUT`` (``docs/formats.md`` describes every file):

- ``leads.json``: every lead's name, lookup keys, contacts, anchors, marker, what Lead-DBS 3.2.1
  files need, and mesh file;
- ``meshes/<id>.ndlm``: each lead's mesh for BrainDeer
  (:func:`~neurodevices.leads.export.leadmesh_bytes`);
- ``placement_cases.json``: the shared placement fixture (packaged with
  :mod:`neurodevices.leads`);
- the formats of :data:`EXPORTERS` (mesh files under ``export/``, drawings, tables, the JSON
  schemas), each optional and selectable with ``--formats``;
- the cortical arrays under ``grids/``, laid out as the leads: ``grids/arrays.json``,
  ``grids/placement_cases.json`` (packaged with :mod:`neurodevices.grids`),
  ``grids/meshes/<id>.ndam`` and each format under ``grids/<its folder>/``;
- the TMS coils under ``coils/``: ``coils/coils.json`` and each format under
  ``coils/<its folder>/`` (the mesh formats only for a coil with a schematic drawing; no STEP
  or Gmsh files);
- ``manifest.json``: every other file's size and sha256, and what became of each format.

``--families leads,grids,coils`` picks the device families (default: all).
"""

from neurodevices.build.builder import Incomplete, build, select_families
from neurodevices.build.cli import main
from neurodevices.build.families import (
    ARRAY_PLACEMENT_CASES,
    ARRAYS_FORMAT_VERSION,
    BRAINDEER_RESOLUTION,
    COILS_FORMAT_VERSION,
    LEADS_FORMAT_VERSION,
    PLACEMENT_CASES,
)
from neurodevices.build.formats import (
    EXPORTERS,
    Exporter,
    MissingExtra,
    NotExported,
    select_exporters,
)
from neurodevices.build.manifest import (
    COILS_ROOT,
    GRIDS_ROOT,
    MANIFEST_FORMAT_VERSION,
    content_hash,
    exporter_digest,
    files_hash,
)

__all__ = [
    "ARRAYS_FORMAT_VERSION",
    "ARRAY_PLACEMENT_CASES",
    "BRAINDEER_RESOLUTION",
    "COILS_FORMAT_VERSION",
    "COILS_ROOT",
    "EXPORTERS",
    "GRIDS_ROOT",
    "LEADS_FORMAT_VERSION",
    "MANIFEST_FORMAT_VERSION",
    "PLACEMENT_CASES",
    "Exporter",
    "Incomplete",
    "MissingExtra",
    "NotExported",
    "build",
    "content_hash",
    "exporter_digest",
    "files_hash",
    "main",
    "select_exporters",
    "select_families",
]
