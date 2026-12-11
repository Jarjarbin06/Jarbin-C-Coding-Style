import json
import re
import tempfile
from collections.abc import Awaitable, Callable, Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.ui.jobs import Job, JobKind, JobState
from tests.JT.UI.fakes_check import run_cli, set_settings, without_time
from tests.JT.UI.fakes_fixes import FIX_SOURCE, OTHER_SOURCE
from tests.JT.UI.helpers import CLEAN_SOURCE, DIRTY_SOURCE, make_app, make_project, run_pilot, show_tab, temporary_global, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Journal ids (`20261209T221127Z-8629a5`), normalised before comparison (ui/11 section 7.2).
JOURNAL_ID: re.Pattern[str] = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{6}")

# ISO dates and times, normalised before comparison.
ISO_TIME: re.Pattern[str] = re.compile(r"\d{4}-\d{2}-\d{2}[T ][\d:.,]+(Z|[+-]\d{2}:?\d{2})?")

# Epoch timestamps (status file, manifests), normalised before comparison.
EPOCH: re.Pattern[str] = re.compile(r"\b\d{9,}(\.\d+)?\b")

# Files whose bytes depend on time only: compared by presence.
OPAQUE_SUFFIXES: tuple[str, ...] = (".sqlite", ".sqlite-wal", ".sqlite-shm", ".jar-log", ".log")

# Colour escape sequences of the console output (the console keeps colours).
ANSI: re.Pattern[str] = re.compile(r"\x1b\[[0-9;]*m")

# Exit codes of a job that ends `done` (UIJ-01); other codes end `failed`.
DONE_CODES: frozenset[int] = frozenset({0, 10, 84})

# Job kinds compared by state only (see `Ran.state_only`).
STATE_ONLY_KINDS: frozenset[JobKind] = frozenset({JobKind.READ, JobKind.EXPORT})

# Fields of the history JSON derived from the absolute root (the project id), left out of the comparison.
PATH_DERIVED_KEYS: frozenset[str] = frozenset({"id", "project_id"})

# Separator of the commands of one job argv (rule saves run several `jccs rule` lines).
COMMAND_SEPARATOR: str = "&&"


@dataclass(frozen=True, slots=True)
class Side:
    """
        One side of a parity case: a project root and its global directory environment.
        (dataclass)

        Attributes
        ----------
        root : Path
            Project root (or the directory the project is created in).
        env : dict[str, str]
            Environment from `temporary_global`.
    """

    root: Path
    env: dict[str, str]

    @property
    def global_dir(self) -> str:
        """
            The global directory.

            Returns
            ----------
            str
                Its path.
        """
        return self.env["JCCS_GLOBAL_DIR"]


@dataclass(frozen=True, slots=True)
class Ran:
    """
        A finished job of the UI side, as replayed on the command-line side.
        (dataclass)

        Attributes
        ----------
        argv : tuple[str, ...]
            Job argv.
        code : int
            Exit code of the job.
        stdout : str
            Its standard output.
        cwd : Path | None
            Its working directory.
        console : bool
            Whether it is a console job (its stdout is the command's own).
        state_only : bool
            Whether only its state is compared (UIJ-01): read and export jobs may work on the report in memory (an
            export renders it, `Prepare fixes` computes the `--diff` preview), so their exit code is not the verdict.
    """

    argv: tuple[str, ...]
    code: int
    stdout: str
    cwd: Path | None
    console: bool
    state_only: bool


def normalise(text: str, *sides: Side) -> str:
    """
        Text with the temporary roots, journal ids and times replaced by markers.

        Parameters
        ----------
        text : str
            The text.
        *sides : Side
            Sides whose roots are replaced.

        Returns
        ----------
        str
            The normalised text.
    """
    for side in sides:
        text = text.replace(side.global_dir, "<global>").replace(str(Path(side.env["HOME"])), "<home>").replace(str(side.root), "<root>")
    text = ANSI.sub("", text)
    text = JOURNAL_ID.sub("<journal>", text)
    text = ISO_TIME.sub("<time>", text)
    return EPOCH.sub("<epoch>", text).rstrip()


def project_tree(side: Side) -> dict[str, str]:
    """
        Normalised content of every file of a project, by normalised relative path (QA-17): JSON documents without
        their time fields, opaque files (cache, logs) by presence only.

        Parameters
        ----------
        side : Side
            The side.

        Returns
        ----------
        dict[str, str]
            Content by path.
    """
    result: dict[str, str] = {}
    logs: int = 0
    for path in sorted(side.root.rglob("*")):
        if not path.is_file():
            continue
        relative: str = normalise(path.relative_to(side.root).as_posix(), side)
        if path.suffix in OPAQUE_SUFFIXES or relative.startswith(".JCCS/logs/"):
            if relative.startswith(".JCCS/logs/"):
                logs += 1
                relative = f".JCCS/logs/<log {logs}>"
            result[relative] = "<opaque>"
            continue
        raw: bytes = path.read_bytes()
        try:
            text: str = raw.decode("utf-8")
        except UnicodeDecodeError:
            result[relative] = f"<binary {len(raw)}>"
            continue
        if path.suffix in (".json", ".sarif"):
            try:
                text = json.dumps(without_time(json.loads(text)), sort_keys=True)
            except ValueError:
                pass
        result[relative] = normalise(text, side)
    return result


def tree_difference(left: Mapping[str, str], right: Mapping[str, str]) -> str:
    """
        Readable difference of two trees ("" when equal).

        Parameters
        ----------
        left : Mapping[str, str]
            UI tree.
        right : Mapping[str, str]
            Command-line tree.

        Returns
        ----------
        str
            The difference.
    """
    lines: list[str] = []
    for path in sorted(set(left) | set(right)):
        if path not in right:
            lines.append(f"only in the UI project: {path}")
        elif path not in left:
            lines.append(f"only in the command-line project: {path}")
        elif left[path] != right[path]:
            lines.append(f"differs: {path}\n  ui:  {left[path][:400]!r}\n  cli: {right[path][:400]!r}")
    return "\n".join(lines)


def finished_jobs(app: Any) -> list[Ran]:
    """
        Jobs of the session that ran to their end (cancelled and refused ones are left out), oldest first.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        list[Ran]
            The jobs.
    """
    jobs: list[Job] = sorted(app.jobs.jobs, key=lambda job: job.id)
    return [Ran(job.argv, int(job.exit_code) if job.exit_code is not None else -1, job.output.text("stdout"), job.spec.cwd,
                job.kind is JobKind.CONSOLE, job.kind in STATE_ONLY_KINDS)
            for job in jobs if job.state in (JobState.DONE, JobState.FAILED) and job.argv]


def replay(ran: list[Ran], ui: Side, cli: Side) -> list[str]:
    """
        Run every job argv of the UI side through the entry point on the command-line side, in the same order, with
        the UI root replaced by the command-line root; returns the differences of exit code and of stdout (for the
        console jobs, whose stdout is the command's own).

        Parameters
        ----------
        ran : list[Ran]
            UI jobs.
        ui : Side
            UI side.
        cli : Side
            Command-line side.

        Returns
        ----------
        list[str]
            The differences (empty when every job matched).
    """
    problems: list[str] = []
    for job in ran:
        commands: list[list[str]] = [[]]
        for part in job.argv:
            if part == COMMAND_SEPARATOR:
                commands.append([])
            else:
                commands[-1].append(part.replace(str(ui.root), str(cli.root)))
        cwd: Path = Path(str(job.cwd).replace(str(ui.root), str(cli.root))) if job.cwd is not None else cli.root
        code: int = 0
        stdout: str = ""
        for command in commands:
            code, out, err = run_cli(command, cli.env, cwd if cwd.is_dir() else cli.root)
            stdout += out
            if code not in (0, 10, 84):
                break
        if job.state_only and (code in DONE_CODES) != (job.code in DONE_CODES):
            problems.append(f"state of {' '.join(job.argv)}: ui exit {job.code}, command line {code} ({err.strip()[:300]})")
        elif not job.state_only and code != job.code:
            problems.append(f"exit code of {' '.join(job.argv)}: ui {job.code}, command line {code} ({err.strip()[:300]})")
        elif job.console and normalise(job.stdout, ui) != normalise(stdout, cli):
            problems.append(f"stdout of {' '.join(job.argv)}:\n  ui:  {normalise(job.stdout, ui)[:400]!r}\n  cli: {normalise(stdout, cli)[:400]!r}")
    return problems


def history_projects(side: Side) -> str:
    """
        `history --projects --json` of a side, without time fields and path-derived ids, normalised.

        Parameters
        ----------
        side : Side
            The side.

        Returns
        ----------
        str
            The document.
    """
    code, out, err = run_cli(["history", "--projects", "--json"], side.env, side.root)
    Assertion.eq(code, 0, f"history --projects --json failed: {err.strip()[:300]}")
    Assertion(bool(out.strip()), "history --projects --json printed nothing")
    document: Any = without_time(json.loads(out or "null"))
    for project in (document or {}).get("projects", []):
        for key in PATH_DERIVED_KEYS:
            project.pop(key, None)
    return normalise(json.dumps(document, sort_keys=True), side)


def run_parity(files: Mapping[str, str] | None, scenario: Callable[[Any, Any, Side], Awaitable[Any]], *,
               open_project: bool = True, jccs: bool = True, setup: Callable[[Side], None] | None = None) -> tuple[list[Ran], Side, Side, Any, dict[str, str]]:
    """
        Build two identical projects, run a UI scenario on the first and replay its jobs on the second through the
        entry point (UIQ-07): asserts equal exit codes and equal normalised project trees.

        Parameters
        ----------
        files : Mapping[str, str] | None
            Files of the projects.
        scenario : Callable[[Any, Any, Side], Awaitable[Any]]
            `async def scenario(app, pilot, ui_side)`; it ends when its jobs are finished.
        open_project : bool
            Whether the app starts on the project (else without a project).
        jccs : bool
            Whether the projects have `.JCCS/`.
        setup : Callable[[Side], None] | None
            Run on both sides before the app starts (same commands on both).

        Returns
        ----------
        tuple[list[Ran], Side, Side, Any, dict[str, str]]
            The UI jobs, the UI side, the command-line side (both removed once returned), what the scenario returned
            and the normalised tree of the UI project.
    """
    with ExitStack() as stack:
        ui_env: dict[str, str] = stack.enter_context(temporary_global())
        cli_env: dict[str, str] = stack.enter_context(temporary_global())
        directory: Path = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        ui: Side = Side(make_project(directory / "ui" / "demo", files, jccs=jccs), ui_env)
        cli: Side = Side(make_project(directory / "cli" / "demo", files, jccs=jccs), cli_env)
        for side in (ui, cli):
            if setup is not None:
                setup(side)
        app: Any = make_app(ui_env, ui.root if open_project else None, cwd=ui.root)

        async def wrapper(app: Any, pilot: Any) -> tuple[Any, list[Ran]]:
            await wait_idle(app, pilot)
            result: Any = await scenario(app, pilot, ui)
            await wait_idle(app, pilot)
            return result, finished_jobs(app)
        result, ran = run_pilot(app, wrapper)
        problems: list[str] = replay(ran, ui, cli)
        Assertion(not problems, "\n".join(problems))
        difference: str = tree_difference(project_tree(ui), project_tree(cli))
        Assertion(not difference, f"project files differ:\n{difference}")
        Assertion.eq(history_projects(ui), history_projects(cli), "history store differs")
        return ran, ui, cli, result, project_tree(ui)


def has_job(ran: list[Ran], *prefix: str) -> bool:
    """
        Whether a job argv starts with some arguments.

        Parameters
        ----------
        ran : list[Ran]
            The jobs.
        *prefix : str
            First arguments.

        Returns
        ----------
        bool
            True when one does.
    """
    return any(job.argv[:len(prefix)] == prefix for job in ran)


# ---------------------------------------------------------------------------
# Cases
# ---------------------------------------------------------------------------

def JT_parity_check_at_start() -> None:
    """
        The check run when a project opens gives the exit code and the files of its command line (UIC-06, UIJ-02).

        Returns
        ----------
        None
            Nothing.
    """
    async def scenario(app: Any, pilot: Any, ui: Side) -> None:
        await wait_for(pilot, lambda: app.session.report is not None)
    ran, _, _, _, _ = run_parity({"src/main.c": DIRTY_SOURCE, "src/ok.c": CLEAN_SOURCE}, scenario)
    Assertion(has_job(ran, "check"), f"no check job: {[job.argv for job in ran]}")
    Assertion(any(job.argv[:1] == ("check",) and job.code == 84 for job in ran), "the dirty project did not fail")


def JT_parity_check_with_run_settings() -> None:
    """
        A check with Run panel settings (`--fail-on`, `--max-errors`, `-R`, `--include`, `Record in history`) gives
        the same exit code, files and history store as its command line (UIC-06).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.run_settings import RunSettings

    async def scenario(app: Any, pilot: Any, ui: Side) -> tuple[str, ...]:
        await wait_for(pilot, lambda: app.session.report is not None)
        await wait_idle(app, pilot)
        set_settings(app, RunSettings(fail_on="major", max_errors=1, include=("src/**",), only=("jccs:epitech/control_structures/*",),
                                      record_history=True))
        job: Any = app.run_check()
        await wait_for(pilot, lambda: job is not None and job.finished)
        return job.argv
    ran, _, _, argv, _ = run_parity({"src/main.c": DIRTY_SOURCE, "lib/other.c": DIRTY_SOURCE}, scenario)
    for flag in ("--fail-on", "--max-errors", "--include", "-R"):
        Assertion(flag in argv, f"{flag} missing from {argv}")
    Assertion("jccs:epitech/control_structures/*" in argv, f"-R selector missing from {argv}")
    Assertion("--no-history" not in argv, f"Record in history kept --no-history: {argv}")


def JT_parity_fix_all() -> None:
    """
        Overview Fix all (`Write`) writes the same files and journal as `check --fix` (plan 17 section 9.1).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.fixes import actions

    async def scenario(app: Any, pilot: Any, ui: Side) -> None:
        await wait_for(pilot, lambda: app.session.report is not None)
        await wait_idle(app, pilot)
        actions.fix_all(app)
        await wait_for(pilot, lambda: type(app.screen).__name__ == "FixAllModal")
        await pilot.press("enter")
        await wait_for(pilot, lambda: any(job.title == "Fix all safe" and job.finished for job in app.jobs.jobs))
    ran, _, _, _, tree = run_parity({"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE}, scenario)
    Assertion(has_job(ran, "check", "--fix"), f"no fix job: {[job.argv for job in ran]}")
    Assertion(any(path.startswith(".JCCS/fix-journal/<journal>/") for path in tree), "no journal kept")


def JT_parity_rule_toggle_save() -> None:
    """
        A rule disabled in Rules > Catalogue and saved writes the `.jccs.ini` of its `jccs rule` command (UI-08).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.widgets.rule_tree import NodeRef, RuleTree

    async def scenario(app: Any, pilot: Any, ui: Side) -> None:
        await pilot.press("3")
        pane: Any = app.pane("rules")
        await wait_for(pilot, lambda: pane.model is not None and not pane._loading)
        pane.select_sub_tab("catalogue")
        await pilot.pause()
        tree: Any = pane.query_one(RuleTree)
        tree.select_ref(NodeRef("rule", "jccs:epitech/functions", "jccs:epitech/functions/comments_inside_a_function"))
        await pilot.pause()
        tree.focus()
        await pilot.pause()
        await pilot.press("space")
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
        await pilot.click("#confirm")
        await wait_for(pilot, lambda: any(job.argv[:1] == ("rule",) and job.finished for job in app.jobs.jobs))
    ran, _, _, _, tree = run_parity({"src/main.c": CLEAN_SOURCE}, scenario)
    Assertion(has_job(ran, "rule", "--disable"), f"no rule job: {[job.argv for job in ran]}")
    Assertion("enabled = false" in tree.get(".JCCS/.jccs.ini", ""), "rule not disabled")


def JT_parity_init_wizard() -> None:
    """
        The init wizard on a directory without `.JCCS/` writes what its `jccs init ... -y` command writes (UIJ-06).

        Returns
        ----------
        None
            Nothing.
    """
    async def scenario(app: Any, pilot: Any, ui: Side) -> None:
        pane: Any = app.pane("project")
        app.when_pane_ready("project", lambda: pane.start_init(ui.root))
        await show_tab(app, pilot, "project", "init")
        view: Any = pane.init_view
        await wait_for(pilot, lambda: view.state.inspection is not None and bool(view.presets))
        for _ in range(5):
            await pilot.press("alt+n")
            await wait_idle(app, pilot)
        await wait_for(pilot, lambda: view.state.plan is not None)
        await pilot.press("ctrl+s")
        await pilot.pause()
        app.screen.dismiss(True)
        await wait_for(pilot, lambda: any(job.title == "Init" and job.finished for job in app.jobs.jobs))
    ran, _, _, _, tree = run_parity({"src/main.c": CLEAN_SOURCE}, scenario, open_project=False, jccs=False)
    Assertion(has_job(ran, "init"), f"no init job: {[job.argv for job in ran]}")
    Assertion(".JCCS/.jccs.ini" in tree, "init wrote nothing")


def JT_parity_export_report() -> None:
    """
        A Findings export (json and junit) writes the files of its `check -f ... -o ...` command line (ui/04).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.backend.check import ExportRequest, ExportTarget
    from sources.ui.tabs.findings.export import PendingExport, submit_export

    async def scenario(app: Any, pilot: Any, ui: Side) -> None:
        await wait_for(pilot, lambda: app.session.report is not None)
        await wait_idle(app, pilot)
        request: Any = ExportRequest((ExportTarget("json", "out/report.json"), ExportTarget("junit", "out/report.xml")), min_severity="info")
        job: Any = submit_export(app, PendingExport(request))
        await wait_for(pilot, lambda: job is not None and job.finished)
    ran, _, _, _, tree = run_parity({"src/main.c": DIRTY_SOURCE}, scenario)
    Assertion("out/report.json" in tree and "out/report.xml" in tree, "export wrote nothing")


def JT_parity_forget_project() -> None:
    """
        Projects `d` on a recorded project runs `history --forget -r <root> -y`; the history store then equals the
        one of the command line (ui/08).

        Returns
        ----------
        None
            Nothing.
    """
    def setup(side: Side) -> None:
        run_cli(["check", "-r", str(side.root), "--no-log"], side.env, side.root)

    async def scenario(app: Any, pilot: Any, ui: Side) -> None:
        pane: Any = app.pane("projects")
        await wait_for(pilot, lambda: bool(pane._rows))
        table: Any = pane.query_one("#projects-table")
        table.focus()
        table.move_cursor(row=[row.root for row in pane._rows].index(ui.root))
        await pilot.press("d")
        await wait_for(pilot, lambda: type(app.screen).__name__ == "ConfirmModal")
        app.screen.dismiss(True)
        await wait_for(pilot, lambda: any(job.title == "Forget history" and job.finished for job in app.jobs.jobs))
    ran, _, _, _, _ = run_parity({"src/main.c": CLEAN_SOURCE}, scenario, open_project=False, setup=setup)
    Assertion(has_job(ran, "history", "--forget"), f"no forget job: {[job.argv for job in ran]}")


def JT_parity_console_commands() -> None:
    """
        Console lines run the command in process: same exit code, stdout and files as the command line, for a
        writing command (`check --fix`), a rule change, a read and a failing command (ui/02 section 5).

        Returns
        ----------
        None
            Nothing.
    """
    lines: tuple[str, ...] = ("check --fix --no-log", "rule --disable jccs:epitech/functions/comments_inside_a_function", "explain C-C3 --json",
                              "check --no-log -f json -o console.json", "rule --enable jccs:epitech/no/such_rule")

    async def scenario(app: Any, pilot: Any, ui: Side) -> None:
        await wait_for(pilot, lambda: app.session.report is not None)
        await wait_idle(app, pilot)
        for line in lines:
            count: int = len(app.jobs.jobs)
            app.run_console_line(line)
            await wait_for(pilot, lambda: len(app.jobs.jobs) > count)
            await wait_idle(app, pilot)
            await pilot.press("escape")
            await wait_idle(app, pilot)
    ran, _, _, _, _ = run_parity({"src/main.c": FIX_SOURCE}, scenario)
    console: list[Ran] = [job for job in ran if " ".join(job.argv) in lines]
    Assertion.eq(len(console), len(lines), f"console jobs: {[job.argv for job in ran]}")
    failing: list[Ran] = [job for job in console if job.argv == tuple(lines[-1].split())]
    Assertion.eq([job.code for job in failing], [2], "the failing command did not fail with a usage error")
    Assertion(all(job.code == 0 for job in console if job not in failing), f"console codes: {[(job.argv, job.code) for job in console]}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the parity gate of jccs ui (ui/11 section 7.2, UIC-06, UIJ-02).
JTT_JCCS_UI_Parity: JarTest = JarTest()
JTT_JCCS_UI_Parity.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Parity.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Parity))
