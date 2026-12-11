from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

from textual import on
from textual.binding import BindingType
from textual.containers import Horizontal
from textual.widget import Widget
from textual.widgets import Button, ContentSwitcher, Static

from sources.constants import EVENT_CONFIG, EVENT_INSTALL, EVENT_PROJECT, EVENT_REPORT, EVENT_RUN_SETTINGS
from sources.ui.backend.rules import ChangeKind, ChangeSet, PendingChange, RulesModel, RuleView
from sources.ui.jobs import Job, JobKind, JobSpec, JobState
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import PaletteEntry, TabPane, textual_bindings
from sources.ui.tabs.rules.actions import RulesActions
from sources.ui.tabs.rules.browser import ExplainBrowser
from sources.ui.tabs.rules.catalogue import CatalogueView
from sources.ui.tabs.rules.custom import CustomView
from sources.ui.tabs.rules.detail import DetailView
from sources.ui.tabs.rules.editor import EditorView
from sources.ui.tabs.rules.keys import KEYS


# Seconds between two looks at the configuration and custom rule files while the tab is shown (UIR-21).
WATCH_INTERVAL: float = 2.0

# Width below which the panes stack (ui/06 section 2.2).
WIDE_LAYOUT: int = 120


class Pane(RulesActions, TabPane):
    """
        The Rules tab (ui/06): Catalogue, Detail, Editor, Custom and Explain sub-tabs over one rules model, one
        selected rule and one change set per project (UIR-01, UIR-02).
        (TabPane -> Pane)

        Attributes
        ----------
        model : RulesModel | None
            The rules model, None before the first build.
        changes : ChangeSet
            Pending settings changes.
        selected : str | None
            Selected rule ID.
        selected_check : str | None
            Selected check of that rule.
        disk_notes : dict[tuple[str, ...], str]
            `changed on disk too` notes of a reapplied change set.
        invalid_fields : dict[str, str]
            Editor fields whose value is invalid, with the reason (blocks Save).
        saving : bool
            Whether a settings write runs.
    """

    LAZY: ClassVar[bool] = True

    SUB_TABS: ClassVar[tuple[tuple[str, str], ...]] = (
        ("catalogue", "Catalogue"), ("detail", "Detail"), ("editor", "Editor"), ("custom", "Custom"), ("explain", "Explain"),
    )
    BINDINGS: ClassVar[list[BindingType]] = textual_bindings(tuple(binding for binding in KEYS if binding.scope == "rules"))

    def __init__(self, **kwargs: Any) -> None:
        """
            Create the pane.

            Parameters
            ----------
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(**kwargs)
        self.model: RulesModel | None = None
        self.changes: ChangeSet = ChangeSet()
        self.selected: str | None = None
        self.selected_check: str | None = None
        self.disk_notes: dict[tuple[str, ...], str] = {}
        self.invalid_fields: dict[str, str] = {}
        self.saving: bool = False
        self.stale: bool = True
        self.example_mode: str = "first"
        self._loading: int = 0
        self._generation: int = 0
        self._after_load: list[Callable[[RulesModel], Any]] = []
        self._snapshot: dict[str, tuple[int, int]] = {}
        self._watch_timer: Any = None
        self._watch_reload: bool = False
        self._pending_disk: RulesModel | None = None
        self._expect_write: bool = False

    def compose(self) -> Any:
        """
            Build the tab.

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(id="rules-status"):
            yield Static("", id="rules-status-text")
            yield Static("", id="rules-unsaved")
        yield Banner("", "warning", id="rules-banner")
        with Horizontal(id="rules-disk-banner", classes="banner -warning"):
            yield Static("The configuration changed on disk.", id="rules-disk-text")
            yield Button("Reload and reapply", id="rules-disk-reapply", compact=True)
            yield Button("Discard mine", id="rules-disk-discard", compact=True)
        with ContentSwitcher(id="rules-switcher", initial="rules-catalogue"):
            yield CatalogueView(id="rules-catalogue")
            yield DetailView(id="rules-detail")
            yield EditorView(id="rules-editor")
            yield CustomView(id="rules-custom")
            yield ExplainBrowser(id="rules-explain")

    def on_mount(self) -> None:
        """
            Hide the conflict banner.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#rules-disk-banner").display = False

    # ------------------------------------------------------------------ TabPane hooks

    def select_sub_tab(self, sub_tab: str) -> None:
        """
            Show a sub-tab and focus its first control.

            Parameters
            ----------
            sub_tab : str
                Sub-tab id.

            Returns
            ----------
            None
                Nothing.
        """
        super().select_sub_tab(sub_tab)
        switcher: ContentSwitcher = self.query_one("#rules-switcher", ContentSwitcher)
        switcher.current = f"rules-{sub_tab}"
        view: Any = switcher.query_one(f"#rules-{sub_tab}")
        view.refresh_view()
        if self.jccs.active_tab == "rules":
            target: Widget | None = view.default_focus()
            if target is not None:
                self.call_later(target.focus)

    def on_session_event(self, event: str) -> None:
        """
            Follow the session: a new project drops the model and the change set; a configuration change or a new
            report rebuilds the model (now when the tab is shown, else when it is shown next).

            Parameters
            ----------
            event : str
                What changed.

            Returns
            ----------
            None
                Nothing.
        """
        if event == EVENT_PROJECT:
            self.model = None
            self.changes.clear()
            self.disk_notes.clear()
            self.invalid_fields.clear()
            self.selected = None
            self.selected_check = None
            self._pending_disk = None
            if self.is_mounted:
                self.query_one(CustomView).forget_buffers()
            self.stale = True
            self.refresh_views()
            return
        if event in (EVENT_CONFIG, EVENT_REPORT, EVENT_RUN_SETTINGS, EVENT_INSTALL):
            self.stale = True
            if self.jccs.active_tab == "rules" and self.jccs.session.root is not None:
                self.load_model()
            elif event == EVENT_INSTALL:
                self.refresh_views()

    def on_tab_shown(self) -> None:
        """
            Build the model when needed and start the watcher (UIR-21).

            Returns
            ----------
            None
                Nothing.
        """
        if self.jccs.session.root is None:
            return
        if self.model is None or self.stale:
            self.load_model()
        else:
            self.watch_files()
        if self._watch_timer is None:
            self._watch_timer = self.set_interval(WATCH_INTERVAL, self.watch_files)
        self.refresh_views()

    def unsaved_changes(self) -> int:
        """
            Pending settings changes plus modified rule file buffers (quit guard, ui/06 section 7.1).

            Returns
            ----------
            int
                The count.
        """
        return len(self.changes) + (self.query_one(CustomView).modified_count() if self.is_mounted else 0)

    def default_focus(self) -> Widget | None:
        """
            Focus of the visible sub-tab.

            Returns
            ----------
            Widget | None
                The widget.
        """
        switcher: ContentSwitcher = self.query_one("#rules-switcher", ContentSwitcher)
        view: Any = switcher.query_one(f"#{switcher.current}")
        return view.default_focus()  # type: ignore[no-any-return]

    def selected_code(self) -> str | None:
        """
            Code the global `E` key explains: the selected rule (with its check), or the Explain browser row.

            Returns
            ----------
            str | None
                The code, None without a selection.
        """
        if self.sub_tab == "explain":
            entry: Any = self.query_one(ExplainBrowser).current_entry()
            if entry is not None:
                return str(entry.rule_id or entry.code) if self._shared_code(entry.code) else str(entry.code)
        if self.sub_tab == "catalogue":
            ref: Any = self.query_one(CatalogueView).cursor_ref()
            if ref is not None and ref.kind != "category":
                self.select_rule(ref.rule_id, ref.check_id or None, refresh=False)
        view: RuleView | None = self.model.rule(self.selected) if self.model is not None else None
        if view is None:
            return None
        code: str = view.rule_id if self._shared_code(view.code) else view.code
        return f"{code}:{self.selected_check}" if self.selected_check else code

    def _shared_code(self, code: str) -> bool:
        """
            Whether several rules share a code (they are then explained by ID).

            Parameters
            ----------
            code : str
                The code.

            Returns
            ----------
            bool
                True when shared.
        """
        if self.model is None:
            return False
        return sum(1 for view in self.model.rules.values() if view.code == code) > 1

    def go_back(self) -> bool:
        """
            `q`, `Escape`: leave the rule file editor (focus to the file list), else let the app go back.

            Returns
            ----------
            bool
                True when handled.
        """
        if self.sub_tab == "custom":
            return self.query_one(CustomView).leave_editor()
        if self.sub_tab == "editor":
            return self.query_one(EditorView).cancel_field()
        return False

    def palette_entries(self) -> list[PaletteEntry]:
        """
            Palette entries of the tab (ui/06 sections 5, 8 and 10).

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        entries: list[PaletteEntry] = [
            PaletteEntry("New custom rule", lambda: self._from_palette("custom", self.action_new_rule), "key n"),
            PaletteEntry("Import rule file", lambda: self._from_palette("custom", self.action_import_rule), "key I"),
            PaletteEntry("Validate a file...", lambda: self._from_palette("custom", self.validate_file_flow), "rule --validate"),
            PaletteEntry("Save the rule settings", lambda: self._from_palette(None, self.action_save), "key Ctrl+S"),
            PaletteEntry("Diff of the pending rule changes", lambda: self._from_palette(None, self.action_diff), "key d"),
        ]
        if self.model is not None:
            for view in self.model.rules.values():
                entries.append(PaletteEntry(f"Explain: {view.code}", lambda code=view.code: self.jccs.open_explain(code), view.title))
                entries.append(PaletteEntry(f"Rule {view.code}: Detail", lambda rule_id=view.rule_id: self.show_rule(rule_id, "detail"), view.title))
                entries.append(PaletteEntry(f"Rule {view.code}: Arguments", lambda rule_id=view.rule_id: self.show_rule(rule_id, "editor"), view.title))
        return entries

    def _from_palette(self, sub_tab: str | None, action: Callable[[], Any]) -> None:
        """
            Show the tab (and a sub-tab), then run an action once the model is there.

            Parameters
            ----------
            sub_tab : str | None
                Sub-tab to show.
            action : Callable[[], Any]
                The action.

            Returns
            ----------
            None
                Nothing.
        """
        self.jccs.show_tab("rules", sub_tab, then=lambda: self.ensure_model(lambda model: action()))

    # ------------------------------------------------------------------ model

    def load_model(self, then: Callable[[RulesModel], Any] | None = None, *, watcher: bool = False) -> None:
        """
            Build the rules model in a `read` job (ui/06 section 3.1); the old model stays on screen meanwhile.

            Parameters
            ----------
            then : Callable[[RulesModel], Any] | None
                Called with the new model.
            watcher : bool
                Whether the watcher asked it (a changed configuration with pending changes shows a banner).

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.jccs.session.root
        if root is None:
            return
        if then is not None:
            self._after_load.append(then)
        self._watch_reload = self._watch_reload or watcher
        self._generation += 1
        generation: int = self._generation
        self._loading += 1
        self.refresh_status()
        run_settings: Any = None
        try:
            from sources.ui import run_settings as settings_module

            run_settings = settings_module.current(self.jccs.session)
        except Exception:
            run_settings = None
        spec: JobSpec = JobSpec(JobKind.READ, "Load rules", ("rule", "--list", "--json"),
                                self.jccs.backend.rules.model_body(root, self.jccs.session.config_file, self.jccs.session.report, run_settings,
                                                                  self.jccs.session.rulesets),
                                cwd=root, on_done=lambda job: self._model_done(job, generation, root))
        if self.jccs.submit(spec) is None:
            self._loading -= 1
            self.refresh_status()

    def _model_done(self, job: Job, generation: int, root: Path) -> None:
        """
            End of a model build: keep it unless a newer build started or the project changed.

            Parameters
            ----------
            job : Job
                The job.
            generation : int
                Build number.
            root : Path
                Project it was built for.

            Returns
            ----------
            None
                Nothing.
        """
        self._loading = max(0, self._loading - 1)
        if generation != self._generation or root != self.jccs.session.root:
            self.refresh_status()
            return
        model: Any = job.result
        watcher: bool = self._watch_reload
        self._watch_reload = False
        if not isinstance(model, RulesModel):
            self.refresh_status()
            if job.state is JobState.FAILED:
                self.jccs.show_error("Cannot load the rules", str(job.error or job.output.text("stderr")), "fix the problem, then press Ctrl+R.", log=True)
            return
        previous: RulesModel | None = self.model
        self.stale = False
        callbacks: list[Callable[[RulesModel], Any]] = self._after_load
        self._after_load = []
        if (not callbacks and previous is not None and len(self.changes) and previous.config_digest != model.config_digest
                and not self._expect_write):
            self._pending_disk = model
            self.query_one("#rules-disk-text", Static).update(f"{model.config_label} changed on disk.")
            self.query_one("#rules-disk-banner").display = True
            self._snapshot = self.jccs.backend.rules.stat(self.jccs.backend.rules.watched_files(model))
            self.refresh_status()
            return
        if watcher and previous is not None and previous.config_digest != model.config_digest and not self._expect_write:
            self.jccs.toast(f"{model.config_label} changed on disk; reloaded")
        self._expect_write = False
        self.set_model(model)
        for callback in callbacks:
            callback(model)

    def set_model(self, model: RulesModel) -> None:
        """
            Show a new model: changes are re-based on the file values; the selection stays when the rule exists.

            Parameters
            ----------
            model : RulesModel
                The model.

            Returns
            ----------
            None
                Nothing.
        """
        self.model = model
        self._snapshot = self.jccs.backend.rules.stat(self.jccs.backend.rules.watched_files(model))
        if self.selected is not None and self.selected not in model.rules:
            self.selected = None
            self.selected_check = None
        self.query_one("#rules-disk-banner").display = False
        self._pending_disk = None
        self.query_one(CustomView).model_changed()
        self.refresh_views()

    def ensure_model(self, then: Callable[[RulesModel], Any]) -> None:
        """
            Run an action once the model is built (now when it is fresh).

            Parameters
            ----------
            then : Callable[[RulesModel], Any]
                The action.

            Returns
            ----------
            None
                Nothing.
        """
        if self.model is not None and not self.stale and not self._loading:
            then(self.model)
            return
        if self._loading:
            self._after_load.append(then)
            return
        self.load_model(then)

    def watch_files(self) -> None:
        """
            Look at the configuration and custom rule files (size and mtime); a change rebuilds the model (UIR-21).

            Returns
            ----------
            None
                Nothing.
        """
        if self.model is None or self._loading or self.saving or self.jccs.active_tab != "rules":
            return
        backend: Any = self.jccs.backend.rules
        files: list[Path] = backend.watched_files(self.model)
        current: dict[str, tuple[int, int]] = backend.stat(files)
        listed: set[str] = {str(path) for path in backend.custom_directory_files(self.model.rules_directory)}
        known: set[str] = {str(item.path) for item in self.model.custom_files}
        if current != self._snapshot or listed != known:
            self._snapshot = current
            self.query_one(CustomView).files_changed(current)
            self.load_model(watcher=True)

    # ------------------------------------------------------------------ selection

    def select_rule(self, rule_id: str | None, check_id: str | None = None, *, refresh: bool = True) -> None:
        """
            Select the rule of the whole tab (UIR-01).

            Parameters
            ----------
            rule_id : str | None
                Rule ID.
            check_id : str | None
                Check selected.
            refresh : bool
                Whether the views are redrawn.

            Returns
            ----------
            None
                Nothing.
        """
        changed: bool = rule_id != self.selected or check_id != self.selected_check
        self.selected = rule_id
        self.selected_check = check_id
        if refresh and changed:
            for view in (self.query_one(DetailView), self.query_one(EditorView)):
                view.stale = True

    def show_rule(self, rule_id: str, sub_tab: str, check_id: str | None = None) -> None:
        """
            Show a rule in a sub-tab (from the palette, the viewer or another tab).

            Parameters
            ----------
            rule_id : str
                Rule ID.
            sub_tab : str
                `detail`, `editor`, `catalogue` or `custom`.
            check_id : str | None
                Check selected.

            Returns
            ----------
            None
                Nothing.
        """
        def show(model: RulesModel) -> None:
            if rule_id not in model.rules:
                self.jccs.toast(f"Unknown rule {rule_id}.", "warning")
                return
            self.select_rule(rule_id, check_id)
            if sub_tab == "catalogue":
                self.query_one(CatalogueView).reveal(rule_id)
            if sub_tab == "custom":
                self.query_one(CustomView).open_rule(rule_id)
            self.select_sub_tab(sub_tab)
        self.jccs.show_tab("rules", then=lambda: self.ensure_model(show))

    # ------------------------------------------------------------------ change set

    def file_value(self, rule_id: str, key: str) -> str | None:
        """
            Value of a key in the configuration file.

            Parameters
            ----------
            rule_id : str
                The rule.
            key : str
                The key.

            Returns
            ----------
            str | None
                The value, None when absent.
        """
        view: RuleView | None = self.model.rule(rule_id) if self.model is not None else None
        return view.configured.get(key) if view is not None else None

    def current_value(self, rule_id: str, key: str) -> str | None:
        """
            Value of a key with the pending changes applied.

            Parameters
            ----------
            rule_id : str
                The rule.
            key : str
                The key.

            Returns
            ----------
            str | None
                The value, None when absent.
        """
        pending, value = self.changes.value(rule_id, key)
        return value if pending else self.file_value(rule_id, key)

    def can_write(self, quiet: bool = False) -> bool:
        """
            Whether settings can be changed now (ui/06 section 3.3): a model, a writable valid configuration, no save
            running.

            Parameters
            ----------
            quiet : bool
                Whether the reason is not toasted.

            Returns
            ----------
            bool
                True when writes are possible.
        """
        reason: str | None = self.write_refusal()
        if reason is not None and not quiet:
            self.jccs.toast(reason, "warning")
        return reason is None

    def write_refusal(self) -> str | None:
        """
            Why settings cannot be changed now.

            Returns
            ----------
            str | None
                The reason, None when they can.
        """
        if self.model is None:
            return "Loading rules..."
        if self.install_running():
            return "Update in progress: write actions wait for it to end."
        if self.model.read_only_reason is not None:
            return f"{self.model.config_label} is read-only: {self.model.read_only_reason}"
        if self.saving:
            return f"Saving {self.model.config_label}..."
        return None

    def install_running(self) -> bool:
        """
            Whether an `install` job runs (ui/06 section 3.3).

            Returns
            ----------
            bool
                True during an update.
        """
        from sources.ui.jobs import LockGroup

        return any(job.group is LockGroup.INSTALL and not job.finished for job in self.jccs.jobs.jobs)

    def record(self, rule_id: str, key: str, after: str | None, origin: str) -> None:
        """
            Record a settings change of a rule (SET, or UNSET when `after` is None).

            Parameters
            ----------
            rule_id : str
                The rule.
            key : str
                The key.
            after : str | None
                New value, None to inherit.
            origin : str
                Control that made it.

            Returns
            ----------
            None
                Nothing.
        """
        if self.model is None or rule_id not in self.model.rules:
            return
        view: RuleView = self.model.rules[rule_id]
        before: str | None = view.configured.get(key)
        kind: ChangeKind = ChangeKind.UNSET if after is None else ChangeKind.SET
        self.changes.record(PendingChange(kind, rule_id, view.code, key, before, after, origin_widget=origin))
        self.changes_changed()

    def record_override(self, rule_id: str, glob: str, key: str, selector: str, add: bool, origin: str) -> None:
        """
            Record an override change (ui/06 section 6.3).

            Parameters
            ----------
            rule_id : str
                Rule it is about.
            glob : str
                Files.
            key : str
                `enable` or `disable`.
            selector : str
                Selector.
            add : bool
                Add (True) or remove.
            origin : str
                Control that made it.

            Returns
            ----------
            None
                Nothing.
        """
        if self.model is None:
            return
        code: str = self.model.rules[rule_id].code if rule_id in self.model.rules else rule_id
        self.changes.record(PendingChange(ChangeKind.OVERRIDE_ADD if add else ChangeKind.OVERRIDE_REMOVE, rule_id, code, key, None, None,
                                          glob, selector, origin))
        self.changes_changed()

    def revert_change(self, identity: tuple[str, ...]) -> None:
        """
            Revert one pending change (`Delete` in the pending pane).

            Parameters
            ----------
            identity : tuple[str, ...]
                Its identity.

            Returns
            ----------
            None
                Nothing.
        """
        self.changes.revert(identity)
        self.disk_notes.pop(identity, None)
        self.changes_changed()
        self.query_one(EditorView).stale = True
        self.query_one(EditorView).refresh_view()

    def changes_changed(self) -> None:
        """
            Redraw what shows the change set.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh_status()
        for view in (self.query_one(CatalogueView), self.query_one(EditorView)):
            view.changes_changed()
        self.jccs.refresh_shell()

    # ------------------------------------------------------------------ drawing

    def refresh_views(self) -> None:
        """
            Redraw the status line and the visible sub-tab (others redraw when shown).

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        for view in (self.query_one(DetailView), self.query_one(EditorView)):
            view.stale = True
        self.refresh_status()
        switcher: ContentSwitcher = self.query_one("#rules-switcher", ContentSwitcher)
        view: Any = switcher.query_one(f"#{switcher.current}")
        view.refresh_view()

    def refresh_status(self) -> None:
        """
            Status line (configuration file, loading, saving), unsaved count and banners (ui/06 sections 2.1, 3.3).

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        model: RulesModel | None = self.model
        status: str
        if model is None:
            status = "Loading rules..." if self._loading or self.jccs.session.root is not None else "Open a project first."
        else:
            status = f"writes {model.config_label}"
            if model.session_config:
                status += "  (jccs rule writes .JCCS/.jccs.ini; this session writes the -c file)"
            if self._loading:
                status += "  reloading..."
        if self.saving and model is not None:
            status = f"Saving {model.config_label}..." if not self.jccs.session.running else "Waiting for the running check"
        self.query_one("#rules-status-text", Static).update(status)
        custom: int = self.query_one(CustomView).modified_count()
        parts: list[str] = []
        if len(self.changes):
            parts.append(f"{len(self.changes)} unsaved")
        if custom:
            parts.append(f"{custom} unsaved file{'s' if custom > 1 else ''}")
        self.query_one("#rules-unsaved", Static).update("  ".join(parts))
        banner: Banner = self.query_one("#rules-banner", Banner)
        text: str | None = None
        severity: str = "warning"
        if model is not None:
            invalid: list[Any] = model.invalid_files()
            if model.config_error is not None:
                text, severity = f"Configuration invalid, built-in values shown and settings read-only: {model.config_error}", "error"
            elif self.install_running():
                text = "Update in progress: write actions are disabled."
            elif model.read_only_reason is not None:
                text = f"{model.config_label} is read-only: {model.read_only_reason}"
            elif invalid:
                first: Any = invalid[0]
                text = (f"{len(invalid)} custom rule file{' is' if len(invalid) == 1 else 's are'} invalid: "
                        f"{first.path.relative_to(model.root) if first.path.is_relative_to(model.root) else first.path}:{first.error}")
        banner.show_text(text, severity)

    # ------------------------------------------------------------------ conflict banner

    @on(Button.Pressed, "#rules-disk-reapply")
    def _disk_reapply(self, event: Button.Pressed) -> None:
        """
            `Reload and reapply`: take the file on disk and keep the change set on it (UIR-08).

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
        if self._pending_disk is not None:
            self.rebase(self._pending_disk)

    @on(Button.Pressed, "#rules-disk-discard")
    def _disk_discard(self, event: Button.Pressed) -> None:
        """
            `Discard mine`: drop the change set (after a confirmation) and take the file on disk.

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
        disk: RulesModel | None = self._pending_disk
        if disk is None:
            return

        def discard() -> None:
            self.changes.clear()
            self.disk_notes.clear()
            self.set_model(disk)
            self.changes_changed()
        count: int = len(self.changes)
        self.jccs.confirm(f"Discard {count} unsaved change{'s' if count != 1 else ''}?", "Your changes are lost; the file on disk is loaded.",
                          "Discard", discard, destructive=True)

    def rebase(self, model: RulesModel) -> None:
        """
            Keep the change set on a new file: each change takes the new file value as `before`; a change whose old
            `before` differs from the new file value is marked `changed on disk too` (UIR-08).

            Parameters
            ----------
            model : RulesModel
                The model of the file on disk.

            Returns
            ----------
            None
                Nothing.
        """
        old: list[PendingChange] = list(self.changes)
        self.changes.clear()
        self.disk_notes.clear()
        for change in old:
            if change.kind in (ChangeKind.SET, ChangeKind.UNSET):
                view: RuleView | None = model.rules.get(change.rule_id)
                if view is None:
                    continue
                disk: str | None = view.configured.get(change.key)
                if disk != change.before:
                    self.disk_notes[change.identity] = f"changed on disk too: {disk if disk is not None else '(absent)'}"
                self.changes.record(PendingChange(change.kind, change.rule_id, change.code, change.key, disk, change.after,
                                                  origin_widget=change.origin_widget))
            else:
                self.changes.record(change)
        self.set_model(model)
        self.changes_changed()
