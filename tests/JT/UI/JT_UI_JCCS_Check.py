import io
import json
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.cli.context import ParsedArguments
from sources.cli.parser import ArgumentParser
from sources.constants import HISTORY_FILE_NAME, ROOT_COMMAND
from sources.services import Services
from sources.subcommands.check.handler import read_settings
from sources.ui.controls import all_controls, missing_controls
from sources.ui.keymap import all_keys, conflicts
from sources.ui.run_settings import (
    ConfigValues,
    RunSettings,
    builtin_preset,
    check_argv,
    persistable,
    preset_name_error,
    restore,
)
from sources.ui.session import ProjectSession
from tests.JT.UI.fakes_check import run_cli, set_settings
from tests.JT.UI.helpers import CLEAN_SOURCE, DIRTY_SOURCE, make_app, make_project, run_pilot, screen_text, temporary_global, tree_snapshot, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


def _parse(argv: tuple[str, ...]) -> ParsedArguments:
    """
        Parse a check line with the command tree of `jccs`.

        Parameters
        ----------
        argv : tuple[str, ...]
            Arguments.

        Returns
        ----------
        ParsedArguments
            The parsed line.
    """
    return ArgumentParser(ROOT_COMMAND).parse(list(argv))


def _checks(app: Any) -> int:
    """
        Number of check jobs of the session.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        int
            The count.
    """
    from sources.ui.jobs import JobKind

    return sum(1 for job in app.jobs.jobs if job.kind is JobKind.CHECK)


async def _report(app: Any, pilot: Any) -> bool:
    """
        Wait for the first report and for every job to end.

        Parameters
        ----------
        app : Any
            The JccsApp.
        pilot : Any
            The pilot.

        Returns
        ----------
        bool
            Whether a report arrived.
    """
    arrived: bool = await wait_for(pilot, lambda: app.session.report is not None or app.session.check_error is not None)
    await wait_idle(app, pilot)
    return arrived and app.session.report is not None


# ---------------------------------------------------------------------------
# Run settings model (no Textual)
# ---------------------------------------------------------------------------

def JT_run_settings_default_argv() -> None:
    """
        The default run settings give `check -r <root> --no-history --no-log --min-severity info` (UIC-08, UIK-11).

        Returns
        ----------
        None
            Nothing.
    """
    session: ProjectSession = ProjectSession(root=Path("/p"))
    Assertion.eq(check_argv(session), ("check", "-r", "/p", "--no-history", "--no-log", "--min-severity", "info"), "default argv")
    session.config_file = Path("/c.ini")
    Assertion(("-c", "/c.ini") == check_argv(session)[3:5], f"-c missing: {check_argv(session)}")


def JT_run_settings_every_flag_round_trip() -> None:
    """
        Every run setting gives its flag of ui/00 section 4.2, and the line parses back to the same options
        (ui/04 TODO round-trip test).

        Returns
        ----------
        None
            Nothing.
    """
    settings: RunSettings = RunSettings(
        scope="changed", paths=("src",), changed_ref="main", include=("src/**",), exclude=("tests",),
        rulesets=(("c", "linux"),), only=("jccs:epitech/layout_inside_a_function_scope/*", "jccs:epitech/functions/number_of_lines"),
        overrides=(("jccs:epitech/functions/number_of_lines", "max_lines", "25"),),
        fail_on="major", max_errors=3, cache="directory", cache_dir="build/cache", record_history=True, run_log=True,
        log_format="json", show_log=True, trace="super", parallel=4, min_severity="major", since_last=True, group_by="rule", top=2, explain=True,
    )
    parsed: ParsedArguments = _parse(settings.to_argv("/root", session_rulesets=("gnu",)))
    flags: Any = parsed.command
    Assertion.eq([str(path) for path in parsed.operands], ["src"], "operands")
    Assertion.eq(flags["changed_only"].value, "main", "--changed-only")
    Assertion.eq(tuple(flags["include"].value), ("src/**",), "--include")
    Assertion.eq([str(item) for item in flags["exclude"].value], ["tests"], "-e")
    Assertion.eq(tuple(flags["ruleset"].value), ("gnu", "c=linux"), "--ruleset: the session value, then the run's")
    Assertion.eq(tuple(flags["only"].value), ("jccs:epitech/layout_inside_a_function_scope/*", "jccs:epitech/functions/number_of_lines"), "-R")
    Assertion.eq(tuple(flags["override"].value), (("jccs:epitech/functions/number_of_lines", "max_lines", "25"),), "-S")
    Assertion.eq(str(flags["fail_on"].value), "major", "--fail-on")
    Assertion.eq(flags["max_errors"].value, 3, "--max-errors")
    Assertion.eq(str(flags["cache"].value), "build/cache", "--cache")
    Assertion(not flags["no_history"].is_called and not flags["no_log"].is_called, "history or log flags")
    Assertion(flags["json_log"].is_called and flags["show_log"].is_called and flags["super_verbose"].is_called, "log and trace flags")
    Assertion.eq(str(flags["min_severity"].value), "major", "--min-severity")
    Assertion(flags["since_last"].is_called and flags["explain"].is_called, "--since-last --explain")
    Assertion.eq(str(flags["group_by"].value), "rule", "--group-by")
    Assertion.eq(flags["top"].value, 2, "--top")
    Assertion.eq(flags["parallel"].value, 4, "--parallel")
    listed: RunSettings = RunSettings(scope="list", list_paths=("a.c",), list_nul=True, cache="off", trace="verbose", summary_only=True, group_by="file", explain=True)
    flags = _parse(listed.to_argv("/root")).command
    Assertion(flags["stdin_filelist"].is_called and flags["null"].is_called, "--stdin-filelist --null")
    Assertion(flags["no_cache"].is_called and flags["verbose"].is_called and flags["summary_only"].is_called, "--no-cache -V --summary-only")
    Assertion(not flags["group_by"].is_called and not flags["explain"].is_called, "summary only kept --group-by or --explain")


def JT_run_settings_never_refused() -> None:
    """
        The run settings never build a line that `check` refuses (UIK-07, K4, K5, K8, K20, K21, K30): every
        combination parses and passes `read_settings`.

        Returns
        ----------
        None
            Nothing.
    """
    services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), {}, Path("/"))
    combinations: list[RunSettings] = [
        RunSettings(strict=True, fail_on="major"),
        RunSettings(run_log=False, show_log=True, log_format="json"),
        RunSettings(cache="directory", cache_dir="c"),
        RunSettings(cache="off"),
        RunSettings(summary_only=True, group_by="rule", top=3, explain=True),
        RunSettings(group_by="flat", top=4),
        RunSettings(scope="changed", changed_ref=":staged", paths=("src",)),
        RunSettings(scope="list", list_paths=("x.c",), list_nul=True, trace="super", record_history=True),
        RunSettings(parallel=1),
    ]
    for settings in combinations:
        arguments: ParsedArguments = _parse(settings.to_argv("/root"))
        read_settings(arguments, services)
    strict: tuple[str, ...] = RunSettings(strict=True, fail_on="major").to_argv("/root")
    Assertion("--strict" in strict and "--fail-on" not in strict, f"K8: {strict}")
    Assertion("--top" not in RunSettings(group_by="flat", top=4).to_argv(None), "top without a group mode")


def JT_run_settings_record_history() -> None:
    """
        `Record in history` removes `--no-history`; it is never restored from the state file (UIK-03, UIK-09).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion("--no-history" in RunSettings().to_argv(None), "default records")
    Assertion("--no-history" not in RunSettings(record_history=True).to_argv(None), "--no-history kept")
    Assertion("record_history" not in persistable(RunSettings(record_history=True)), "record_history persisted")


def JT_run_settings_errors() -> None:
    """
        Field errors block a run (ui/04 section 2.9): empty paths, no ref, empty list (K38), no rule (K12), bad
        integers (K10, K30), missing and outside paths, empty globs.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / "src").mkdir()
        Assertion.eq(RunSettings().errors(root), {}, "default has errors")
        Assertion.eq(RunSettings(scope="paths").errors(root)["paths"], "No path selected.", "empty paths")
        Assertion.eq(RunSettings(scope="changed").errors(root)["changed_ref"], "Enter a git ref.", "no ref")
        Assertion.eq(RunSettings(scope="list").errors(root)["list_paths"], "The list holds no path.", "K38")
        Assertion.eq(RunSettings(only=()).errors(root)["only"], "No active rule.", "K12")
        Assertion("max_errors" in RunSettings(max_errors=-1).errors(root), "K10")
        Assertion("top" in RunSettings(top=0).errors(root), "K30")
        Assertion.eq(RunSettings(parallel=0).errors(root)["parallel"], "Enter a number >= 1, or auto.", "parallel 0")
        Assertion.eq(RunSettings(parallel=1).errors(root), {}, "parallel 1 refused")
        Assertion.eq(RunSettings(scope="paths", paths=("nope.c",)).errors(root)["paths"], "nope.c: does not exist", "missing path")
        Assertion.eq(RunSettings(scope="paths", paths=("../x",)).errors(root)["paths"], "../x: outside the project", "outside path")
        Assertion("include" in RunSettings(include=(" ",)).errors(root), "empty glob")
        Assertion.eq(RunSettings(scope="paths", paths=("src",)).errors(root), {}, "valid path refused")


def JT_run_settings_differences() -> None:
    """
        A value equal to the configuration is stored as None and never counts as a difference (UIK-05); display
        fields count against the UI defaults.

        Returns
        ----------
        None
            Nothing.
    """
    config: ConfigValues = ConfigValues(fail_on="major", max_errors=2)
    settings: RunSettings = RunSettings(fail_on="major", max_errors=5, group_by="rule").normalized(config)
    Assertion(settings.fail_on is None, "fail_on equal to the config kept")
    Assertion.eq(settings.differing(config), ["max_errors", "group_by"], "differences")
    Assertion.eq(RunSettings(strict=False).normalized(config).strict, None, "strict false kept")
    Assertion.eq(RunSettings(scope="paths", paths=("a",)).reset_field("scope"), RunSettings(), "reset of the scope")


def JT_run_settings_json_round_trip() -> None:
    """
        The JSON form of the settings reads back equal; wrong types are ignored (default kept).

        Returns
        ----------
        None
            Nothing.
    """
    settings: RunSettings = RunSettings(rulesets=(("c", "gnu"),), only=("jccs:epitech/layout_inside_a_function_scope/*",),
                                        overrides=(("project:a/b", "c", "1"),), top=3, explain=False)
    Assertion.eq(RunSettings.from_dict(json.loads(json.dumps(settings.to_dict()))), settings, "round trip")
    broken: RunSettings = RunSettings.from_dict({"top": "x", "fail_on": "nope", "scope": 4, "paths": "src", "only": [["layout", "*"]], "parallel": 0})
    Assertion.eq(broken, RunSettings(), "wrong types accepted")
    Assertion.eq(RunSettings.from_dict({"parallel": "auto"}).parallel, None, "parallel text accepted")
    workers: RunSettings = RunSettings(parallel=3)
    Assertion.eq(RunSettings.from_dict(json.loads(json.dumps(persistable(workers)))), workers, "parallel not persisted")


def JT_run_settings_parallel_argv() -> None:
    """
        Parallel workers: `auto` (the default) adds nothing to the line; a count adds `--parallel <n>`, never marks
        the report stale (the worker count never changes the result), and shows in the Advanced summary.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.run_settings import summary

    Assertion("--parallel" not in RunSettings().to_argv(None), "--parallel for auto")
    argv: tuple[str, ...] = RunSettings(parallel=1).to_argv(None)
    Assertion(argv[argv.index("--parallel"):argv.index("--parallel") + 2] == ("--parallel", "1") if "--parallel" in argv else False, f"argv: {argv}")
    Assertion("--parallel 6" in RunSettings(parallel=6).command_line(None), "command line")
    Assertion.eq(RunSettings(parallel=6).analysis_key(), RunSettings().analysis_key(), "parallel is an analysis field")
    Assertion.eq(RunSettings(parallel=6).differing(), ["parallel"], "difference")
    Assertion.eq(RunSettings(parallel=6).reset_field("parallel"), RunSettings(), "reset")
    Assertion("6 workers" in summary(RunSettings(parallel=6), "advanced"), "summary")
    Assertion("worker" not in summary(RunSettings(), "advanced"), "summary of auto")


def JT_run_settings_restore_drops() -> None:
    """
        Restored settings drop what no longer applies: missing paths, the changed scope outside git, unknown rules
        and arguments, 2.x rule IDs (ui/04 section 2.4, plan 22 SET-04).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / "src").mkdir()
        group: str = "jccs:epitech/layout_inside_a_function_scope/*"
        stored: dict[str, Any] = RunSettings(scope="changed", changed_ref="main", paths=("src", "gone.c"), only=(group, "jccs:x/y/z", "layout/spaces"),
                                             overrides=(("project:a/b", "max", "1"), ("functions/number_of_lines", "max_lines", "25")),
                                             record_history=True).to_dict()
        settings, dropped = restore(stored, root, git=False, rules={group, "layout/spaces"}, arguments={"project:a/b": set()})
        Assertion.eq(settings.scope, "whole", "changed scope kept outside git")
        Assertion.eq(settings.paths, ("src",), "missing path kept")
        Assertion.eq(settings.only, (group,), "unknown rule or 2.x ID kept")
        Assertion.eq(settings.overrides, (), "unknown argument or 2.x ID kept")
        Assertion(not settings.record_history, "record_history restored")
        Assertion.eq(len(dropped), 6, f"dropped lines: {dropped}")
        Assertion(any("2.x rule ID" in line for line in dropped), f"2.x ID not named: {dropped}")
        old: dict[str, Any] = {"only": [["layout", "*"]], "overrides": [["functions/number_of_lines", "max_lines", "25"]]}
        migrated, notes = restore(old, root, git=False)
        Assertion.eq((migrated.only, migrated.overrides), (None, ()), "2.x state kept")
        Assertion.eq(len(notes), 1, f"2.x override not reported: {notes}")


def JT_run_settings_presets() -> None:
    """
        Built-in presets and preset names (ui/04 section 2.5).

        Returns
        ----------
        None
            Nothing.
    """
    staged: RunSettings | None = builtin_preset("Staged files")
    Assertion(staged is not None and staged.scope == "changed" and staged.changed_ref == ":staged", "Staged files")
    major: RunSettings | None = builtin_preset("Major and fatal")
    Assertion(major is not None and major.fail_on == "major" and major.min_severity == "major", "Major and fatal")
    Assertion.eq(builtin_preset("Configuration"), RunSettings(), "Configuration")
    Assertion(preset_name_error("", []) is not None, "empty name")
    Assertion(preset_name_error("x" * 41, []) is not None, "long name")
    Assertion(preset_name_error("Strict", []) is not None, "built-in name")
    Assertion(preset_name_error("mine", ["mine"]) is not None, "existing name")
    Assertion(preset_name_error("mine", ["mine"], replacing=True) is None, "replace refused")


def JT_run_settings_list_command_line() -> None:
    """
        In `list` mode the line ends with `< <file>`, or the note `(N paths on stdin)` when pasted (ui/04 section 2.2).

        Returns
        ----------
        None
            Nothing.
    """
    loaded: str = RunSettings(scope="list", list_paths=("a.c", "b.c"), list_file="files.txt").command_line(None)
    pasted: str = RunSettings(scope="list", list_paths=("a.c", "b.c")).command_line(None)
    Assertion(loaded.endswith("< files.txt") and "--stdin-filelist" in loaded, loaded)
    Assertion(pasted.endswith("(2 paths on stdin)"), pasted)
    Assertion.eq(RunSettings(scope="list", list_paths=("a.c", "b.c")).stdin_text(), "a.c\nb.c\n", "stdin text")


def JT_check_coverage_rows() -> None:
    """
        Every `check` flag has a control row (ui/00 UIC-05), the console-only ones included.

        Returns
        ----------
        None
            Nothing.
    """
    missing: list[str] = [item for item in missing_controls(ROOT_COMMAND) if item == "check" or item.startswith("check ")]
    Assertion.eq(missing, [], "check flags without a control")
    console: set[str] = {control.flag or "" for control in all_controls() if control.command == "check" and control.control == "console"}
    Assertion(console >= {"silent", "super_silent", "extreme_silent", "ci", "exit_zero", "stdin", "stdin_filename"}, f"console only: {console}")


def JT_check_keys_no_conflict() -> None:
    """
        The keys of the run panel, Overview and Findings never take a global key (UIN-02).

        Returns
        ----------
        None
            Nothing.
    """
    problems: list[str] = [problem for problem in conflicts(all_keys()) if problem.split(":")[0] in ("run_panel", "overview", "findings", "findings.file", "findings.export")]
    Assertion.eq(problems, [], "key conflicts")


# ---------------------------------------------------------------------------
# Run panel and Overview (pilot, real engine)
# ---------------------------------------------------------------------------

def JT_run_panel_opens_and_closes() -> None:
    """
        `R` opens the run panel (a right drawer), `Escape` and `R` close it.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> list[str]:
            await _report(app, pilot)
            seen: list[str] = []
            for close in ("escape", "R"):
                await pilot.press("R")
                await pilot.pause()
                seen.append(type(app.screen).__name__)
                await pilot.press(close)
                await pilot.pause()
                seen.append(type(app.screen).__name__)
            return seen
        Assertion.eq(run_pilot(app, scenario), ["RunPanel", "Screen", "RunPanel", "Screen"], "run panel open and close")


def JT_run_panel_record_history() -> None:
    """
        Checking `Record in history` removes `--no-history` from the next check (UIC-08) and the run is recorded.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[tuple[str, ...], tuple[str, ...]]:
            await _report(app, pilot)
            await pilot.press("R")
            await pilot.pause()
            panel: Any = app.screen
            panel.query_one("#section-advanced").collapsed = False
            await pilot.pause()
            panel.query_one("#record-history").value = True
            await pilot.pause()
            before: tuple[str, ...] = app.check_argv()
            runs: int = app.session.run_number
            await pilot.press("f5")
            await wait_for(pilot, lambda: app.session.run_number > runs, 30)
            await wait_idle(app, pilot)
            await pilot.pause()
            checks: list[Any] = [job for job in app.jobs.jobs if job.argv[:1] == ("check",)]
            return before, checks[-1].argv
        before, ran = run_pilot(app, scenario)
        Assertion("--no-history" not in before, f"argv: {before}")
        Assertion("--no-history" not in ran, f"job argv: {ran}")
        Assertion(Path(env["JCCS_GLOBAL_DIR"], HISTORY_FILE_NAME).exists() or any(Path(env["JCCS_GLOBAL_DIR"]).rglob("*.sqlite")), "run not recorded")


def JT_run_panel_fail_on_stale_and_preview() -> None:
    """
        Changing `Fail on` marks the report stale (UIK-01), adds `--fail-on` to the line and previews the verdict on
        the current report without a run (UIK-28).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[tuple[str, ...], list[str], str, int]:
            from sources.ui.tabs.findings.model import stale_reasons

            await _report(app, pilot)
            jobs: int = _checks(app)
            await pilot.press("R")
            await pilot.pause()
            app.screen.query_one("#fail-on").value = "fatal"
            await pilot.pause()
            preview: str = str(app.screen.query_one("#outcome-preview").render())
            return app.check_argv(), stale_reasons(app), preview, _checks(app) - jobs
        argv, reasons, preview, started = run_pilot(app, scenario)
        Assertion(("--fail-on", "fatal") == argv[argv.index("--fail-on"):argv.index("--fail-on") + 2] if "--fail-on" in argv else False, f"argv: {argv}")
        Assertion("run settings changed" in reasons, f"stale: {reasons}")
        Assertion("PASSED, 0 counted" in preview, f"preview: {preview}")
        Assertion.eq(started, 0, "a check ran on a settings change")


def JT_run_panel_ruleset_field() -> None:
    """
        The Rules section has one Ruleset field per language (ui/04 section 3.3): its value is the session or
        configuration set with its source; a change adds `--ruleset c=<set>`, makes the report stale, and the rule
        list follows the set; the run uses it; `reset` drops it; the session `--ruleset` of `jccs ui` reaches every
        check line (SET-13).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.options import UiOptions

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE, ".JCCS/jccs.ini": "[jccs]\nversion = 3\n\n[rulesets]\nc = epitech\n"})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            from sources.ui.tabs.findings.model import stale_reasons

            await _report(app, pilot)
            await pilot.press("R")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "RunPanel")
            panel: Any = app.screen
            panel.query_one("#section-rules").collapsed = False
            facts: dict[str, Any] = {"value": panel.query_one("#ruleset-c").value, "source": str(panel.query_one("#source-ruleset-c").render())}
            panel.query_one("#ruleset-c").value = "linux"
            await pilot.pause()
            panel.query_one("#rules-only").value = True
            await pilot.pause()
            facts["argv"] = app.check_argv()
            facts["stale"] = stale_reasons(app)
            facts["listed"] = sorted(panel._listed_values)
            facts["line"] = str(panel.query_one("#run-command").render())
            panel.query_one("#rules-only").value = False
            await pilot.pause()
            await pilot.press("f5")
            await wait_for(pilot, lambda: app.session.analysed is not None and app.session.analysed.plan.rulesets.sets.get("c") == "jccs:linux", 30)
            await wait_idle(app, pilot)
            facts["codes"] = sorted({bound.rule.code for bound in app.session.analysed.plan.rules})
            if type(app.screen).__name__ != "RunPanel":
                await pilot.press("R")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "RunPanel")
            app.screen.query_one("#section-rules").collapsed = False
            app.screen.query_one("#reset-ruleset-c").press()
            await pilot.pause()
            facts["reset"] = app.check_argv()
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(facts["value"], "epitech", "field value of the configuration")
        Assertion("config: epitech" in facts["source"], f"source: {facts['source']}")
        argv: tuple[str, ...] = facts["argv"]
        Assertion("--ruleset" in argv and argv[argv.index("--ruleset") + 1] == "c=linux", f"argv: {argv}")
        Assertion("run settings changed" in facts["stale"], f"stale: {facts['stale']}")
        Assertion("jccs:linux/functions/*" in facts["listed"] and not any(value.startswith("jccs:epitech/") for value in facts["listed"]),
                  f"rule list does not follow the set: {facts['listed']}")
        Assertion("--ruleset c=linux" in facts["line"], f"command line: {facts['line']}")
        Assertion(facts["codes"] and all(code.startswith("CLINUX-") for code in facts["codes"]), f"rules of the run: {facts['codes']}")
        Assertion("--ruleset" not in facts["reset"], f"reset kept the ruleset: {facts['reset']}")
        session: Any = make_app(env, root, options=UiOptions(root=root, rulesets=("gnu",)))

        async def session_scenario(app: Any, pilot: Any) -> tuple[tuple[str, ...], str, str]:
            await _report(app, pilot)
            await pilot.press("R")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "RunPanel")
            app.screen.query_one("#section-rules").collapsed = False
            await pilot.pause()
            return app.check_argv(), app.screen.query_one("#ruleset-c").value, str(app.screen.query_one("#source-ruleset-c").render())
        argv, value, source = run_pilot(session, session_scenario)
        Assertion(argv[argv.index("--ruleset") + 1] == "gnu" if "--ruleset" in argv else False, f"session --ruleset: {argv}")
        Assertion.eq(value, "gnu", "field value of the session")
        Assertion("ui --ruleset: gnu" in source, f"session source: {source}")
        Assertion(session.session.analysed is not None and session.session.analysed.plan.rulesets.sets["c"] == "jccs:gnu", "first check without the session set")


def JT_run_panel_invalid_blocks_run() -> None:
    """
        An invalid field disables `Run`, keeps the last valid value in effect, and `F5` runs nothing with the toast
        `Run settings invalid: <field>` (ui/04 sections 2.6 and 2.9).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[bool, str, int, list[str]]:
            await _report(app, pilot)
            jobs: int = _checks(app)
            await pilot.press("R")
            await pilot.pause()
            panel: Any = app.screen
            panel.query_one("#section-outcome").collapsed = False
            panel.query_one("#max-errors").value = "-4"
            await pilot.pause()
            disabled: bool = panel.query_one("#run-run").disabled
            await pilot.press("f5")
            await pilot.pause()
            texts: list[str] = [notice.text for notice in app.notifications.notices]
            return disabled, " ".join(app.check_argv()), _checks(app) - jobs, texts
        disabled, argv, started, texts = run_pilot(app, scenario)
        Assertion(disabled, "Run enabled with an invalid field")
        Assertion("--max-errors" not in argv, f"invalid value in effect: {argv}")
        Assertion.eq(started, 0, "a check ran with invalid settings")
        Assertion(any("Run settings invalid: max_errors" in text for text in texts), f"toasts: {texts}")


def JT_run_panel_parallel_field() -> None:
    """
        The Parallel workers field of the Advanced section shows `auto`; a count adds `--parallel <n>` without making
        the report stale; `0` or a non-number is refused inline and disables `Run`; `auto` drops the flag.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            from sources.ui.tabs.findings.model import stale_reasons

            await _report(app, pilot)
            await pilot.press("R")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "RunPanel")
            panel: Any = app.screen
            panel.query_one("#section-advanced").collapsed = False
            field: Any = panel.query_one("#parallel")
            facts: dict[str, Any] = {"initial": field.value}
            field.value = "3"
            await pilot.pause()
            facts["argv"] = app.check_argv()
            facts["stale"] = stale_reasons(app)
            facts["line"] = str(panel.query_one("#run-command").render())
            for text in ("0", "two"):
                field.value = text
                await pilot.pause()
                facts[text] = (panel.query_one("#run-run").disabled, str(panel.query_one("#run-error").render()), app.check_argv())
            field.value = "auto"
            await pilot.pause()
            facts["auto"] = (panel.query_one("#run-run").disabled, app.check_argv())
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(facts["initial"], "auto", "default value")
        argv: tuple[str, ...] = facts["argv"]
        Assertion(argv[argv.index("--parallel") + 1] == "3" if "--parallel" in argv else False, f"argv: {argv}")
        Assertion("--parallel 3" in facts["line"], f"command line: {facts['line']}")
        Assertion("run settings changed" not in facts["stale"], f"stale: {facts['stale']}")
        for text in ("0", "two"):
            disabled, error, kept = facts[text]
            Assertion(disabled and "parallel: Enter a number >= 1, or auto." in error, f"{text} accepted: {disabled} {error}")
            Assertion(kept[kept.index("--parallel") + 1] == "3" if "--parallel" in kept else False, f"invalid value in effect: {kept}")
        Assertion(not facts["auto"][0] and "--parallel" not in facts["auto"][1], f"auto: {facts['auto']}")


def JT_run_panel_reset_all() -> None:
    """
        `F9` with differing fields asks `Reset N run settings to the configuration?`; `Enter` resets (ui/04 2.7).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, RunSettings]:
            from sources.ui.run_settings import current

            await _report(app, pilot)
            set_settings(app, RunSettings(fail_on="major", group_by="rule"))
            await pilot.press("R")
            await pilot.pause()
            await pilot.press("f9")
            await pilot.pause()
            modal: str = type(app.screen).__name__
            title: str = " ".join(screen_text(app))
            await pilot.press("enter")
            await pilot.pause()
            await pilot.pause()
            return modal, title, current(app.session)
        modal, text, settings = run_pilot(app, scenario)
        Assertion.eq(modal, "ConfirmModal", "no confirmation")
        Assertion("Reset 2 run settings to the configuration?" in text, "confirmation text")
        Assertion.eq(settings, RunSettings(), "settings not reset")


def JT_run_panel_disabled_controls() -> None:
    """
        No Advanced control is shown disabled since 3.8.0 (the baseline is console-only, plan 32, TEAM-01); the panel
        has no Timeout field (`--timeout` is console-only since 3.6.0, UIC-07); `Changed since` is disabled outside git
        (ui/10 E11).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[list[tuple[str, bool]], bool, str]:
            await _report(app, pilot)
            await pilot.press("R")
            await pilot.pause()
            panel: Any = app.screen
            disabled: list[tuple[str, bool]] = [(field.placeholder, field.disabled) for field in panel.query(".run-disabled")]
            changed: Any = panel.query_one("#scope-changed")
            return disabled, changed.disabled, str(changed.tooltip)
        disabled, changed, tooltip = run_pilot(app, scenario)
        Assertion.eq(disabled, [], "disabled advanced controls")
        Assertion(changed and ("Not a git work tree" in tooltip or "git is not installed" in tooltip), f"changed scope: {changed} {tooltip}")


def JT_run_panel_presets() -> None:
    """
        Applying a built-in preset replaces the settings without a run; saving a user preset keeps it in the state
        of the project (UIK-04).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[RunSettings, int, Any, str]:
            from sources.ui.run_settings import current

            await _report(app, pilot)
            jobs: int = _checks(app)
            await pilot.press("R")
            await pilot.pause()
            app.screen.apply_preset("Major and fatal")
            await pilot.pause()
            applied: RunSettings = current(app.session)
            started: int = _checks(app) - jobs
            await pilot.press("ctrl+s")
            await pilot.pause()
            await pilot.press(*"mine")
            await pilot.press("enter")
            await pilot.pause()
            presets: Any = app.state.project(root).get("run_presets")
            title: str = str(app.screen.query_one("#run-preset").render()) if type(app.screen).__name__ == "RunPanel" else type(app.screen).__name__
            return applied, started, presets, title
        applied, started, presets, title = run_pilot(app, scenario)
        Assertion(applied.fail_on == "major" and applied.min_severity == "major", f"preset not applied: {applied}")
        Assertion.eq(started, 0, "a preset ran a check")
        Assertion(isinstance(presets, dict) and "mine" in presets, f"preset not saved: {presets}")
        Assertion("mine" in title, f"preset title: {title}")


def JT_run_settings_persist_and_restore() -> None:
    """
        Run settings are kept per project in `state.json` and restored at the next open with a banner (UIK-03).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def first(app: Any, pilot: Any) -> None:
            await _report(app, pilot)
            set_settings(app, RunSettings(group_by="rule", record_history=True))
            app.state.save()
        run_pilot(app, first)
        second: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[RunSettings, str]:
            from sources.ui.run_settings import current

            await _report(app, pilot)
            return current(app.session), str(app.query_one("#overview-restored").render())
        settings, banner = run_pilot(second, scenario)
        Assertion.eq(settings.group_by, "rule", "settings not restored")
        Assertion(not settings.record_history, "record_history restored")
        Assertion("Run settings restored from the last session: 1 differ" in banner, f"banner: {banner}")


def JT_overview_tiles_and_filters() -> None:
    """
        Overview shows the verdict, the severity tiles with `counted`, and a click on MAJOR shows Findings filtered
        on the major findings (ui/04 section 4).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, str, str, list[str]]:
            await _report(app, pilot)
            verdict: str = str(app.query_one("#overview-verdict").render())
            major: str = str(app.query_one("#tile-major").render())
            new: str = str(app.query_one("#tile-new").render())
            await pilot.click("#tile-major")
            await pilot.pause()
            pane: Any = app.pane("findings")
            return app.active_tab, verdict, major, new, [row.severity for row in pane.listed]
        tab, verdict, major, new, severities = run_pilot(app, scenario)
        Assertion("FAILED" in verdict, f"verdict: {verdict}")
        Assertion("MAJOR 1" in major and "counted" in major, f"major tile: {major}")
        Assertion("NEW -" in new, f"new tile without reference (E50): {new}")
        Assertion.eq(tab, "findings", "click on a tile")
        Assertion.eq(severities, ["major"], "tile filter")


def JT_overview_empty_project() -> None:
    """
        A project without any file passes and says why (ui/10 E26); a clean project says `Nothing to fix.`.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str]:
            await _report(app, pilot)
            return str(app.query_one("#overview-notes").render()), str(app.query_one("#overview-verdict").render())
        notes, verdict = run_pilot(app, scenario)
        Assertion("No file to check: jccs found no C file, header or Makefile under" in notes, f"notes: {notes}")
        Assertion("PASSED" in verdict, f"verdict: {verdict}")


def JT_overview_no_safe_fix() -> None:
    """
        `f` on a report without a safe fix gives the info toast of ui/10 E56 and writes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], dict[str, str], dict[str, str]]:
            await _report(app, pilot)
            before: dict[str, str] = tree_snapshot(root)
            app.query_one("#overview-run").focus()
            await pilot.press("f")
            await pilot.pause()
            await wait_idle(app, pilot)
            return [notice.text for notice in app.notifications.notices], before, tree_snapshot(root)
        texts, before, after = run_pilot(app, scenario)
        Assertion(any(text.startswith("No safe fix: none of the") for text in texts), f"toasts: {texts}")
        Assertion.eq(after, before, "E56: the project was written")


def JT_overview_since_last_reference() -> None:
    """
        After a recorded `jccs check`, the NEW tile compares with that run (UIK-13), the `n` toggle keeps the new
        findings and the banner names the reference.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        code, _, err = run_cli(["check", "--no-log", "-r", str(root)], env, root)
        (root / "src" / "main.c").write_text(DIRTY_SOURCE, encoding="utf-8")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, int, str]:
            await _report(app, pilot)
            new: str = str(app.query_one("#tile-new").render())
            await pilot.press("2")
            await pilot.pause()
            await pilot.press("n")
            await pilot.pause()
            pane: Any = app.pane("findings")
            return new, len(pane.listed), str(app.query_one("#findings-since").render())
        new, listed, banner = run_pilot(app, scenario)
        Assertion.eq(code, 0, f"cli check failed: {err}")
        Assertion("NEW" in new and "since #" in new and "NEW -" not in new, f"new tile: {new}")
        Assertion(listed > 0, "no new finding listed")
        Assertion(banner.startswith("New since run #"), f"banner: {banner}")


def JT_run_invalid_settings_refused() -> None:
    """
        `r` with run settings that became invalid (a chosen path deleted) runs nothing: the check is cancelled,
        the toast `Run settings invalid: paths` is shown and the run panel opens (ui/04 section 2.6).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": DIRTY_SOURCE, "src/gone.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[int, list[str], str]:
            await _report(app, pilot)
            set_settings(app, RunSettings(scope="paths", paths=("src/gone.c",)))
            (root / "src" / "gone.c").unlink()
            runs: int = app.session.run_number
            app.query_one("#overview-run").focus()
            await pilot.press("r")
            await wait_idle(app, pilot)
            await pilot.pause()
            return app.session.run_number - runs, [notice.text for notice in app.notifications.notices], type(app.screen).__name__
        finished, toasts, screen = run_pilot(app, scenario)
        Assertion.eq(finished, 0, "a check with invalid settings gave a report")
        Assertion("Run settings invalid: paths" in toasts, f"toasts: {toasts}")
        Assertion.eq(screen, "RunPanel", "the run panel did not open")


def JT_run_panel_write_config() -> None:
    """
        `Write to configuration` previews the diff of `jccs.ini`, writes it in a `config-write` job, and the written
        fields return to None (ui/04 section 2.8, UIK-06).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], RunSettings]:
            from sources.ui.run_settings import current

            await _report(app, pilot)
            set_settings(app, RunSettings(fail_on="major"))
            await pilot.press("R")
            await pilot.pause()
            screens: list[str] = []
            app.screen.action_write_config()
            await pilot.pause()
            screens.append(type(app.screen).__name__)
            await pilot.click("#confirm")
            await pilot.pause()
            screens.append(type(app.screen).__name__)
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            await pilot.pause()
            return screens, current(app.session)
        screens, settings = run_pilot(app, scenario)
        text: str = (root / ".JCCS" / "jccs.ini").read_text(encoding="utf-8")
        Assertion.eq(screens, ["FieldChoiceModal", "DiffPreviewModal"], "write steps")
        Assertion("fail_on = major" in text, "fail_on not written")
        Assertion(settings.fail_on is None, f"written field kept: {settings}")


def JT_overview_not_set_up() -> None:
    """
        A project opened but not set up (ui/08 UIP-02) shows `Not set up: <root> has no .JCCS directory.` with
        `Set up with a preset` (Project > Init) and `Check with the defaults` (a check); the banner goes once the flag
        drops.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[bool, str, int, str, bool]:
            await _report(app, pilot)
            app.session.extra["not_set_up"] = True
            app.broadcast("config")
            await pilot.pause()
            shown: bool = app.query_one("#overview-setup").display
            text: str = str(app.query_one("#overview-setup-text").render())
            runs: int = app.session.run_number
            await pilot.click("#overview-setup-check")
            await wait_for(pilot, lambda: app.session.run_number > runs, 30)
            await wait_idle(app, pilot)
            finished: int = app.session.run_number - runs
            await pilot.click("#overview-setup-init")
            await pilot.pause()
            tab: str = app.active_tab
            app.session.extra["not_set_up"] = False
            app.broadcast("report")
            await pilot.pause()
            return shown, text, finished, tab, app.query_one("#overview-setup").display
        shown, text, finished, tab, after = run_pilot(app, scenario)
        Assertion(shown, "banner hidden")
        Assertion.eq(text, f"Not set up: {root} has no .JCCS directory.", "banner text")
        Assertion.eq(finished, 1, "Check with the defaults ran no check")
        Assertion.eq(tab, "project", "Set up with a preset")
        Assertion(not after, "banner kept after the flag dropped")


def JT_run_panel_history_disabled_in_live() -> None:
    """
        In live mode `Record in history` is disabled with the reason `Live runs are never recorded.`.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[bool, str]:
            await _report(app, pilot)
            app.session.live = True
            await pilot.press("R")
            await pilot.pause()
            box: Any = app.screen.query_one("#record-history")
            result: tuple[bool, str] = (box.disabled, str(box.tooltip))
            app.session.live = False
            return result
        disabled, tooltip = run_pilot(app, scenario)
        Assertion(disabled, "Record in history enabled in live mode")
        Assertion.eq(tooltip, "Live runs are never recorded.", "reason")



def JT_check_long_run_toast() -> None:
    """
        A UI check estimated to last long shows the long-run warning of `jccs check` once, as a warning toast, while
        it runs; a short check shows none.

        Returns
        ----------
        None
            Nothing.
    """
    import sources.engine.forecast as forecast

    def texts(app: Any) -> list[str]:
        return [notice.text for notice in app.notifications.notices if " to analyse: " in notice.text]

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], list[str]]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            short: list[str] = texts(app)
            saved: float = forecast.LONG_RUN_SECONDS
            forecast.LONG_RUN_SECONDS = 0.0
            try:
                app.run_check()
                await wait_idle(app, pilot)
            finally:
                forecast.LONG_RUN_SECONDS = saved
            return short, texts(app)
        short, long = run_pilot(app, scenario)
        Assertion.eq(short, [], "short check")
        Assertion(len(long) == 1 and "to analyse: this check may take about" in long[0], f"toasts: {long}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the run settings, the run panel and the Overview (ui/04 sections 2 to 4, ui/11 Check).
JTT_JCCS_UI_Check: JarTest = JarTest()
JTT_JCCS_UI_Check.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Check.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Check))
