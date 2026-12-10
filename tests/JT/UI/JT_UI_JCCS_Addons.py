import dataclasses
import json
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.addons.discovery import AddonCandidate
from sources.enums import ExitCode
from sources.services import Services
from sources.ui.children import ChildProcess
from sources.ui.backend import Backend
from sources.ui.backend.addons import (
    AddonRow,
    AddonsOutput,
    addon_rows,
    addons_test_argv,
    languages_line,
    missing_message,
    no_language_banner,
    run_addons_command,
)
from sources.ui.backend.rules import RulesModel
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.APPLICATION.addon_fixtures import fake_with_presets, run_with_addons
from tests.JT.UI.helpers import (
    CLEAN_SOURCE,
    FakeChildLauncher,
    make_app,
    make_project,
    make_services,
    run_pilot,
    temporary_global,
    wait_for,
    wait_idle,
)
from tests.JT.helpers import suite_exit_code


# Configuration of a project that enables the fake addon, checks its language and runs its rules (preview ones too).
ADDON_CONFIG: str = "[jccs]\nversion = 3\nlanguages = c, fake\n\n[addons]\nenable = fake\n\n[rules]\nenable = fake:*\n"

# Files of the project: one C file and one file of the fake language.
ADDON_FILES: dict[str, str] = {"main.c": CLEAN_SOURCE, "a.fake": "a line longer than ten columns\n"}


@contextmanager
def addon_project(config: str = ADDON_CONFIG, *, broken: bool = False, disabled: bool = False) -> Iterator[tuple[Path, dict[str, str], tuple[AddonCandidate, ...]]]:
    """
        A project, a temporary global directory and an addon sandbox holding the fake addon with rules (and a broken
        one targeting API 99). The candidates are injected in the services (`make_app(addon_candidates=...)`), so the
        addons installed on the machine are never seen.

        Parameters
        ----------
        config : str
            Content of `.JCCS/.jccs.ini`.
        broken : bool
            Whether the sandbox also holds the broken addon.
        disabled : bool
            Whether JCCS_DISABLE_ADDONS is set (`jccs ui --no-addons`).

        Returns
        ----------
        Iterator[tuple[Path, dict[str, str], tuple[AddonCandidate, ...]]]
            The project root, the environment and the candidates.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory, addon_sandbox() as sandbox:
        root: Path = make_project(Path(directory) / "demo", ADDON_FILES)
        (root / ".JCCS" / ".jccs.ini").write_text(config, encoding="utf-8")
        sources: list[Path] = [sandbox.fake_with_rules("fake")]
        if broken:
            sources.append(sandbox.minimal("broken", api="99"))
        if disabled:
            env["JCCS_DISABLE_ADDONS"] = "1"
        yield root, env, sandbox.candidates(*sources)


def _services(env: dict[str, str], root: Path, candidates: tuple[AddonCandidate, ...]) -> Services:
    """
        Test services with injected addon candidates.

        Parameters
        ----------
        env : dict[str, str]
            Environment.
        root : Path
            Working directory.
        candidates : tuple[AddonCandidate, ...]
            Addons JCCS can see.

        Returns
        ----------
        Services
            The services.
    """
    return dataclasses.replace(make_services(env, root), addon_candidates=candidates)


def _render(widget: Any) -> str:
    """
        Plain text of a widget.

        Parameters
        ----------
        widget : Any
            The widget.

        Returns
        ----------
        str
            The text.
    """
    return str(widget.render())


class AddonTestLauncher(FakeChildLauncher):
    """
        Fake launcher whose `addons --test` children run the real command in the test process with the sandbox
        candidates: the `-o` report and the stderr are those of `jccs addons --test`.

        Attributes
        ----------
        candidates : tuple[AddonCandidate, ...]
            Addons the command sees.
    """

    def __init__(self, candidates: tuple[AddonCandidate, ...]) -> None:
        """
            Create the launcher.

            Parameters
            ----------
            candidates : tuple[AddonCandidate, ...]
                Addons the command sees.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self.candidates: tuple[AddonCandidate, ...] = candidates

    def launch(self, command: Sequence[str], env: Mapping[str, str], cwd: Path) -> ChildProcess:
        """
            Run `addons --test ...` for real, then return a fake child printing its stderr with its exit code.

            Parameters
            ----------
            command : Sequence[str]
                Full command.
            env : Mapping[str, str]
                Environment.
            cwd : Path
                Working directory.

            Returns
            ----------
            ChildProcess
                The child.
        """
        argv: list[str] = list(command)[4:]
        if argv[:2] == ["addons", "--test"]:
            code, _, err = run_with_addons(argv, cwd, env, self.candidates)
            self.script("addons", [("stderr", line) for line in err.splitlines()], code)
        return super().launch(command, env, cwd)


# ---------------------------------------------------------------------------
# Backend
# ---------------------------------------------------------------------------


def JT_addons_backend_list_show_check() -> None:
    """
        The backend runs `jccs addons` in the UI process: the rows equal `addons --list --json` (an invalid addon
        reads `invalid: <reason>`, ui/10 E136; a missing one gives the E135 message), `--show` gives the CLI text
        without colours, `--check` exits 3 on a broken addon.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_project(ADDON_CONFIG.replace("enable = fake\n", "enable = fake, ghost\n"), broken=True) as (root, env, candidates):
        services: Services = _services({**env, "FORCE_COLOR": "1"}, root, candidates)
        listed: AddonsOutput = run_addons_command(services, root, ("--list", "--json"))
        code, out, _ = run_with_addons(["addons", "--list", "--json"], root, env, candidates)
        Assertion.eq((listed.exit_code, json.dumps(listed.data, sort_keys=True)), (code, json.dumps(json.loads(out), sort_keys=True)), "--list --json parity")
        rows: dict[str, AddonRow] = {row.name: row for row in addon_rows(listed.data)}
        Assertion.eq([(row.name, row.state) for row in rows.values()], [("broken", "invalid"), ("fake", "enabled"), ("ghost", "missing")], "states")
        Assertion(rows["broken"].text.startswith("invalid: jccs-broken 1.0.0 targets API 99"), f"invalid row: {rows['broken'].text}")
        Assertion.eq((rows["fake"].version, rows["fake"].source, rows["fake"].api), ("1.2.0", "path", "1"), "fake row")
        message: str = missing_message(rows["ghost"], ".JCCS/.jccs.ini")
        Assertion(message.startswith("Addon ghost is enabled in .JCCS/.jccs.ini but not installed. Install it: ") and message.endswith(
            "jccs-ghost, or remove it from [addons] enable."), f"E135: {message}")
        shown: AddonsOutput = run_addons_command(services, root, ("--show", "fake"))
        Assertion(shown.text.startswith("fake 1.2.0: Fake\n") and "\x1b[" not in shown.text and "rulesets      fakelang" in shown.text, f"show: {shown.text}")
        checked: AddonsOutput = run_addons_command(services, root, ("--check",))
        Assertion.eq(checked.exit_code, ExitCode.CONFIG, "check exit code")
        Assertion("2 addons checked: 1 ok, 1 broken." in checked.text, f"check: {checked.text}")


def JT_addons_backend_disabled_and_languages() -> None:
    """
        With JCCS_DISABLE_ADDONS (`jccs ui --no-addons`, ui/10 E138) every row is `disabled` and `--check` is refused
        (exit 2); the E140 banner rewrites only the `no language to check` refusal; the Run panel languages line is
        empty for a run without addons.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_project(disabled=True) as (root, env, candidates):
        services: Services = _services(env, root, candidates)
        rows: tuple[AddonRow, ...] = addon_rows(run_addons_command(services, root, ("--list", "--json")).data)
        Assertion.eq([(row.name, row.state, row.text) for row in rows], [("fake", "disabled", "disabled by JCCS_DISABLE_ADDONS")], "disabled rows")
        refused: AddonsOutput = run_addons_command(services, root, ("--check",))
        Assertion.eq(refused.exit_code, ExitCode.USAGE, "check refused")
        Assertion("addons are disabled for this run" in refused.error, f"refusal: {refused.error}")
    error: str = ("jccs: error: no language to check: fake needs an addon (addons are disabled: JCCS_DISABLE_ADDONS).\n"
                  "hint: Unset JCCS_DISABLE_ADDONS, or add a vanilla language (c, make) to [jccs] languages.\n")
    Assertion.eq(no_language_banner(error), "Check refused: No language to check: fake needs an addon (addons are disabled: JCCS_DISABLE_ADDONS). "
                 "Unset JCCS_DISABLE_ADDONS, or add a vanilla language (c, make) to [jccs] languages. Project > Addons (7) shows why.", "E140 banner")
    Assertion.eq(no_language_banner("jccs: \x1b[31merror\x1b[39m: " + error.removeprefix("jccs: error: ")), no_language_banner(error), "coloured stderr")
    Assertion(no_language_banner("jccs: error: something else\n") is None and no_language_banner(None) is None, "other failures unchanged")
    Assertion.eq(languages_line(None), "", "no report")


def JT_addons_rules_model_packages() -> None:
    """
        The Rules model loads the addons the project enables like `jccs rule --list` (plan 18 section 6.3): the rules
        of the `fake` package (origin `addon:fake`) are those the command lists; with JCCS_DISABLE_ADDONS they are
        absent (ui/10 E138).

        Returns
        ----------
        None
            Nothing.
    """
    with addon_project() as (root, env, candidates):
        model: RulesModel = Backend.engine(_services(env, root, candidates), FakeChildLauncher()).rules.build_model(root, None)
        Assertion(model.config_error is None, f"config error: {model.config_error}")
        ui: dict[str, str] = {rule_id: view.origin for rule_id, view in model.rules.items() if rule_id.startswith("fake:")}
        code, out, _ = run_with_addons(["rule", "--list", "--json"], root, env, candidates)
        cli: dict[str, str] = {item["id"]: item["origin"] for item in json.loads(out)["rules"] if item["package"] == "fake"}
        Assertion.eq((code, ui), (0, cli), "addon rules of rule --list")
        Assertion(cli and set(cli.values()) == {"addon:fake"}, f"origins: {cli}")
        disabled: dict[str, str] = {**env, "JCCS_DISABLE_ADDONS": "1"}
        bare: RulesModel = Backend.engine(_services(disabled, root, candidates), FakeChildLauncher()).rules.build_model(root, None)
        Assertion(not any(rule_id.startswith("fake:") for rule_id in bare.rules), "addon rules with addons off")


def JT_addons_init_inspection_addon_preset() -> None:
    """
        A configuration written by `init --preset demo:strict` reads `untouched` in the Init wizard (not edited), and
        the Presets list shows the addon presets qualified with the source `addon`, read-only.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory, addon_sandbox() as sandbox:
        source: Path = fake_with_presets(sandbox)
        root: Path = make_project(Path(directory) / "demo", {"main.c": CLEAN_SOURCE}, jccs=False)
        candidates: tuple[AddonCandidate, ...] = sandbox.candidates(source)
        code, _, err = run_with_addons(["init", "--preset", "demo:strict", "-y", "--no-gitignore"], root, env, candidates)
        Assertion.eq(code, 0, f"init: {err}")
        backend: Any = Backend.engine(_services(env, root, candidates), FakeChildLauncher()).project
        inspection: Any = backend.inspect(root)
        Assertion.eq((inspection.state, inspection.current_preset), ("untouched", "demo:strict"), "addon preset file")
        (root / ".JCCS" / ".jccs.ini").write_text((root / ".JCCS" / ".jccs.ini").read_text(encoding="utf-8") + "\n# mine\n", encoding="utf-8")
        Assertion.eq(backend.inspect(root).state, "edited", "edited file")
        rows: dict[str, Any] = {row.name: row for row in backend.presets()}
        Assertion("demo:strict" in rows and "demo:relaxed" in rows, f"presets: {sorted(rows)}")
        Assertion.eq((rows["demo:strict"].source, rows["demo:strict"].editable), ("addon", False), "addon preset row")


def JT_addons_completion_script_embeds_addons() -> None:
    """
        The completion script System > Shell previews is `jccs --completion <shell>`: with an installed addon it
        embeds the addon like the command does.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.enums import Shell

    with addon_project() as (root, env, candidates):
        services: Services = _services(env, root, candidates)
        script: str = Backend.engine(services, FakeChildLauncher()).system.completion_script(Shell.BASH, services)
        code, out, _ = run_with_addons(["--completion", "bash"], root, env, candidates)
        Assertion.eq((code, script), (0, out), "completion parity")
        Assertion("fake" in script, "addon not embedded")


# ---------------------------------------------------------------------------
# Pilot
# ---------------------------------------------------------------------------


def JT_addons_subtab_screen() -> None:
    """
        Project > Addons: the table of `jccs addons --list`, the E135 banner for an enabled addon that is not
        installed, the `--show` details of the selected addon, `Check all` with the broken addon (exit 3), the JSON
        copy; nothing is written.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_project(ADDON_CONFIG.replace("enable = fake\n", "enable = fake, ghost\n"), broken=True) as (root, env, candidates):
        app: Any = make_app(env, root, addon_candidates=candidates)
        before: str = (root / ".JCCS" / ".jccs.ini").read_text(encoding="utf-8")

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_idle(app, pilot)
            app.show_tab("project", "addons")
            view: Any = app.pane("project").addons_view
            await wait_for(pilot, lambda: len(view.rows) == 3)
            table: Any = view.query_one("#addons-table")
            table.move_cursor(row=1)
            await wait_for(pilot, lambda: "fake" in view.details)
            await wait_idle(app, pilot)
            facts: dict[str, Any] = {
                "rows": [(row.name, row.state) for row in view.rows],
                "banner": _render(view.query_one("#addons-banner")),
                "detail": _render(view.query_one("#addons-detail")),
            }
            await pilot.press("C")
            await wait_for(pilot, lambda: bool(view.check_text))
            await wait_idle(app, pilot)
            facts["check"] = view.check_text
            facts["toasts"] = [notice.text for notice in app.notifications.notices]
            view.action_copy_json()
            facts["clipboard"] = app.clipboard
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(facts["rows"], [("broken", "invalid"), ("fake", "enabled"), ("ghost", "missing")], "rows")
        Assertion("Addon ghost is enabled in .JCCS/.jccs.ini but not installed" in facts["banner"], f"banner: {facts['banner']}")
        Assertion("fake 1.2.0: Fake" in facts["detail"] and "rulesets      fakelang" in facts["detail"], f"detail: {facts['detail']}")
        Assertion("1 ok, 1 broken" in facts["check"], f"check: {facts['check']}")
        Assertion(any("addons --check exits 3" in text for text in facts["toasts"]), f"toasts: {facts['toasts']}")
        Assertion.eq([item["name"] for item in json.loads(facts["clipboard"])["addons"]], ["broken", "fake", "ghost"], "JSON copy")
        Assertion.eq((root / ".JCCS" / ".jccs.ini").read_text(encoding="utf-8"), before, "configuration written")


def JT_addons_test_run_and_export() -> None:
    """
        Test (plan 18 section 12.3): `T` runs `addons --test -f json -o <report>` in a child like System > Self-test
        runs `jccs test` (the broken addon fails, exit 84), `t` runs `addons --test <name>` with the seed and filter
        fields, a bad seed is refused, and `X` exports the report as json.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(addons_test_argv("fake", "addons/fake/*", 7, 2.5), ("addons", "--test", "fake", "--filter", "addons/fake/*", "--seed", "7", "--timeout", "2.5", "-f", "json"), "argv")
    Assertion.eq(addons_test_argv(None, None, None, None), ("addons", "--test", "-f", "json"), "argv of every addon")
    with addon_project(broken=True) as (root, env, candidates):
        launcher: AddonTestLauncher = AddonTestLauncher(candidates)
        app: Any = make_app(env, root, launcher=launcher, addon_candidates=candidates)
        export: Path = root / "addons-test.json"

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_idle(app, pilot)
            app.show_tab("project", "addons")
            view: Any = app.pane("project").addons_view
            await wait_for(pilot, lambda: len(view.rows) == 2)
            view.query_one("#addons-table").focus()
            await pilot.press("T")
            await wait_for(pilot, lambda: view.test_report is not None)
            await wait_idle(app, pilot)
            job: Any = [job for job in app.jobs.jobs if job.title == "Addons test"][-1]
            facts: dict[str, Any] = {
                "all": (job.argv, int(job.exit_code), {entry["id"]: entry["status"] for entry in view.test_report["tests"]}),
                "summary": _render(view.query_one("#addons-test-summary")),
                "results": view.query_one("#addons-test-results").row_count,
            }
            view.query_one("#addons-test-seed").value = "x"
            view.action_test()
            facts["bad seed"] = [notice.text for notice in app.notifications.notices][-1]
            view.query_one("#addons-test-seed").value = "7"
            view.query_one("#addons-test-filter").value = "addons/fake/*"
            view.query_one("#addons-table").move_cursor(row=1)
            view.query_one("#addons-table").focus()
            await pilot.press("t")
            await wait_for(pilot, lambda: view.test_report is not None and view.test_argv[2:3] == ("fake",))
            await wait_idle(app, pilot)
            job = [job for job in app.jobs.jobs if job.title == "Addons test"][-1]
            facts["one"] = (job.argv, int(job.exit_code), sorted({entry["status"] for entry in view.test_report["tests"]}))
            facts["child"] = launcher.launched[-1][0][4:]
            view.action_export_tests()
            await pilot.pause()
            app.screen.dismiss("json")
            await pilot.pause()
            app.screen.query_one("Input").value = str(export)
            await pilot.press("enter")
            await wait_for(pilot, export.exists, 10)
            await wait_idle(app, pilot)
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        argv, code, statuses = facts["all"]
        Assertion.eq((argv, code), (("addons", "--test", "-f", "json"), 84), "Test all job")
        Assertion.eq(statuses["addons/broken/manifest"], "failed", f"broken addon: {statuses}")
        Assertion(statuses["addons/fake/manifest"] == "passed" and len(statuses) >= 3, f"statuses: {statuses}")
        Assertion("failed" in facts["summary"] and "exit 84" in facts["summary"], f"summary: {facts['summary']}")
        Assertion.eq(facts["results"], len(statuses), "result rows")
        Assertion("Seed: give an integer" in facts["bad seed"], f"bad seed: {facts['bad seed']}")
        argv, code, kinds = facts["one"]
        Assertion.eq((argv, code, kinds), (("addons", "--test", "fake", "--filter", "addons/fake/*", "--seed", "7", "-f", "json"), 0, ["passed"]), "Test of one addon")
        Assertion("-o" in facts["child"], f"child argv: {facts['child']}")
        Assertion.eq(json.loads(export.read_text(encoding="utf-8"))["summary"]["failed"], 0, "exported report")


def JT_addons_off_session() -> None:
    """
        `jccs ui --no-addons` (JCCS_DISABLE_ADDONS, ui/10 E138): the header tag `addons off` (a click opens Project >
        Addons), every row `disabled` with the banner, Check and Test disabled, and the addon rules absent from Rules.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_project(ADDON_CONFIG.replace("languages = c, fake\n", ""), disabled=True) as (root, env, candidates):
        app: Any = make_app(env, root, addon_candidates=candidates)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_idle(app, pilot)
            parts: list[tuple[str, str, str]] = app.query_one("#header").parts()
            app.header_clicked("addons")
            await wait_idle(app, pilot)
            view: Any = app.pane("project").addons_view
            await wait_for(pilot, lambda: len(view.rows) == 1)
            facts: dict[str, Any] = {
                "parts": parts, "tab": (app.active_tab, app.pane("project").sub_tab), "rows": [(row.name, row.state) for row in view.rows],
                "banner": _render(view.query_one("#addons-banner")),
                "check": view.query_one("#addons-check").disabled and view.query_one("#addons-test").disabled,
            }
            app.show_tab("rules")
            pane: Any = app.pane("rules")
            await wait_for(pilot, lambda: pane.model is not None and not pane._loading)
            facts["rules"] = [rule_id for rule_id in pane.model.rules if rule_id.startswith("fake:")]
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion(("addons", "addons off", "bold") in facts["parts"], f"header: {facts['parts']}")
        Assertion.eq(facts["tab"], ("project", "addons"), "header click")
        Assertion.eq(facts["rows"], [("fake", "disabled")], "rows")
        Assertion("Addons are disabled for this session" in facts["banner"], f"banner: {facts['banner']}")
        Assertion(facts["check"], "Check or Test enabled with addons off")
        Assertion.eq(facts["rules"], [], "addon rules in Rules")


def JT_addons_no_language_left() -> None:
    """
        ui/10 E140: only addon languages selected and addons disabled: the check is refused (exit 4) and Overview and
        Findings show the check message with `Project > Addons (7) shows why`.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_project(ADDON_CONFIG.replace("languages = c, fake\n", "languages = fake\n"), disabled=True) as (root, env, candidates):
        app: Any = make_app(env, root, addon_candidates=candidates)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, int | None]:
            await wait_idle(app, pilot)
            app.run_check()
            await wait_for(pilot, lambda: app.session.check_error is not None)
            await wait_idle(app, pilot)
            overview: str = _render(app.pane("overview").query_one("#overview-error"))
            app.show_tab("findings")
            await wait_idle(app, pilot)
            return overview, _render(app.pane("findings").query_one("#findings-stale")), app.session.last_exit_code
        overview, findings, code = run_pilot(app, scenario)
        Assertion.eq(code, 4, "exit code")
        for name, text in (("overview", overview), ("findings", findings)):
            Assertion("Check refused: No language to check: fake needs an addon" in text and "Project > Addons (7) shows why." in text, f"{name}: {text}")


def JT_addons_run_with_addons_languages_and_filter() -> None:
    """
        A check of a project with an addon: the Run panel names the checked languages, Findings offers the Language
        filter (only with addons, UI-17) and keeps the rows of one language; a vanilla project shows neither.

        Returns
        ----------
        None
            Nothing.
    """
    from dataclasses import replace

    from sources.ui.tabs.findings.model import set_view_filters, view_filters

    with addon_project() as (root, env, candidates):
        app: Any = make_app(env, root, addon_candidates=candidates)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: app.session.analysed is not None)
            app.show_tab("findings")
            await wait_idle(app, pilot)
            pane: Any = app.pane("findings")
            facts: dict[str, Any] = {"line": languages_line(app.session.analysed), "tile": pane.query_one("#filter-language").display}
            set_view_filters(app, replace(view_filters(app), language="fake"))
            pane.reload_view()
            await wait_idle(app, pilot)
            facts["languages"] = {row.language for row in pane.listed}
            facts["paths"] = {row.path for row in pane.listed}
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(facts["line"], "Languages: c, fake", "run panel languages")
        Assertion(facts["tile"], "language filter hidden with addons")
        Assertion.eq((facts["languages"], facts["paths"]), ({"fake"}, {"a.fake"}), "rows of the language")
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root = make_project(Path(directory) / "plain", {"main.c": CLEAN_SOURCE})
        plain_app: Any = make_app(env, root)

        async def vanilla(app: Any, pilot: Any) -> tuple[str, bool]:
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: app.session.analysed is not None)
            app.show_tab("findings")
            await wait_idle(app, pilot)
            return languages_line(app.session.analysed), app.pane("findings").query_one("#filter-language").display
        line, shown = run_pilot(plain_app, vanilla)
        Assertion.eq((line, shown), ("", False), "vanilla project unchanged (ADD-13)")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the addon screens of jccs ui (ui/08 section 9, ui/10 section 13, plan 18 section 6.3).
JTT_JCCS_UI_Addons: JarTest = JarTest()
JTT_JCCS_UI_Addons.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Addons.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Addons))
