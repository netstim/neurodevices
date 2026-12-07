# @netstim/neurodevices

Specifications of DBS and sEEG leads, cortical strips and grids (ECoG) and TMS coils from [neurodevices](https://github.com/netstim/neurodevices) 0.1.1: each family's index (JSON) and the mesh files it names, built at 72 facets around a circle.

> Research and education only, not for clinical use. The manufacturer's documentation is authoritative.

```sh
npm install github:netstim/neurodevices#npm-v0.1.1
```

The Python package of the same version is `pip install neurodevices`; both come from the same device files and carry the same data digests.

| Family | Index | Meshes | Data digest |
| --- | --- | --- | --- |
| leads (102) | `leads/leads.json` | `leads/meshes/` (neurodevices.leadmesh) | `a6e47d9697555f3ce0c5f8465aa7c7c8ef4ede23ee0d74bd5249a4efb46abc72` |
| grids (31) | `grids/arrays.json` | `grids/meshes/` (neurodevices.arraymesh) | `2c51ed39334eabd448f8ba8a3ecf354f3ce4f440d0857be0816a94fb254ab52a` |
| coils (37) | `coils/coils.json` | `coils/export/obj/` (obj) | `c40a6d04765058b790e24a17689c00e3f1af469994bc788ca8567a389b6948dc` |

```js
import manifest from "@netstim/neurodevices/manifest.json" with { type: "json" };
import leads from "@netstim/neurodevices/leads/leads.json" with { type: "json" };
// leads.leads[i].mesh.file is relative to leads.json: leads/meshes/<id>.ndlm
```

`manifest.json` lists every file with its sha256 and each family's format versions, data digest and content hash; `index.d.ts` has the documents' types. The formats are described in [docs/formats.md](https://github.com/netstim/neurodevices/blob/main/docs/formats.md). Code: BSD-3-Clause (`LICENSE`); device data: CC BY 4.0 (`LICENSE-DATA`).
