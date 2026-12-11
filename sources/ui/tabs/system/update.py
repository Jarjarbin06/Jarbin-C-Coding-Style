from typing import Any

from textual import on
from textual.containers import Horizontal, VerticalScroll
from textual.widget import Widget
from textual.widgets import Button, Label, Markdown, RadioButton, RadioSet, Static

from sources.enums import ExitCode
from sources.ui.backend.system import UpdateInfo, child_error
from sources.ui.console.runner import RELOAD_INSTALL
from sources.ui.jobs import Job, JobContext, JobKind, JobResult, JobSpec, JobState, LockGroup
from sources.ui.modals.dialogs import ChoiceModal, ProgressModal
from sources.ui.session import EVENT_INSTALL
from sources.ui.tabs.system.common import SystemView, scope_bindings
from sources.ui.text import clock_time, plural


# Channels of `update` (plan 12 section 8).
CHANNELS: tuple[str, ...] = ("stable", "beta")

# Results of an installing update after which a restart is needed (ui/09 section 4.4).
INSTALLED_RESULTS: frozenset[str] = frozenset({"updated", "rolled_back"})

# Value of the pin picker that removes the pin.
PIN_LATEST: str = "latest"

# Lines of the release notes shown in the pin confirmation.
NOTES_EXCERPT_LINES: int = 15

# Text of an update check that cannot reach the network (ui/10 E91).
NETWORK_TEXT: str = "Cannot reach the release server: {reason}. Check the network or the proxy (HTTPS_PROXY), then press Check again."


class UpdateView(SystemView):
    """
        System > Update (ui/09 section 4): installation, channel, pin, last check; check, notes, update, pin and
        rollback.
        (SystemView -> UpdateView)

        Attributes
        ----------
        info : UpdateInfo | None
            Local update state.
        latest : str | None
            Latest version of the last check.
        check_text : str
            Result of the last check of the session.
        notes : str
            Release notes shown.
        channel : str
            Channel used by the next action.
        restart_needed : bool
            Whether an update was installed in this session.
    """

    SUB_TAB: str = "update"
    BINDINGS = scope_bindings("system.update")

    def __init__(self) -> None:
        """
            Create the view.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self.info: UpdateInfo | None = None
        self.latest: str | None = None
        self.check_text: str = "no check in this session"
        self.notes: str = ""
        self.channel: str | None = None
        self.restart_needed: bool = False
        self.announced: bool = False
        self.result_text: str = ""
        self._info_loading: bool = False

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        yield Static("Reading the installation...", id="update-info", markup=False)
        with Horizontal(classes="system-toolbar"):
            yield Label("Channel")
            with RadioSet(id="update-channel"):
                for channel in CHANNELS:
                    yield RadioButton(channel, id=f"update-channel-{channel}", value=channel == CHANNELS[0])
        with Horizontal(classes="system-toolbar"):
            yield Button("Check (c)", id="update-check")
            yield Button("Notes (n)", id="update-notes")
            yield Button("Update (u)", id="update-install")
            yield Button("Pin a version (p)", id="update-pin")
            yield Button("Roll back (b)", id="update-rollback")
        yield Static("", id="update-result", markup=False)
        with Horizontal(classes="system-buttons"):
            yield Button("Retry", id="update-retry")
            yield Button("Copy the manual command", id="update-copy-manual")
        with Horizontal(classes="system-buttons"):
            yield Label("", id="update-notes-title")
            yield Button("Copy", id="update-copy-notes")
        with VerticalScroll(id="update-notes-box", classes="system-detail"):
            yield Markdown("", id="update-notes-view")

    def on_mount(self) -> None:
        """
            Hide what has no content yet.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#update-retry").display = False
        self.query_one("#update-copy-notes").display = False
        self.query_one("#update-copy-manual").display = False

    def default_focus(self) -> Widget | None:
        """
            The Check button.

            Returns
            ----------
            Widget | None
                The button.
        """
        return self.query_one("#update-check", Button)

    def on_shown(self) -> None:
        """
            Read the local state once (no network, UIS-03, UIS-05).

            Returns
            ----------
            None
                Nothing.
        """
        if self.info is None:
            self.load_info()

    def on_session_event(self, event: str) -> None:
        """
            After an install, the update needs a restart; read the state again.

            Parameters
            ----------
            event : str
                Event.

            Returns
            ----------
            None
                Nothing.
        """
        if event == EVENT_INSTALL:
            self.load_info()

    def load_info(self) -> None:
        """
            Read the installation and the update state in a `read` job.

            Returns
            ----------
            None
                Nothing.
        """
        if self._info_loading:
            return
        self._info_loading = True

        def done(job: Job) -> None:
            self._info_loading = False
            if isinstance(job.result, UpdateInfo):
                self.info = job.result
                if self.channel is None:
                    self.channel = job.result.channel
                    self.query_one(f"#update-channel-{self.channel}", RadioButton).value = True
            elif job.state is JobState.FAILED:
                self.query_one("#update-info", Static).update(f"Cannot read the installation: {job.error}")
            self.render_state()
        self.jccs.submit(JobSpec(JobKind.READ, "Update state", (), self.jccs.backend.system.update_info_body(),
                                 on_done=done))

    # ------------------------------------------------------------------ display

    def render_state(self) -> None:
        """
            Header block and button states (ui/09 sections 4.1 and 4.6).

            Returns
            ----------
            None
                Nothing.
        """
        info: UpdateInfo | None = self.info
        if info is None:
            return
        method: str = f"{info.method} ({info.installer})" if info.installer else info.method
        previous: str = f"{info.previous} (rollback available)" if info.previous else "none"
        lines: list[str] = [
            f"Installed     jccs {info.current}" + ("   restart needed" if self.restart_needed else ""),
            f"Method        {method}",
            f"Location      {info.location}",
            f"Updatable     {'yes' if info.problem is None else 'no: ' + info.problem}",
            f"Pin           {info.pinned or 'none'}",
            f"Previous      {previous}",
            f"Last check    {self.check_text}",
        ]
        self.query_one("#update-info", Static).update("\n".join(lines))
        unknown: bool = info.method == "unknown"
        blocked: str | None = "Install method unknown: update JCCS by hand" if unknown else (info.problem if info.problem else None)
        install: Button = self.query_one("#update-install", Button)
        install.label = "Pin latest (u)" if info.pinned else (f"Update to {self.latest} (u)" if self.latest else "Update (u)")
        rollback: Button = self.query_one("#update-rollback", Button)
        rollback.label = f"Roll back to {info.previous} (b)" if info.previous else "Roll back (b)"
        for button_id in ("#update-install", "#update-pin", "#update-rollback"):
            button: Button = self.query_one(button_id, Button)
            button.disabled = blocked is not None
            button.tooltip = blocked
        self.query_one("#update-notes", Button).disabled = unknown
        if blocked is None and not info.previous:
            rollback.disabled = True
            rollback.tooltip = "No previous install recorded"
        manual: Button = self.query_one("#update-copy-manual", Button)
        manual.display = blocked is not None
        if blocked is not None and not self.result_text:
            self._result(f"{blocked}. Manual command: {info.manual}")

    def chosen_channel(self) -> str:
        """
            Channel of the next action.

            Returns
            ----------
            str
                `stable` or `beta`.
        """
        return self.channel or (self.info.channel if self.info is not None else CHANNELS[0])

    def channel_argv(self) -> list[str]:
        """
            `--channel <c>` when the chosen channel differs from the remembered one.

            Returns
            ----------
            list[str]
                The arguments.
        """
        channel: str = self.chosen_channel()
        remembered: str = self.info.channel if self.info is not None else CHANNELS[0]
        return ["--channel", channel] if channel != remembered else []

    @on(RadioSet.Changed, "#update-channel")
    def _channel_changed(self, event: RadioSet.Changed) -> None:
        """
            A channel was chosen.

            Parameters
            ----------
            event : RadioSet.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        label: str = str(event.pressed.label)
        if label in CHANNELS:
            self.channel = label

    def _result(self, text: str, *, retry: bool = False) -> None:
        """
            Show the result line.

            Parameters
            ----------
            text : str
                Text.
            retry : bool
                Whether `Retry` is offered.

            Returns
            ----------
            None
                Nothing.
        """
        self.result_text = text
        self.query_one("#update-result", Static).update(text)
        self.query_one("#update-retry").display = retry

    # ------------------------------------------------------------------ check and notes

    def action_check_update(self) -> None:
        """
            `c`: `update --check --json` in the `free` group, in process (UIS-17).

            Returns
            ----------
            None
                Nothing.
        """
        argv: tuple[str, ...] = ("update", "--check", "--json", *self.channel_argv())
        self._result("Checking...")
        self.jccs.submit(JobSpec(JobKind.READ, "Update check", argv, self.jccs.backend.system.update_read_body(argv), group=LockGroup.FREE,
                                 on_done=self._checked))

    def _checked(self, job: Job) -> None:
        """
            Result of a check (exit 10 is `done`, UIJ-01).

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        result: Any = job.result
        if job.state is JobState.CANCELLED:
            self._result("Check cancelled.")
            return
        if not isinstance(result, dict):
            message, _ = child_error([text for stream, text in job.output.lines() if stream == "stderr"])
            self._result(NETWORK_TEXT.format(reason=message.rstrip(".")), retry=True)
            return
        now: str = clock_time(self.jccs.wall_clock())
        channel: str = str(result.get("channel"))
        latest: str | None = result.get("latest")
        self.latest = latest
        if latest is None:
            text: str = f"no release on the {channel} channel"
        elif result.get("pinned"):
            text = f"pinned to {result['pinned']} (latest {channel}: {latest})"
        elif result.get("update_available"):
            text = f"update available: {latest} ({channel})"
        else:
            text = f"up to date ({channel})"
        self.check_text = f"{now}  {text}"
        self._result(text)
        available: bool = bool(result.get("update_available"))
        self.set_mark(available or self.restart_needed)
        if available and not self.announced:
            self.announced = True
            self.jccs.toast(f"jccs {latest} is available (installed: {result.get('current')}). Open System > Update to read the notes.",
                            "information", lambda: self.jccs.show_tab("system", "update"))
        self.render_state()

    def action_show_notes(self, version: str | None = None, then: Any = None) -> None:
        """
            `n`: `update --notes --json [--pin <v>]`, shown as Markdown (ui/09 section 4.2).

            Parameters
            ----------
            version : str | None
                Version of the notes, None for the latest of the channel.
            then : Any
                Called with the notes text when they arrive (pin confirmation).

            Returns
            ----------
            None
                Nothing.
        """
        argv: tuple[str, ...] = ("update", "--notes", "--json", *(["--pin", version] if version else []), *self.channel_argv())

        def done(job: Job) -> None:
            result: Any = job.result
            if not isinstance(result, dict):
                message, _ = child_error([text for stream, text in job.output.lines() if stream == "stderr"])
                self._result(f"Cannot read the release notes: {message}", retry=False)
                if then is not None:
                    then("")
                return
            self.notes = str(result.get("notes") or "")
            self.query_one("#update-notes-title", Label).update(f"Release notes {result.get('version')}")
            self.query_one("#update-notes-view", Markdown).update(self.notes)
            self.query_one("#update-copy-notes").display = bool(self.notes)
            if then is not None:
                then(self.notes)
        self.jccs.submit(JobSpec(JobKind.READ, "Release notes", argv, self.jccs.backend.system.update_read_body(argv), group=LockGroup.FREE,
                                 on_done=done))

    def action_switch_channel(self) -> None:
        """
            `C`: switch between stable and beta for the next check, notes, update or pin.

            Returns
            ----------
            None
                Nothing.
        """
        self.channel = CHANNELS[(CHANNELS.index(self.chosen_channel()) + 1) % len(CHANNELS)]
        self.query_one(f"#update-channel-{self.channel}", RadioButton).value = True
        self.jccs.toast(f"Channel: {self.channel}", "information")

    # ------------------------------------------------------------------ installing actions

    def _blocked(self) -> str | None:
        """
            Why installing actions are refused now: unknown method, problem, unsaved changes.

            Returns
            ----------
            str | None
                The reason, None when allowed.
        """
        info: UpdateInfo | None = self.info
        if info is None:
            return "The installation is still being read."
        if info.method == "unknown":
            return "Install method unknown: update JCCS by hand."
        if info.problem is not None:
            return f"Cannot update: {info.problem}. Install it yourself: {info.manual}"
        unsaved: int = sum(self.jccs.pane(tab).unsaved_changes() for tab in ("projects", "overview", "findings", "rules", "insights", "fixes", "live", "project"))
        if unsaved:
            return f"Save or discard {plural(unsaved, 'unsaved change')} first: jccs ui restarts after an update."
        return None

    def _confirm_install(self, title: str, body: str, confirm: str, argv: tuple[str, ...], version: str | None = None, notes: str | None = None) -> None:
        """
            Confirmation of an installing action, then the child job with the progress modal (ui/09 section 4.3).

            Parameters
            ----------
            title : str
                Question.
            body : str
                What happens.
            confirm : str
                Button.
            argv : tuple[str, ...]
                Command line (`-y --json` included).
            version : str | None
                Target version, for the installed addons it would make invalid; None when unknown.
            notes : str | None
                Release notes of the target (its addon API), None when not read.

            Returns
            ----------
            None
                Nothing.
        """
        blocked: str | None = self._blocked()
        if blocked is not None:
            self.jccs.show_error("Cannot update now", blocked)
            return
        running: list[Job] = [job for job in self.jccs.jobs.running() if job.group is not LockGroup.WRITE]
        if running:
            body += f"\n\n{plural(len(running), 'running job')} will be cancelled."
        warnings: list[str] = self.jccs.backend.system.update_addon_warnings(version, notes) if version else []
        if warnings:
            body += f"\n\nAddons that would become invalid with {version}:\n" + "\n".join(f"- {line}" for line in warnings)
        body += "\n\nYour projects, history and settings are kept (plan 12 section 10.3)."
        self.jccs.confirm(title, body, confirm, lambda: self._install(argv, running))

    def _install(self, argv: tuple[str, ...], cancel: list[Job]) -> None:
        """
            Cancel the running read jobs, then start the `install` child job.

            Parameters
            ----------
            argv : tuple[str, ...]
                Command line.
            cancel : list[Job]
                Jobs to cancel first.

            Returns
            ----------
            None
                Nothing.
        """
        for job in cancel:
            self.jccs.jobs.cancel(job.id)
        inner: Any = self.jccs.backend.system.update_child_body(argv)

        def body(context: JobContext) -> JobResult:
            context.job.spec.reloads = frozenset({RELOAD_INSTALL})
            outcome: JobResult = inner(context)
            installed: bool = isinstance(outcome.result, dict) and outcome.result.get("result") in INSTALLED_RESULTS
            if not installed:
                context.job.spec.reloads = frozenset()
            return outcome
        spec: JobSpec = JobSpec(JobKind.UPDATE, "Update", argv, body, group=LockGroup.INSTALL, reloads=frozenset({RELOAD_INSTALL}),
                                on_done=self._installed)
        job: Job | None = self.jccs.submit(spec)
        if job is not None:
            self.jccs.push_screen(ProgressModal("Updating jccs", job.id, cancellable=False))

    def _installed(self, job: Job) -> None:
        """
            End of an installing update: restart flow, toast, or the error (ui/09 section 4.4, ui/10 E93 to E95); waits for
            the progress modal to close so that its dismissal never closes the error.

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        if isinstance(self.jccs.screen, ProgressModal):
            self.set_timer(0.3, lambda: self._installed(job))
            return
        result: Any = job.result
        current: str = self.info.current if self.info is not None else "?"
        if isinstance(result, dict) and job.state is JobState.DONE:
            kind: str = str(result.get("result"))
            if kind in INSTALLED_RESULTS:
                self.restart_needed = True
                self.set_mark(True)
                self._result(f"jccs {result.get('to')} is installed; restart jccs ui to use it.")
            elif kind == "pinned":
                self.jccs.toast(f"jccs {current} is pinned to {result.get('pinned')}; pin latest to unpin.", "information")
            else:
                self.jccs.toast(f"jccs {current} is up to date.", "information")
            self.load_info()
            return
        if job.state is JobState.CANCELLED:
            return
        message, hint = child_error([text for stream, text in job.output.lines() if stream == "stderr"])
        exit_code: int = int(job.exit_code) if job.exit_code is not None else int(ExitCode.INTERNAL)
        if message.startswith("Cannot start jccs"):
            self.jccs.show_error("Cannot start jccs", f"{message}. The Python interpreter of this jccs no longer exists.", "Restart jccs ui.", log=True)
            return
        self.jccs.show_error(f"Update failed (exit {exit_code})", f"{message}\njccs {current} is still installed.", hint, log=True, doctor=True)
        self.load_info()

    def action_update_now(self) -> None:
        """
            `u`: install the latest version of the channel (or `--pin latest` when pinned).

            Returns
            ----------
            None
                Nothing.
        """
        info: UpdateInfo | None = self.info
        if info is not None and info.pinned:
            self._pin(PIN_LATEST)
            return
        target: str = self.latest or f"the latest {self.chosen_channel()} release"
        version: str = self.latest or "<version>"
        body: str = f"Installer command: {self.jccs.backend.system.update_manual(info, version)}" if info is not None else ""
        if self.notes:
            body += "\nRelease notes are shown under the buttons (n)."
        method: str = f"{info.method}{f' ({info.installer})' if info and info.installer else ''}" if info is not None else ""
        self._confirm_install(f"Update jccs {info.current if info else ''} ({method}) to {target}?", body, "Update",
                              ("update", "-y", "--json", *self.channel_argv()), self.latest)

    def action_pin_version(self) -> None:
        """
            `p`: the release list (a network read, user action), then the picker (UIS-07).

            Returns
            ----------
            None
                Nothing.
        """
        blocked: str | None = self._blocked()
        if blocked is not None:
            self.jccs.show_error("Cannot pin now", blocked)
            return
        channel: str = self.chosen_channel()

        def done(job: Job) -> None:
            if not isinstance(job.result, list):
                message, _ = child_error([text for stream, text in job.output.lines() if stream == "stderr"])
                self._result(NETWORK_TEXT.format(reason=message.rstrip(".")), retry=False)
                return
            info: UpdateInfo | None = self.info
            choices: list[tuple[str, str]] = [(PIN_LATEST, f"latest ({channel}, removes the pin)")]
            for index, (version, prerelease) in enumerate(job.result):
                tags: list[str] = [tag for tag, on in (("installed", info is not None and version == info.current),
                                                       ("pinned", info is not None and version == info.pinned),
                                                       ("latest", index == 0), ("pre-release", prerelease)) if on]
                choices.append((version, version + (f"  ({', '.join(tags)})" if tags else "")))
            self.jccs.push_screen(ChoiceModal(f"Pin a version ({channel})", choices, info.pinned if info else None),
                                  lambda value: self._pin(value) if value else None)
        self.jccs.submit(JobSpec(JobKind.READ, "Release list", (), self.jccs.backend.system.releases_body(channel),
                                 on_done=done))

    def _pin(self, version: str) -> None:
        """
            Pin a version (notes first) or remove the pin, after a confirmation.

            Parameters
            ----------
            version : str
                Version, or `latest`.

            Returns
            ----------
            None
                Nothing.
        """
        argv: tuple[str, ...] = ("update", "--pin", version, "-y", "--json", *self.channel_argv())
        if version == PIN_LATEST:
            self._confirm_install(f"Remove the pin and install the latest {self.chosen_channel()} release?",
                                  "The pin is removed; the next updates follow the channel.", "Pin latest", argv, self.latest)
            return

        def with_notes(notes: str) -> None:
            excerpt: str = "\n".join(notes.splitlines()[:NOTES_EXCERPT_LINES])
            self._confirm_install(f"Pin jccs to {version}?", f"Updates stop at {version} until you pin latest.\n\n{excerpt}", f"Pin {version}", argv, version, notes)
        self.action_show_notes(version, with_notes)

    def action_roll_back(self) -> None:
        """
            `b`: reinstall the previous version, after a confirmation that names it (removes the pin).

            Returns
            ----------
            None
                Nothing.
        """
        info: UpdateInfo | None = self.info
        if info is not None and not info.previous:
            self.jccs.toast("No previous install recorded", "information")
            return
        previous: str = info.previous if info is not None and info.previous else "the previous version"
        self._confirm_install(f"Roll back jccs {info.current if info else ''} to {previous}?", "The pin is removed.", f"Roll back to {previous}",
                              ("update", "--rollback", "-y", "--json"), info.previous if info is not None else None)

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Buttons of the view.

            Parameters
            ----------
            event : Button.Pressed
                The press.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        actions: dict[str, Any] = {
            "update-check": self.action_check_update, "update-retry": self.action_check_update, "update-notes": self.action_show_notes,
            "update-install": self.action_update_now, "update-pin": self.action_pin_version, "update-rollback": self.action_roll_back,
        }
        button: str = event.button.id or ""
        if button in actions:
            actions[button]()
        elif button == "update-copy-notes":
            self.jccs.copy(self.notes, "release notes")
        elif button == "update-copy-manual" and self.info is not None:
            self.jccs.copy(self.info.manual, "manual command")
