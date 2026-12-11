# Development

```bash
pip install -e ".[dev]"
pytest -n auto                 # slow tests are left out
pytest -m slow -n auto         # meshes every lead with Gmsh (minutes)
ruff check . && ruff format --check . && mypy
```

The tests validate every device file, check names and ids for clashes, compare the generated
leads with measurements of Lead-DBS 3.2.1's meshes, run the Python examples of the README and
`docs/`, and check that the build writes the recorded bytes: `tests/test_determinism.py`
compares a build with the hashes recorded on Linux (`tools/build_hashes.py`; record them again
with `python tools/build_hashes.py record` after a change meant to change the output). The same
record pins a few cortical arrays meshed with `max_edge_mm=2.0`, as placement bends them, which
the build does not write.

## Skips, the release check and CI

A test skips when something optional is missing, and its skip reason names the resource
(`tests/_resources.py`): `blender`, `leaddbs3-meshes` (Lead-DBS 3.2.1's lead meshes), `node`
(Node.js and npm, for the npm package's tests), `model-viewer` (the site's vendored viewer in
`tools/site/vendor/`, not in the sdist) and the extras `cad`, `fem`, `readers`, `render`.
With `NEURODEVICES_REQUIRE_ALL=1` every skip fails (`tests/conftest.py`), unless
`NEURODEVICES_ALLOW_MISSING` names its resource; the run ends with a count of the allowed skips
by name.

Before a release the whole suite runs with everything present and nothing allowed:

```bash
NEURODEVICES_REQUIRE_ALL=1 NEURODEVICES_LEADDBS3_MESHES=<3.2.1>/templates/electrode_models \
    pytest -m "slow or not slow" -n 16
```

CI (`.github/workflows/ci.yml`) runs with `NEURODEVICES_REQUIRE_ALL=1` too. The Linux jobs for
each supported Python and the macOS and Windows jobs install the core and the light extras and
allow `blender,leaddbs3-meshes,cad,fem,readers`; one Linux job installs every extra and allows
only `blender,leaddbs3-meshes`. Blender and the 3.2.1 meshes are only in the release check.
The macOS and Windows jobs check that they build the same files as Linux.

## The comparison with Lead-DBS 3.2.1

`tests/test_parity_leaddbs3_meshes.py` compares the generated leads with Lead-DBS 3.2.1's lead
meshes, measured once into `tests/fixtures/leaddbs3_mesh_shapes.json`. With
`NEURODEVICES_LEADDBS3_MESHES` set to a 3.2.1 checkout's `templates/electrode_models`, one more
test measures the meshes again and checks the fixture.

`tests/fixtures/leaddbs4_registry_golden.json` is Lead-DBS's electrode registry the lead files
were imported from, never edited. `tests/test_golden_leaddbs4.py` keeps every value of it pinned,
except the changes listed in [`data-changes.md`](data-changes.md).

## Tools

| Script | What it does |
| --- | --- |
| `tools/gen_placement_cases.py`, `tools/gen_array_placement_cases.py` | write the packaged placement fixtures of the leads and the cortical arrays |
| `tools/measure_leaddbs3_meshes.py` | writes `tests/fixtures/leaddbs3_mesh_shapes.json` (needs the 3.2.1 meshes) |
| `tools/v3meshes/` | reads Lead-DBS 3.2.1's lead meshes and measures their pieces, for the comparison and the script above (extra `v3meshes`) |
| `tools/format_readers.py` | readers of the build's mesh files, written from `formats.md`, for the tests and `build_hashes.py compare` |
| `tools/build_hashes.py` | records and checks the build's file hashes and the bent array meshes' |
| `tools/smoke_test.py` | checks an installed wheel from outside the checkout |
| `tools/render/render.py` | photo pictures with Blender ([`rendering.md`](rendering.md)) |
| `tools/site/build_site.py`, `tools/site/build_release.py` | the catalogue site and the release archives |
| `tools/npm/build_npm.py` | the npm package |

`tools/site/build_site.py` writes the catalogue, a static site, from a build and the pictures:
`python tools/site/build_site.py --build BUILD --renders PICTURES OUT`. It refuses a build that
differs from its `manifest.json` and shows a device's pictures only when its `render.json` names
the build's data digest. Releasing: [`releasing.md`](releasing.md).
