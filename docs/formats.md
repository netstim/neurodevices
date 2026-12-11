# Build outputs and their formats

`python -m neurodevices.build OUT` writes the files below into `OUT`. Every file is rebuilt from
the device files; two builds of the same source on the same machine are byte-identical. On another
CPU, numpy's vector code can leave a residual of about 1e-17 where a normal component of a GLB
(or STL) file is 0; everything else is expected to match to the bit (`tools/build_hashes.py`;
the CI workflow runs the check on Linux, macOS and Windows). All lengths are millimetres.
All binary numbers are little-endian. JSON files are UTF-8.

```
OUT/
  leads.json                  index of every lead (format "neurodevices.leads")
  meshes/<id>.ndlm            each lead's mesh, for viewers (format "neurodevices.leadmesh")
  placement_cases.json        the placement fixture (src/neurodevices/leads/placement_cases.json)
  export/ply/<id>.ply         the same lead, finer, as binary PLY            (format ply)
  export/stl/<id>.stl         ... as binary STL                              (stl)
  export/glb/<id>.glb         ... as binary glTF 2.0                         (glb)
  export/obj/<id>.obj, .mtl   ... as Wavefront OBJ and its materials         (obj)
  export/vtp/<id>.vtp         ... as VTK XML PolyData                        (vtp)
  export/gifti/<id>.surf.gii, .label.gii  ... as a GIFTI surface and labels  (gifti)
  export/svg/<id>.svg         dimension drawing                              (svg)
  export/step/<id>.step       exact solids, STEP AP214                       (step; extra cad)
  export/msh/<id>.msh         tetrahedral mesh of the solids, Gmsh 4.1       (msh; extra fem,
                                                                             on request)
  tables/leads.csv, contacts.csv, leads.json, contacts.json  flat tables     (tables)
  schema/lead.schema.json, leads.schema.json  JSON Schemas                   (schema)
  grids/                      the cortical arrays (ECoG strips and grids), laid out as above:
    arrays.json               index of every array (format "neurodevices.arrays")
    placement_cases.json      the array placement fixture
                              (src/neurodevices/grids/placement_cases.json)
    meshes/<id>.ndam          each array's mesh, for viewers (format "neurodevices.arraymesh")
    export/<format>/<id>.*    the formats above, the same files per array (ply, stl, glb, obj
                              and mtl, vtp, gifti, svg, step, msh)
    tables/arrays.csv, array_contacts.csv, arrays.json, array_contacts.json   (tables)
    schema/grid.schema.json, arrays.schema.json                              (schema)
  coils/                      the TMS coils:
    coils.json                index of every coil (format "neurodevices.coils")
    export/<format>/<id>.*    ply, stl, glb, obj and mtl, vtp, gifti: the schematic drawing,
                              only for a coil that has one; svg: every coil's data sheet
    tables/coils.csv, coil_values.csv, coil_field_models.csv and .json       (tables)
    schema/coil.schema.json, coils.schema.json                               (schema)
  manifest.json               size and sha256 of every file the build wrote, what became of
                              each format and family
```

`tools/npm/build_npm.py` packs a part of a build as the npm package `@netstim/neurodevices`
([The npm package](#the-npm-package-netstimneurodevices)).

Each device family has its own root: the leads' is `OUT` itself, the cortical arrays' is
`OUT/grids/`, the TMS coils' `OUT/coils/`. Under its root a family's files are laid out the same
way, and no array or coil file can take a lead's path (they are all under `grids/` and `coils/`,
folders no lead output uses). `--families leads,grids,coils` picks the families
(default: all; `--families leads` writes exactly the lead files above).

`leads.json`, `meshes/` and `placement_cases.json` are always written with the lead family, and
`grids/arrays.json`, `grids/meshes/` and `grids/placement_cases.json` with the arrays, and
`coils/coils.json` with the coils; BrainDeer reads them. The others are formats of the build's
exporter table (`neurodevices.build.EXPORTERS`), named in parentheses above; each writes every
family it has a writer for.

Options: `--resolution N` (facets around a full circle in `meshes/`, default 48),
`--export-resolution N` (in the mesh formats under `export/`, default 72),
`--formats a,b,...` (build only these formats, `all`, or `none` for no format at all; default:
every format not marked "on request"), `--list-formats` (the table, with what each needs).

A format may need an optional dependency group (`pip install 'neurodevices[<extra>]'`). Without
it the format is skipped and the manifest says so; asked for by name with `--formats`, the build
stops with an error instead. A slow format is built only on request. `--formats ""`, and
`none` together with other names, are errors. A format that cannot write a device, because the
solid cannot be built (`neurodevices.leads.cad.SolidNotBuildable`) or Gmsh fails on it
(`neurodevices.leads.fem.MeshFailed`), raises `neurodevices.build.NotExported`; `build()` lists
the device in the manifest (`families.<family>.missing`; status `partial`) and writes the
others, while the command stops before writing anything: every format must write every device.
Any other error stops the build. The command reports a data, argument or missing-extra error,
and each device a format has no file for (`<format>: no file for <id>: <reason>`), as `error:`
lines on stderr and exits with status 1, leaving `OUT` as it was; argparse's own errors (an
unknown option, no `OUT`) exit with status 2. A device file's error names the file
(`<id>.toml: ...`). A build writes into a new folder beside `OUT` and puts it in `OUT`'s place
when it is complete, so `OUT` holds exactly what the manifest lists, from one build; a failed
build leaves `OUT` as it was. `OUT` must not exist, be empty or hold an
earlier build (its `manifest.json`); any other folder is refused.

## The lead's frame

Every mesh and every point is in the lead's own frame: the tip at `z = 0`, the axis on
`x = y = 0` along `+z` (proximal), `+y` towards the orientation marker of a directional lead.
Placing a lead into a reconstruction is the job of `neurodevices.leads.place.fit_lead_transform`
(described in `placement_cases.json`'s `README`). A placement that mirrors (`mirrors` in a case:
the 3x3 part's determinant is negative) turns every triangle inside out; a viewer reverses each
triangle's winding then (`neurodevices.leads.place.place_faces`).

## `leads.json`

```json
{
 "format": "neurodevices.leads",
 "format_version": 2,
 "schema_version": 1,
 "neurodevices_version": "0.1.0",
 "data_digest": "<64 hex digits>",
 "content_hash": "<64 hex digits>",
 "units": "mm",
 "frame": "...",
 "lookup": {"normalize": "...", "vendor_renames": [["St. Jude", "Abbott"]]},
 "mesh": {"format": "neurodevices.leadmesh", "version": 1, "resolution": 48, "shaft_top": 70.0},
 "leads": [ ... one object per lead, sorted by id ... ]
}
```

- `format_version` changes when a reader written for the old one would misread the file.
  `schema_version` is the lead files' (`SCHEMA.md`). Version 2 (this one) moved each lead's
  `leaddbs3` object into `consumers` and added `data_digest`.
- `data_digest`: `neurodevices.data_digest()`, which identifies the data and the geometry code
  the files were built from (see [The data digest](#the-data-digest)). Two builds with the same
  digest draw and place every lead the same way.
- `content_hash`: the sha256 (hex) of the file's own bytes with this value replaced by 64 `0`
  characters. Each lead's `mesh.sha256` covers its mesh file, so the hash pins the whole set.
- `mesh.shaft_top`: where a shaft ends unless the lead reaches higher (each mesh file states
  its own).

### Finding a lead by name

A reconstruction stores a model name (`"Medtronic 3389"`, `"medtronic_3389"`,
`"St. Jude Directed 6172 (short)"`). To find the lead:

1. normalize the name: lowercase; replace every run of characters other than `a`-`z` and `0`-`9`
   with one `_`; strip leading and trailing `_` (Python:
   `re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")`);
2. look the result up among all leads' `keys`. Keys are unique across leads.

`keys` holds the normalized name, the normalized id and, for each `[old, new]` pair of
`lookup.vendor_renames` whose `new` occurs in the name (case-sensitive), the normalized name with
`new` replaced by `old`; so `"St. Jude Directed 6172 (short)"` finds `abbott_directed_05`. The
renames are `src/neurodevices/devices/vendors.toml`. `neurodevices.leads.find_lead` and
`name_index` use exactly these keys (`neurodevices.leads.lookup_keys`); the loader refuses two
leads that share one. A name no key matches is a lead the library does not have.

### One lead

| Key | Type | Meaning |
| --- | --- | --- |
| `id` | string | The lead file's id (`SCHEMA.md`); stable. |
| `name`, `vendor`, `group` | string | Display name, manufacturer, finer group. |
| `keys` | list of strings | Lookup keys, see above. |
| `note` | string or null | One sentence for users (what the model leaves out). |
| `num_contacts` | int | Contacts, numbered 1.. as the device numbers them. |
| `directional` | bool | Segmented contacts. |
| `tip_is_contact` | bool | The tip is contact 1. |
| `levels` | list of lists of ints | Contacts by level, distal first; a ring is a level of one. |
| `lead_diameter` | number | Body diameter. A reconstruction saves its `x` and `y` points `lead_diameter / 2` from `head`. |
| `contact_diameter`, `tip_diameter`, `gap_diameter` | number | Diameters of the contacts, the tip and the insulation between contacts (equal to `lead_diameter` unless the lead is stepped). |
| `contact_length`, `tip_length` | number | Axial length of one contact; of the tip (contact 1 when `tip_is_contact`, else the inactive part below it). |
| `anchors` | object | `head`, `tail`, `x`, `y`: the four `[x, y, z]` points a placement fits to a reconstruction's saved markers, as stored in the lead file. |
| `contacts` | list of `[x, y, z]` | Contact centres, contact 1 first. |
| `segment_arc` | number or null | Angular width in degrees of each segmented contact; null on a non-directional lead. |
| `marker` | object or null | The orientation marker of a directional lead, else null. |
| `consumers` | object | What one tool needs of the lead, by tool. Today only `leaddbs3` (below). |
| `mesh` | object | `file` (relative to `leads.json`), `sha256`, `bytes`, and `parts`: how many parts of each kind the file holds (`contact`, `marker`, `insulation`). |

`marker`:

| Key | Type | Meaning |
| --- | --- | --- |
| `position` | number | Distance from the tip to the marker's centre (`marker_position`). |
| `source` | string | Where the marker's shape comes from. |
| `pieces` | list | The pieces, distal first, as drawn in the mesh (`marker 1`, `marker 2`, ...). |

A piece: `z` `[z0, z1]` its axial extent (finite: an open-ended piece is cut at the shaft's top,
and `open_ended` is true); `facing` the 1-based contact whose azimuth it is centred on (null for a
full ring); `arc` its width in degrees, or `[width at z0, width at z1]` for a tapered piece;
`edge` a tapered piece's straight edge in degrees from the facing contact's azimuth (null
otherwise); `taper` how a tapered piece's width changes, `"linear"` or `"plane"` (null otherwise;
added to format version 2 without a version change, since viewers draw the mesh files);
`stripe` true when the piece is printed on the insulation and does not show on CT.
`SCHEMA.md` ("Marker") has the full meaning.

`consumers.leaddbs3` (from `consumers/leads/leaddbs3.toml`), what a reader of Lead-DBS 3.2.1
reconstructions needs:

| Key | Type | Meaning |
| --- | --- | --- |
| `contacts_moved` | bool | 3.2.1's template of this lead puts its contacts elsewhere against the four markers than `contacts` and `anchors` do: the device file corrects it by a turn or a renumbering (Aleva directSTIM, Boston Cartesia X/HX). A corrected diameter or tip alone moves no contact and leaves this false. |

A reconstruction saved by 3.2.1 (or by a tool that kept 3.2.1's template) stores, next to its four
markers, contact centres laid out 3.2.1's way. For a lead with `contacts_moved`, a reader that
draws the lead from this library and lists its contacts takes the contact centres from the
markers instead, as Lead-DBS 4.0 does when it loads such a file: when all four markers are present
and finite, the contacts are `neurodevices.leads.place.resolve_contacts(anchors, contacts,
markers)` (Lead-DBS 3.2.1's `ea_resolvecoords`: solve `E X = M` for the 4x4 matrices of the
homogeneous rows of `anchors` and of the saved `head`, `tail`, `x`, `y`, then each contact is
`(X^T [c, 1])[0:3]`). Otherwise the stored centres stay. A file that already holds the resolved
centres comes out unchanged. `placement_cases.json` has each case's `resolved_contacts`.

## `meshes/<id>.ndlm`: format `neurodevices.leadmesh`, version 1

| Offset | Size | Content |
| --- | --- | --- |
| 0 | 4 | ASCII `NDLM` |
| 4 | 4 | `uint32` version, `1` |
| 8 | 4 | `uint32` *H*, the header's length in bytes, a multiple of 4 |
| 12 | *H* | JSON header, UTF-8, padded with spaces |
| 12 + *H* | ... | body |

Header:

```json
{"format": "neurodevices.leadmesh", "version": 1, "lead": "medtronic_3389", "units": "mm",
 "resolution": 48, "shaft_top": 70.0, "index_type": "uint16",
 "vertex_count": 1234, "triangle_count": 2400,
 "positions_offset": 0, "triangles_offset": 14808,
 "parts": [{"kind": "contact", "index": 1, "name": "contact 1",
            "first_vertex": 0, "vertex_count": 98, "first_triangle": 0, "triangle_count": 192,
            "outer_triangle_count": 96},
           ...]}
```

Body, offsets relative to its start:

- at `positions_offset`: `vertex_count` × 3 `float32`, `x y z` per vertex, all parts one after
  another;
- at `triangles_offset`: `triangle_count` × 3 indices of `index_type` (`uint16` or `uint32`),
  three per triangle, counterclockwise seen from outside. **Indices are 0-based within their
  part**: triangle `t` of a part refers to vertices `first_vertex + i`.

The file ends after the last index. A part's vertices are
`first_vertex .. first_vertex + vertex_count - 1`, its triangles
`first_triangle .. first_triangle + triangle_count - 1`.

Parts come in this order: contacts by number (`kind` `"contact"`, `index` = contact number),
then marker pieces (`"marker"`, `index` = place in `marker.pieces`), then insulation
(`"insulation"`, numbered from the tip up). Each part is one or more closed solids (a marker
piece that crosses a change of radius is one solid per radius). Together they fill the lead
once; where two parts meet they share a boundary but not vertices.

The first `outer_triangle_count` triangles of each part lie on the lead's outer surface; the rest
lie inside the lead. Outer: a part's side (the domed tip included), the ring of a cap outside a
narrower part across it (the step of a stepped lead, such as SmartFlow's or SNEX-100's), and a
cap nothing lies across (the shaft's top). Inside: a cap against a part as wide or wider, the
disc of a step cap inside the narrower part, and the walls from the edges of a segment, the
insulation between segments or a marker piece to the axis. The outer triangles of all parts
together close the lead's surface, except that where two parts meet on a circle about the axis
with different vertices there (a ring next to a level of segments) the two rows of vertices do
not coincide (no shared vertices, chords a few micrometres apart). A viewer that draws the
insulation translucent draws only the outer triangles of every part, so no inner wall and no
contact's cap shows through it.

The format's version, like `leads.json`'s `format_version`, changes only when an older reader
would misread the file.

## `export/`: PLY, STL, GLB

The same parts at `--export-resolution`, in mm, in the lead's frame.

- **PLY**: `format binary_little_endian 1.0`; `element vertex` with `float x, y, z`; `element
  face` with `list uchar uint vertex_indices` and `ushort part`. `part` is the place (0-based) of
  the face's part in the header's `comment part <n> <kind> <index>` lines. Vertex indices are
  global.
- **STL**: binary; the 80-byte header names the lead; each triangle's unit normal follows its
  winding; the attribute word is 0. STL holds no part information.
- **GLB**: glTF 2.0, one JSON and one BIN chunk. Scene 0 has one root node named by the lead id
  with `scale` `[0.001, 0.001, 0.001]` (glTF's unit is the metre; the buffers keep mm), and one
  child node per part, named like the part (`"contact 1"`), with a mesh of the same name. Each
  mesh is one indexed triangle primitive (`mode` 4) with a `POSITION` accessor (with `min` and
  `max`) and `uint16` or `uint32` indices, and one material per part kind (`contact`, `marker`,
  `insulation`, metallic-roughness), and `stripe` (not metallic) for a marker piece the lead file
  marks `stripe = true`: ink printed on the insulation, not a metal band (Aleva directSTIM). Each primitive has a `NORMAL` accessor (`float32`, unit
  length, one per vertex): at each corner the angle-weighted mean of the normals of the faces
  round the vertex within 30 deg of the corner's own face, so curved surfaces are smooth and
  edges sharper than 30 deg (a contact's side against its cap, a segment's side against its wall)
  stay sharp; parts are separate primitives, so part borders are sharp too. A vertex on a sharp
  edge is written once per side, and vertices no face uses are left out, so the GLB's vertex
  indices differ from the other formats'; its triangles are the same, in the same order.

## `export/obj/`: Wavefront OBJ and MTL

`<id>.obj` is text, ASCII, `\n` line ends: a comment naming the lead, `mtllib <id>.mtl`, then per
part an object and a group of the same name, `o contact_1` and `g contact_1` (`<kind>_<index>`),
its vertices (`v x y z`, each the shortest decimal that reads back to the same float32), `usemtl
<material>` (the part kind, or `stripe` for a printed marker piece, as in the GLB) and its triangles (`f a b c`, 1-based, counterclockwise seen from outside). Indices count
over the whole file. Parts come in the order of the `.ndlm` file.

`<id>.mtl` has one material per material the lead uses (`contact`, `marker`, `insulation`,
`stripe`): `Kd`
is the GLB material's base colour, the same numbers (Blender reads `Kd` as linear, as glTF's base
colour is, so the two imports look alike), `Pm` and `Pr` its metallic and roughness (the PBR
extension Blender reads).

## `export/vtp/`: VTK XML PolyData

`<id>.vtp`, `VTKFile type="PolyData" version="0.1"`, little-endian, arrays in the inline `binary`
encoding (base64 of a `UInt32` byte count and the values). Points `Float32`, the triangles as
`Polys` (`Int32` connectivity and offsets), and cell data:

| Array | Type | Value per triangle |
| --- | --- | --- |
| `part` | Int32 | the part's place in the file, 0-based (the order of the `.ndlm` file); the active scalars |
| `kind` | Int32 | 0 contact, 1 marker (metal), 2 insulation, 3 printed stripe (a marker piece with `stripe = true`; its `index` is its place among the marker pieces) |
| `index` | Int32 | the part's index within its kind (a contact's number) |
| `outer` | UInt8 | 1 on the lead's outer surface (`outer_triangle_count` of the `.ndlm` file), else 0 |

A comment after the XML declaration names the lead, lists the `kind` codes and the `part` values
with their names. The field data holds a `String` array `kind_names` (ascii), the meaning of
each `kind` code by code: `contact`, `marker (metal)`, `insulation`, `printed stripe`.

## `export/gifti/`: GIFTI surface and part labels

GIFTI 1.0, arrays `Base64Binary`, little-endian, row major. `<id>.surf.gii` holds two arrays:
`NIFTI_INTENT_POINTSET` (float32, `N x 3`, mm, the lead's frame; its transform is the identity
between two `NIFTI_XFORM_UNKNOWN` spaces, as the lead is in its own frame, not in a scan's) and
`NIFTI_INTENT_TRIANGLE` (int32, `T x 3`, 0-based, counterclockwise seen from outside). The file
metadata names the lead (`lead`) and the unit.

`<id>.label.gii` carries the parts: one `NIFTI_INTENT_LABEL` int32 array with a key per vertex
of the surface, and a label table where key `n + 1` is part `n` (named like `contact 1`; a printed stripe
`marker 1 (printed stripe)`; in its material's GLB base colour converted to sRGB, since label colours are shown as given) and key 0 is `???` (no vertex has it). Parts share no vertices, so a
per-vertex label assigns every triangle to exactly one part. Labels go in their own file because
that is how GIFTI tools (Connectome Workbench, FreeSurfer, nilearn) pair a surface with a
labelling: a surface file holds only its geometry, and one file per part would split each lead
into dozens of files.

## `export/svg/`: dimension drawings

`<id>.svg` is a technical drawing of the lead's distal end, to scale, in mm on the page (`width`
and `height` in mm; printed at 100 % the scale stated holds). Text is SVG text in the generic
`sans-serif` family. Colours are presentation attributes with a dark ink, so the drawing prints
and opens alike everywhere; a `@media (prefers-color-scheme: dark)` rule in the file switches
ink and fills for dark backgrounds where CSS applies (a browser showing the file directly or as
an `<img>`). A page that sets its own background can override the classes `k` (stroke ink),
`f` (text and arrow ink), `ins`, `met` and `mrk` (insulation, contact and marker fills).

What it shows:

- a side view seen from `+y` (the marker side), `+x` up, the tip at the left, the shaft broken
  off past the highest contact, marker end or marker position, at the largest of 200, 100, 50,
  20, 10, 5, 2 or 1 : 1 that keeps the view within 280 mm; contacts numbered as the device numbers
  them (segments where they face the viewer); below it the tip, the first contact, the first gap
  and each gap that differs from the one before, the array span (first contact's distal edge to
  last contact's proximal edge), and on a directional lead the marker position and where the
  marker starts, both from the tip; above it the marker's pieces and the gaps between them; the
  diameter right of the broken end, a stepped lead's other diameters by a leader;
- when the lead is drawn less than 7 mm thick (long sEEG leads) and a larger scale fits, detail
  B: the tip and the first two contacts at that scale with the tip, contact, gap and diameter
  dimensions, which the side view then leaves out;
- on a directional lead, the surface developed about the axis below the side view, aligned with
  it and to its scale (height against azimuth, `-90` to `270` degrees, `+y` in the middle), with
  every contact and marker piece, the segment arc and each marker piece's widest arc; and
  section A-A through the first segmented level, seen from the proximal end (`+x` right, `+y`
  up), segments numbered, the segment arc marked;
- a table: contacts, levels, tip length, contact length, edge-to-edge spacing (runs written
  `1.5 ×5`), centre-to-centre spacing when it is uniform, the diameters, the array span, the
  segment arc and the marker position.

Every number printed is a value of the lead file or computed from it, at most 4 decimals. Each
dimension's line and value carry `data-key` (the quantity: `tip_length`, `contact_length`,
`contact_spacing`, `lead_diameter`, `tip_diameter`, `contact_diameter`, `gap_diameter`,
`array_span`, `marker_position`, `marker_start`, `marker_piece`, `marker_gap`, `marker_arc`,
`segment_arc`, `pitch`, `num_contacts`, `num_levels`) and, where it is one of several,
`data-index` (the gap after level *n*, marker piece *n*); a contact's number carries
`data-contact`, a scale `data-scale`. The elements of each view sit in a `<g data-view>` group
(`side`, `detail`, `developed`, `section`); the section's two centre lines carry
`data-role="centre-line"`, dimension lines `data-role="dim-line"` (`arc-line` for an angular
width). Axial positions follow the layout of the lengths in the file; where a lead's stored
`coords_mm` heights differ from that layout (Aleva directSTIM, the two rodent electrodes;
OPEN-QUESTIONS.md), the drawing shows the layout. Contact surfaces are drawn as the mesh draws them; a
segment's thickness is not in the lead files, so the section draws segments as a band on the
outline, not as their real wall.

## `tables/`: lead and contact tables

`leads.csv` (one row per lead, sorted by id) and `contacts.csv` (one row per contact, by lead and
contact number). UTF-8, `\n` line ends, RFC 4180 quoting where a value needs it, a header line
with the column names in this order. Numbers are Python's `repr` of the double, so each reads back
to the identical value; `true`/`false` for flags; an empty cell for no value; `inf` for a marker
that runs up the shaft. `leads.json` and `contacts.json` hold the same rows as JSON (`{"format":
"neurodevices.table", "format_version": 1, "table", "neurodevices_version", "columns": [{"name",
"meaning"}], "rows": [{...}]}`; lists stay lists, no value is `null`, an open marker end is the
string `"inf"`).

`leads.csv`:

| Column | Meaning |
| --- | --- |
| `id`, `name`, `vendor`, `group` | as in the lead file |
| `num_contacts` | contacts on the lead |
| `num_levels` | levels along the axis (a ring is a level of one) |
| `directional`, `tip_is_contact` | as in the lead file |
| `lead_diameter`, `contact_diameter`, `tip_diameter`, `gap_diameter` | mm; each filled in (`lead_diameter` where the file leaves it out) |
| `contact_length`, `tip_length` | mm, as in the lead file |
| `contact_spacing` | mm, edge to edge; a list (`; `-separated) has one gap per adjacent contact pair |
| `array_start`, `array_end`, `array_span` | mm from the tip: the first level's distal edge, the last level's proximal edge, their difference |
| `segment_arc`, `marker_position` | degrees, mm; empty when not directional |
| `marker_start`, `marker_end` | mm: the first marker piece's `z0`, the last one's `z1` (`inf`: up the shaft); empty without a marker |
| `source` | the lead file's sources, ` \| `-separated |
| `note` | the lead file's note |

The lead files have no field for the kind of lead (DBS, sEEG, RNS): `group` names it where it
is known.

`contacts.csv`:

| Column | Meaning |
| --- | --- |
| `lead_id`, `contact` | the lead and the contact's number on the device |
| `level` | level from the tip, from 1 |
| `kind` | `tip` (the tip is this contact), `ring` or `segment` |
| `x`, `y`, `z` | the contact's centre in the lead's frame, mm, as stored (`coords_mm`) |
| `z0`, `z1`, `length` | its axial extent from the layout of the design keys (`contact_spans`), mm |
| `diameter` | mm |
| `azimuth` | a segment's centre angle from `+x` towards `+y`, degrees; empty otherwise |
| `arc` | angular width, degrees: `segment_arc`, or 360 |
| `area` | the contact's outer surface as the meshes draw it, mm²: its side (a domed tip as a spherical cap of height min(radius, length), then a cylinder), plus each end's annulus where the section across it is narrower, times `arc / 360` | It is computed from the lead file's dimensions as drawn (a segment as a band of `arc` degrees on the outline, an oval as an arc band); it is not a manufacturer-stated area and can differ from one: Abbott's directed leads (`abbott_directed_05`, `abbott_directed_15`) state 1.79 mm² per segment and 6.20 mm² per ring in their SSED, against 1.727 and 5.985 here, Aleva directSTIM lists 1.18 mm² against 1.501 here (its contacts are ovals, OPEN-QUESTIONS.md). |

`z` and the middle of `z0`/`z1` agree for every lead but three: `aleva_directstim_directed`,
whose stored centres sit 0.03 mm lower than its design keys place them (`OPEN-QUESTIONS.md`), and
the two one-contact rodent leads (`elaine_rat_electrode`, `fhc_wu_rat_electrode`), whose stored
centre is not the middle of their tip contact. The drawings and the meshes use the layout.

## `schema/`: JSON Schemas

`lead.schema.json` (JSON Schema 2020-12) describes a lead file as parsed from TOML; it is kept in
the package (`src/neurodevices/schema/`) and copied here. It checks each field's form, the keys
that are set exactly on a directional lead, and the marker pieces' keys; the loader checks more
(levels, overlaps, unique names; `SCHEMA.md`). A marker piece's `z1` may be TOML's `inf`, which
JSON cannot write: validate the parsed TOML, not a JSON copy of it. `leads.schema.json` describes
`leads.json`, format version 2.

## `export/step/`: exact solids for FEM

`neurodevices.leads.cad` (extra `cad`: `pip install "neurodevices[cad]"`, which brings
build123d and OpenCascade) builds each lead as exact solids and writes them as STEP:
`lead_solids(lead)`, `step_bytes(lead)`, `write_step(lead, path)`. The build writes
`export/step/<id>.step` by default when the extra is installed (about 15 s for all leads) and
skips the format with a note in the manifest when it is not.

The solids are the meshes' layout (`neurodevices.leads.mesh.lead_sections`) with exact
geometry: cylinders and cylinder sectors, the domed tip's spherical cap, planes; no facets and
no spline surfaces. Same frame as the meshes, in mm; the shaft ends where the meshes' does
(`shaft_top`).

- **Bodies**: one per contact (`contact_1`, ... in the device's numbering), one per marker piece
  (`marker_1`, ... in the file's `marker` order; none for a printed stripe, below) and one for
  all insulation (`insulation`; a
  compound of several solids where contacts separate it, as a ring contact above an inactive
  tip does). The bodies do not overlap and together fill the lead from the tip to the shaft's
  top.
- **A contact is a full solid**, a cylinder or a cylinder sector reaching the axis, as OSS-DBS
  models its contacts (each a cylinder or a sector of one, glued into the lead body, the lead
  then subtracted from the tissue). An FEM model can use it as a boundary (subtract all bodies
  from the tissue; a contact's electrode surface is its faces that no other body shares) or as
  a conducting volume. A thin shell would need a thickness no lead file gives.
- **Shared faces**: where two bodies touch they were split to the same faces before writing
  (OpenCascade's glue). STEP stores each body separately, so a mesher reads them as touching
  solids; Gmsh's `fragment` makes them conforming (one volume per solid, unchanged).
- **Plane-tapered marker pieces** (`taper = "plane"`, SenSight): the wall between the piece and
  the insulation beside it is the cut plane. The meshes draw walls from the piece's edges to the
  axis instead, which no exact surface reproduces; the outer surface and the total volume are the
  same, the marker piece's own volume is smaller than the mesh's. A `taper = "linear"` piece (no
  packaged lead has one) has a helical edge and is refused.
- **Printed stripes** (`stripe = true`, Aleva directSTIM) are ink on the insulation, not a body:
  the insulation fills their place, and the STEP file has no `marker_<n>` for them (the number
  of a later piece stays its place in the file). The stripe's outline is not carried as a face
  either: the outer surface there is the insulation's. The mesh formats under `export/` still
  draw it as a part.

The file: ISO 10303-21, AP214 (`AUTOMOTIVE_DESIGN`), length unit mm. The root product is the
lead's id; it has one component per body, in the order above, each a product named like the
body. Each body carries its kind's colour, the GLB material's base colour (linear RGB) written as
sRGB, as STEP readers expect. Two builds of the same lead are byte-identical: the header's time
stamp is `1970-01-01T00:00:00`, and the data section is rewritten into a fixed form (one entity
per line, reals to 10 significant digits, the assembly's occurrence ids counted from 1, the
colour entities in a fixed order), since OpenCascade's own output varies in the last bits of a
number and in the order of its colour entities from run to run. The rewrite is checked to keep
the number of entities of each type.

## `export/msh/`: tetrahedral meshes (Gmsh)

**This is the lead alone, not a head model.** An FEM model normally embeds the STEP solid into
its own tissue domain (subtracting it, or fragmenting both) and meshes the two together, so the
lead's mesh conforms to the tissue's. The `.msh` files are for inspecting the lead as a mesher
sees it, for testing a meshing pipeline, and for tools that want a ready mesh of the lead.

`neurodevices.leads.fem` (extra `fem`: `pip install "neurodevices[fem]"`, Gmsh and the `cad`
extra): `msh_bytes(lead, options)`, `write_msh(lead, path, options)`. The build writes
`export/msh/<id>.msh` only when asked (`--formats msh` or `all`); it takes about 8 s a lead,
about 13 minutes for all 102 on one core, and 295 MB.

How it is made: Gmsh reads the lead's STEP file, fragments the bodies (so that two bodies that
touch share the faces, edges and nodes of their interface: the mesh is conforming across
contacts, marker pieces and insulation), meshes every body with linear tetrahedra (Gmsh's
Delaunay mesher, then Gmsh's and Netgen's optimisers) and writes the result. It fails a lead
(`neurodevices.leads.fem.MeshFailed`) when Gmsh logs an error, when a physical group gets no
elements, when a tetrahedron is inverted, or when a body's mesh volume is above its solid's or
below `volume_floor(elements_per_circle)` of it (the polygon's area ratio cubed: 0.93 at the
default, a check against gross errors, not the accuracy below).

The file: Gmsh MSH 4.1, ASCII, mm, the lead's frame. Only the physical groups' elements are
written:

| Physical group | Dimension | Number | Elements |
| --- | --- | --- | --- |
| `contact_1`, ... `marker_1`, ... `insulation` | 3 | 1.. in the STEP file's body order | the body's tetrahedra (no group for a printed stripe, as in STEP) |
| `contact_<n>_surface` | 2 | `n` | the contact's faces that no other body shares: its tissue-facing surface |
| `outer_surface` | 2 | `num_contacts + 1` | every face only one body has: the lead's whole surface, the cut at the shaft's top (`shaft_top`) included |

A triangle of a contact's surface is also in `outer_surface` (in MSH 4.1 its surface entity
carries both group numbers; in 2.2 the triangle is written twice, once per group). Faces between
two bodies have no triangles in the file; the tetrahedra on both sides share their nodes.

Mesh size (`neurodevices.leads.fem.MeshOptions`, lengths in mm):

| Option | Default | Meaning |
| --- | --- | --- |
| `size_max` | 0.2 | largest edge anywhere |
| `size_min` | 0 | smallest edge Gmsh may use (0: no limit) |
| `elements_per_circle` | 16 | edges around a full circle on curved faces; a thin lead gets edges of its circumference divided by this |
| `netgen` | true | Netgen's optimiser after Gmsh's. Without it the directional leads keep near-flat tetrahedra where segments meet the insulation (mean ratio 0.0001 on Cartesia X, 25 below 0.1); with it the lowest is 0.12 |
| `seed` | 1 | Gmsh's random seed |
| `msh_version` | 4.1 | 4.1 or 2.2 |
| `binary` | false | binary MSH (larger than ASCII for these meshes) |

At the defaults most leads have 40,000 to 90,000 tetrahedra; the thin rodent electrodes have
more (up to 260,000), since their circumference sets the edge length along their whole 70 mm. The facets lose volume and area against the exact solids: a 16-gon's area is 2.6 %
below its circle's and its perimeter 0.6 %. Over all 102 leads at the defaults, a body's volume is
at most 5.2 % below the exact solid's and a contact's surface at most 2.9 % (both on ELAINE's
hemispherical tip contact; about 1.2 % and 0.3 % on a DBS lead), the whole outer surface at most
0.5 %; every tetrahedron's mean ratio (`6 sqrt(2) V / l_rms^3`, 1 for a regular one) is at
least 0.12. A model that needs the exact contact area takes it from the STEP solids
(`neurodevices.leads.cad.Body.outer_area`), not from the facets.

**Version 2.2**: MSH 4.1 is Gmsh's format since Gmsh 4.1 (2018); meshio reads it (the tests
read every file with meshio), and so does any tool that reads through Gmsh's own API (FEniCSx's
`gmshio`). Older readers accept only 2.2 (legacy FEniCS's `dolfin-convert`, for one, and many
in-house scripts): convert a file with `gmsh lead.msh -save -format msh22 -o lead22.msh`, or
write 2.2 directly with `MeshOptions(msh_version=2.2)`. The build writes 4.1 only. meshio reads a
2.2 file's groups by number only (cell data `gmsh:physical`; the names are in `field_data`).

**Determinism**: Gmsh runs on one thread with a fixed seed, and two runs give byte-identical files
(checked across processes for every lead of the build and in `tests/test_fem.py`). That holds for
one Gmsh version on one platform; another Gmsh version may place nodes differently, so the
files' hashes in the manifest pin the Gmsh version too.

## `manifest.json`

```json
{"format": "neurodevices.build", "format_version": 5, "neurodevices_version": "0.1.0",
 "data_digest": "<as in leads.json>",
 "content_hash": "<leads.json's content_hash>",
 "families": [{"name": "leads", "root": "", "index": "leads.json", "data_digest": "...",
               "geometry_version": 1, "schema_version": 1, "count": 102, "content_hash": "..."},
              {"name": "grids", "root": "grids/", "index": "grids/arrays.json", ...}],
 "files_sha256": "<64 hex digits>",
 "formats": [{"name": "ply", "folder": "export/ply", "status": "written", "note": null,
              "families": {"leads": {"folder": "export/ply", "missing": []},
                           "grids": {"folder": "grids/export/ply", "missing": []}},
              "exporter_sha256": "<64 hex digits>", "libraries": {}},
             {"name": "step", ..., "libraries": {"build123d": "0.13.0",
                                                 "cadquery-ocp-novtk": "8.0.1.1.0"}}, ...],
 "files": [{"path": "export/glb/abbott_activetip_2mm.glb", "sha256": "...", "bytes": 81234}, ...]}
```

`families` has one entry per family the build wrote, in `neurodevices.FAMILIES` order: its root
folder, its index file, its data digest (`neurodevices.data_digest(name)`), its geometry version
(`neurodevices.GEOMETRY_VERSIONS`), the schema version of its device files, how many devices it
has and its index file's `content_hash`. The top-level `data_digest` and `content_hash` are the
lead family's, and `null` when the leads were not built (`--families grids`).

`files` lists every file the build wrote, that is every file in `OUT` but `manifest.json`, sorted
by path. `files_sha256` is the sha256 of one line `<sha256> <bytes> <path>` per listed file, in
that order, each line ending in `\n`: one value that pins every file.

`formats` has one entry per format of the exporter table, in its order: `status` `"written"`,
`"partial"` (written, but a device of some family has no file), `"not selected"` (left out by
`--formats`, or a slow format not asked for) or `"skipped"` (its optional dependencies are
missing; `note` says which and the extra that brings them); `folder` the format's folder under a
family's root; `families` one entry per family the build wrote: the format's folder there and
the devices it has no file for, each `{"id", "reason"}` (an array's id written `grids/<id>`, a
coil's `coils/<id>`; empty for a format not written). `exporter_sha256` is
`neurodevices.build.exporter_digest`: the sha256 of the source of the modules that write the
format, the `neurodevices` modules they import and the modules of the `neurodevices.build`
package (for each, sorted by module name: a line with the name, a line with the length in bytes,
the bytes and `\n`); it changes when that code changes, so a consumer can tell a build made by other
exporter code. `libraries` holds the installed versions of the libraries a written format's
bytes depend on (`build123d` and OpenCascade's `cadquery-ocp` for STEP, also `gmsh` for MSH);
empty for the others and for a format not written. Version 2 added `formats`, version 3
`partial`, `exporter_sha256` and `libraries`, version 4 the families: `families` at the top and
in each format, a `partial` status that a missing array sets as well, and `data_digest` and
`content_hash` that are `null` without the lead family; a reader of version 3 that takes
`partial` to mean a lead is missing would misread it. Version 5 drops each format's
`leads_missing`; the leads a format has no file for are in `families.leads.missing`.

## The data digest

Each device family has its own digest; `neurodevices.data_digest()` is the lead family's, and
`neurodevices.data_digest("grids")` the cortical arrays', `neurodevices.data_digest("coils")` the
TMS coils'.

`neurodevices.data_digest(family)` (in `leads.json`, `grids/arrays.json`, `coils/coils.json` and
the manifest as `data_digest`) is the sha256 (hex) of the lines `neurodevices data <family>`
(`neurodevices data leads`) and `geometry_version <n>`, then, for every file it covers, sorted by
its `/`-separated path from the package folder (`devices/leads/medtronic_3389.toml`, by code
point): a line with the path, a line with its length in bytes, its bytes, and `\n`. Each `\r\n`
in a file is read as `\n` first.

It covers exactly the files the loaders read: every file whose name ends in `.toml` and does not
start with `.` that lies directly in the package's `devices/` or `consumers/` folder
(`devices/vendors.toml`, which every family's lookup reads) or in that family's folder
`devices/<family>/` or `consumers/<family>/` (`consumers/leads/leaddbs3.toml`,
`devices/coils/_documents.toml`). `SCHEMA.md` and any other file are not covered, so a change to
the documentation or a stray file in a working copy leaves the digest as it is. A subfolder of
`devices/` or `consumers/` that is no family (`neurodevices.FAMILIES`) is an error.

`<n>` is `neurodevices.GEOMETRY_VERSIONS[family]` (`neurodevices.GEOMETRY_VERSION` for leads), an
integer bumped by hand when the family's mesh or placement code changes what is drawn or
computed, so the digest changes with the data and with that code. These are the modules whose
change needs a bump:

| Family | Modules |
| --- | --- |
| `leads` | `leads/mesh.py`, `leads/place.py`, `leads/geometry.py`, `leads/_layout.py`, `leads/spec.py` |
| `grids` | `grids/mesh.py`, `grids/place.py`, `grids/spec.py`, `_crmath.py` |
| `coils` | `coils/mesh.py`, `coils/frame.py`, `coils/spec.py` |

`python tools/build_hashes.py record` refuses to record meshes, placement cases or bent array
meshes that changed while that family's digest did not, and asks for the bump. A tool writes the
digest into its outputs to record which device definitions it used; `neurodevices.digest_folders`
computes it over a copy of the data folders.

## Cortical arrays: `grids/`

`grids` is the family's key (folders, `--families`, `data_digest("grids")`); a device of it is a
cortical array, an ECoG strip or grid. Everything in this section is in mm, in each array's own
frame (`devices/grids/SCHEMA.md`): the contact faces in `z = 0` facing `-z` (the brain), the sheet
from `z = 0` to its thickness towards `+z`, contact 1 at the origin, `+x` from contact 1 to the next
contact in its row. A contact on the back of a two-sided array faces `+z`, its face in
`z = sheet.thickness`. The meshes are `neurodevices.grids.mesh.array_mesh`: one closed part per
contact (by number), then the sheet with each contact's metal cut out; where a contact and the sheet
touch they share the boundary, not vertices. The writers are `neurodevices.grids.export` (the lead
writers with the array family's names and materials, `ARRAY_FILES`), `neurodevices.grids.drawing`,
`neurodevices.grids.tables`, `neurodevices.grids.cad` and `neurodevices.grids.fem`.

### `grids/arrays.json`

```json
{
 "format": "neurodevices.arrays",
 "format_version": 1,
 "schema_version": 1,
 "neurodevices_version": "0.1.0",
 "data_digest": "<64 hex digits>",
 "geometry_version": 1,
 "content_hash": "<64 hex digits>",
 "units": "mm",
 "frame": "...",
 "lookup": {"normalize": "...", "vendor_renames": [["St. Jude", "Abbott"]]},
 "mesh": {"format": "neurodevices.arraymesh", "version": 1, "resolution": 48},
 "arrays": [ ... one object per array, sorted by id ... ]
}
```

- `data_digest`: `neurodevices.data_digest("grids")` (the arrays' own digest; the leads' is in
  `leads.json`), and `geometry_version` the arrays' `neurodevices.GEOMETRY_VERSIONS["grids"]`.
- `content_hash`, `lookup`: as in `leads.json`. An array is found by name the same way: the
  normalized name looked up among the arrays' `keys` (its name, id and model numbers, and the
  name with a renamed vendor spelled the old way; `neurodevices.grids.find_array`).
- `format_version` changes when a reader of the old version would misread the file;
  `grids/schema/arrays.schema.json` describes this one.

One array:

| Key | Type | Meaning |
| --- | --- | --- |
| `id`, `name`, `vendor` | string | As in the array file. |
| `kind` | string | `strip` (one row) or `grid`. |
| `models` | list of strings | The manufacturer's model numbers the file describes. |
| `keys` | list of strings | Lookup keys. |
| `note` | string or null | The file's note. |
| `num_contacts` | int | Contacts, both faces. |
| `layout` | object | `rows`, `cols`, `pitch`, `row_pitch` (null on a strip, or when positions are listed without one), `order` and `next_row` (null when the file lists positions): `SCHEMA.md`, "Layout" and "Numbering". |
| `contacts` | list of `[x, y, z]` | Contact centres, contact 1 first: the centre of the contact's face, `z = 0` on the front, `z = sheet.thickness` on the back. The numbering is the device's: contact *k* is item *k*. |
| `back` | list of ints | The contacts on the sheet's back (two-sided arrays); they face `+z`. |
| `contact` | object | `exposed_diameter`; `diameter`, the disc's (the exposed diameter when the file states none); `exposed_area` (mm², the stated area, else a disc of `exposed_diameter`) and `exposed_area_stated`; `thickness` of the disc; `cover`, the sheet over the disc's rim (null when the disc is not wider); `material`. |
| `sheet` | object | `thickness`, `material` (null: not stated), `outline`: `bounds` `[x0, x1, y0, y1]`, `corner_radii` (counterclockwise from the `(x0, y0)` corner, each a quarter circle) and `polygon` (`[[x, y], ...]` counterclockwise seen from `+z` when the outline is a polygon, else null). |
| `tails` | list | The cables, as in the file: `edge`, `at`, `contacts`, `diameter`, `length` (null where not given). Not drawn by the meshes. |
| `drawn` | object | Each value the file gives as drawn, not stated (dotted key, `contact.thickness`), with its convention. A viewer shows these as drawn. |
| `bounds` | object | The stated bounds of a drawn value, `[at_least, at_most]` (null for an open side). |
| `mesh` | object | `file` (relative to `arrays.json`), `sha256`, `bytes`, `parts` (`contact`: how many, `sheet`: 1). |

### `grids/meshes/<id>.ndam`: format `neurodevices.arraymesh`, version 1

The layout of a `.ndlm` file (above) with the magic `NDAM` and version 1; the header is

```json
{"format": "neurodevices.arraymesh", "version": 1, "array": "<id>", "units": "mm",
 "resolution": 48, "index_type": "uint16", "vertex_count": ..., "triangle_count": ...,
 "positions_offset": 0, "triangles_offset": ...,
 "parts": [{"kind": "contact", "index": 1, "name": "contact 1", "first_vertex": 0, ...,
            "outer_triangle_count": 48}, ..., {"kind": "sheet", "index": 1, "name": "sheet", ...}]}
```

with no `shaft_top`. Parts: the contacts by number (`kind` `contact`, `index` the number), then
the sheet (`kind` `sheet`, `index` 1). A part's outer triangles (the first
`outer_triangle_count`) are its share of the array's surface: a contact's exposed face; the
sheet's top, sides and the face around the openings. The rest lie against another part (a
contact's sides and back, and the sheet's faces against them). `resolution` is the number of
facets round a contact's circle.

### `grids/placement_cases.json`

Synthetic placements every port of `neurodevices.grids.place` must reproduce, written by
`tools/gen_array_placement_cases.py` and packaged with `neurodevices.grids`: for a 4x5 and a 2x4
grid, a strip and the two-sided strip, contacts flat, with noise, bent over a 70 mm sphere, a
subset, one row, numbered mirror-wise or with two contacts swapped, moved by one proper motion;
per case what `fit_array` and `conform_array` return or the error they raise, and sampled mesh
vertices with where the bent drawing puts them. `meshes` records for every array which contact
each sheet vertex of its mesh moves with when bent (a hash of the tags). The file's `README`
lists the keys and the tolerances (1e-9 for the fit, 1e-7 for the bent drawing, relative to
`max(1, |value|)`).

### `grids/export/`: PLY, STL, GLB, OBJ and MTL, VTP, GIFTI

The same files as a lead's (above), from the array's parts at `--export-resolution`, with these
differences: the comments, the STL header and the GIFTI metadata say `array <id>` where a
lead's say `lead <id>` (GIFTI: metadata key `array`); parts are named `contact 1` .. and `sheet`
(GLB nodes and meshes, GIFTI labels; `contact_1` .. and `sheet` as OBJ groups and in the VTP
comment); the materials are `contact` (the lead contacts' metal) and `sheet` (the lead
insulation's), in the GLB, the MTL and the GIFTI label colours; the VTP's `kind` is 0 for a
contact and 1 for the sheet, its `kind_names` `contact`, `sheet`. The GLB has normals as a
lead's.

### `grids/export/svg/`: dimension drawings

`<id>.svg`, drawn as the lead drawings are (mm on the page, the scale stated, dark ink with a
`prefers-color-scheme: dark` rule, `sans-serif` text):

- **view A**, the array seen from the contact side (the side that faces the brain, `-z`), `+x`
  right and `+y` down, contact 1 at the origin; the text above it and the line below it say
  which side is shown, and a small frame sign shows `+x`, `+y` and `+z` (a circle with a cross:
  into the page). The outline, each contact's exposed metal (filled; a `<circle
  data-contact="n">` centred on the contact), the disc under the sheet's rim (dashed, hidden),
  a contact on the back (dashed, its number in brackets). Each contact is numbered as the
  device numbers it. Dimensions: where contact 1 sits in the outline (`offset_x`, `offset_y`),
  the pitch from contact 1 to the next contact of its row (`pitch`), from its row to the
  nearest other row (`row_pitch`), the outline's width and length (`sheet_width`,
  `sheet_length`), the corner radii (`corner_radius`, `R1 ×4` for four equal ones). A section
  mark B at each end of contact 1's row;
- **section B–B** through contact 1 along its row, seen from `-y`: `+x` right, `+z` up, the
  brain side down; the sheet, contact 1's metal (and the back contact behind it on a two-sided
  array), broken off where it does not reach an edge of the outline. Dimensions: the exposed
  and the disc diameter (`exposed_diameter`, `disc_diameter`), the sheet's thickness
  (`sheet_thickness`), the disc's thickness (`contact_thickness`) and the cover over its rim
  (`cover`);
- a table: contacts, rows and places, the numbering, the pitches, the diameters, the exposed
  area (stated or computed, which it says), the thicknesses, the materials, the outline's size
  and area;
- a legend: what a dashed dimension means, and each drawn value's key and convention
  (`data-convention`).

A value the file gives as drawn, not stated (`drawn` in `arrays.json`), and every dimension
computed from one (`neurodevices.grids.drawing.drawn_keys_of` lists what each depends on), is
drawn with a dashed dimension line and an italic value ending in `*` (`data-drawn="1"`), in the
views and in the table. Each dimension's line and value carry `data-key`; the views are `<g
data-view="top">` and `<g data-view="section">`, the scales `data-scale` on their titles.

### `grids/tables/`: array and contact tables

`arrays.csv` and `array_contacts.csv`, and the same as JSON (`arrays.json`, `array_contacts.json`;
`"table"` is `arrays` or `array_contacts`), written as the lead tables (above).

`arrays.csv`:

| Column | Meaning |
| --- | --- |
| `id`, `name`, `vendor`, `kind` | as in the array file |
| `models` | the model numbers, ` \| `-separated |
| `num_contacts`, `num_back` | contacts on the array, of them on the sheet's back |
| `rows`, `cols` | rows (along `x`) and places per row, per face |
| `pitch`, `row_pitch` | mm; `row_pitch` empty on a strip |
| `order`, `next_row` | how the numbers run; empty when the file lists positions |
| `exposed_diameter`, `disc_diameter` | mm; the disc's is the exposed one when the file states none |
| `exposed_area`, `exposed_area_stated` | mm², the stated area or a disc's; `true` when stated |
| `contact_thickness`, `cover` | mm; `cover` empty when the disc is not wider |
| `contact_material`, `sheet_material` | as stated; `sheet_material` empty when not stated |
| `sheet_thickness` | mm |
| `width`, `length` | the outline's extent along `x` and `y`, mm |
| `outline_area` | mm² (rounded corners as quarter circles) |
| `corner_radius` | the four corner radii, `; `-separated, from the `(-x, -y)` corner counterclockwise |
| `drawn` | the keys the file gives as drawn, not stated, ` \| `-separated |
| `source` | every source item the file cites, ` \| `-separated, in the order of `sources` |
| `note` | the file's note |

`array_contacts.csv`:

| Column | Meaning |
| --- | --- |
| `array_id`, `contact` | the array and the contact's number on the device |
| `x`, `y`, `z` | the contact face's centre, mm |
| `face` | `front` (faces `-z`) or `back` (faces `+z`) |
| `row`, `col` | the contact's row (from contact 1's, from 1) and place in it (from `x = 0`, from 1) on a regular layout; empty when the file lists positions |
| `tail` | the tail (from 1, in the file's order) that carries it; empty when the file does not say |

### `grids/schema/`

`grid.schema.json` describes an array file as parsed from TOML (the loader checks more,
`SCHEMA.md`); `arrays.schema.json` describes `grids/arrays.json`, format version 1.

### `grids/export/step/` and `grids/export/msh/`

`neurodevices.grids.cad` (extra `cad`): `array_solids(array)`, `step_bytes(array)`,
`write_step(array, path)`. Bodies: `contact_1` .. `contact_<n>` (the metal: the disc and the
metal filling the opening above it, one solid; a cylinder of the exposed diameter when the disc
is not wider; a back contact mirrored in `z`) and `sheet` (the outline, with rounded corners as
circular arcs, extruded to the sheet's thickness, the contacts cut out). The bodies are glued
(they share the faces where they touch), carry the GLB colours and are written in the fixed,
byte-identical form of the lead STEP files; the root product is the array's id.

`neurodevices.grids.fem` (extra `fem`): `msh_bytes(array, options)`, `write_msh(array, path)`;
built only on request, as for leads. The lead route on the array's STEP file: physical volumes
`contact_1` .. `contact_<n>` and `sheet` (numbers 1 .. `n + 1`), surfaces `contact_<k>_surface`
(number `k`, the contact's exposed face) and `outer_surface` (number `n + 1`). Default options
`ARRAY_MESH_OPTIONS`: `size_max` 1 mm (the array is a thin plate; edges round a contact follow
`elements_per_circle`, 16), the rest as for leads. The checks are the lead route's, with one
difference: the facets of a contact's round hole lie inside the hole, so the sheet's mesh holds
a little more than the sheet's solid; the sheet is therefore checked only against the floor,
and the mesh of all bodies together against the solids' total volume (at most), which every
contact is too.

## TMS coils: `coils/`

**A coil's drawing is a schematic, not a field model**: the casing's stated outline and each
wing's winding as a ring, where a manufacturer document states them (`devices/coils/SCHEMA.md`,
"Drawing"). For a field, use a published field model; `coils.json` points to them.

The coil frame is SimNIBS's: `z` into the head, `y` away from the handle, `x = y × z`; the
origin is the centre of the casing's head-side surface (a convention, `DECISIONS.md`, D16), the
casing from `z = -thickness` to `z = 0`. Writers: `neurodevices.coils.mesh` (numpy),
`neurodevices.coils.export` (the lead writers with the coil family's names and materials,
`COIL_FILES`), `neurodevices.coils.drawing` and `neurodevices.coils.tables` (standard library).
No STEP, Gmsh or compact viewer mesh is written for coils.

### `coils/coils.json`

Format `neurodevices.coils`, version 1 (`coils.schema.json`):

```json
{"format": "neurodevices.coils", "format_version": 1, "schema_version": 1,
 "neurodevices_version": "0.1.0", "data_digest": "<data_digest('coils')>",
 "geometry_version": 1, "content_hash": "<64 hex digits>", "units": "mm",
 "frame": {"axes": "...", "axes_source": "...", "origin": "...", "origin_status": "convention",
           "conversions": [{"to": "Localite", "matrix": [[0, 0, 1, 0], ...],
                            "quote": "simnibs_mat = localite_mat @ localite._simnibs2localite()",
                            "source": "..."}, ...]},
 "drawing": "a schematic, not a field model: ...", "mesh_resolution": 96,
 "source_classes": ["manufacturer", "regulatory", "measured", "compiled"],
 "performance": "... not comparable across vendors", "lookup": {...},
 "documents": {"mv2011": {"class": "manufacturer", "title": "...", "url": "...",
                          "accessed": "2026-12-02", "sha256": "...", "note": "..."}, ...},
 "coils": [{"id": "magventure_c_b60", "name": "MagVenture C-B60", "vendor": "MagVenture",
            "models": ["C-B60"], "catalogue_numbers": ["9016E0482"], "keys": [...],
            "status": "current", "shape": "figure-of-eight", "cooling": "none", "sham": "none",
            "face": null, "handle": null, "core": "air", "stimulators": [...], "note": null,
            "sources": {"models": ["mv2024: pdf p. 13 (printed p. 25)", ...], ...},
            "source_classes": ["manufacturer", "regulatory", "measured", "compiled"],
            "values": [{"key": "winding.height", "value": 11.0, "unit": "mm",
                        "class": "manufacturer", "source": "mv2011", "where": "p. 12",
                        "quote": "Winding height 11mm", "variant": null, "note": null,
                        "drawing": true}, ...],
            "field_models": [{"project": "...", "format": "ccd", "licence": "...",
                              "repository": "<repository URL>",
                              "commit": "...", "path": "...", "sha256": "...", "bytes": null,
                              "reference": "doi:...", "unit": "SN 1714", "note": null}, ...],
            "drawing": {"source": "mv2011", "reason": "...",
                        "drawn": {"wing_spacing": {"value": 75.0, "convention": "..."}, ...},
                        "geometry": {"wings": [{"index": 1, "offset": -37.5, "tilt": 0.0}, ...],
                                     "inner_diameter": 35.0, "outer_diameter": 75.0,
                                     "height": 11.0, "depth": 5.5,
                                     "casing": {"form": "box", "thickness": 19.0,
                                                "length": 165.0, "width": 85.0,
                                                "diameter": null}},
                        "files": {"ply": ["export/ply/magventure_c_b60.ply"], ...}}}, ...]}
```

`values` holds every statement of the coil file in file order: conflicting values are separate
entries, never merged; `drawing` is true for the values the schematic uses. `geometry` is `null`
for a coil without a drawing, and `drawing.reason` says why. `content_hash` is computed as for
`leads.json`. The manifest's coil family entry adds `no_geometry`: each coil without a drawing,
`{"id", "reason"}`; the mesh formats write no file for them, and that is not a missing file.

### `coils/export/`: the schematic as PLY, STL, GLB, OBJ and MTL, VTP, GIFTI

The lead formats, with the parts of `neurodevices.coils.mesh.coil_mesh`: `winding 1`,
`winding 2` (one per wing: the ring) and `casing` (a box) or `casing 1`, `casing 2` (a round
casing per wing); `winding_1`, `casing` in OBJ groups and VTP. Materials: `winding` (the lead
markers' metal) and `casing` (the lead insulation); VTP `kind` 0 winding, 1 casing. The parts
are separate closed solids that overlap (the rings lie inside the casing); a ring's faces are
not on the outer surface (`outer` 0), the casing's are. Circles have 96 corners.

### `coils/export/svg/`: data sheets

One per coil (`neurodevices.coils.drawing.drawing_svg`): the line "Schematic, not a field
model", for a drawn coil the top view onto the head side and the section `y = 0` to scale (mm),
then every value with its class and source, the field-model pointers, the drawing's document and
conventions and the frame. A value drawn, not stated, has a dashed dimension line and an italic
value with `*`; dimension lines and values carry `data-key` (and `data-drawn="1"`), each ring's
circles `data-wing` and `data-d` (`outer`, `inner`), the views their origin and scale
(`data-origin-top`, `data-origin-section`, `data-scale`), each table row `data-statement`,
`data-class` and, where the drawing uses it, `data-drawing="1"`. A coil without a drawing has no
views and its reason (`data-no-geometry`).

### `coils/tables/`

`coils.csv` (one row per coil), `coil_values.csv` (the long format: one row per statement, with
`coil_id`, `key`, `value`, `unit`, `source_class`, `source`, `where`, `quote`, `variant`,
`drawing`, `note`) and `coil_field_models.csv` (one row per pointer), each also as JSON
(`neurodevices.table`). The columns' meanings are in the JSON files and in
`neurodevices.coils.tables`.


## The npm package `@netstim/neurodevices`

`tools/npm/build_npm.py BUILD OUT` turns a build into the npm package for JavaScript tools
(BrainDeer); the release workflow publishes it to the npm registry (`docs/releasing.md`). The
layout below, the `exports` subpaths and `manifest.json` are the package's public contract: a
change that would make an existing reader misread them bumps `manifest.json`'s `format_version`.

```
package.json                        name, version, licence, files, exports
README.md                           the package's short description
LICENSE                             the licence of the code and the data (BSD 3-Clause)
index.d.ts                          TypeScript types of manifest.json and the three indexes
manifest.json                       the package's manifest (below)
leads/leads.json                    the build's leads.json
leads/meshes/<id>.ndlm              the build's meshes/<id>.ndlm
grids/arrays.json                   the build's grids/arrays.json
grids/meshes/<id>.ndam              the build's grids/meshes/<id>.ndam
coils/coils.json                    the build's coils/coils.json
coils/export/obj/<id>.obj, .mtl     the build's coils/export/obj/: each drawn coil's schematic
fixtures/leads/placement_cases.json the build's placement_cases.json
fixtures/grids/placement_cases.json the build's grids/placement_cases.json
```

Every data file is the build's file, byte for byte. Each family has its own folder, and its
index lies in it with the files it names at the same paths relative to it as in the build: a
lead's `mesh.file` (`meshes/<id>.ndlm`) is found next to `leads/leads.json`, an array's next to
`grids/arrays.json`, a coil's `drawing.files.obj` next to `coils/coils.json`. Only the OBJ and MTL
files of the coils are packaged; the other paths in a coil's `drawing.files` name files of the
build. The fixtures are the placement cases every port of the placement code must reproduce
(the cortical arrays' are under `fixtures/grids/`); the coils have none.

`exports` maps each file's own path, so an import names the file where it lies:
`./manifest.json`, `./package.json`, `./leads/leads.json`, `./leads/meshes/*`,
`./grids/arrays.json`, `./grids/meshes/*`, `./coils/coils.json`, `./coils/export/obj/*`,
`./fixtures/*`, and `.` for the types only (`{"types": "./index.d.ts"}`; the package has no
JavaScript). A family that is not packaged has no entries. `README.md`, `LICENSE` and
`index.d.ts` are not exported.

The package is made from a default build of this checkout's version with `--resolution 72`
(`python -m neurodevices.build OUT --resolution 72`): Lead-DBS 4.0 sends the embedded viewer
its leads at 72 facets, so a packaged lead looks the same as a sent one. `build_npm.py` refuses
a build whose `manifest.json` does not hold (its `files_sha256`, a file's size or sha256, a file
it does not list), an index whose `content_hash`, data digest or version differs from the
manifest or from this checkout (`neurodevices.data_digest(family)`, `neurodevices.__version__`),
lead or array meshes of another resolution (coil meshes: another than the build's fixed coil
resolution), a build in which a default format that needs no extra was not written
(`coils.json` lists the files of those formats, so its bytes depend on them), a path in a
manifest or index that is absolute or has a `.` or `..` part, any symbolic link in the build,
and a manifest or index that is not JSON or lacks a key it reads. The families are those of the build, or those `--families` names. The output is
deterministic: the same build gives the same bytes, every file mode 0644, every folder 0755,
all modification times 2000-01-01 00:00 UTC; `npm pack` of it gives the same tarball.

The version is the Python package's, as npm writes it: `X.Y.Z` stays, `X.Y.ZaN`, `bN`, `rcN`
become `X.Y.Z-alpha.N`, `-beta.N`, `-rc.N`; other versions are refused.

### `manifest.json` of the package

```json
{"format": "neurodevices.npm", "format_version": 1,
 "name": "@netstim/neurodevices", "version": "0.1.0", "neurodevices_version": "0.1.0",
 "families": {
  "leads": {"index": "leads/leads.json", "format": "neurodevices.leads", "format_version": 2,
            "schema_version": 1, "geometry_version": 1, "count": 102,
            "data_digest": "<data_digest('leads')>", "content_hash": "<leads.json's>",
            "mesh": {"format": "neurodevices.leadmesh", "version": 1, "resolution": 72,
                     "folder": "leads/meshes/", "count": 102},
            "fixtures": ["fixtures/leads/placement_cases.json"]},
  "grids": {..., "mesh": {"format": "neurodevices.arraymesh", ..., "folder": "grids/meshes/"}},
  "coils": {..., "mesh": {"format": "obj", "version": null, "resolution": 96,
                          "folder": "coils/export/obj/", "count": 13}, "fixtures": []}},
 "files_sha256": "<64 hex digits>",
 "files": [{"path": "LICENSE", "sha256": "...", "bytes": 1505, "build": null},
           {"path": "leads/leads.json", "sha256": "...", "bytes": 180784, "build": "leads.json"},
           ...]}
```

`families` has an entry per packaged family, in `neurodevices.FAMILIES` order: its index, the
index's format, format version and schema version, the family's geometry version, how many
devices the index lists, the data digest and content hash (as in the index and the build's
manifest), its mesh files (format, version, facets around a full circle, folder, count) and its
fixtures. `files` lists every file of the package but `manifest.json`, sorted by path, with its
path in the build (`null` for `package.json`, `README.md`, `LICENSE` and `index.d.ts`);
`files_sha256` is computed over it as the build manifest's is.

`index.d.ts` declares `PackageManifest` and, for each packaged family, the index's type
(`LeadLibrary` with `Lead`, `LeadMarker`, `MarkerPiece`; `ArrayLibrary` with `CorticalArray`;
`CoilLibrary` with `Coil`), generated from the JSON Schemas in `src/neurodevices/schema/`
(`tools/npm/npm_types.py`).
