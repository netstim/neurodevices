# Open questions

Values where the sources disagree, or where no source states them. The files keep what they have
until a source or a measurement settles the question: if you have one, please report it
([`CONTRIBUTING.md`](../CONTRIBUTING.md)). Conventions already settled are in
[`DECISIONS.md`](DECISIONS.md). The `Leads:`, `Arrays:` or `Coils:` line under each heading names
the devices the section is about; the catalogue shows the section on their pages.

## Cartesia X/HX `marker_position`, to be checked on a CT

Leads: `boston_vercise_cartesia_x`, `boston_vercise_cartesia_hx`

The files draw the marker as Boston's to-scale drawings show it (X: 14.5 to 20.5 mm, HX: 18.5 to
24.5 mm; `DECISIONS.md`, D1), but keep `marker_position` at 3.2.1's 16.0 and 20.0, 1.5 mm below
the drawn band's middle (17.5 and 21.5). It feeds DiODe's roll detection, so it changes only after
one Cartesia X CT shows where the marker's artefact centre lies.

## Dimensions known only from 3.2.1's meshes

Leads: `boston_vercise_directed`, `boston_vercise_cartesia_x`, `boston_vercise_cartesia_hx`, `abbott_directed_05`, `abbott_directed_15`, `medtronic_b33005`, `medtronic_b33015`, `aleva_directstim_directed`

No manufacturer prints these; the files take them from Lead-DBS 3.2.1's meshes, and they stay
until a primary source gives a number:

- Boston Vercise Directed: the 150 deg solid arc (210 deg window) and the 90 deg segment arc.
- Boston Cartesia X/HX: the 120 deg solid arc (240 deg window).
- Abbott 6172/6173: the marker's z position (10.0 to 11.5; 13.0 to 14.5), its 0.25 mm rings and
  the 150 deg solid arc.
- Medtronic SenSight B33005/B33015: the markers' z positions, their 2.3 mm length, the 0.2 mm gap
  between them, their 90 deg greatest width, and the 90 deg segment arc.
- Aleva directSTIM: the stripe's start (8.82 mm) and its 30 deg width, consistent with a drawing
  that is not to scale.

## Cartesia X/HX segment arc: 90 deg or 3.2.1's 100 deg

Leads: `boston_vercise_cartesia_x`, `boston_vercise_cartesia_hx`

The files draw each segmented contact 90 deg wide, the Vercise Directed's value. No Boston
document states the width for either lead, and Lead-DBS 3.2.1's Cartesia meshes draw 100 deg.
The value changes only with a source.

## SmartFlow contact 2's cone is not drawn

Leads: `smartflow_ngs_nc_06`

3.2.1's mesh of the SmartFlow cannula NGS-NC-06 widens contact 2 into a cone over its top 3 mm
(radius 0.135 mm, widening from about z = 10 to 0.44 mm at z = 13.0). The file has one
`contact_diameter` (0.27 mm), so the generated contact is a cylinder; the comparison with 3.2.1's
mesh measures the radius at mid-height and does not see the cone. Drawing it needs a new shape key.

## Aleva's oval contacts are drawn as arcs

Leads: `aleva_directstim_directed`

Aleva's lead manual PR-11506 Rev E (section 2, p. 3) describes each electrode as a "1 mm x 1.5 mm
oval"; 3.2.1's mesh draws oval contacts 84.9 deg wide. The files draw each as a rectangle of
`segment_arc` (81.9 deg, 1 mm as arc length on the 1.4 mm lead; 91.2 deg if the 1 mm is a chord)
by 1.5 mm. Drawing ovals needs a new shape key.

## Aleva's stored contact centres: 1.82 mm or 1.85 mm

Leads: `aleva_directstim_directed`

The file stores contact 1's level at z = 1.82 mm (3.2.1's template, and so on in 2 mm steps); the
manual PR-11506 Rev E gives a 1.1 mm tip and 1.5 mm contacts, which put it at 1.85 mm. Stored
coordinates change only on a decision, since every saved reconstruction of the lead is fitted to
them.

## The rodent electrodes' stored contact centres

Leads: `elaine_rat_electrode`, `fhc_wu_rat_electrode`

`elaine_rat_electrode` and `fhc_wu_rat_electrode` have one contact, the tip. Their stored centre
(`coords_mm`, from 3.2.1's template) is the tip contact's proximal end, not its middle: z =
0.1125 mm against a layout middle of 0.05625 mm (ELAINE, 0.056 mm apart), z = 0.25 mm against
0.125 mm (FHC WU, 0.125 mm apart). `head_position` is the middle in both files. The drawings,
meshes and solids use the layout; `contacts.csv` lists both (`z` and `z0`/`z1`). Stored
coordinates change only on a decision, as for Aleva's.

## Abbott's directed leads: stated contact areas are 3.5 % larger than the drawn ones

Leads: `abbott_directed_05`, `abbott_directed_15`

FDA SSED P140009/S039 (2020, p. 20) states 1.79 mm² per segment and 6.20 mm² per ring. The
files' diameter and contact length give 1.727 and 5.985 mm². The ratio, and with it
`segment_arc` (103.9 deg), agrees; the absolute difference means the stated areas assume a
slightly larger diameter or length than the stated dimensions. The dimensions are kept;
`contacts.csv` lists the drawn area.

## PMT grids: which side the catalogue draws

Arrays: `pmt_2110tx_16_076`, `pmt_2110tx_20_063`, `pmt_2110tx_32_074`, `pmt_2110tx_64_051`

PMT's catalogue PN 12876 Rev. 3 (pp. 10 to 13) draws contact 1 at the bottom left, contact 2 to
its right and the next row above, but does not say whether the picture shows the contact side or
the back. The files draw `next_row = "-y"` (contact side; `DECISIONS.md`, D10); if the pictures
show the back, it is `"+y"` and every grid is mirrored. A PMT IFU or a photo of a numbered grid
with its contacts facing the camera settles it.

Supporting, not proving: the same catalogue's dual-sided page (p. 18) draws each device as two
mirrored views, each with only its own face's contacts, so there PMT draws a face looking at its
contacts. Against it: AccessGUDID describes 2110-64-027 as "TOP & BOTTOM ROWS REVERSE NUMBERED,
CORNERS FACE DURA". No IFU, 510(k) text (K082474) or legible photo was found (3 Dec 2026).

## PMT 2110TX-64-051: sheet 0.76 mm or 0.5 mm

Arrays: `pmt_2110tx_64_051`

AccessGUDID 00650551056171 gives "Thickness 0.76 Millimeter"; the catalogue page (p. 13) has no
header, and the header of p. 12 says ".5 MM GRID THICKNESS". The file states 0.76 mm, the record
made for this model (`DECISIONS.md`, D14).

## PMT 2110-12-003: sheet 1.01 mm or 1 mm, and the faces' alignment

Arrays: `pmt_2110_12_003`

The catalogue (p. 18) says "1 MM GRID THICKNESS", AccessGUDID 00650551050902 "Thickness 1.01
Millimeter", one of the three thicknesses the catalogue offers (p. 8); the file states 1.01 mm.
Neither says whether each back contact (7 to 12) lies behind a front one (1 to 6); the file draws
it so (`DECISIONS.md`, D11).

## PMT 2110TX-20-063: one exit or two

Arrays: `pmt_2110tx_20_063`

The catalogue (p. 11) says "1 exit, 2 leads, 2 tails", AccessGUDID 00650551052975 "2 EXITS, 2
LEADS, 2 TAILS". The file records the two tails both give and no exit count (the schema has
none).

## Ad-Tech contact metal: platinum or platinum-iridium

Arrays: `adtech_ts02r_sp10x`, `adtech_ts04r_sp10x`, `adtech_ts04r_sp15x`, `adtech_ts06r_sp10x`, `adtech_ts08r_sp10x`, `adtech_ts10r_sp10x`, `adtech_ts12r_sp10x`, `adtech_ts04r_ap10x_0w6`, `adtech_ts06r_ap10x_0w6`, `adtech_ts08r_ap10x_0w6`, `adtech_fg08a_sp10x`, `adtech_fg16a_sp10x`, `adtech_fg16b_sp10x`, `adtech_fg20c_sp10x`, `adtech_fg32c_sp10x`, `adtech_fg32d_sp10x`, `adtech_fg48g_sp10x`, `adtech_fg64c_sp10x`, `adtech_fg64d_sp10x`

The catalogue MKTG-3006 Rev. M names the `-SP` contacts "platinum" model by model; the 510(k)
summary K191186 (2020, p. 9) says "Platinum/Iridium or Stainless Steel" for the family. The
files keep the catalogue's word. All Ad-Tech values come from that 2008 catalogue (the models
are still listed in AccessGUDID under K191186, but no current Ad-Tech document gives outline or
thickness).

## Ad-Tech FG64C and FG64D: sheet thickness from the page before

Arrays: `adtech_fg64c_sp10x`, `adtech_fg64d_sp10x`

The catalogue's p. 5, which draws these grids, has no end view; the files take the "0.7 mm End
view" of p. 4, the first page of the same grid series.

## DIXI catalogue numbers

Arrays: `dixi_302652_000`, `dixi_302653_000`, `dixi_302654_000`

AccessGUDID and Cadwell's brochure use 302652-000 to 302658-000; DIXI's 510(k) K201931 uses
C10-04CIOM to C10-16CIOM. No document pairs them; each configuration occurs once in both lists,
so 302652-000, 302653-000 and 302654-000 are the 510(k)'s 1 x 4 (C10-04CIOM), 1 x 6
(C10-06BIOM) and 1 x 8 (C10-08AIOM) strips. The files list only the DIXI numbers and take
from the 510(k) only what it states for every configuration (disc 6.0 mm, stainless steel,
contacts numbered from the tip).

## NeuroPace Cortical Strip Lead: the paddle is not stated

Arrays: `neuropace_cortical_strip_lead`

The physician manual DN 1019727 and the SSED P100026 give the layout, the electrode area
(0.079 cm²) and the lead body (1.27 mm), but no paddle width, length or thickness and no
contact diameter. The file draws them by the collection's conventions (`DECISIONS.md`, D6). An
NIH exhibit gives "3.175 mm Ø" but could not be retrieved, so it is not used.

## Arrays not in the collection yet

Arrays: none in the collection

Models whose layout or outline the schema cannot describe, or whose documents do not state
it. None is approximated.

- Ad-Tech DS08A-SP10X-000 (dual-sided strip, Rev. M p. 12): only contacts 1 (side 1) and 8
  (side 2) are labelled; which side carries 2 to 7 is not stated, and `layout.back` cannot be
  drawn. Also its 0.9 mm end view is drawn beside another model (DG20A).
- Ad-Tech FG64C-SP10X-0C6 (contoured 8 x 8, Rev. M p. 3): slits and notches between contact
  groups, a non-convex outline; their positions are not stated, nor is the thickness.
- DIXI 302657-000 (2 x 8) and 302658-000 (4 x 4): strips joined side by side, each with its own
  rounded tip, neck and tail (510(k) K201931, p. 5 to 6), a non-convex outline; the distance
  between the strips and the side the schematic shows are not stated.
- CorTec AirRay 64-contact grid (510(k) K183437): 8 x 8 only counted on a photo, which side is
  80 mm and which 86 mm not stated, no numbering, no catalogue number.
- High-density films (Precision Layer 7-T K242618, 1024 contacts; NeuroOne K192764): no layout
  stated.

A schema extension that would admit several of these: an array of several bodies (strips joined
by a perforated web, or separate paddles), each a convex outline with its own tail, and drawn
`layout.back`. Not built yet.

## MC-B70: which winding

Coils: `magventure_mc_b70`, `magventure_mc_p_b70`

MagVenture's catalogues disagree on the MC-B70's winding: 2008 "Inner diameter 20mm", "Outer
diameter 100mm" (p. 11); 2011 25 mm and 97 mm (p. 14). Thielscher and Kammer 2004 measured radii
of 1.2 and 5.4 cm on one unit (24 and 108 mm), Deng et al.'s compilation has the same,
Farahmandrad et al. 2026 measured 24.3 and 96.5 mm with the wings overlapping by 26 mm. The
editions also differ in weight (0.9 / 1.1 kg), cable (1.3 / 1.7 m) and thickness ("33 mm" /
"16/33 mm"). The 2011 MC-P-B70 page keeps the 2008 winding (20 / 100 mm). Every value is in the
files; no drawing, because no manufacturer document states the overlap (`DECISIONS.md`, D17).
A drawing from Farahmandrad's overlap would mix a measured unit into a manufacturer drawing.

## RT-120 and RT-120-II: casing length swapped between catalogues

Coils: `magventure_rt_120`, `magventure_rt_120_ii`

The 2011 catalogue gives the RT-120 "ø90 x 200 x 26 mm" (p. 18) and the RT-120-II
"ø90 x 175 x 26 mm" (p. 19); the 2024 catalogue the other way round (pdf p. 18: RT-120 9016E0641
"ø90 x 175 x 26 mm", RT-120-II 9016E0651 "ø90 x 200 x 26 mm"). Both are in the files. Which is
right? Neither is drawn; the loops' shape ("ø30 x 110 mm", "ø80 x 160 mm") is not stated either.

## C-B60: winding height 11 or 12 mm

Coils: `magventure_c_b60`

MagVenture's 2011 catalogue: "Winding height 11mm" (p. 12); Neurosoft's 510(k) K160309, quoting
the MagVita system: "Winding height - 12 mm". The 2008 catalogue counts the windings "2 x 10",
2011 and K160309 "2x (2 x 5)". The drawing uses 2011 (`DECISIONS.md`, D20).

## Neurosoft FEC-02-100-C and AFEC-02-100-C: winding area 184725 mm²

Coils: `neurosoft_fec_02_100_c`, `neurosoft_afec_02_100_c`

Neurosoft's 510(k) K160309 (Table 5.1, p. 5-4) prints "Area = 184725 mm2" for both
liquid-cooled coils, though their loops are those of the uncooled FEC-02-100 (47x50 and 97x100
mm, "Area = 91560 mm2") and AFEC-02-100 (36x51 and 84x106 mm, "Area = 87200 mm2"). What the
area measures is not stated. Each file keeps the printed value.

## Outlines that changed between the 2011 and 2024 catalogues

Coils: `magventure_mcf_b65`, `magventure_cool_b65`, `magventure_mc_b65_ho`, `magventure_mcf_125`

2011 against 2024: MCF-B65 and Cool-B65 174 x 94 mm against 172 x 92 mm; MC-B65-HO 162 x 85 mm
against 165 x 85 mm; MCF-125 ø140.5 mm against ø140 mm. Redesign or rounding? The drawings use
2011, the only edition that states the thickness with the winding (`DECISIONS.md`, D20).

## Weights and cables that differ between the 2008 and 2011 catalogues

Coils: `magventure_cool_b65`, `magventure_d_b80`

Cool-B65 "3.4kg" (2008, p. 23) against "1.7kg" (2011, p. 27); neither says what it includes.
D-B80 ("DB-80" in 2008) 0.5 kg and 2 m cable (p. 22) against 0.9 kg and
1.7 m (2011, p. 20). Both values are kept.

## MRI-B91: penetration depth printed in two units that disagree

Coils: `magventure_mri_b91`

MV2024 (pdf p. 17) prints "31.5 mm / 1.22 in."; 31.5 mm is 1.24 in, 1.22 in is 31.0 mm. The
file keeps 31.5 mm as printed first.

## MRi-B90 II: what "ø35/ø52" means

Coils: `magventure_mri_b90_ii`

The 2011 catalogue prints "Inner diameter 2 x ø35/ø52" and "Outer diameter 2 x ø75/ø92" with a
stated centre distance of 79 mm. Two winding layers of different size, or the winding and its
former? Kept as text; not drawn.

## The drawing's conventions

Coils: `magventure_c_100`, `magventure_mc_125`, `magventure_mcf_75`, `magventure_mcf_125`, `magventure_cool_125`, `magventure_mc_b35`, `magventure_c_b60`, `magventure_mc_b65_ho`, `magventure_mcf_b65`, `magventure_cool_b65`, `magventure_cool_b35`, `magventure_cool_d_b80`, `magventure_mri_b91`

No document states the coil frame's origin, where the two wings sit, how deep the winding lies
or how a bent coil's wings turn. The files draw them by the collection's conventions
(`DECISIONS.md`, D16; `DECISIONS.md`, D17; `DECISIONS.md`, D18; `DECISIONS.md`, D19); to be
confirmed, ideally against a CT (Farahmandrad et al. 2026 measured winding-to-surface gaps of 1.7
to 7.5 mm).

## SimNIBS's Brainsight conversion: which side to multiply

Coils: every coil (the frame)

SimNIBS's `nnav.py` (commit fde509f) imports Brainsight positions as
`matsimnibs @ self._simnibs2brainsight()` and exports them as
`np.matmul(self._simnibs2brainsight(), matsimnibs)`. `coils/coils.json` quotes both and decides
neither.

## Coils not in the collection yet

Coils: none in the collection

Left out because no document found states one of their dimensions, or their identity is not
shown. None is approximated.

- Magstim Double 70mm (9790, 9925-00, legacy): Thielscher and Kammer's X-ray and Deng et al.'s
  row 31 ("P/N 9925, 3190") exist, no Magstim document with dimensions; its values are under the
  D70mm Remote Control Coil (3190-00), the row Deng shares.
- Magstim D70 Alpha (4150-00, flat 4170-00), D70² (4102-00), D50 Alpha (flat, 4186-00), D50
  Alpha BI (4185-00): the 2025 catalogue's grid gives E-field, dB/dt, B and pulse width, no
  dimension. SimNIBS's D50 Alpha BI model's provenance is undocumented.
- Magstim Single 90mm (3192-00 remote, 3193-00 standard): Deng et al.'s 90 mm row and
  Farahmandrad's "High Power 90 mm" do not name a part number.
- Magstim 110mm Double Cone (4610-00): Deng et al.'s row is P/N 9902; no Magstim dimension.
- Deymed 70BF, 50BF, 120BFV: "70 mm" and "50 mm" are model sizes, not stated winding diameters;
  Drakaki et al. 2022 field models exist.
- MAG & More PMD25: not on the current web site; a Drakaki model exists.
- YIRUIDE CCY coils: the site could not be reached.
- Cadwell Corticoil and FocalPoint, Rogue Research CL70H001, CL70L001, COIL001, CL70C001: in
  Farahmandrad et al. 2026 only; no manufacturer document found.
- MagVenture's 2024 catalogue also lists MMC-90, Cool-40, Cool-B35 RO/HO, Cool-B65 RO, CO and
  A/P, Cool-B70 A/P, Cool D-B80 A/P, MCF-P-B65, MCF-P-B70, MRI-B91 Air Cooled and Cool-D50 with
  outer dimensions; they are not entered yet.

