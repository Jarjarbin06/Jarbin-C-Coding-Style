import json
import re
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import EXPLAIN_SCHEMA_FILE, EXPLAIN_SCHEMA_VERSION
from sources.enums import ExitCode
from sources.utils.schema import schema_errors
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# A source file with minor findings (no header, spaces) of several rules.
SOURCE: str = "int f(int a,int b){return a+b ;}\n"

# Project settings of C-F4 used by the project tests.
PROJECT_SETTINGS: str = "\n[rule:C-F4]\nmax_lines = 25\nseverity = minor\n\n[override:tests/]\ndisable = jccs:epitech/functions/*\n"


def _project(directory: Path) -> Path:
    """
        Create a project (git root marker, one source file) and its .JCCS with a first check run.

        Parameters
        ----------
        directory : Path
            Project root to create.

        Returns
        ----------
        Path
            The resolved root.
    """
    (directory / ".git").mkdir(parents=True)
    (directory / "src").mkdir()
    (directory / "src" / "add.c").write_text(SOURCE, encoding="utf-8")
    run_main(["check", "-s"], directory)
    return directory.resolve()


def _tree(directory: Path) -> list[str]:
    """
        Every path under a directory, for the read-only check.

        Parameters
        ----------
        directory : Path
            The directory.

        Returns
        ----------
        list[str]
            Relative paths, sorted.
    """
    return sorted(str(path.relative_to(directory)) for path in directory.rglob("*"))


def JT_explain_rule_text() -> None:
    """
        `jccs explain c-f4` outside a project: title, built-in values, Why, Rule, Checks, Fix, truncated example,
        Turn off and the versioned link; nothing is created.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        code, out, err = run_main(["explain", "c-f4"], cwd)
        Assertion.eq(code, int(ExitCode.OK), f"exit code: {err}")
        Assertion(out.startswith("C-F4  Number of lines  (jccs:epitech/functions/number_of_lines)\n"), f"title: {out[:80]!r}")
        Assertion("(built-in values)" in out, "built-in values")
        for section in ("\nWhy\n", "\nRule\n", "\nChecks\n", "\nFix\n", "\nExample\n", "\nTurn off\n"):
            Assertion(section in out, f"section {section.strip()} missing")
        Assertion("max_lines = 20 (default)" in out, "argument value")
        Assertion("lines 6 to 20 cut" in out and "^ body_lines" in out, "truncated bad example with its mark")
        Assertion("disable = C-F4" in out, "turn off snippet")
        Assertion("/docs/reference/rules/epitech/functions.md#c-f4-number-of-lines" in out, "documentation link")
        Assertion.eq(_tree(cwd), [], "explain wrote files")


def JT_explain_resolution() -> None:
    """
        Every identifier form resolves (qualified rule ID, Epitech code, code of another set, check selector by
        code and by qualified ID, internal code, case); a check selector marks its check and its Turn off snippet; a
        2.x rule ID is refused with its qualified form.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        queries: tuple[tuple[str, str, str], ...] = (
            ("jccs:epitech/functions/number_of_lines", "rule_id", "jccs:epitech/functions/number_of_lines"),
            ("C-F4", "epitech_code", "jccs:epitech/functions/number_of_lines"),
            ("CLINUX-F1", "rule_code", "jccs:linux/functions/line_length"),
            ("cgnu-f1", "rule_code", "jccs:gnu/functions/line_length"),
            ("jccs:linux/global_scope/trailing_whitespace", "rule_id", "jccs:linux/global_scope/trailing_whitespace"),
            ("c-l3:comma", "check_selector", "jccs:epitech/layout_inside_a_function_scope/spaces"),
            ("jccs:epitech/layout_inside_a_function_scope/spaces:comma", "check_selector", "jccs:epitech/layout_inside_a_function_scope/spaces"),
            ("JCCS/encoding", "internal", None),
        )
        for query, expected, rule_id in queries:
            code, out, err = run_main(["explain", query, "--json"], cwd)
            document = json.loads(out) if code == int(ExitCode.OK) else {}
            Assertion(code == int(ExitCode.OK) and document["matched_by"] == expected, f"{query}: {err or out[:80]}")
            Assertion(not document or document["explanations"][0]["rule_id"] == rule_id, f"{query}: rule {document.get('explanations')!r:.120}")
        code, _, err = run_main(["explain", "functions/number_of_lines"], cwd)
        Assertion(code == int(ExitCode.USAGE) and "'functions/number_of_lines' is not a rule ID in JCCS 3.0.0; did you mean jccs:epitech/functions/number_of_lines (C-F4)?" in err, f"2.x ID: {err!r}")
        Assertion("migrating-to-3.md" in err, f"migration guide: {err!r}")
        code, _, err = run_main(["explain", "functions/number_of_lines:body_lines"], cwd)
        Assertion(code == int(ExitCode.USAGE) and "did you mean jccs:epitech/functions/number_of_lines:body_lines (C-F4)?" in err, f"2.x check selector: {err!r}")
        _, out, _ = run_main(["explain", "C-L3:comma", "--no-examples"], cwd)
        Assertion("\n> comma" in out and "disable = C-L3:comma" in out, "selected check")
        Assertion("\nExample" not in out, "--no-examples")
        _, out, _ = run_main(["explain", "jccs/syntax-error"], cwd)
        Assertion("Detection: internal" in out and "Turn off" not in out and "troubleshooting.md" in out, f"internal code: {out!r}")


def JT_explain_project_values() -> None:
    """
        Inside a project, the effective severity and arguments come from jccs.ini, the rule is said enabled, and
        Turn off lists the override that disables it; an invalid config gives a warning and the built-in values.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "demo")
        config: Path = root / ".JCCS" / "jccs.ini"
        config.write_text(config.read_text(encoding="utf-8") + PROJECT_SETTINGS, encoding="utf-8")
        before: list[str] = _tree(root)
        code, out, _ = run_main(["explain", "C-F4", "--no-examples"], root / "src")
        Assertion.eq(code, int(ExitCode.OK), "exit code in a project")
        Assertion("Severity: minor (rule file: major)" in out and "enabled in this project" in out, f"status line: {out[:200]!r}")
        Assertion("max_lines = 25 (project; default 20)" in out, "project argument")
        Assertion("Already disabled by: [override:tests/] disable = jccs:epitech/functions/*" in out, "override listed")
        document = json.loads(run_main(["explain", "C-F4", "--json"], root)[1])
        Assertion.eq(document["project"]["valid"], True, "project in JSON")
        Assertion.eq(document["explanations"][0]["arguments"][0]["origin"], "project", "argument origin")
        Assertion.eq(_tree(root), before, "explain changed the project")
        run_main(["rule", "--create", "team", "no_todo"], root)
        code, out, _ = run_main(["explain", "project:team/no_todo", "--json"], root)
        explanation = json.loads(out)["explanations"][0]
        Assertion(code == int(ExitCode.OK) and explanation["rationale_origin"] == "none" and "no rationale yet" in explanation["rationale"], f"rule without rationale: {explanation['rationale']!r}")
        Assertion.eq((explanation["rule_id"], explanation["builtin"]), ("project:team/no_todo", False), "custom rule ID")
        code, out, _ = run_main(["explain", "CLINUX-F1", "--no-examples"], root)
        Assertion(code == int(ExitCode.OK) and "disabled in this project" in out, f"rule of an unselected set: {out[:200]!r}")
        code, out, _ = run_main(["explain", "CLINUX-F1", "--no-examples", "--ruleset", "linux"], root)
        Assertion(code == int(ExitCode.OK) and "enabled in this project" in out, f"--ruleset linux: {out[:200]!r}")
        code, out, _ = run_main(["explain", "C-F4", "--no-examples", "--ruleset", "c=linux"], root)
        Assertion(code == int(ExitCode.OK) and "disabled in this project" in out, f"--ruleset c=linux: {out[:200]!r}")
        text: str = config.read_text(encoding="utf-8")
        Assertion(re.search(r"^\[rulesets\]$", text, re.MULTILINE) is not None, "generated config has [rulesets]")
        config.write_text(re.sub(r"^c =.*$", "c = linux", text, count=1, flags=re.MULTILINE), encoding="utf-8")
        _, out, _ = run_main(["explain", "CLINUX-F1", "--no-examples"], root)
        Assertion("enabled in this project" in out, f"[rulesets] c = linux: {out[:200]!r}")
        _, out, _ = run_main(["explain", "CLINUX-F1", "--no-examples", "--ruleset", "epitech"], root)
        Assertion("disabled in this project" in out, f"--ruleset wins over [rulesets]: {out[:200]!r}")
        config.write_text("[jccs]\nnot_a_key = 1\n", encoding="utf-8")
        code, out, err = run_main(["explain", "C-F4"], root)
        Assertion(code == int(ExitCode.OK) and "showing built-in values" in err and "(built-in values)" in out, f"invalid config: {err!r}")
        code, _, err = run_main(["explain", "C-F4", "-c", "nowhere"], root)
        Assertion(code == int(ExitCode.USAGE) and "No config file" in err, f"bad -c: {err!r}")


def JT_explain_examples_and_json() -> None:
    """
        `--examples` shows every example untruncated; JSON lists every field, never truncates and is empty with
        `--no-examples`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        _, out, _ = run_main(["explain", "C-F4", "--examples"], cwd)
        Assertion("\nExamples\n" in out and "cut" not in out and "my_put_nbr(10);" in out, "untruncated examples")
        document = json.loads(run_main(["explain", "C-F4", "--json"], cwd)[1])
        Assertion.eq((document["schema_version"], document["query"], document["project"]), (EXPLAIN_SCHEMA_VERSION, "C-F4", None), "JSON header")
        explanation = document["explanations"][0]
        for key in ("kind", "code", "rule_id", "title", "severity", "rationale", "advice", "doc", "arguments", "checks", "examples", "turn_off"):
            Assertion(key in explanation, f"JSON key {key} missing")
        Assertion.eq(len(explanation["examples"][0]["files"][0]["lines"]), 24, "JSON example not truncated")
        empty = json.loads(run_main(["explain", "C-F4", "--json", "--no-examples"], cwd)[1])
        Assertion.eq(empty["explanations"][0]["examples"], [], "--no-examples in JSON")


def JT_explain_list() -> None:
    """
        `--list` groups the codes by language and set (the selected set first, then the other sets, each under a
        header line, then the internal codes), in natural order inside a set; the `make` set of Makefiles comes after
        the C sets; `--ruleset` lists only the selected set (`make`, which follows `c=epitech`, is then not selected);
        `--list --json` gives the same entries with their language, set and selected state.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        code, out, _ = run_main(["explain", "--list"], cwd)
        lines: list[str] = out.splitlines()
        Assertion.eq(code, int(ExitCode.OK), "list exit code")
        headers: list[str] = [line for line in lines if line and "\t" not in line]
        Assertion.eq(headers, [
            "c: jccs:epitech, Epitech C Coding Style (selected)", "c: jccs:gnu, GNU Coding Standards",
            "c: jccs:linux, Linux kernel coding style", "make: jccs:make, Makefile rules of the Epitech C Coding Style (selected)",
            "Internal codes",
        ], "group headers")
        entries: list[str] = [line for line in lines if "\t" in line]
        codes: list[str] = [line.split("\t")[0] for line in entries]
        Assertion(codes.index("C-G9") < codes.index("C-G10"), "natural order")
        Assertion(codes.index("C-V3") < codes.index("CGNU-F1") < codes.index("CLINUX-F1") < codes.index("CLINUX-G1"), "sets in order")
        make_header: int = lines.index("make: jccs:make, Makefile rules of the Epitech C Coding Style (selected)")
        Assertion.eq(lines[make_header + 1:make_header + 3], ["C-F3\tNumber of columns\tjccs:make/functions/number_of_columns", "C-G1\tFile header\tjccs:make/global_scope/file_header"], "make rules under their header")
        Assertion(codes[-1].startswith("jccs/") and "C-F4\tNumber of lines" in entries, "internal codes last")
        Assertion("jccs:epitech/extensions/language_extensions\tLanguage extensions" in entries, "rule without a code listed by its ID")
        Assertion(lines[lines.index("c: jccs:linux, Linux kernel coding style") + 1].startswith("CLINUX-A1\t") and "CLINUX-F1\tLine length" in entries, "rules under their header")
        document = json.loads(run_main(["explain", "--list", "--json"], cwd)[1])
        Assertion.eq(len(document["codes"]), len(entries), "JSON list")
        first = next(entry for entry in document["codes"] if entry["code"] == "CLINUX-F1")
        Assertion.eq((first["rule_id"], first["language"], first["ruleset"], first["selected"]), ("jccs:linux/functions/line_length", "c", "jccs:linux", False), "JSON entry of another set")
        Assertion(next(entry for entry in document["codes"] if entry["code"] == "C-F4")["selected"], "JSON entry of the selected set")
        code, out, _ = run_main(["explain", "--list", "--ruleset", "linux"], cwd)
        headers = [line for line in out.splitlines() if line and "\t" not in line]
        Assertion(code == int(ExitCode.OK) and headers == ["c: jccs:linux, Linux kernel coding style (selected)", "Internal codes"], f"--ruleset linux: {headers}")
        Assertion("C-F4\t" not in out and "CLINUX-G1\tTrailing whitespace" in out, "only the selected set")
        limited = json.loads(run_main(["explain", "--list", "--json", "--ruleset", "c=gnu"], cwd)[1])
        Assertion.eq({entry["ruleset"] for entry in limited["codes"]}, {"jccs:gnu", None}, "JSON with --ruleset")


def JT_explain_json_schema() -> None:
    """
        `sources/outputs/json/explain.schema.json` (plan 36, POLISH-14) accepts the `--json` documents of a rule with
        project values, a check selector, an internal code and `--list`, carries EXPLAIN_SCHEMA_VERSION, and refuses a
        document with a missing key, a wrong type or two shapes at once.

        Returns
        ----------
        None
            Nothing.
    """
    schema = json.loads(EXPLAIN_SCHEMA_FILE.read_text(encoding="utf-8"))
    Assertion.eq([option["properties"]["schema_version"]["const"] for option in schema["oneOf"]], [EXPLAIN_SCHEMA_VERSION] * 2, "schema version")
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        run_main(["init", "-y"], root)
        with (root / ".JCCS" / "jccs.ini").open("a", encoding="utf-8") as handle:
            handle.write(PROJECT_SETTINGS)
        documents: list[dict] = [json.loads(run_main(["explain", *query, "--json"], root)[1])
                                 for query in (["C-F4"], ["C-L3:comma"], ["JCCS/encoding"], ["--list"])]
        for document in documents:
            Assertion.eq(schema_errors(schema, document), [], f"valid document: {str(document)[:80]}")
        broken: dict = json.loads(json.dumps(documents[0]))
        del broken["explanations"][0]["checks"]
        Assertion(schema_errors(schema, broken), "missing key accepted")
        Assertion(schema_errors(schema, {**documents[0], "query": 4}), "wrong type accepted")
        Assertion(schema_errors(schema, {**documents[0], "codes": []}), "both shapes accepted")
        Assertion(schema_errors(schema, {"schema_version": EXPLAIN_SCHEMA_VERSION}), "list without codes accepted")


def JT_explain_refusals() -> None:
    """
        Usage errors (exit 2): no code, two codes, --list with a code, flag conflicts, unknown code with
        suggestions, category name, unknown check of a known rule.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd = Path(directory)
        cases: list[tuple[list[str], str]] = [
            (["explain"], "needs a code"),
            (["explain", "C-F4", "C-F5"], "one code"),
            (["explain", "--list", "C-F4"], "--list"),
            (["explain", "C-F4", "--examples", "--no-examples"], "cannot be used together"),
            (["explain", "--list", "--examples"], "cannot be used together"),
            (["explain", "C-F44"], "Did you mean 'C-F4'"),
            (["explain", "functions"], "is a category"),
            (["explain", "C-L3:nope"], "has no check"),
            (["explain", "zzzzzz"], "jccs explain --list"),
            (["explain", "CLINUX-F9"], "Did you mean 'CLINUX-F8'"),
            (["explain", "functions/goto"], "'functions/goto' is not a rule ID in JCCS 3.0.0"),
            (["explain", "--ruleset", "nope", "C-F4"], "--ruleset: Unknown ruleset 'nope'."),
            (["explain", "--list", "--ruleset", "perl=linux"], "Unknown language 'perl'"),
        ]
        for argv, needle in cases:
            code, _, err = run_main(argv, cwd)
            Assertion(code == int(ExitCode.USAGE) and needle in err, f"{argv}: {code} {err!r}")


def JT_check_explain() -> None:
    """
        `check --explain` adds `why:` and `see:` under each shown diagnostic (text) and `explanation` (JSON),
        without changing the exit code or the counts; `[jccs] explain = true` turns it on; refused with
        `--summary-only`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "demo")
        plain_code, plain, _ = run_main(["check", "--no-history"], root)
        code, out, _ = run_main(["check", "--no-history", "--explain"], root)
        Assertion.eq(code, plain_code, "exit code changed by --explain")
        Assertion(out.count("    why: ") == plain.count(": minor [") and "    see: jccs explain C-G1:c_header" in out, f"text lines: {out[:300]!r}")
        Assertion.eq(out.splitlines()[-1], plain.splitlines()[-1], "result line changed")
        document = json.loads(run_main(["check", "--no-history", "--explain", "-f", "json"], root)[1])
        Assertion(all("explanation" in item for item in document["diagnostics"]), "JSON explanation missing")
        plain_document = json.loads(run_main(["check", "--no-history", "-f", "json"], root)[1])
        Assertion(all("explanation" not in item for item in plain_document["diagnostics"]), "JSON explanation without --explain")
        code, _, err = run_main(["check", "--explain", "--summary-only"], root)
        Assertion(code == int(ExitCode.USAGE) and "cannot be used together" in err, "--explain with --summary-only")
        config: Path = root / ".JCCS" / "jccs.ini"
        config.write_text(config.read_text(encoding="utf-8").replace("explain = false", "explain = true", 1), encoding="utf-8")
        _, out, _ = run_main(["check", "--no-history"], root)
        Assertion("    why: " in out, "[jccs] explain = true")


def JT_check_explain_sarif_html() -> None:
    """
        With `--explain`, SARIF rule descriptors gain `help.markdown` (rationale, advice, command, link) and a
        `helpUri`; the html report gains a collapsed "Why this matters" panel per diagnostic; JSON carries the advice.
        Without the flag, SARIF has no Markdown help and the html has no panel.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "demo")
        document = json.loads(run_main(["check", "--no-history", "--explain", "-f", "sarif"], root)[1])
        rules = {rule["name"]: rule for rule in document["runs"][0]["tool"]["driver"]["rules"]}
        markdown: str = rules["C-L3"]["help"]["markdown"]
        Assertion("**How to fix:**" in markdown and "See `jccs explain C-L3`" in markdown, f"SARIF markdown: {markdown!r}")
        Assertion(rules["C-L3"]["helpUri"].endswith("#c-l3-spaces"), "SARIF helpUri")
        plain = json.loads(run_main(["check", "--no-history", "-f", "sarif"], root)[1])
        Assertion(all("markdown" not in rule.get("help", {}) for rule in plain["runs"][0]["tool"]["driver"]["rules"]), "SARIF markdown without --explain")
        run_main(["check", "--no-history", "--explain", "--report", "html:explained.html"], root)
        run_main(["check", "--no-history", "--report", "html:plain.html"], root)
        explained: str = (root / "explained.html").read_text(encoding="utf-8")
        Assertion('<details class="more explain"><summary>Why this matters:' in explained, "html panel")
        Assertion("<details class=\"more explain\" open" not in explained, "html panel not collapsed")
        Assertion("jccs explain C-G1:c_header" in explained, "html command")
        Assertion("Why this matters" not in (root / "plain.html").read_text(encoding="utf-8"), "html panel without --explain")
        diagnostics = json.loads(run_main(["check", "--no-history", "--explain", "-f", "json"], root)[1])["diagnostics"]
        Assertion(all(item["explanation"]["advice"] for item in diagnostics), "JSON advice")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `jccs explain` and `check --explain` (sources/explain/, sources/subcommands/explain/).
JTT_JCCS_APPLICATION_Explain: JarTest = JarTest()
JTT_JCCS_APPLICATION_Explain.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Explain.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Explain))
