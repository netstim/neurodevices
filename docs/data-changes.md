# Data changes

Every lead value changed on purpose since the lead files were imported from Lead-DBS's electrode
registry, oldest first. This is a log of corrections to the data, not a release changelog.

`tests/fixtures/leaddbs4_registry_golden.json`, the registry as imported, is never edited.
`tests/test_golden_leaddbs4.py` holds the same lists as the tables here (`CHANGES`,
`SHAPE_CHANGES`): it applies each change to its fixture, keeps every other value pinned bit for
bit, and fails when a change no longer applies or a table here differs from its list.

## 0.2.0

Changes to the device files of every family since 0.1.1. A lead value the tables below pin is
also listed there, dated 2026-12-11. No mesh, placement or drawing changes.

### All families

- All three data digests change. Each now covers only the `.toml` files the loaders read, and its
  first line names the family for leads too (`neurodevices data leads`); `SCHEMA.md` and any
  other file are no longer covered, and a folder that is no family is an error (`formats.md`,
  "The data digest"). The geometry versions stay at 1.
- An id is lowercase letters and digits joined by single `_` (the three `SCHEMA.md` files and the
  loader); only the SmartFlow cannula's id had a `-`.

### Leads

- The 20 Ad-Tech leads are named "Ad-Tech …", not "AdTech …". The 16 that Lead-DBS 3.2.1 has
  keep their 3.2.1 name as `name_3_2_1` in `consumers/leads/leaddbs3.toml`. Every old name still
  finds its lead, because it normalises to the id.
- The SmartFlow cannula's id is `smartflow_ngs_nc_06` (was `smartflow_ngs-nc-06`).
  `leaddbs3.toml` keeps 3.2.1's file stem as `matfname = "smartflow_ngs-nc-06"`. `find_lead`
  still takes the old id; `get_lead` does not.
- All 8 Ad-Tech Behnke-Fried leads are in the group "Ad-Tech Behnke-Fried (sEEG)" (was "…; first
  gap differs from the rest", which the SP05X leads contradicted).
- SDE-08 S14 note: it no longer describes a Legacy version that 3.2.1 does not have.
- Ad-Tech SD10R-SP05X Choi note: the values are Lead-DBS 3.2.1's, with no published source (was
  "a personal communication"). The lead still names no `source`.
- DIXI MM08-06B33, -06B40, -06B51, -08L27, -09A51 and -12L41 notes: one sentence each, citing
  "Despouy et al. 2020".
- Ad-Tech BF08R-SP21X, BF10R-SP05X/-SP21X and BF12R-SP05X/-SP21X: `source` adds Ad-Tech's 2016
  catalogue, the source of their 1.0 mm tip.
- Ad-Tech SD06R-SP26X and SD08R/SD10R/SD14R-SP05X: `source` adds the 2014 and 2019 catalogues
  (MKTG-3006 Rev T and Rev Y) that their notes compare the tip with.
- Cartesia HX `marker_source` names brochure NM-1955701-AA, as the Cartesia X does.
- Consumer tables: the `ossdbs.toml` header lists every entry Lead-DBS 4.0 adds to 3.2.1's
  `electrode_names` map. `leaddbs3.toml` dates the generic 'SEEG' case to Lead-DBS 3.3, and
  `leaddbs4.toml` says what a directional lead without a DiODe solver gets.
- Comments only: 7 file paths corrected to `consumers/leads/leaddbs3.toml`; the Cartesia X/HX
  headers no longer claim only the numbering differs from 3.2.1; the Boston `segment_arc` values
  say they have no source (`OPEN-QUESTIONS.md`).

### Cortical arrays

- `pmt_2110tx_16_076`: `sources.layout` lists catalogue PN 12876 p. 10 once (it was listed
  twice).
- All 8 PMT files: the edition date is written `(2015-06)` (was `(06/2015)` in sources and
  `(2015)` in the header comment), as the lead files write dates.
- `neuropace_cortical_strip_lead`: the `contact.exposed_diameter` convention says `0.079 cm²`
  (was `cm2`).
- `dixi_302652_000`, `dixi_302653_000`, `dixi_302654_000`: DIXI's web page is cited as a Wayback
  capture (was a page title with no URL). The note adds "Stated width: 10 mm.", the width the
  margin convention cites.
- The 10 Ad-Tech strips (`adtech_ts02r_sp10x` to `adtech_ts12r_sp10x`,
  `adtech_ts0{4,6,8}r_ap10x_0w6`): the single tail lists every contact (`tails.contacts`), as the
  FG08A, FG16A, DIXI, PMT and NeuroPace files already did.
- `adtech_fg16b_sp10x`, `adtech_fg32d_sp10x`, `adtech_fg64d_sp10x`: the note reads "The catalogue
  gives no outline dimensions for this grid".
- `grids/SCHEMA.md`: the examples match the files.

### TMS coils

- `magventure_mri_b90_ii`: `catalogue_numbers` ("9016E066-", as MV2011 prints it) removed; the
  note says "MV2011 lists it as 9016E066- (the MRI-B91 is 9016E0661)", as the MC-P-B70 file does.
- `magventure_mc_b35`, `magventure_mc_b65_ho`: the notes cite "SCHEMA.md, 'Frame and units'" (was
  'Frame', no such heading).
- `magstim_d70mm_afc`: the K143531 `winding.conductor` and K171902 `winding.turns` quotes are the
  whole table cells; the K160309 inductance quote is "Average Inductance 12 μH", and the note
  that repeated it is gone.
- `neuronetics_neurostar`: the K143531 `winding.conductor` quote is the whole cell; the value
  drops the added "the".
- `magventure_mc_b70`: the tk2004 text values keep the printed words: `winding.conductor` "The
  wire is 3.5 mm thick", `winding.wing_angle` "18.5 and 16" with the note "degrees; left wing
  18.5, right wing 16".
- `magventure_mst_twin`: `winding.wing_angle` value "opening angle from origin = 100°" (was
  "… 100º", the ordinal sign; the quote keeps º).
- `brainsway_h1`, `magventure_c_b60`, `magventure_mc_b70`, `magventure_mst_twin`,
  `neuronetics_neurostar`: the SimNIBS coil NIfTI pointers carry `sha256`, as
  `magstim_d70mm_remote` already did.
- `magventure_rt_120`: `drawing.none` quotes the RT-120's own "ø80 x160 mm" (was the RT-120-II's
  "ø80 x 160 mm").
- `magventure_rt_120_ii`: the MV2011 p. 19 dB/dt quote ends "near the coil surface".
- `magventure_cool_b65`: the K160309 dB/dt value gets a note: the row is labelled "C-B65" and
  read as the Cool-B65.
- `neurosoft_fec_02_100_c`, `neurosoft_afec_02_100_c`: `winding.area` 184725 gets the note "as
  printed; the (A)FEC-02-100, with the same loops, states 91560 / 87200 mm²"
  (`OPEN-QUESTIONS.md`).
- `magventure_mc_b65_ho`: the two Drakaki values carry `variant = "MC-B65-HO-8"`; the web page is
  cited for models and catalogue numbers as "MC-B65-HO-8 only".
- `magventure_cool_d_b80`: the note names MV2024's placebo variant Cool D-B80 A/P (9016E0541,
  "220 x 115 mm"), not in the collection, which D17 argues from.
- `magventure_cool_b70`: the web page source of `catalogue_numbers` reads "printed '9016EO521'"
  (the page has a letter O).
- 4 Neurosoft files: the note's unsourced sentence about a generation 03 is gone; the `where` of
  the pulse-width row uses µ (U+00B5).
- `magstim_d70mm_remote`: "The comparison grid's footnote" (was "The grid's footnote").
- `_documents.toml`: the 3 distributor PDFs, Magstim's catalogue and the 24 product web pages are
  cited as Wayback captures. The 4 PDFs' captures are byte-identical to the copies read (`sha256`
  and `accessed` unchanged); for the 24 web pages, `sha256` is the capture's and `accessed` is
  2026-12-11. `mv2008` has no capture: its URL is now `https`, with the same bytes.
- `_documents.toml` titles: `ms2025` "(2025-01)", `mv2024` "(2024-02)" (were "(January 2025)",
  "(February 2024)"); `k160309` drops the year, like the other six 510(k) titles.
- `coils/SCHEMA.md`: the field-model example no longer pairs the C-B60 `.ccd` with the NIfTI's
  size; a line lists the optional keys; web pages and distributor copies are cited as captures.

## Registry values

| Date | Lead | Field | Old | New | Reason |
| --- | --- | --- | --- | --- | --- |
| 2026-11-30 | aleva_directstim_directed | tip_diameter | `0.5` | unset | The tip is a hemisphere of the full 1.4 mm (unset: lead_diameter). Aleva's lead manual PR-11506 Rev E gives a 1.4 mm outer diameter and 3.2.1's own mesh draws the tip at full width; 3.2.1's 0.5 mm has no source and is kept in consumers/leads/leaddbs3.toml (v3_tip_diameter). |
| 2026-11-30 | aleva_directstim_directed | v3_tip_diameter | unset | `0.5` | 3.2.1's stated tip diameter, kept as a 3.2.1 value of the correction (see the row above); the fixture predates the key. |
| 2026-12-11 | adtech_bf08r_sp05x | elmodel | `'AdTech BF08R-SP05X'` | `'Ad-Tech BF08R-SP05X'` | Ad-Tech spelt as the lead's vendor and group and every array file write it. Lead-DBS 3.x's "AdTech ..." still finds the lead (it normalizes to the id) and is kept as name_3_2_1 in consumers/leads/leaddbs3.toml. |
| 2026-12-11 | adtech_bf08r_sp21x | elmodel | `'AdTech BF08R-SP21X'` | `'Ad-Tech BF08R-SP21X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_bf08r_sp61x | elmodel | `'AdTech BF08R-SP61X'` | `'Ad-Tech BF08R-SP61X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_bf09r_sp61x_0bb | elmodel | `'AdTech BF09R-SP61X-0BB'` | `'Ad-Tech BF09R-SP61X-0BB'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_bf10r_sp21x | elmodel | `'AdTech BF10R-SP21X'` | `'Ad-Tech BF10R-SP21X'` | As for the BF08R-SP05X (rows above), without name_3_2_1: Lead-DBS 3.2.1 lacks the model. |
| 2026-12-11 | adtech_bf12r_sp21x | elmodel | `'AdTech BF12R-SP21X'` | `'Ad-Tech BF12R-SP21X'` | As for the BF08R-SP05X (rows above), without name_3_2_1: Lead-DBS 3.2.1 lacks the model. |
| 2026-12-11 | adtech_bf10r_sp05x | elmodel | `'AdTech BF10R-SP05X'` | `'Ad-Tech BF10R-SP05X'` | As for the BF08R-SP05X (rows above), without name_3_2_1: Lead-DBS 3.2.1 lacks the model. |
| 2026-12-11 | adtech_bf12r_sp05x | elmodel | `'AdTech BF12R-SP05X'` | `'Ad-Tech BF12R-SP05X'` | As for the BF08R-SP05X (rows above), without name_3_2_1: Lead-DBS 3.2.1 lacks the model. |
| 2026-12-11 | adtech_rd06r_sp05x | elmodel | `'AdTech RD06R-SP05X'` | `'Ad-Tech RD06R-SP05X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_rd08r_sp05x | elmodel | `'AdTech RD08R-SP05X'` | `'Ad-Tech RD08R-SP05X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_rd10r_sp03x | elmodel | `'AdTech RD10R-SP03X'` | `'Ad-Tech RD10R-SP03X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_rd10r_sp05x | elmodel | `'AdTech RD10R-SP05X'` | `'Ad-Tech RD10R-SP05X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_rd10r_sp06x | elmodel | `'AdTech RD10R-SP06X'` | `'Ad-Tech RD10R-SP06X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_rd10r_sp07x | elmodel | `'AdTech RD10R-SP07X'` | `'Ad-Tech RD10R-SP07X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_rd10r_sp08x | elmodel | `'AdTech RD10R-SP08X'` | `'Ad-Tech RD10R-SP08X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_sd06r_sp26x | elmodel | `'AdTech SD06R-SP26X'` | `'Ad-Tech SD06R-SP26X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_sd08r_sp05x | elmodel | `'AdTech SD08R-SP05X'` | `'Ad-Tech SD08R-SP05X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_sd10r_sp05x | elmodel | `'AdTech SD10R-SP05X'` | `'Ad-Tech SD10R-SP05X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_sd10r_sp05x_choi | elmodel | `'AdTech SD10R-SP05X Choi'` | `'Ad-Tech SD10R-SP05X Choi'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | adtech_sd14r_sp05x | elmodel | `'AdTech SD14R-SP05X'` | `'Ad-Tech SD14R-SP05X'` | As for the BF08R-SP05X (rows above). |
| 2026-12-11 | sde_08_s14 | note | `'The tip is a 2 mm contact; only Lead-DBS 3.2.1 separates this model from its Legacy version, whose 1.5 mm tip is insulated.'` | `'The tip is a 2 mm contact; unlike the S8, S10, S12 and S16, it has no Legacy version in Lead-DBS 3.2.1.'` | The old note described a Legacy version of the S14, which Lead-DBS 3.2.1 does not have; it has Legacy versions of the S8, S10, S12 and S16 only. |
| 2026-12-11 | adtech_sd10r_sp05x_choi | note | `"Specifications from a personal communication to Lead-DBS 3.2.1 (2020); its 2.4 mm gap differs from Ad-Tech's standard 2.59 mm."` | `"Lead-DBS 3.2.1's values for a variant of the SD10R-SP05X, with no published source; its 2.4 mm gap differs from Ad-Tech's standard 2.59 mm."` | Names the values as Lead-DBS 3.2.1's, with no published source, as SCHEMA.md's fallback rule asks, instead of an unpublished personal communication. |
| 2026-12-11 | dixi_mm08_06b33 | note | `'Macro contacts only, no micro wires; covers MM08-06B33D12 and -P12. Its 3 unwired middle rings show on CT but are not modelled; the ring layout is from Despouy 2020, not DIXI.'` | `'Macro contacts only, no micro wires (covers MM08-06B33D12 and -P12); its 3 unwired middle rings show on CT but are not modelled, and the ring layout is from Despouy et al. 2020, not DIXI.'` | One sentence, as SCHEMA.md asks of a note, and "Despouy et al. 2020" as other notes cite a paper. |
| 2026-12-11 | dixi_mm08_06b40 | note | `'Macro contacts only, no micro wires; covers MM08-06B40D12 and -P12. Its 5 unwired middle rings show on CT but are not modelled; the ring layout is from Despouy 2020, not DIXI.'` | `'Macro contacts only, no micro wires (covers MM08-06B40D12 and -P12); its 5 unwired middle rings show on CT but are not modelled, and the ring layout is from Despouy et al. 2020, not DIXI.'` | As for the MM08-06B33 (row above). |
| 2026-12-11 | dixi_mm08_06b51 | note | `'Macro contacts only, no micro wires; covers MM08-06B51D12 and -P12. Its 7 unwired middle rings show on CT but are not modelled; the ring layout is from Despouy 2020, not DIXI.'` | `'Macro contacts only, no micro wires (covers MM08-06B51D12 and -P12); its 7 unwired middle rings show on CT but are not modelled, and the ring layout is from Despouy et al. 2020, not DIXI.'` | As for the MM08-06B33 (rows above). |
| 2026-12-11 | dixi_mm08_09a51 | note | `'Macro contacts only, no micro wires; covers MM08-09A51D08. GUDID gives its length as 40.8 mm, a typo for 50.8 mm (Despouy 2020).'` | `'Macro contacts only, no micro wires (covers MM08-09A51D08); GUDID gives its length as 40.8 mm, a typo for 50.8 mm (Despouy et al. 2020).'` | As for the MM08-06B33 (rows above). |
| 2026-12-11 | dixi_mm08_08l27 | note | `'Macro contacts only, no micro wires; covers MM08-08L27D08 to -P08, every micro-wire exit. Same contacts as the D08-08AM.'` | `'Macro contacts only, no micro wires (covers MM08-08L27D08 to -P08, every micro-wire exit), with the same contacts as the D08-08AM.'` | One sentence, as SCHEMA.md asks of a note. |
| 2026-12-11 | dixi_mm08_12l41 | note | `'Macro contacts only, no micro wires; covers MM08-12L41D08 to -P08, every micro-wire exit. Same contacts as the D08-12AM.'` | `'Macro contacts only, no micro wires (covers MM08-12L41D08 to -P08, every micro-wire exit), with the same contacts as the D08-12AM.'` | As for the MM08-08L27 (row above). |
| 2026-12-11 | adtech_bf08r_sp21x | source | `['gudid:00841823100528', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'https://web.archive.org/web/20250520134822/https://adtechmedical.com/sites/default/files/inline-files/AT10036-1-B%2C%20Rev.%20E%20BF%20and%20WB%20Depth%20Electrodes%20%28EU%29_0.pdf']` | `['gudid:00841823100528', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'https://web.archive.org/web/20250520134822/https://adtechmedical.com/sites/default/files/inline-files/AT10036-1-B%2C%20Rev.%20E%20BF%20and%20WB%20Depth%20Electrodes%20%28EU%29_0.pdf', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf']` | Adds Ad-Tech's 2016 catalogue (p. 21), the source of the 1.0 mm tip, which consumers/leads/ossdbs.toml and DECISIONS.md, D5 cite for this lead. |
| 2026-12-11 | adtech_bf10r_sp21x | source | `['gudid:00841823109651', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'OSS-DBS 0.5.9 electrode defaults (BF10R_SP21X_0C3)']` | `['gudid:00841823109651', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'OSS-DBS 0.5.9 electrode defaults (BF10R_SP21X_0C3)']` | As for the BF08R-SP21X (rows above). |
| 2026-12-11 | adtech_bf12r_sp21x | source | `['gudid:00841823109620', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'OSS-DBS 0.5.9 electrode defaults (BF12R_SP21X_0C3)']` | `['gudid:00841823109620', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'OSS-DBS 0.5.9 electrode defaults (BF12R_SP21X_0C3)']` | As for the BF08R-SP21X (rows above). |
| 2026-12-11 | adtech_bf10r_sp05x | source | `['gudid:00841823109668', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'OSS-DBS 0.5.9 electrode defaults (BF10R_SP05X_0BH)']` | `['gudid:00841823109668', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'OSS-DBS 0.5.9 electrode defaults (BF10R_SP05X_0BH)']` | As for the BF08R-SP21X (rows above). |
| 2026-12-11 | adtech_bf12r_sp05x | source | `['gudid:00841823109637', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'OSS-DBS 0.5.9 electrode defaults (BF12R_SP05X_0BH)']` | `['gudid:00841823109637', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'OSS-DBS 0.5.9 electrode defaults (BF12R_SP05X_0BH)']` | As for the BF08R-SP21X (rows above). |
| 2026-12-11 | adtech_sd06r_sp26x | source | `['gudid:00841823107640', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'https://web.archive.org/web/20250520120731/https://adtechmedical.com/sites/default/files/inline-files/AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Electrodes%20%28EU%29_0.pdf']` | `['gudid:00841823107640', 'https://web.archive.org/web/20240709203134/https://www.cephalon.eu/wp-content/uploads/2010/03/AdTech-2014-Product-Catalog.pdf', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'https://web.archive.org/web/20250520120731/https://adtechmedical.com/sites/default/files/inline-files/AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Electrodes%20%28EU%29_0.pdf']` | Adds Ad-Tech's 2014 and 2019 catalogues (MKTG-3006 Rev T and Rev Y), which the note compares the tip with. |
| 2026-12-11 | adtech_sd08r_sp05x | source | `['gudid:00841823109286', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'https://web.archive.org/web/20250520120731/https://adtechmedical.com/sites/default/files/inline-files/AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Electrodes%20%28EU%29_0.pdf']` | `['gudid:00841823109286', 'https://web.archive.org/web/20240709203134/https://www.cephalon.eu/wp-content/uploads/2010/03/AdTech-2014-Product-Catalog.pdf', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'https://web.archive.org/web/20250520120731/https://adtechmedical.com/sites/default/files/inline-files/AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Electrodes%20%28EU%29_0.pdf']` | As for the SD06R-SP26X (rows above). |
| 2026-12-11 | adtech_sd10r_sp05x | source | `['gudid:00841823109354', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'https://web.archive.org/web/20250520120731/https://adtechmedical.com/sites/default/files/inline-files/AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Electrodes%20%28EU%29_0.pdf']` | `['gudid:00841823109354', 'https://web.archive.org/web/20240709203134/https://www.cephalon.eu/wp-content/uploads/2010/03/AdTech-2014-Product-Catalog.pdf', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'https://web.archive.org/web/20250520120731/https://adtechmedical.com/sites/default/files/inline-files/AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Electrodes%20%28EU%29_0.pdf']` | As for the SD06R-SP26X (rows above). |
| 2026-12-11 | adtech_sd14r_sp05x | source | `['gudid:00841823109477', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'https://web.archive.org/web/20250520120731/https://adtechmedical.com/sites/default/files/inline-files/AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Electrodes%20%28EU%29_0.pdf']` | `['gudid:00841823109477', 'https://web.archive.org/web/20240709203134/https://www.cephalon.eu/wp-content/uploads/2010/03/AdTech-2014-Product-Catalog.pdf', 'https://web.archive.org/web/20210114215134/https://www.cephalon.eu/wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf', 'https://web.archive.org/web/20240616000125/https://www.cormedica.fr/wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf', 'https://web.archive.org/web/20250520120731/https://adtechmedical.com/sites/default/files/inline-files/AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Electrodes%20%28EU%29_0.pdf']` | As for the SD06R-SP26X (rows above). |

## Shape keys of the directional leads

`segment_arc`, `marker` and `marker_source` were added after the import. They are pinned by
`tests/fixtures/shape_keys_golden.json` (the eight directional leads as of 30 Nov 2026, never
edited); a change is listed here with the key's whole old and new value.

| Date | Lead | Field | Old | New | Reason |
| --- | --- | --- | --- | --- | --- |
| 2026-11-30 | boston_vercise_cartesia_x | marker | `[{'z': [14.5, 14.7]}, {'z': [14.7, 17.3], 'facing': 2, 'arc': 120.0}, {'z': [17.3, 17.5]}]` | `[{'z': [14.5, 15.0]}, {'z': [15.0, 20.0], 'facing': 2, 'arc': 120.0}, {'z': [20.0, 20.5]}]` | Boston's to-scale drawing (manual 92328632-09 Rev B Table 23; Fig. 11) and brochure NM-1955701-AA draw a 6.0 mm band from 14.5 mm with about 0.5 mm rings, and the printed Distal Length (20.5 mm) ends at it; 3.2.1's 3.0 mm band has no source. marker_position stays 16.0 (3.2.1's value) until checked on a CT. |
| 2026-11-30 | boston_vercise_cartesia_x | marker_source | `"End rings and a band whose solid part faces contact 2 (1A) per Boston's implant manual 92328632-09 Rev B (Table 23 drawing; Fig. 11; p. 11); the 0.2 mm ring widths, the 3.0 mm length and the 120 deg solid arc (240 deg window) measured from the Lead-DBS 3.2.1 mesh; Boston's to-scale drawings show the band about 6 mm long, an open question"` | `"End rings and a band whose solid part faces contact 2 (1A) per Boston's implant manual 92328632-09 Rev B (Table 23 drawing; Fig. 11; p. 11); the 6.0 mm length from 14.5 to 20.5 mm and the 0.5 mm rings measured on that to-scale drawing, whose printed Distal Length (20.5 mm) ends at the band, the same in Boston's Cartesia X & HX brochure NM-1955701-AA; the 120 deg solid arc (240 deg window) measured from the Lead-DBS 3.2.1 mesh"` | Names the drawing as the source of the length and the rings (row above). |
| 2026-11-30 | boston_vercise_cartesia_hx | marker | `[{'z': [18.5, 18.7]}, {'z': [18.7, 21.3], 'facing': 2, 'arc': 120.0}, {'z': [21.3, 21.5]}]` | `[{'z': [18.5, 19.0]}, {'z': [19.0, 24.0], 'facing': 2, 'arc': 120.0}, {'z': [24.0, 24.5]}]` | As for the Cartesia X: Boston's to-scale drawing (manual Table 24) draws a 6.0 mm band from 18.5 mm with about 0.5 mm rings, and the printed Distal Length (24.5 mm) ends at it. marker_position stays 20.0 (3.2.1's value) until checked on a CT. |
| 2026-11-30 | boston_vercise_cartesia_hx | marker_source | `"End rings and a band whose solid part faces contact 2 (1A) per Boston's implant manual 92328632-09 Rev B (Table 24 drawing; Fig. 11; p. 11); the 0.2 mm ring widths, the 3.0 mm length and the 120 deg solid arc (240 deg window) measured from the Lead-DBS 3.2.1 mesh; Boston's to-scale drawings show the band about 6 mm long, an open question"` | `"End rings and a band whose solid part faces contact 2 (1A) per Boston's implant manual 92328632-09 Rev B (Table 24 drawing; Fig. 11; p. 11); the 6.0 mm length from 18.5 to 24.5 mm and the 0.5 mm rings measured on that to-scale drawing, whose printed Distal Length (24.5 mm) ends at the band; the 120 deg solid arc (240 deg window) measured from the Lead-DBS 3.2.1 mesh"` | Names the drawing as the source of the length and the rings (row above). |
| 2026-11-30 | abbott_directed_05 | segment_arc | `90.0` | `103.9` | FDA SSED P140009/S039 (2020) p. 20: a segment has 1.79 mm2, a ring of the same length 6.20 mm2, so a segment covers 1.79 / 6.20 of the circumference, 103.9 deg. The 90 deg of 3.2.1's mesh has no Abbott source. |
| 2026-11-30 | abbott_directed_15 | segment_arc | `90.0` | `103.9` | As for the 6172 (row above). |
| 2026-11-30 | medtronic_b33005 | marker | `[{'z': [12.1, 14.4], 'facing': 3, 'arc': [90.0, 0.0], 'edge': 45.0}, {'z': [14.6, 16.9], 'facing': 2, 'arc': [0.0, 89.1], 'edge': -45.0}]` | `[{'z': [12.1, 14.4], 'facing': 3, 'arc': [90.0, 0.0], 'edge': 45.0, 'taper': 'plane'}, {'z': [14.6, 16.9], 'facing': 2, 'arc': [0.0, 89.1], 'edge': -45.0, 'taper': 'plane'}]` | Each wedge's free edge is a plane cut through the lead (taper = "plane"), as 3.2.1's mesh draws it: no Medtronic source tells it from a linear taper, and users know 3.2.1's shape. |
| 2026-11-30 | medtronic_b33005 | marker_source | `"Shape per Medtronic's implant manual M982097A013 Rev A (Figs. 1, 2, 3 and 7; p. 7: the proximal marker aligns with 1a, the distal with 1b) and its orientation tip card UC202118585EC: two tapered markers, each full width at the end away from the other; dimensions measured from the Lead-DBS 3.2.1 mesh, 0.1 mm higher with the corrected tip, its curved free edge drawn straight"` | `"Shape per Medtronic's implant manual M982097A013 Rev A (Figs. 1, 2, 3 and 7; p. 7: the proximal marker aligns with 1a, the distal with 1b) and its orientation tip card UC202118585EC: two tapered markers, each full width at the end away from the other; dimensions measured from the Lead-DBS 3.2.1 mesh, 0.1 mm higher with the corrected tip, the free edge a plane cut as that mesh draws it"` | Says the free edge is a plane cut (row above). |
| 2026-11-30 | medtronic_b33015 | marker | `[{'z': [15.1, 17.4], 'facing': 3, 'arc': [90.0, 0.0], 'edge': 45.0}, {'z': [17.6, 19.9], 'facing': 2, 'arc': [0.0, 89.1], 'edge': -45.0}]` | `[{'z': [15.1, 17.4], 'facing': 3, 'arc': [90.0, 0.0], 'edge': 45.0, 'taper': 'plane'}, {'z': [17.6, 19.9], 'facing': 2, 'arc': [0.0, 89.1], 'edge': -45.0, 'taper': 'plane'}]` | As for the B33005 (row above). |
| 2026-11-30 | medtronic_b33015 | marker_source | `"Shape per Medtronic's implant manual M982097A013 Rev A (Figs. 1, 2, 3 and 7; p. 7: the proximal marker aligns with 1a, the distal with 1b) and its orientation tip card UC202118585EC: two tapered markers, each full width at the end away from the other; dimensions measured from the Lead-DBS 3.2.1 mesh, 0.1 mm higher with the corrected tip, its curved free edge drawn straight"` | `"Shape per Medtronic's implant manual M982097A013 Rev A (Figs. 1, 2, 3 and 7; p. 7: the proximal marker aligns with 1a, the distal with 1b) and its orientation tip card UC202118585EC: two tapered markers, each full width at the end away from the other; dimensions measured from the Lead-DBS 3.2.1 mesh, 0.1 mm higher with the corrected tip, the free edge a plane cut as that mesh draws it"` | Says the free edge is a plane cut (row above). |
| 2026-12-11 | boston_vercise_cartesia_hx | marker_source | `"End rings and a band whose solid part faces contact 2 (1A) per Boston's implant manual 92328632-09 Rev B (Table 24 drawing; Fig. 11; p. 11); the 6.0 mm length from 18.5 to 24.5 mm and the 0.5 mm rings measured on that to-scale drawing, whose printed Distal Length (24.5 mm) ends at the band; the 120 deg solid arc (240 deg window) measured from the Lead-DBS 3.2.1 mesh"` | `"End rings and a band whose solid part faces contact 2 (1A) per Boston's implant manual 92328632-09 Rev B (Table 24 drawing; Fig. 11; p. 11); the 6.0 mm length from 18.5 to 24.5 mm and the 0.5 mm rings measured on that to-scale drawing, whose printed Distal Length (24.5 mm) ends at the band, the same in Boston's Cartesia X & HX brochure NM-1955701-AA; the 120 deg solid arc (240 deg window) measured from the Lead-DBS 3.2.1 mesh"` | Names the brochure for the HX as for the X; DECISIONS.md, D1 takes the band from it for both. |
