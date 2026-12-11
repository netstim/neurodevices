"""Leads: DBS and sEEG electrodes, one ``devices/leads/<id>.toml`` per model.

Standard library only. ``devices/leads/SCHEMA.md`` is the field reference; tool-specific tables
are in :mod:`neurodevices.leads.consumers`.
"""

from neurodevices._sources import SOURCE_PATTERNS, source_kind
from neurodevices.leads.geometry import (
    SectionDiameters,
    contact_spans,
    derive_template_geometry,
    design_lead,
    levels_of,
    section_diameters,
)
from neurodevices.leads.spec import (
    SCHEMA_VERSION,
    Lead,
    LeadSpecError,
    MarkerPiece,
    Taper,
    TemplateGeometry,
    azimuth_deg,
    build_name_index,
    find_lead,
    get_lead,
    lead_from_toml,
    leads,
    leads_dir,
    load_leads,
    lookup_keys,
    name_index,
    normalize_name,
    parse_vendor_renames,
    rename_vendors,
    vendor_renames,
)

__all__ = [
    "SCHEMA_VERSION",
    "SOURCE_PATTERNS",
    "Lead",
    "LeadSpecError",
    "MarkerPiece",
    "SectionDiameters",
    "Taper",
    "TemplateGeometry",
    "azimuth_deg",
    "build_name_index",
    "contact_spans",
    "derive_template_geometry",
    "design_lead",
    "find_lead",
    "get_lead",
    "lead_from_toml",
    "leads",
    "leads_dir",
    "levels_of",
    "load_leads",
    "lookup_keys",
    "name_index",
    "normalize_name",
    "parse_vendor_renames",
    "rename_vendors",
    "section_diameters",
    "source_kind",
    "vendor_renames",
]
