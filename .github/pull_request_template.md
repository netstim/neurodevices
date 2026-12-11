## What changes

<!-- One device or one correction per pull request. -->

## Sources

<!-- For each changed or new value: the document (title, number, revision or date) and the
page, table or figure; or the FDA number, GUDID device identifier or DOI. Write "none" for a
change that touches no device data. -->

## Checklist

- [ ] Every new or changed value has a primary source above. A value no source states is marked as the device's `SCHEMA.md` says (a lead's `note`, an array's or coil's drawn convention) and has an entry in `docs/OPEN-QUESTIONS.md`.
- [ ] A changed value has its row in `docs/data-changes.md` (for a lead also in `tests/test_golden_leaddbs4.py`).
- [ ] `pytest -n auto`, `ruff check .`, `ruff format --check .` and `mypy` pass.
- [ ] After a data change: `python tools/build_hashes.py record`.
