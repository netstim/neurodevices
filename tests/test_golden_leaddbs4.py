"""neurodevices returns exactly what Lead-DBS 4.0's electrode registry returned.

``fixtures/leaddbs4_registry_golden.json`` is that registry's runtime view, from before its data
came here (the script that dumped it is in this repo's history). Each value is rebuilt here from a
device file and the consumer tables and compared without tolerance: same type, and a float with
the same bits.

The fixture is never edited. A value changed on purpose since the import is listed in
:data:`CHANGES`, with its old and new value; the expectation is the fixture with those applied,
and every other value stays as it was. ``docs/data-changes.md`` shows the
same list.

The shape keys of the directional leads (``segment_arc``, ``marker``, ``marker_source``), added
after the import, are pinned the same way by ``fixtures/shape_keys_golden.json`` and
:data:`SHAPE_CHANGES`, in their own section of ``docs/data-changes.md``.
"""

from __future__ import annotations

import json
import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from neurodevices.leads import (
    Lead,
    TemplateGeometry,
    find_lead,
    get_lead,
    leads,
    leads_dir,
    name_index,
    normalize_name,
)
from neurodevices.leads.consumers import leaddbs3, leaddbs4, ossdbs_names

FIXTURES = Path(__file__).parent / "fixtures"
GOLDEN_FILE = FIXTURES / "leaddbs4_registry_golden.json"
SHAPES_FILE = FIXTURES / "shape_keys_golden.json"
GOLDEN: dict[str, Any] = json.loads(GOLDEN_FILE.read_text("utf-8"))
SHAPES: dict[str, Any] = json.loads(SHAPES_FILE.read_text("utf-8"))["leads"]
_ENTRIES: list[dict[str, Any]] = GOLDEN["entries"]
CHANGES_MD = Path(__file__).parents[1] / "docs" / "data-changes.md"
#: ``docs/data-changes.md``'s sections, by heading: :data:`CHANGES`' and :data:`SHAPE_CHANGES`'.
REGISTRY_SECTION = "## Registry values"
SHAPE_SECTION = "## Shape keys of the directional leads"


@dataclass(frozen=True)
class Change:
    """A value deliberately changed since the import from Lead-DBS 4.0's registry."""

    #: The lead's id.
    lead: str
    #: An ``ElspecEntry`` field, a template point, ``source``, ``note`` or a correction's key
    #: (:data:`CHANGES`); ``segment_arc``, ``marker`` or ``marker_source``
    #: (:data:`SHAPE_CHANGES`).
    field: str
    #: The value in the golden fixture.
    old: Any
    #: The value now; ``None`` for a key the file no longer sets.
    new: Any
    reason: str
    #: ``YYYY-MM-DD``, when the change was reviewed.
    date: str

    def row(self) -> str:
        """The change as a row of ``docs/data-changes.md``'s table."""
        cells = (self.date, self.lead, self.field, _cell(self.old), _cell(self.new), self.reason)
        return "| " + " | ".join(cells) + " |"


def _cell(value: Any) -> str:
    return "unset" if value is None else f"`{value!r}`"


#: The reviewed data changes, oldest first. Each must still apply: the fixture holds ``old``,
#: and the lead now gives ``new``.
CHANGES: tuple[Change, ...] = (
    Change(
        lead="aleva_directstim_directed",
        field="tip_diameter",
        old=0.5,
        new=None,
        reason="The tip is a hemisphere of the full 1.4 mm (unset: lead_diameter). Aleva's lead "
        "manual PR-11506 Rev E gives a 1.4 mm outer diameter and 3.2.1's own mesh draws the tip "
        "at full width; 3.2.1's 0.5 mm has no source and is kept in consumers/leads/leaddbs3.toml "
        "(v3_tip_diameter).",
        date="2026-11-30",
    ),
    Change(
        lead="aleva_directstim_directed",
        field="v3_tip_diameter",
        old=None,
        new=0.5,
        reason="3.2.1's stated tip diameter, kept as a 3.2.1 value of the correction (see the "
        "row above); the fixture predates the key.",
        date="2026-11-30",
    ),
    Change(
        lead="adtech_bf08r_sp05x",
        field="elmodel",
        old="AdTech BF08R-SP05X",
        new="Ad-Tech BF08R-SP05X",
        reason=(
            "Ad-Tech spelt as the lead's vendor and group and every array file write it. "
            'Lead-DBS 3.x\'s "AdTech ..." still finds the lead (it normalizes to the id) '
            "and is kept as name_3_2_1 in consumers/leads/leaddbs3.toml."
        ),
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf08r_sp21x",
        field="elmodel",
        old="AdTech BF08R-SP21X",
        new="Ad-Tech BF08R-SP21X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf08r_sp61x",
        field="elmodel",
        old="AdTech BF08R-SP61X",
        new="Ad-Tech BF08R-SP61X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf09r_sp61x_0bb",
        field="elmodel",
        old="AdTech BF09R-SP61X-0BB",
        new="Ad-Tech BF09R-SP61X-0BB",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf10r_sp21x",
        field="elmodel",
        old="AdTech BF10R-SP21X",
        new="Ad-Tech BF10R-SP21X",
        reason=(
            "As for the BF08R-SP05X (rows above), without name_3_2_1: Lead-DBS 3.2.1 "
            "lacks the model."
        ),
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf12r_sp21x",
        field="elmodel",
        old="AdTech BF12R-SP21X",
        new="Ad-Tech BF12R-SP21X",
        reason=(
            "As for the BF08R-SP05X (rows above), without name_3_2_1: Lead-DBS 3.2.1 "
            "lacks the model."
        ),
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf10r_sp05x",
        field="elmodel",
        old="AdTech BF10R-SP05X",
        new="Ad-Tech BF10R-SP05X",
        reason=(
            "As for the BF08R-SP05X (rows above), without name_3_2_1: Lead-DBS 3.2.1 "
            "lacks the model."
        ),
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf12r_sp05x",
        field="elmodel",
        old="AdTech BF12R-SP05X",
        new="Ad-Tech BF12R-SP05X",
        reason=(
            "As for the BF08R-SP05X (rows above), without name_3_2_1: Lead-DBS 3.2.1 "
            "lacks the model."
        ),
        date="2026-12-11",
    ),
    Change(
        lead="adtech_rd06r_sp05x",
        field="elmodel",
        old="AdTech RD06R-SP05X",
        new="Ad-Tech RD06R-SP05X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_rd08r_sp05x",
        field="elmodel",
        old="AdTech RD08R-SP05X",
        new="Ad-Tech RD08R-SP05X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_rd10r_sp03x",
        field="elmodel",
        old="AdTech RD10R-SP03X",
        new="Ad-Tech RD10R-SP03X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_rd10r_sp05x",
        field="elmodel",
        old="AdTech RD10R-SP05X",
        new="Ad-Tech RD10R-SP05X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_rd10r_sp06x",
        field="elmodel",
        old="AdTech RD10R-SP06X",
        new="Ad-Tech RD10R-SP06X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_rd10r_sp07x",
        field="elmodel",
        old="AdTech RD10R-SP07X",
        new="Ad-Tech RD10R-SP07X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_rd10r_sp08x",
        field="elmodel",
        old="AdTech RD10R-SP08X",
        new="Ad-Tech RD10R-SP08X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_sd06r_sp26x",
        field="elmodel",
        old="AdTech SD06R-SP26X",
        new="Ad-Tech SD06R-SP26X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_sd08r_sp05x",
        field="elmodel",
        old="AdTech SD08R-SP05X",
        new="Ad-Tech SD08R-SP05X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_sd10r_sp05x",
        field="elmodel",
        old="AdTech SD10R-SP05X",
        new="Ad-Tech SD10R-SP05X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_sd10r_sp05x_choi",
        field="elmodel",
        old="AdTech SD10R-SP05X Choi",
        new="Ad-Tech SD10R-SP05X Choi",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_sd14r_sp05x",
        field="elmodel",
        old="AdTech SD14R-SP05X",
        new="Ad-Tech SD14R-SP05X",
        reason="As for the BF08R-SP05X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="sde_08_s14",
        field="note",
        old=(
            "The tip is a 2 mm contact; only Lead-DBS 3.2.1 separates this model from "
            "its Legacy version, whose 1.5 mm tip is insulated."
        ),
        new=(
            "The tip is a 2 mm contact; unlike the S8, S10, S12 and S16, it has no "
            "Legacy version in Lead-DBS 3.2.1."
        ),
        reason=(
            "The old note described a Legacy version of the S14, which Lead-DBS 3.2.1 "
            "does not have; it has Legacy versions of the S8, S10, S12 and S16 only."
        ),
        date="2026-12-11",
    ),
    Change(
        lead="adtech_sd10r_sp05x_choi",
        field="note",
        old=(
            "Specifications from a personal communication to Lead-DBS 3.2.1 (2020); its "
            "2.4 mm gap differs from Ad-Tech's standard 2.59 mm."
        ),
        new=(
            "Lead-DBS 3.2.1's values for a variant of the SD10R-SP05X, with no published "
            "source; its 2.4 mm gap differs from Ad-Tech's standard 2.59 mm."
        ),
        reason=(
            "Names the values as Lead-DBS 3.2.1's, with no published source, as "
            "SCHEMA.md's fallback rule asks, instead of an unpublished personal "
            "communication."
        ),
        date="2026-12-11",
    ),
    Change(
        lead="dixi_mm08_06b33",
        field="note",
        old=(
            "Macro contacts only, no micro wires; covers MM08-06B33D12 and -P12. Its 3 "
            "unwired middle rings show on CT but are not modelled; the ring layout is "
            "from Despouy 2020, not DIXI."
        ),
        new=(
            "Macro contacts only, no micro wires (covers MM08-06B33D12 and -P12); its 3 "
            "unwired middle rings show on CT but are not modelled, and the ring layout "
            "is from Despouy et al. 2020, not DIXI."
        ),
        reason=(
            'One sentence, as SCHEMA.md asks of a note, and "Despouy et al. 2020" as '
            "other notes cite a paper."
        ),
        date="2026-12-11",
    ),
    Change(
        lead="dixi_mm08_06b40",
        field="note",
        old=(
            "Macro contacts only, no micro wires; covers MM08-06B40D12 and -P12. Its 5 "
            "unwired middle rings show on CT but are not modelled; the ring layout is "
            "from Despouy 2020, not DIXI."
        ),
        new=(
            "Macro contacts only, no micro wires (covers MM08-06B40D12 and -P12); its 5 "
            "unwired middle rings show on CT but are not modelled, and the ring layout "
            "is from Despouy et al. 2020, not DIXI."
        ),
        reason="As for the MM08-06B33 (row above).",
        date="2026-12-11",
    ),
    Change(
        lead="dixi_mm08_06b51",
        field="note",
        old=(
            "Macro contacts only, no micro wires; covers MM08-06B51D12 and -P12. Its 7 "
            "unwired middle rings show on CT but are not modelled; the ring layout is "
            "from Despouy 2020, not DIXI."
        ),
        new=(
            "Macro contacts only, no micro wires (covers MM08-06B51D12 and -P12); its 7 "
            "unwired middle rings show on CT but are not modelled, and the ring layout "
            "is from Despouy et al. 2020, not DIXI."
        ),
        reason="As for the MM08-06B33 (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="dixi_mm08_09a51",
        field="note",
        old=(
            "Macro contacts only, no micro wires; covers MM08-09A51D08. GUDID gives its "
            "length as 40.8 mm, a typo for 50.8 mm (Despouy 2020)."
        ),
        new=(
            "Macro contacts only, no micro wires (covers MM08-09A51D08); GUDID gives its "
            "length as 40.8 mm, a typo for 50.8 mm (Despouy et al. 2020)."
        ),
        reason="As for the MM08-06B33 (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="dixi_mm08_08l27",
        field="note",
        old=(
            "Macro contacts only, no micro wires; covers MM08-08L27D08 to -P08, every "
            "micro-wire exit. Same contacts as the D08-08AM."
        ),
        new=(
            "Macro contacts only, no micro wires (covers MM08-08L27D08 to -P08, every "
            "micro-wire exit), with the same contacts as the D08-08AM."
        ),
        reason="One sentence, as SCHEMA.md asks of a note.",
        date="2026-12-11",
    ),
    Change(
        lead="dixi_mm08_12l41",
        field="note",
        old=(
            "Macro contacts only, no micro wires; covers MM08-12L41D08 to -P08, every "
            "micro-wire exit. Same contacts as the D08-12AM."
        ),
        new=(
            "Macro contacts only, no micro wires (covers MM08-12L41D08 to -P08, every "
            "micro-wire exit), with the same contacts as the D08-12AM."
        ),
        reason="As for the MM08-08L27 (row above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf08r_sp21x",
        field="source",
        old=[
            "gudid:00841823100528",
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            (
                "https://web.archive.org/web/20250520134822/https://adtechmedical.com/"
                "sites/default/files/inline-files/"
                "AT10036-1-B%2C%20Rev.%20E%20BF%20and%20WB%20Depth%20Electrodes%20%28EU%2"
                "9_0.pdf"
            ),
        ],
        new=[
            "gudid:00841823100528",
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            (
                "https://web.archive.org/web/20250520134822/https://adtechmedical.com/"
                "sites/default/files/inline-files/"
                "AT10036-1-B%2C%20Rev.%20E%20BF%20and%20WB%20Depth%20Electrodes%20%28EU%2"
                "9_0.pdf"
            ),
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
        ],
        reason=(
            "Adds Ad-Tech's 2016 catalogue (p. 21), the source of the 1.0 mm tip, which "
            "consumers/leads/ossdbs.toml and DECISIONS.md, D5 cite for this lead."
        ),
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf10r_sp21x",
        field="source",
        old=[
            "gudid:00841823109651",
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            "OSS-DBS 0.5.9 electrode defaults (BF10R_SP21X_0C3)",
        ],
        new=[
            "gudid:00841823109651",
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            "OSS-DBS 0.5.9 electrode defaults (BF10R_SP21X_0C3)",
        ],
        reason="As for the BF08R-SP21X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf12r_sp21x",
        field="source",
        old=[
            "gudid:00841823109620",
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            "OSS-DBS 0.5.9 electrode defaults (BF12R_SP21X_0C3)",
        ],
        new=[
            "gudid:00841823109620",
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            "OSS-DBS 0.5.9 electrode defaults (BF12R_SP21X_0C3)",
        ],
        reason="As for the BF08R-SP21X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf10r_sp05x",
        field="source",
        old=[
            "gudid:00841823109668",
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            "OSS-DBS 0.5.9 electrode defaults (BF10R_SP05X_0BH)",
        ],
        new=[
            "gudid:00841823109668",
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            "OSS-DBS 0.5.9 electrode defaults (BF10R_SP05X_0BH)",
        ],
        reason="As for the BF08R-SP21X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_bf12r_sp05x",
        field="source",
        old=[
            "gudid:00841823109637",
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            "OSS-DBS 0.5.9 electrode defaults (BF12R_SP05X_0BH)",
        ],
        new=[
            "gudid:00841823109637",
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            "OSS-DBS 0.5.9 electrode defaults (BF12R_SP05X_0BH)",
        ],
        reason="As for the BF08R-SP21X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_sd06r_sp26x",
        field="source",
        old=[
            "gudid:00841823107640",
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20250520120731/https://adtechmedical.com/"
                "sites/default/files/inline-files/"
                "AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Elect"
                "rodes%20%28EU%29_0.pdf"
            ),
        ],
        new=[
            "gudid:00841823107640",
            (
                "https://web.archive.org/web/20240709203134/https://www.cephalon.eu/"
                "wp-content/uploads/2010/03/AdTech-2014-Product-Catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            (
                "https://web.archive.org/web/20250520120731/https://adtechmedical.com/"
                "sites/default/files/inline-files/"
                "AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Elect"
                "rodes%20%28EU%29_0.pdf"
            ),
        ],
        reason=(
            "Adds Ad-Tech's 2014 and 2019 catalogues (MKTG-3006 Rev T and Rev Y), which "
            "the note compares the tip with."
        ),
        date="2026-12-11",
    ),
    Change(
        lead="adtech_sd08r_sp05x",
        field="source",
        old=[
            "gudid:00841823109286",
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20250520120731/https://adtechmedical.com/"
                "sites/default/files/inline-files/"
                "AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Elect"
                "rodes%20%28EU%29_0.pdf"
            ),
        ],
        new=[
            "gudid:00841823109286",
            (
                "https://web.archive.org/web/20240709203134/https://www.cephalon.eu/"
                "wp-content/uploads/2010/03/AdTech-2014-Product-Catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            (
                "https://web.archive.org/web/20250520120731/https://adtechmedical.com/"
                "sites/default/files/inline-files/"
                "AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Elect"
                "rodes%20%28EU%29_0.pdf"
            ),
        ],
        reason="As for the SD06R-SP26X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_sd10r_sp05x",
        field="source",
        old=[
            "gudid:00841823109354",
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20250520120731/https://adtechmedical.com/"
                "sites/default/files/inline-files/"
                "AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Elect"
                "rodes%20%28EU%29_0.pdf"
            ),
        ],
        new=[
            "gudid:00841823109354",
            (
                "https://web.archive.org/web/20240709203134/https://www.cephalon.eu/"
                "wp-content/uploads/2010/03/AdTech-2014-Product-Catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            (
                "https://web.archive.org/web/20250520120731/https://adtechmedical.com/"
                "sites/default/files/inline-files/"
                "AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Elect"
                "rodes%20%28EU%29_0.pdf"
            ),
        ],
        reason="As for the SD06R-SP26X (rows above).",
        date="2026-12-11",
    ),
    Change(
        lead="adtech_sd14r_sp05x",
        field="source",
        old=[
            "gudid:00841823109477",
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20250520120731/https://adtechmedical.com/"
                "sites/default/files/inline-files/"
                "AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Elect"
                "rodes%20%28EU%29_0.pdf"
            ),
        ],
        new=[
            "gudid:00841823109477",
            (
                "https://web.archive.org/web/20240709203134/https://www.cephalon.eu/"
                "wp-content/uploads/2010/03/AdTech-2014-Product-Catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20210114215134/https://www.cephalon.eu/"
                "wp-content/uploads/2018/01/AdTech-2016-product-catalog.pdf"
            ),
            (
                "https://web.archive.org/web/20240616000125/https://www.cormedica.fr/"
                "wp-content/uploads/2022/03/DOCUMENTATION-ELECTRODE.pdf"
            ),
            (
                "https://web.archive.org/web/20250520120731/https://adtechmedical.com/"
                "sites/default/files/inline-files/"
                "AT10019-B%20Rev.%20F%20Spencer%20Probe%20and%20Monopolar%20Depth%20Elect"
                "rodes%20%28EU%29_0.pdf"
            ),
        ],
        reason="As for the SD06R-SP26X (rows above).",
        date="2026-12-11",
    ),
)

#: The changes of the shape keys since ``fixtures/shape_keys_golden.json``, oldest
#: first; ``old`` and ``new`` are the key's value as the fixture writes it.
SHAPE_CHANGES: tuple[Change, ...] = (
    Change(
        lead="boston_vercise_cartesia_x",
        field="marker",
        old=[
            {"z": [14.5, 14.7]},
            {"z": [14.7, 17.3], "facing": 2, "arc": 120.0},
            {"z": [17.3, 17.5]},
        ],
        new=[
            {"z": [14.5, 15.0]},
            {"z": [15.0, 20.0], "facing": 2, "arc": 120.0},
            {"z": [20.0, 20.5]},
        ],
        reason=(
            "Boston's to-scale drawing (manual 92328632-09 Rev B Table 23; Fig. 11) and "
            "brochure NM-1955701-AA draw a 6.0 mm band from 14.5 mm with about 0.5 mm rings, "
            "and the printed Distal Length (20.5 mm) ends at it; 3.2.1's 3.0 mm band has no "
            "source. marker_position stays 16.0 (3.2.1's value) until checked on a CT."
        ),
        date="2026-11-30",
    ),
    Change(
        lead="boston_vercise_cartesia_x",
        field="marker_source",
        old=(
            "End rings and a band whose solid part faces contact 2 (1A) per Boston's implant "
            "manual 92328632-09 Rev B (Table 23 drawing; Fig. 11; p. 11); the 0.2 mm ring "
            "widths, the 3.0 mm length and the 120 deg solid arc (240 deg window) measured from"
            " the Lead-DBS 3.2.1 mesh; Boston's to-scale drawings show the band about 6 mm "
            "long, an open question"
        ),
        new=(
            "End rings and a band whose solid part faces contact 2 (1A) per Boston's implant "
            "manual 92328632-09 Rev B (Table 23 drawing; Fig. 11; p. 11); the 6.0 mm length "
            "from 14.5 to 20.5 mm and the 0.5 mm rings measured on that to-scale drawing, whose"
            " printed Distal Length (20.5 mm) ends at the band, the same in Boston's Cartesia X"
            " & HX brochure NM-1955701-AA; the 120 deg solid arc (240 deg window) measured from"
            " the Lead-DBS 3.2.1 mesh"
        ),
        reason="Names the drawing as the source of the length and the rings (row above).",
        date="2026-11-30",
    ),
    Change(
        lead="boston_vercise_cartesia_hx",
        field="marker",
        old=[
            {"z": [18.5, 18.7]},
            {"z": [18.7, 21.3], "facing": 2, "arc": 120.0},
            {"z": [21.3, 21.5]},
        ],
        new=[
            {"z": [18.5, 19.0]},
            {"z": [19.0, 24.0], "facing": 2, "arc": 120.0},
            {"z": [24.0, 24.5]},
        ],
        reason=(
            "As for the Cartesia X: Boston's to-scale drawing (manual Table 24) draws a 6.0 mm "
            "band from 18.5 mm with about 0.5 mm rings, and the printed Distal Length (24.5 mm)"
            " ends at it. marker_position stays 20.0 (3.2.1's value) until checked on a CT."
        ),
        date="2026-11-30",
    ),
    Change(
        lead="boston_vercise_cartesia_hx",
        field="marker_source",
        old=(
            "End rings and a band whose solid part faces contact 2 (1A) per Boston's implant "
            "manual 92328632-09 Rev B (Table 24 drawing; Fig. 11; p. 11); the 0.2 mm ring "
            "widths, the 3.0 mm length and the 120 deg solid arc (240 deg window) measured from"
            " the Lead-DBS 3.2.1 mesh; Boston's to-scale drawings show the band about 6 mm "
            "long, an open question"
        ),
        new=(
            "End rings and a band whose solid part faces contact 2 (1A) per Boston's implant "
            "manual 92328632-09 Rev B (Table 24 drawing; Fig. 11; p. 11); the 6.0 mm length "
            "from 18.5 to 24.5 mm and the 0.5 mm rings measured on that to-scale drawing, whose"
            " printed Distal Length (24.5 mm) ends at the band; the 120 deg solid arc (240 deg "
            "window) measured from the Lead-DBS 3.2.1 mesh"
        ),
        reason="Names the drawing as the source of the length and the rings (row above).",
        date="2026-11-30",
    ),
    Change(
        lead="abbott_directed_05",
        field="segment_arc",
        old=90.0,
        new=103.9,
        reason=(
            "FDA SSED P140009/S039 (2020) p. 20: a segment has 1.79 mm2, a ring of the same "
            "length 6.20 mm2, so a segment covers 1.79 / 6.20 of the circumference, 103.9 deg. "
            "The 90 deg of 3.2.1's mesh has no Abbott source."
        ),
        date="2026-11-30",
    ),
    Change(
        lead="abbott_directed_15",
        field="segment_arc",
        old=90.0,
        new=103.9,
        reason="As for the 6172 (row above).",
        date="2026-11-30",
    ),
    Change(
        lead="medtronic_b33005",
        field="marker",
        old=[
            {"z": [12.1, 14.4], "facing": 3, "arc": [90.0, 0.0], "edge": 45.0},
            {"z": [14.6, 16.9], "facing": 2, "arc": [0.0, 89.1], "edge": -45.0},
        ],
        new=[
            {
                "z": [12.1, 14.4],
                "facing": 3,
                "arc": [90.0, 0.0],
                "edge": 45.0,
                "taper": "plane",
            },
            {
                "z": [14.6, 16.9],
                "facing": 2,
                "arc": [0.0, 89.1],
                "edge": -45.0,
                "taper": "plane",
            },
        ],
        reason=(
            'Each wedge\'s free edge is a plane cut through the lead (taper = "plane"), as '
            "3.2.1's mesh draws it: no Medtronic source tells it from a linear taper, and users"
            " know 3.2.1's shape."
        ),
        date="2026-11-30",
    ),
    Change(
        lead="medtronic_b33005",
        field="marker_source",
        old=(
            "Shape per Medtronic's implant manual M982097A013 Rev A (Figs. 1, 2, 3 and 7; p. 7:"
            " the proximal marker aligns with 1a, the distal with 1b) and its orientation tip "
            "card UC202118585EC: two tapered markers, each full width at the end away from the "
            "other; dimensions measured from the Lead-DBS 3.2.1 mesh, 0.1 mm higher with the "
            "corrected tip, its curved free edge drawn straight"
        ),
        new=(
            "Shape per Medtronic's implant manual M982097A013 Rev A (Figs. 1, 2, 3 and 7; p. 7:"
            " the proximal marker aligns with 1a, the distal with 1b) and its orientation tip "
            "card UC202118585EC: two tapered markers, each full width at the end away from the "
            "other; dimensions measured from the Lead-DBS 3.2.1 mesh, 0.1 mm higher with the "
            "corrected tip, the free edge a plane cut as that mesh draws it"
        ),
        reason="Says the free edge is a plane cut (row above).",
        date="2026-11-30",
    ),
    Change(
        lead="medtronic_b33015",
        field="marker",
        old=[
            {"z": [15.1, 17.4], "facing": 3, "arc": [90.0, 0.0], "edge": 45.0},
            {"z": [17.6, 19.9], "facing": 2, "arc": [0.0, 89.1], "edge": -45.0},
        ],
        new=[
            {
                "z": [15.1, 17.4],
                "facing": 3,
                "arc": [90.0, 0.0],
                "edge": 45.0,
                "taper": "plane",
            },
            {
                "z": [17.6, 19.9],
                "facing": 2,
                "arc": [0.0, 89.1],
                "edge": -45.0,
                "taper": "plane",
            },
        ],
        reason="As for the B33005 (row above).",
        date="2026-11-30",
    ),
    Change(
        lead="medtronic_b33015",
        field="marker_source",
        old=(
            "Shape per Medtronic's implant manual M982097A013 Rev A (Figs. 1, 2, 3 and 7; p. 7:"
            " the proximal marker aligns with 1a, the distal with 1b) and its orientation tip "
            "card UC202118585EC: two tapered markers, each full width at the end away from the "
            "other; dimensions measured from the Lead-DBS 3.2.1 mesh, 0.1 mm higher with the "
            "corrected tip, its curved free edge drawn straight"
        ),
        new=(
            "Shape per Medtronic's implant manual M982097A013 Rev A (Figs. 1, 2, 3 and 7; p. 7:"
            " the proximal marker aligns with 1a, the distal with 1b) and its orientation tip "
            "card UC202118585EC: two tapered markers, each full width at the end away from the "
            "other; dimensions measured from the Lead-DBS 3.2.1 mesh, 0.1 mm higher with the "
            "corrected tip, the free edge a plane cut as that mesh draws it"
        ),
        reason="Says the free edge is a plane cut (row above).",
        date="2026-11-30",
    ),
    Change(
        lead="boston_vercise_cartesia_hx",
        field="marker_source",
        old=(
            "End rings and a band whose solid part faces contact 2 (1A) per Boston's implant "
            "manual 92328632-09 Rev B (Table 24 drawing; Fig. 11; p. 11); the 6.0 mm length "
            "from 18.5 to 24.5 mm and the 0.5 mm rings measured on that to-scale drawing, whose"
            " printed Distal Length (24.5 mm) ends at the band; the 120 deg solid arc (240 deg "
            "window) measured from the Lead-DBS 3.2.1 mesh"
        ),
        new=(
            "End rings and a band whose solid part faces contact 2 (1A) per Boston's implant "
            "manual 92328632-09 Rev B (Table 24 drawing; Fig. 11; p. 11); the 6.0 mm length "
            "from 18.5 to 24.5 mm and the 0.5 mm rings measured on that to-scale drawing, whose"
            " printed Distal Length (24.5 mm) ends at the band, the same in Boston's Cartesia X"
            " & HX brochure NM-1955701-AA; the 120 deg solid arc (240 deg window) measured from"
            " the Lead-DBS 3.2.1 mesh"
        ),
        reason=(
            "Names the brochure for the HX as for the X; DECISIONS.md, D1 takes the band from "
            "it for both."
        ),
        date="2026-12-11",
    ),
)


def expected(section: str, matfname: str, want: dict[str, Any]) -> dict[str, Any]:
    """``want``, one model's golden values in ``section``, with :data:`CHANGES` applied.

    Fails when a change's ``old`` is not what the fixture holds: a change that no longer
    applies.
    """
    want = dict(want)
    for change in CHANGES:
        if _matfname(change.lead) != matfname or change.field not in want:
            continue
        assert_identical(change.old, want[change.field], f"CHANGES {change.lead}.{change.field}")
        want[change.field] = change.new
    return want


def _matfname(lead_id: str) -> str:
    return leaddbs3().models[lead_id].matfname


def assert_identical(got: Any, want: Any, where: str = "") -> None:
    """Equal in type and value; floats bit for bit (``-0.0`` is not ``0.0``)."""
    assert type(got) is type(want), f"{where}: {type(got).__name__} != {type(want).__name__}"
    if isinstance(want, dict):
        assert got.keys() == want.keys(), where
        for key in want:
            assert_identical(got[key], want[key], f"{where}.{key}")
    elif isinstance(want, list):
        assert len(got) == len(want), where
        for i, (g, w) in enumerate(zip(got, want, strict=True)):
            assert_identical(g, w, f"{where}[{i}]")
    elif isinstance(want, float):
        assert math.isfinite(want), where
        assert got.hex() == want.hex(), f"{where}: {got!r} != {want!r}"
    else:
        assert got == want, f"{where}: {got!r} != {want!r}"


def _list(value: Any) -> Any:
    """Tuples as lists, as Lead-DBS 4.0 holds them."""
    return [_list(v) for v in value] if isinstance(value, tuple) else value


def elspec_view(lead: Lead) -> dict[str, Any]:
    """A lead as Lead-DBS 4.0's ``ElspecEntry``: the device file plus the consumer tables."""
    v3 = leaddbs3().models[lead.id]
    return {
        "elmodel": lead.name,
        "matfname": v3.matfname,
        "num_contacts": lead.num_contacts,
        "contact_spacing": _list(lead.contact_spacing),
        "contact_length": lead.contact_length,
        "lead_diameter": lead.lead_diameter,
        "tip_length": lead.tip_length,
        "contact_diameter": lead.contact_diameter,
        "tip_diameter": lead.tip_diameter,
        "gap_diameter": lead.gap_diameter,
        "directional": lead.directional,
        "tip_is_contact": lead.tip_is_contact,
        "marker_position": lead.marker_position,
        "levels": _list(lead.levels),
        "diode_solver": leaddbs4().diode_solver.get(lead.id),
        "ossdbs_name": ossdbs_names().get(lead.id),
        "leaddbs3": v3.in_3_2_1,
    }


def template_view(template: TemplateGeometry) -> dict[str, Any]:
    return {
        "coords_mm": _list(template.coords_mm),
        "head_position": _list(template.head_position),
        "tail_position": _list(template.tail_position),
        "x_position": _list(template.x_position),
        "y_position": _list(template.y_position),
    }


def _by_matfname() -> Mapping[str, Lead]:
    return {leaddbs3().models[lead.id].matfname: lead for lead in leads()}


def _renamed() -> dict[str, str]:
    """Old name -> new name, for every lead :data:`CHANGES` renames (``elmodel``)."""
    return {c.old: c.new for c in CHANGES if c.field == "elmodel"}


def test_the_golden_registry_has_every_model() -> None:
    assert len(_ENTRIES) == len(leads())
    order = [_matfname(lead_id) for lead_id in leaddbs4().model_order]
    assert order == [e["matfname"] for e in _ENTRIES]


@pytest.mark.parametrize("want", _ENTRIES, ids=lambda e: e["matfname"])
def test_every_elspec_field_is_identical(want: dict[str, Any]) -> None:
    lead = _by_matfname()[want["matfname"]]
    assert_identical(elspec_view(lead), expected("entries", want["matfname"], want), lead.id)


def test_the_entries_come_in_the_same_order() -> None:
    got = [elspec_view(get_lead(lead_id)) for lead_id in leaddbs4().model_order]
    want = [expected("entries", e["matfname"], e) for e in _ENTRIES]
    assert_identical(got, want, "entries")
    names = [get_lead(lead_id).name for lead_id in leaddbs4().model_order]
    want_names = [_renamed().get(name, name) for name in GOLDEN["list_models"]]
    assert_identical(list(dict.fromkeys(names)), want_names, "list_models")


@pytest.mark.parametrize("matfname", GOLDEN["template_geometry"])
def test_every_template_point_is_identical(matfname: str) -> None:
    lead = _by_matfname()[matfname]
    want = expected("template_geometry", matfname, GOLDEN["template_geometry"][matfname])
    assert_identical(template_view(lead.template), want, matfname)


@pytest.mark.parametrize("matfname", GOLDEN["provenance"])
def test_every_source_and_note_is_identical(matfname: str) -> None:
    lead = _by_matfname()[matfname]
    got = {"source": list(lead.source), "note": lead.note}
    assert_identical(
        got, expected("provenance", matfname, GOLDEN["provenance"][matfname]), matfname
    )


def _golden_corrections() -> dict[str, dict[str, Any]]:
    """The fixture's corrections with ``v3_tip_diameter``, a key it predates, unset."""
    return {m: {**c, "v3_tip_diameter": None} for m, c in GOLDEN["template_corrections"].items()}


def test_the_template_corrections_are_identical() -> None:
    got: dict[str, Any] = {}
    for model in leaddbs3().models.values():
        if (c := model.correction) is not None:
            got[model.matfname] = {
                "v3_lead_diameter": c.v3_lead_diameter,
                "lead_diameter": c.lead_diameter,
                "reason": c.reason,
                "roll_deg": c.roll_deg,
                "shift_mm": c.shift_mm,
                "v3_mesh_diameter": c.v3_mesh_diameter,
                "contact_from": list(c.contact_from),
                "v3_tip_diameter": c.v3_tip_diameter,
            }
    assert len(got) == 6
    want = {m: expected("template_corrections", m, c) for m, c in _golden_corrections().items()}
    assert_identical(got, want, "template_corrections")


def shape_view(lead_id: str) -> dict[str, Any]:
    """The lead file's shape keys as ``fixtures/shape_keys_golden.json`` writes them."""
    raw = tomllib.loads(leads_dir().joinpath(f"{lead_id}.toml").read_text("utf-8"))
    pieces = [
        {**piece, "z": [z if math.isfinite(z) else "inf" for z in piece["z"]]}
        for piece in raw.get("marker", [])
    ]
    return {
        "segment_arc": raw.get("segment_arc"),
        "marker": pieces or None,
        "marker_source": raw.get("marker_source"),
    }


def expected_shape(lead_id: str) -> dict[str, Any]:
    """The fixture's shape keys of ``lead_id`` with :data:`SHAPE_CHANGES` applied."""
    want = dict(SHAPES[lead_id])
    for change in SHAPE_CHANGES:
        if change.lead == lead_id:
            assert_identical(change.old, want[change.field], f"SHAPE_CHANGES {lead_id}")
            want[change.field] = change.new
    return want


def test_the_shape_golden_has_every_directional_lead() -> None:
    assert sorted(SHAPES) == sorted(lead.id for lead in leads() if lead.directional)
    for lead in leads():
        if not lead.directional:
            assert shape_view(lead.id) == dict.fromkeys(("segment_arc", "marker", "marker_source"))


@pytest.mark.parametrize("lead_id", sorted(SHAPES))
def test_every_shape_key_is_identical(lead_id: str) -> None:
    assert_identical(shape_view(lead_id), expected_shape(lead_id), lead_id)


def test_every_listed_shape_change_names_a_shape_key() -> None:
    for change in SHAPE_CHANGES:
        assert change.field in SHAPES[change.lead]
        assert change.old != change.new


def test_the_name_index_has_the_same_keys_and_models() -> None:
    """Lead-DBS 4.0's index held each model's normalized name and id and looked an old vendor
    name up after renaming it; neurodevices' index holds the old vendor names as keys as well. A
    lead renamed since (:data:`CHANGES`) adds its new name's key and keeps every old one."""
    v3 = leaddbs3().models
    got = {key: v3[lead.id].matfname for key, lead in name_index().items()}
    renamed = {normalize_name(name): m for name, m in GOLDEN["renamed_lookups"].items()}
    assert not set(renamed) & set(GOLDEN["name_index"])
    new_names = {
        normalize_name(new): _matfname(_lead_named(old)) for old, new in _renamed().items()
    }
    assert not set(new_names) & set(GOLDEN["name_index"])
    assert_identical(got, {**GOLDEN["name_index"], **renamed, **new_names}, "name_index")


def _lead_named(old_name: str) -> str:
    """The id of the lead :data:`CHANGES` renames from ``old_name``."""
    (lead_id,) = {c.lead for c in CHANGES if c.field == "elmodel" and c.old == old_name}
    return lead_id


@pytest.mark.parametrize("key", GOLDEN["name_index"])
def test_every_index_key_finds_the_same_model(key: str) -> None:
    lead = find_lead(key)
    assert lead is not None
    assert leaddbs3().models[lead.id].matfname == GOLDEN["name_index"][key]


@pytest.mark.parametrize("name", GOLDEN["renamed_lookups"])
def test_an_old_vendor_name_finds_the_same_model(name: str) -> None:
    lead = find_lead(name)
    assert lead is not None
    assert leaddbs3().models[lead.id].matfname == GOLDEN["renamed_lookups"][name]


@pytest.mark.parametrize("change", CHANGES, ids=lambda c: f"{c.lead}.{c.field}")
def test_every_listed_change_applies(change: Change) -> None:
    """Each change names one golden value that it changes."""
    matfname = _matfname(change.lead)
    sections = [
        name
        for name, table in (
            ("entries", {e["matfname"]: e for e in _ENTRIES}),
            ("template_geometry", GOLDEN["template_geometry"]),
            ("provenance", GOLDEN["provenance"]),
            ("template_corrections", _golden_corrections()),
        )
        if change.field in table.get(matfname, {})
    ]
    assert len(sections) == 1, f"{change.field} is not one golden field of {matfname}"
    assert change.old != change.new


def _section_rows(heading: str) -> list[str]:
    """The change rows of ``docs/data-changes.md``'s section ``heading``."""
    rows: list[str] = []
    current = None
    for line in CHANGES_MD.read_text("utf-8").splitlines():
        if line.startswith("## "):
            current = line
        elif current == heading and line.startswith("| 2"):
            rows.append(line)
    return rows


def test_changes_md_lists_exactly_the_changes() -> None:
    text = CHANGES_MD.read_text("utf-8").splitlines()
    assert REGISTRY_SECTION in text and SHAPE_SECTION in text
    assert _section_rows(REGISTRY_SECTION) == [change.row() for change in CHANGES]
    assert _section_rows(SHAPE_SECTION) == [change.row() for change in SHAPE_CHANGES]
    assert len([line for line in text if line.startswith("| 2")]) == len(CHANGES) + len(
        SHAPE_CHANGES
    )
