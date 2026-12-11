# Decisions

The collection's conventions: which value a file takes where the sources disagree, and how a
drawing fills in what no document states. Data files cite them as "DECISIONS.md, D6"; questions
still open are in [`OPEN-QUESTIONS.md`](OPEN-QUESTIONS.md).

The rule behind them: a primary manufacturer or regulator source beats Lead-DBS 3.2.1's mesh;
where no source tells two options apart, the files keep what 3.2.1 shows, so users see no
unexplained change; nothing that feeds roll detection changes without a check on a CT. Each
change of a lead value is also a row of [`data-changes.md`](data-changes.md).

## Leads

**D1. Cartesia X/HX marker drawn 6 mm long; `marker_position` kept.** Boston's to-scale
drawings in the implant manual 92328632-09 Rev B (Tables 23 and 24, Fig. 11) and the brochure
NM-1955701-AA draw the band about 6.0 mm long with about 0.5 mm end rings (X: 14.5 to 20.5 mm,
HX: 18.5 to 24.5 mm), and the printed "Distal Length" of 20.5 and 24.5 mm ends at its proximal
edge; 3.2.1's 3.0 mm with 0.2 mm rings has no source. `marker_position` (16.0, 20.0) stays
3.2.1's value: it feeds DiODe, still lies inside the band, and changes only after a CT check.

**D2. Abbott 6172/6173 segments cover 103.9 deg.** FDA SSED P140009/S039 (2020, p. 20) gives
1.79 mm² per segment against 6.20 mm² for a ring of the same length, so a segment covers
1.79 / 6.20 of the circumference, 103.9 deg. No Abbott manual gives a segment size; 3.2.1's 90 deg
has no Abbott source.

**D3. SenSight marker wedges have 3.2.1's plane-cut edge.** Medtronic's manual and orientation
card show two wedges but no shape of their free edge; 3.2.1's mesh cuts it with a plane
(`1 - cos(width)` linear along the axis). With no source to tell it from a linear taper, the
files keep the shape users know (`taper = "plane"`).

**D4. Orientation markers have their own colour.** A muted brass, the same in Lead-DBS 4.0 and
BrainDeer, so a marker is told apart from contacts and insulation. Not lead data; recorded here
because it changes what users see.

**D5. OSS-DBS gets the device file's value where a primary source contradicts its default.**
`consumers/leads/ossdbs.toml` lists, per lead, the parameters sent from the device file instead
of OSS-DBS 0.5.9's default, each with its source: PINS L303 contact spacing 4.0 mm (Lin et al.
2020, doi:10.5334/tohm.551; OSS-DBS 3.0); Ad-Tech BF08R/BF10R/BF12R (SP05X and SP21X) tip 1.0 mm
(Ad-Tech's 2016 catalogue; OSS-DBS 1.28); SenSight B33005/B33015 tip 1.0 mm (implant manual
M982097A013 Rev A, Table 1; OSS-DBS 0.9); Abbott 6172/6173 diameter 1.27 mm (clinician's manual
ARTEN600237278 A; OSS-DBS 1.29). The rat electrode keeps OSS-DBS's value: no source.

## Cortical arrays

How the array files (`devices/grids/`) draw what a manufacturer leaves out, chosen once for every
vendor. Each such value is a `drawn` value whose convention names the decision; the catalogue
shows it as drawn.

**D6. Outline.** Where width and length are stated (Ad-Tech grids), `sheet.size` is stated and
only its `centre` is drawn, on the contacts' middle. Where only the width is stated (Ad-Tech and
DIXI strips), the sheet is drawn half that width out from the contact centres on every side.
Ad-Tech's stated strip length runs from the tip to the end of the taper into the tail; the
outline does not draw that taper, so the length is in the note, not in the drawing. Where no
size is stated (PMT, NeuroPace, Ad-Tech FG16B, FG32D and FG64D, whose drawings carry no
dimension of their own), the edge is drawn 2 mm beyond the contact discs: the distance
Ad-Tech's stated 8 mm strips (4 mm discs), its 2- and 4-row grids across the rows, and DIXI's
10 mm strips (6 mm discs) give.

**D7. Corners.** A strip has round ends, half circles of its drawn width (Ad-Tech, PMT and DIXI
draw round tips); a grid's corners are rounded at 2 mm. No vendor states a radius.

**D8. Contact disc thickness and cover.** No vendor states them. Every disc is drawn 0.1 mm
thick; where the disc is wider than its opening (Ad-Tech, DIXI), the sheet over its rim is drawn
0.1 mm (both state the disc lies between two silicone layers). Both stay well inside the
thinnest stated sheet (0.5 mm).

**D9. Exposed diameter not stated.** PMT states only the disc (3.0 mm): the exposed face is
drawn as the whole disc. NeuroPace states only an area (0.079 cm²): the exposed face is drawn as
the disc of that area (3.17 mm) and `exposed_area` keeps the stated value.

**D10. Drawings that do not say which side they show.** `next_row` is a property of the device
only once the side is known. Ad-Tech states it ("exposed contact surfaces facing DOWN": the
back), so its grids state `-y`. PMT's catalogue does not; its grids draw `next_row` as if the
picture showed the contact side, and `OPEN-QUESTIONS.md` asks for a check. Strips need no side.

**D11. Two-sided strips.** PMT 2110-12-003 numbers each face (1 to 6, 7 to 12, both from the tip)
but states no alignment between faces: each back contact is drawn behind the front contact of
the same place (`layout.positions` drawn). Ad-Tech DS08A labels only contacts 1 and 8, so which
face carries 2 to 7 is not stated; it is left out (`OPEN-QUESTIONS.md`).

**D12. Sheet thickness given as a bound or not at all.** A stated bound is drawn at the bound
(DIXI "< 0.8 mm": 0.8 mm, `at_most = 0.8`). Not stated at all (NeuroPace): 0.7 mm, the value
most strips of the collection state.

**D13. One stated spacing on a grid is the row pitch too.** Ad-Tech's table gives one "Contact
Spacing" per grid and its p. 4 drawing dimensions 10 mm between rows; PMT's grid pages state one
"10 mm center to center contact spacing". Both are taken as stated for rows as well. DIXI's
joined strips state no distance between the strips; they are not in the collection.

**D14. Conflicting sources.** A value stated for the model itself beats one inherited from a
series header or rounded on a page: PMT 2110TX-64-051 is 0.76 mm thick (AccessGUDID) not 0.5 mm
(header of the previous catalogue page), PMT 2110-12-003 1.01 mm (AccessGUDID, one of the three
thicknesses the catalogue offers) not "1 mm". Each conflict is in `OPEN-QUESTIONS.md`.

**D15. Variants by contact metal.** Models that differ only in contact metal (Ad-Tech `-SP`/`-SS`,
PMT 2110/2111) share one file: `models` lists both, `contact.material` is the platinum model's
and the note names the other.

## TMS coils

How the coil files (`devices/coils/`) draw their schematic where the documents leave something
out. The drawing is a schematic, not a field model: casing outline and windings as rings. Each
value no document states is a `drawn` value whose convention names the decision; the data sheet
marks it `*`.

**D16. Frame origin and casing.** The coil frame is SimNIBS's (z into the head, y away from the
handle). No document defines the origin; it is the centre of the casing's head-side surface,
where SimNIBS's Drakaki et al. 2022 models put it (observed). The casing is drawn as the box (or
disc) its stated outer dimensions bound, its longer side along x, centred on the windings, from
z = -thickness to 0; its real outline, rounded edges and the handle are not drawn. A coil whose
documents state no angle or curve is drawn flat.

**D17. Wing spacing.** No MagVenture document states where a figure-of-eight coil's two windings
sit. Where a catalogue states the winding and the casing, the wings are drawn side by side,
touching: centres one outer winding diameter apart. The stated casings leave room for that
(C-B60: 2 x 75 mm in 165 mm). Two round wing casings (Cool D-B80, 2 x ø110 mm) are drawn
touching at the bend (MV2024 gives its placebo variant, the Cool D-B80 A/P 9016E0541, which is
not in the collection, as "220 x 115 mm": twice the wing diameter long; whether measured flat or
bent is not said). Wings are drawn
overlapping only where a document states the overlap; where the stated winding is wider than the
stated casing (MC-B70, MCF-B70, Cool-B70, MC-P-B70), the coil is not drawn.

**D18. Winding depth.** No document states how deep the winding lies in the casing. The
winding's head-side face is drawn in the casing's head-side surface: its mid-plane half the
winding height deep. Farahmandrad et al. 2026 measured 1.7 to 7.5 mm from winding to surface on
other units; any one of their values would be a different coil's, so none is used.

**D19. Bent coils.** A stated angle (`face.angle`) is the angle between the two wings'
head-side faces. Each wing is turned (180° - angle) / 2 about the y axis at x = 0, z = 0, its
outer side towards the head. Only round wing casings are drawn bent (Cool D-B80); a box casing's
bend is not stated.

**D20. One document per drawing.** The drawing takes every value from one manufacturer
document: the one that states the casing's thickness together with the winding (MagVenture's
2011 accessories catalogue for every drawn MagVenture coil; the 2024 catalogue for the MRI-B91,
casing only). Values of other editions, papers and FDA summaries are listed beside it, not mixed
in. The 2008 catalogue is cited only where it differs from 2011.

**D21. What a file covers.** Models that differ only in cable length (MC-B65-HO-2, -HO-8) share
one file; the differing values carry `variant`. A coil no manufacturer document found describes
(MST-Twin, the Neurosoft, Nexstim, NeuroStar and BrainsWay coils, the Horizon 3.0 E-z Cool) has
`status = "unknown"`, values from FDA summaries, papers or compilations, and no drawing.
