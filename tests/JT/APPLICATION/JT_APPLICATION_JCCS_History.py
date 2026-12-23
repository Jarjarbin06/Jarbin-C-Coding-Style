import io
import json
import os
import shutil
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.application import main
from sources.constants import (
    HISTORY_FILE_NAME,
    HISTORY_SCHEMA_VERSION,
    HISTORY_RESTART_NOTE,
    LEGACY_HISTORY_FILE_NAME,
    LEGACY_SNAPSHOT_DIRECTORY_NAME,
    SCHEMA_VERSION,
    SNAPSHOT_DIRECTORY_NAME,
)
from sources.insights.store import HistoryStore, project_id
from sources.services import Services
from tests.JT.helpers import suite_exit_code


# Header every sample C file starts with (C-G1).
HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** sample\n** File description:\n** Sample file.\n*/\n\n"

# A source file with one major finding (C-C3 goto) and one minor finding (C-G7 trailing space).
DIRTY_SOURCE: str = HEADER + "int main(void)\n{\n    goto end;\nend:\n    return 0; \n}\n"

# A clean source file.
CLEAN_SOURCE: str = HEADER + "int main(void)\n{\n    return 0;\n}\n"


class TerminalStream(io.StringIO):
    """
        In-memory stream that claims to be a terminal (confirmation prompts).
        (io.StringIO -> TerminalStream)
    """

    def isatty(self) -> bool:
        """
            Always a terminal.

            Returns
            ----------
            bool
                True.
        """
        return True


def _run(argv: list[str], cwd: Path, env: dict[str, str], stdin: io.StringIO | None = None, stdout: io.StringIO | None = None) -> tuple[int, str, str]:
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
        stdin : io.StringIO | None
            Standard input (default: empty).
        stdout : io.StringIO | None
            Standard output (default: a new buffer).

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    out: io.StringIO = stdout or io.StringIO()
    err: io.StringIO = io.StringIO()
    code: int = main(argv, Services(stdin or io.StringIO(), out, err, env, cwd))
    return code, out.getvalue() if isinstance(out, io.StringIO) else "", err.getvalue()


def _project(directory: Path, source: str = DIRTY_SOURCE) -> Path:
    """
        Create a project (git root marker plus one source file).

        Parameters
        ----------
        directory : Path
            Project root to create.
        source : str
            Content of src/main.c.

        Returns
        ----------
        Path
            The resolved root.
    """
    (directory / ".git").mkdir(parents=True)
    (directory / "src").mkdir()
    (directory / "src" / "main.c").write_text(source, encoding="utf-8")
    return directory.resolve()


def _runs(global_directory: Path, root: Path, all_scopes: bool = True) -> list[str]:
    """
        Scopes of the recorded runs of a project, newest first.

        Parameters
        ----------
        global_directory : Path
            Global directory.
        root : Path
            Project root.
        all_scopes : bool
            Whether partial runs are listed.

        Returns
        ----------
        list[str]
            The scopes.
    """
    store = HistoryStore.open_reader(global_directory)
    if store is None:
        return []
    try:
        return [run.record.scope for run in store.runs(project_id(root), all_scopes=all_scopes)]
    finally:
        store.close()


def JT_history_recording() -> None:
    """
        `check` records full and partial runs (also with --exit-zero), not with --no-history, --ci, --stdin or
        --fix --diff, and not without a global directory; the store is created private on the first record.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        base: Path = Path(temporary)
        root: Path = _project(base / "project")
        store: Path = base / "global"
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(store)}
        Assertion.eq(_run(["check"], root, {})[0], 84, "check without HOME")
        Assertion(not store.exists(), "store created without a global directory")
        for argv in (["check", "--no-history"], ["check", "--ci"], ["check", "--stdin", "--stdin-filename", "src/main.c"], ["check", "--fix", "--diff"]):
            _run(argv, root, env)
            Assertion(not store.exists(), f"recorded: {argv}")
        _, _, err = _run(["check"], root, env)
        Assertion.eq(err, "", "warning on a normal record")
        Assertion.eq(_run(["check", "--exit-zero"], root, env)[0], 0, "exit-zero")
        _run(["check", "src/main.c"], root, env)
        _run(["check", "--only", "jccs:epitech/control_structures/goto"], root, env)
        Assertion.eq(_runs(store, root), ["partial", "partial", "full", "full"], "recorded scopes")
        Assertion.eq((os.stat(store).st_mode & 0o777, os.stat(store / HISTORY_FILE_NAME).st_mode & 0o777), (0o700, 0o600), "modes")
        reader = HistoryStore.open_reader(store)
        assert reader is not None
        newest = reader.runs(project_id(root))[0].record
        reader.close()
        Assertion.eq((newest.counted, newest.major, newest.minor, newest.exit_code, newest.files), (2, 1, 1, 84, 1), "row counts")
        Assertion(newest.hidden > 0 and 0 < newest.score < 100, "hidden and score")


def JT_history_settings() -> None:
    """
        `[jccs] history = false` in the project or in the global config stops recording (global false wins); an
        invalid global config is ignored with a warning; a relative JCCS_GLOBAL_DIR or a corrupt store only warns;
        `[history] limit` prunes the oldest runs.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        base: Path = Path(temporary)
        root: Path = _project(base / "project")
        store: Path = base / "global"
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(store)}
        _run(["check"], root, env)
        config: Path = root / ".JCCS" / "jccs.ini"
        original: str = config.read_text(encoding="utf-8")
        config.write_text("[jccs]\nhistory = false\n", encoding="utf-8")
        _run(["check"], root, env)
        Assertion.eq(len(_runs(store, root)), 1, "project history = false")
        config.write_text("[jccs]\nhistory = true\n\n[history]\nlimit = 10\n", encoding="utf-8")
        (store / "config.ini").write_text("[jccs]\nhistory = false\n", encoding="utf-8")
        _run(["check"], root, env)
        Assertion.eq(len(_runs(store, root)), 1, "global history = false lost against the project")
        (store / "config.ini").write_text("[jccs]\nfail_on = info\n", encoding="utf-8")
        code, _, err = _run(["check"], root, env)
        Assertion(code == 84 and "global config ignored" in err, f"invalid global config: {err!r}")
        Assertion.eq(len(_runs(store, root)), 2, "run not recorded with an ignored global config")
        for flag in ("--no-history", "--ci"):
            _, _, err = _run(["check", flag], root, env)
            Assertion.eq(err.count("global config ignored"), 1, f"warning with {flag}: {err!r}")
        (store / "config.ini").unlink()
        for _ in range(12):
            _run(["check", "-s"], root, env)
        Assertion.eq(len(_runs(store, root)), 10, "limit not applied")
        config.write_text(original, encoding="utf-8")
        code, _, err = _run(["check"], root, {"JCCS_GLOBAL_DIR": "relative"})
        Assertion(code == 84 and "history not recorded" in err, "relative JCCS_GLOBAL_DIR")
        shutil.rmtree(store)
        store.mkdir()
        (store / HISTORY_FILE_NAME).write_bytes(b"garbage" * 200)
        code, _, err = _run(["check"], root, env)
        Assertion(code == 84 and "history not recorded" in err, "corrupt store")
        Assertion.eq(_run(["check", "--super-silent"], root, env)[2], "", "warning under --super-silent")
        Assertion.eq(_run(["history"], root, env)[0], 4, "history of a corrupt store")


def JT_history_listing() -> None:
    """
        `history` prints "no history yet", the table of full runs (newest first, delta), every scope with
        --all-scopes, --limit, --since, JSON; it never creates the store.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        base: Path = Path(temporary)
        root: Path = _project(base / "project")
        store: Path = base / "global"
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(store)}
        Assertion.eq(_run(["history"], root, env)[:2], (0, "no history yet\n"), "empty history")
        Assertion(not store.exists(), "history created the store")
        _run(["check"], root, env)
        (root / "src" / "main.c").write_text(CLEAN_SOURCE, encoding="utf-8")
        _run(["check"], root, env)
        _run(["check", "src/main.c"], root, env)
        code, out, _ = _run(["history"], root / "src", env)
        lines: list[str] = out.splitlines()
        Assertion(code == 0 and lines[0].startswith(f"jccs history  {root}  (full runs"), f"title: {lines[:1]}")
        Assertion(lines[2].startswith("Date ") and "Counted" in lines[2] and "Delta" in lines[2], "header")
        Assertion.eq(len(lines), 5, "full rows")
        Assertion(" -2 " in lines[3] and lines[4].split()[-2] == "-", f"deltas: {lines[3:]}")
        Assertion.eq(len(_run(["history", "--all-scopes"], root, env)[1].splitlines()), 6, "all scopes")
        Assertion.eq(len(_run(["history", "--limit", "1"], root, env)[1].splitlines()), 4, "limit")
        Assertion.eq(len(_run(["history", "--since", "1h"], root, env)[1].splitlines()), 5, "since duration")
        Assertion.eq(_run(["history", "--since", "2999-01-01"], root, env)[1], "no history yet\n", "since a future date")
        payload = json.loads(_run(["history", "--json", "--all-scopes"], root, env)[1])
        Assertion.eq((payload["schema_version"], payload["project"]["root"], payload["scopes"]), (HISTORY_SCHEMA_VERSION, str(root), ["full", "partial"]), "JSON header")
        Assertion.eq([run["scope"] for run in payload["runs"]], ["partial", "full", "full"], "JSON runs")
        Assertion.eq((payload["runs"][1]["counted"], payload["runs"][1]["delta"], payload["runs"][2]["delta"]), (0, -2, None), "JSON deltas")
        Assertion("message" not in json.dumps(payload), "message stored")
        rules: list[dict[str, int] | None] = [run["rules"] for run in payload["runs"]]
        sums: list[int] = [sum(run[level] for level in ("fatal", "major", "minor", "info")) for run in payload["runs"]]
        Assertion(all(rule is not None and sum(rule.values()) == total and all(name.startswith("jccs:") for name in rule) for rule, total in zip(rules, sums)), f"JSON rules: {rules}")
        Assertion(set(rules[2]) > set(rules[1]), f"rules fixed between the two full runs: {rules}")


def JT_history_graph_and_projects() -> None:
    """
        `--graph` draws one column per run (COLUMNS caps it), `--metric` changes the series, ASCII levels when the
        output is not UTF-8; `--projects` lists every project and marks the missing ones.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        base: Path = Path(temporary)
        root: Path = _project(base / "project")
        other: Path = _project(base / "other", CLEAN_SOURCE)
        store: Path = base / "global"
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(store), "COLUMNS": "40"}
        _run(["check"], root, env)
        (root / "src" / "main.c").write_text(CLEAN_SOURCE, encoding="utf-8")
        _run(["check"], root, env)
        _run(["check"], other, env)
        lines: list[str] = _run(["history", "--graph"], root, env)[1].splitlines()
        Assertion(lines[0].startswith("counted  2 full runs  max 2  min 0  last 0"), f"graph title: {lines[0]}")
        Assertion.eq(lines[1], "█▁", "graph levels")
        lines = _run(["history", "--graph", "--metric", "severity"], root, env)[1].splitlines()
        Assertion.eq([line.split()[0] for line in lines[1:5]], ["fatal", "major", "minor", "info"], "severity rows")
        lines = _run(["history", "--graph", "--metric", "score"], root, env)[1].splitlines()
        Assertion(lines[0].startswith("score  2 full runs  max 100"), "score graph")
        ascii_stream: io.TextIOWrapper = io.TextIOWrapper(io.BytesIO(), encoding="latin-1")
        _run(["history", "--graph"], root, env, stdout=ascii_stream)  # type: ignore[arg-type]
        ascii_stream.seek(0)
        Assertion.eq(ascii_stream.read().splitlines()[1], "#_", "ASCII levels")
        listing: str = _run(["history", "--projects"], root, env)[1]
        Assertion(listing.startswith("Path ") and str(other) in listing and "PASSED" in listing, f"projects: {listing!r}")
        (other / "src" / "main.c").unlink()
        (other / "src").rmdir()
        (other / ".git").rmdir()
        (other / ".JCCS").rename(base / "moved")
        other.rmdir()
        Assertion(f"{other} (missing)" in _run(["history", "--projects"], root, env)[1], "missing project")
        projects = json.loads(_run(["history", "--projects", "--json"], root, env)[1])["projects"]
        Assertion.eq(sorted((item["missing"], item["result"]) for item in projects), [(False, "passed"), (True, "passed")], "JSON projects")


def JT_history_restart_and_rulesets() -> None:
    """
        3.0.0 starts a new history (plan 22, section 9): it writes `history-3.sqlite` (schema 3) and `projects-3/`,
        never opens nor changes the 2.x files, and `history` says once, while the project has no new run, where the
        2.x runs are kept. Runs record their sets; runs with other sets are not compared (no delta, a note under the
        table, left out of the chart with a note).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        base: Path = Path(temporary)
        root: Path = _project(base / "project")
        store: Path = base / "global"
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(store), "COLUMNS": "40"}
        Assertion.eq((HISTORY_FILE_NAME, SNAPSHOT_DIRECTORY_NAME, SCHEMA_VERSION), ("history-3.sqlite", "projects-3", 5), "3.0.0 store names, schema 5 since 3.9.0")
        store.mkdir()
        legacy: Path = store / LEGACY_HISTORY_FILE_NAME
        legacy.write_bytes(b"2.x history kept as is" * 50)
        (store / LEGACY_SNAPSHOT_DIRECTORY_NAME).mkdir()
        (store / LEGACY_SNAPSHOT_DIRECTORY_NAME / "0123456789abcdef.json").write_text("{not read}", encoding="utf-8")
        note: str = HISTORY_RESTART_NOTE.format(path=legacy) + "\n"
        Assertion.eq(note, f"History starts again with JCCS 3.0.0 (rule IDs changed); 2.x runs are kept in {legacy}.\n", "note text")
        Assertion.eq(_run(["history"], root, env)[:2], (0, note + "no history yet\n"), "note without a new run")
        Assertion.eq(_run(["history", "--projects"], root, env)[1], note + "no history yet\n", "note of --projects")
        Assertion(note not in _run(["history", "--json"], root, env)[1], "note in JSON")
        code, _, err = _run(["check"], root, env)
        Assertion(code == 84 and err == "", f"check next to a 2.x store: {err!r}")
        Assertion((store / HISTORY_FILE_NAME).is_file() and any((store / SNAPSHOT_DIRECTORY_NAME).glob("*.json")), "3.0.0 files not written")
        Assertion.eq(legacy.read_bytes(), b"2.x history kept as is" * 50, "2.x store changed")
        out: str = _run(["history"], root, env)[1]
        Assertion("History starts again" not in out and out.startswith("jccs history"), f"note after the first run: {out}")
        _run(["check", "--ruleset", "linux"], root, env)
        _run(["check", "--ruleset", "linux"], root, env)
        payload = json.loads(_run(["history", "--json"], root, env)[1])
        Assertion.eq([run["rulesets"] for run in payload["runs"]], [{"c": "jccs:linux"}, {"c": "jccs:linux"}, {"c": "jccs:epitech", "make": "jccs:make"}], "recorded sets (jccs:make follows epitech)")
        Assertion.eq([run["delta"] for run in payload["runs"]], [0, None, None], "delta across sets")
        lines: list[str] = _run(["history"], root, env)[1].splitlines()
        Assertion.eq(lines[-1], "Runs are compared only with the same rulesets (Delta -): c=linux; c=epitech, make=make.", "table note")
        lines = _run(["history", "--graph"], root, env)[1].splitlines()
        Assertion(lines[0].startswith("counted  2 full runs"), f"chart mixes sets: {lines[0]}")
        Assertion.eq(lines[-1], "1 run(s) with other rulesets left out; the chart shows the runs with c=linux.", "chart note")
        Assertion("Runs are compared" not in _run(["history", "--limit", "2"], root, env)[1], "note with one set listed")


def JT_history_forget() -> None:
    """
        `--forget` asks on a terminal (y or yes confirms), refuses without terminal and without -y, forgets one
        project or every project with --all, and never creates the store.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        base: Path = Path(temporary)
        root: Path = _project(base / "project")
        other: Path = _project(base / "other")
        store: Path = base / "global"
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(store)}
        Assertion.eq(_run(["history", "--forget", "-y"], root, env)[:2], (0, "nothing to forget\n"), "forget without store")
        Assertion(not store.exists(), "forget created the store")
        for project in (root, root, other):
            _run(["check"], project, env)
        Assertion.eq(_run(["history", "--forget"], root, env)[0], 2, "forget without terminal")
        code, out, _ = _run(["history", "--forget"], root, env, stdin=TerminalStream("n\n"), stdout=TerminalStream())
        Assertion(code == 0 and out.endswith("nothing forgotten\n") and f"Forget 2 runs of {root}? [y/N] " in out, f"declined: {out!r}")
        code, out, _ = _run(["history", "--forget"], root, env, stdin=TerminalStream("yes\n"), stdout=TerminalStream())
        Assertion(code == 0 and out.endswith(f"forgot 2 runs of {root}\n"), f"confirmed: {out!r}")
        Assertion.eq(_runs(store, root), [], "runs kept")
        Assertion.eq(len(_runs(store, other)), 1, "other project forgotten")
        Assertion.eq(_run(["history", "--forget", "--all", "-r", str(other)], root, env)[0], 2, "--all with -r")
        payload = json.loads(_run(["history", "--forget", "--all", "-y", "--json"], root, env)[1])
        Assertion.eq([item["runs"] for item in payload["forgotten"]], [1], "forget all")
        Assertion.eq(_run(["history", "--projects"], root, env)[1], "no history yet\n", "projects left")


def JT_history_refusals() -> None:
    """
        Refused combinations exit 2 (plan 13, H1 to H8).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        root: Path = Path(temporary).resolve()
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(root / "global")}
        cases: list[list[str]] = [
            ["history", "--graph", "--json"],
            ["history", "--forget", "--graph"],
            ["history", "--forget", "--projects"],
            ["history", "--forget", "--limit", "3"],
            ["history", "--forget", "--since", "7d"],
            ["history", "--forget", "--all-scopes"],
            ["history", "--all"],
            ["history", "-y"],
            ["history", "--metric", "score"],
            ["history", "--projects", "--graph"],
            ["history", "--projects", "--since", "1d"],
            ["history", "--projects", "--all-scopes"],
            ["history", "--limit", "-1"],
            ["history", "--since", "yesterday"],
            ["history", "--graph", "--metric", "speed"],
            ["history", "extra"],
        ]
        for argv in cases:
            Assertion.eq(_run(argv, root, env)[0], 2, f"accepted: {argv}")
        Assertion.eq(_run(["history"], root, {"JCCS_GLOBAL_DIR": "relative"})[0], 4, "relative JCCS_GLOBAL_DIR")
        Assertion.eq(_run(["history"], root, {})[:2], (4, ""), "no global directory (plan 37, HARDEN-36)")



def JT_history_long_run_estimate() -> None:
    """
        The long-run estimate of `jccs check` uses the last recorded full run of the project when it is slower per
        file than the size model; without a recorded run it uses the file sizes; a relative JCCS_GLOBAL_DIR never
        stops the estimate.

        Returns
        ----------
        None
            Nothing.
    """
    import sources.engine.forecast as forecast

    with tempfile.TemporaryDirectory() as temporary:
        base: Path = Path(temporary)
        root: Path = _project(base / "project")
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(base / "global")}
        saved: tuple[float, float] = (forecast.LONG_RUN_SECONDS, forecast.SECONDS_PER_BYTE)
        forecast.LONG_RUN_SECONDS, forecast.SECONDS_PER_BYTE = 0.0, 0.0
        try:
            first: str = _run(["check", "--no-cache"], root, env)[2]
            second: str = _run(["check", "--no-cache"], root, env)[2]
            relative: tuple[int, str, str] = _run(["check", "--no-cache"], root, {"JCCS_GLOBAL_DIR": "relative"})
        finally:
            forecast.LONG_RUN_SECONDS, forecast.SECONDS_PER_BYTE = saved
        Assertion("(estimated from the file sizes)" in first, f"first run: {first!r}")
        Assertion("(estimated from the last run)" in second, f"second run: {second!r}")
        Assertion(relative[0] == 84 and "(estimated from the file sizes)" in relative[2], f"relative directory: {relative!r}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/subcommands/history/ and of the recording of check runs.
JTT_JCCS_APPLICATION_History: JarTest = JarTest()
JTT_JCCS_APPLICATION_History.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_History.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_History))
