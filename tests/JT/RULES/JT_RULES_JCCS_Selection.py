import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import CONFIG_FILE_NAME, PROJECT_DIRECTORY_NAME
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.errors.base import error_message
from sources.errors.config import ProjectConfigError
from sources.errors.usage import UsageError
from sources.rules.catalog import RuleCatalog, SelectedRule
from tests.JT.helpers import expect_error, suite_exit_code


# A C file with findings of every built-in set: trailing whitespace and a line of 90 columns on line 10.
SAMPLE: str = (
    "/*\n** EPITECH PROJECT, 2026\n** demo\n** File description:\n** Sample.\n*/\n\n"
    "int main(void)\n{\n    return 1000000000 + 1000000000 + 1000000000 + 1000000000 + 1000000000 + 100000000; \n}\n"
)

# A custom rule (schema 4) that finds TODO comments, with a `{restriction}` line.
CUSTOM_RULE: str = (
    "[rule]\nschema = 4\nid = team/no_todo\ntitle = No TODO\nseverity = minor\nstatus = stable\n{restriction}"
    "[check:todo]\nkind = text_regex\npattern = TODO\nmessage = TODO left\n"
    "[example:good_1]\nkind = good\n[example:good_1:file:a.c]\ncode =\n    |int x;\n"
    "[example:bad_1]\nkind = bad\nexpect = 1:1:todo\n[example:bad_1:file:a.c]\ncode =\n    |TODO\n"
)


def _project(directory: Path, config: str = "", rules: dict[str, str] | None = None) -> Path:
    """
        A project with the sample file, a TODO file, a `.jccs.ini` (schema 3) and custom rules.

        Parameters
        ----------
        directory : Path
            Project root (created).
        config : str
            Sections added after `[jccs]`.
        rules : dict[str, str] | None
            Custom rule files by path under `.JCCS/rules/`.

        Returns
        ----------
        Path
            The root.
    """
    (directory / "src").mkdir(parents=True)
    (directory / "src" / "main.c").write_text(SAMPLE, encoding="utf-8")
    (directory / "src" / "todo.h").write_text("/* TODO */\n", encoding="utf-8")
    (directory / PROJECT_DIRECTORY_NAME).mkdir()
    (directory / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).write_text("[jccs]\nversion = 3\ncache = false\nhistory = false\n" + config, encoding="utf-8")
    for path, text in (rules or {}).items():
        target: Path = directory / PROJECT_DIRECTORY_NAME / "rules" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return directory


def _codes(report: CheckReport) -> set[str]:
    """
        Codes of the findings of a run (review items left out).

        Parameters
        ----------
        report : CheckReport
            The run.

        Returns
        ----------
        set[str]
            The codes.
    """
    return {item.code for item in report.result.diagnostics if not item.review}


def _sets(report: CheckReport) -> set[str]:
    """
        Sets of the active rules of a run (`project` for custom rules).

        Parameters
        ----------
        report : CheckReport
            The run.

        Returns
        ----------
        set[str]
            The sets.
    """
    return {bound.rule.ruleset or "project" for bound in report.plan.rules}


def JT_selection_ruleset_flag() -> None:
    """
        `--ruleset` selects the set of C for one run in every form (`linux`, `c=linux`, `c=jccs:linux`,
        `jccs:linux`): only its rules run, and the `make` set, which follows `c=epitech`, is dropped; an unknown set or
        language is a usage error (exit 2) with the known sets.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory))
        default: CheckReport = check_project(root)
        Assertion(_sets(default) == {"epitech", "make"} and "C-G7" in _codes(default) and not any(code.startswith(("CLINUX-", "CGNU-")) for code in _codes(default)), f"default set: {_codes(default)}")
        Assertion.eq(dict(default.plan.rulesets.sets), {"c": "jccs:epitech", "make": "jccs:make"}, "default selection")  # type: ignore[union-attr]
        for value in ("linux", "c=linux", "c=jccs:linux", "jccs:linux"):
            report: CheckReport = check_project(root, CheckOptions(rulesets=(value,)))
            Assertion.eq((_sets(report), _codes(report)), ({"linux"}, {"CLINUX-F1", "CLINUX-G1"}), f"--ruleset {value}")
            Assertion.eq(dict(report.plan.rulesets.non_default), {"c": "jccs:linux"}, f"--ruleset {value} reported")  # type: ignore[union-attr]
            Assertion.eq(dict(report.plan.rulesets.sets), {"c": "jccs:linux"}, f"--ruleset {value} selection")  # type: ignore[union-attr]
        gnu: CheckReport = check_project(root, CheckOptions(rulesets=("c=gnu",)))
        Assertion("CGNU-F1" in _codes(gnu) and all(code.startswith("CGNU-") for code in _codes(gnu)), f"--ruleset c=gnu: {sorted(_codes(gnu))}")
        Assertion.eq(_codes(check_project(root, CheckOptions(rulesets=("linux", "gnu")))), _codes(gnu), "the last value of a language wins")
        refusals: tuple[tuple[str, str, str], ...] = (
            ("nope", "--ruleset: Unknown ruleset 'nope'.", "Known rulesets: epitech, gnu, linux, make."),
            ("c=nope", "--ruleset: Unknown ruleset 'c=nope'.", "Known rulesets of c: epitech, gnu, linux."),
            ("perl=linux", "--ruleset: Unknown language 'perl' in ruleset 'perl=linux'.", "Expected one of: c, make."),
            ("make=linux", "--ruleset: Unknown ruleset 'make=linux'.", "Known rulesets of make: make."),
        )
        for value, expected, hint in refusals:
            error = expect_error(UsageError, check_project, root, CheckOptions(rulesets=(value,)))
            if error is not None:
                Assertion.eq((error_message(error), error.hint, int(error.exit_code)), (expected, hint, 2), f"--ruleset {value}")


def JT_selection_config_rulesets() -> None:
    """
        `[rulesets] c = <set>` selects the set of C and `make = make` keeps the Makefile set with it; `--ruleset` wins
        over it (SET-13); an unknown set or an unknown language key is a configuration error (exit 3).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "gnu", "\n[rulesets]\nc = gnu\n")
        configured: set[str] = _codes(check_project(root))
        Assertion("CGNU-F1" in configured and all(code.startswith("CGNU-") for code in configured), f"[rulesets] c = gnu: {sorted(configured)}")
        Assertion.eq(_codes(check_project(root, CheckOptions(rulesets=("linux",)))), {"CLINUX-F1", "CLINUX-G1"}, "--ruleset wins")
        Assertion.eq(_sets(check_project(root)), {"gnu"}, "[rulesets] c = gnu drops the make set")
        Assertion.eq(_sets(check_project(root, CheckOptions(rulesets=("epitech",)))), {"epitech", "make"}, "--ruleset back to the default sets")
        both: Path = _project(Path(directory) / "both", "\n[rulesets]\nc = gnu\nmake = make\n")
        Assertion.eq(_sets(check_project(both)), {"gnu", "make"}, "[rulesets] make = make")
        qualified: Path = _project(Path(directory) / "qualified", "\n[rulesets]\nc = jccs:linux\n")
        Assertion.eq(_codes(check_project(qualified)), {"CLINUX-F1", "CLINUX-G1"}, "qualified set in [rulesets]")
        unknown: Path = _project(Path(directory) / "unknown", "\n[rulesets]\nc = nope\n")
        error = expect_error(ProjectConfigError, check_project, unknown)
        if error is not None:
            Assertion("Unknown ruleset 'nope' for c in [rulesets]." in error_message(error) and int(error.exit_code) == 3, f"unknown set: {error_message(error)!r}")
            Assertion.eq(error.hint, "Known rulesets of c: epitech, gnu, linux.", "unknown set hint")
        language: Path = _project(Path(directory) / "language", "\n[rulesets]\nperl = linux\n")
        expect_error(ProjectConfigError, check_project, language, message="unknown language key accepted")
        old: Path = _project(Path(directory) / "old", "\n[rulesets]\nc = linux\n")
        config: Path = old / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
        config.write_text(config.read_text(encoding="utf-8").replace("version = 3", "version = 2"), encoding="utf-8")
        expect_error(ProjectConfigError, check_project, old, message="[rulesets] accepted in schema 2")


def JT_selection_single_rules() -> None:
    """
        A rule of an unselected set joins the run alone when `--only` or `[rules] enable` names it, by qualified ID
        or by code (SET-09); the rest of its set stays off; `[rules] disable` removes a rule of the selected set.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "only")
        for only in (("CLINUX-G1",), ("jccs:linux/global_scope/trailing_whitespace",)):
            report: CheckReport = check_project(root, CheckOptions(only=only))
            Assertion.eq(([bound.rule.id for bound in report.plan.rules], _codes(report)), (["jccs:linux/global_scope/trailing_whitespace"], {"CLINUX-G1"}), f"--only {only}")
        mixed: CheckReport = check_project(root, CheckOptions(only=("C-G7", "CGNU-F1")))
        Assertion.eq(_codes(mixed), {"C-G7", "CGNU-F1"}, "rules of two sets in one run")
        enabled: Path = _project(Path(directory) / "enable", "\n[rules]\nenable = CLINUX-F1\n    jccs:gnu/functions/line_length\ndisable = C-G7\n")
        report = check_project(enabled)
        ids: set[str] = {bound.rule.id for bound in report.plan.rules}
        Assertion({"jccs:linux/functions/line_length", "jccs:gnu/functions/line_length"} <= ids and "jccs:linux/global_scope/trailing_whitespace" not in ids, f"[rules] enable: {sorted(ids)[:5]}")
        Assertion("jccs:epitech/global_scope/trailing_spaces" not in ids and "jccs:epitech/functions/number_of_lines" in ids, "selected set kept, disable applied")
        Assertion({"CLINUX-F1", "CGNU-F1"} <= _codes(report) and "CLINUX-G1" not in _codes(report), f"findings: {_codes(report)}")


def JT_selection_custom_rules() -> None:
    """
        Custom rules run whatever set is selected (SET-06); a custom rule with `rulesets = linux` (schema 4) runs
        only when `linux` is selected, by bare or qualified name.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        rules: dict[str, str] = {
            "team/no_todo.ini": CUSTOM_RULE.format(restriction=""),
            "team/linux_todo.ini": CUSTOM_RULE.format(restriction="rulesets = linux\n").replace("team/no_todo", "team/linux_todo"),
            "team/gnu_todo.ini": CUSTOM_RULE.format(restriction="rulesets = jccs:gnu, epitech\n").replace("team/no_todo", "team/gnu_todo"),
        }
        root: Path = _project(Path(directory), rules=rules)
        cases: tuple[tuple[tuple[str, ...], set[str]], ...] = (
            ((), {"project:team/no_todo", "project:team/gnu_todo"}),
            (("linux",), {"project:team/no_todo", "project:team/linux_todo"}),
            (("gnu",), {"project:team/no_todo", "project:team/gnu_todo"}),
        )
        for rulesets, expected in cases:
            report: CheckReport = check_project(root, CheckOptions(rulesets=rulesets))
            custom: set[str] = {bound.rule.id for bound in report.plan.rules if bound.rule.custom}
            Assertion.eq(custom, expected, f"custom rules with {rulesets or 'the default set'}")
            Assertion.eq({item.code for item in report.result.diagnostics if item.code.startswith("project:")}, expected, f"custom findings with {rulesets or 'the default set'}")
        restricted: CheckReport = check_project(root, CheckOptions(only=("project:team/linux_todo",)))
        Assertion.eq(_codes(restricted), {"project:team/linux_todo"}, "a restricted custom rule named by --only runs")


def JT_selection_wildcards_groups_patterns() -> None:
    """
        `*` is every rule of the selected sets plus the custom rules; qualified groups (`jccs:linux/*`,
        `jccs:epitech/functions/*`, `project:*`) and code patterns (`C-F*`, `CLINUX-*`) select rules of any set and any
        language (`C-F*` also selects the Makefile C-F3 of `jccs:make`).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        catalog: RuleCatalog = RuleCatalog.load([_project(Path(directory), rules={"team/no_todo.ini": CUSTOM_RULE.format(restriction="")}) / PROJECT_DIRECTORY_NAME / "rules"])
    linux = catalog.selection({"c": "jccs:linux"})
    Assertion.eq(
        {item.rule_id for item in catalog.resolve("*", selection=linux)},
        {rule.id for rule in catalog.rules.values() if rule.ruleset == "linux"} | {"project:team/no_todo"}, "* with linux",
    )
    epitech: set[str] = {item.rule_id for item in catalog.resolve("*")}
    Assertion("project:team/no_todo" in epitech and not any(rule_id.startswith(("jccs:linux", "jccs:gnu")) for rule_id in epitech), "* with the default set")
    linux_ids: set[str] = {rule.id for rule in catalog.rules.values() if rule.ruleset == "linux"}
    Assertion({"jccs:linux/functions/line_length", "jccs:linux/global_scope/trailing_whitespace"} <= linux_ids, "linux rules missing")
    Assertion.eq({item.rule_id for item in catalog.resolve("jccs:linux/*")}, linux_ids, "set group")
    Assertion.eq({item.rule_id for item in catalog.resolve("CLINUX-*")}, linux_ids, "code pattern of another set")
    functions: set[str] = {item.rule_id for item in catalog.resolve("jccs:epitech/functions/*", selection=linux)} | {"jccs:make/functions/number_of_columns"}
    Assertion.eq(functions, {item.rule_id for item in catalog.resolve("C-F*", selection=linux)}, "groups and code pattern agree")
    Assertion.eq(catalog.resolve("project:*"), (SelectedRule("project:team/no_todo"),), "project group")
    Assertion.eq(catalog.resolve("project:team"), (SelectedRule("project:team/no_todo"),), "project category group")
    Assertion.eq(catalog.resolve("CLINUX-G1:trailing"), (SelectedRule("jccs:linux/global_scope/trailing_whitespace", "trailing"),), "check of another set")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the ruleset selection (plan 22, section 5): --ruleset, [rulesets], single rules, custom rules.
JTT_JCCS_RULES_Selection: JarTest = JarTest()
JTT_JCCS_RULES_Selection.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Selection.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Selection))
