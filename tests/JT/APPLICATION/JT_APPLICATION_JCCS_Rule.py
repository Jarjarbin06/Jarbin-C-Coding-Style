import json
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import RULE_JSON_SCHEMA_VERSION
from sources.configs.editor import IniEditor
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_text
from sources.rules.template import render_rule_skeleton
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


def _project(directory: str) -> Path:
    """
        Create an empty project (git root marker).

        Parameters
        ----------
        directory : str
            Temporary directory.

        Returns
        ----------
        Path
            The project root.
    """
    root: Path = Path(directory).resolve()
    (root / ".git").mkdir()
    return root


def _config(root: Path) -> str:
    """
        Content of the project config.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        str
            The content.
    """
    return (root / ".JCCS" / "jccs.ini").read_text(encoding="utf-8")


def JT_ini_editor() -> None:
    """
        The editor changes only the targeted lines and keeps comments.

        Returns
        ----------
        None
            Nothing.
    """
    editor = IniEditor("# top\n[jccs]\n# keep\nfail_on = minor\ninclude =\n    a\n    b\n\n# [rule:x]\n\n[rule:a]\nenabled = false\n")
    editor.set("jccs", "fail_on", "major")
    editor.set("jccs", "include", ["c"])
    editor.set("jccs", "max_errors", "2")
    editor.set("rule:b", "max_lines", "25")
    editor.remove_section("rule:a")
    Assertion.eq(editor.text(), "# top\n[jccs]\n# keep\nfail_on = major\ninclude =\n    c\nmax_errors = 2\n\n# [rule:x]\n\n[rule:b]\nmax_lines = 25\n", "invalid edit")
    Assertion(not editor.remove_key("jccs", "missing") and editor.remove_key("jccs", "max_errors"), "invalid key removal")


# Bare 2.x ID of C-F4, refused everywhere since 3.0.0 (plan 22, SET-04).
BARE_ID: str = "functions/number_of_lines"

# Message of the refusal of BARE_ID.
BARE_ID_MESSAGE: str = "'functions/number_of_lines' is not a rule ID in JCCS 3.0.0; did you mean jccs:epitech/functions/number_of_lines (C-F4)?"


def _rows(out: str, prefix: str) -> dict[str, str]:
    """
        Rows of a text listing whose first word starts with a prefix, by first word.

        Parameters
        ----------
        out : str
            Text output.
        prefix : str
            Start of the first word of the rows kept.

        Returns
        ----------
        dict[str, str]
            Each row, by its first word.
    """
    return {line.split()[0]: line for line in out.splitlines() if line.strip() and line.split()[0].startswith(prefix)}


def JT_rule_skeleton() -> None:
    """
        The --create skeleton is a valid preview custom rule whose examples pass.

        Returns
        ----------
        None
            Nothing.
    """
    rule = load_rule_text(render_rule_skeleton("team", "no_todo"), "team", "no_todo")
    Assertion.eq((rule.id, rule.status.value, len(rule.examples)), ("project:team/no_todo", "preview", 2), "invalid skeleton")


def JT_rule_list_show_search() -> None:
    """
        Listing (every set, with the `not selected` state), details by qualified ID or code, and search, in text and
        JSON; modifiers are checked; bare 2.x IDs and the 2.x `<category> <rule>` pair are refused.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        code, out, _ = run_main(["rule"], root)
        Assertion(code == 0 and "number_of_lines" in out and "rule(s)" in out and "jccs:epitech / functions" in out, "default --list failed")
        rows: dict[str, str] = _rows(out, "CLINUX-") | _rows(out, "CGNU-")
        others: set[str] = {rule.code for rule in RuleCatalog.load().rules.values() if rule.ruleset in ("linux", "gnu")}
        Assertion(set(rows) == others and {"CLINUX-F1", "CLINUX-G1", "CGNU-F1"} <= others and all("not selected" in row for row in rows.values()), "rules of unselected sets not listed")
        Assertion(" on " in _rows(out, "C-F4")["C-F4"] and f"{len(others)} not selected." in out, "default set not selected")
        code, out, _ = run_main(["rule", "--list", "--category", "functions", "--json"], root)
        document = json.loads(out)
        rules = document["rules"]
        Assertion(code == 0 and document["schema_version"] == RULE_JSON_SCHEMA_VERSION and rules and all(item["category"] == "functions" for item in rules), "--category ignored")
        selected: dict[str, tuple[str, bool]] = {item["code"]: (item["ruleset"], item["selected"]) for item in rules}
        Assertion.eq((selected["C-F4"], selected["CLINUX-F1"], selected["CGNU-F1"]), (("epitech", True), ("linux", False), ("gnu", False)), "invalid set or selected state")
        for reference in ("jccs:epitech/functions/number_of_lines", "C-F4"):
            code, out, _ = run_main(["rule", "--show", reference, "--json"], root)
            detail = json.loads(out)["rule"]
            Assertion.eq((code, detail["id"], detail["code"], detail["ruleset"], detail["arguments"][0]["name"], detail["checks"][0]["id"]), (0, "jccs:epitech/functions/number_of_lines", "C-F4", "epitech", "max_lines", "body_lines"), f"invalid --show {reference}")
        code, out, _ = run_main(["rule", "--show", "CLINUX-F1"], root)
        Assertion(code == 0 and "id: jccs:linux/functions/line_length" in out and "ruleset: jccs:linux" in out, "invalid --show of a rule of another set")
        code, out, _ = run_main(["rule", "--search", "GOTO"], root)
        Assertion(code == 0 and "C-C3" in out and "C-F4" not in out, "invalid --search")
        code, out, _ = run_main(["rule", "--search", "line length"], root)
        Assertion(code == 0 and "CLINUX-F1" in out and "CGNU-F1" in out and "2 not selected." in out, "--search ignores the unselected sets")
        code, _, err = run_main(["rule", "--show", "jccs:epitech/functions/number_of_line"], root)
        Assertion(code == 2 and "Unknown rule 'jccs:epitech/functions/number_of_line'." in err, "unknown rule not a usage error")
        code, _, err = run_main(["rule", "--show", BARE_ID], root)
        Assertion(code == 2 and BARE_ID_MESSAGE in err and "migrating-to-3.md" in err, "bare 2.x ID accepted by --show")
        Assertion.eq(run_main(["rule", "--show", "functions", "number_of_lines"], root)[0], 2, "2.x <category> <rule> pair accepted")
        Assertion.eq(run_main(["rule", "--list", "--category", "nope"], root)[0], 2, "unknown category accepted")
        Assertion.eq(run_main(["rule", "--list", "--ruleset", "nope"], root)[0], 2, "unknown --ruleset accepted")
        Assertion.eq(run_main(["rule", "--create", "a", "b", "--json"], root)[0], 2, "--json accepted with --create")
        Assertion.eq(run_main(["rule", "--show", "C-F4", "--category", "x"], root)[0], 2, "--category accepted with --show")


def JT_rule_show_unsafe_fix() -> None:
    """
        `rule --show` marks an unsafe fixer with `(unsafe)` in text, as `--json` says `"fix": "unsafe"`; a safe fixer
        has no mark.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        _, out, _ = run_main(["rule", "--show", "C-F2"], root)
        Assertion("fix: rename_identifier (unsafe)" in out, f"unsafe fixer not marked: {out}")
        _, out, _ = run_main(["rule", "--show", "C-G7"], root)
        Assertion("fix: strip_trailing_whitespace" in out and "(unsafe)" not in out, f"safe fixer marked: {out}")


def JT_rule_delete_invalid_file() -> None:
    """
        `rule --delete` removes a custom rule file even when that file is invalid and stops every other command (exit
        0, the reason quoted); an invalid file is not deleted when another rule is named (exit 3).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        Assertion.eq(run_main(["rule", "--create", "team", "no_todo"], root)[0], 0, "create")
        Assertion.eq(run_main(["rule", "--create", "team", "other"], root)[0], 0, "create other")
        path: Path = root / ".JCCS" / "rules" / "team" / "no_todo.ini"
        path.write_text(path.read_text(encoding="utf-8").replace("\napplies_to =", "\napplies_to = c, h, make\n; applies_to ="), encoding="utf-8")
        code, _, err = run_main(["rule", "--delete", "project:team/other"], root)
        Assertion(code == 3 and "several languages" in err, f"other rule deleted through a broken file: {code} {err}")
        code, out, _ = run_main(["rule", "--delete", "project:team/no_todo"], root)
        Assertion(code == 0 and "(it was invalid: applies_to names files of several languages (c, make))" in out and not path.exists(), f"{code} {out}")


def JT_rule_import_exported_builtin() -> None:
    """
        Importing a rule exported from a ruleset stops with exit 3 and a hint naming the custom prefix and
        `rule --duplicate`; with a code of the custom prefix, it imports.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        Assertion.eq(run_main(["rule", "--export", "C-F4", "f.ini"], root)[0], 0, "export")
        code, _, err = run_main(["rule", "--import", "f.ini"], root)
        Assertion(code == 3 and "rule --duplicate C-F4" in err and "'PRJ-'" in err, f"{code} {err}")
        exported: Path = root / "f.ini"
        exported.write_text(exported.read_text(encoding="utf-8").replace("ref = C-F4", "ref = PRJ-F4"), encoding="utf-8")
        code, _, err = run_main(["rule", "--import", "f.ini"], root)
        Assertion.eq(code, 0, f"import with a custom code: {err}")


def JT_rule_list_rulesets() -> None:
    """
        --list-rulesets lists every set of every language (`make` for Makefiles included), in text and JSON, with the
        selected and default sets; --ruleset and `[rulesets]` change the selected set (and drop `make`, which follows
        `c=epitech`), and `rule --ruleset linux --list` shows the linux rules on.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        code, out, _ = run_main(["rule", "--list-rulesets"], root)
        rows: dict[str, str] = _rows(out, "jccs:")
        Assertion(code == 0 and out.splitlines()[0].split() == ["RULESET", "LANGUAGE", "PREFIX", "RULES", "STATE"], "invalid --list-rulesets header")
        Assertion.eq(set(rows), {"jccs:epitech", "jccs:gnu", "jccs:linux", "jccs:make"}, "invalid --list-rulesets sets")
        counts: dict[str, str] = {name: str(sum(1 for rule in RuleCatalog.load().rules.values() if rule.ruleset == name)) for name in ("linux", "gnu", "make")}
        Assertion.eq(rows["jccs:make"].split()[1:], ["make", "C-", counts["make"], "selected,", "default"], "invalid make row")
        Assertion(rows["jccs:epitech"].endswith("selected, default") and rows["jccs:linux"].split()[1:] == ["c", "CLINUX-", counts["linux"], "-"] and rows["jccs:gnu"].split()[1:] == ["c", "CGNU-", counts["gnu"], "-"], "invalid --list-rulesets rows")
        Assertion("Linux kernel coding style: " in out, "set summary missing")
        code, out, _ = run_main(["rule", "--list-rulesets", "--json"], root)
        document = json.loads(out)
        sets: dict[str, dict] = {item["id"]: item for item in document["rulesets"]}
        Assertion(code == 0 and document["schema_version"] == 1 and list(sets) == ["jccs:epitech", "jccs:gnu", "jccs:linux", "jccs:make"], "invalid --list-rulesets --json")
        Assertion.eq({key: (item["language"], item["code_prefix"], item["default"], item["selected"], item["rules"]) for key, item in sets.items() if key != "jccs:epitech"}, {"jccs:gnu": ("c", "CGNU-", False, False, int(counts["gnu"])), "jccs:linux": ("c", "CLINUX-", False, False, int(counts["linux"])), "jccs:make": ("make", "C-", True, True, int(counts["make"]))}, "invalid set entries")
        epitech_rules: int = len([item for item in json.loads(run_main(["rule", "--list", "--json"], root)[1])["rules"] if item["ruleset"] == "epitech"])
        Assertion.eq((sets["jccs:epitech"]["default"], sets["jccs:epitech"]["selected"], sets["jccs:epitech"]["rules"]), (True, True, epitech_rules), "invalid epitech entry")
        selected = {item["id"]: item["selected"] for item in json.loads(run_main(["rule", "--list-rulesets", "--json", "--ruleset", "linux"], root)[1])["rulesets"]}
        Assertion.eq(selected, {"jccs:epitech": False, "jccs:gnu": False, "jccs:linux": True, "jccs:make": False}, "--ruleset ignored by --list-rulesets")
        code, out, _ = run_main(["rule", "--ruleset", "linux", "--list"], root)
        rows = _rows(out, "CLINUX-") | _rows(out, "C-F4")
        Assertion(code == 0 and " on " in rows["CLINUX-F1"] and " on " in rows["CLINUX-G1"] and "not selected" in rows["C-F4"], "--ruleset linux --list does not select the linux rules")
        Assertion("2 active" in out, "invalid --ruleset linux --list summary")
        (root / ".JCCS").mkdir(exist_ok=True)
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nversion = 3\n\n[rulesets]\nc = gnu\n", encoding="utf-8")
        _, out, _ = run_main(["rule", "--list-rulesets"], root)
        Assertion(_rows(out, "jccs:")["jccs:gnu"].endswith("selected") and _rows(out, "jccs:")["jccs:epitech"].endswith("-, default") and _rows(out, "jccs:")["jccs:make"].endswith("-, default"), "[rulesets] ignored by --list-rulesets")


def JT_rule_option_scope() -> None:
    """
        `--category` scopes `--list` and `--search` only, and `--json` applies to `--list`, `--show`, `--search`,
        `--validate` and `--list-rulesets`: a refusal names every action that accepts the option (exit 2), and the
        help of `--category` names the same actions.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        Assertion.eq(run_main(["rule", "--search", "brace", "--category", "control_structures"], root)[0], 0, "--category with --search refused")
        code, _, err = run_main(["rule", "--show", "C-F4", "--category", "control_structures"], root)
        Assertion(code == 2 and "--category only applies to --list and --search." in err, f"--category with --show: {code} {err}")
        code, _, err = run_main(["rule", "--enable", "C-F4", "--json"], root)
        Assertion(code == 2 and "--json only applies to --list, --show, --search, --validate and --list-rulesets." in err,
                  f"--json with --enable: {code} {err}")
        _, out, _ = run_main(["rule", "--help"], root)
        Assertion("Scope --list/--search to one category." in out, f"--category help: {out}")


def JT_rule_settings() -> None:
    """
        --set, --enable and --disable take a qualified ID or a code, write [rule:<qualified id>] keys, keep comments,
        and are validated; --reset removes them; a rule of another set can be enabled; bare 2.x IDs are refused by
        every rule flag.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        Assertion.eq(run_main(["rule", "--set", "C-F4", "max_lines", "25"], root)[0], 0, "--set by code failed")
        Assertion.eq(run_main(["rule", "--set", "jccs:epitech/functions/number_of_columns", "max_columns", "70"], root)[0], 0, "--set by ID failed")
        Assertion.eq(run_main(["rule", "--disable", "jccs:epitech/control_structures/goto"], root)[0], 0, "--disable by ID failed")
        text: str = _config(root)
        Assertion("[rule:jccs:epitech/functions/number_of_lines]\nmax_lines = 25" in text and "[rule:jccs:epitech/functions/number_of_columns]\nmax_columns = 70" in text, "settings not written")
        Assertion("[rule:jccs:epitech/control_structures/goto]\nenabled = false" in text, "--disable not written")
        Assertion("# JCCS project configuration" in text, "comments lost")
        Assertion.eq(run_main(["rule", "--enable", "C-C3"], root)[0], 0, "--enable by code failed")
        Assertion("[rule:jccs:epitech/control_structures/goto]\nenabled = true" in _config(root), "--enable not written")
        Assertion.eq(run_main(["rule", "--disable", "C-C3"], root)[0], 0, "--disable by code failed")
        Assertion("[rule:jccs:epitech/control_structures/goto]\nenabled = false" in _config(root), "--disable by code not written")
        _, out, _ = run_main(["rule", "--show", "jccs:epitech/functions/number_of_lines"], root)
        Assertion("max_lines = 25" in out and "configured" in out, "configured value not shown")
        Assertion.eq(run_main(["rule", "--set", "C-F4", "max_line", "3"], root)[0], 2, "unknown argument accepted")
        Assertion.eq(run_main(["rule", "--set", "jccs:epitech/functions/number_of_lines", "max_lines", "0"], root)[0], 2, "invalid value accepted")
        Assertion.eq(run_main(["rule", "--set", "C-F4", "check.body_lines.severity", "minor"], root)[0], 0, "check key refused")
        Assertion.eq(run_main(["rule", "--set", "functions", "number_of_lines", "max_lines", "25"], root)[0], 2, "2.x <category> <rule> pair accepted")
        Assertion.eq(run_main(["rule", "--reset", "C-F4"], root)[0], 0, "--reset by code failed")
        Assertion.eq(run_main(["rule", "--reset", "jccs:epitech/control_structures/goto"], root)[0], 0, "--reset by ID failed")
        text = _config(root)
        Assertion("\n[rule:jccs:epitech/functions/number_of_lines]" not in text and "\n[rule:jccs:epitech/control_structures/goto]" not in text, "--reset kept the settings")
        Assertion("\n[rule:jccs:epitech/functions/number_of_columns]" in text, "--reset removed the settings of another rule")
        Assertion.eq(run_main(["rule", "--enable", "jccs:linux/global_scope/trailing_whitespace"], root)[0], 0, "--enable of a rule of another set failed")
        Assertion.eq(run_main(["rule", "--enable", "CLINUX-F1"], root)[0], 0, "--enable by code of a rule of another set failed")
        text = _config(root)
        Assertion("[rule:jccs:linux/global_scope/trailing_whitespace]\nenabled = true" in text and "[rule:jccs:linux/functions/line_length]\nenabled = true" in text, "--enable of another set not written")
        _, out, _ = run_main(["rule", "--list"], root)
        rows: dict[str, str] = _rows(out, "CLINUX-") | _rows(out, "CGNU-")
        Assertion(" on " in rows["CLINUX-G1"] and " on " in rows["CLINUX-F1"] and "not selected" in rows["CGNU-F1"], "enabled rule of another set not active")
        for reference in ("C-F4", "jccs:epitech/functions/number_of_lines"):
            code, _, err = run_main(["rule", "--delete", reference], root)
            Assertion(code == 2 and "belongs to the ruleset jccs:epitech and cannot be deleted" in err, f"built-in rule deleted by {reference}")
        for argv in (["--show", BARE_ID], ["--set", BARE_ID, "max_lines", "3"], ["--enable", BARE_ID], ["--disable", BARE_ID], ["--reset", BARE_ID], ["--delete", BARE_ID], ["--duplicate", BARE_ID], ["--export", BARE_ID, "out.ini"]):
            code, _, err = run_main(["rule", *argv], root)
            Assertion(code == 2 and BARE_ID_MESSAGE in err, f"bare 2.x ID accepted by rule {argv[0]}")
        Assertion(not (root / "out.ini").exists() and not (root / ".JCCS" / "rules" / "functions").exists(), "a refused bare ID wrote a file")


def JT_rule_custom_lifecycle() -> None:
    """
        A custom rule is created, enabled, run by check, reset and deleted, by its `project:` ID; a custom rule may
        reuse the name of a built-in rule (no RULE-10 refusal since 3.0.0).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        (root / "a.c").write_text("/* TODO */\n", encoding="utf-8")
        code, out, _ = run_main(["rule", "--create", "team", "no_todo"], root)
        target: Path = root / ".JCCS" / "rules" / "team" / "no_todo.ini"
        Assertion(code == 0 and out.strip() == str(target) and target.is_file(), "--create failed")
        Assertion.eq(run_main(["rule", "--create", "team", "no_todo"], root)[0], 4, "overwrite allowed")
        code, out, _ = run_main(["rule", "--create", "control_structures", "goto"], root)
        Assertion.eq((code, out.strip()), (0, str(root / ".JCCS" / "rules" / "control_structures" / "goto.ini")), "built-in name refused")
        Assertion("id: jccs:epitech/control_structures/goto" in run_main(["rule", "--show", "C-C3"], root)[1], "custom rule hid the built-in rule")
        Assertion("id: project:control_structures/goto" in run_main(["rule", "--show", "project:control_structures/goto"], root)[1], "custom rule with a built-in name not shown")
        Assertion.eq(run_main(["rule", "--delete", "project:control_structures/goto"], root)[0], 0, "--delete of the custom goto failed")
        Assertion.eq(run_main(["rule", "--create", "Team", "x"], root)[0], 2, "invalid category accepted")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-R", "project:team/no_todo"], root)
        Assertion("a.c:1:4: minor [project:team/no_todo]" in out, "custom rule did not run")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-R", "project:*"], root)
        Assertion("[project:team/no_todo]" in out, "custom rule not selected by project:*")
        code, _, err = run_main(["check", "--no-log", "-R", "team/no_todo"], root)
        Assertion(code == 2 and "did you mean project:team/no_todo?" in err, "bare custom ID accepted by --only")
        run_main(["rule", "--enable", "project:team/no_todo"], root)
        _, out, _ = run_main(["rule", "--list", "--category", "team"], root)
        Assertion(" on " in out and "project / team" in out, "enabled preview rule not active")
        target.write_text(target.read_text(encoding="utf-8").replace("default = TODO", "default = FIXME"), encoding="utf-8")
        run_main(["rule", "--reset", "project:team/no_todo"], root)
        Assertion("default = TODO" in target.read_text(encoding="utf-8") and "\n[rule:project:team/no_todo]" not in _config(root), "--reset did not restore the skeleton")
        Assertion.eq(run_main(["rule", "--delete", "project:team/no_todo"], root)[0], 0, "--delete failed")
        Assertion(not target.exists(), "file not deleted")


def JT_rule_create_language() -> None:
    """
        `rule --create --language make` writes a schema 5 Make rule (`language = make`, `applies_to = make`, Makefile
        examples) that validates, runs on Makefiles and is reset in its language; without `--language` the key stays
        empty (a C rule). An unknown language and `--language` without `--create` exit 2.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        (root / "Makefile").write_text("all:\n\t# TODO: link\n", encoding="utf-8")
        target: Path = root / ".JCCS" / "rules" / "build" / "no_todo.ini"
        code, out, _ = run_main(["rule", "--create", "build", "no_todo", "--language", "make"], root)
        Assertion.eq((code, out.strip()), (0, str(target)), "--create --language make failed")
        text: str = target.read_text(encoding="utf-8")
        Assertion.eq(text, render_rule_skeleton("build", "no_todo", "make"), "file differs from the skeleton")
        Assertion("\nschema = 5\n" in text and "\nlanguage = make\n" in text and "\napplies_to = make\n" in text and "[example:bad_1:file:Makefile]" in text, "invalid Make skeleton")
        Assertion("--create build no_todo --language make`" in text, "command not recorded in the header")
        rule: RuleDefinition = load_rule_text(text, "build", "no_todo")
        Assertion.eq((rule.language, rule.applies_to, rule.status.value, len(rule.examples)), ("make", frozenset({"make"}), "preview", 2), "invalid Make rule")
        Assertion.eq(run_main(["rule", "--validate", str(target)], root)[0], 0, "Make skeleton invalid")
        detail: dict[str, Any] = json.loads(run_main(["rule", "--show", "project:build/no_todo", "--json"], root)[1])["rule"]
        Assertion.eq((detail["language"], detail["package"], detail["origin"]), ("make", "project", "custom"), "invalid --show JSON")
        _, out, _ = run_main(["rule", "--show", "project:build/no_todo"], root)
        Assertion("package: project   ruleset: project (custom rule)   language: make" in out and "(custom)" in out, out)
        run_main(["rule", "--enable", "project:build/no_todo"], root)
        _, out, _ = run_main(["check", "--no-log", "--ci", "-R", "project:build/no_todo"], root)
        Assertion("Makefile:2:4: minor [project:build/no_todo]" in out, f"Make rule did not run: {out}")
        target.write_text(text.replace("default = TODO", "default = FIXME"), encoding="utf-8")
        run_main(["rule", "--reset", "project:build/no_todo"], root)
        Assertion.eq(target.read_text(encoding="utf-8"), text, "--reset did not keep the language")
        Assertion.eq(run_main(["rule", "--create", "team", "plain"], root)[0], 0, "--create without --language failed")
        plain: str = (root / ".JCCS" / "rules" / "team" / "plain.ini").read_text(encoding="utf-8")
        Assertion("\nlanguage =\n" in plain and "\napplies_to = c, h\n" in plain and "[example:bad_1:file:bad.c]" in plain, "invalid default skeleton")
        Assertion.eq(load_rule_text(plain, "team", "plain").language, "c", "default skeleton is not a C rule")
        _, out, _ = run_main(["rule", "--list"], root)
        Assertion("project / build (make)" in out and "project / team (c)" in out and "jccs:make / functions (make)" in out, "language not in the headings")
        code, _, err = run_main(["rule", "--create", "team", "other", "--language", "mak"], root)
        Assertion(code == 2 and "Unknown language 'mak'. Did you mean 'make'?" in err and "Languages: c, make." in err, f"unknown language: {code} {err}")
        Assertion(not (root / ".JCCS" / "rules" / "team" / "other.ini").exists(), "file written for an unknown language")
        code, _, err = run_main(["rule", "--list", "--language", "make"], root)
        Assertion(code == 2 and "--language only applies to --create." in err, f"--language with --list: {code} {err}")
        Assertion.eq(run_main(["rule", "--language", "make"], root)[0], 2, "--language alone accepted")
        Assertion.eq(run_main(["rule", "--create", "team", "x", "--language"], root)[0], 2, "--language without a value accepted")


def JT_rule_duplicate() -> None:
    """
        --duplicate copies a rule of any set into the project as `project:<category>/<name>` with the code
        `PRJ-<code>`, the original code as alias, its fixtures, and Epitech selectors cleared (SET-14).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        code, out, _ = run_main(["rule", "--duplicate", "jccs:epitech/files_organization/contents_of_the_repository"], root)
        copy: Path = Path(out.strip())
        Assertion(code == 0 and copy == root / ".JCCS" / "rules" / "files_organization" / "contents_of_the_repository.ini", "invalid duplicate path")
        Assertion(copy.is_file() and (copy.parent / "fixtures" / "program").is_file(), "duplicate or fixture missing")
        code, out, _ = run_main(["rule", "--duplicate", "C-F4"], root)
        copy = Path(out.strip())
        text: str = copy.read_text(encoding="utf-8")
        Assertion(code == 0 and copy == root / ".JCCS" / "rules" / "functions" / "number_of_lines.ini", "invalid duplicate path by code")
        Assertion("\ncode = PRJ-C-F4\n" in text and "\naliases = C-F4\n" in text and "\nref =\n" in text, "invalid duplicate code, alias or Epitech reference")
        code, out, _ = run_main(["rule", "--show", "PRJ-C-F4", "--json"], root)
        detail = json.loads(out)["rule"]
        Assertion.eq((code, detail["id"], detail["code"], detail["package"], detail["builtin"], "C-F4" in detail["aliases"]), (0, "project:functions/number_of_lines", "PRJ-C-F4", "project", False, True), "invalid --show of the duplicate")
        Assertion("id: jccs:epitech/functions/number_of_lines" in run_main(["rule", "--show", "C-F4"], root)[1], "C-F4 no longer names the built-in rule")
        Assertion("id: project:functions/number_of_lines" in run_main(["rule", "--show", "project:functions/number_of_lines"], root)[1], "duplicate not found by its ID")
        code, out, _ = run_main(["rule", "--duplicate", "CLINUX-G1"], root)
        copy = Path(out.strip())
        Assertion(code == 0 and copy == root / ".JCCS" / "rules" / "global_scope" / "trailing_whitespace.ini", "duplicate of a linux rule failed")
        Assertion("\ncode = PRJ-CLINUX-G1\n" in copy.read_text(encoding="utf-8") and "\naliases = CLINUX-G1\n" in copy.read_text(encoding="utf-8"), "invalid code or alias of the linux duplicate")
        (root / "a.c").write_text("int x; \n", encoding="utf-8")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-R", "PRJ-CLINUX-G1"], root)
        Assertion("a.c:1:7: major [PRJ-CLINUX-G1] trailing whitespace" in out and "[CLINUX-G1]" not in out, "duplicate of a linux rule did not run with the epitech set")
        Assertion.eq(run_main(["rule", "--duplicate", "jccs:linux/global_scope/trailing_whitespace"], root)[0], 4, "duplicate overwrote a file")
        code, _, err = run_main(["rule", "--duplicate", "PRJ-CLINUX-G1"], root)
        Assertion(code == 2 and "is already a custom rule of the project" in err, "custom rule duplicated")
        Assertion.eq(run_main(["rule", "--duplicate", "C-F4", "copy"], root)[0], 2, "2.x new-name argument accepted")
        Assertion.eq(run_main(["rule", "--list"], root)[0], 0, "duplicate broke the catalog")


def JT_rule_export_import() -> None:
    """
        Exports (by code or qualified ID) carry effective values; imports are validated first.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        run_main(["rule", "--set", "C-F4", "max_lines", "25"], root)
        code, _, _ = run_main(["rule", "--export", "C-F4", "out/exported.ini"], root)
        Assertion.eq(code, 0, "--export failed")
        exported: str = (root / "out" / "exported.ini").read_text(encoding="utf-8")
        Assertion("default = 25" in exported and "was removed" in exported, "invalid export")
        Assertion.eq(run_main(["rule", "--export", "jccs:epitech/functions/number_of_lines", "out/exported.ini"], root)[0], 4, "export overwrote a file")
        code, _, _ = run_main(["rule", "--export", "jccs:linux/functions/line_length", "out/linux.ini"], root)
        Assertion(code == 0 and "default = 80" in (root / "out" / "linux.ini").read_text(encoding="utf-8"), "--export of a rule of another set failed")
        external: Path = root / "out" / "team" / "short_functions.ini"
        external.parent.mkdir()
        external.write_text(exported.replace("id = functions/number_of_lines", "id = team/short_functions"), encoding="utf-8")
        code, _, err = run_main(["rule", "--import", str(external)], root)
        Assertion(code == 3 and "does not start with 'PRJ-'" in err, "rule with a built-in code imported")
        external.write_text(external.read_text(encoding="utf-8").replace("ref = C-F4", "ref ="), encoding="utf-8")
        Assertion.eq(run_main(["rule", "--validate", str(external)], root)[0], 0, "valid rule refused")
        code, out, _ = run_main(["rule", "--import", str(external)], root)
        Assertion(code == 0 and (root / ".JCCS" / "rules" / "team" / "short_functions.ini").is_file(), "import failed")
        Assertion("id: project:team/short_functions" in run_main(["rule", "--show", "project:team/short_functions"], root)[1], "imported rule not shown by its ID")


def JT_rule_validate() -> None:
    """
        --validate reports problems with their line, in text or JSON, and exits 3.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        (root / "bad.ini").write_text("[rule]\nschema = 2\nid = team/bad\n", encoding="utf-8")
        code, out, _ = run_main(["rule", "--validate", "bad.ini"], root)
        Assertion(code == 3 and "bad.ini:1: The rule has no severity." in out, "invalid text report")
        code, out, _ = run_main(["rule", "--validate", "bad.ini", "--json"], root)
        document = json.loads(out)
        Assertion(code == 3 and not document["valid"] and document["problems"][0]["line"] == 1, "invalid JSON report")
        Assertion.eq((document["schema_version"], "notes" in document), (2, True), "JSON schema 2 with notes")
        Assertion.eq(run_main(["rule", "--validate", "missing.ini"], root)[0], 4, "missing file not an environment error")


def _validate(root: Path, path: Path, *extra: str) -> tuple[int, str]:
    """
        Run `rule --validate` on a file, from a project.

        Parameters
        ----------
        root : Path
            Working directory.
        path : Path
            The rule file.
        *extra : str
            More arguments.

        Returns
        ----------
        tuple[int, str]
            Exit code and stdout.
    """
    code, out, _ = run_main(["rule", "--validate", str(path), *extra], root)
    return code, out


def _edit(path: Path, section: str, key: str, value: str) -> None:
    """
        Set one key of a rule file.

        Parameters
        ----------
        path : Path
            The rule file.
        section : str
            Section name.
        key : str
            Key.
        value : str
            Value.

        Returns
        ----------
        None
            Nothing.
    """
    editor: IniEditor = IniEditor(path.read_text(encoding="utf-8"))
    editor.set(section, key, value)
    path.write_text(editor.text(), encoding="utf-8")


def JT_rule_validate_context() -> None:
    """
        --validate checks everything around the rule: file name and folder, the code prefix of the project, clashes
        of ID and code with the other rules, supersedes / conflicts_with / deprecated_by, rulesets, requires_jccs and
        the [rule:<id>] settings of the project. Notes (preview, not selected, unused argument, outside the rules
        directory, no project) never make the file invalid; a built-in rule file validates as a rule of its set.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        Assertion.eq(run_main(["rule", "--create", "team", "no_todo"], root)[0], 0, "create")
        rule: Path = root / ".JCCS" / "rules" / "team" / "no_todo.ini"
        code, out = _validate(root, rule)
        Assertion(code == 0 and f"{rule}: valid" in out, f"skeleton not valid: {out}")
        Assertion(f"{rule}: note: jccs check does not run this rule in the project: it is in preview" in out, f"preview note: {out}")
        code, out = _validate(root, rule, "--json")
        document = json.loads(out)
        Assertion(document["valid"] and any("preview" in note["message"] for note in document["notes"]), f"JSON notes: {out}")
        _edit(rule, "rule", "code", "C-X1")
        _edit(rule, "rule", "supersedes", "team/nope")
        _edit(rule, "rule", "deprecated_by", "C-ZZ")
        _edit(rule, "rule", "rulesets", "bsd")
        _edit(rule, "rule", "requires_jccs", ">=abc")
        code, out = _validate(root, rule)
        for expected in (
            "Code 'C-X1' of custom rule 'project:team/no_todo' does not start with 'PRJ-'.",
            "'supersedes' names an unknown rule: team/nope",
            "'deprecated_by' names an unknown rule: C-ZZ",
            "'rulesets' names an unknown ruleset: bsd",
            "invalid requires_jccs '>=abc'",
        ):
            Assertion(code == 3 and expected in out, f"missing problem {expected!r}: {out}")
        for key in ("code", "supersedes", "deprecated_by", "rulesets", "requires_jccs"):
            _edit(rule, "rule", key, "")
        _edit(rule, "rule", "rulesets", "linux")
        _edit(rule, "argument:unused", "type", "int")
        _edit(rule, "argument:unused", "default", "1")
        code, out = _validate(root, rule)
        Assertion(code == 0 and "it runs only with the rulesets linux, and the project uses c=epitech" in out, f"rulesets note: {out}")
        Assertion("the argument 'unused' is used by no check" in out, f"unused argument note: {out}")
        _edit(rule, "rule", "rulesets", "")
        config: Path = root / ".JCCS" / "jccs.ini"
        config.write_text(config.read_text(encoding="utf-8") + "\n[rule:project:team/no_todo]\nforbidden_word = (\n", encoding="utf-8")
        code, out = _validate(root, rule)
        Assertion(code == 3 and "the project configuration sets an invalid value for this rule" in out, f"project setting: {out}")
        config.write_text(config.read_text(encoding="utf-8").replace("\n[rule:project:team/no_todo]\nforbidden_word = (\n", ""), encoding="utf-8")
        Assertion.eq(run_main(["rule", "--create", "team", "other"], root)[0], 0, "create other")
        _edit(root / ".JCCS" / "rules" / "team" / "other.ini", "rule", "code", "PRJ-1")
        _edit(rule, "rule", "code", "PRJ-1")
        code, out = _validate(root, rule)
        Assertion(code == 3 and "Code 'PRJ-1'" in out and "is already used" in out, f"code clash: {out}")
        _edit(rule, "rule", "code", "")
        outside: Path = root / "shared" / "x" / "copy.ini"
        outside.parent.mkdir(parents=True)
        outside.write_text(rule.read_text(encoding="utf-8"), encoding="utf-8")
        code, out = _validate(root, outside)
        for expected in ("the file must be named no_todo.ini", "the rule id project:team/no_todo is already used by"):
            Assertion(code == 3 and expected in out, f"missing problem {expected!r}: {out}")
        misplaced: Path = root / ".JCCS" / "rules" / "misc" / "lone.ini"
        misplaced.parent.mkdir(parents=True)
        misplaced.write_text(rule.read_text(encoding="utf-8").replace("id = team/no_todo", "id = team/lone"), encoding="utf-8")
        code, out = _validate(root, misplaced)
        Assertion(code == 3 and "the file must be in a folder named team to match id team/lone (it is in misc/)" in out, f"folder problem: {out}")
        Assertion("note: the examples did not run" in out, f"skipped examples note: {out}")
        misplaced.unlink()
        moved: Path = root / "shared" / "team" / "lone.ini"
        moved.parent.mkdir(parents=True)
        moved.write_text(rule.read_text(encoding="utf-8").replace("id = team/no_todo", "id = team/lone"), encoding="utf-8")
        code, out = _validate(root, moved)
        Assertion(code == 0 and "note: jccs check does not load this file: it is not in the custom rules directory" in out, f"outside note: {out}")
    with tempfile.TemporaryDirectory() as directory:
        loose: Path = Path(directory).resolve() / "team" / "no_todo.ini"
        loose.parent.mkdir(parents=True)
        loose.write_text(render_rule_skeleton("team", "no_todo"), encoding="utf-8")
        code, out = _validate(Path(directory), loose)
        Assertion(code == 0 and "note: no JCCS project around this file" in out, f"no project note: {out}")
        builtin: Path = Path(__file__).resolve().parents[3] / "sources" / "rules" / "sets" / "linux" / "functions" / "line_length.ini"
        code, out = _validate(Path(directory), builtin)
        Assertion(code == 0 and out.strip() == f"{builtin}: valid", f"built-in rule: {out}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `rule` subcommand and the INI line editor.
JTT_JCCS_APPLICATION_Rule: JarTest = JarTest()
JTT_JCCS_APPLICATION_Rule.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Rule.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Rule))
