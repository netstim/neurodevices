# Cortical array files, schema version 1

One file per cortical array model (ECoG strip or grid): `<id>.toml` in this folder. The file
describes the flat array as the manufacturer states it; it is edited by hand. Placing it on a
brain, bent or not, is `neurodevices.grids.place`'s job, not the file's.

## Id

The file stem, e.g. `adtech_fg64c_sp10x`. Lowercase letters and digits joined by single `_`. An
id never changes once published: tools store it.

## Frame and units

All lengths are millimetres, areas mm². Each array has its own right-handed frame:

- the contact faces lie in the plane `z = 0` and face `-z` (the brain); the sheet runs from
  `z = 0` to `z = sheet.thickness`, away from the brain;
- the origin is the centre of contact 1;
- `+x` runs from contact 1 to the next contact in its row;
- a row runs along `x`; rows follow each other along `y`, to `+y` or to `-y` as
  `layout.next_row` says (see [Numbering](#numbering)).

`rows` and `cols` are counted in this frame (a row along `x`), whatever the manufacturer calls
them: catalogues name them inconsistently ("rows x columns" against "columns x rows").

A two-sided array has contacts on both faces. A contact on the back (`layout.back`) faces `+z`;
its face lies in `z = sheet.thickness`.

## Fields

Required unless marked optional. Unknown keys are an error, in every table.

| Key | Type | Meaning |
| --- | --- | --- |
| `schema_version` | int | `1`. |
| `family` | string | `"grid"`. |
| `name` | string | Display name, `"Ad-Tech FG64C-SP10X-000"`. Unique across arrays after lowercasing and folding every run of other characters into `_`, as are the id and each of `models`. |
| `vendor` | string | Manufacturer. |
| `kind` | string | `"strip"` (one row) or `"grid"` (more rows); must agree with `layout.rows`. |
| `models` | list of strings | Optional. The manufacturer's model or catalogue numbers this file describes (variants that differ only in what the file does not hold, e.g. `["FG64C-SP10X-000", "FG64C-SS10X-000"]` when the contact material is stated per variant in `note`). |
| `note` | string | Optional. One or two short sentences for users: what the model leaves out, which variants it covers, or that the manufacturer calls every dimension approximate. |
| `layout` | table | Where the contacts are; see [Layout](#layout). |
| `contact` | table | One contact; see [Contact](#contact). Every contact of an array is the same. |
| `sheet` | table | The insulating sheet; see [Sheet](#sheet). |
| `tails` | list of tables | Optional. The cables leaving the sheet; see [Tails](#tails). |
| `sources` | table | Where each stated value comes from; see [Sources](#sources). |

Floats are written so they parse back to the identical double (Python's `repr`); never round
one by hand.

## Layout

| Key | Type | Meaning |
| --- | --- | --- |
| `rows` | int | Rows of contacts (at least 1); a row runs along `x`. On a two-sided array, per face. |
| `cols` | int | Places per row (at least 1; at least 2 on a grid: one column is a strip, written as one row). |
| `pitch` | float | Centre-to-centre distance along a row. Stated, never drawn. |
| `row_pitch` | float | Centre-to-centre distance between rows. Required on a regular grid, absent on a strip. May be drawn (several manufacturers state one pitch only). |
| `order` | string | How the numbers run over a regular layout (see [Numbering](#numbering)); absent with `positions`. |
| `next_row` | string | `"+y"` or `"-y"`: the side of contact 1's row the next row lies on. Required on a regular grid, absent on a strip and with `positions`. May be drawn. |
| `positions` | list of `[x, y]` | Optional. Every contact's centre, contact 1 first, one row per line, for a layout the keys above cannot describe (staggered rows, missing places, a two-sided array). `[0.0, 0.0]` first. May be drawn. |
| `back` | list of ints | Optional, with `positions` only. The contacts on the sheet's back; contact 1 is never one. |

A regular layout has `rows x cols` contacts at `x = col * pitch`, `y = ±row * row_pitch`,
numbered by `order`. With `positions`, `rows` and `cols` describe the places the contacts take
(at most `rows x cols` contacts per face) and `pitch` the nominal spacing; `row_pitch` is
optional.

## Numbering

Numbers run as the manufacturer prints them. On a regular layout contact 1 is at a corner,
`(row 0, col 0)`, and `order` is one of:

| `order` | Numbers run |
| --- | --- |
| `rows` | along each row from `x = 0`, row after row: `1 2 3 / 4 5 6` |
| `rows-serpentine` | along row 0 to `+x`, back along row 1 to `-x`, and so on: `1 2 3 / 6 5 4` |
| `columns` | along each column from row 0, column after column: `1 3 5 / 2 4 6` |
| `columns-serpentine` | down column 0, up column 1, and so on: `1 4 5 / 2 3 6` |

`next_row` says on which side the rows follow. The frame is right-handed with the contacts
facing `-z`, so it is a property of the device, not a choice: seen from the back (the side away
from the brain) with contact 1 at the top left and contact 2 to its right, rows that follow
downwards are `"-y"`, upwards `"+y"`. Seen from the contact side it is the other way round. A
drawing made from the back with the next row below contact 1's row (Ad-Tech's grids, drawn
"with the exposed contact surfaces facing DOWN") is `"-y"`. When no document says which side a
drawing shows, the value is drawn, not stated, and the convention names the assumption.

## Contact

| Key | Type | Meaning |
| --- | --- | --- |
| `exposed_diameter` | float | Diameter of the metal the opening in the sheet leaves exposed. May be drawn, e.g. from a stated area or as the whole disc when only the disc's diameter is stated; the convention says which. |
| `diameter` | float | Optional. Diameter of the metal disc, when it is stated and differs from or confirms the exposed one. At least `exposed_diameter`. |
| `exposed_area` | float | Optional. The exposed area as stated, mm². Within 10% of a disc of `exposed_diameter`. `CorticalArray.exposed_area_mm2` is this value when given, else that disc's area. |
| `material` | string | Contact metal, as stated (`"platinum"`, `"platinum/iridium"`, `"stainless steel"`). |
| `thickness` | float | Thickness of the metal disc. May be drawn. |
| `cover` | float | Thickness of the sheet over the disc's rim, i.e. the depth of the opening. Set exactly when `diameter` is larger than `exposed_diameter`. May be drawn. |

`cover + thickness` (twice that on a two-sided array) is less than `sheet.thickness`. On each
face, no two discs (`diameter`, else `exposed_diameter`) touch, and every disc lies inside the
outline.

The meshes draw a contact as its disc, `thickness` thick from `z = cover` up, and the opening
filled with metal from `z = 0`: the exposed face lies in `z = 0`. No document gives a recess of
the face below the sheet's surface, so none is drawn.

## Sheet

| Key | Type | Meaning |
| --- | --- | --- |
| `thickness` | float | Sheet thickness. May be drawn, with stated bounds (`at_most = 0.8` for "< 0.8 mm"). |
| `material` | string | Optional. As stated (`"silicone"`). |
| `margin` | float or `[-x, +x, -y, +y]` | The outline as a rectangle this far out from the contact centres' bounding box. May be drawn. |
| `size` | `[width, length]` | The outline as a rectangle `width` along `x` and `length` along `y`, centred on `centre`. May be drawn. |
| `centre` | `[x, y]` | With `size`, and only then: the rectangle's centre. May be drawn (a manufacturer states the size, rarely where the contacts sit in it). |
| `corner_radius` | float or list of 4 floats | With `margin` or `size`: the rectangle's corner radii, one for all or one per corner counterclockwise from the `(-x, -y)` corner. `0` is a square corner. Two radii on one side sum to at most its length (a semicircular end is two radii of half the width). May be drawn. |
| `outline` | list of `[x, y]` | An explicit outline, a convex polygon counterclockwise seen from `+z`, one corner per point. May be drawn. |

Give exactly one of `margin`, `size` and `outline`. The outline must be convex; an outline with
slits, notches or an L shape cannot be written yet. The tapered neck where a tail leaves the
sheet is not part of the outline.

## Tails

Each item of `tails` is a table:

| Key | Type | Meaning |
| --- | --- | --- |
| `edge` | string | Where the tail leaves the sheet: the side facing `"-x"`, `"+x"`, `"-y"` or `"+y"`, or `"+z"` (square out of the back). May be drawn. |
| `at` | `[x, y]` | Optional. The point where it leaves the sheet. May be drawn. |
| `contacts` | list of ints | Optional. The contacts it carries; a contact is on one tail at most. |
| `diameter` | float | Optional. The cable's diameter. |
| `length` | float | Optional. The cable's length. |

Tails are recorded, not drawn by the meshes.

## Drawn, not stated

A value the manufacturer does not state is never written as if stated. Where a drawing needs
it, the key holds an inline table instead of the value:

```toml
thickness = { drawn = 0.1, convention = "not stated; a 0.1 mm disc (DECISIONS.md, D8)" }
centre = { drawn = [35.0, -15.0], convention = "not stated; the stated outline centred on the contacts (DECISIONS.md, D6)" }
```

`drawn` is the value the drawing uses (same type as the stated value), `convention` one short
sentence: what was assumed and why. A number may also carry the bounds the manufacturer does
state, `at_least` and/or `at_most`; the drawn value lies within them, and the bounds need a
source like a stated value:

```toml
thickness = { drawn = 0.8, convention = "stated as < 0.8 mm; drawn at the bound (DECISIONS.md, D12)", at_most = 0.8 }
```

The keys that may be drawn are marked "May be drawn" above (`neurodevices.grids.DRAWABLE`).
The pitch along a row, counts and materials never are: without them stated, the model is not
described. The loader lists every drawn key and its convention (`CorticalArray.drawn`); the
catalogue shows those values as drawn.

## Sources

`sources` maps a value's dotted key (`"contact.exposed_diameter"`, `"layout.pitch"`,
`"tails.length"`) or a whole table (`"layout"`, covering every stated key in it) to a list of
source items. Every stated value of `layout`, `contact`, `sheet` and `tails`, and every stated
bound of a drawn value, is covered by its own key or its table's; a drawn value without bounds
has a convention, not a source, and `sources` may not name it. `name`, `vendor`, `kind`,
`models` and `note` need no source.

```toml
[sources]
layout = ["Ad-Tech catalogue MKTG-3006 Rev. M (2008), p. 5 (table: contacts, spacing)"]
contact = ["Ad-Tech catalogue MKTG-3006 Rev. M (2008), p. 5"]
"sheet.size" = ["Ad-Tech catalogue MKTG-3006 Rev. M (2008), p. 5"]
"sheet.material" = ["FDA 510(k) summary K191186 (Ad-Tech Subdural Electrode, 2020), PDF p. 7", "510k:K191186"]
```

A source item takes the forms the lead files use (`../leads/SCHEMA.md`, "Sources"):
`gudid:<14 digits>`, `510k:K123456`, `pma:P123456`, `doi:10.…`, `hal:<id>`, a
`https://web.archive.org/web/<14 digits>/…` capture, or a plain citation with its document id
and page. Never invent a dimension.

## Adding a model

1. Pick the id and write `<id>.toml` with every required key; state what the documents state,
   draw (with its convention) only what a drawing needs and they leave out.
2. For a regular layout, check `order` and `next_row` against the manufacturer's drawing: the
   numbers of the first two rows give `order`; which way the next row lies, seen from the side
   the drawing shows, gives `next_row`.
3. Run the tests: every file is validated, names, ids and model numbers are checked for clashes,
   and the meshes are built and checked.
