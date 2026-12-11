"""The coil frame (``devices/coils/SCHEMA.md``, "Frame") and the conversions to other tools'
coil frames, as their sources state them. Standard library only."""

from __future__ import annotations

from typing import Any

__all__ = ["FRAME", "FRAME_AXES", "FRAME_ORIGIN"]

_SIMNIBS = "https://github.com/simnibs/simnibs"
_COMMIT = "fde509f6f8de38a4b03947944cf7ee93b8bebabe"

FRAME_AXES = (
    "SimNIBS's coil axes: z into the head (out of the head-side surface), y away from the "
    "handle, x = y × z."
)
FRAME_ORIGIN = (
    "the centre of the casing's head-side surface. A convention of this collection "
    "(DECISIONS.md, D16): no document defines it; SimNIBS's coil models of Drakaki et al. 2022 "
    "put their flat casings from z = -thickness to z = 0 about it (observed)."
)

#: The frame, as ``coils/coils.json`` gives it.
FRAME: dict[str, Any] = {
    "axes": FRAME_AXES,
    "axes_source": f"{_SIMNIBS}/blob/{_COMMIT}/docs/data/coil_axesorientation.pdf: SimNIBS, "
    "the view onto the 'active' side of the coil, y pointing away from the handle; "
    "docs/documentation/sim_struct/position.rst: 'The coil y-axis is a prolongation of the handle'",
    "origin": FRAME_ORIGIN,
    "origin_status": "convention",
    "conversions": [
        {
            "to": "Localite",
            "matrix": [[0, 0, 1, 0], [0, -1, 0, 0], [1, 0, 0, 0], [0, 0, 0, 1]],
            "quote": "simnibs_mat = localite_mat @ localite._simnibs2localite()",
            "source": f"{_SIMNIBS}/blob/{_COMMIT}/simnibs/utils/nnav.py, "
            "localite._simnibs2localite",
        },
        {
            "to": "Brainsight",
            "matrix": [[-1, 0, 0, 0], [0, 1, 0, 0], [0, 0, -1, 0], [0, 0, 0, 1]],
            "quote": "return pos_names, matsimnibs @ self._simnibs2brainsight()",
            "source": f"{_SIMNIBS}/blob/{_COMMIT}/simnibs/utils/nnav.py, "
            "brainsight._simnibs2brainsight",
            "note": "SimNIBS's import multiplies from the right (as quoted); its export "
            "multiplies from the left: 'matsimnibs = np.matmul(self._simnibs2brainsight(), "
            "matsimnibs)'. Which order is right is not resolved here (OPEN-QUESTIONS.md).",
        },
    ],
}
