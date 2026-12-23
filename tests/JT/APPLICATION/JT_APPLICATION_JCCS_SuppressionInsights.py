import io
import json
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.application import main
from sources.cli.parser import ArgumentParser
from sources.constants import (
    EXPLAIN_SCHEMA_VERSION,
    HISTORY_SCHEMA_VERSION,
    ROOT_COMMAND,
    RULE_JSON_SCHEMA_VERSION,
    SNAPSHOT_SCHEMA_VERSION,
    STATS_SCHEMA_VERSION,
)
from sources.enums import ExitCode
from sources.insights.snapshot import snapshot_path
from sources.insights.store import project_id
from sources.services import Services
from sources.subcommands.watch.handler import build_session
from tests.JT.helpers import suite_exit_code


# Epitech header of the sample file.
HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** demo\n** File description:\n** demo\n*/\n\n"

# Sample whose C-L3 finding (`1+2`) is not suppressed.
PLAIN: str = HEADER + "int main(void)\n{\n    int value = 1+2;\n    return value;\n}\n"

# Same sample with a line directive that suppresses the C-L3 finding.
SUPPRESSED: str = HEADER + "int main(void)\n{\n    int value = 1+2; // jccs: ignore[C-L3] -- aligned\n    return value;\n}\n"


def _run(argv: list[str], cwd: Path, env: dict[str, str]) -> tuple[int, str, str]:
    """
        Run the entry point with an environment and in-memory streams.

        Parameters
        ----------
        argv : list[str]
            Command-line arguments.
        cwd : Path
            Working directory.
        env : dict[str, str]
            Environment variables (JCCS_GLOBAL_DIR points to a temporary directory).

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    out: io.StringIO = io.StringIO()
    err: io.StringIO = io.StringIO()
    code: int = main(argv, Services(io.StringIO(), out, err, env, cwd, addon_candidates=()))
    return code, out.getvalue(), err.getvalue()


def _project(directory: Path, content: str, config: str = "") -> tuple[Path, dict[str, str]]:
    """
        Create a project (git root marker and `main.c`) and its private global directory.

        Parameters
        ----------
        directory : Path
            Temporary directory: the project goes in `demo/`, the global directory in `global/`.
        content : str
            Text of `main.c`.
        config : str
            Text of `.JCCS/jccs.ini` ("" for none).

        Returns
        ----------
        tuple[Path, dict[str, str]]
            The resolved root and the environment of the runs.
    """
    root: Path = directory / "demo"
    (root / ".git").mkdir(parents=True)
    (root / "main.c").write_text(content, encoding="utf-8")
    if config:
        (root / ".JCCS").mkdir()
        (root / ".JCCS" / "jccs.ini").write_text(config, encoding="utf-8")
    return root.resolve(), {"JCCS_GLOBAL_DIR": str(directory / "global")}


def JT_history_and_snapshot_record_suppressed() -> None:
    """
        A full check records the suppressed count in the history (`Supp.` column, JSON `suppressed`) and keeps the
        suppressed diagnostic in the snapshot with `suppressed: "inline"`, without its reason.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory), SUPPRESSED)
        _run(["check", "-s"], root, env)
        document = json.loads(snapshot_path(Path(env["JCCS_GLOBAL_DIR"]), project_id(root)).read_text(encoding="utf-8"))
        hidden = [item for item in document["diagnostics"] if item.get("suppressed")]
        Assertion.eq((document["schema_version"], [(item["code"], item["suppressed"], item["counted"]) for item in hidden]),
                     (SNAPSHOT_SCHEMA_VERSION, [("C-L3", "inline", False)]), "snapshot keeps the suppressed diagnostic")
        Assertion.eq(document["totals"]["suppressed"], 1, "snapshot total")
        Assertion("aligned" not in json.dumps(document), "reason stored in the snapshot")
        code, out, _ = _run(["history", "--json"], root, env)
        payload = json.loads(out)
        Assertion.eq((code, payload["schema_version"], payload["runs"][0]["suppressed"]), (0, HISTORY_SCHEMA_VERSION, 1), "history JSON")
        code, out, _ = _run(["history"], root, env)
        header: str = out.splitlines()[2]
        Assertion(code == 0 and "Supp." in header and header.index("Counted") < header.index("Supp.") < header.index("Score"), f"history header: {header}")
        Assertion.eq(out.splitlines()[3].split()[10], "1", "Supp. value (the date takes two columns)")


def JT_stats_suppressed() -> None:
    """
        `stats` adds a suppressed total (text only when non-zero) and a `suppressed` column to the rule rows.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory), SUPPRESSED)
        _run(["check", "-s"], root, env)
        code, out, _ = _run(["stats", "--json"], root, env)
        document = json.loads(out)
        rows = {row["name"]: row for row in document["sections"]["rule"]}
        Assertion.eq((code, document["schema_version"], document["totals"]["suppressed"]), (0, STATS_SCHEMA_VERSION, 1), "JSON total")
        Assertion.eq((rows["C-L3"]["total"], rows["C-L3"]["suppressed"]), (0, 1), "JSON rule row")
        code, out, _ = _run(["stats", "--by", "rule", "--all-rows"], root, env)
        Assertion(code == 0 and "suppressed       1" in out, f"text total: {out}")
        line: str = next(line for line in out.splitlines() if line.strip().startswith("C-L3"))
        Assertion(line.split()[-1] == "1" and "suppressed" in next(line for line in out.splitlines() if "failing" in line and "all" in line),
                  f"suppressed column: {line}")
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory), PLAIN)
        _run(["check", "-s"], root, env)
        _, out, _ = _run(["stats", "--by", "rule"], root, env)
        Assertion("suppressed" not in out, "suppressed shown without suppressed findings")
        _, out, _ = _run(["stats", "--json"], root, env)
        Assertion.eq(json.loads(out)["totals"]["suppressed"], 0, "JSON total without suppressed findings")


def JT_since_last_suppressed() -> None:
    """
        `--since-last`: a reference finding now suppressed counts in Suppressed, never in Fixed; removing the
        directive makes it new again. The Suppressed part of the line only shows when non-zero.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory), PLAIN)
        _run(["check", "-s"], root, env)
        (root / "main.c").write_text(SUPPRESSED, encoding="utf-8")
        code, out, _ = _run(["check", "--since-last"], root, env)
        Assertion(code == ExitCode.FINDINGS and "New: 0  Fixed: 0  Suppressed: 1" in out, f"directive added: {out}")
        (root / "main.c").write_text(PLAIN, encoding="utf-8")
        _, out, _ = _run(["check", "--since-last"], root, env)
        Assertion("New: 1  Fixed: 0\n" in out and "Suppressed: " not in out.split("New:")[1], f"directive removed: {out}")


def JT_watch_suppressed_between_runs() -> None:
    """
        A watch run after a directive was added counts the finding as Suppressed, never as Fixed, on its frame;
        the frame of a run without suppressed change keeps `New: x  Fixed: y`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory), PLAIN)
        out: io.StringIO = io.StringIO()
        services: Services = Services(io.StringIO(), out, io.StringIO(), env, root, addon_candidates=())
        session, _, _ = build_session(ArgumentParser(ROOT_COMMAND).parse(["watch"]), services)
        first = session.run()
        Assertion(first.report is not None and first.suppressed == 0, "first run")
        (root / "main.c").write_text(SUPPRESSED, encoding="utf-8")
        second = session.run(("main.c",))
        Assertion.eq((second.new, second.fixed, second.suppressed), (0, 0, 1), "C-L3 suppressed, the directive is no C-F8 comment")
        Assertion("New: 0  Fixed: 0  Suppressed: 1\n" in out.getvalue(), f"frame line: {out.getvalue()}")
        (root / "main.c").write_text(PLAIN, encoding="utf-8")
        third = session.run(("main.c",))
        Assertion.eq((third.new, third.fixed, third.suppressed), (1, 0, 0), "directive removed: new again")
        last: str = out.getvalue().rsplit("jccs watch", 1)[-1]
        Assertion("New: 1  Fixed: 0\n" in last and "Suppressed: " not in last, f"frame without Suppressed: {last}")


def JT_explain_suppression_codes() -> None:
    """
        `explain` explains the three hygiene codes with an example and their policy key; JSON says they are never
        suppressible.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd: Path = Path(directory)
        for code_name, key in (("jccs/invalid-suppression", "require-reason"), ("jccs/unused-suppression", "[suppressions] unused"),
                               ("jccs/ignored-suppression", "[suppressions] policy")):
            code, out, _ = _run(["explain", code_name], cwd, {})
            Assertion(code == 0 and "Fix" in out and "Suppressible" not in out, f"{code_name}: {out}")
            code, out, _ = _run(["explain", code_name, "--json"], cwd, {})
            entry = json.loads(out)["explanations"][0]
            Assertion("// jccs: ignore[C-L3] -- " in entry["advice"] and key in entry["rationale"] + entry["advice"], f"{code_name}: {entry}")
            Assertion.eq((entry["kind"], entry["suppressible"]), ("internal", {"suppressible": False, "source": "internal", "directive": None}), code_name)


def JT_explain_rule_suppressible() -> None:
    """
        `explain <rule>` prints `Suppressible: yes` with the directive of the rule's language, or why not (fatal,
        project tightening); the JSON carries it.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cwd: Path = Path(directory)
        code, out, _ = _run(["explain", "C-L3"], cwd, {})
        Assertion(code == 0 and "Suppressible: yes\n  // jccs: ignore[C-L3] -- <reason>\n" in out, f"C rule: {out}")
        _, out, _ = _run(["explain", "C-G10"], cwd, {})
        Assertion("Suppressible: no (fatal)" in out and "jccs: ignore" not in out, f"fatal rule: {out}")
        code, out, _ = _run(["explain", "C-G1", "--json"], cwd, {})
        document = json.loads(out)
        Assertion.eq((document["schema_version"], sorted(entry["suppressible"]["directive"] for entry in document["explanations"])),
                     (EXPLAIN_SCHEMA_VERSION, ["# jccs: ignore[C-G1] -- <reason>", "// jccs: ignore[C-G1] -- <reason>"]), "C and Make directives")
        root, env = _project(cwd, PLAIN, "[jccs]\nversion = 4\n\n[rule:C-L3]\nsuppressible = false\n")
        _, out, _ = _run(["explain", "C-L3"], root, env)
        Assertion("Suppressible: no (project)" in out, f"project tightening: {out}")


def JT_rule_suppressible() -> None:
    """
        `rule --show` prints the suppressible line; `rule --show --json` and `rule --list --json` carry
        `suppressible` with its source.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory), PLAIN, "[jccs]\nversion = 4\n\n[rule:C-L6]\nsuppressible = false\n")
        code, out, _ = _run(["rule", "--show", "C-L3"], root, env)
        Assertion(code == 0 and "suppressible: yes   // jccs: ignore[C-L3] -- <reason>\n" in out, f"rule --show: {out}")
        _, out, _ = _run(["rule", "--show", "C-L6"], root, env)
        Assertion("suppressible: no (project)\n" in out, f"rule --show tightened: {out}")
        _, out, _ = _run(["rule", "--show", "C-L3", "--json"], root, env)
        document = json.loads(out)
        Assertion.eq((document["schema_version"], document["rule"]["suppressible"]),
                     (RULE_JSON_SCHEMA_VERSION, {"suppressible": True, "source": "rule", "directive": "// jccs: ignore[C-L3] -- <reason>"}), "--show --json")
        _, out, _ = _run(["rule", "--list", "--json"], root, env)
        sources = {item["code"]: item["suppressible"]["source"] for item in json.loads(out)["rules"] if item["language"] == "c"}
        Assertion.eq((sources["C-L3"], sources["C-L6"], sources["C-G10"]), ("rule", "project", "fatal"), "--list --json sources")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the suppressed counts of history, stats and --since-last, and of the suppressibility shown by explain
# and rule (plan 25).
JTT_JCCS_APPLICATION_SuppressionInsights: JarTest = JarTest()
JTT_JCCS_APPLICATION_SuppressionInsights.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_SuppressionInsights.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_SuppressionInsights))
