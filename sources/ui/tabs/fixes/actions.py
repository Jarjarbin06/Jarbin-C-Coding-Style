from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from sources.constants import AFTER_CHECK, ANSWER_REVIEW, ANSWER_WRITE, FIXES_WRITE_RELOADS, FIX_REJECTED_CODE
from sources.enums import FixItemState
from sources.ui.jobs import Job, JobKind, JobSpec, JobState, LockGroup
from sources.ui.modals.tools import DiffPreviewModal, Hunk
from sources.ui.tabs.fixes.modals import FixAllModal
from sources.ui.text import list_names, plural

if TYPE_CHECKING:
    from sources.engine.api import CheckReport
    from sources.ui.app import JccsApp


# Journals kept by `create_journal` (plan 07 section 9, `JOURNAL_RETENTION`).
JOURNALS_KEPT: int = 5


def in_app(app: "JccsApp", callback: Callable[[Job], None]) -> Callable[[Job], None]:
    """
        A job `on_done` that runs through `App.call_later`: the callback always runs from the message queue of the
        app, after the reloads of the job, so it can push screens safely.

        Parameters
        ----------
        app : JccsApp
            The app.
        callback : Callable[[Job], None]
            The callback.

        Returns
        ----------
        Callable[[Job], None]
            The `on_done` to give to the JobSpec.
    """
    def deferred(job: Job) -> None:
        """
            Run the callback from the message queue of the app.

            Parameters
            ----------
            job : Job
                The finished job.

            Returns
            ----------
            None
                Nothing.
        """
        app.call_later(callback, job)
    return deferred


def fixes_pane(app: "JccsApp") -> Any:
    """
        The Fixes pane, None when it is not the one of this package.

        Parameters
        ----------
        app : JccsApp
            The app.

        Returns
        ----------
        Any
            The pane.
    """
    from sources.ui.tabs.fixes.pane import Pane

    try:
        pane: Any = app.pane("fixes")
    except KeyError:
        return None
    return pane if isinstance(pane, Pane) else None


def keep_journal(app: "JccsApp") -> bool:
    """
        State of the `Keep a journal` check box of Fixes > Session (ui/04 UIK-22; on at each start).

        Parameters
        ----------
        app : JccsApp
            The app.

        Returns
        ----------
        bool
            Whether writes keep a journal.
    """
    pane: Any = fixes_pane(app)
    return True if pane is None else bool(pane.keep_journal)


def include_unsafe(app: "JccsApp") -> bool:
    """
        State of the `Include unsafe fixes` check box of Fixes > Session (plan 31, FIXQ-03; off at each start).

        Parameters
        ----------
        app : JccsApp
            The app.

        Returns
        ----------
        bool
            Whether the session lists the unsafe fixes too.
    """
    pane: Any = fixes_pane(app)
    return False if pane is None else bool(pane.include_unsafe)


def fix_argv(app: "JccsApp", *, partial: bool = False, backup: bool = True, diff: bool = False, unsafe: bool = False) -> tuple[str, ...]:
    """
        Equivalent command line of a fix job (ui/04 section 9): `check --fix [--diff] [-i] [--no-backup]
        [--unsafe-fixes]` and the run settings of `check_argv`.

        Parameters
        ----------
        app : JccsApp
            The app.
        partial : bool
            Whether only part of the fixes is accepted (`-i` with a scripted accepted set).
        backup : bool
            Whether a journal is kept.
        diff : bool
            `--diff` (session builds, `D`).
        unsafe : bool
            `--unsafe-fixes` (a session that lists the unsafe fixes).

        Returns
        ----------
        tuple[str, ...]
            The arguments.
    """
    base: tuple[str, ...] = app.check_argv()
    flags: list[str] = ["--fix"]
    if unsafe:
        flags.append("--unsafe-fixes")
    if diff:
        flags.append("--diff")
    else:
        if partial:
            flags.append("-i")
        if not backup:
            flags.append("--no-backup")
    return ("check", *flags, *base[1:])


def write_question(fixes: int, files: list[str] | tuple[str, ...], backup: bool, *, safe: bool = False, name_file: bool = False) -> str:
    """
        Question of a fix write (ui/04 sections 4, 6.3, 7.4).

        Parameters
        ----------
        fixes : int
            Fixes written.
        files : list[str] | tuple[str, ...]
            Files written.
        backup : bool
            Whether a journal is kept.
        safe : bool
            Whether the fixes are named `safe fixes` (Fix all safe).
        name_file : bool
            Whether a single file is named (File screen).

        Returns
        ----------
        str
            The question.
    """
    what: str = plural(fixes, "safe fix" if safe else "fix", "safe fixes" if safe else "fixes")
    where: str = files[0] if name_file and len(files) == 1 else plural(len(files), "file")
    if backup:
        return f"Write {what} to {where}? A journal is kept (jccs check --rollback)."
    return f"Write {what} to {where} without a journal? JCCS cannot roll them back."


def context_lines(context: Any, backup: bool, paths: list[str] | tuple[str, ...] | None = None) -> list[str]:
    """
        Lines a write confirmation adds: dirty files (ui/10 E64) and the journal pruned (E63).

        Parameters
        ----------
        context : Any
            The FixContext of the write.
        backup : bool
            Whether a journal is kept.
        paths : list[str] | tuple[str, ...] | None
            Files written (None: every dirty file of the context).

        Returns
        ----------
        list[str]
            The lines.
    """
    lines: list[str] = []
    dirty: list[str] = [path for path in context.dirty if paths is None or path in paths]
    if dirty:
        verb: str = "has" if len(dirty) == 1 else "have"
        lines.append(f"{plural(len(dirty), 'file')} {verb} uncommitted changes" + (": the journal can restore them." if backup else "."))
        lines.append(list_names(dirty))
    if backup and len(context.journals) >= JOURNALS_KEPT:
        lines.append(f"The oldest journal ({context.journals[0]}) is removed to keep {JOURNALS_KEPT}.")
    return lines


def can_write(app: "JccsApp") -> "CheckReport | None":
    """
        The report a fix applies to, or None with a toast when fixing is not possible now (ui/04 section 8).

        Parameters
        ----------
        app : JccsApp
            The app.

        Returns
        ----------
        CheckReport | None
            The analysed report.
    """
    if app.session.root is None:
        app.toast("Open or create a project first.", "warning")
        return None
    if app.session.config_error is not None or app.session.check_error is not None:
        app.toast("Fixes are disabled until a check succeeds: fix the problem, then press r.", "warning")
        return None
    report: "CheckReport | None" = app.session.analysed
    if report is None:
        app.toast("Waiting for the first check...", "information")
        return None
    return report


def submit_apply(app: "JccsApp", report: "CheckReport", decisions: Any, *, backup: bool, title: str,
                 from_session: bool = False, on_done: Callable[[Job], None] | None = None) -> Job | None:
    """
        Start a fix write (ui/04 sections 7.4 and 9): a `fix` job of the write group running `run_fixes`, whose argv
        is `check --fix` when every fix is accepted, else `check --fix -i`; a check follows (UIJ-05).

        Parameters
        ----------
        app : JccsApp
            The app.
        report : CheckReport
            Report the decisions were taken on.
        decisions : Any
            FixDecisions.
        backup : bool
            Whether a journal is kept.
        title : str
            Title of the job.
        from_session : bool
            Whether the write applies Fixes > Session (its decisions are then reset to the skipped ones).
        on_done : Callable[[Job], None] | None
            Called after the result is reported.

        Returns
        ----------
        Job | None
            The job.
    """
    argv: tuple[str, ...] = fix_argv(app, partial=not decisions.accept_everything, backup=backup, unsafe=bool(getattr(decisions, "unsafe", False)))

    def done(job: Job) -> None:
        report_apply(app, job)
        pane: Any = fixes_pane(app)
        if pane is not None:
            pane.write_ended(job, from_session)
        if on_done is not None:
            on_done(job)
    job: Job | None = app.submit(JobSpec(JobKind.FIX, title, argv, app.backend.fixes.apply_body(report, decisions, backup=backup),
                                         group=LockGroup.WRITE, cwd=app.session.root, on_done=in_app(app, done), reloads=FIXES_WRITE_RELOADS))
    pane = fixes_pane(app)
    if job is not None and pane is not None:
        pane.write_started(job)
    return job


def report_apply(app: "JccsApp", job: Job) -> None:
    """
        Tell the result of a fix write (ui/04 section 7.4, ui/10 E57 and E60 to E62).

        Parameters
        ----------
        app : JccsApp
            The app.
        job : Job
            The finished write.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.backend.fixes import ApplyResult

    result: Any = job.result
    if not isinstance(result, ApplyResult):
        output: str = job.output.text("stderr").strip()
        app.show_error("Fix failed", output or (str(job.error) if job.error is not None else "The fix job failed."), log=True)
        return
    if result.error is not None:
        app.show_error("Cannot write the fix journal",
                       f"{result.error} No file was changed. Free some space, or untick Keep a journal to fix without one.",
                       "Turn off Keep a journal to write without one", log=True)
        return
    if result.written:
        journal: str = f" (journal {result.journal_id})" if result.journal_id else " (no journal)"
        action: Callable[[], Any] | None = (lambda: show_journal(app, result.journal_id)) if result.journal_id else None
        app.toast(f"{plural(result.fixes, 'fix', 'fixes')} written to {plural(len(result.written), 'file')}{journal}", "information", action)
    elif not result.failed and not result.modified:
        app.toast("No file changed: the verification refused the accepted fixes.", "warning")
    if result.rejected:
        count: int = len(result.rejected)
        app.toast(f"{plural(count, 'fix', 'fixes')} rejected by verification and not applied: see Fixes > Session ({FIX_REJECTED_CODE}).",
                  "warning", lambda: app.show_tab("fixes", "session"))
    if result.modified:
        verb: str = "was" if len(result.modified) == 1 else "were"
        app.toast(f"{plural(len(result.modified), 'file')} changed on disk and {verb} not written: {', '.join(result.modified)}", "warning")
    if result.failed:
        path, reason = result.failed[0]
        total: int = len(result.written) + len(result.failed) + len(result.modified)
        app.toast(f"cannot rewrite {path}: {reason}", "error")
        app.show_error("Cannot rewrite a file",
                       f"Cannot rewrite {path}: {reason}. {len(result.written)} of {total} files were fixed and journaled; "
                       "the others are unchanged. Roll back in Fixes > Journals if needed.", log=True)


def show_journal(app: "JccsApp", journal_id: str | None) -> None:
    """
        Open Fixes > Journals on a journal (`Show journal` of the write toast).

        Parameters
        ----------
        app : JccsApp
            The app.
        journal_id : str | None
            The journal.

        Returns
        ----------
        None
            Nothing.
    """
    pane: Any = fixes_pane(app)
    app.show_tab("fixes", "journals", then=lambda: pane.journals.select_journal(journal_id) if pane is not None and journal_id else None)


def _check_again(app: "JccsApp", changed: tuple[str, ...], then: Callable[[], None]) -> None:
    """
        ui/10 E58: files changed since the report; a check runs first, then the action runs on its result.

        Parameters
        ----------
        app : JccsApp
            The app.
        changed : tuple[str, ...]
            Files changed on disk.
        then : Callable[[], None]
            The action to run after the check.

        Returns
        ----------
        None
            Nothing.
    """
    app.toast(f"Checking again before fixing: {plural(len(changed), 'file')} changed.", "information")
    app.session.extra[AFTER_CHECK] = then
    app.run_check(reason="fix")


def fix_all(app: "JccsApp") -> None:
    """
        Overview `f`: Fix all safe (ui/04 section 4, UIK-18; plan 17 section 9.1): the `check --fix` code path, after a
        confirmation naming the number of fixes and files, with `Review first` opening Fixes > Session.

        Parameters
        ----------
        app : JccsApp
            The app.

        Returns
        ----------
        None
            Nothing.
    """
    report: "CheckReport | None" = can_write(app)
    if report is None:
        return
    count: Any = app.backend.fixes.safe_fix_count(report)
    if count.fixes == 0:
        app.toast(f"No safe fix: none of the {plural(count.findings, 'finding')} has an automatic fix.", "information")
        return

    def prepared(job: Job) -> None:
        if job.state is not JobState.DONE:
            app.show_error("Cannot prepare the fixes", job.output.text("stderr").strip() or str(job.error), log=True)
            return
        context: Any = job.result
        if context.changed:
            _check_again(app, context.changed, lambda: fix_all(app))
            return
        backup: bool = keep_journal(app)
        body: str = "\n".join(context_lines(context, backup, count.files) or [f"Files: {list_names(count.files, 5)}"])

        def answer(choice: str | None) -> None:
            if choice == ANSWER_WRITE:
                submit_apply(app, report, app.backend.fixes.accept_everything(), backup=backup, title="Fix all safe")
            elif choice == ANSWER_REVIEW:
                app.show_tab("fixes", "session")
        app.push_screen(FixAllModal(write_question(count.fixes, count.files, backup, safe=True), body, "Write", destructive=not backup), answer)
    app.submit(JobSpec(JobKind.READ, "Prepare fixes", fix_argv(app, diff=True), app.backend.fixes.context_body(report, count.files),
                       cwd=app.session.root, on_done=in_app(app, prepared)))


def preview_file(app: "JccsApp", path: str) -> None:
    """
        File screen `f` (ui/04 section 6.3, plan 17 UI-09): `DiffPreviewModal` of the safe fixes of a file, one hunk
        per fix; the accepted set is written through the selection entry point of `check --fix -i` (journal kept),
        then a check runs.

        Parameters
        ----------
        app : JccsApp
            The app.
        path : str
            File, relative POSIX path from the project root.

        Returns
        ----------
        None
            Nothing.
    """
    _preview(app, path, None)


def preview_fix(app: "JccsApp", path: str, line: int, code: str | None = None) -> None:
    """
        `Fix this` of the File screen context menu (ui/04 section 6.3): the same preview with the fixes of one
        diagnostic line (and code) only.

        Parameters
        ----------
        app : JccsApp
            The app.
        path : str
            File.
        line : int
            Line of the diagnostic.
        code : str | None
            Code of the diagnostic (None: every fix of the line).

        Returns
        ----------
        None
            Nothing.
    """
    _preview(app, path, (line, code))


def _preview(app: "JccsApp", path: str, only: tuple[int, str | None] | None) -> None:
    """
        Build the fixes of a file in a job, then open the preview.

        Parameters
        ----------
        app : JccsApp
            The app.
        path : str
            File.
        only : tuple[int, str | None] | None
            Line and code of the single fix, None for every fix of the file.

        Returns
        ----------
        None
            Nothing.
    """
    report: "CheckReport | None" = can_write(app)
    if report is None:
        return
    if path not in app.backend.fixes.safe_fix_count(report).files:
        app.toast(f"No safe fix in {path}.", "information")
        return

    def built(job: Job) -> None:
        if job.state is not JobState.DONE:
            if job.state is JobState.FAILED:
                app.show_error("Cannot collect the safe fixes", job.output.text("stderr").strip() or str(job.error), log=True)
            return
        build: Any = job.result
        if path in build.context.changed:
            _check_again(app, build.context.changed, lambda: _preview(app, path, only))
            return
        items: list[Any] = [item for item in build.session.items(path) if item.state is FixItemState.PENDING]
        if only is not None:
            items = [item for item in items if item.line == only[0] and (only[1] is None or item.code == only[1])]
        if not items:
            app.toast(f"No safe fix to apply in {path}: the verification refused them.", "information")
            return
        _open_preview(app, report, build, items, path, single=only is not None)
    app.submit(JobSpec(JobKind.FIX, f"Fix preview of {path}", fix_argv(app, diff=True),
                       app.backend.fixes.build_body(report, targets=[path]), group=LockGroup.ANALYSIS,
                       cwd=app.session.root, on_done=in_app(app, built)))


def item_title(item: Any) -> str:
    """
        Title of the hunk of an item: location, code and message.

        Parameters
        ----------
        item : Any
            A FixItem.

        Returns
        ----------
        str
            The title.
    """
    return f"{item.path}:{item.line}:{item.column}  {item.code}  {item_message(item)}"


def item_message(item: Any) -> str:
    """
        Message of an item without its leading code.

        Parameters
        ----------
        item : Any
            A FixItem.

        Returns
        ----------
        str
            The message.
    """
    prefix: str = f"{item.code}: "
    return item.message[len(prefix):] if item.message.startswith(prefix) else item.message


def _open_preview(app: "JccsApp", report: "CheckReport", build: Any, items: list[Any], path: str, *, single: bool) -> None:
    """
        `DiffPreviewModal` of some fixes of a file, then the write confirmation (ui/04 sections 6.3 and 10).

        Parameters
        ----------
        app : JccsApp
            The app.
        report : CheckReport
            Report the fixes were built on.
        build : Any
            The SessionBuild of the file.
        items : list[Any]
            Pending items shown.
        path : str
            File.
        single : bool
            Whether one fix only is shown (`Fix this`).

        Returns
        ----------
        None
            Nothing.
    """
    hunks: list[Hunk] = [Hunk(item_title(item), item.hunk) for item in items]
    left_out: int = build.overlaps.get(path, 0) if not single else 0
    title: str = f"Safe fixes of {path}"
    if left_out:
        title += f" ({plural(left_out, 'fix', 'fixes')} left out: they overlap fixes of higher priority. Fix again after this run to apply them.)"

    def chosen(accepted: list[int] | None) -> None:
        if not accepted:
            return
        keys: list[Any] = [items[index].key for index in accepted]
        everything: bool = len(accepted) == len(items) and not single
        decisions: Any = app.backend.fixes.accept_keys(keys, path if everything else None)
        backup: bool = keep_journal(app)
        body: str = "\n".join(context_lines(build.context, backup, [path]))
        app.confirm(write_question(len(keys), [path], backup, name_file=True), body, "Write",
                    lambda: submit_apply(app, report, decisions, backup=backup, title=f"Fix {path}"), destructive=not backup)
    app.push_screen(DiffPreviewModal(title, hunks, confirm="Write"), chosen)
