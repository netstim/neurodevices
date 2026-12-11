"""The forms a ``source`` item may take, in every family. Standard library only."""

from __future__ import annotations

import re

__all__ = ["SOURCE_PATTERNS", "source_kind"]

#: The prefixes a ``source`` item may carry, each with the form of its identifier. An item
#: without a prefix is a plain citation (a manual and its document number); a raw URL is allowed
#: only as a Wayback Machine capture, so a link cannot rot.
SOURCE_PATTERNS: dict[str, re.Pattern[str]] = {
    "gudid": re.compile(r"\d{14}"),
    "510k": re.compile(r"K\d{6}"),
    "pma": re.compile(r"P\d{6}"),
    "doi": re.compile(r"10\.\d{4,9}/\S+"),
    "hal": re.compile(r"[a-z]+-\d{8}"),
}
_WAYBACK_RE = re.compile(r"https://web\.archive\.org/web/\d{14}/https?://\S+")
_PREFIX_RE = re.compile(r"([a-z0-9]+):(?!//)(.*)")


def source_kind(item: str) -> tuple[str, str]:
    """Split one ``source`` item into its kind and value: ``("gudid", "0365...")``,
    ``("url", "https://web.archive.org/...")`` or ``("citation", item)``.

    Raises :class:`ValueError` for an unknown prefix, an identifier of the wrong form, or a URL
    that is not a Wayback capture.
    """
    if "://" in item:
        if _WAYBACK_RE.fullmatch(item) is None:
            raise ValueError(
                f"source {item!r}: a URL must be a https://web.archive.org/web/ capture"
            )
        return "url", item
    prefixed = _PREFIX_RE.fullmatch(item)
    if prefixed is None:
        return "citation", item
    kind, value = prefixed.groups()
    pattern = SOURCE_PATTERNS.get(kind)
    if pattern is None:
        raise ValueError(
            f"source {item!r}: unknown prefix {kind!r}; known: {sorted(SOURCE_PATTERNS)}"
        )
    if pattern.fullmatch(value) is None:
        raise ValueError(f"source {item!r}: not a {kind} identifier")
    return kind, value
