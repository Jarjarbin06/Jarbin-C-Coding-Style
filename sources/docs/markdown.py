import re
import textwrap
from collections.abc import Iterable
from dataclasses import dataclass

from sources.constants import BREADCRUMB_SEPARATOR, DOCS_LINE_WIDTH, GENERATED_MARKER
from sources.explain.links import heading_anchor as anchor


# Names written in bold in prose and table cells (docs/STYLE.md, "Names and terms").
BOLD_NAMES: tuple[str, ...] = ("JCCS", "Epitech C Coding Style", "GitHub Actions")



@dataclass(frozen=True, slots=True)
class Page:
    """
        One generated page.
        (dataclass)

        Attributes
        ----------
        path : str
            Path relative to the documentation directory.
        content : str
            Full Markdown content.
    """

    path: str
    content: str


def code(text: str) -> str:
    """
        Inline code span, with a longer fence when the text holds a backtick.

        Parameters
        ----------
        text : str
            Text.

        Returns
        ----------
        str
            The span.
    """
    fence: str = "``" if "`" in text else "`"
    padding: str = " " if "`" in text else ""
    return f"{fence}{padding}{text}{padding}{fence}"


def names(text: str) -> str:
    """
        Write the project name in bold outside code spans (docs/STYLE.md, "Names and terms").

        Parameters
        ----------
        text : str
            Prose.

        Returns
        ----------
        str
            The prose with the names of BOLD_NAMES in bold.
    """
    parts: list[str] = re.split(r"(`+[^`]*`+)", text)
    for index, part in enumerate(parts):
        if part.startswith("`"):
            continue
        for name in BOLD_NAMES:
            part = re.sub(rf"(?<![\w./*]){re.escape(name)}(?![\w/*])", f"**{name}**", part)
        parts[index] = part
    return "".join(parts)


def wrap(text: str) -> list[str]:
    """
        Wrap a paragraph at the line width, never inside a word.

        Parameters
        ----------
        text : str
            Paragraph.

        Returns
        ----------
        list[str]
            Its lines.
    """
    return textwrap.wrap(names(" ".join(text.split())), width=DOCS_LINE_WIDTH, break_long_words=False, break_on_hyphens=False)


def cell(text: str) -> str:
    """
        Table cell: one line, pipes escaped, no final full stop (docs/STYLE.md, "Tables").

        Parameters
        ----------
        text : str
            Text.

        Returns
        ----------
        str
            The cell.
    """
    single: str = names(" ".join(text.split())).replace("|", "\\|")
    return single[:-1] if single.endswith(".") and not single.endswith("..") else single


def table(header: tuple[str, ...], rows: Iterable[tuple[str, ...]], numeric: tuple[int, ...] = ()) -> list[str]:
    """
        Markdown table, pipes aligned when it fits in the line width.

        Parameters
        ----------
        header : tuple[str, ...]
            Column titles.
        rows : Iterable[tuple[str, ...]]
            Rows, already formatted.
        numeric : tuple[int, ...]
            Columns aligned to the right.

        Returns
        ----------
        list[str]
            The lines.
    """
    body: list[tuple[str, ...]] = [tuple(cell(value) for value in row) for row in rows]
    widths: list[int] = [max(len(row[index]) for row in [header, *body]) for index in range(len(header))]
    widths = [max(width, 3) for width in widths]
    aligned: bool = sum(widths) + 3 * len(widths) + 1 <= DOCS_LINE_WIDTH

    def line(values: tuple[str, ...]) -> str:
        if not aligned:
            return "| " + " | ".join(values) + " |"
        return "| " + " | ".join(value.ljust(width) for value, width in zip(values, widths)) + " |"

    separators: list[str] = []
    for index, width in enumerate(widths):
        dashes: str = "-" * (width + 2 if aligned else 3)
        separators.append(dashes[:-1] + ":" if index in numeric else dashes)
    return [line(header), "|" + "|".join(separators) + "|", *(line(row) for row in body)]


def fenced(language: str, text: str) -> list[str]:
    """
        Fenced code block naming only its language.

        Parameters
        ----------
        language : str
            Language name.
        text : str
            Content.

        Returns
        ----------
        list[str]
            The lines.
    """
    return [f"```{language}", *text.rstrip("\n").split("\n"), "```"]


def page(title: str, breadcrumb: list[tuple[str, str | None]], summary: str, sections: list[tuple[str, list[str]]],
         see_also: list[tuple[str, str, str]]) -> str:
    """
        Assemble a page with the anatomy of docs/STYLE.md: title, breadcrumb, summary, contents when there are more
        than 5 sections, sections, See also.

        Parameters
        ----------
        title : str
            Title text.
        breadcrumb : list[tuple[str, str | None]]
            (label, link) items; the last one has no link.
        summary : str
            One or two sentences.
        sections : list[tuple[str, list[str]]]
            (heading, body lines).
        see_also : list[tuple[str, str, str]]
            (label, link, why).

        Returns
        ----------
        str
            The page.
    """
    crumbs: str = BREADCRUMB_SEPARATOR.join(f"[{label}]({link})" if link else label for label, link in breadcrumb)
    lines: list[str] = [GENERATED_MARKER, "", f"# {title}", "", crumbs, "", *wrap(summary), ""]
    all_sections: list[tuple[str, list[str]]] = [
        *sections,
        ("See also", [f"- [{label}]({link}): {why}" for label, link, why in see_also]),
    ]
    if len(all_sections) > 5:
        lines.extend(["## Contents", ""])
        lines.extend(f"- [{heading}](#{anchor(heading)})" for heading, _ in all_sections)
        lines.append("")
    for heading, body in all_sections:
        lines.extend([f"## {heading}", "", *body])
        if body and body[-1] != "":
            lines.append("")
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines) + "\n"
