# Lead files, schema version 1

One file per lead model: `<id>.toml` in this folder. The file is the only source of the model's
geometry; it is edited by hand. Tool-specific values (an OSS-DBS class, a Lead-DBS solver, 3.2.1's
file names) do not belong here: they go in `../../consumers/leads/<tool>.toml`, keyed by the same
id. A vendor's old name is in `../vendors.toml`, not in the lead's `name`.

## Id

The file stem, e.g. `medtronic_3389`. Lowercase letters and digits joined by single `_`.
For a model Lead-DBS 3.2.1 has, the id is its `matfname`, with any `-` written as `_`. An id
never changes once published: tools store it.

## Frame and units

All lengths are millimetres. Each lead has its own frame: the lead's axis is `x = y = 0`, the
distal tip is at `z = 0`, `z` grows proximally, and `+y` faces the orientation marker of a
directional lead. Contacts are numbered from 1, distal first; on a segmented level, in the order
the manufacturer numbers them.

## Fields

Required unless marked optional. Unknown keys are an error.

| Key | Type | Meaning |
| --- | --- | --- |
| `schema_version` | int | `1`. |
| `family` | string | `"lead"`. |
| `name` | string | Display name, `"Medtronic 3389"`. Unique across leads after lowercasing and folding every run of other characters into `_`; so is the id, and so is the name with a renamed vendor (`../vendors.toml`) spelled the old way. |
| `vendor` | string | Manufacturer, as a docs page groups models (`"Abbott (St. Jude Medical)"`). |
| `group` | string | Finer group within the vendor (`"Medtronic (non-directional)"`). |
| `source` | list of strings | Optional. Where the geometry comes from; see [Sources](#sources). One item per line. |
| `note` | string | Optional. One short sentence for users: what the model leaves out, which product variants it covers, or which value is not from a primary source. |
| `num_contacts` | int | Contacts on one lead, at least 1. |
| `contact_spacing` | float or list of floats | Gap between two adjacent contacts, edge to edge. A list has one gap per adjacent pair (`num_contacts - 1` entries), e.g. `[2.0, 4.0, 4.0]`. `0.0` means no gap: a single contact, or contacts that abut. Not negative. |
| `contact_length` | float | Axial length of one contact. |
| `lead_diameter` | float | Diameter of the lead body, positive. |
| `tip_length` | float | Axial length of the tip: contact 1 when `tip_is_contact`, else the inactive part below contact 1. Not negative. |
| `contact_diameter` | float | Optional; omitted when equal to `lead_diameter`. |
| `tip_diameter` | float | Optional; omitted when equal to `lead_diameter`. Applies whether or not the tip is a contact. |
| `gap_diameter` | float | Optional; omitted when equal to `lead_diameter`. Diameter of the insulation between contacts, for a stepped lead whose gaps are narrower than its body. |
| `directional` | bool | Segmented contacts. |
| `tip_is_contact` | bool | The tip is itself contact 1. |
| `marker_position` | float | Distance from the tip to the orientation marker. Set on a directional lead, and only there. |
| `levels` | list of lists of ints | Optional. Contacts grouped into levels (Lead-DBS's `etageidx`), each contact 1..`num_contacts` once. Omitted when every level is one contact. |
| `coords_mm` | list of `[x, y, z]` | Contact centres, one row per contact, contact 1 first; one row per line. |
| `head_position`, `tail_position`, `x_position`, `y_position` | `[x, y, z]` | The four points a placement fits to the markers of a reconstruction: `head` and `tail` on the axis, `x` and `y` off it at `head`'s height (`y` on the marker side). |
| `segment_arc` | float | Angular width in degrees of each segmented contact, centred on its `coords_mm` azimuth. Set on a directional lead, and only there. |
| `marker` | list of tables | The orientation marker's pieces, distal first; see [Marker](#marker). Set on a directional lead, and only there. |
| `marker_source` | string | Where the marker's shape comes from (a manual, or "measured from the Lead-DBS 3.2.1 mesh"). Set exactly when `marker` is. |

Floats are written so they parse back to the identical double (Python's `repr`); never round
one by hand.

## Marker

Each piece of `marker` is an inline table:

| Key | Type | Meaning |
| --- | --- | --- |
| `z` | `[z0, z1]` | Axial extent, `0 <= z0 < z1`. `z1 = inf` (TOML's infinity) runs the piece to the end of the drawn shaft. |
| `arc` | float or `[a0, a1]` | Optional, default `360.0` (a full ring). Angular width in degrees, in (0, 360]. A tapered piece gives its width at `z0` and at `z1`, two different values in [0, 360); `0` is a point, and `taper` says how the width changes in between. |
| `facing` | int | The 1-based segmented contact whose azimuth (from `coords_mm`) the piece is centred on. Required when `arc < 360` or tapered, absent on a full ring. |
| `edge` | float | Required on a tapered piece, absent otherwise. Its straight edge, in degrees from the facing contact's azimuth (positive counterclockwise seen from the proximal end), non-zero and at most the larger `arc`. The piece lies on the facing contact's side of that edge: from `edge - width` to `edge` when `edge > 0`, from `edge` to `edge + width` when `edge < 0`. |
| `taper` | string | Optional on a tapered piece, absent otherwise; default `"linear"`: the width changes linearly along the axis. `"plane"`: the free edge is a plane cut through the lead, so `1 - cos(width)` changes linearly along the axis (both widths at most 180). |
| `stripe` | bool | Optional, default `false`. The piece is printed on the insulation, not a metal band, and does not show on CT. |

Pieces are listed distal first and do not overlap each other in `z`; none overlaps a contact
span or an inactive tip. A band with a window is written as its metal parts: Boston's Cartesia
marker is a 0.5 mm ring, a 120° strip facing contact 2, and another 0.5 mm ring. Because a piece
names a contact rather than an angle, and a tapered piece's `edge` is an angle from that
contact, renumbering or turning the contacts carries it along.
On a lead with a DiODe solver (`consumers/leads/leaddbs4.toml`), `marker_position` lies within
the marker's whole extent (the first piece's `z0` to the last piece's `z1`) and is its middle
(within 0.01 mm), except on these leads, each with its reason (`tests/test_lead_shape.py`,
`MARKER_POSITION_OFF_CENTRE`):

| Lead | `marker_position` | Marker | Reason |
| --- | --- | --- | --- |
| `boston_vercise_cartesia_x` | 16.0 | 14.5 to 20.5 | 3.2.1's value, kept until checked on a CT |
| `boston_vercise_cartesia_hx` | 20.0 | 18.5 to 24.5 | 3.2.1's value, kept until checked on a CT |

```toml
segment_arc      = 90.0
marker           = [
  { z = [14.5, 15.0] },
  { z = [15.0, 20.0], facing = 2, arc = 120.0 },
  { z = [20.0, 20.5] },
]
marker_source    = "..."
```

A tapered piece, SenSight's distal marker: 90° wide at `z0`, a point at `z1`, its straight edge
45° counterclockwise of contact 3, so it covers 165° to 255° at `z0` when contact 3 is at 210°;
its free edge is a plane cut, so it is 60° wide halfway (`1 - cos 60° = (1 - cos 90°) / 2`).

```toml
marker           = [
  { z = [12.1, 14.4], facing = 3, arc = [90.0, 0.0], edge = 45.0, taper = "plane" },
  ...
]
```

## Never derive directional coordinates

`coords_mm` and the four marker points are stored, never computed from the design keys at load
time. Segmented contacts are chiral, and vendors wind them opposite ways: a coordinate derived
with the wrong sign puts a directional contact on the wrong side of the lead, and nothing
downstream notices. For non-directional leads with at least 2 contacts, the tests check the
stored points against `neurodevices.leads.derive_template_geometry` (within 1e-9 mm, with three
documented exceptions for marker points); that function is a check and a helper for writing a
new file, not a source.

## Sources

`source` items are one of:

- `gudid:<14-digit device identifier>` (FDA GUDID),
- `510k:K123456`, `pma:P123456` (FDA clearance or approval),
- `doi:10.…`, `hal:<id>`,
- a `https://web.archive.org/web/<14 digits>/…` capture; no other URL, so links cannot rot,
- a plain citation with its document id (`"Aleva directSTIM lead manual PR-11506 Rev E"`).

Every dimension needs a stable primary source: a manufacturer manual, a GUDID record, an FDA
document or a paper. "Lead-DBS 3.2.1" is a fallback only, for a value no primary source states,
and the `note` says which value that is. Never invent a dimension. A model Lead-DBS 3.2.1 has and
no `source` names takes its geometry from 3.2.1.

## Adding a model

1. Pick the id (3.2.1's `matfname`, `-` as `_`, if 3.2.1 has the model) and write `<id>.toml`
   with every required key, `source` first among the optional ones.
2. For a non-directional lead, `derive_template_geometry` gives `coords_mm` and the marker
   points from the design keys; check them against the manufacturer's drawing before writing
   them. For a directional lead, take every segment's position from the manufacturer's drawing,
   with contact numbering and winding as the manufacturer states them.
3. Add the lead to the consumer tables that say something about it
   (`../../consumers/leads/`). Each table is partial and has its own `table_version`; a lead it
   leaves out gets the defaults: in `leaddbs3.toml` `matfname` = id, `in_3_2_1` = false and no
   correction; in `leaddbs4.toml` a place after the models `model_order` lists, by id, and no
   DiODe solver; in `ossdbs.toml` no OSS-DBS class and no `overrides`. A table states only what
   differs from the defaults.
4. Run the tests: every file is validated, names, ids and old vendor names are checked for
   clashes, and consumer tables may only name existing leads.
