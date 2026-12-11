"""The small part of Markdown the repository's documents use, as HTML.

Headings, paragraphs, bullet lists, pipe tables, fenced code, inline code, bold and links. A link
to an anchor (`#...`) stays a link; any other link target is dropped and its text kept, so a
rendered document never points off the site.
"""

from __future__ import annotations

import html
import re

__all__ = ["inline", "render", "sections", "slug"]

_CODE_RE = re.compile(r"`([^`]+)`")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def slug(text: str) -> str:
    """GitHub's heading anchor: lowercase, drop punctuation but `-` and `_`, spaces to `-`."""
    text = re.sub(r"[^\w\- ]", "", text.strip().lower())
    return text.replace(" ", "-")


def inline(text: str) -> str:
    """Escape ``text`` and render inline code, bold and anchor links."""
    out: list[str] = []
    pos = 0
    for m in _CODE_RE.finditer(text):
        out.append(_inline_plain(text[pos : m.start()]))
        out.append(f"<code>{html.escape(m.group(1))}</code>")
        pos = m.end()
    out.append(_inline_plain(text[pos:]))
    return "".join(out)


def _inline_plain(text: str) -> str:
    out: list[str] = []
    pos = 0
    for m in _LINK_RE.finditer(text):
        out.append(_bold(html.escape(text[pos : m.start()])))
        label, target = m.group(1), m.group(2)
        if target.startswith("#"):
            out.append(f'<a href="{html.escape(target)}">{_bold(html.escape(label))}</a>')
        else:
            out.append(_bold(html.escape(label)))
        pos = m.end()
    out.append(_bold(html.escape(text[pos:])))
    return "".join(out)


def _bold(escaped: str) -> str:
    return _BOLD_RE.sub(r"<strong>\1</strong>", escaped)


def _cells(row: str) -> list[str]:
    row = row.strip()
    row = row.removeprefix("|").removesuffix("|")
    # A `|` inside inline code (`a \| b`) is escaped in the source.
    parts = re.split(r"(?<!\\)\|", row)
    return [p.strip().replace("\\|", "|") for p in parts]


def render(text: str, heading_offset: int = 0) -> str:
    """Render a Markdown document; headings move ``heading_offset`` levels down."""
    lines = text.splitlines()
    out: list[str] = []
    para: list[str] = []
    i = 0

    def flush() -> None:
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            flush()
            block: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            out.append(f"<pre><code>{html.escape(chr(10).join(block))}</code></pre>")
            i += 1
            continue
        heading = re.match(r"(#{1,6})\s+(.*)", stripped)
        if heading:
            flush()
            level = min(6, len(heading.group(1)) + heading_offset)
            title = heading.group(2)
            plain = _CODE_RE.sub(r"\1", title)
            out.append(f'<h{level} id="{html.escape(slug(plain))}">{inline(title)}</h{level}>')
            i += 1
            continue
        if stripped.startswith("|") and i + 1 < len(lines) and _TABLE_SEP_RE.match(lines[i + 1]):
            flush()
            head = _cells(stripped)
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            th = "".join(f"<th>{inline(c)}</th>" for c in head)
            body = "".join(
                "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows
            )
            out.append(
                f'<div class="table-wrap"><table><thead><tr>{th}</tr></thead>'
                f"<tbody>{body}</tbody></table></div>"
            )
            continue
        if re.match(r"[-*]\s+", stripped):
            flush()
            items: list[str] = []
            while i < len(lines) and lines[i].strip():
                item = lines[i].strip()
                if re.match(r"[-*]\s+", item):
                    items.append(re.sub(r"^[-*]\s+", "", item))
                elif items:
                    items[-1] += " " + item
                i += 1
            out.append("<ul>" + "".join(f"<li>{inline(t)}</li>" for t in items) + "</ul>")
            continue
        if not stripped:
            flush()
        else:
            para.append(stripped)
        i += 1
    flush()
    return "\n".join(out)


def sections(text: str, level: int = 2) -> dict[str, str]:
    """The document's sections at heading ``level``: heading text to the Markdown below it."""
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    marker = "#" * level + " "
    higher = re.compile(rf"#{{1,{level - 1}}} ") if level > 1 else None
    for line in text.splitlines():
        if line.startswith(marker):
            current = found.setdefault(line[len(marker) :].strip(), [])
        elif higher is not None and higher.match(line):
            current = None
        elif current is not None:
            current.append(line)
    return {k: "\n".join(v).strip() for k, v in found.items()}
