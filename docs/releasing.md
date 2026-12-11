# Releasing

A release publishes the Python package (sdist and wheel, `pip install neurodevices`) and the npm
package `@netstim/neurodevices` (the JSON indexes and viewer meshes, for JavaScript tools such
as BrainDeer), both of the same version and built from the same device files, so they carry the
same data digests. Pushing the tag `vX.Y.Z` starts `.github/workflows/release.yml`, which builds
both packages and publishes them by trusted publishing; everything else here is done by hand.
The steps, in order, as a checklist. `X.Y.Z` is the version; the examples use the repository
`https://github.com/netstim/neurodevices`.

## 0. Once, before the first release

- [ ] Labels the issue forms set exist (Issues, Labels): `data`, `new device`. A form whose
      label is missing still works; the issue just has no label.
- [ ] Pages is served by GitHub Actions (Settings, Pages, Build and deployment, Source: GitHub
      Actions).
- [ ] Two environments (Settings, Environments): `pypi` and `npm`, each allowed only for tags
      `v*`. The registries trust the workflow only in these environments.
- [ ] PyPI (an account with two-factor authentication): under Publishing, a pending trusted
      publisher for the project `neurodevices`: owner `netstim`, repository `neurodevices`,
      workflow `release.yml`, environment `pypi`. The first release creates the project.
- [ ] npm (the account `netstim`, which owns the scope `@netstim`, with two-factor
      authentication by a security key or passkey): the first version is published by hand,
      because the registry trusts a workflow only for a package that exists. Download the
      release run's `npm-dist` artifact (or build the package as the workflow does) and run
      `npm publish netstim-neurodevices-X.Y.Z.tgz --access public`, confirming in the browser
      through the link npm prints; the workflow then skips that version. After that, under the
      package's Settings, a trusted publisher: GitHub Actions, organization or user `netstim`,
      repository `neurodevices`, workflow `release.yml`, environment `npm`; and "Require
      two-factor authentication and disallow tokens".
- [ ] Zenodo: log in with GitHub, and switch the repository on under Zenodo's GitHub settings
      **before** publishing the GitHub release; Zenodo archives each release published after
      that, and reads `CITATION.cff` for the record's metadata.

## 1. The release commit (on `main`)

- [ ] `src/neurodevices/__init__.py`: `__version__ = "X.Y.Z"`; `CITATION.cff`: `version: X.Y.Z`
      and `date-released: YYYY-MM-DD` (`tests/test_package.py` checks the versions agree).
- [ ] If the data changed: `docs/data-changes.md` names the version over its rows, and
      `python tools/build_hashes.py record` was run and committed.
- [ ] CI is green on that commit, all jobs: Linux 3.11 to 3.14, every extra, macOS, Windows,
      sdist and wheel.

## 2. The release gate (a machine with Blender, a GPU, Node.js and Lead-DBS 3.2.1)

From a clean checkout of the release commit, in a fresh environment:

```bash
pip install -e ".[dev]"
export NEURODEVICES_LEADDBS3_MESHES=/path/to/leaddbs-3.2.1/templates/electrode_models
export PATH=/path/to/blender-5.2:/path/to/node/bin:$PATH   # node and npm: tests/test_npm.py
NEURODEVICES_REQUIRE_ALL=1 pytest -p no:cacheprovider -m "slow or not slow" -n 16
ruff check . && ruff format --check . && mypy
python tools/build_hashes.py check
```

- [ ] Every test passes; `NEURODEVICES_ALLOW_MISSING` is not set, so no skip is allowed.

## 3. Build, renders, site, archives

```bash
python -m neurodevices.build out/build --formats all                     # extras cad and fem
python tools/render/render.py out/renders --jobs 3                       # docs/rendering.md
python tools/site/build_site.py --build out/build --renders out/renders out/site \
    --downloads none --require step,svg,tables,coils:glb                  # --doi once assigned
python tools/site/build_release.py out/build out/renders out/release --site out/site
(cd out/release && sha256sum -c SHA256SUMS)
```

- [ ] `build_site.py` accepted the build (it refuses one that differs from its manifest, per
      device family) and the renders name the build's data digests: the leads' in
      `out/renders/<id>/render.json`, the cortical arrays' (`data_digest("grids")`) in
      `out/renders/grids/<id>/render.json`, the TMS coils' (`data_digest("coils")`) in
      `out/renders/coils/<id>/render.json`. Pictures of other data are left out, with a note on
      the page; so are a coil's pictures without a `schematic` caption in its `render.json`, and
      any picture of a coil the build does not draw.
- [ ] `--require` names formats every device must have: a plain name (`step`) applies to the
      families that have the format (coils have no STEP), `family:format` (`coils:glb`) to one
      family; a coil without a drawing (`no_geometry` in the manifest) has no mesh file and does
      not count as missing.
- [ ] `build_release.py` accepted the build: it refuses one that differs from its manifest, is
      of another version or data, or lacks a default format that needs no extra for any device.
- [ ] `--downloads none` keeps the site under the 1 GB Pages limit (see
      [Downloads on the site](#downloads-on-the-site)); the Pages workflow checks it again.
- [ ] Every archive is under GitHub's 2 GiB per-asset limit. The largest is the studio-light
      pictures archive (`neurodevices-X.Y.Z-pictures-studio-light.zip`), a few hundred MB.
- [ ] Open `out/site` over HTTP (`python -m http.server -d out/site`) and look at the index, a
      directional lead, the About page.

## 4. Tag and publish

```bash
git tag -a vX.Y.Z -m "NeuroDevices X.Y.Z" && git push origin vX.Y.Z
```

- [ ] The release workflow passed: the tag names `__version__`, `twine check` and the smoke test
      of the wheel passed, `build_npm.py` accepted the build (it refuses one whose manifest does
      not hold, of another version or data, or whose lead and array meshes are not at 72 facets;
      `docs/formats.md`, "The npm package"), and both packages are published. A version cannot
      be published twice on either registry, even after deleting it: a broken release gets a new
      version.
- [ ] In a fresh environment, outside the checkout: `pip install neurodevices==X.Y.Z` and
      `python tools/smoke_test.py --repo /path/to/checkout`; the PyPI page shows the README with
      its pictures and links.
- [ ] From a scratch folder:

```bash
mkdir /tmp/nd-npm && cd /tmp/nd-npm && npm init -y >/dev/null
npm install @netstim/neurodevices@X.Y.Z
node -e 'import("@netstim/neurodevices/manifest.json", {with: {type: "json"}})
  .then(m => console.log(m.default.version, m.default.families.leads.data_digest))'
```

- [ ] The version and the leads' data digest are those of the release (`neurodevices.data_digest()`),
      and the npm page shows the package's provenance (built by this workflow from the tag).

## 5. GitHub release

```bash
gh run download RUN-ID --name dist --dir dist        # the release run's packages, as published
gh release create vX.Y.Z --title "NeuroDevices X.Y.Z" --notes-file NOTES.md \
    dist/* out/release/*.zip out/release/SHA256SUMS
```

- [ ] The notes say what changed (data: the rows of `docs/data-changes.md` since the last
      release), the data digests, and that the archives' checksums are in `SHA256SUMS`.
- [ ] Zenodo picked the release up (its GitHub page lists it) and assigned a DOI.

## 6. Pages

```bash
gh workflow run pages.yml -f tag=vX.Y.Z
```

The workflow (`.github/workflows/pages.yml`, started by hand only, skipped while the repository
is private) downloads `neurodevices-X.Y.Z-site.zip` and `SHA256SUMS` from the release, checks
the checksum and the 1 GB limit, and publishes the site as it is. It builds nothing: the renders
need Blender and a GPU, which CI does not have.

- [ ] The site is at `https://netstim.github.io/neurodevices/`; a lead page's 3D view and
      drawing work.

## 7. After the DOI is assigned

- [ ] `CITATION.cff`: add `doi: 10.5281/zenodo.NNN` (the concept DOI, which stays the same for
      every version, or the version's DOI; say which in the README).
- [ ] `README.md`, "Citing and licence": add the DOI (badge or link) after `CITATION.cff`.
- [ ] Rebuild the site with `--doi 10.5281/zenodo.NNN`, archive it again
      (`build_release.py ... --site`, into a new folder), replace the release's
      `-site.zip` and `SHA256SUMS` (`gh release upload vX.Y.Z ... --clobber`) and run the Pages
      workflow again.
- [ ] Zenodo archives the repository's source only, not the release's assets. To have the
      built files and pictures under the DOI too, add the archives to the Zenodo record by hand
      before publishing it, or as a new version of it.

## Archives per device family

`build_release.py` writes one set of archives per device family, so a reader who needs only
the leads, the cortical arrays or the TMS coils downloads only those. The leads' archives keep their
names (`neurodevices-X.Y.Z-step.zip` with `step/<id>.step`, `-index.zip` with `leads.json`,
`placement_cases.json` and `manifest.json`, `-pictures-<look>.zip`); the arrays' are named with
`grids-` and hold their files under `grids/` (`-grids-step.zip` with `grids/step/<id>.step`,
`-grids-index.zip` with `grids/arrays.json`, `-grids-tables.zip`, `-grids-pictures-<look>.zip`).
The coils' are named with `coils-` and hold their files under `coils/` (`-coils-glb.zip`,
`-coils-svg.zip`, `-coils-index.zip` with `coils/coils.json`, `-coils-tables.zip`,
`-coils-pictures-<look>.zip`); no archive holds a coil field model, the coil pages only link to
them. `manifest.json`, which covers every family, stays in `-index.zip`. Unpacked in one place,
all archives give the layout the site's `link` mode points to: `<format>/<file>` for a lead,
`grids/<format>/<file>` for an array, `coils/<format>/<file>` for a coil.

## Downloads on the site

`build_site.py --downloads` says where the site offers the build's files:

- `none` (the Pages site): the site holds only what its pages show (the 3D models, the
  drawings, the indexes and tables); the other formats are in the release's archives. With
  every family and both looks of pictures this is far under the 1 GB limit of a Pages site.
- `copy`: every file inside the site, under `data/`. With every family this is about 1.1 GB,
  over the Pages limit; for a local copy or another host.
- `link` with `--download-base URL`: each file linked to `URL/<format>/<file>`, the archives
  unpacked, and each archive to `URL/neurodevices-X.Y.Z-<format>.zip`. A GitHub release serves
  its assets flat (`.../releases/download/vX.Y.Z/<asset>`), so with a release as the base the
  archive links work and the per-file links do not; it needs a host that serves the unpacked
  archives.
