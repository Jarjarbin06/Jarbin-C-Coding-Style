import json
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.UI.helpers import CLEAN_SOURCE, make_app, make_project, run_pilot, screen_text, temporary_global, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


# Settings of the test projects: an argument, a severity and an override that names C-F4.
PROJECT_SETTINGS: str = "[rule:C-F4]\nmax_lines = 25\nseverity = minor\n\n[override:tests/]\ndisable = jccs:epitech/functions/*\n"


def _project(directory: str, settings: str = PROJECT_SETTINGS) -> Path:
    """
        A project with a configuration file.

        Parameters
        ----------
        directory : str
            Temporary directory.
        settings : str
            Text of `.jccs.ini`.

        Returns
        ----------
        Path
            The root.
    """
    root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
    (root / ".JCCS" / ".jccs.ini").write_text(settings, encoding="utf-8")
    return root


async def _viewer(app: Any, pilot: Any, code: str | None) -> Any:
    """
        Open the Explain viewer and wait for its result (or its prompt).

        Parameters
        ----------
        app : Any
            The app.
        pilot : Any
            The pilot.
        code : str | None
            Code, None for the prompt.

        Returns
        ----------
        Any
            The viewer.
    """
    await wait_idle(app, pilot)
    app.open_explain(code)
    await pilot.pause()
    await wait_idle(app, pilot)
    await pilot.pause()
    return app.screen


def JT_explain_viewer_equals_cli() -> None:
    """
        The viewer of a code shows `jccs explain <code> -r <root>`: the copied text (`Y`) and JSON (`c`) equal the
        command output with the same project, configuration and example mode (UIR-14, UIR-15).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        app: Any = make_app(env, root)
        copies: list[str] = []
        app.copy = lambda text, what="": copies.append(text)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str]:
            viewer: Any = await _viewer(app, pilot, "C-F4")
            await pilot.press("Y")
            await pilot.press("c")
            await pilot.pause()
            return type(viewer).__name__, "\n".join(screen_text(app))
        name, screen = run_pilot(app, scenario)
        _, text, _ = run_main(["explain", "C-F4", "-r", str(root), "--no-color"], root)
        _, payload, _ = run_main(["explain", "C-F4", "-r", str(root), "--json"], root)
        Assertion.eq(name, "ExplainViewer", "viewer not open")
        Assertion.eq(copies[0], text, "copied text differs from jccs explain")
        Assertion.eq(json.loads(copies[1]), json.loads(payload), "copied JSON differs from jccs explain --json")
        Assertion("max_lines = 25 (project; default 20)" in screen, "effective argument of the project not shown")
        Assertion("Severity: minor (rule file: major)" in screen, "effective severity not shown")


def JT_explain_examples_modes() -> None:
    """
        `v` cycles first pair, all (`--examples`) and hidden (`--no-examples`); the JSON of each mode equals the
        command with the same flag.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        app: Any = make_app(env, root)
        copies: list[str] = []
        app.copy = lambda text, what="": copies.append(text)

        async def scenario(app: Any, pilot: Any) -> list[str]:
            viewer: Any = await _viewer(app, pilot, "C-L3")
            argvs: list[str] = []
            for _ in range(3):
                await pilot.press("c")
                await pilot.press("v")
                await wait_idle(app, pilot)
                await pilot.pause()
                argvs.append(" ".join(app.jobs.jobs[-1].argv))
            return argvs
        argvs: list[str] = run_pilot(app, scenario)
        Assertion.eq(len(copies), 3, f"c did not copy the JSON of every mode: {copies}")
        for copied, flag in zip(copies, ([], ["--examples"], ["--no-examples"])):
            _, out, _ = run_main(["explain", "C-L3", "-r", str(root), "--json", *flag], root)
            Assertion.eq(json.loads(copied), json.loads(out), f"JSON of mode {flag}")
        Assertion("--examples" in argvs[0] and "--no-examples" in argvs[1], f"argv of the modes: {argvs}")


def JT_explain_prompt_and_unknown_code() -> None:
    """
        Without a code the viewer asks one; an unknown code shows the CLI error and its suggestions, clickable; a
        category name shows its plan 15 message.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_idle(app, pilot)
            await pilot.press("1")
            await pilot.press("E")
            await pilot.pause()
            viewer: Any = app.screen
            facts: dict[str, Any] = {"prompt": bool(viewer.query_one("#explain-prompt").display)}
            await pilot.press(*"C-F44")
            await pilot.press("enter")
            await wait_idle(app, pilot)
            await pilot.pause()
            facts["error"] = str(viewer.query_one("#explain-error").render())
            options: Any = viewer.query_one("#explain-suggestions")
            facts["suggestions"] = [str(options.get_option_at_index(index).id) for index in range(options.option_count)]
            options.highlighted = 0
            options.action_select()
            await wait_idle(app, pilot)
            await pilot.pause()
            facts["code"] = viewer.code
            facts["text"] = viewer.result.text if viewer.result else ""
            viewer._run("functions")
            await wait_idle(app, pilot)
            await pilot.pause()
            facts["category"] = str(viewer.query_one("#explain-error").render())
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        _, _, err = run_main(["explain", "C-F44"], root)
        Assertion(facts["prompt"], "no prompt without a code")
        Assertion("Unknown rule or code 'C-F44'." in facts["error"] and "C-F4" in facts["suggestions"], f"error: {facts['error']!r}")
        Assertion("C-F44" in err, "CLI message")
        Assertion.eq(facts["code"], facts["suggestions"][0], "suggestion not explained")
        Assertion(facts["text"].startswith(facts["code"]), "explanation of the suggestion")
        Assertion("is a category, not a rule" in facts["category"], f"category: {facts['category']!r}")


def JT_explain_browser_equals_list() -> None:
    """
        The Explain browser lists the codes of `explain --list` for the project (custom rules included); `c` copies
        `explain --list --json`; `Enter` opens the viewer on the row.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.rules.browser import ExplainBrowser

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        run_main(["rule", "--create", "team", "no_todo"], root)
        app: Any = make_app(env, root)
        copies: list[str] = []
        app.copy = lambda text, what="": copies.append(text)

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], str, str]:
            await wait_idle(app, pilot)
            await pilot.press("3")
            pane: Any = app.pane("rules")
            await wait_for(pilot, lambda: pane.model is not None)
            pane.select_sub_tab("explain")
            await pilot.pause()
            browser: Any = pane.query_one(ExplainBrowser)
            codes: list[str] = [entry.code for entry in pane.model.explain_entries]
            await pilot.press("c")
            browser.query_one("#rules-explain-search").value = "no_todo"
            await pilot.pause()
            browser.query_one("#rules-explain-table").focus()
            await pilot.press("enter")
            await wait_idle(app, pilot)
            await pilot.pause()
            return codes, type(app.screen).__name__, getattr(app.screen, "code", "")
        codes, screen, code = run_pilot(app, scenario)
        _, listing, _ = run_main(["explain", "--list"], root)
        _, payload, _ = run_main(["explain", "--list", "--json"], root)
        Assertion.eq(codes, [line.split("\t")[0] for line in listing.splitlines() if "\t" in line], "codes differ from explain --list")
        Assertion.eq(copies[0], payload, "copied list JSON")
        Assertion.eq(screen, "ExplainViewer", "Enter did not open the viewer")
        Assertion.eq(code, "project:team/no_todo", "viewer code of the custom rule")


def JT_explain_disable_goes_through_diff() -> None:
    """
        `Disable in this project` records a pending change and opens the save diff; nothing is written before Apply;
        Apply writes `[rule:<id>] enabled = false` (ui/06 section 10.5).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.rules.modals import SettingsDiffModal

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, "")
        config: Path = root / ".JCCS" / ".jccs.ini"
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[bool, str, str]:
            viewer: Any = await _viewer(app, pilot, "C-G7")
            await pilot.click("#explain-disable-project")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: isinstance(app.screen, SettingsDiffModal))
            diff: bool = isinstance(app.screen, SettingsDiffModal)
            before: str = config.read_text(encoding="utf-8")
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            return diff, before, config.read_text(encoding="utf-8")
        diff, before, after = run_pilot(app, scenario)
        Assertion(diff, "no diff before the write")
        Assertion.eq(before, "", "written before Apply")
        Assertion("[rule:jccs:epitech/global_scope/trailing_spaces]\nenabled = false" in after, f"not disabled: {after!r}")


def JT_explain_without_project_and_internal() -> None:
    """
        Without a project the viewer shows the built-in values and no write action is possible; an internal code has
        no Checks, Example or Turn off and no action (plan 15 section 10).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            viewer: Any = await _viewer(app, pilot, "C-F4")
            facts: dict[str, Any] = {"text": viewer.result.text, "disabled": viewer.query_one("#explain-disable-project").disabled}
            viewer._run("jccs/encoding")
            await wait_idle(app, pilot)
            await pilot.pause()
            facts["internal"] = viewer.result.text
            facts["actions"] = bool(viewer.query_one("#explain-actions").display)
            await pilot.press("escape")
            await pilot.pause()
            facts["closed"] = type(app.screen).__name__
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        _, text, _ = run_main(["explain", "C-F4", "--no-color"], Path(env["HOME"]))
        Assertion.eq(facts["text"], text, "built-in values differ from jccs explain outside a project")
        Assertion("(built-in values)" in facts["text"], "status line")
        Assertion(facts["disabled"], "disable possible without a project")
        Assertion("Detection: internal" in facts["internal"] and "Turn off" not in facts["internal"], "internal code")
        Assertion(not facts["actions"], "actions of an internal code")
        Assertion(facts["closed"] != "ExplainViewer", "Escape did not close")


def JT_explain_invalid_config_warning() -> None:
    """
        With an invalid configuration the viewer shows the built-in values and the warning of `explain` (plan 15 E9)
        in a banner.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, "[jccs]\nnot_a_key = 1\n")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str]:
            viewer: Any = await _viewer(app, pilot, "C-F4")
            return viewer.result.text, "\n".join(screen_text(app))
        text, screen = run_pilot(app, scenario)
        _, out, err = run_main(["explain", "C-F4", "-r", str(root), "--no-color"], root)
        Assertion.eq(text, out, "text with an invalid configuration")
        Assertion("showing built-in values" in screen and "showing built-in values" in err, "warning banner")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the Explain viewer and browser of jccs ui (ui/06 sections 9 and 10, ui/11 Explain).
JTT_JCCS_UI_Explain: JarTest = JarTest()
JTT_JCCS_UI_Explain.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Explain.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Explain))
