import io
import os
import tempfile
from pathlib import Path
from types import MappingProxyType

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.cache.codec import decode_directives, encode_directives
from sources.constants import CONFIG_FILE_NAME, IGNORED_SUPPRESSION_CODE, INVALID_SUPPRESSION_CODE, PROJECT_DIRECTORY_NAME, UNUSED_SUPPRESSION_CODE
from sources.diagnostics import suppression
from sources.diagnostics.directives import DirectiveFile
from sources.diagnostics.model import Diagnostic
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.engine.outcome import counts_toward_failure
from sources.enums import SeverityLevel
from sources.errors.internal import CacheCodecError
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
        settings: dict[str, object] = {"parallel": 1, **options}
        return check_project(root, CheckOptions(use_cache=False, services=services, **settings))  # type: ignore[arg-type]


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


def _cached_runs(files: dict[str, str], inis: list[str]) -> list[tuple[list[str], int]]:
    """
        Check one temporary project several times with the result cache, one run per configuration, counting the
        files whose directives were read from their text in each run.

        Parameters
        ----------
        files : dict[str, str]
            Relative path -> content.
        inis : list[str]
            Content of `.JCCS/jccs.ini` of each run, in order.

        Returns
        ----------
        list[tuple[list[str], int]]
            For each run: `code@line` of every diagnostic with `suppressed` marked by `~`, and the files read.
    """
    original = suppression.read_directives
    reads: list[str] = []

    def counting(source: object, *arguments: object) -> DirectiveFile:
        reads.append(getattr(source, "path", ""))
        return original(source, *arguments)  # type: ignore[arg-type]

    results: list[tuple[list[str], int]] = []
    suppression.read_directives = counting  # type: ignore[assignment]
    try:
        with tempfile.TemporaryDirectory() as directory:
            root: Path = Path(directory).resolve()
            (root / ".git").mkdir()
            for path, content in files.items():
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(content, encoding="utf-8")
            for ini in inis:
                (root / PROJECT_DIRECTORY_NAME).mkdir(exist_ok=True)
                (root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).write_text(ini, encoding="utf-8")
                reads.clear()
                services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), root, addon_candidates=())
                report: CheckReport = check_project(root, CheckOptions(use_cache=True, services=services, parallel=1))
                items: list[str] = [f"{'~' if item.suppressed is not None else ''}{item.code}@{item.location.line}"
                                    for item in sorted((*report.result.diagnostics, *report.result.suppressed), key=Diagnostic.sort_key)]
                results.append((items, len(reads)))
    finally:
        suppression.read_directives = original  # type: ignore[assignment]
    return results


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


def JT_suppression_directives_cached() -> None:
    """
        A warm run takes the directives of a file from the result cache (IDEAS 1.8): no file is read again for its
        directives, and the run gives the same diagnostics as the cold one. The policy is not part of the cache key:
        a run with `policy = forbid` after them reports the cached directives as not honoured. A file that only names
        `jccs` outside a directive is never read.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = _main("    int value = 1+2; // jccs: ignore[C-L3] -- aligned\n")
    files["other.c"] = HEADER + "/* Checked by jccs and its jccs_api. */\nint other(void);\n"
    allow: str = "[jccs]\nversion = 4\n"
    (cold, cold_reads), (warm, warm_reads), (forbid, forbid_reads) = _cached_runs(files, [allow, allow, allow + "\n[suppressions]\npolicy = forbid\n"])
    Assertion.eq((cold_reads, warm_reads, forbid_reads), (1, 0, 0), "files read for their directives (cold, warm, forbid)")
    Assertion("~C-L3@10" in cold and warm == cold, f"warm run differs: {warm} vs {cold}")
    Assertion("C-L3@10" in forbid and f"{IGNORED_SUPPRESSION_CODE}@10" in forbid, f"forbid after cached runs: {forbid}")


def JT_suppression_directives_read_with_the_checks() -> None:
    """
        The directives of a file are read while its analysis is in memory, during the checks (plan 36, POLISH-02):
        the finishing of the run never analyses a file again for its comments, serial or with worker processes, and
        the results are those of the serial run.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = _main("    int value = 1+2; // jccs: ignore[C-L3] -- aligned\n")
    files.update({f"extra_{index}.c": HEADER + f"int extra_{index}(void)\n{{\n    return 1+{index};\n}}\n" for index in range(3)})
    original = suppression.read_directives
    parent: int = os.getpid()
    reads: list[str] = []

    def counting(source: object, *arguments: object) -> DirectiveFile:
        if os.getpid() == parent:
            reads.append(getattr(source, "path", ""))
        return original(source, *arguments)  # type: ignore[arg-type]

    suppression.read_directives = counting  # type: ignore[assignment]
    try:
        serial: CheckReport = _check(files, parallel=1)
        Assertion.eq(reads, ["main.c"], "serial run: directives read more than once")
        Assertion("main.c" not in serial.project.units.built, "serial run: main.c analysed again for its directives")
        reads.clear()
        pooled: CheckReport = _check(files, parallel=2)
        Assertion.eq((pooled.workers, reads), (2, []), "pool: the parent read the directives the workers had read")
    finally:
        suppression.read_directives = original  # type: ignore[assignment]
    for workers, report in ((1, serial), (2, pooled)):
        Assertion("C-L3@10" in _codes(report, suppressed=True), f"directive not applied with {workers} worker(s)")
    Assertion.eq(_codes(pooled), _codes(serial), "the pool gives other results")


def JT_suppression_directives_codec() -> None:
    """
        The directives of a file go through the cache unchanged: blocks with their end, selectors, reasons, comment
        places, problems and native forms never honoured; damaged data is refused.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.analysis.lexer import tokenize
    from sources.analysis.source import build_source_file
    from sources.analysis.tokens import TRIVIA_KINDS
    from sources.diagnostics.directives import read_directives

    text: str = ("int a; // jccs: ignore[C-L3, C-V1:snake_case] -- legacy\n/* jccs: ignore-begin[C-L3] */\nint b;\n/* jccs: ignore-end[C-L3] */\n"
                 "// jccs: ignore[C-F9 -- broken\n")
    source = build_source_file("a.c", text.encode(), language="c")
    found: DirectiveFile = read_directives(source, tokenize(source.text), frozenset({"comment"}), frozenset(str(kind) for kind in TRIVIA_KINDS), ("//",))
    Assertion(len(found.directives) == 2 and found.directives[1].end is not None and found.problems, f"sample directives: {found}")
    Assertion.eq(decode_directives(encode_directives(found)), found, "directives changed through the cache")
    for damaged in ({"directives": [[1]], "problems": [], "ignored": []}, {"directives": []}, {"directives": [], "problems": [[1]], "ignored": []}):
        try:
            decode_directives(damaged)
        except CacheCodecError:
            continue
        Assertion(False, f"damaged directives accepted: {damaged}")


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
