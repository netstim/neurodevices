# JavaScript

Each release also comes as the npm package `@netstim/neurodevices`: the same version and data
digests, built from the same device files, as JSON indexes and viewer meshes (72 facets around a
circle), with TypeScript types:

```bash
npm install @netstim/neurodevices
```

The package is data only, with no JavaScript entry point: import the JSON files and fetch the
mesh files they name, at the same paths relative to the index.

```js
import leads from "@netstim/neurodevices/leads/leads.json" with { type: "json" };
// each lead's mesh: "@netstim/neurodevices/leads/" + lead.mesh.file
```

JSON import attributes need Node.js 18.20 or 20.10 and newer, or a bundler. TypeScript types a
JSON import by inference (`format: string`, not the format's name), so cast it to the package's
type:

```ts
import type { LeadLibrary } from "@netstim/neurodevices";
const library = leads as LeadLibrary;
```

The cortical arrays (`grids/arrays.json`, `ArrayLibrary`) and the TMS coils
(`coils/coils.json`, `CoilLibrary`) work the same way. The package's layout, its `manifest.json`
and the mesh formats are in [`formats.md`](formats.md#the-npm-package-netstimneurodevices).
