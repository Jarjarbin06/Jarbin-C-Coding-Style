import io
import tempfile
from pathlib import Path
from types import MappingProxyType

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.constants import CONFIG_FILE_NAME, IGNORED_SUPPRESSION_CODE, INVALID_SUPPRESSION_CODE, PROJECT_DIRECTORY_NAME, UNUSED_SUPPRESSION_CODE
from sources.diagnostics.model import Diagnostic
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.engine.outcome import counts_toward_failure
from sources.enums import SeverityLevel
from sources.services import Services
from tests.JT.helpers import suite_exit_code


# Epitech header of the sample files.
HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** demo\n** File description:\n** demo\n*/\n\n"


def _check(files: dict[str, str], ini: str = "", **options: object) -> CheckReport:
    """
        Check a temporary project without cache nor addons.

        Parameters
        ----------
        files : dict[str, str]
            Relative path -> content.
        ini : str
            Content of `.JCCS/jccs.ini` ("" for none).
        **options : object
            `CheckOptions` fields.

        Returns
        ----------
        CheckReport
            The report.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / ".git").mkdir()
        for path, content in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(content, encoding="utf-8")
        if ini:
            (root / PROJECT_DIRECTORY_NAME).mkdir(exist_ok=True)
            (root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).write_text(ini, encoding="utf-8")
        services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), root, addon_candidates=())
        return check_project(root, CheckOptions(use_cache=False, services=services, parallel=1, **options))  # type: ignore[arg-type]


def _codes(report: CheckReport, suppressed: bool | None = None) -> list[str]:
    """
        Display codes of a report's diagnostics, in order.

        Parameters
        ----------
        report : CheckReport
            The report.
        suppressed : bool | None
            True: only suppressed ones; False: only unsuppressed ones; None: all.

        Returns
        ----------
        list[str]
            `code@line` items.
    """
    return [f"{item.code}@{item.location.line}" for item in sorted((*report.result.diagnostics, *report.result.suppressed), key=Diagnostic.sort_key)
            if suppressed is None or (item.suppressed is not None) == suppressed]


def _main(body: str) -> dict[str, str]:
    """
        A project with one `main.c` holding a function with the given body lines.

        Parameters
        ----------
        body : str
            Lines of the function body (8 lines of header and signature before them).

        Returns
        ----------
        dict[str, str]
            The files.
    """
    return {"main.c": HEADER + "int main(void)\n{\n" + body + "    return 0;\n}\n"}


# ---------------------------------------------------------------------------
# Suppression
# ---------------------------------------------------------------------------

def JT_suppression_marks_and_never_counts() -> None:
    """
        A directive marks the finding it covers as suppressed (form, scope, line, reason); a suppressed finding stays
        in the results and never counts toward failure.

        Returns
        ----------
        None
            Nothing.
    """
    report: CheckReport = _check(_main("    int value = 1+2; // jccs: ignore[C-L3] -- aligned\n"))
    marked: list[Diagnostic] = [item for item in report.result.suppressed if item.code == "C-L3"]
    Assertion.eq(len(marked), 1, "the finding left the results")
    Assertion("C-L3" not in [item.code for item in report.result.diagnostics], "a suppressed finding is among the shown ones")
    Assertion(marked[0].suppressed is not None, "the finding was not suppressed")
    if marked[0].suppressed is not None:
        Assertion.eq((marked[0].suppressed.form, marked[0].suppressed.scope, marked[0].suppressed.line, marked[0].suppressed.reason),
                     ("jccs", "line", 10, "aligned"), "invalid suppression record")
    Assertion(not counts_toward_failure(marked[0], SeverityLevel.INFO, True), "a suppressed finding counts")


def JT_suppression_check_selector_and_scopes() -> None:
    """
        A `code:check` selector names one check only; next-line and block scopes cover their lines.

        Returns
        ----------
        None
            Nothing.
    """
    report: CheckReport = _check(_main(
        "    // jccs: ignore-next[C-V1:snake_case]\n"
        "    int myValue = 1;\n"
        "    /* jccs: ignore-begin[C-L3] */\n"
        "    int a = 1+2;\n"
        "    int b = 3+4;\n"
        "    /* jccs: ignore-end[C-L3] */\n"
        "    int c = 5+6;\n"
    ))
    Assertion.eq(_codes(report, True), ["C-V1@11", "C-L3@13", "C-L3@14"], "invalid suppressed findings")
    Assertion("C-L3@16" in _codes(report, False), "a line after the block was suppressed")


def JT_suppression_unused_and_inactive() -> None:
    """
        A selector of an active rule that matches nothing is `jccs/unused-suppression` at the selector, `info` by
        default; a known rule that is not active in the run is silent.

        Returns
        ----------
        None
            Nothing.
    """
    report: CheckReport = _check(_main("    int value = 1; // jccs: ignore[C-L3, jccs:linux/functions/line_length]\n"))
    unused: list[Diagnostic] = [item for item in report.result.diagnostics if item.rule_id == UNUSED_SUPPRESSION_CODE]
    Assertion.eq([(item.location.line, item.location.column, item.severity) for item in unused], [(10, 36, SeverityLevel.INFO)], "invalid unused report")
    off: CheckReport = _check(_main("    int value = 1; // jccs: ignore[C-L3]\n"), "[jccs]\nversion = 4\n\n[suppressions]\nunused = off\n")
    Assertion(UNUSED_SUPPRESSION_CODE not in [item.rule_id for item in off.result.diagnostics], "unused = off still reports")


def JT_suppression_invalid_selectors() -> None:
    """
        Unknown selectors, internal codes and rules of another language are `jccs/invalid-suppression`, and the
        directive is not honoured (never more than a valid directive would).

        Returns
        ----------
        None
            Nothing.
    """
    report: CheckReport = _check(_main("    int value = 1+2; // jccs: ignore[C-L3, C-ZZ9]\n    int x = 1+2; // jccs: ignore[jccs/syntax-error]\n"))
    invalid: list[str] = [item.message for item in report.result.diagnostics if item.rule_id == INVALID_SUPPRESSION_CODE]
    Assertion(any(message.startswith("unknown rule 'C-ZZ9'") for message in invalid), "an unknown selector was accepted")
    Assertion(any("internal code" in message for message in invalid), "an internal code was accepted")
    Assertion.eq(_codes(report, True), [], "a directive with an invalid selector suppressed a finding")


def JT_suppression_policies() -> None:
    """
        `forbid` honours no directive and reports each as ignored (never counted); `require-reason` refuses a
        directive without a reason; `--no-suppressions` honours none and reports nothing.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = _main("    int value = 1+2; // jccs: ignore[C-L3]\n")
    forbid: CheckReport = _check(files, "[jccs]\nversion = 4\n\n[suppressions]\npolicy = forbid\n")
    Assertion.eq(_codes(forbid, True), [], "forbid honoured a directive")
    ignored: list[Diagnostic] = [item for item in forbid.result.diagnostics if item.rule_id == IGNORED_SUPPRESSION_CODE]
    Assertion.eq(len(ignored), 1, "forbid did not report the directive")
    Assertion(not counts_toward_failure(ignored[0], SeverityLevel.INFO, True), "an ignored directive counts")
    reason: CheckReport = _check(files, "[jccs]\nversion = 4\n\n[suppressions]\npolicy = require-reason\n")
    Assertion.eq(_codes(reason, True), [], "require-reason honoured a directive without reason")
    Assertion(INVALID_SUPPRESSION_CODE in [item.rule_id for item in reason.result.diagnostics], "a missing reason was not reported")
    audit: CheckReport = _check(files, no_suppressions=True)
    Assertion.eq(_codes(audit, True), [], "--no-suppressions honoured a directive")
    Assertion(not any(item.rule_id.endswith("-suppression") for item in audit.result.diagnostics), "--no-suppressions emitted hygiene")


def JT_suppression_rule_not_suppressible() -> None:
    """
        `[rule:<id>] suppressible = false` keeps the rule from being suppressed, and the directive is invalid.

        Returns
        ----------
        None
            Nothing.
    """
    report: CheckReport = _check(_main("    int value = 1+2; // jccs: ignore[C-L3]\n"), "[jccs]\nversion = 4\n\n[rule:C-L3]\nsuppressible = false\n")
    Assertion.eq(_codes(report, True), [], "a non-suppressible rule was suppressed")
    Assertion(INVALID_SUPPRESSION_CODE in [item.rule_id for item in report.result.diagnostics], "the directive was not reported")


def JT_suppression_section_needs_schema_4() -> None:
    """
        `[suppressions]` needs `[jccs] version = 4`.

        Returns
        ----------
        None
            Nothing.
    """
    try:
        _check(_main(""), "[jccs]\nversion = 3\n\n[suppressions]\npolicy = forbid\n")
    except Exception as error:  # noqa: BLE001 - the configuration error is the expected outcome
        Assertion("[suppressions] needs the configuration schema 4" in str(error), f"unexpected error: {error}")
        return
    Assertion(False, "[suppressions] was accepted with schema 3")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/diagnostics/suppression.py.
JTT_JCCS_ENGINE_Suppressions: JarTest = JarTest()
JTT_JCCS_ENGINE_Suppressions.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Suppressions.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Suppressions))
