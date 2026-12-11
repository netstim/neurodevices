# TMS coil files, schema version 1

One file per TMS coil model: `<id>.toml` in this folder; the documents the files cite in
`_documents.toml`. A coil file is a list of statements: each value as one document states it,
with the document's source class, the place in it and the words it was read from. It is edited
by hand; `coil.schema.json` (in `neurodevices/schema/`) checks its form, the loader
(`neurodevices.coils`) the rest.

**The drawing is a schematic, not a field model.** Where a manufacturer document states the
casing and the winding, the collection draws the casing's outline and each wing's winding as a
ring (`neurodevices.coils.mesh`). The turns, the conductor and the field are not drawn. For a
field, use a published field model: the files point to them (`[[field_models]]`), the collection
does not hold them.

## Id

The file stem, e.g. `magventure_c_b60`: the vendor, then the model, lowercase letters and digits
joined by single `_`. An id never changes once published. It is unique across all device
families (leads, arrays, coils).

## Frame and units

Lengths are millimetres unless a key's unit says otherwise ([Value keys](#value-keys)). The coil
frame is SimNIBS's (its `coil_axesorientation.pdf`, the view onto the coil's head side):

- `z` points into the head, out of the casing's head-side surface;
- `y` points away from the handle;
- `x = y × z`; on a figure-of-eight coil the wings lie along `x`.

The origin is the centre of the casing's head-side surface. No document defines it; it is a
convention of the collection (`DECISIONS.md`, D16), and SimNIBS's coil models of Drakaki et al.
2022 put their flat casings about it, from `z = -thickness` to `z = 0` (observed, not stated).
For a coil whose handle stands orthogonal to the casing (`handle = "orthogonal"`), `y` has no
handle direction to follow; the file's note says so.

Conversions to neuronavigation frames are given only as SimNIBS states them
(`neurodevices.coils.frame.FRAME`, in `coils/coils.json`): Localite's and Brainsight's flip
matrices from SimNIBS's `nnav.py`, with the quoted line.

## Fields

| field | | meaning |
|---|---|---|
| `schema_version` | required | `1` |
| `family` | required | `"coil"` |
| `name` | required | display name, vendor first; unique after normalizing |
| `vendor` | required | manufacturer |
| `models` | required | the manufacturer's model names; several when the file covers variants (the values then carry `variant`) |
| `catalogue_numbers` | | the manufacturer's part numbers |
| `status` | required | `current` (in a current catalogue or on the web site), `legacy` (in an earlier catalogue only), `unknown` (no manufacturer document found) |
| `shape` | required | the winding's layout: `figure-of-eight`, `circular`, `double-cone`, `parabolic`, `racetrack`, `h-coil`, `twin` |
| `cooling` | | `none`, `static` (a heat sink), `liquid`, `air` (fans) |
| `sham` | | `none`, `placebo` |
| `face` | | the head side: `flat`, `bent` (two wings at an angle), `concave` |
| `handle` | | `in-plane`, `orthogonal` |
| `core` | | `air`, `ferromagnetic` |
| `stimulators` | | the stimulators a source lists the coil for, as it names them |
| `note` | | one or two sentences for users |
| `[sources]` | required | the sources of each descriptive field above that is given (`models`, `catalogue_numbers`, `status`, `shape`, `cooling`, `sham`, `face`, `handle`, `core`, `stimulators`): a list of `"<document id>"` or `"<document id>: <where>"` |
| `[[values]]` | | the statements ([Values](#values)) |
| `[[field_models]]` | | pointers to published field models ([Field models](#field-models)) |
| `[drawing]` | required | what the drawing uses, or why there is none ([Drawing](#drawing)) |

A descriptive field nobody states is left out. A value nobody states is absent: nothing is
estimated.

## Documents

`_documents.toml` has one table per document, by its id:

```toml
[mv2011]
class = "manufacturer"
title = "MagVenture (Tonica Elektronik A/S), Magnetic Stimulation Accessories Catalogue, ..."
url = "https://web.archive.org/web/20250827163932/https://..."   # a URL, or a DOI as doi:10....
accessed = "2026-12-02"
sha256 = "..."               # of the copy read, when recorded
note = "..."
```

A web page or a copy on a distributor's site is cited as a
`https://web.archive.org/web/<14 digits>/…` capture where one exists, as the lead and array files
do; `sha256` is then the capture's.

The source classes:

- `manufacturer`: the manufacturer's catalogue, data sheet or web page;
- `regulatory`: an FDA 510(k) summary (written by the applicant; its predicate columns describe
  other companies' coils);
- `measured`: a paper that measured one unit (CT, X-ray, field mapping);
- `compiled`: a table compiled from other sources.

The documents themselves are not part of the collection: manufacturers' documents are cited, not
stored, and product names identify the coils (no logos).

## Values

```toml
[[values]]
key = "winding.outer_diameter"
value = 75.0
class = "manufacturer"
source = "mv2011"
where = "p. 12"
quote = "Outer diameter 75mm"
variant = "MC-B65-HO-2"      # optional: the model the value is stated for
note = "..."                 # optional
```

`class` must be the document's class. `quote` is verbatim (whitespace collapsed); a number is
the number the quote prints, in the key's unit (a stated radius is entered as the diameter, with
a note). The same key may appear several times: **conflicting values stay side by side**, one
statement each, never merged or averaged. Which one the drawing uses is set by `[drawing]`.
A key the schema has no field for (a document's own wording) is kept as text (`casing.outline`,
`winding.turns`, ...), not interpreted.

Performance values (`performance.*`) are as each source states them, with its own reference
point, pulse and stimulator. **They are not comparable across vendors**, and often not across
one vendor's catalogues.

### Value keys

| key | type | unit | meaning |
|---|---|---|---|
| `casing.outline` | text | | the outer dimensions as printed |
| `casing.length` | number | mm | the casing's longer side (along `x`) |
| `casing.width` | number | mm | its shorter side (along `y`) |
| `casing.diameter` | number | mm | a round casing's diameter |
| `casing.wing_diameter` | number | mm | each round wing casing's diameter |
| `casing.thickness` | number | mm | the casing's thickness |
| `casing.thickness_min`, `casing.thickness_max` | number | mm | a thickness printed as a range (bent or concave casings) |
| `casing.head_side_wall` | number | mm | the casing's wall on the head side |
| `casing.weight` | number | kg | |
| `casing.cable_length` | number | m | |
| `face.angle` | number | deg | the angle between a bent coil's wings |
| `winding.inner_diameter`, `winding.outer_diameter` | number | mm | a round winding's diameters |
| `winding.diameter` | text | | a diameter as printed, when it does not say which |
| `winding.inner_loop`, `winding.outer_loop` | text | | a non-round loop's size as printed |
| `winding.height` | number | mm | the winding's height (along `z`) |
| `winding.turns` | text | | the number of windings as printed |
| `winding.turns_per_wing`, `winding.layers` | integer | | |
| `winding.wing_centre_distance` | number | mm | between the wings' centres |
| `winding.wing_gap` | number | mm | between the wings' windings |
| `winding.overlap` | number | mm | how far the wings' windings overlap (0 allowed) |
| `winding.surface_gap` | number | mm | from the winding pack to the head-side surface |
| `winding.wing_angle` | text | | the wings' angle as printed |
| `winding.conductor` | text | | the conductor as printed |
| `winding.conductor_area` | number | mm² | the conductor's cross-section |
| `winding.area` | number | mm² | an area as printed |
| `winding.inductance` | number | µH | |
| `performance.dbdt_near_surface` | number | kT/s | "max initial dB/dt near the coil surface" |
| `performance.dbdt_at_surface` | number | kT/s | dB/dt at the coil surface |
| `performance.gradient_20mm` | number | kT/s | the field gradient at 20 mm |
| `performance.peak_b_at_surface` | number | T | |
| `performance.field_strength` | number | T | a field strength, where it is reached not stated |
| `performance.peak_e_20mm` | number | V/m | 20 mm from the coil surface |
| `performance.penetration_depth` | number | mm | where the field falls to 70 V/m |
| `performance.pulse_width` | number | µs | |
| `performance.didt_max` | number | A/µs | with the stimulator the source used |
| `performance.pulses_before_warmup` | text | | as printed |

`neurodevices.coils.KEYS` is the same list; the JSON Schema checks it.

## Field models

```toml
[[field_models]]
project = "SimNIBS coil models of Drakaki et al. 2022 ..."
format = "ccd"               # ccd, tcd or nifti
licence = "GPL-3.0 (the repository's licence; the file states none of its own)"
repository = "https://github.com/simnibs/simnibs"
commit = "fde509f6..."
path = "simnibs/resources/coil_models/Drakaki_BrainStim_2022/MagVenture_C-B60.ccd"
sha256 = "35913741..."       # of the file at that commit
reference = "doi:10.1016/j.brs.2022.04.017"
unit = "SN 1714"             # the unit the model was made from
note = "..."
```

`commit`, `sha256`, `bytes` (the file's size), `reference`, `unit` and `note` are optional.

A pointer only. No field model, CT volume or third-party geometry is copied, converted or
traced into the collection, and no drawing is derived from one.

## Drawing

Either

```toml
[drawing]
none = "Why there is no drawing."
```

or the one manufacturer document whose values the drawing takes, why that one, and each value
the drawing needs that no document states, with its convention:

```toml
[drawing]
source = "mv2011"
reason = "..."
wing_spacing = { drawn = 75.0, convention = "... (DECISIONS.md, D17)" }
winding_depth = { drawn = 5.5, convention = "... (DECISIONS.md, D18)" }
```

The drawing (`neurodevices.coils.Geometry`, meshes in `neurodevices.coils.mesh`):

- each wing's winding is a ring (an annulus) of the stated `winding.inner_diameter` and
  `winding.outer_diameter`, `winding.height` thick; drawn only when the document states all
  three. Its mid-plane lies `winding_depth` behind the head-side surface (drawn, D18);
- a figure-of-eight or double-cone coil has two wings along `x`, their centres
  `winding.wing_centre_distance` apart when stated, else `wing_spacing` (drawn, D17); wings
  overlap only where a document states the overlap, so a coil whose stated winding is wider
  than its stated casing is not drawn;
- a `bent` coil's wings are turned about `y` by `(180° - face.angle) / 2` each, their outer
  sides towards the head, about the line `x = 0, z = 0` (D19). A bent coil with a box casing
  is not drawn (the bend of a box is not stated);
- the casing is the box (`casing.length` × `casing.width` × `casing.thickness`) or the disc
  (`casing.diameter`, or `casing.wing_diameter` per wing) its stated outer dimensions bound,
  centred on the windings, from `z = -thickness` to `z = 0` (D16). Its real shape and the
  handle are not drawn;
- `concave`, `racetrack`, `h-coil` and `twin` coils are not drawn.

A coil the drawing cannot show without inventing a value has `drawing.none`, its reason. The
data sheet (`neurodevices.coils.drawing`) marks every drawn value with `*`.

## Adding a model

1. Add each new document to `_documents.toml` with its class and the sha256 of the copy read.
2. Write `<id>.toml`: identity, `[sources]`, one `[[values]]` per statement with its verbatim
   quote; conflicting values as separate statements.
3. `[drawing]`: the one manufacturer document that states the casing and the winding together,
   or `none` with the reason.
4. Run the tests: the loader, the JSON Schema and the pinned values (`tests/test_coils.py`).
