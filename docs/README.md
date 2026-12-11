# Documentation

Using the collection:

- [Python](python.md): the leads, cortical arrays and TMS coils from Python; the data digest.
- [JavaScript](javascript.md): the npm package `@netstim/neurodevices`.
- [Formats](formats.md): every file the build writes, and the npm package's layout.
- The field reference of each family's device files:
  [leads](../src/neurodevices/devices/leads/SCHEMA.md),
  [cortical arrays](../src/neurodevices/devices/grids/SCHEMA.md),
  [TMS coils](../src/neurodevices/devices/coils/SCHEMA.md).

The data:

- [Decisions](DECISIONS.md): the collection's conventions where sources disagree or leave a
  value out (D1 to D21, cited by the device files).
- [Open questions](OPEN-QUESTIONS.md): values where the sources disagree or are missing.
- [Data changes](data-changes.md): every lead value changed since the import.

Working on the collection:

- [Contributing](../CONTRIBUTING.md): how to report a value or add a device, which sources count.
- [Development](development.md): tests, CI and the tools.
- [Rendering](rendering.md): the Blender pictures.
- [Releasing](releasing.md): the release steps.
