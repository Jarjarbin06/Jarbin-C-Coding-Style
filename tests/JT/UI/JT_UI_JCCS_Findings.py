import json
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.ui.backend.check import CheckRun, ExportRequest, ExportTarget, FindingRow, group_rows, rank_groups
from sources.ui.jobs import JobContext
from sources.ui.run_settings import RunSettings
from sources.ui.tabs.findings.export import target_errors
from sources.ui.tabs.findings.file_view import editor_command
from sources.ui.tabs.findings.model import ViewFilters, filter_rows, path_matches, sort_rows
from tests.JT.UI.fakes_check import read_json, run_cli, set_settings
from tests.JT.UI.helpers import CLEAN_SOURCE, DIRTY_SOURCE, HEADER, make_app, make_project, run_pilot, screen_text, show_tab, temporary_global, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


# A second dirty file: two trailing spaces (minor, safe fix) in a function.
SECOND_SOURCE: str = HEADER + "int other(void)\n{\n    return 1; \n} \n"


def _row(index: int, path: str = "src/a.c", severity: str = "minor", *, rule: str = "layout/spaces", code: str = "C-L3",
         review: bool = False, counted: bool = True, safe: bool = False, line: int = 1, message: str = "message") -> FindingRow:
    """
        A finding row for the model tests.

        Parameters
        ----------
        index : int
            Row index.
        path : str
            File.
        severity : str
            Severity.
        rule : str
            Rule id.
        code : str
            Code.
        review : bool
            Review item.
        counted : bool
            Counted.
        safe : bool
            Safe fix.
        line : int
            Line.
        message : str
            Message.

        Returns
        ----------
        FindingRow
            The row.
    """
    return FindingRow(index, path, line, 1, None, severity, review, False, code, code, rule, rule.split("/")[0], "Title", message,
                      counted, safe, f"fp{index}", None)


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


def _toasts(app: Any) -> list[str]:
    """
        Texts of the toasts of the session.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        list[str]
            The texts.
    """
    return [notice.text for notice in app.notifications.notices]


# ---------------------------------------------------------------------------
# Model (no Textual)
# ---------------------------------------------------------------------------

def JT_findings_view_filters() -> None:
    """
        View filters combine with AND: severities, review, rules, category, path prefix and glob, fix, search, files
        (ui/04 section 5.2).

        Returns
        ----------
        None
            Nothing.
    """
    rows: list[FindingRow] = [
        _row(0, "src/a.c", "major", rule="functions/goto", code="C-C3"), _row(1, "src/b.c", "minor", safe=True),
        _row(2, "lib/c.c", "info", counted=False, message="Spaces here"), _row(3, "src/a.c", "info", review=True, counted=False),
    ]
    Assertion.eq(len(filter_rows(rows, ViewFilters())), 4, "no filter")
    Assertion.eq([row.index for row in filter_rows(rows, ViewFilters(severities=frozenset({"major"}), review=False))], [0], "severity")
    Assertion.eq([row.index for row in filter_rows(rows, ViewFilters(severities=frozenset()))], [3], "review only")
    Assertion.eq([row.index for row in filter_rows(rows, ViewFilters(rules="c-c3"))], [0], "rule code")
    Assertion.eq([row.index for row in filter_rows(rows, ViewFilters(category="layout"))], [1, 2, 3], "category")
    Assertion.eq([row.index for row in filter_rows(rows, ViewFilters(path="src/"))], [0, 1, 3], "path prefix")
    Assertion(path_matches("src/x/y.c", "src/**/*.c") and not path_matches("lib/y.c", "src/*"), "path glob")
    Assertion.eq([row.index for row in filter_rows(rows, ViewFilters(fix="safe"))], [1], "fix safe")
    Assertion.eq([row.index for row in filter_rows(rows, ViewFilters(search="SPACES"))], [2], "search")
    Assertion.eq([row.index for row in filter_rows(rows, ViewFilters(files=frozenset({"lib/c.c"})))], [2], "files")
    Assertion.eq([row.index for row in filter_rows(rows, ViewFilters(), new_only=True, new_indexes=frozenset({1}))], [1], "new only")


def JT_findings_sort() -> None:
    """
        Default order: severity (fatal first), then path, line, column; review items last; columns sort and reverse.

        Returns
        ----------
        None
            Nothing.
    """
    rows: list[FindingRow] = [_row(0, "b.c", "minor"), _row(1, "a.c", "major"), _row(2, "a.c", "minor", line=3), _row(3, "a.c", "info", review=True)]
    Assertion.eq([row.index for row in sort_rows(rows)], [1, 2, 0, 3], "default order")
    Assertion.eq([row.index for row in sort_rows(rows, "location")], [1, 3, 2, 0], "location order")
    Assertion.eq([row.index for row in sort_rows(rows, "sev", True)], [3, 0, 2, 1], "reversed")


def JT_findings_groups_and_top() -> None:
    """
        Group modes (plan 08 section 4.4): file in natural order, rule by most findings, severity fatal first, review
        items last; `top` keeps the largest groups and counts the hidden ones (section 4.5).

        Returns
        ----------
        None
            Nothing.
    """
    rows: list[FindingRow] = [
        _row(0, "f10.c", "minor"), _row(1, "f2.c", "major", rule="functions/goto", code="C-C3"), _row(2, "f2.c", "minor"),
        _row(3, "f2.c", "info", review=True, counted=False),
    ]
    Assertion.eq([key for key, _, _ in group_rows(rows, "file")], ["f2.c", "f10.c", "@review"], "file groups")
    Assertion.eq([key for key, _, _ in group_rows(rows, "rule")], ["layout/spaces", "functions/goto", "@review"], "rule groups")
    Assertion.eq([key for key, _, _ in group_rows(rows, "severity")], ["major", "minor", "@review"], "severity groups")
    kept, hidden = rank_groups(group_rows(rows, "file"), 1)
    Assertion.eq(([key for key, _, _ in kept], hidden), (["f2.c", "@review"], 1), "top 1")
    Assertion.eq(rank_groups(group_rows(rows, "file"), None)[1], 0, "no top")


def JT_findings_editor_command() -> None:
    """
        `o` runs `$VISUAL`, else `$EDITOR`, split without a shell; known editors get `+<line>` (ui/04 section 6.4).

        Returns
        ----------
        None
            Nothing.
    """
    path: Path = Path("/p/a.c")
    Assertion.eq(editor_command({"EDITOR": "vim -u NONE"}, path, 12), ["vim", "-u", "NONE", "+12", "/p/a.c"], "vim")
    Assertion.eq(editor_command({"VISUAL": "code --wait", "EDITOR": "vim"}, path, 3), ["code", "--wait", "/p/a.c"], "visual first")
    Assertion(editor_command({}, path, 1) is None, "no editor")


def JT_export_target_errors() -> None:
    """
        Two targets on the same path, a directory or an empty path are row errors (K9).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / "out").mkdir()
        errors: dict[int, str] = target_errors(root, [ExportTarget("json", "a.json"), ExportTarget("html", "a.json"), ExportTarget("text", "out"), ExportTarget("sarif", " ")])
        Assertion.eq(sorted(errors), [1, 2, 3], f"errors: {errors}")
        Assertion("Same path as target 1" in errors[1] and "is a directory" in errors[2], f"messages: {errors}")


def JT_export_argv() -> None:
    """
        The command line of a `Report` export keeps the run flags, replaces the display flags by the dialog ones and
        adds one `--report FORMAT:PATH` per target (ui/04 section 5.10).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.backend.check import CheckBackend

    base: tuple[str, ...] = RunSettings(fail_on="major", since_last=True, group_by="rule").to_argv("/r")
    request: ExportRequest = ExportRequest((ExportTarget("sarif", "a.sarif"), ExportTarget("text", "a.txt"), ExportTarget("github", "g.txt")),
                                           min_severity="major", explain=True, group_by="file", top=2, max_annotations=5)
    argv: tuple[str, ...] = CheckBackend.export_argv(base, request)
    line: str = " ".join(argv)
    Assertion("--fail-on major" in line and "--no-history" in line, f"run flags: {line}")
    Assertion("--since-last" not in line and "--group-by file --top 2" in line and "--min-severity major" in line, f"display flags: {line}")
    Assertion("--report sarif:a.sarif --report text:a.txt --report github:g.txt" in line and "--max-annotations 5" in line, f"targets: {line}")
    Assertion("--explain" in line, f"explain: {line}")


# ---------------------------------------------------------------------------
# Findings tab (pilot, real engine)
# ---------------------------------------------------------------------------

def JT_findings_table_and_count() -> None:
    """
        The table lists every diagnostic with its columns; the count line says `N of M shown  0 hidden below info
        0 filtered`; `M` hides the majors, `x` clears (ui/04 sections 5.1 and 5.2, plan 17 section 5.3).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[int, str, int, str, int]:
            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            pane: Any = app.pane("findings")
            total: int = len(pane.listed)
            count: str = str(app.query_one("#findings-count").render())
            await pilot.press("M")
            await pilot.pause()
            without_major: int = len(pane.listed)
            filtered: str = str(app.query_one("#findings-count").render())
            await pilot.press("x")
            await pilot.pause()
            return total, count, without_major, filtered, len(pane.listed)
        total, count, without_major, filtered, cleared = run_pilot(app, scenario)
        Assertion(total >= 2, f"rows: {total}")
        Assertion(count.startswith(f"{total} of {total} shown  0 hidden below info  0 filtered"), f"count: {count}")
        Assertion.eq(without_major, total - 1, "M did not hide the major finding")
        Assertion("1 filtered" in filtered, f"count: {filtered}")
        Assertion.eq(cleared, total, "x did not clear the filters")


def JT_findings_language_select_without_addons() -> None:
    """
        The Language filter is a Select of the filter bar (ui/04 section 5.2), hidden without addons so that the
        vanilla bar is unchanged (ADD-13): its only option is `lang: all`, and a language filter left from another
        project (a language the report does not have) shows `all`.

        Returns
        ----------
        None
            Nothing.
    """
    from dataclasses import replace

    from sources.ui.tabs.findings.model import set_view_filters, view_filters

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[str, bool, list[str], Any, int]:
            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            pane: Any = app.pane("findings")
            select: Any = pane.query_one("#filter-language")
            set_view_filters(app, replace(view_filters(app), language="python"))
            pane.reload_view()
            await pilot.pause()
            return type(select).__name__, select.display, [value for _, value in select._options], select.value, len(pane.listed)
        kind, shown, options, value, rows = run_pilot(app, scenario)
        Assertion.eq((kind, shown, options, value), ("Select", False, ["all"], "all"), "vanilla Language Select")
        Assertion.eq(rows, 0, "the view filter still applies (no row of that language)")


def JT_findings_min_severity_live() -> None:
    """
        `>` raises the minimum severity without a run; counted findings below it are hidden too (`hide_below`, UIK-11).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], str, int, tuple[str, ...]]:
            from sources.ui.jobs import JobKind

            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            checks: int = sum(1 for job in app.jobs.jobs if job.kind is JobKind.CHECK)
            for _ in range(3):
                await pilot.press("greater_than_sign")
                await pilot.pause()
            pane: Any = app.pane("findings")
            return ([row.severity for row in pane.listed], str(app.query_one("#findings-min").render()),
                    sum(1 for job in app.jobs.jobs if job.kind is JobKind.CHECK) - checks, app.check_argv())
        severities, minimum, started, argv = run_pilot(app, scenario)
        Assertion("minor" not in severities and "major" not in severities, f"rows below fatal shown: {severities}")
        Assertion("min: fatal" in minimum and "fail-on" not in minimum, f"min select: {minimum}")
        Assertion.eq(started, 0, "a display change ran a check")
        Assertion("--min-severity" in argv and argv[argv.index("--min-severity") + 1] == "fatal", f"argv: {argv}")


def JT_findings_group_fold_and_top() -> None:
    """
        `b` groups the table (file mode first), `z` folds every group, `t` keeps the largest group and adds the
        `more` row (ui/04 section 5.5).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": DIRTY_SOURCE, "src/other.c": SECOND_SOURCE})
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], int, list[str], str]:
            from sources.ui.run_settings import current

            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            pane: Any = app.pane("findings")
            await pilot.press("b")
            await pilot.pause()
            kinds: list[str] = [kind for kind, _ in pane.entries]
            await pilot.press("z")
            await pilot.pause()
            folded: int = len(pane.entries)
            await pilot.press("Z")
            await pilot.press("t")
            await pilot.pause()
            await pilot.press("1")
            await pilot.press("enter")
            await pilot.pause()
            return kinds, folded, [kind for kind, _ in pane.entries], current(app.session).group_by
        kinds, folded, after_top, mode = run_pilot(app, scenario)
        Assertion.eq(mode, "file", "group mode")
        Assertion(kinds.count("group") >= 2 and kinds[0] == "group", f"entries: {kinds}")
        Assertion.eq(folded, kinds.count("group"), "z did not fold every group")
        Assertion("more" in after_top, f"top row missing: {after_top}")


def JT_findings_summary_view() -> None:
    """
        `=` shows the summary view (totals, per-rule and per-file tables); `Escape` returns to the table (UIK-16).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, int, str]:
            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            pane: Any = app.pane("findings")
            await pilot.press("equals_sign")
            await pilot.pause()
            view: str = pane.view
            totals: str = str(app.query_one("#summary-totals").render())
            rules: int = app.query_one("#summary-rules").row_count
            await pilot.press("escape")
            await pilot.pause()
            return view, totals, rules, pane.view
        view, totals, rules, back = run_pilot(app, scenario)
        Assertion.eq(view, "summary", "= did not show the summary")
        Assertion("Files: 1 analysed, 0 skipped" in totals and "FAILED" in totals, f"totals: {totals}")
        Assertion(rules >= 2, f"rule rows: {rules}")
        Assertion.eq(back, "table", "Escape did not return to the table")


def JT_findings_marks() -> None:
    """
        `m` marks a row, `Ctrl+A` marks every shown row; the detail line becomes the action bar; `Escape` clears the
        marks before leaving the tab (ui/04 section 5.8).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[int, str, int, int, str]:
            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            pane: Any = app.pane("findings")
            app.query_one("#findings-table").focus()
            await pilot.press("m")
            await pilot.pause()
            one: int = len(pane.marked)
            detail: str = str(app.query_one("#findings-detail").render())
            await pilot.press("ctrl+a")
            await pilot.pause()
            every: int = len(pane.marked)
            await pilot.press("escape")
            await pilot.pause()
            return one, detail, every, len(pane.marked), app.active_tab
        one, detail, every, after, tab = run_pilot(app, scenario)
        Assertion.eq(one, 1, "m did not mark")
        Assertion(detail.startswith("1 marked: f fix"), f"action bar: {detail}")
        Assertion(every >= 2, "Ctrl+A did not mark every row")
        Assertion.eq(after, 0, "Escape did not clear the marks")
        Assertion.eq(tab, "findings", "the first Escape left the tab instead of clearing the marks")


def JT_findings_new_disabled_without_reference() -> None:
    """
        Without a recorded full run, `n` is refused with the reason of ui/10 E50.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[bool, list[str]]:
            from sources.ui.run_settings import current

            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            app.query_one("#findings-table").focus()
            await pilot.press("n")
            await pilot.pause()
            return current(app.session).since_last, _toasts(app)
        since, toasts = run_pilot(app, scenario)
        Assertion(not since, "since-last turned on without a reference")
        Assertion(any(text.startswith("No previous full run to compare with: UI checks are not recorded.") for text in toasts), f"toasts: {toasts}")


def JT_file_screen_navigation() -> None:
    """
        `Enter` opens the File screen at the row: header, gutter, `n`/`N` move between diagnostics, `q` returns
        (ui/04 section 6).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, int, int, str, str]:
            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            pane: Any = app.pane("findings")
            app.query_one("#findings-table").focus()
            await pilot.press("enter")
            await pilot.pause()
            view: str = pane.view
            header: str = str(app.query_one("#file-header").render())
            file_view: Any = app.query_one("#view-file")
            first: int = file_view.selected
            await pilot.press("n")
            await pilot.pause()
            second: int = file_view.selected
            major_line: int = next(row.line for row in pane.listed if row.severity == "major")
            marker: str = app.query_one("#file-source").markers.get(major_line, ("",))[0]
            drawn: str = next((line.split("goto end;")[0] for line in screen_text(app) if "goto end;" in line), "")
            gutter: str = marker if f"{major_line} M" in " ".join(drawn.split()) else f"{marker} (not drawn: {drawn!r})"
            await pilot.press("q")
            await pilot.pause()
            return view, header, first, second, gutter, pane.view
        view, header, first, second, gutter, back = run_pilot(app, scenario)
        Assertion.eq(view, "file", "Enter did not open the File screen")
        Assertion(header.startswith("src/main.c  ") and "finding" in header, f"header: {header}")
        Assertion.eq(second, first + 1, "n did not move")
        Assertion.eq(gutter, "M", "no major marker in the gutter of the major finding line")
        Assertion.eq(back, "table", "q did not return")


def JT_file_screen_missing_and_deleted() -> None:
    """
        Opening a file deleted after the check gives the ErrorModal of ui/10 E34; a file deleted while shown gives
        the banner of E35 and disables the fix preview.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": DIRTY_SOURCE, "src/other.c": SECOND_SOURCE})
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, str, list[str]]:
            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            pane: Any = app.pane("findings")
            (root / "src" / "other.c").unlink()
            pane.open_file("src/other.c")
            await pilot.pause()
            modal: str = type(app.screen).__name__
            modal_text: str = " ".join(screen_text(app))
            await pilot.press("escape")
            await pilot.pause()
            pane.open_file("src/main.c")
            await pilot.pause()
            (root / "src" / "main.c").unlink()
            app.query_one("#view-file").check_disk()
            await pilot.pause()
            banner: str = str(app.query_one("#file-banner").render())
            app.query_one("#view-file").action_fix_preview()
            await pilot.pause()
            return modal, modal_text, banner, _toasts(app)
        modal, text, banner, toasts = run_pilot(app, scenario)
        Assertion.eq(modal, "ErrorModal", "no ErrorModal for a missing file")
        Assertion("Cannot open src/other.c" in text and "the file no longer exists" in text, "E34 text")
        Assertion(banner.startswith("src/main.c was deleted after run #1: its findings come from that run. Press r to check again."), f"E35: {banner}")
        Assertion(any("was deleted: nothing to fix" in toast for toast in toasts), f"fix preview not disabled: {toasts}")


def JT_file_screen_changed_on_disk() -> None:
    """
        A change of `(st_mtime_ns, st_size)` shows `File changed on disk since the last check: r re-runs it` and marks
        the report stale (UIK-19, ui/10 E38).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[str, list[str]]:
            from sources.ui.tabs.findings.model import stale_reasons

            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            app.pane("findings").open_file("src/main.c")
            await pilot.pause()
            (root / "src" / "main.c").write_text(DIRTY_SOURCE + "\n\n", encoding="utf-8")
            app.query_one("#view-file").check_disk()
            await wait_idle(app, pilot)
            return str(app.query_one("#file-banner").render()), stale_reasons(app)
        banner, reasons = run_pilot(app, scenario)
        Assertion.eq(banner, "File changed on disk since the last check: r re-runs it", "banner")
        Assertion("files changed on disk" in reasons, f"stale: {reasons}")


def JT_file_screen_no_editor() -> None:
    """
        `o` without `$VISUAL` nor `$EDITOR` opens the ErrorModal of ui/04 section 6.4.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[str, str]:
            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            app.pane("findings").open_file("src/main.c")
            await pilot.pause()
            app.query_one("#view-file").action_open_editor()
            await pilot.pause()
            return type(app.screen).__name__, " ".join(screen_text(app))
        modal, text = run_pilot(app, scenario)
        Assertion.eq(modal, "ErrorModal", "no ErrorModal")
        Assertion("Set $VISUAL or $EDITOR to open files from jccs ui." in text, "message")


def JT_export_report_equals_cli() -> None:
    """
        An export in `Report` mode equals the `--report` file of its command line, time fields aside (ui/04
        INVARIANT), for json and sarif; the toast names the file. The files go to `.JCCS/`, which no check analyses.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[tuple[str, ...], list[str]]:
            from sources.ui.tabs.findings.export import PendingExport, submit_export

            await _report(app, pilot)
            request: ExportRequest = ExportRequest((ExportTarget("json", ".JCCS/ui.json"), ExportTarget("sarif", ".JCCS/ui.sarif")), min_severity="info")
            job: Any = submit_export(app, PendingExport(request))
            await wait_for(pilot, lambda: job.finished)
            await pilot.pause()
            return job.argv, _toasts(app)
        argv, toasts = run_pilot(app, scenario)
        cli: list[str] = [item.replace("ui.json", "cli.json").replace("ui.sarif", "cli.sarif") for item in argv]
        run_cli(cli, env, root)
        Assertion.eq(read_json(root / ".JCCS" / "ui.json"), read_json(root / ".JCCS" / "cli.json"), "json export differs from the command line")
        Assertion.eq(read_json(root / ".JCCS" / "ui.sarif"), read_json(root / ".JCCS" / "cli.sarif"), "sarif export differs from the command line")
        Assertion("2 reports written" in toasts, f"toasts: {toasts}")


def JT_export_every_format_and_rows() -> None:
    """
        One export writes every format; `Marked rows` keeps only the given rows; a failed target does not stop the
        others (ui/04 section 5.10).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        (root / "blocked").mkdir()
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[Any, Any]:
            from sources.ui.tabs.findings.model import current_run

            await _report(app, pilot)
            run: CheckRun | None = current_run(app)
            assert run is not None
            targets: tuple[ExportTarget, ...] = tuple(ExportTarget(name, f"out/r.{name}") for name in ("text", "json", "junit", "sarif", "github", "html"))
            every: Any = app.backend.check.export_body(run, ExportRequest(targets + (ExportTarget("json", "blocked"),)))(_context(app))
            marked: Any = app.backend.check.export_body(run, ExportRequest((ExportTarget("json", "marked.json"),), indexes=(0,)))(_context(app))
            return every, marked
        every, marked = run_pilot(app, scenario)
        Assertion.eq(len(every.result.written), 6, f"written: {every.result.written}")
        Assertion.eq([path for path, _ in every.result.failed], ["blocked"], "directory target")
        Assertion(all((root / "out" / f"r.{name}").is_file() for name in ("text", "json", "junit", "sarif", "github", "html")), "files")
        document: Any = json.loads((root / "marked.json").read_text(encoding="utf-8"))
        Assertion.eq(marked.result.written[0][2], 1, "marked rows")
        Assertion.eq(len(document.get("diagnostics", [])), 1, f"json document of the marked row: {document.get('diagnostics')}")


def _context(app: Any) -> JobContext:
    """
        A job context to call a body directly in a test.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        JobContext
            The context.
    """
    from sources.ui.jobs import Job, JobKind, JobSpec, LockGroup

    job: Job = Job(0, JobSpec(JobKind.EXPORT, "test", (), lambda context: None), LockGroup.FREE)  # type: ignore[arg-type, return-value]
    return JobContext(job, app.services, lambda job: None)


def JT_export_dialog() -> None:
    """
        `X` opens the export dialog with the equivalent command line; a second target, then `Ctrl+S`, writes both
        files.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, list[str]]:
            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            app.query_one("#findings-table").focus()
            await pilot.press("X")
            await pilot.pause()
            modal: str = type(app.screen).__name__
            app.screen.action_add_target()
            await pilot.pause()
            await pilot.pause()
            command: str = str(app.screen.query_one("#export-command").render())
            await pilot.press("ctrl+s")
            await wait_idle(app, pilot)
            return modal, command, sorted(path.name for path in root.glob("jccs-report.*"))
        modal, command, files = run_pilot(app, scenario)
        Assertion.eq(modal, "ExportModal", "X did not open the dialog")
        Assertion("--report json:jccs-report.json --report text:jccs-report.txt" in command, f"command: {command}")
        Assertion.eq(files, ["jccs-report.json", "jccs-report.txt"], "files written")


def JT_findings_selected_code_and_palette() -> None:
    """
        The global `E` uses the code of the selected row (`selected_code`); the palette lists `Open file:` entries.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE.replace("return 0;", "return 0; ")})
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[str | None, list[str]]:
            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            pane: Any = app.pane("findings")
            return pane.selected_code(), [entry.text for entry in pane.palette_entries()]
        code, entries = run_pilot(app, scenario)
        Assertion(code is not None and code.startswith("C-"), f"selected code: {code}")
        Assertion("Open file: src/main.c" in entries and "Export report" in entries, f"palette: {entries}")


def JT_findings_since_last_banner() -> None:
    """
        With a reference run and `n` on, the banner names the run and the counts; a partial scope adds `Fixed counts
        only the analysed files.` (ui/04 section 5.4, ui/10 E51).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE, "src/other.c": CLEAN_SOURCE.replace("main", "other")})
        run_cli(["check", "--no-log", "-r", str(root)], env, root)
        (root / "src" / "main.c").write_text(DIRTY_SOURCE, encoding="utf-8")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[str, str]:
            await _report(app, pilot)
            set_settings(app, RunSettings(since_last=True))
            await pilot.pause()
            full: str = str(app.query_one("#findings-since").render())
            set_settings(app, RunSettings(since_last=True, scope="paths", paths=("src/main.c",)))
            app.run_check()
            await wait_idle(app, pilot)
            await pilot.pause()
            return full, str(app.query_one("#findings-since").render())
        full, partial = run_pilot(app, scenario)
        Assertion(full.startswith("New since run #") and " new, 0 fixed" in full, f"banner: {full}")
        Assertion("Fixed counts only the analysed files." in partial, f"partial banner: {partial}")


def JT_disable_rules_for_files() -> None:
    """
        `Disable these rules for these files` writes `[override:<path>] disable` through a diff preview and the
        next check no longer reports the rule there (ui/04 section 5.8, UIK-26).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, list[str]]:
            from sources.ui.tabs.findings import actions
            from sources.ui.tabs.findings.model import current_model

            await _report(app, pilot)
            model: Any = current_model(app)
            major: list[FindingRow] = [row for row in model.rows if row.severity == "major" and not row.review]
            actions.disable_rules_for_files(app, major)
            await pilot.pause()
            screen: str = type(app.screen).__name__
            runs: int = app.session.run_number
            await pilot.click("#confirm")
            await wait_for(pilot, lambda: app.session.run_number > runs, 30)
            await wait_idle(app, pilot)
            return screen, [row.rule_id for row in current_model(app).rows]
        screen, rules = run_pilot(app, scenario)
        text: str = (root / ".JCCS" / "jccs.ini").read_text(encoding="utf-8")
        Assertion.eq(screen, "DiffPreviewModal", "no preview")
        Assertion("[override:src/main.c]" in text and "control_structures/goto" in text, "override not written")
        Assertion("control_structures/goto" not in rules, f"rule still reported: {rules}")


def JT_findings_live_column_and_filter() -> None:
    """
        In live mode the `Live` column marks the rows new in the last live run (`live.new`), and `live.filter` keeps
        only them (ui/05).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], int]:
            from sources.ui.tabs.findings.model import current_model

            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            model: Any = current_model(app)
            app.session.live = True
            app.session.extra["live.new"] = frozenset({model.rows[0].fingerprint})
            pane: Any = app.pane("findings")
            pane.reload_view()
            columns: list[str] = pane._columns()
            app.session.extra["live.filter"] = True
            pane.reload_view()
            listed: int = len(pane.listed)
            app.session.live = False
            app.session.extra["live.filter"] = False
            return columns, listed
        columns, listed = run_pilot(app, scenario)
        Assertion("live" in columns, f"columns: {columns}")
        Assertion.eq(listed, 1, "live filter")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the Findings tab, the File screen and the export dialog (ui/04 sections 5, 6 and 5.10, ui/11).
JTT_JCCS_UI_Findings: JarTest = JarTest()
JTT_JCCS_UI_Findings.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Findings.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Findings))
