import json
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.configs.editor import IniEditor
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
    return (root / ".JCCS" / ".jccs.ini").read_text(encoding="utf-8")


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


def JT_rule_skeleton() -> None:
    """
        The --create skeleton is a valid preview rule whose examples pass.

        Returns
        ----------
        None
            Nothing.
    """
    rule = load_rule_text(render_rule_skeleton("team", "no_todo"), "team", "no_todo")
    Assertion.eq((rule.id, rule.status.value, len(rule.examples)), ("team/no_todo", "preview", 2), "invalid skeleton")


def JT_rule_list_show_search() -> None:
    """
        Listing, details and search, in text and JSON; modifiers are checked.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        code, out, _ = run_main(["rule"], root)
        Assertion(code == 0 and "number_of_lines" in out and "rule(s)" in out, "default --list failed")
        code, out, _ = run_main(["rule", "--list", "--category", "functions", "--json"], root)
        rules = json.loads(out)["rules"]
        Assertion(code == 0 and rules and all(item["category"] == "functions" for item in rules), "--category ignored")
        code, out, _ = run_main(["rule", "--show", "functions", "number_of_lines", "--json"], root)
        detail = json.loads(out)["rule"]
        Assertion.eq((detail["code"], detail["arguments"][0]["name"], detail["checks"][0]["id"]), ("C-F4", "max_lines", "body_lines"), "invalid --show")
        code, out, _ = run_main(["rule", "--search", "GOTO"], root)
        Assertion(code == 0 and "C-C3" in out and "C-F4" not in out, "invalid --search")
        Assertion.eq(run_main(["rule", "--show", "functions", "number_of_line"], root)[0], 2, "unknown rule not a usage error")
        Assertion.eq(run_main(["rule", "--list", "--category", "nope"], root)[0], 2, "unknown category accepted")
        Assertion.eq(run_main(["rule", "--create", "a", "b", "--json"], root)[0], 2, "--json accepted with --create")
        Assertion.eq(run_main(["rule", "--show", "a", "b", "--category", "x"], root)[0], 2, "--category accepted with --show")


def JT_rule_settings() -> None:
    """
        --set, --enable and --disable write [rule:<id>] keys, keep comments, and are validated; --reset removes them.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        Assertion.eq(run_main(["rule", "--set", "functions", "number_of_lines", "max_lines", "25"], root)[0], 0, "--set failed")
        Assertion.eq(run_main(["rule", "--disable", "control_structures", "goto"], root)[0], 0, "--disable failed")
        text: str = _config(root)
        Assertion("[rule:functions/number_of_lines]\nmax_lines = 25" in text and "enabled = false" in text, "settings not written")
        Assertion("# JCCS project configuration" in text, "comments lost")
        _, out, _ = run_main(["rule", "--show", "functions", "number_of_lines"], root)
        Assertion("max_lines = 25" in out and "configured" in out, "configured value not shown")
        Assertion.eq(run_main(["rule", "--set", "functions", "number_of_lines", "max_line", "3"], root)[0], 2, "unknown argument accepted")
        Assertion.eq(run_main(["rule", "--set", "functions", "number_of_lines", "max_lines", "0"], root)[0], 2, "invalid value accepted")
        Assertion.eq(run_main(["rule", "--set", "functions", "number_of_lines", "check.body_lines.severity", "minor"], root)[0], 0, "check key refused")
        Assertion.eq(run_main(["rule", "--reset", "functions", "number_of_lines"], root)[0], 0, "--reset failed")
        Assertion("\n[rule:functions/number_of_lines]" not in _config(root), "--reset kept the settings")
        Assertion.eq(run_main(["rule", "--delete", "functions", "number_of_lines"], root)[0], 2, "built-in rule deleted")


def JT_rule_custom_lifecycle() -> None:
    """
        A custom rule is created, enabled, run by check, reset and deleted.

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
        Assertion.eq(run_main(["rule", "--create", "team", "goto"], root)[0], 2, "built-in name accepted")
        Assertion.eq(run_main(["rule", "--create", "Team", "x"], root)[0], 2, "invalid category accepted")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-R", "team", "no_todo"], root)
        Assertion("a.c:1:4: minor [team/no_todo]" in out, "custom rule did not run")
        run_main(["rule", "--enable", "team", "no_todo"], root)
        _, out, _ = run_main(["rule", "--list", "--category", "team"], root)
        Assertion(" on " in out, "enabled preview rule not active")
        target.write_text(target.read_text(encoding="utf-8").replace("default = TODO", "default = FIXME"), encoding="utf-8")
        run_main(["rule", "--reset", "team", "no_todo"], root)
        Assertion("default = TODO" in target.read_text(encoding="utf-8") and "\n[rule:team/no_todo]" not in _config(root), "--reset did not restore the skeleton")
        Assertion.eq(run_main(["rule", "--delete", "team", "no_todo"], root)[0], 0, "--delete failed")
        Assertion(not target.exists(), "file not deleted")


def JT_rule_duplicate_export_import() -> None:
    """
        Duplicates clear Epitech selectors; exports carry effective values; imports are validated first.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory)
        code, out, _ = run_main(["rule", "--duplicate", "files_organization", "contents_of_the_repository", "no_binaries"], root)
        copy: Path = Path(out.strip())
        Assertion(code == 0 and copy.is_file() and (copy.parent / "fixtures" / "program").is_file(), "duplicate or fixture missing")
        Assertion("ref =\n" in copy.read_text(encoding="utf-8"), "Epitech reference kept")
        Assertion.eq(run_main(["rule", "--list"], root)[0], 0, "duplicate broke the catalog")
        run_main(["rule", "--set", "functions", "number_of_lines", "max_lines", "25"], root)
        code, _, _ = run_main(["rule", "--export", "functions", "number_of_lines", "out/exported.ini"], root)
        exported: str = (root / "out" / "exported.ini").read_text(encoding="utf-8")
        Assertion(code == 0 and "default = 25" in exported and "was removed" in exported, "invalid export")
        Assertion.eq(run_main(["rule", "--export", "functions", "number_of_lines", "out/exported.ini"], root)[0], 4, "export overwrote a file")
        external: Path = root / "out" / "team" / "short_functions.ini"
        external.parent.mkdir()
        external.write_text(exported.replace("id = functions/number_of_lines", "id = team/short_functions"), encoding="utf-8")
        Assertion.eq(run_main(["rule", "--import", str(external)], root)[0], 3, "colliding selector imported")
        external.write_text(external.read_text(encoding="utf-8").replace("ref = C-F4", "ref ="), encoding="utf-8")
        Assertion.eq(run_main(["rule", "--validate", str(external)], root)[0], 0, "valid rule refused")
        code, out, _ = run_main(["rule", "--import", str(external)], root)
        Assertion(code == 0 and (root / ".JCCS" / "rules" / "team" / "short_functions.ini").is_file(), "import failed")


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
        Assertion.eq(run_main(["rule", "--validate", "missing.ini"], root)[0], 4, "missing file not an environment error")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `rule` subcommand and the INI line editor.
JTT_JCCS_APPLICATION_Rule: JarTest = JarTest()
JTT_JCCS_APPLICATION_Rule.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Rule.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Rule))
