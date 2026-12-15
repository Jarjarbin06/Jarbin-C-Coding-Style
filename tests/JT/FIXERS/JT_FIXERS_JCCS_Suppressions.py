import io
import tempfile
from pathlib import Path
from types import MappingProxyType

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.analysis.project import build_project_context
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.enums import FixApplicability
from sources.fixers.engine import FixOptions, FixOutcome, _directives_kept, _single_file, fix_project
from sources.fixers.model import Edit, Fix
from sources.fixers.suppression import RemoveUnusedSuppression
from sources.services import Services
from tests.JT.helpers import suite_exit_code


# Epitech header of the sample files.
HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** demo\n** File description:\n** demo\n*/\n\n"

# Safe and unsafe fixes.
EVERY_FIX: FixOptions = FixOptions(frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}))


def _fixed(body: str, options: FixOptions = EVERY_FIX) -> str:
    """
        Check a one-file project (`main.c`: the header, then `body`) and fix it in memory.

        Parameters
        ----------
        body : str
            Text after the header.
        options : FixOptions
            Fixes applied.

        Returns
        ----------
        str
            The fixed text, without the header.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / ".git").mkdir()
        (root / "main.c").write_text(HEADER + body, encoding="utf-8")
        services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), root, addon_candidates=())
        report: CheckReport = check_project(root, CheckOptions(use_cache=False, services=services, parallel=1))
        outcome: FixOutcome = fix_project(report.plan, {"main.c": (HEADER + body).encode()}, targets=("main.c",), options=options)
        return outcome.contents["main.c"].decode()[len(HEADER):]


# ---------------------------------------------------------------------------
# Suppressed findings
# ---------------------------------------------------------------------------

def JT_fix_never_on_suppressed() -> None:
    """
        A fix never runs on a suppressed finding (plan 25, section 7.5): the suppressed `1+2` keeps its spacing,
        the same finding on another line is fixed.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: str = _fixed("int main(void)\n{\n    int a = 1+2; // jccs: ignore[C-L3] -- aligned\n    int b = 3+4;\n\n    return a + b;\n}\n")
    Assertion("int a = 1+2; // jccs: ignore[C-L3] -- aligned" in fixed, "a suppressed finding was fixed")
    Assertion("int b = 3 + 4;" in fixed, "an unsuppressed finding was not fixed")


# ---------------------------------------------------------------------------
# Unused directives (section 9.4)
# ---------------------------------------------------------------------------

def JT_unused_directive_fixer_cases() -> None:
    """
        The unused-directive fixer removes the unused selectors and keeps the reason, removes an own-line directive
        with its line and a trailing one with the spaces before it.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: str = _fixed("// jccs: ignore-next[C-V1] -- legacy\nint helper(void);\n\nint main(void)\n{\n    int value = 1+2; // jccs: ignore[C-L3, C-V1] -- aligned\n"
                        "    int other = 3; // jccs: ignore[C-L3]\n\n    return value + other;\n}\n")
    Assertion(not fixed.startswith("// jccs"), "the own-line directive was kept")
    Assertion("int value = 1+2; // jccs: ignore[C-L3] -- aligned\n" in fixed, "the unused selector was not removed alone")
    Assertion("    int other = 3;\n" in fixed, "the trailing directive was not removed with its spaces")


def JT_unused_directive_fixer_blocks() -> None:
    """
        An unused block selector leaves both its `ignore-begin` and its `ignore-end`; a block left without selector
        goes with both comments.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: str = _fixed("int main(void)\n{\n    /* jccs: ignore-begin[C-L3, C-V1] */\n    int a = 1+2;\n    /* jccs: ignore-end[C-V1, C-L3] */\n\n    return a;\n}\n")
    Assertion("/* jccs: ignore-begin[C-L3] */" in fixed and "/* jccs: ignore-end[C-L3] */" in fixed, f"the block selectors were not removed:\n{fixed}")
    gone: str = _fixed("int main(void)\n{\n    /* jccs: ignore-begin[C-V1] */\n    int a = 1;\n    /* jccs: ignore-end[C-V1] */\n\n    return a;\n}\n")
    Assertion("jccs" not in gone, f"an unused block was kept:\n{gone}")


def JT_unused_directive_fixer_is_unsafe() -> None:
    """
        `--fix` alone never removes a directive; a block comment that holds other text gets no fix.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "int main(void)\n{\n    int a = 1; // jccs: ignore[C-L3]\n\n    return a;\n}\n"
    Assertion("// jccs: ignore[C-L3]" in _fixed(body, FixOptions()), "a safe-only run removed a directive")
    other: str = "/*\n** note\n** jccs: ignore-next[C-V1]\n*/\nint main(void);\n"
    Assertion("jccs: ignore-next[C-V1]" in _fixed(other), "a block comment with other text was edited")


def JT_fixer_proposes_planned_edits() -> None:
    """
        The fixer turns the planned `[start, end, replacement]` edits into edits, sorted, and refuses a malformed or
        out-of-file plan.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.analysis.source import build_source_file
    from sources.fixers.model import FixContext
    source = build_source_file("a.c", b"x; // jccs: ignore[C-L3]\n", language="c")
    fixer: RemoveUnusedSuppression = RemoveUnusedSuppression()

    def context(edits: object) -> FixContext:
        diagnostic: Diagnostic = Diagnostic("jccs/unused-suppression", None, "jccs/unused-suppression", __import__("sources.enums", fromlist=["SeverityLevel"]).SeverityLevel.INFO,
                                            "", Location("a.c", 1, 20), data=MappingProxyType({"edits": edits}))
        return FixContext(source, None, diagnostic, MappingProxyType({}), ".")

    Assertion.eq(fixer.propose(context([[2, 24, ""]])), (Edit(2, 24, ""),), "the planned edit was not proposed")
    Assertion.eq(fixer.propose(context([[2, 99, ""]])), (), "an edit out of the file was proposed")
    Assertion.eq(fixer.propose(context("bad")), (), "a malformed plan was proposed")


# ---------------------------------------------------------------------------
# Directive guard (section 7.5)
# ---------------------------------------------------------------------------

def JT_fix_changing_a_directive_is_rejected() -> None:
    """
        A safe fix that changes a directive (selector or reason) is rejected; an unsafe fix may change the reason
        only; moving a directive to another line is accepted.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "int a; // jccs: ignore[C-L3] -- old\n"
    project = build_project_context({"a.c": text.encode()})

    def check(new: str, applicability: FixApplicability) -> str | None:
        before = _single_file(project, "a.c", text.encode())
        after = _single_file(project, "a.c", new.encode())
        fix: Fix = Fix("a.c", "r", None, "fix_spacing", "", (Edit(0, 0, ""),), applicability, None)  # type: ignore[arg-type]
        return _directives_kept(before, after, "a.c", (fix,))

    Assertion(check("int a; // jccs: ignore[C-V1] -- old\n", FixApplicability.SAFE) is not None, "a changed selector was accepted")
    Assertion(check("int a; // jccs: ignore[C-L3] -- new\n", FixApplicability.SAFE) is not None, "a safe fix changed a reason")
    Assertion(check("int a; // jccs: ignore[C-L3] -- new\n", FixApplicability.UNSAFE) is None, "an unsafe fix may change a reason")
    Assertion(check("\nint a; // jccs: ignore[C-L3] -- old\n", FixApplicability.SAFE) is None, "a moved directive was refused")
    Assertion(check("int a; //jccs: ignore[C-L3] -- old\n", FixApplicability.SAFE) is None, "a comment spacing change was refused")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the fixes and inline suppression (plan 25, sections 7.5 and 9.4).
JTT_JCCS_FIXERS_Suppressions: JarTest = JarTest()
JTT_JCCS_FIXERS_Suppressions.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Suppressions.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Suppressions))
