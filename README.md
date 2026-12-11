<h1 align="center">NeuroDevices</h1>

<p align="center">
  <strong>Open, sourced specifications of neurotechnology devices</strong><br>
  DBS · sEEG · ECoG · TMS · and more, in every format you need
</p>

<div align="center">

[![CI](https://github.com/netstim/neurodevices/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/netstim/neurodevices/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
[![Licence: BSD 3-Clause](https://img.shields.io/badge/licence-BSD%203--Clause-blue)](LICENSE)

[Install](#install) · [Quick start](#quick-start) · [Documentation](docs/README.md) · [Contributing](CONTRIBUTING.md) · [Cite](#citing-and-licence)

</div>

NeuroDevices keeps one file per device model, every value with its source, and turns each
device into whatever format your tools need, from Python or npm.

> [!CAUTION]
> **Not for clinical use.** For research and education only. The values are transcribed from
> public sources, may contain errors and come without any warranty of correctness. The
> manufacturer's documentation is authoritative. See the [disclaimer](#disclaimer).

<p align="center">
  <img src="docs/img/medtronic_b33005-hero.webp" width="200" alt="Medtronic SenSight B33005, a directional DBS lead">
  <img src="docs/img/dixi_d08_18am-hero.webp" width="200" alt="DIXI D08-18AM, a stereo-EEG lead">
  <img src="docs/img/adtech_fg20c_sp10x-conformed.webp" width="200" alt="Ad-Tech FG20C grid bent through measured contact positions">
  <img src="docs/img/magventure_c_b60-hero.webp" width="200" alt="Schematic of the MagVenture C-B60 figure-of-eight coil">
  <br>
  <sub>Medtronic SenSight B33005 · DIXI D08-18AM · Ad-Tech FG20C, fitted to a curved surface · MagVenture C-B60 (schematic).
  Rendered from the device files.</sub>
</p>

## Install

```bash
pip install neurodevices
npm install @netstim/neurodevices
```

Python 3.11 or newer; the extras for STEP solids and Gmsh meshes are in [Python](docs/python.md).

## Quick start

```python
from neurodevices.leads import find_lead
from neurodevices.leads.export import stl_bytes
from neurodevices.leads.mesh import lead_mesh

lead = find_lead("St. Jude Directed 6172 (short)")  # old vendor names work too
print(f"{lead.name}: {lead.num_contacts} contacts, {lead.lead_diameter} mm")
print(lead.template.coords_mm[1])  # contact 2's centre in the lead's frame, mm
with open(f"{lead.id}.stl", "wb") as f:
    f.write(stl_bytes(lead.id, lead_mesh(lead)))
```

```text
Abbott Directed 6172 (short): 8 contacts, 1.27 mm
(0.0, 0.635, 3.75)
```

More in the docs: [Python](docs/python.md) · [JavaScript](docs/javascript.md) ·
[Formats](docs/formats.md) · [Contributing](CONTRIBUTING.md) · [All documents](docs/README.md).

## Disclaimer

NeuroDevices is **not a medical device** and must not be used for diagnosis, treatment, surgical
planning or programming of any patient. The values are transcribed by hand from datasheets,
manuals, papers and measurements and may be incomplete, out of date or wrong; every device file
names its sources, so check a value there before relying on it. Everything is provided "as is",
without warranty of any kind; to the extent permitted by law, the authors and the Network
Stimulation Laboratory accept no liability for its use. Product names are trademarks of their
owners; NeuroDevices is not affiliated with or endorsed by any manufacturer.

## Citing and licence

If you use NeuroDevices, cite the version you used ([`CITATION.cff`](CITATION.cff)) and state
its data digest, `neurodevices.data_digest()`.

© 2026 Network Stimulation Laboratory (netstim). The code, the device data and everything built
from them are under the BSD 3-Clause licence ([`LICENSE`](LICENSE)): free to use, including
commercially, as long as the copyright notice is kept. No warranty.
