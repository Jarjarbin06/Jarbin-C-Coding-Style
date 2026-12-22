import xml.etree.ElementTree as ElementTree
from itertools import groupby

from sources.constants import INVALID_XML_CHARACTERS
from sources.diagnostics.model import Diagnostic
from sources.enums import SeverityLevel
from sources.outputs.report import ReportView


# Checkstyle severity of each JCCS severity (plan 32, TEAM-03).
SEVERITY_BY_LEVEL: dict[SeverityLevel, str] = {
    SeverityLevel.INFO: "info",
    SeverityLevel.MINOR: "warning",
    SeverityLevel.MAJOR: "error",
    SeverityLevel.FATAL: "error",
}

# `version` attribute of the root element: the Checkstyle format readers expect.
CHECKSTYLE_VERSION: str = "4.3"


def _text(value: str) -> str:
    """
        XML-safe text: characters XML 1.0 cannot hold become U+FFFD.

        Parameters
        ----------
        value : str
            Raw text.

        Returns
        ----------
        str
            The text.
    """
    return INVALID_XML_CHARACTERS.sub("�", value)


def render_checkstyle(view: ReportView, *, summary_only: bool) -> str:
    """
        Render the Checkstyle XML report (plan 32, TEAM-03), read by Jenkins Warnings NG and most CI tools: one `file`
        per path, one `error` per shown finding (the review items only when `--min-severity info` shows them).

        Parameters
        ----------
        view : ReportView
            The report.
        summary_only : bool
            Whether the files are left out.

        Returns
        ----------
        str
            The XML document, with a final newline.
    """
    root: ElementTree.Element = ElementTree.Element("checkstyle", {"version": CHECKSTYLE_VERSION})
    items: list[Diagnostic] = [] if summary_only else sorted((*view.findings, *view.review_items), key=lambda item: item.sort_key())
    for path, group in groupby(sorted(items, key=lambda item: item.location.path), key=lambda item: item.location.path):
        element: ElementTree.Element = ElementTree.SubElement(root, "file", {"name": _text(path)})
        for item in sorted(group, key=lambda entry: entry.sort_key()):
            ElementTree.SubElement(element, "error", {
                "line": str(max(item.location.line, 1)),
                "column": str(max(item.location.column, 1)),
                "severity": SEVERITY_BY_LEVEL[item.severity],
                "message": _text(f"{view.code(item)}: {view.message(item)}"),
                "source": _text(item.rule_id),
            })
    ElementTree.indent(root, space="  ")
    return ElementTree.tostring(root, encoding="unicode", xml_declaration=True) + "\n"
