# Contributing

Corrections and new devices are welcome. Every number in this repository has to be traceable to
a document someone else can look up, so most of this page is about sources.

## Reporting a wrong or missing value

Open an issue with the form "Wrong or missing value". It asks for the device's id (shown under
its name in the catalogue, and the file name `src/neurodevices/devices/<family>/<id>.toml`), the
value as the repository has it, the value you think is right, and a primary source for it: the
document, its revision or date, and the page, table or figure. A report without a source is
still useful as a pointer, but the value changes only once a source is found.

## Which sources count

A **primary source** is a document from the manufacturer or a regulator that states the value:

- the manufacturer's implant manual, instructions for use, clinician's manual, product drawing
  or catalogue (with document number and revision);
- an FDA record: a 510(k) summary, a PMA summary of safety and effectiveness (SSED), a GUDID
  entry;
- a peer-reviewed paper that measured the device, when no manufacturer document states the value.

Do not commit the documents themselves: most are copyrighted. Cite them precisely enough that
someone else can find the same page. A value read off a manufacturer's to-scale drawing is a
measurement of a primary source; say which drawing and which figure.

A **secondary source** is anything that did not come from the device's maker or a regulator:
another tool's model (Lead-DBS 3.2.1's meshes, OSS-DBS's defaults), a measurement on such a
mesh, a personal communication.

**Values are never estimated.** If no source states a value, it is not filled in from a guess,
a similar model or a photo. Where a drawing cannot do without it, it is drawn by a recorded
convention and marked as drawn (below); otherwise the value stays out. A value in doubt gets a
section in [`docs/OPEN-QUESTIONS.md`](docs/OPEN-QUESTIONS.md), with a `Leads:`, `Arrays:` or
`Coils:` line naming the device ids.

## How each family records its sources

- **Leads** ([`SCHEMA.md`](src/neurodevices/devices/leads/SCHEMA.md#sources)): each file has a
  `source` list (`gudid:`, `510k:`, `pma:`, `doi:`, a Web Archive capture, or a plain citation
  with its document id). Many files began as Lead-DBS's electrode definitions, so some values
  are still secondary: the lead's `note` says which, and `marker_source` says where the
  marker's shape comes from. The catalogue reads these words to show each lead's evidence level.
- **Cortical arrays** ([`SCHEMA.md`](src/neurodevices/devices/grids/SCHEMA.md#sources)):
  `sources` names the source of each stated value or table. A value the manufacturer does not
  state but the drawing needs (a corner radius, a disc's thickness) is written as
  `{ drawn = ..., convention = "..." }`, the convention citing its decision in
  [`docs/DECISIONS.md`](docs/DECISIONS.md).
- **TMS coils** ([`SCHEMA.md`](src/neurodevices/devices/coils/SCHEMA.md#values)): one statement
  per value, with the document's source class (manufacturer, regulatory, measured, compiled),
  the place in it and the words it was read from; conflicting values stay side by side. The
  documents are listed once in `src/neurodevices/devices/coils/_documents.toml`. Values the
  schematic drawing needs and no document states are drawn by the conventions of
  `docs/DECISIONS.md`.

## Adding a device

Follow "Adding a model" in the family's `SCHEMA.md`
([leads](src/neurodevices/devices/leads/SCHEMA.md#adding-a-model),
[cortical arrays](src/neurodevices/devices/grids/SCHEMA.md#adding-a-model),
[TMS coils](src/neurodevices/devices/coils/SCHEMA.md#adding-a-model)): one `<id>.toml` per
model. A lead also goes into the consumer tables (`src/neurodevices/consumers/leads/`) where it
differs from their defaults. If you cannot make the file yourself, open an issue with the form
"New device" and the documents.

## Changing an existing value

A value changes only with a primary source. A changed lead value gets a row in
[`docs/data-changes.md`](docs/data-changes.md) (date, lead, field, old and new value, the reason
with its source) and the same change in the lists of `tests/test_golden_leaddbs4.py`, which
keeps every other value pinned. A new convention gets its number in `docs/DECISIONS.md`. A data
change changes `neurodevices.data_digest()`; record the new build hashes with
`python tools/build_hashes.py record`.

## Running the checks

```bash
pip install -e ".[dev]"
pytest -n auto
ruff check . && ruff format --check . && mypy
```

Tests skip when an optional part is missing (an extra, Blender, Lead-DBS 3.2.1's meshes,
Node.js); [`docs/development.md`](docs/development.md) says which and how the release check
runs them all.

## Pull requests

One device or one correction per pull request, with the source in the description. Keep code
comments and documentation plain: what something does and why. Contributions are licensed as
the repository is: code and device data under the BSD 3-Clause licence (`LICENSE`).

Everyone taking part follows the [Code of Conduct](.github/CODE_OF_CONDUCT.md).
