# Rendering pictures of leads, cortical arrays and TMS coils

`tools/render/` makes product-style pictures of every lead, every cortical array and every TMS
coil with a drawing with
Blender's Cycles renderer, headless. Nothing is modelled by hand: the scene, the materials, the lights and the camera are
built from code, and the lead from its file through `neurodevices.leads.mesh.lead_mesh`, so a
picture shows exactly what the lead file says and nothing more (no cable, connector, stylet or
text).

## Running it

Needs Blender 4.2 or newer (tested with 5.2 LTS, the Linux tarball unpacked anywhere) and the
`render` extra (Pillow).

```bash
pip install -e ".[render]"
export NEURODEVICES_BLENDER=/path/to/blender-5.2.5/blender   # or --blender, or blender on PATH
python tools/render/render.py out/pictures medtronic_3389 medtronic_b33005
python tools/render/render.py out/pictures --jobs 3 --contact-sheet out/sheet.png   # all leads
```

Options: `--looks studio-dark,studio-light` (default both), `--views hero,detail,turntable`
(default all three), `--samples N` for the stills (64, adaptive, denoised), `--size WxH` of the
hero (3200x2000; the detail is half of it), `--turntable-samples` (48), `--turntable-size`
(960x360), `--frames` (72, 3 s at 24 fps), `--resolution` (facets round the lead, 360),
`--jobs N` (leads rendered at once, one Blender each; 3 keeps an RTX A4000 busy), `--device
auto|gpu|cpu` (auto: OptiX, then CUDA and the other GPU back ends, then CPU), `--materials FILE`
(JSON of Principled BSDF inputs per part kind, to try a material), `--keep-frames`.
`--contact-sheet FILE` writes one sheet per look, `FILE` with `-dark` / `-light` before the
suffix.

On an RTX A4000 with `--jobs 3`, all 102 leads in both looks take about 50 min with
`--size 2400x1500` (about 30 s a hero, the eight turntables two to three minutes each); the dark
look costs more than the light one (its bright surround), so the default 3200x2000 takes about
an hour and a half.

## What it writes

Per lead, `OUT/<id>/<look>/` for `studio-dark` and `studio-light`:

| File | What |
|---|---|
| `hero.png` | 3200x2000, for a page that shows it at half size |
| `detail.png` | 1600x1000 |
| `thumb.webp` | the hero, 640 wide |
| `hero_alpha.png`, `detail_alpha.png` | `studio-light` only: transparent background with the lead's soft shadow; `hero.png` and `detail.png` are these on the light backdrop (on `studio-dark` the same is done on the dark backdrop and the alpha file not kept) |
| `turntable.webp`, `turntable.mp4` | `studio-dark`, directional leads only: the lead turning once about its axis (the mp4 when `ffmpeg` or `imageio-ffmpeg` is found) |

and `OUT/<id>/render.json`: the Blender version, the looks, the settings (sizes, samples,
frames, facets, material overrides), the `data_digest` of the lead files this run drew and the
`geometry_hash` of what it drew ([Geometry hash and restamp](#geometry-hash-and-restamp)); per
view and look (`views`) the device, the seconds, its `files` (relative to `OUT/<id>`), the
`data_digest` and the `geometry_hash` its pictures were made from.

A lead is rendered into a temporary folder in `OUT` that replaces `OUT/<id>` only when every
file is written; a failed lead leaves the old folder as it was. A rerun of some views or looks
keeps the other entries with their files and their own digest; nothing else of the old folder is
kept, so no picture of an earlier run (an old `turntable.mp4` when ffmpeg is gone now, an old
frame) stays next to new ones. Every file `render.json` lists is checked to exist.

## The views

The world: the lead lies along `+x`, floating 1.5 of its radii above the ground. Framing is
computed from the file (`scene.py`); the camera aims at the framed stretch and a lens shift
centres it, so the perspective stays that of the chosen angle.

- **hero**: the tip to the top of the highest contact or marker piece (at least 16 mm), seen low
  (20 deg) from the tip's side through a long lens (135 mm), so the lead runs diagonally and the
  shaft runs out of the picture.
- **hero of a long array** (a ring array longer than 31 of its diameters: sEEG leads with eight
  or more contacts and the long thin Ad-Tech leads; thick long leads such as the 3391, L303,
  NeuroPace 10 mm spacing and Ad-Tech BF08R SP05X/SP21X, 20 to 30 diameters, keep the normal
  hero): a 50 mm lens beside the tip, low (10 deg), looking up the lead, framing the tip and 30
  diameters of the lead; the rest of the array runs out of the picture. The near end shows about
  2.4 times as thick as the far end of the framed stretch, so the first contacts read clearly
  and the perspective stays moderate.
- **detail**: a flatter view (12 deg, 135 mm) of the tip and the contacts: every level and the
  marker of a directional lead, else the first four levels but no more than 16 mm of the lead
  (at least two levels, so widely spaced sEEG contacts stay large).
- A thin wire is framed by its diameter: the hero shows at least 60 diameters (rather than
  16 mm), the detail at least 6.
- **turntable**: the detail's stretch from the side, turning once about the lead's axis.

Roll (`choose_roll`): a directional lead is turned about its axis so that the camera looks
between two columns of segments, which then both face it alike, while the marker keeps at least
half of its best visibility (every piece that is not a full ring as much as it can). A lead with
a marker but no segments is turned so the marker shows best.

No depth of field: every contact stays sharp.

## The looks

Both looks use the same geometry, views and camera; only light, materials and background differ.

**studio-dark** (rendered with alpha, then put on a dark backdrop):

- Light: a bright surround that only reflections and the insulation see (`DARK_SURROUND`:
  strength by the height of the direction, bright above the horizon with three narrow, soft,
  not black bands), so the contacts read as bright silver metal with a few darker bands for
  form, also on the 640 px thumbnail. A soft box above casts the shadow; a strip behind gives a
  rim on the insulation.
- Ground: a shadow catcher; the camera never sees it. The picture is put on a seamless backdrop
  (`DARK_BACKDROP`: charcoal at the top to near-black at the bottom, slightly darker at the
  sides), so no horizon or edge shows in any framing; only the lead's soft shadow
  lies on it. In reflections the ground is a dark grey, which shades the metal's lower half.
- Contacts: bright platinum, roughness 0.16, lightly brushed round the lead.
- Insulation: a pale blue-grey polyurethane, translucent (subsurface scattering over 0.3 of the
  lead's radius, so a thin wire and a thick lead look like the same material), under a thin
  clear coat; darker than the contacts, so the metal stays the brightest part.

**studio-light** (rendered with alpha, then put on a light vignette):

- Light: a large soft box above, long strips behind and in front for highlights along the lead,
  a dim card behind the camera (so the metal facing the camera shows a dark band), a world darker
  below than above; the ground only catches the shadow.
- Contacts: platinum-iridium, roughness 0.14, slightly brushed round the lead.
- Insulation: the viewers' blue-grey, a glossy polymer with light scattering inside it.

Both: the marker in the viewers' brass `(196, 160, 92)` as metal under a glossy clear coat,
since a real marker is a metal band in the tubing; a printed marker (`stripe`) as
brass-coloured ink. The insulation is never see-through: the lead file has nothing inside the
tubing (no conductors), so a clear tube would show a made-up interior. All lights are area
lights built in code; no downloaded HDRI. AgX view transform, OpenImageDenoise, adaptive
sampling, fixed seed.

## Cortical arrays

```bash
python tools/render/render.py out/pictures --family grids --jobs 2 --contact-sheet out/sheet.png
python tools/render/render.py out/pictures adtech_fg20c_sp10x pmt_2110_12_003   # array ids
```

`--family grids` renders the arrays (all of them without ids); without the option, ids that
are all array ids select the arrays too, and anything else is the lead path above, unchanged.
`--resolution` is then the facets round a contact (128). The scene comes from
`tools/render/array_scene.py`, the array from its file through
`neurodevices.grids.mesh.array_mesh`, so nothing is drawn that the file does not have: no tail,
cable, numbers or logo (tails are recorded, not modelled; the picture shows the body), no
wrinkles or bevels. The drawn values of a file (outline margin, corner radius, disc thickness
and cover, sheet thickness where not stated) are drawn as the mesh has them.

### What it writes

`OUT/grids/<id>/<look>/` with the leads' files (`hero.png` 3200x2000, `detail.png` 1600x1000,
`thumb.webp`, on `studio-light` `hero_alpha.png` and `detail_alpha.png`), and:

| File | What |
|---|---|
| `conformed.png` | 3200x2000, both looks: the array bent over a sphere of 70 mm radius; no `_alpha` file |
| `turntable.webp`, `turntable.mp4` | `studio-dark`, two-sided arrays only (PMT 2110-12-003): the array turning once about its x axis, both faces in turn |

`OUT/grids/<id>/render.json` has the leads' fields plus `"family": "grids"`; its `data_digest`
(and each view's) is `neurodevices.data_digest("grids")`, each view entry names the `array`
(where a lead's names the `lead`), and the conformed entries say
`"illustration": "bent over a sphere of 70 mm radius"`. Staging, replacing the folder and
keeping the entries of views not rendered again work as for a lead, inside `OUT/grids/`.

On an RTX A4000 with `--jobs 2` all 31 arrays in both looks take about 105 min (128 samples
a still: about a minute a hero or conformed picture, 18 s a detail, 70 s the one turntable).

### The views

The world: the flat array lies with its contact side up (the array frame turned half a turn
about `x`), the outline's centre over the origin, the sheet's underside 1.5 mm above the
ground.

- **hero**: the whole outline, seen from 38 deg above and 28 deg round from the front, 100 mm
  lens: the contact side in three-quarter view.
- **detail**: two neighbouring contacts of the front row (the row nearest the camera) and the
  sheet's edge in front of them, low (24 deg), 135 mm lens: the exposed metal, the opening and
  the disc under the sheet's rim where the file draws one, and the sheet's thickness at its cut
  edge. On the two-sided strip the back contacts show through the sheet.
- **conformed** (an illustration): `neurodevices.grids.place.conform_array` through synthetic
  positions of the front contacts on a sphere of 70 mm radius (each contact's distance from
  the outline's centre kept along the sphere), the contacts facing the sphere's centre; the
  result turned so the contact side, the concave one, faces up, seen from 32 deg. The sphere,
  a brain or any anatomy are not drawn. Beyond the outer contacts `conform_array` continues
  the sheet nearly flat (its documented limit), so the margins bend less than the sphere.
- **turntable**: two-sided arrays only; the whole array from the side (20 deg), turning about
  its x axis through the sheet's middle.

Lights and ground follow the whole array's size in every view, so a close view keeps soft
shadows.

### Materials and light

- **Sheet**: clear medical silicone, a little milky. A smooth transmissive surface (IOR 1.41)
  mixed with a white diffuse haze that grows from 5 % seen square on to 45 % at grazing angles,
  so the sheet reads as a thin clear film and its cut edge as denser. The discs under the rim
  (Ad-Tech, DIXI) and a two-sided strip's back contacts show through it. Cycles' transparent
  glass makes the light through the sheet reach the backdrop `render.py` composites; the ground
  is hidden from rays through the sheet (it would composite as opaque), and shadow rays pass
  the sheet but for 12 %, so its shadow is faint.
- **Contacts**: platinum (platinum-iridium alike) as on the leads; stainless steel (DIXI)
  greyer and a little rougher.
- **Light**: a soft box above for the shadow, and a world that is dim except for a soft bright
  patch 20 deg above the direction in which the flat array mirrors the camera, fading out over
  30 deg: the far contacts mirror its bright middle, the near ones its edge, so the metal shows
  a gradient across the array. Reflections see a brighter world than the haze does (Light
  Path: glossy rays), so the metal reads bright while the sheet stays clear; on the dark look
  the patch is three times as bright in reflections (a sheen on the silicone), on the light
  look not (the metal stays darker than the sheet).
- **Light look**: the metal mirrors a dark room (reflections only; the sheet's haze is lit by
  the light world) with a smaller patch 22 deg above the mirror direction, 20 deg wide, and the
  contacts take the dark look's platinum colour: the near contacts read graphite, the far ones
  catch the patch's edge, so the metal runs from dark to bright across the pale sheet and reads
  as polished metal, also on the thumbnail. Up close a single flat contact is one even tone:
  the file has no surface finish to show.
- **Backdrop**: the leads' backdrops, dithered by under one level (fixed seed) so the slow
  gradient shows no bands.

## TMS coils

```bash
python tools/render/render.py out/pictures --family coils --jobs 2 --contact-sheet out/coils.png
python tools/render/render.py out/pictures magventure_c_b60 magventure_cool_d_b80   # coil ids
```

Only coils with a drawing (`coil.geometry`, 13 of 37) are rendered; the others get no folder,
and naming one is an error. The picture is the schematic of `neurodevices.coils.mesh.coil_mesh`
and nothing else: the casing as the box or disc its stated outer dimensions bound, each wing's
winding as a flat ring (`devices/coils/SCHEMA.md`, "Drawing"; D16 to D19). No handle, cable,
turns, conductor texture, logo or field. A coil whose document states the casing but not the
winding (MRI-B91) shows the empty casing. The scene comes from `tools/render/coil_scene.py`;
`--resolution` is the corners of each circle (256).

### What it writes

`OUT/coils/<id>/<look>/`: `hero.png` (3200x2000), `detail.png` (1600x1000), `thumb.webp`, on
`studio-light` `hero_alpha.png` and `detail_alpha.png`. `OUT/coils/<id>/render.json` has the
leads' fields plus `"family": "coils"`, its `data_digest` (and each view's) is
`neurodevices.data_digest("coils")`, each view entry names the `coil` and says what it `shows`,
and the top level carries the caption the site shows:

```json
"schematic": "casing outline and winding rings from manufacturer values; not the real casing shape, not a field model"
```

### The views

The coil lies centred over the origin, its lowest point 4 mm above the ground.

- **hero**: the head side up, seen from 34 deg above and 32 deg round, 85 mm lens.
- **hero of a bent coil** (Cool D-B80): low (20 deg) and nearly along `y` (12 deg round), so
  the angle between the wings shows, with the head side inside it.
- **detail**: the coil turned over (half a turn about `x`), its back in three-quarter view from
  the other side (34 deg, 148 deg round). The contract has two stills, so the back view is
  called `detail`; `shows` in `render.json` says what it is.

### Materials and light

- **Casing**: a volume to see through, not its real shell: a tinted transparent surface (no
  refraction, so the rings stay where they are), a clear-coat reflection (Fresnel, IOR 1.5) and
  a haze growing towards grazing angles, so the walls seen edge-on and with them the outline
  read denser. Smoked on the dark look, frosted pale on the light one. Shadow rays pass it but
  for 25 % (20 % light). The casing is drawn 0.05 mm larger on every side than stated
  (`coil_scene.CASING_GAP_MM`): the rings' head-side faces lie in the casing's head-side surface
  (D18), and coinciding faces render as speckle.
- **Windings**: copper (a little warmer than measured copper, so it reads as copper through the
  casing's tint), satin (roughness 0.4).
- **Light**: the arrays' studio; on the light look reflections are as bright as the light (the
  arrays' darker reflections would make the copper muddy).

On an RTX A4000 with `--jobs 2` all 13 coils in both looks take about 37 min (about 100 s a
hero, 20 s a detail; the see-through casing costs more than an array's sheet).

## Geometry hash and restamp

The site shows a picture only when its `data_digest` equals the build's. A family's digest
changes when any of its files changes, also when only devices were added; the pictures of the
others are then still right. `render.json` (top level and per view) therefore carries
`geometry_hash`: a sha256 (`tools/render/devicehash.py`) of exactly what Blender was handed:
the meshes at the render's resolution (vertices rounded to 1e-6 mm, triangles, part names) and
what the scene takes from the file besides (a lead's printed marker pieces, an array's contact
metal; an array's hash covers the flat and the conformed mesh). It does not cover the render
code and settings, which `render.json` records apart.

```bash
python tools/render/render.py OUT --family grids --restamp [ids ...]
```

renders nothing: for each device folder (all of the family without ids) every view made from
another digest gets the current one where its geometry hash equals the hash of the geometry the
current files draw at the render's resolution; the entry keeps the old digest under
`restamped_from`. All or nothing per device: a missing or different hash, or a listed file that
is gone, leaves `render.json` untouched and names the device, to be rendered again (exit 1).
