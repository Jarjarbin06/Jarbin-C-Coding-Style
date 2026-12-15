import io
import json
import re
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import SNAPSHOT_SCHEMA_VERSION, STATS_SCHEMA_VERSION
from sources.application import main
from sources.enums import ExitCode
from sources.insights.snapshot import snapshot_path
from sources.insights.stats import INTERNAL_RULESET, density, directory_of, rule_category, rule_ruleset
from sources.insights.store import project_id
from sources.services import Services
from tests.JT.helpers import suite_exit_code


# Sample files: (path, content). Every file lacks the Epitech header (C-G1); add.c has spacing findings, main.c a
# goto (major) and a trailing space; tests/t.c is otherwise clean.
FILES: tuple[tuple[str, str], ...] = (
    ("src/add.c", "int f(int a,int b){return a+b ;}\n"),
    ("src/main.c", "int main(void)\n{\n    goto end;\nend:\n    return 0; \n}\n"),
    ("tests/t.c", "int t(void)\n{\n    return 0;\n}\n"),
)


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
    code: int = main(argv, Services(io.StringIO(), out, err, env, cwd))
    return code, out.getvalue(), err.getvalue()


def _project(directory: Path) -> tuple[Path, dict[str, str]]:
    """
        Create a project (git root marker and the sample files) and its private global directory, then run one full
        `jccs check` so that the project has a snapshot.

        Parameters
        ----------
        directory : Path
            Temporary directory: the project goes in `demo/`, the global directory in `global/`.

        Returns
        ----------
        tuple[Path, dict[str, str]]
            The resolved root and the environment of the runs.
    """
    root: Path = directory / "demo"
    (root / ".git").mkdir(parents=True)
    for path, content in FILES:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(content, encoding="utf-8")
    env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(directory / "global")}
    _run(["check", "-s"], root, env)
    return root.resolve(), env


def JT_stats_measures() -> None:
    """
        Density has two decimals and no value without lines; the directory of a root file is ".".

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(density(37, 6214), 5.95, "density")
    Assertion.eq(density(3, 0), None, "density without lines")
    Assertion.eq((directory_of("src/a/b.c"), directory_of("main.c")), ("src", "."), "directory of a path")


def JT_stats_snapshot() -> None:
    """
        A full `check` writes the snapshot `projects/<id>.json` (no message, no column); a partial run, `--no-history`
        and `--ci` keep the previous one; `history --forget` removes it.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        path: Path = snapshot_path(Path(env["JCCS_GLOBAL_DIR"]), project_id(root))
        Assertion(path.is_file(), "no snapshot after a full check")
        document = json.loads(path.read_text(encoding="utf-8"))
        Assertion.eq((document["schema_version"], document["run"]["scope"]), (SNAPSHOT_SCHEMA_VERSION, "full"), "snapshot header")
        Assertion.eq(sorted(document["files"]), ["src/add.c", "src/main.c", "tests/t.c"], "files and their lines")
        Assertion(all("message" not in item and "column" not in item for item in document["diagnostics"]), "snapshot holds messages")
        first: str = document["run"]["started_at"]
        for argv in (["check", "-s", "src"], ["check", "-s", "--no-history"], ["check", "-s", "--ci"]):
            _run(argv, root, env)
            Assertion.eq(json.loads(path.read_text(encoding="utf-8"))["run"]["started_at"], first, f"snapshot replaced by {argv}")
        _run(["history", "--forget", "-y"], root, env)
        Assertion(not path.exists(), "snapshot kept by --forget")


def JT_stats_text() -> None:
    """
        `jccs stats` prints the totals and every section of the last full check, never analyses (a file changed since
        the check does not change the output) and exits 0.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        code, out, err = _run(["stats"], root, env)
        Assertion.eq(code, int(ExitCode.OK), f"exit code: {err}")
        Assertion("(last check " in out.splitlines()[0], f"header: {out.splitlines()[0]!r}")
        for title in ("Totals", "Density", "Fixable", "Top rules", "Top files", "Categories", "Directories", "Severities"):
            Assertion(f"\n{title}" in out, f"section {title} missing")
        Assertion("  files            3" in out and "  lines of code    11" in out, f"totals: {out[:400]!r}")
        (root / "src" / "new.c").write_text("int  x(void){return 1;}\n", encoding="utf-8")
        Assertion.eq(_run(["stats"], root, env)[1], out, "stats analysed the project")


def JT_stats_sections_and_top() -> None:
    """
        `--by` keeps the totals and the named sections in display order (a repeat once); `--top` cuts the rows and
        says how many were left out; the Severities section is never cut.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        _, out, _ = _run(["stats", "--by", "severity", "--by", "rule", "--by", "rule", "--top", "1"], root, env)
        Assertion(out.index("Top rules") < out.index("Severities"), "display order")
        Assertion("Top files" not in out and "Directories" not in out, "unselected sections shown")
        Assertion(out.count("Top rules") == 1 and " more" in out, "--top cut")
        severities: list[str] = out[out.index("Severities"):].splitlines()[1:5]
        Assertion.eq([line.split()[0] for line in severities], ["fatal", "major", "minor", "info"], "severities order")


def JT_stats_wording() -> None:
    """
        The text explains itself: totals with their meaning and the score, failing/all columns, rule titles, "(root)",
        "n/a" densities, rows without failing findings left out unless `--all-rows`, and a Next block with the
        commands to run.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        (root / "top.c").write_text("int top(void)\n{\n    return 0;\n}\n", encoding="utf-8")
        (root / "empty.c").write_text("", encoding="utf-8")
        _run(["check", "-s"], root, env)
        _, out, _ = _run(["stats"], root, env)
        for needle in ("at or above minor: these make jccs check fail", "never fail, read them by hand", "/100 (",
                       "failing  all", "C-G1     File header", "(root)", "per kLOC", "\nNext\n", "jccs explain C-G1",
                       "jccs history --graph", "below minor: never fails"):
            Assertion(needle in out, f"'{needle}' missing: {out!r}")
        Assertion("without failing findings (--all-rows)" in out, "rows without failing findings not summarised")
        _, every, _ = _run(["stats", "--all-rows"], root, env)
        Assertion("n/a" in every, f"density of a file without lines: {every!r}")
        Assertion("without failing findings" not in every and every.count("\n") > out.count("\n"), "--all-rows")
        document = json.loads(_run(["stats", "--json", "--by", "rule"], root, env)[1])
        Assertion(any(row["counted"] == 0 for row in document["sections"]["rule"]), "JSON keeps every row")
        Assertion(all("title" in row for row in document["sections"]["rule"]), "JSON rule titles")


def JT_stats_json() -> None:
    """
        `--json`: source "last" with the recorded run, totals, selected sections and truncation counts.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        code, out, _ = _run(["stats", "--json", "--by", "file", "--by", "directory"], root, env)
        document = json.loads(out)
        Assertion.eq(code, int(ExitCode.OK), "exit code")
        Assertion.eq((document["schema_version"], document["source"], document["run"]["scope"]), (STATS_SCHEMA_VERSION, "last", "full"), "header")
        Assertion.eq(document["totals"]["files"], 3, "files")
        Assertion.eq(sorted(document["sections"]), ["directory", "file"], "selected sections")
        Assertion.eq([row["name"] for row in document["sections"]["directory"]], ["src", "tests"], "directory rows")
        Assertion.eq(document["truncated"], {"file": 0, "directory": 0}, "truncation")
        counted = sum(row["counted"] for row in document["sections"]["file"])
        Assertion.eq(counted, document["totals"]["counted"], "counted per file adds up")


def JT_stats_graph() -> None:
    """
        `--graph` draws each section as bars (counted part, then the rest of the total) with the counts; refused
        with `--json`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        _, out, _ = _run(["stats", "--graph", "--by", "severity"], root, env)
        Assertion(out.count("Bars: █ failing  ░ not failing") == 1, f"legend: {out!r}")
        line: str = next(row for row in out.splitlines() if row.strip().startswith("major"))
        Assertion("█" in line and line.rstrip().endswith("1 of 1"), f"major bar: {line!r}")
        info: str = next(row for row in out.splitlines() if row.strip().startswith("info"))
        Assertion("░" in info and "█" not in info and "below minor: never fails" in info, f"info bar (never counted): {info!r}")
        code, _, err = _run(["stats", "--graph", "--json"], root, env)
        Assertion(code == int(ExitCode.USAGE) and "cannot be used together" in err, "--graph with --json")


def JT_stats_thresholds_and_refusals() -> None:
    """
        `--fail-on` recomputes what counts from the snapshot and `--min-severity` filters the tables; usage errors
        exit 2; no recorded check, or no global directory, exit 4; `-r` names another project.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        major = json.loads(_run(["stats", "--json", "--fail-on", "major"], root, env)[1])
        Assertion.eq((major["fail_on"], major["totals"]["counted"]), ("major", 1), "--fail-on major")
        shown = json.loads(_run(["stats", "--json", "--min-severity", "major", "--fail-on", "major", "--by", "severity"], root, env)[1])
        Assertion.eq(shown["sections"]["severity"][2]["total"], 0, "--min-severity hides minor rows")
        for argv in (["stats", "--top", "0"], ["stats", "--by", "nope"], ["stats", "src"], ["stats", "--include", "*.c"]):
            code, _, _ = _run(argv, root, env)
            Assertion.eq(code, int(ExitCode.USAGE), f"{argv}")
        other: Path = Path(directory) / "other"
        (other / ".git").mkdir(parents=True)
        code, _, err = _run(["stats"], other, env)
        Assertion(code == int(ExitCode.ENVIRONMENT) and "jccs check" in err, f"no recorded check: {err!r}")
        code, out, _ = _run(["stats", "-r", str(root), "--json"], other, env)
        Assertion(code == int(ExitCode.OK) and json.loads(out)["project"]["root"] == str(root), "-r another project")
        code, _, err = _run(["stats"], root, {})
        Assertion(code == int(ExitCode.ENVIRONMENT) and "JCCS_GLOBAL_DIR" in err, f"no global directory: {err!r}")


def JT_stats_rulesets() -> None:
    """
        `stats --by ruleset` counts the findings of each qualified set (plan 22, section 7); without `--by` the
        Rulesets section is shown only when the findings come from several sets; categories and sets are read from
        qualified rule IDs, and the snapshot records the sets of the run.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(
        [rule_ruleset(item) for item in ("jccs:epitech/functions/number_of_lines", "project:naming/no_foo", "jccs/syntax-error")],
        ["jccs:epitech", "project", INTERNAL_RULESET], "set of a rule ID",
    )
    Assertion.eq(
        [rule_category(item) for item in ("jccs:linux/global_scope/trailing_whitespace", "project:naming/no_foo", "jccs/syntax-error")],
        ["global_scope", "naming", "jccs"], "category of a rule ID",
    )
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        _, out, _ = _run(["stats", "--no-color"], root, env)
        Assertion("Rulesets" not in out, "Rulesets section with one set")
        _, out, _ = _run(["stats", "--no-color", "--by", "ruleset"], root, env)
        Assertion("Rulesets" in out and "\n  jccs:epitech " in out and "Top rules" not in out, out)
        document = json.loads(_run(["stats", "--json"], root, env)[1])
        Assertion.eq(document["run"]["rulesets"], {"c": "jccs:epitech", "make": "jccs:make"}, "sets of the snapshot")
        Assertion("ruleset" not in document["sections"], "JSON ruleset section with one set")
        Assertion(all(row["rule_id"].startswith("jccs:epitech/") for row in document["sections"]["rule"]), "rule IDs not qualified")
        Assertion("control_structures" in {row["name"] for row in document["sections"]["category"]}, "category not read from the qualified ID")
        config: Path = root / ".JCCS" / "jccs.ini"
        text: str = config.read_text(encoding="utf-8")
        text = re.sub(r"(\[rules\][^\[]*?\nenable =)[^\n]*", r"\1 C-C3", text, count=1)
        config.write_text(re.sub(r"(\[rulesets\][^\[]*?\nc =)[^\n]*", r"\1 linux", text, count=1), encoding="utf-8")
        _run(["check", "-s"], root, env)
        document = json.loads(_run(["stats", "--json"], root, env)[1])
        Assertion.eq(document["run"]["rulesets"], {"c": "jccs:linux"}, "sets of the linux snapshot")
        rows = {row["name"]: (row["counted"], row["total"]) for row in document["sections"]["ruleset"]}
        Assertion.eq(set(rows), {"jccs:epitech", "jccs:linux"}, "sets of a mixed run")
        Assertion.eq(rows["jccs:epitech"], (1, 1), "C-C3 counted under jccs:epitech")
        _, out, _ = _run(["stats", "--no-color"], root, env)
        Assertion(out.index("Categories") < out.index("Rulesets") < out.index("Directories"), "Rulesets section not shown in order")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `jccs stats` and the check snapshot (sources/insights/stats.py, sources/insights/snapshot.py,
# sources/subcommands/stats/).
JTT_JCCS_APPLICATION_Stats: JarTest = JarTest()
JTT_JCCS_APPLICATION_Stats.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Stats.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Stats))
