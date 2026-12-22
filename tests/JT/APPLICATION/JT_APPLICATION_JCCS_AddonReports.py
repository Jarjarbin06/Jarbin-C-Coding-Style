import io
import json
import sqlite3
import tempfile
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.discovery import AddonCandidate
from sources.application import main
from sources.constants import CONFIG_FILE_NAME, HISTORY_FILE_NAME
from sources.enums import ExitCode
from sources.insights.store import HistoryStore, RunRecord
from sources.outputs.html.renderer import SCRIPT
from sources.outputs.json.renderer import JSON_SCHEMA_VERSION
from sources.services import Services
from tests.JT.ADDONS.sandbox import AddonSandbox, addon_sandbox
from tests.JT.helpers import suite_exit_code


# Configuration of the addon project: the fake addon enabled, its preview rule turned on.
ADDON_CONFIG: str = "[jccs]\nversion = 3\n\n[addons]\nenable = fake\n\n[rules]\nenable = fake:*\n"

# Files of the test projects: one C file (one C-G1 finding) and one fake file (two FL-L1 findings with the addon).
FILES: dict[str, str] = {
    "main.c": "int main(void)\n{\n    return 0;\n}\n",
    "a.fake": "hello world this is long\n",
}

# Homepage given to the fake addon (SARIF `informationUri`).
HOMEPAGE: str = "https://example.org/fake"

# Report formats compared byte for byte between a vanilla run and a run with an installed, not enabled, addon.
VANILLA_FORMATS: tuple[str, ...] = ("text", "json", "sarif", "junit", "github", "html")


def _run(argv: list[str], cwd: Path, candidates: Sequence[AddonCandidate], env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """
        Run the entry point with injected addon candidates and in-memory streams.

        Parameters
        ----------
        argv : list[str]
            Command-line arguments.
        cwd : Path
            Working directory.
        candidates : Sequence[AddonCandidate]
            Addons JCCS can see.
        env : dict[str, str] | None
            Environment variables (default: none, so no global directory).

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    out: io.StringIO = io.StringIO()
    err: io.StringIO = io.StringIO()
    code: int = main(argv, Services(io.StringIO(), out, err, env or {}, cwd, addon_candidates=tuple(candidates)))
    return code, out.getvalue(), err.getvalue()


def _fake(sandbox: AddonSandbox, version: str = "1.2.0") -> Path:
    """
        The fake addon with its ruleset `fakelang` and a homepage.

        Parameters
        ----------
        sandbox : AddonSandbox
            The sandbox.
        version : str
            Distribution version.

        Returns
        ----------
        Path
            The source directory.
    """
    directory: Path = sandbox.fake_with_rules("fake", version)
    manifest: Path = directory / sandbox.packages[-1] / "addon.py"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("    issues=", f"    homepage=\"{HOMEPAGE}\",\n    issues=", 1), encoding="utf-8")
    return directory


@contextmanager
def _project(config: str = ADDON_CONFIG) -> Iterator[tuple[Path, AddonSandbox, dict[str, str]]]:
    """
        A project (git marker, `.JCCS/jccs.ini`, FILES), an addon sandbox and an environment with a global directory.

        Parameters
        ----------
        config : str
            Content of `.JCCS/jccs.ini` ("" writes none).

        Returns
        ----------
        Iterator[tuple[Path, AddonSandbox, dict[str, str]]]
            The project root, the sandbox and the environment.
    """
    with tempfile.TemporaryDirectory(prefix="jt-app-addon-reports-") as directory, addon_sandbox() as sandbox:
        root: Path = Path(directory).resolve() / "project"
        root.mkdir()
        (root / ".git").mkdir()
        if config:
            (root / ".JCCS").mkdir()
            (root / ".JCCS" / CONFIG_FILE_NAME).write_text(config, encoding="utf-8")
        for path, text in FILES.items():
            (root / path).write_text(text, encoding="utf-8")
        yield root, sandbox, {"JCCS_GLOBAL_DIR": str(Path(directory).resolve() / "global")}


def _report(fmt: str, root: Path, candidates: Sequence[AddonCandidate], *extra: str) -> str:
    """
        The report of one format of a `--ci` check (deterministic, no history); the HTML page is written with
        `--report` and read back.

        Parameters
        ----------
        fmt : str
            Report format.
        root : Path
            Project root.
        candidates : Sequence[AddonCandidate]
            Addons JCCS can see.
        *extra : str
            More arguments (`--no-addons` goes before the subcommand).

        Returns
        ----------
        str
            The report.
    """
    before: list[str] = [item for item in extra if item == "--no-addons"]
    after: list[str] = [item for item in extra if item != "--no-addons"]
    page: Path = root.parent / "report.html"
    output: list[str] = ["--report", str(page)] if fmt == "html" else ["--format", fmt]
    code, out, err = _run([*before, "check", "--ci", "--no-color", *output, *after], root, candidates)
    Assertion(code in (int(ExitCode.OK), int(ExitCode.FINDINGS)), f"{fmt}: exit {code}: {err}")
    return page.read_text(encoding="utf-8") if fmt == "html" else out


def _cache_hits(root: Path, candidates: Sequence[AddonCandidate], cache: Path) -> int:
    """
        Files a `--ci --cache <dir>` check takes from the cache.

        Parameters
        ----------
        root : Path
            Project root.
        candidates : Sequence[AddonCandidate]
            Addons JCCS can see.
        cache : Path
            Cache directory.

        Returns
        ----------
        int
            `summary.files.cache_hits` of the JSON report.
    """
    return int(json.loads(_report("json", root, candidates, "--cache", str(cache)))["summary"]["files"]["cache_hits"])


def _history_runs(root: Path, env: dict[str, str]) -> list[dict[str, Any]]:
    """
        Runs of `jccs history --json` (none when nothing was recorded).

        Parameters
        ----------
        root : Path
            Project root.
        env : dict[str, str]
            Environment (global directory).

        Returns
        ----------
        list[dict[str, Any]]
            The runs, newest first.
    """
    code, out, _ = _run(["history", "--json"], root, (), env)
    return json.loads(out)["runs"] if code == 0 and out.strip() else []


def JT_reports_vanilla_identical() -> None:
    """
        A vanilla project gives byte-identical reports in every format whether an addon is installed (not enabled)
        or not, and none of the addon keys, lines or attributes appear (ADD-13).

        Returns
        ----------
        None
            Nothing.
    """
    with _project("") as (root, sandbox, _):
        candidates = sandbox.candidates(_fake(sandbox))
        for fmt in VANILLA_FORMATS:
            Assertion.eq(_report(fmt, root, candidates), _report(fmt, root, ()), f"{fmt}: installed addon changed the report")
        text: str = _report("text", root, ())
        Assertion("Addons:" not in text and "Not checked:" not in text, "addon lines in a vanilla text report")
        document: dict[str, Any] = json.loads(_report("json", root, ()))
        Assertion.eq(list(document["tool"]), ["name", "version"], "vanilla tool keys")
        Assertion("languages" not in document["run"] and "addons" not in document["run"], "vanilla run keys")
        Assertion(all("language" not in item for item in document["diagnostics"]), "vanilla diagnostic keys")
        Assertion.eq(document["run"]["rulesets"], {"c": "jccs:epitech", "make": "jccs:make"}, "vanilla rulesets")
        sarif: dict[str, Any] = json.loads(_report("sarif", root, ()))
        Assertion("extensions" not in sarif["runs"][0]["tool"], "vanilla SARIF extensions")
        html: str = _report("html", root, ())
        Assertion("data-language" not in html and 'name="language"' not in html and f"<script>{SCRIPT}</script>" in html, "vanilla HTML")
        Assertion("addon." not in _report("junit", root, ()), "vanilla JUnit property")


def JT_reports_text_addons() -> None:
    """
        The text report starts with `Addons: <name> <version>` when an addon is enabled; `--no-addons` gives
        `Addons: disabled (--no-addons)` instead; `--quiet` keeps the header, `-qq` drops it.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox, _):
        candidates = sandbox.candidates(_fake(sandbox))
        lines: list[str] = _report("text", root, candidates).splitlines()
        Assertion.eq(lines[:2], ["Addons: fake 1.2.0", ""], "header")
        Assertion.eq(_report("text", root, candidates, "--no-addons").splitlines()[:2], ["Addons: disabled (--no-addons)", ""], "disabled header")


def JT_reports_text_skipped_language() -> None:
    """
        With `--no-addons`, a language of `[jccs] languages` that needs an addon is named under the header.

        Returns
        ----------
        None
            Nothing.
    """
    with _project(ADDON_CONFIG.replace("version = 3\n", "version = 3\nlanguages = c, fake\n", 1)) as (root, sandbox, _):
        candidates = sandbox.candidates(_fake(sandbox))
        lines: list[str] = _report("text", root, candidates, "--no-addons").splitlines()
        Assertion.eq(lines[:3], ["Addons: disabled (--no-addons)", "Not checked: fake (addons are disabled: --no-addons)", ""], "header")


def JT_reports_json_addons() -> None:
    """
        The JSON report names the addons (`tool.addons`), the languages of the run (`run.languages`) and of each
        diagnostic; `schema_version` is the current one. `run.rulesets` lists only the checked languages.

        Returns
        ----------
        None
            Nothing.
    """
    with _project(ADDON_CONFIG.replace("version = 3\n", "version = 3\nlanguages = c, fake\n", 1)) as (root, sandbox, _):
        candidates = sandbox.candidates(_fake(sandbox))
        document: dict[str, Any] = json.loads(_report("json", root, candidates))
        Assertion.eq(document["schema_version"], JSON_SCHEMA_VERSION, "schema version")
        Assertion.eq(document["tool"]["addons"], [{"name": "fake", "version": "1.2.0", "api": "1.0"}], "tool.addons")
        Assertion.eq(document["run"]["languages"], {"checked": ["c", "fake"], "skipped": [], "reason": None}, "run.languages")
        Assertion.eq(document["run"]["rulesets"], {"c": "jccs:epitech", "fake": "fake:fakelang"}, "rulesets of the checked languages")
        Assertion("addons" not in document["run"], "run.addons with enabled addons")
        languages: dict[str, set[str]] = {}
        for item in document["diagnostics"]:
            languages.setdefault(item["path"], set()).add(item["language"])
        Assertion.eq(languages, {"main.c": {"c"}, "a.fake": {"fake"}}, "diagnostics[].language")
        Assertion.eq(list(document["diagnostics"][0])[7:9], ["path", "language"], "language follows path")


def JT_reports_json_disabled() -> None:
    """
        A run with `--no-addons` of a project that enables addons records `run.addons: "disabled"`, its languages,
        and no `tool.addons`.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox, _):
        candidates = sandbox.candidates(_fake(sandbox))
        document: dict[str, Any] = json.loads(_report("json", root, candidates, "--no-addons"))
        Assertion.eq((document["run"]["addons"], list(document["tool"])), ("disabled", ["name", "version"]), "disabled")
        Assertion.eq(document["run"]["languages"], {"checked": ["c", "make"], "skipped": [], "reason": "--no-addons"}, "languages")
        Assertion.eq(document["run"]["rulesets"], {"c": "jccs:epitech", "make": "jccs:make"}, "rulesets")
        Assertion.eq(json.loads(_report("sarif", root, candidates, "--no-addons"))["runs"][0]["properties"]["addons"], "disabled", "SARIF")
        Assertion('<property name="addons" value="disabled" />' in _report("junit", root, candidates, "--no-addons"), "JUnit")


def JT_reports_sarif_extensions() -> None:
    """
        SARIF puts each addon in `tool.extensions` (name, version, homepage, its rules); results of an addon rule
        reference it through `rule.toolComponent`, the others keep `ruleIndex` into the driver.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox, _):
        candidates = sandbox.candidates(_fake(sandbox))
        run: dict[str, Any] = json.loads(_report("sarif", root, candidates))["runs"][0]
        extensions: list[dict[str, Any]] = run["tool"]["extensions"]
        Assertion.eq([(item["name"], item["version"], item["informationUri"]) for item in extensions], [("fake", "1.2.0", HOMEPAGE)], "extensions")
        Assertion.eq([rule["id"] for rule in extensions[0]["rules"]], ["fake:fakelang/lines/marker"], "extension rules")
        driver: list[str] = [rule["id"] for rule in run["tool"]["driver"]["rules"]]
        Assertion(all(not rule_id.startswith("fake:") for rule_id in driver) and "jccs:epitech/global_scope/file_header" in driver, "driver rules")
        Assertion(any(result["ruleId"].startswith("fake:") for result in run["results"]), "no result of the addon rule")
        for result in run["results"]:
            if result["ruleId"].startswith("fake:"):
                Assertion.eq((result["rule"], "ruleIndex" in result), ({"id": result["ruleId"], "index": 0, "toolComponent": {"index": 0}}, False), "addon result")
            else:
                Assertion.eq(driver[result["ruleIndex"]], result["ruleId"], "driver result")


def JT_reports_junit_property() -> None:
    """
        JUnit suites get one `addon.<name>` property per addon, after the rulesets.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox, _):
        candidates = sandbox.candidates(_fake(sandbox))
        document: ElementTree.Element = ElementTree.fromstring(_report("junit", root, candidates).encode("utf-8"))
        suites: list[ElementTree.Element] = list(document.iter("testsuite"))
        Assertion(len(suites) > 0, "no test suite")
        for suite in suites:
            names: list[tuple[str, str]] = [(item.get("name", ""), item.get("value", "")) for item in suite.iter("property")]
            Assertion.eq(names[-1], ("addon.fake", "1.2.0"), f"{suite.get('name')}: properties")


def JT_reports_github_summary() -> None:
    """
        Under GitHub Actions, the job summary has an `Addons:` line; the annotations do not change.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox, env):
        candidates = sandbox.candidates(_fake(sandbox))
        summary: Path = root.parent / "summary.md"
        github: dict[str, str] = {**env, "GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(root.parent / "outputs")}
        code, out, _ = _run(["check", "--ci", "--format", "github"], root, candidates, github)
        Assertion.eq(code, int(ExitCode.FINDINGS), "exit code")
        Assertion("\n\nAddons: fake 1.2.0\n" in summary.read_text(encoding="utf-8"), "summary line")
        Assertion("Addons" not in out, "annotations changed")


def JT_reports_html_language_filter() -> None:
    """
        The HTML header names the addons, items carry `data-language` and the toolbar has a language filter (several
        languages); the script filters on it.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox, _):
        candidates = sandbox.candidates(_fake(sandbox))
        html: str = _report("html", root, candidates)
        Assertion('<span class="addons">addons fake 1.2.0</span>' in html, "header")
        Assertion('data-language="fake"' in html and 'data-language="c"' in html, "item attributes")
        Assertion('<select name="language"><option value="">Every language</option><option value="c">c</option><option value="fake">fake</option></select>' in html, "filter")
        Assertion("item.dataset.language === language" in html and f"<script>{SCRIPT}</script>" not in html, "script")
        Assertion('<span class="addons">addons disabled</span>' in _report("html", root, candidates, "--no-addons"), "disabled header")


def JT_reports_cache_addon_version() -> None:
    """
        The cache is reused while the addon is unchanged, rebuilt once when its version changes, then reused again.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox, _):
        first = sandbox.candidates(_fake(sandbox, "1.2.0"))
        second = sandbox.candidates(_fake(sandbox, "1.3.0"))
        cache: Path = root.parent / "cache"
        counts: list[int] = [_cache_hits(root, candidates, cache) for candidates in (first, first, second, second, first)]
        Assertion.eq(counts, [0, 2, 0, 2, 0], "cache hits")


def JT_reports_history_addons() -> None:
    """
        History runs and snapshots record the addons; `history` notes runs with other addons; `--since-last` says
        when the previous run had other addons; `stats` shows the addons and `--by language`, also once the addon is
        no longer installed; a `--no-addons` run is not recorded.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox, env):
        first = sandbox.candidates(_fake(sandbox, "1.2.0"))
        second = sandbox.candidates(_fake(sandbox, "1.3.0"))
        Assertion.eq(_run(["check"], root, first, env)[0], int(ExitCode.FINDINGS), "first check")
        Assertion.eq([run["addons"] for run in _history_runs(root, env)], [{"fake": "1.2.0"}], "recorded addons")
        Assertion.eq(_run(["--no-addons", "check"], root, first, env)[0], int(ExitCode.FINDINGS), "check without addons")
        Assertion.eq(len(_history_runs(root, env)), 1, "--no-addons run recorded")
        code, out, _ = _run(["check", "--no-color", "--since-last"], root, second, env)
        Assertion("New: 0  Fixed: 0  (the previous run had other addons)\n" in out, f"since-last note: {out}")
        code, out, _ = _run(["history", "--no-color"], root, (), env)
        Assertion(out.endswith("\nRuns used other addons: fake 1.3.0; fake 1.2.0.\n"), f"history note: {out}")
        code, out, _ = _run(["stats", "--no-color", "--by", "language"], root, (), env)
        Assertion("  addons           fake 1.3.0  enabled in the recorded check\n" in out, f"stats addons: {out}")
        Assertion("Languages  failing  all\n  fake           2    2\n  c              1    5\n" in out, f"stats languages: {out}")
        code, out, _ = _run(["stats", "--json", "--by", "rule"], root, (), env)
        document: dict[str, Any] = json.loads(out)
        Assertion.eq(document["run"]["addons"], {"fake": "1.3.0"}, "stats run addons")
        rows: dict[str, str] = {row["name"]: row["title"] for row in document["sections"]["rule"]}
        Assertion.eq(rows.get("FL-L1"), "Marker", "title of an uninstalled addon rule")
        code, out, _ = _run(["stats", "--no-color"], root, (), env)
        Assertion("\nLanguages  failing  all\n" in out, "default Languages section with addons")


def JT_reports_history_late_column() -> None:
    """
        A schema 3 history store created without `runs.addons` is read with empty addons, and gets the column from
        the next writer, which then records the addons.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory(prefix="jt-app-addon-history-") as directory:
        folder: Path = Path(directory)
        record: RunRecord = RunRecord("2026-12-10T10:00:00Z", "3.0.0", "full", 1, 1, 0, 0, 0, 0, 0, 0, 0, 100, "A", 0, "minor", 0, 1, "-", "-", "0" * 16)
        writer: HistoryStore | None = HistoryStore.open_writer(folder)
        if writer is None:
            Assertion(False, "no history writer")
            return
        writer.connection.execute("ALTER TABLE runs DROP COLUMN addons")
        writer.close()
        connection: sqlite3.Connection = sqlite3.connect(folder / HISTORY_FILE_NAME)
        connection.execute("INSERT INTO projects VALUES ('p', ?, 'p', ?, ?)", (str(folder), record.started_at, record.started_at))
        connection.execute(
            "INSERT INTO runs (project_id, started_at, version, scope, files, lines, counted, review, fatal, major, minor, info, hidden, score, grade, "
            "exit_code, fail_on, strict, duration_ms, git_branch, git_commit, selection) VALUES ('p', ?, '3.0.0', 'full', 1, 1, 0, 0, 0, 0, 0, 0, 0, "
            "100, 'A', 0, 'minor', 0, 1, '-', '-', ?)", (record.started_at, record.selection),
        )
        connection.commit()
        connection.close()
        reader: HistoryStore | None = HistoryStore.open_reader(folder)
        if reader is None:
            Assertion(False, "no history reader")
            return
        try:
            Assertion.eq([run.record.addon_map() for run in reader.runs("p")], [{}], "old row read without addons")
        finally:
            reader.close()
        writer = HistoryStore.open_writer(folder)
        if writer is None:
            Assertion(False, "no history writer after the old row")
            return
        try:
            writer.record("p", folder, replace(record, addons="{\"fake\":\"1.2.0\"}"), 10)
            Assertion.eq([run.record.addon_map() for run in writer.runs("p")], [{"fake": "1.2.0"}, {}], "column added and written")
        finally:
            writer.close()


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the addon parts of the reports, the cache key and the history (plan 18, sections 10.4 to 10.6, 11.6).
JTT_JCCS_APPLICATION_AddonReports: JarTest = JarTest()
JTT_JCCS_APPLICATION_AddonReports.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_AddonReports.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_AddonReports))
