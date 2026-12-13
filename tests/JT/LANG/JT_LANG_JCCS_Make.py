import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import CONFIG_FILE_NAME, PROJECT_DIRECTORY_NAME
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.outputs.report import ReportView, multi_check_rules
from sources.rules.catalog import RuleCatalog, SelectedRule
from tests.JT.helpers import suite_exit_code


# Catalog of the built-in rules, loaded once.
CATALOG: RuleCatalog = RuleCatalog.load()

# Makefile without the standard header, with a line of 81 columns (tab = 4): C-G1 at 1:1, C-F3 at 2:78.
MAKEFILE: str = "all:\n\tcc -Wall -Wextra -Werror -o program main.c tools.c parser.c lexer.c printer.c\n"

# `.mk` file with an incomplete header: C-G1 at 1:1.
RULES_MK: str = "##\n## EPITECH PROJECT, 2026\n## demo\n##\nX = 1\n"

# C file with the standard header and nothing to report for C-G1 or C-F3.
MAIN_C: str = "/*\n** EPITECH PROJECT, 2026\n** demo\n** File description:\n** Entry point.\n*/\n\nint main(void)\n{\n    return 0;\n}\n"

# C file without the standard header: C-G1 (check c_header) at 1:1.
BARE_C: str = "int helper(void)\n{\n    return 0;\n}\n"


def _project(directory: Path, config: str = "") -> Path:
    """
        A project with a Makefile, a `.mk` file, two C files and a `jccs.ini` (schema 3, no cache, no history).

        Parameters
        ----------
        directory : Path
            Project root (created).
        config : str
            Sections added after `[jccs]`.

        Returns
        ----------
        Path
            The root.
    """
    (directory / "src").mkdir(parents=True)
    (directory / "Makefile").write_text(MAKEFILE, encoding="utf-8")
    (directory / "lib.mk").write_text(RULES_MK, encoding="utf-8")
    (directory / "src" / "main.c").write_text(MAIN_C, encoding="utf-8")
    (directory / "src" / "bare.c").write_text(BARE_C, encoding="utf-8")
    (directory / PROJECT_DIRECTORY_NAME).mkdir()
    (directory / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).write_text("[jccs]\nversion = 3\ncache = false\nhistory = false\n" + config, encoding="utf-8")
    return directory


def _makefile_findings(report: CheckReport) -> set[tuple[str, int, int, str, str]]:
    """
        Findings of the Makefiles of a run.

        Parameters
        ----------
        report : CheckReport
            The run.

        Returns
        ----------
        set[tuple[str, int, int, str, str]]
            (path, line, column, code, rule ID) of every finding in `Makefile` and `lib.mk`.
    """
    return {(item.location.path, item.location.line, item.location.column, item.code, item.rule_id) for item in report.result.diagnostics if item.location.path in ("Makefile", "lib.mk") and not item.review}


# Findings of the make set on the sample project.
MAKE_FINDINGS: set[tuple[str, int, int, str, str]] = {
    ("Makefile", 1, 1, "C-G1", "jccs:make/global_scope/file_header"),
    ("Makefile", 2, 78, "C-F3", "jccs:make/functions/number_of_columns"),
    ("lib.mk", 1, 1, "C-G1", "jccs:make/global_scope/file_header"),
}


# ---------------------------------------------------------------------------
# The make set
# ---------------------------------------------------------------------------

def JT_make_set_rules() -> None:
    """
        `jccs:make` (language make, prefix `C-`, default, follows `c=epitech`) holds C-G1 (`makefile_header`), C-F3
        (`columns`) and C-G6 (`carriage_return`, safe fix, plan 28 V-60) for Makefiles; the epitech C-G1 and C-F3 apply
        to C files only.

        Returns
        ----------
        None
            Nothing.
    """
    ruleset = CATALOG.rulesets.rulesets["jccs:make"]
    Assertion.eq((ruleset.language, ruleset.code_prefix, ruleset.default, ruleset.follows), ("make", "C-", True, ("c", "epitech")), "make set")
    header = CATALOG.rules["jccs:make/global_scope/file_header"]
    columns = CATALOG.rules["jccs:make/functions/number_of_columns"]
    Assertion.eq((header.code, header.language, header.applies_to, [check.id for check in header.checks]), ("C-G1", "make", frozenset({"make"}), ["makefile_header"]), "make C-G1")
    Assertion.eq((columns.code, columns.language, columns.applies_to, [check.id for check in columns.checks]), ("C-F3", "make", frozenset({"make"}), ["columns"]), "make C-F3")
    endings = CATALOG.rules["jccs:make/global_scope/line_endings"]
    Assertion.eq((endings.code, endings.language, [(check.id, check.fix.value, check.fix_kind) for check in endings.checks]),
                 ("C-G6", "make", [("carriage_return", "safe", "normalize_line_endings")]), "make C-G6")
    for rule_id in ("jccs:epitech/global_scope/file_header", "jccs:epitech/functions/number_of_columns"):
        Assertion.eq(CATALOG.rules[rule_id].applies_to, frozenset({"c", "h"}), f"{rule_id} applies to Makefiles")
    Assertion.eq([check.id for check in CATALOG.rules["jccs:epitech/global_scope/file_header"].checks], ["c_header"], "epitech C-G1 checks")


def JT_make_selectors() -> None:
    """
        A code shared by C and Make selects both rules; `<code>:<check>` selects the check in every rule that has it
        (`C-F3:columns` gives both, `C-G1:makefile_header` the make rule only); the make rules show `<code>:<check>`
        when the code names several checks, as in 2.2.0 (`C-G1:c_header`, `C-G1:makefile_header`, but `C-F3`).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(CATALOG.resolve("C-F3"), (SelectedRule("jccs:epitech/functions/number_of_columns"), SelectedRule("jccs:make/functions/number_of_columns")), "C-F3")
    Assertion.eq(
        CATALOG.resolve("C-F3:columns"),
        (SelectedRule("jccs:epitech/functions/number_of_columns", "columns"), SelectedRule("jccs:make/functions/number_of_columns", "columns")), "C-F3:columns",
    )
    Assertion.eq(CATALOG.resolve("C-G1:makefile_header"), (SelectedRule("jccs:make/global_scope/file_header", "makefile_header"),), "C-G1:makefile_header")
    Assertion.eq(CATALOG.resolve("jccs:make/*"), (SelectedRule("jccs:make/functions/number_of_columns"), SelectedRule("jccs:make/global_scope/file_header"),
                                                  SelectedRule("jccs:make/global_scope/line_endings")), "make set group")
    multi: frozenset[str] = multi_check_rules(CATALOG.rules.values())
    Assertion({"jccs:epitech/global_scope/file_header", "jccs:make/global_scope/file_header"} <= multi, "C-G1 shown without its check")
    Assertion(not {"jccs:epitech/functions/number_of_columns", "jccs:make/functions/number_of_columns"} & multi, "C-F3 shown with its check")


def JT_makefiles_checked_by_default() -> None:
    """
        With the default sets, Makefiles and `.mk` files get C-G1 and C-F3 from `jccs:make`, C files get C-G1 from
        `jccs:epitech`; the text display codes and the "Findings by rule" rows are those of 2.2.0.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        report: CheckReport = check_project(_project(Path(directory)))
        Assertion.eq(dict(report.plan.rulesets.sets), {"c": "jccs:epitech", "make": "jccs:make"}, "default sets")  # type: ignore[union-attr]
        Assertion.eq(_makefile_findings(report), MAKE_FINDINGS, "Makefile findings")
        Assertion(any(item.location.path == "src/bare.c" and item.rule_id == "jccs:epitech/global_scope/file_header" for item in report.result.diagnostics), "C file header")
        Assertion(not any(item.location.path == "src/main.c" for item in report.result.diagnostics if not item.review), "clean C file has findings")
        view: ReportView = ReportView.build(report)
        codes: dict[str, str] = {f"{item.location.path}:{item.location.line}": view.code(item) for item in view.findings}
        Assertion.eq((codes["Makefile:1"], codes["Makefile:2"], codes["lib.mk:1"], codes["src/bare.c:1"]), ("C-G1:makefile_header", "C-F3", "C-G1:makefile_header", "C-G1:c_header"), "display codes")
        rows: dict[str, tuple[str, int]] = {code: (title, count) for code, title, _, count in view.rule_totals()}
        Assertion.eq((rows["C-G1"], rows["C-F3"]), (("File header", 3), ("Number of columns", 1)), "one row per code and title")


def JT_makefiles_follow_c_set() -> None:
    """
        With another C set (`--ruleset linux`, `[rulesets] c = gnu`), the make set is not selected and Makefiles get
        no finding; `--ruleset make=make` or `[rulesets] make = make` selects it again; `--ruleset epitech` brings it
        back by itself.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "flags")
        linux: CheckReport = check_project(root, CheckOptions(rulesets=("linux",)))
        Assertion.eq(dict(linux.plan.rulesets.sets), {"c": "jccs:linux"}, "linux selection")  # type: ignore[union-attr]
        Assertion.eq(_makefile_findings(linux), set(), "Makefiles checked with --ruleset linux")
        both: CheckReport = check_project(root, CheckOptions(rulesets=("linux", "make=make")))
        Assertion.eq(dict(both.plan.rulesets.sets), {"c": "jccs:linux", "make": "jccs:make"}, "linux and make selection")  # type: ignore[union-attr]
        Assertion.eq(_makefile_findings(both), MAKE_FINDINGS, "--ruleset linux --ruleset make=make")
        Assertion({item.code for item in both.result.diagnostics if item.location.path.startswith("src/") and not item.review} <= {"CLINUX-F1", "CLINUX-G1"}, "C files not checked by linux")
        configured: Path = _project(Path(directory) / "config", "\n[rulesets]\nc = gnu\n")
        Assertion.eq(_makefile_findings(check_project(configured)), set(), "Makefiles checked with [rulesets] c = gnu")
        Assertion.eq(_makefile_findings(check_project(configured, CheckOptions(rulesets=("epitech",)))), MAKE_FINDINGS, "--ruleset epitech")
        kept: Path = _project(Path(directory) / "kept", "\n[rulesets]\nc = gnu\nmake = make\n")
        Assertion.eq(_makefile_findings(check_project(kept)), MAKE_FINDINGS, "[rulesets] make = make")


def JT_makefile_only_selection() -> None:
    """
        `--only C-G1:makefile_header` runs the Makefile header check alone; `--only C-G1` runs the header rules of both
        languages; `--only C-F3:columns` the column checks of both.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory))
        only_make: CheckReport = check_project(root, CheckOptions(only=("C-G1:makefile_header",)))
        Assertion.eq({(item.location.path, item.rule_id) for item in only_make.result.diagnostics if not item.review},
                     {("Makefile", "jccs:make/global_scope/file_header"), ("lib.mk", "jccs:make/global_scope/file_header")}, "C-G1:makefile_header")
        both: CheckReport = check_project(root, CheckOptions(only=("C-G1",)))
        Assertion.eq({item.location.path for item in both.result.diagnostics if not item.review}, {"Makefile", "lib.mk", "src/bare.c"}, "C-G1")
        columns: CheckReport = check_project(root, CheckOptions(only=("C-F3:columns",)))
        Assertion.eq({bound.rule.id for bound in columns.plan.rules}, {"jccs:epitech/functions/number_of_columns", "jccs:make/functions/number_of_columns"}, "C-F3:columns")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the implicit make set (sources/rules/sets/make/, plan 20 LANG-13): selection, findings, display.
JTT_JCCS_LANG_Make: JarTest = JarTest()
JTT_JCCS_LANG_Make.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_LANG_Make.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_LANG_Make))
