import xml.etree.ElementTree as ElementTree
from itertools import groupby

from sources.constants import INVALID_XML_CHARACTERS, PROGRAM_NAME
from sources.diagnostics.model import Diagnostic
from sources.enums import SeverityLevel
from sources.outputs.json.renderer import shown_diagnostics
from sources.outputs.report import ReportView


# Name of the passing test case of a file without counted findings (plan 08, OUT-07).
CLEAN_CASE: str = "clean"

# Name of the single test case of a file in a summary-only report.
SUMMARY_CASE: str = "summary"

# Prefix of the property naming the set of a language (`ruleset.c`, plan 22, section 7.1).
RULESET_PROPERTY_PREFIX: str = "ruleset."

# Prefix of the property naming the version of an enabled addon (`addon.python`, plan 18, section 10.6).
ADDON_PROPERTY_PREFIX: str = "addon."

# Property of a run whose project enables addons that are disabled (`addons` = `disabled`, plan 18, section 6.1).
ADDONS_PROPERTY: str = "addons"


def _text(value: str) -> str:
    """
        Make text safe for XML 1.0.

        Parameters
        ----------
        value : str
            Raw text.

        Returns
        ----------
        str
            The text with forbidden characters replaced.
    """
    return INVALID_XML_CHARACTERS.sub("�", value)


def _line(view: ReportView, item: Diagnostic) -> str:
    """
        Location line of a diagnostic, in the stable text form.

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.

        Returns
        ----------
        str
            `<path>:<line>:<column>: <severity> [<code>] <message>`.
    """
    location = item.location
    suffix: str = " (to review)" if item.review else ""
    return f"{location.path}:{location.line}:{location.column}: {item.severity.value} [{view.code(item)}] {view.message(item)}{suffix}"


def _skipped_message(item: Diagnostic) -> str:
    """
        `message` of the `<skipped>` element of a suppressed diagnostic (plan 25, section 8).

        Parameters
        ----------
        item : Diagnostic
            The suppressed diagnostic.

        Returns
        ----------
        str
            e.g. "suppressed (jccs line): aligned"; without ": <reason>" when the directive has no reason.
    """
    record = item.suppressed
    if record is None:
        return "suppressed"
    return f"suppressed ({record.form} {record.scope})" + (f": {record.reason}" if record.reason else "")


def _case(view: ReportView, suite: ElementTree.Element, item: Diagnostic) -> tuple[int, int, int]:
    """
        Add the test case of one diagnostic: counted findings fail (fatal ones are errors), suppressed ones are
        skipped (plan 25, section 8), the others pass with the finding recorded as system-out (plan 06, section 3).

        Parameters
        ----------
        view : ReportView
            The report.
        suite : ElementTree.Element
            Test suite of the file.
        item : Diagnostic
            The diagnostic.

        Returns
        ----------
        tuple[int, int, int]
            (failures, errors, skipped) added.
    """
    location = item.location
    case: ElementTree.Element = ElementTree.SubElement(suite, "testcase", {
        "name": _text(f"{view.code(item)} {location.line}:{location.column}"),
        "classname": _text(location.path),
    })
    line: str = _text(_line(view, item))
    if item.suppressed is not None:
        ElementTree.SubElement(case, "skipped", {"message": _text(_skipped_message(item))})
        ElementTree.SubElement(case, "system-out").text = line
        return 0, 0, 1
    if not view.counted(item):
        ElementTree.SubElement(case, "system-out").text = line
        return 0, 0, 0
    tag: str = "error" if item.severity is SeverityLevel.FATAL else "failure"
    ElementTree.SubElement(case, tag, {"type": _text(view.code(item)), "message": _text(view.message(item))}).text = line
    return (0, 1, 0) if tag == "error" else (1, 0, 0)


def render_junit(view: ReportView, *, summary_only: bool) -> str:
    """
        Render the JUnit XML report (plan 08, OUT-07): one test suite per analysed file, one test case per
        diagnostic, and a passing "clean" case for files without any diagnostic. Each suite starts with the
        `ruleset.<language>` properties of the run (plan 22, section 7.1), then one `addon.<name>` property per
        enabled addon, valued with its version, or `addons` = `disabled` when the addons of the project are disabled
        (plan 18, sections 6.1 and 10.6). Suppressed diagnostics are left out, or, with `--show-suppressed`, get one
        skipped test case each (plan 25, section 8).

        Parameters
        ----------
        view : ReportView
            The report.
        summary_only : bool
            Whether each file gets one "summary" case instead of one case per diagnostic.

        Returns
        ----------
        str
            The XML document, with a final newline.
    """
    report = view.report
    by_path: dict[str, list[Diagnostic]] = {
        path: list(items) for path, items in groupby(shown_diagnostics(view), key=lambda item: item.location.path)
    }
    paths: list[str] = sorted(set(report.result.files_analyzed) | set(by_path))
    rulesets: dict[str, str] = view.rulesets()
    addons: dict[str, str] = {entry.name: entry.version for entry in view.addon_entries()}
    disabled: bool = view.addons_disabled
    root: ElementTree.Element = ElementTree.Element("testsuites", {"name": PROGRAM_NAME})
    totals: list[int] = [0, 0, 0, 0]
    for path in paths:
        items: list[Diagnostic] = by_path.get(path, [])
        suite: ElementTree.Element = ElementTree.SubElement(root, "testsuite", {"name": _text(path)})
        if rulesets or addons or disabled:
            properties: ElementTree.Element = ElementTree.SubElement(suite, "properties")
            for language, qualified in rulesets.items():
                ElementTree.SubElement(properties, "property", {"name": f"{RULESET_PROPERTY_PREFIX}{language}", "value": _text(qualified)})
            for name, version in addons.items():
                ElementTree.SubElement(properties, "property", {"name": f"{ADDON_PROPERTY_PREFIX}{name}", "value": _text(version)})
            if disabled:
                ElementTree.SubElement(properties, "property", {"name": ADDONS_PROPERTY, "value": "disabled"})
        tests: int
        failures: int = 0
        errors: int = 0
        skipped: int = 0
        if summary_only:
            tests = 1
            case: ElementTree.Element = ElementTree.SubElement(suite, "testcase", {"name": SUMMARY_CASE, "classname": _text(path)})
            items = [item for item in items if item.suppressed is None]
            counted: list[Diagnostic] = [item for item in items if view.counted(item)]
            if counted:
                fatal: bool = any(item.severity is SeverityLevel.FATAL for item in counted)
                tag: str = "error" if fatal else "failure"
                ElementTree.SubElement(case, tag, {"type": PROGRAM_NAME, "message": f"{len(counted)} finding(s)"})
                failures, errors = (0, 1) if fatal else (1, 0)
        elif not items:
            tests = 1
            ElementTree.SubElement(suite, "testcase", {"name": CLEAN_CASE, "classname": _text(path)})
        else:
            tests = len(items)
            for item in items:
                added: tuple[int, int, int] = _case(view, suite, item)
                failures += added[0]
                errors += added[1]
                skipped += added[2]
        suite.set("tests", str(tests))
        suite.set("failures", str(failures))
        suite.set("errors", str(errors))
        suite.set("skipped", str(skipped))
        totals[0] += tests
        totals[1] += failures
        totals[2] += errors
        totals[3] += skipped
    root.set("tests", str(totals[0]))
    root.set("failures", str(totals[1]))
    root.set("errors", str(totals[2]))
    if totals[3]:
        root.set("skipped", str(totals[3]))
    ElementTree.indent(root, space="  ")
    return ElementTree.tostring(root, encoding="unicode", xml_declaration=True) + "\n"
