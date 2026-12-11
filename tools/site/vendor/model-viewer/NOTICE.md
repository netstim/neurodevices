# model-viewer, vendored

`model-viewer-umd.min.js` is `dist/model-viewer-umd.min.js` of `@google/model-viewer` 4.4.0
(npm, published 2026-10-09), unchanged. The site generator copies it into the site; no page loads
it from a CDN.

- Obtained with `npm pack @google/model-viewer@4.4.0`; tarball sha256
  `8b621bd58da86cfa9908aaedf5a263d49770d08fc9e04ca661e3019616565f02`.
- `model-viewer-umd.min.js` sha256
  `d785423b1d046ea84a9f59ef6cf15f3077603e1bf938b01ced9b0240691884a2` (checked by
  `tests/test_site.py`).
- The UMD build is a classic script (not an ES module), so it also loads from `file://`.

## Licences

model-viewer: Apache License 2.0, Copyright Google LLC (`LICENSE`, the package's own file).

The file bundles, as model-viewer 4.4.0 builds it (`package.json` ranges in brackets), each with
its licence header kept in the file:

| Component | Licence | Copyright |
| --- | --- | --- |
| three.js (`^0.183.0`, revision 183) | MIT | 2010-2026 Three.js Authors |
| lit (`^3.2.1`) | BSD-3-Clause | 2017, 2019 Google LLC |
| @monogrid/gainmap-js (`^3.1.0`) | MIT | MONOGRID |
| fflate (through three.js) | MIT | Arjun Barrett |

MIT licence text (three.js, gainmap-js, fflate), with each copyright line above:

> Permission is hereby granted, free of charge, to any person obtaining a copy of this software
> and associated documentation files (the "Software"), to deal in the Software without
> restriction, including without limitation the rights to use, copy, modify, merge, publish,
> distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the
> Software is furnished to do so, subject to the following conditions: The above copyright notice
> and this permission notice shall be included in all copies or substantial portions of the
> Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED,
> INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR
> PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR
> ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE,
> ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

BSD-3-Clause licence text (lit), Copyright (c) 2017 Google LLC:

> Redistribution and use in source and binary forms, with or without modification, are permitted
> provided that the following conditions are met: 1. Redistributions of source code must retain
> the above copyright notice, this list of conditions and the following disclaimer.
> 2. Redistributions in binary form must reproduce the above copyright notice, this list of
> conditions and the following disclaimer in the documentation and/or other materials provided
> with the distribution. 3. Neither the name of the copyright holder nor the names of its
> contributors may be used to endorse or promote products derived from this software without
> specific prior written permission. THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND
> CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
> IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN
> NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT,
> INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
> PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
> INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
> LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF
> THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

## Remote addresses in the file

The bundle names default locations for decoders it fetches only for compressed glTF (Draco,
KTX2/Basis, meshopt; `www.gstatic.com`, `cdn.jsdelivr.net`). The leads' GLB files use none of
these extensions, and the site's script points the Draco and KTX2 locations at a local path
before the first model loads; the meshopt decoder loads only for a model that uses it. Checked in
Chromium: opening the 3D view requests nothing outside the site.
