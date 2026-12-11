from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.testing import CheckResult, FixResult, run_check, run_fix
from jccs_sample.addon import ADDON

from ..helpers import suite_exit_code


# Qualified IDs of the rules of the addon.
KEYWORD_CASE: str = "sample:sample/style/keyword_case"
LINE_LENGTH: str = "sample:sample/layout/line_length"
STATEMENT_COUNT: str = "sample:strict/layout/statement_count"
NO_SEMICOLON: str = "sample:sample/style/no_semicolon"
FILE_NAMES: str = "sample:sample/naming/file_names"

# A sample file with two keywords in upper case and a line of 56 columns.
DIRTY: str = "# Greets the world.\nLET name = \"world\"\nPrint name\nprint \"a line that is far too long for the sample style\"\n"


def JT_check_default_set() -> None:
    """
        The default set `sample` reports the keywords and the long line, and asks to review the file name (a
        review item, never counted); the run fails (exit 84).

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check({"hello.smp": DIRTY}, addons=(ADDON,))
    Assertion.eq(result.codes, (f"hello.smp:1:{FILE_NAMES}", f"hello.smp:2:{KEYWORD_CASE}", f"hello.smp:3:{KEYWORD_CASE}", f"hello.smp:4:{LINE_LENGTH}"), "findings")
    Assertion.eq(result.outcome.exit_code, ExitCode.FINDINGS, "exit code")
    clean: CheckResult = run_check({"hello.smp": "let x = 1\nprint x\n"}, addons=(ADDON,))
    Assertion.eq((clean.codes, clean.outcome.exit_code), ((f"hello.smp:1:{FILE_NAMES}",), ExitCode.OK), "clean file")


def JT_check_languages() -> None:
    """
        `languages=("sample",)` checks the sample files only: a C file next to them gives nothing.

        Returns
        ----------
        None
            Nothing.
    """
    result: CheckResult = run_check({"hello.smp": "LET x = 1\n", "main.c": "int main(){return 0;}\n"}, addons=(ADDON,), languages=("sample",))
    Assertion.eq(result.codes, (f"hello.smp:1:{FILE_NAMES}", f"hello.smp:1:{KEYWORD_CASE}"), "findings")


def JT_check_vanilla_primitives() -> None:
    """
        The rules written with vanilla primitives work on sample files: `token_forbid` with the common kind
        `punctuator` finds the semicolons outside comments and strings, `naming` checks the file name, and
        `manual_review` asks one question per file.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "# a; comment\nlet x = \";\";\nprint x;\n"
    result: CheckResult = run_check({"Mixed.smp": text}, addons=(ADDON,), only=(NO_SEMICOLON, FILE_NAMES))
    Assertion.eq(result.codes, (f"Mixed.smp:1:{FILE_NAMES}", f"Mixed.smp:1:{FILE_NAMES}", f"Mixed.smp:2:{NO_SEMICOLON}", f"Mixed.smp:3:{NO_SEMICOLON}"), "findings")
    Assertion.eq(sorted(diagnostic.check_id for diagnostic in result.diagnostics if diagnostic.rule_id == FILE_NAMES), ["meaning", "snake_case"], "checks")
    Assertion.eq([diagnostic.location.column for diagnostic in result.diagnostics if diagnostic.rule_id == NO_SEMICOLON], [12, 8], "columns")
    Assertion.eq(result.outcome.exit_code, ExitCode.FINDINGS, "exit code")


def JT_check_strict_set_and_setting() -> None:
    """
        The `strict` set counts statements against `max_statements` of `[addon:sample]` (default 20).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "".join(f"print {index}\n" for index in range(1, 6))
    strict: str = "[rulesets]\nsample = strict\n"
    Assertion.eq(run_check({"a.smp": text}, strict, addons=(ADDON,)).codes, (), "5 statements, limit 20")
    limited: CheckResult = run_check({"a.smp": text}, strict + "\n[addon:sample]\nmax_statements = 3\n", addons=(ADDON,))
    Assertion.eq(limited.codes, (f"a.smp:4:{STATEMENT_COUNT}",), "limit 3")
    Assertion.eq(limited.diagnostics[0].message, "SMS-L1: 5 statements in the file (max 3)", "message")


def JT_fix_keywords() -> None:
    """
        `run_fix` writes the keywords in lower case and leaves the long line (it has no fix) and the review item.

        Returns
        ----------
        None
            Nothing.
    """
    result: FixResult = run_fix({"hello.smp": DIRTY}, addons=(ADDON,))
    Assertion.eq(result.files["hello.smp"], DIRTY.replace("LET", "let").replace("Print", "print"), "fixed text")
    Assertion.eq([fix.kind for fix in result.applied], ["lowercase_keyword", "lowercase_keyword"], "applied")
    Assertion.eq([diagnostic.rule_id for diagnostic in result.diagnostics], [FILE_NAMES, LINE_LENGTH], "left")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory runs of `jccs check` with the sample addon.
JTT_SAMPLE_RUNS_Check: JarTest = JarTest()
JTT_SAMPLE_RUNS_Check.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_SAMPLE_RUNS_Check.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_SAMPLE_RUNS_Check))
