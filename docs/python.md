# Python

Python 3.11 or newer.

```bash
pip install neurodevices
pip install "neurodevices[cad]"
pip install "neurodevices[fem]"
```

The first line gives the loaders, the meshes and every format but STEP and Gmsh; the extra `cad`
adds STEP solids (build123d), `fem` also tetrahedral meshes (Gmsh). The loaders need only the
standard library; meshes and placement need numpy. The device files are in
`src/neurodevices/devices/<family>/<id>.toml`, one per model; each family's `SCHEMA.md` there is
its field reference. There are three families: `leads`, `grids` (the cortical arrays: ECoG strips
and grids) and `coils`.

## Leads

`neurodevices.leads` holds the DBS and stereo-EEG leads
([`SCHEMA.md`](../src/neurodevices/devices/leads/SCHEMA.md)). `find_lead` finds a lead by any
name other tools store, also by an old vendor name (St. Jude for Abbott,
`src/neurodevices/devices/vendors.toml`).

```python
from neurodevices.leads import contact_spans, find_lead
from neurodevices.leads.consumers import ossdbs_names
from neurodevices.leads.export import stl_bytes
from neurodevices.leads.mesh import lead_mesh

lead = find_lead("Medtronic 3389")
print(lead.id, lead.num_contacts, lead.lead_diameter)
print(lead.template.coords_mm[0])  # contact 1's centre in the lead's frame, mm
print(contact_spans(lead)[0])  # (z0, z1) of the first level
print(ossdbs_names()[lead.id])  # the lead's class name in OSS-DBS
parts = lead_mesh(lead)  # contacts, marker pieces and insulation, labelled
with open(f"{lead.id}.stl", "wb") as f:
    f.write(stl_bytes(lead.id, parts))
```

```text
medtronic_3389 4 1.27
(0.0, 0.0, 2.25)
(1.5, 3.0)
Medtronic3389Custom
```

Each lead has its own frame: tip at the origin, axis along `+z`, `+y` towards the orientation
marker of a directional lead ([`formats.md`](formats.md#the-leads-frame)).
`neurodevices.leads.place.fit_lead_transform` places a lead on contact positions measured in an
image. Tables that belong to one tool (OSS-DBS class names and parameters, Lead-DBS
specifics) are in `src/neurodevices/consumers/leads/`, keyed by lead id.

## Cortical arrays

`neurodevices.grids` holds the cortical arrays
([`SCHEMA.md`](../src/neurodevices/devices/grids/SCHEMA.md)). The loader gives contact centres
in the array's own frame; `neurodevices.grids.mesh` draws the flat array as named parts, and
`neurodevices.grids.place` fits it rigidly to measured contact positions or draws it bent
through them.

```python
import numpy as np

from neurodevices.grids import find_array
from neurodevices.grids.mesh import array_mesh
from neurodevices.grids.place import conform_array, fit_array

array = find_array("FG20C-SP10X-000")  # Ad-Tech 4 x 5 grid
print(array.name, array.num_contacts, array.contact.exposed_diameter)
parts = array_mesh(array)  # contact_1 ... contact_20, sheet; contact faces in z = 0

# Contact centres as measured on a CT; here the flat ones laid on an 80 mm sphere.
flat = np.asarray(array.coords_mm)
centre = flat.mean(axis=0) - [0.0, 0.0, 80.0]
measured = centre + 80.0 * (flat - centre) / np.linalg.norm(flat - centre, axis=1)[:, None]
fit = fit_array(array, measured)  # rigid: rotation and shift, residual per contact
bent = conform_array(array, measured, toward=centre)  # drawn through every measured contact
print(f"rigid fit RMS {fit.rms_mm:.2f} mm, {len(bent.parts)} parts bent")
```

```text
Ad-Tech FG20C-SP10X-000 20 2.3
rigid fit RMS 1.29 mm, 21 parts bent
```

## TMS coils

`neurodevices.coils` holds the TMS coils
([`SCHEMA.md`](../src/neurodevices/devices/coils/SCHEMA.md)): each value with its source class
(manufacturer, regulatory, measured, compiled) and the words it was read from. Conflicting
values stay side by side. Where a manufacturer document states the casing and the winding,
`neurodevices.coils.mesh` draws a schematic: the casing outline and the windings as rings. It is
not a field model; the files point to published field models instead (SimNIBS's, with commit,
path and sha256).

```python
from neurodevices.coils import find_coil

coil = find_coil("MagVenture C-B60")
print([(s.source, s.value) for s in coil.values("winding.height")])
```

```text
[('mv2011', 11.0), ('k160309', 12.0)]
```

## The data digest

`neurodevices.data_digest()` is one hex digest over the TOML files the lead loaders read (the
lead files, their consumer tables and the shared `vendors.toml`; not `SCHEMA.md`) and
`neurodevices.GEOMETRY_VERSION` (bumped when the lead mesh or placement code changes what it
draws or computes); `data_digest("grids")` is the cortical arrays', `data_digest("coils")` the
TMS coils' (with `devices/coils/_documents.toml`). Every build writes them next to the package
version; tools that store a device should store them too
([`formats.md`](formats.md#the-data-digest)).
