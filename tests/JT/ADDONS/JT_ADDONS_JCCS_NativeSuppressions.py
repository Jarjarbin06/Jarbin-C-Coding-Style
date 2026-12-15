import dataclasses
import io
import tempfile
from pathlib import Path
from types import MappingProxyType

from jarbin_toolkit_jartest import Assertion, JarTest

from jccs_api import NativeExample, NativePosition, NativeScope, NativeSuppression
from jccs_api._rulesets import addon_set, package_catalog
from jccs_api.addon import Addon, Language
from jccs_api.testing import _run_config, _write_project
from sources.addons.selftest import _native_cases
from sources.constants import IGNORED_SUPPRESSION_CODE, INVALID_SUPPRESSION_CODE, STATUS_FAILED, STATUS_PASSED, UNUSED_SUPPRESSION_CODE
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.errors.addons import AddonLoadError
from sources.errors.config import ProjectConfigError
from sources.services import Services
from tests.JT.helpers import suite_exit_code
from tests.JT.LANG.demo_addon.addon import ADDON as DEMO


# Native forms of the test tool `demolint` (plan 25, section 6.2): a next-line form first, so that the line form
# (`disable` not followed by `-`) never reads it.
DEMOLINT: tuple[NativeSuppression, ...] = (
    NativeSuppression("demolint", "demolint", r"#\s*demolint:\s*disable-next(?:=(?P<names>[\w,-]+))?", scope=NativeScope.NEXT_LINE,
                      names={"bad-name": "DEMO-N1"}),
    NativeSuppression("demolint", "demolint", r"#\s*demolint:\s*disable(?!-)(?:=(?P<names>[\w,-]+))?", names={"bad-name": "DEMO-N1"}),
)

# The demo addon with the `demolint` forms.
NATIVE_DEMO: Addon = dataclasses.replace(DEMO, languages=(dataclasses.replace(DEMO.languages[0], native_suppressions=DEMOLINT),))


def _check(text: str, config: str = "") -> CheckReport:
    """
        Check one demo file with the demo addon and its native forms (no cache).

        Parameters
        ----------
        text : str
            Content of `main.demo`.
        config : str
            Extra `.JCCS/jccs.ini` text.

        Returns
        ----------
        CheckReport
            The report.
    """
    with tempfile.TemporaryDirectory(prefix="jccs-native-") as directory:
        root: Path = Path(directory).resolve()
        _write_project(root, {"main.demo": text}, _run_config(config, (NATIVE_DEMO,), None))
        candidates: tuple[object, ...] = tuple(addon.candidate for addon in addon_set((NATIVE_DEMO,)))
        services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), root, addon_candidates=candidates)
        return check_project(root, CheckOptions(use_cache=False, create_project_directory=False, services=services, parallel=1))


def _forms(report: CheckReport) -> list[str]:
    """
        `form@line` of every suppressed diagnostic.

        Parameters
        ----------
        report : CheckReport
            The report.

        Returns
        ----------
        list[str]
            The items, in order.
    """
    return [f"{item.suppressed.form}@{item.location.line}" for item in report.result.suppressed if item.suppressed is not None]


def _codes(report: CheckReport) -> list[str]:
    """
        Rule IDs of the shown diagnostics.

        Parameters
        ----------
        report : CheckReport
            The report.

        Returns
        ----------
        list[str]
            The rule IDs.
    """
    return [item.rule_id for item in report.result.diagnostics]


# ---------------------------------------------------------------------------
# Native forms
# ---------------------------------------------------------------------------

def JT_native_form_line_and_next_line() -> None:
    """
        A native line form suppresses its line through the `names` table of the form; a next-line form covers the
        very next line; the JCCS form works in an addon language too.

        Returns
        ----------
        None
            Nothing.
    """
    report: CheckReport = _check("fn Greet(Name)  # demolint: disable=bad-name\nend\n# demolint: disable-next=DEMO-N1\nfn Other(x)\nend\n"
                                 "fn Third(y)  # jccs: ignore[DEMO-N1] -- legacy\nend\n")
    Assertion.eq(_forms(report), ["demolint@1", "demolint@1", "demolint@4", "jccs@6"], "invalid native suppressions")


def JT_native_form_foreign_and_bare() -> None:
    """
        A name no rule of the language matches belongs to the other tool and is skipped silently (never invalid nor
        unused); a bare form is recognised and reported as `jccs/ignored-suppression`.

        Returns
        ----------
        None
            Nothing.
    """
    report: CheckReport = _check("fn Greet(name)  # demolint: disable=unknown-check\nend\nfn Other(x)  # demolint: disable\nend\n")
    Assertion.eq(_forms(report), [], "a foreign name suppressed something")
    codes: list[str] = _codes(report)
    Assertion(INVALID_SUPPRESSION_CODE not in codes and UNUSED_SUPPRESSION_CODE not in codes, "a native form was reported invalid or unused")
    Assertion.eq(codes.count(IGNORED_SUPPRESSION_CODE), 1, "the bare form was not reported once")


def JT_native_tool_selection() -> None:
    """
        `[suppressions] native = none` makes native comments plain comments (nothing honoured, nothing reported);
        an unknown tool name is a configuration error; `require-reason` ignores native forms.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "fn Greet(Name)  # demolint: disable=bad-name\nend\nfn Other(x)  # demolint: disable\nend\n"
    none: CheckReport = _check(text, "[jccs]\nversion = 4\n\n[suppressions]\nnative = none\n")
    Assertion.eq((_forms(none), _codes(none).count(IGNORED_SUPPRESSION_CODE)), ([], 0), "native = none still reads the tool")
    reason: CheckReport = _check(text, "[jccs]\nversion = 4\n\n[suppressions]\npolicy = require-reason\n")
    Assertion.eq(_forms(reason), [], "require-reason honoured a native form")
    try:
        _check(text, "[jccs]\nversion = 4\n\n[suppressions]\nnative = demolnt\n")
    except ProjectConfigError as error:
        Assertion("unknown tool(s): demolnt" in str(error) and "demolint" in str(error), f"unexpected error: {error}")
    else:
        Assertion(False, "an unknown tool was accepted")


def JT_native_form_declaration_checked() -> None:
    """
        A native form is checked when the manifest loads: a pattern without the `names` group, an invalid scope, a
        separator that matches an empty string or does not compile, and forms without `comment_syntax` are refused.

        Returns
        ----------
        None
            Nothing.
    """
    for build in (lambda: NativeSuppression("x", "x", r"x"), lambda: NativeSuppression("x", "x", r"x(?P<names>.*)", scope="nowhere"),
                  lambda: NativeSuppression("X Tool", "x", r"x(?P<names>.*)"), lambda: NativeSuppression("x", "x", r"x(?P<names>.*)", separator=r",*"),
                  lambda: NativeSuppression("x", "x", r"x(?P<names>.*)", separator="(")):
        try:
            build()
        except AddonLoadError:
            continue
        Assertion(False, "an invalid native form was accepted")
    try:
        Language("demo2", {"source": ("*.d2",)}, frontend=object(), native_suppressions=DEMOLINT)
    except AddonLoadError:
        return
    Assertion(False, "native forms without comment_syntax were accepted")


def JT_native_header_forms() -> None:
    """
        A BEGIN form with `header_file` covers the whole file when it is never closed in the header, and is reported
        not honoured after the code; a HEADER form after the code falls through to the next form that matches.

        Returns
        ----------
        None
            Nothing.
    """
    forms: tuple[NativeSuppression, ...] = (
        NativeSuppression("demolint", "demolint", r"#\s*demolint:\s*off(?:=(?P<names>[\w,-]+))?", scope=NativeScope.BEGIN, header_file=True),
        NativeSuppression("demolint", "demolint", r"#\s*demolint:\s*file=(?P<names>[\w,-]+)", scope=NativeScope.FILE, position=NativePosition.HEADER),
        NativeSuppression("demolint", "demolint", r"#\s*demolint:\s*file=(?P<names>[\w,-]+)"),
    )
    addon: Addon = dataclasses.replace(DEMO, languages=(dataclasses.replace(DEMO.languages[0], native_suppressions=forms),))
    with tempfile.TemporaryDirectory(prefix="jccs-native-") as directory:
        root: Path = Path(directory).resolve()
        _write_project(root, {"a.demo": "# demolint: off=DEMO-N1\nfn Greet(Name)\nend\n",
                              "b.demo": "fn ok(x)\nend\n# demolint: off=DEMO-N1\nfn Bad(Y)\nend\n",
                              "c.demo": "fn ok(x)\nend\nfn Bad(Y)  # demolint: file=DEMO-N1\nend\n"}, _run_config("", (addon,), None))
        candidates: tuple[object, ...] = tuple(item.candidate for item in addon_set((addon,)))
        services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), root, addon_candidates=candidates)
        report: CheckReport = check_project(root, CheckOptions(use_cache=False, create_project_directory=False, services=services, parallel=1))
    suppressed: list[str] = [f"{item.location.path}@{item.location.line}" for item in report.result.suppressed]
    Assertion.eq(sorted(set(suppressed)), ["a.demo@2", "c.demo@3"], "header block or late header form")
    ignored: list[str] = [item.location.path for item in report.result.diagnostics if item.rule_id == IGNORED_SUPPRESSION_CODE]
    Assertion.eq(ignored, ["b.demo"], "an open block after the code was not reported")


def JT_native_examples_tested() -> None:
    """
        `jccs addons --test` runs one case per example of a native form: it passes when the form is the first that
        reads the comment and its names resolve to the codes given; it fails on other codes, on a comment an earlier
        form reads first, and on a comment no form reads. An example that is not a NativeExample is refused.

        Returns
        ----------
        None
            Nothing.
    """
    forms: tuple[NativeSuppression, ...] = (
        dataclasses.replace(DEMOLINT[0], examples=(NativeExample("# demolint: disable-next=bad-name", ("DEMO-N1",)), NativeExample("# demolint: disable-next"))),
        dataclasses.replace(DEMOLINT[1], examples=(NativeExample("# demolint: disable=bad-name", ("DEMO-N2",)), NativeExample("# demolint: disable-next=DEMO-N1"),
                                                   NativeExample("# lint: off"))),
    )
    addon: Addon = dataclasses.replace(DEMO, languages=(dataclasses.replace(DEMO.languages[0], native_suppressions=forms),))
    cases = _native_cases("addons/demo", addon, package_catalog(addon, addon_set((addon,))))
    results: list[tuple[str, str, str]] = [(case.id, *case.execute()) for case in cases]
    Assertion.eq([(item[0], item[1]) for item in results], [("addons/demo/native/demo/demolint/1", STATUS_PASSED), ("addons/demo/native/demo/demolint/2", STATUS_PASSED),
                                                            ("addons/demo/native/demo/demolint/3", STATUS_FAILED), ("addons/demo/native/demo/demolint/4", STATUS_FAILED),
                                                            ("addons/demo/native/demo/demolint/5", STATUS_FAILED)], "statuses")
    Assertion.eq([item[2] for item in results[2:]], ["'# demolint: disable=bad-name' reads bad-name, so it suppresses DEMO-N1; expected DEMO-N2",
                                                     "'# demolint: disable-next=DEMO-N1' is read by form 1 of demo (demolint, next_line) first",
                                                     "no native form of demo reads '# lint: off'"], "messages")
    try:
        NativeSuppression("x", "x", r"x(?P<names>.*)", examples=("# x",))
    except AddonLoadError:
        return
    Assertion(False, "an example that is not a NativeExample was accepted")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the native suppression forms of addons (plan 25, section 6).
JTT_JCCS_ADDONS_NativeSuppressions: JarTest = JarTest()
JTT_JCCS_ADDONS_NativeSuppressions.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ADDONS_NativeSuppressions.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ADDONS_NativeSuppressions))
