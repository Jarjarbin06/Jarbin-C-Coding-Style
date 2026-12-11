from pathlib import Path
from typing import TYPE_CHECKING, Any

from sources.constants import COPY_LIMIT, NOT_SELECTED, PROJECT_PACKAGE, RELOAD_PROJECT, RELOAD_REPORT
from sources.ui.backend.rules import (
    ChangeKind,
    ChangePreview,
    FileOutcome,
    ImportCheck,
    PendingChange,
    RulesModel,
    RuleView,
    SaveOutcome,
    Validation,
)
from sources.ui.jobs import Job, JobKind, JobSpec
from sources.ui.modals.dialogs import ChoiceModal, InputModal
from sources.ui.modals.tools import FilePickerModal, Hunk
from sources.ui.tabs.rules.modals import ImportModal, NewRuleModal, SettingsDiffModal, ValidationModal

if TYPE_CHECKING:
    from sources.ui.app import JccsApp
    from sources.ui.tabs.rules.pane import Pane


# What every write job reloads: the configuration is validated again, then a check runs (ui/02 UIJ-05).
WRITE_RELOADS: frozenset[str] = frozenset({RELOAD_PROJECT, RELOAD_REPORT})

# Category toggles touching more rules than this ask first (ui/06 section 13).
CATEGORY_CONFIRM_ABOVE: int = 10


class RulesActions:
    """
        Write flows of the Rules tab (ui/06 sections 4.1, 7, 8, 13 and 14): toggles, save with diff and conflicts,
        custom rule create, duplicate, delete, reset, import, export, JSON copies. Mixed into the Pane.
    """

    jccs: "JccsApp"
    model: RulesModel | None

    # ------------------------------------------------------------------ helpers

    def _pane(self) -> "Pane":
        """
            The pane (this mixin is only used by it).

            Returns
            ----------
            Pane
                The pane.
        """
        return self  # type: ignore[return-value]

    def current_rule(self) -> RuleView | None:
        """
            Rule the actions apply to: the Catalogue cursor rule on the Catalogue, the Custom file on Custom, else the
            selected rule.

            Returns
            ----------
            RuleView | None
                The rule.
        """
        pane: Pane = self._pane()
        if pane.model is None:
            return None
        if pane.sub_tab == "catalogue":
            from sources.ui.tabs.rules.catalogue import CatalogueView

            ref: Any = pane.query_one(CatalogueView).cursor_ref()
            if ref is not None and ref.kind != "category":
                pane.select_rule(ref.rule_id, ref.check_id or None)
        if pane.sub_tab == "custom":
            from sources.ui.tabs.rules.custom import CustomView

            rule_id: str | None = pane.query_one(CustomView).current_rule_id()
            if rule_id is not None and rule_id in pane.model.rules:
                pane.select_rule(rule_id)
        if pane.sub_tab == "explain":
            from sources.ui.tabs.rules.browser import ExplainBrowser

            entry: Any = pane.query_one(ExplainBrowser).current_entry()
            if entry is not None and entry.rule_id:
                pane.select_rule(entry.rule_id)
        return pane.model.rule(pane.selected)

    def _need_rule(self) -> RuleView | None:
        """
            The current rule, or a toast saying none is selected.

            Returns
            ----------
            RuleView | None
                The rule.
        """
        view: RuleView | None = self.current_rule()
        if view is None:
            self.jccs.toast("Select a rule in the Catalogue.", "warning")
        return view

    def _submit_write(self, title: str, argv: tuple[str, ...], body: Any, on_done: Any, kind: JobKind = JobKind.CONFIG_WRITE) -> Job | None:
        """
            Submit a write job of the tab (`config-write`, group `write`, reloads project and report).

            Parameters
            ----------
            title : str
                Job title.
            argv : tuple[str, ...]
                Equivalent command line.
            body : Any
                The body.
            on_done : Any
                Called in the UI thread with the job.
            kind : JobKind
                Job kind.

            Returns
            ----------
            Job | None
                The job.
        """
        pane: Pane = self._pane()
        reloads: frozenset[str] = WRITE_RELOADS if kind is JobKind.CONFIG_WRITE else frozenset()
        return self.jccs.submit(JobSpec(kind, title, argv, body, cwd=self.jccs.session.root, on_done=on_done, reloads=reloads))

    def _failed(self, job: Job, title: str) -> bool:
        """
            Show the error of a failed job.

            Parameters
            ----------
            job : Job
                The job.
            title : str
                What failed.

            Returns
            ----------
            bool
                True when the job failed (the error is shown).
        """
        if job.error is None and job.result is not None:
            return False
        from sources.errors.base import JccsError, error_message

        error: Any = job.error
        if isinstance(error, JccsError):
            self.jccs.show_error(title, error_message(error), error.hint, log=True)
        else:
            self.jccs.show_error(title, str(error) if error is not None else (job.output.text("stderr") or "The job failed."), None, log=True)
        return True

    # ------------------------------------------------------------------ toggles (ui/06 section 4.1)

    def rule_is_on(self, view: RuleView) -> bool:
        """
            Whether a rule is on once the pending changes are applied.

            Parameters
            ----------
            view : RuleView
                The rule.

            Returns
            ----------
            bool
                True when on.
        """
        pending, value = self._pane().changes.value(view.rule_id, "enabled")
        if not pending:
            return view.active
        if value is not None:
            return value == "true"
        origin: str = view.enabled_origin
        if "[rules] disable" in origin and not origin.startswith("project"):
            return False
        if origin.startswith("project") and "overrides [rules] disable" in origin:
            return False
        if "[rules] enable" in origin:
            return True
        return view.selected and view.status != "preview"

    def check_is_on(self, view: RuleView, check_id: str) -> bool:
        """
            Whether a check is on once the pending changes are applied (its rule aside).

            Parameters
            ----------
            view : RuleView
                The rule.
            check_id : str
                The check.

            Returns
            ----------
            bool
                True when on.
        """
        check: Any = view.check(check_id)
        pending, value = self._pane().changes.value(view.rule_id, f"check.{check_id}.enabled")
        if pending:
            if value is not None:
                return value == "true"
            return not (check is not None and check.enabled_origin.startswith("[rules]"))
        return bool(check.enabled) if check is not None else True

    def rule_state(self, view: RuleView) -> str:
        """
            State of a rule with the pending changes (`on`, `partly`, `off`, or `not selected` for an off rule of a
            set the run does not use).

            Parameters
            ----------
            view : RuleView
                The rule.

            Returns
            ----------
            str
                The state.
        """
        if not self.rule_is_on(view):
            return "off" if view.selected else NOT_SELECTED
        return "on" if all(self.check_is_on(view, check.id) for check in view.checks) else "partly"

    def set_rule_on(self, view: RuleView, on: bool, origin: str) -> None:
        """
            Turn a rule on or off (pending); back to the file state drops the change.

            Parameters
            ----------
            view : RuleView
                The rule.
            on : bool
                New state.
            origin : str
                Control.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        file_value: str | None = view.configured.get("enabled")
        if on == view.active and (file_value is None or (file_value == "true") == on):
            pane.record(view.rule_id, "enabled", file_value, origin)
        else:
            pane.record(view.rule_id, "enabled", "true" if on else "false", origin)

    def set_check_on(self, view: RuleView, check_id: str, on: bool, origin: str) -> None:
        """
            Turn a check on or off (pending); back to the file state drops the change.

            Parameters
            ----------
            view : RuleView
                The rule.
            check_id : str
                The check.
            on : bool
                New state.
            origin : str
                Control.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        key: str = f"check.{check_id}.enabled"
        check: Any = view.check(check_id)
        file_value: str | None = view.configured.get(key)
        if check is not None and on == check.enabled and (file_value is None or (file_value == "true") == on):
            pane.record(view.rule_id, key, file_value, origin)
        else:
            pane.record(view.rule_id, key, "true" if on else "false", origin)

    def toggle_node(self, ref: Any, shown: list[str]) -> None:
        """
            `Space` on a node of the Catalogue (ui/06 section 4.1 table).

            Parameters
            ----------
            ref : Any
                NodeRef of the node.
            shown : list[str]
                Rule IDs the filters show (category toggles act on them only, UIR-04).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        if not pane.can_write() or pane.model is None:
            return
        model: RulesModel = pane.model
        if ref.kind == "check":
            view: RuleView = model.rules[ref.rule_id]
            self.set_check_on(view, ref.check_id, not self.check_is_on(view, ref.check_id), "catalogue")
            return
        if ref.kind == "rule":
            view = model.rules[ref.rule_id]
            state: str = self.rule_state(view)
            if state == "on":
                self.set_rule_on(view, False, "catalogue")
            elif state in ("off", NOT_SELECTED):
                self.set_rule_on(view, True, "catalogue")
            else:
                for check in view.checks:
                    if not self.check_is_on(view, check.id):
                        self.set_check_on(view, check.id, True, "catalogue")
            return
        views: list[RuleView] = [model.rules[rule_id] for rule_id in shown if ref.category in model.rules[rule_id].group_keys]
        if not views:
            return
        every_on: bool = all(self.rule_state(view) == "on" for view in views)
        targets: list[RuleView] = [view for view in views if self.rule_is_on(view)] if every_on else [view for view in views if not self.rule_is_on(view)]

        def apply() -> None:
            for target in targets:
                self.set_rule_on(target, not every_on, "catalogue")
        if len(targets) > CATEGORY_CONFIRM_ABOVE:
            verb: str = "Disable" if every_on else "Enable"
            self.jccs.confirm(f"{verb} {len(targets)} rules of {ref.category}?", "One [rule:<id>] enabled line per rule is recorded as a pending change.",
                              f"{verb} {len(targets)} rules", apply)
        else:
            apply()

    def shift_severity(self, ref: Any, step: int) -> None:
        """
            `<` and `>`: severity of a rule or check one level down or up (pending).

            Parameters
            ----------
            ref : Any
                NodeRef.
            step : int
                +1 (down) or -1 (up).

            Returns
            ----------
            None
                Nothing.
        """
        from sources.constants import SEVERITY_NAMES

        pane: Pane = self._pane()
        if ref is None or ref.kind == "category" or not pane.can_write() or pane.model is None:
            return
        view: RuleView = pane.model.rules[ref.rule_id]
        if ref.kind == "check":
            key: str = f"check.{ref.check_id}.severity"
            check: Any = view.check(ref.check_id)
            current: str = pane.current_value(view.rule_id, key) or pane.current_value(view.rule_id, "severity") or check.file_severity
        else:
            key = "severity"
            current = pane.current_value(view.rule_id, key) or view.file_severity
        index: int = max(0, min(len(SEVERITY_NAMES) - 1, SEVERITY_NAMES.index(current) + step))
        target: str = SEVERITY_NAMES[index]
        file_value: str | None = view.configured.get(key)
        inherited: str = view.file_severity if key == "severity" else (pane.current_value(view.rule_id, "severity") or view.check(ref.check_id).file_severity)  # type: ignore[union-attr]
        if file_value is None and target == inherited:
            pane.record(view.rule_id, key, None, "catalogue")
        else:
            pane.record(view.rule_id, key, target, "catalogue")

    def example_mode_title(self) -> str:
        """
            Title of the example mode of the tab (`first pair`, `all`, `hidden`).

            Returns
            ----------
            str
                The title.
        """
        from sources.constants import EXAMPLE_MODE_TITLES

        return EXAMPLE_MODE_TITLES.get(self._pane().example_mode, "first pair")

    def show_findings(self) -> None:
        """
            Findings filtered on the current rule: the filter is left in `session.extra["findings_filter"]` (`rule`
            and `code`) for the Findings tab (ui/04), which is shown.

            Returns
            ----------
            None
                Nothing.
        """
        view: RuleView | None = self._need_rule()
        if view is None:
            return
        if view.hits is None:
            self.jccs.toast("No check has run in this session.", "warning")
            return
        self.jccs.session.extra["findings_filter"] = {"rule": view.rule_id, "code": view.code}
        self.jccs.show_tab("findings")

    # ------------------------------------------------------------------ save (ui/06 section 7)

    def action_save(self) -> None:
        """
            `Ctrl+S`: save the rule file of the Custom editor, else the pending settings changes.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        if pane.sub_tab == "custom":
            from sources.ui.tabs.rules.custom import CustomView

            if pane.query_one(CustomView).save_buffer():
                return
        self.save_flow(preview=False)

    def action_diff(self) -> None:
        """
            `d`: diff of the pending changes, `Apply` disabled.

            Returns
            ----------
            None
                Nothing.
        """
        self.save_flow(preview=True)

    def action_revert(self) -> None:
        """
            `u`: revert every pending change, after a confirmation naming the count.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        count: int = len(pane.changes)
        if not count:
            self.jccs.toast("No unsaved change.")
            return

        def revert() -> None:
            pane.changes.clear()
            pane.disk_notes.clear()
            pane.invalid_fields.clear()
            pane.changes_changed()
            pane.refresh_views()
        self.jccs.confirm(f"Discard {count} unsaved change{'s' if count != 1 else ''}?", "The pending changes of the Rules tab are dropped.",
                          "Discard", revert, destructive=True)

    def save_flow(self, preview: bool, title_note: str = "") -> None:
        """
            Apply the change set in memory, show the diff with the change list, then write on `Apply` (ui/06 7.3).

            Parameters
            ----------
            preview : bool
                Whether `Apply` is disabled (`d`).
            title_note : str
                Extra line of the title (conflict replay).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        model: RulesModel | None = pane.model
        if model is None:
            self.jccs.toast("Loading rules...", "warning")
            return
        if not len(pane.changes):
            self.jccs.toast("No unsaved change.")
            return
        if not preview:
            if pane.invalid_fields:
                name, reason = next(iter(pane.invalid_fields.items()))
                self.jccs.toast(f"Fix the invalid fields first: {name}: {reason}", "warning")
                return
            if not pane.can_write():
                return
        changes: list[PendingChange] = list(pane.changes)
        result: ChangePreview = self.jccs.backend.rules.apply_changes(model, changes)
        if result.errors and not preview:
            change, message = result.errors[0]
            self.jccs.show_error("Cannot save the settings", f"{change.describe()}: {message}", "revert that change (Delete in the pending pane) or fix it.")
            return
        lines: list[str] = [f"{len(changes)} change{'s' if len(changes) != 1 else ''} to {model.config_label}:"]
        for change in changes:
            note: str = pane.disk_notes.get(change.identity, "")
            lines.append(f"  {change.describe()}" + (f"   ({note})" if note else ""))
        lines.append("Equivalent commands:")
        for change in changes:
            section: str = model.rules[change.rule_id].section if change.rule_id in model.rules else ""
            lines.append(f"  {change.command_text(section)}")
        if model.session_config:
            lines.append(f"  jccs rule writes .JCCS/.jccs.ini; this session writes {model.config_label}")
        if not model.config_exists and not model.session_config:
            lines.append("  .JCCS/ does not exist yet: the first save creates it, like jccs rule.")
        if title_note:
            lines.append(title_note)
        hunks: list[Hunk] = [Hunk("\n".join(lines), tuple(result.diff) or ("(no textual change)",))]
        title: str = f"{'Diff' if preview else 'Save'} {model.config_label}"

        def answer(accepted: Any) -> None:
            if accepted is not None and not preview:
                self._write_settings(model, changes)
        self.jccs.push_screen(SettingsDiffModal(title, hunks, preview_only=preview), answer)

    def _write_settings(self, model: RulesModel, changes: list[PendingChange]) -> None:
        """
            Start the `config-write` job of a confirmed save.

            Parameters
            ----------
            model : RulesModel
                Model the changes were made on.
            changes : list[PendingChange]
                The changes.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        argv: tuple[str, ...] = self.jccs.backend.rules.save_argv(changes)
        pane.saving = True
        pane._expect_write = True
        pane.refresh_status()
        job: Job | None = self._submit_write(f"Save {model.config_label} ({len(changes)} change{'s' if len(changes) != 1 else ''})", argv,
                                             self.jccs.backend.rules.save_body(model, changes), lambda job: self._settings_saved(job, model, changes))
        if job is None:
            pane.saving = False
            pane._expect_write = False
            pane.refresh_status()

    def _settings_saved(self, job: Job, model: RulesModel, changes: list[PendingChange]) -> None:
        """
            End of a settings save: success clears the change set; a conflict asks Reapply, Discard or Cancel; an
            error keeps the changes and marks the one it names (ui/06 sections 7.3 and 7.5).

            Parameters
            ----------
            job : Job
                The job.
            model : RulesModel
                Model the changes were made on.
            changes : list[PendingChange]
                The changes.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        pane.saving = False
        outcome: Any = job.result
        if isinstance(outcome, SaveOutcome) and outcome.conflict:
            pane._expect_write = False
            pane.refresh_status()
            self._conflict(model)
            return
        if not isinstance(outcome, SaveOutcome) or not outcome.written:
            pane._expect_write = False
            pane.refresh_status()
            from sources.errors.base import JccsError, error_message

            error: Any = job.error
            message: str = error_message(error) if isinstance(error, JccsError) else str(error or "The write failed.")
            hint: str | None = error.hint if isinstance(error, JccsError) else None
            for change in changes:
                if change.key and change.key in message:
                    pane.disk_notes[change.identity] = "error: " + message.split("\n")[0]
            self.jccs.show_error(f"Cannot save {model.config_label}", message + "\nThe file is unchanged; your changes are kept.", hint, log=True)
            pane.changes_changed()
            return
        for change in changes:
            pane.changes.revert(change.identity)
            pane.disk_notes.pop(change.identity, None)
        created: str = f" (created {outcome.created_directory.name}/)" if outcome.created_directory is not None else ""
        self.jccs.toast(f"Saved {model.config_label}: {len(changes)} change{'s' if len(changes) != 1 else ''}{created}")
        pane.changes_changed()

    def _conflict(self, model: RulesModel) -> None:
        """
            The configuration changed on disk since it was read: Reapply, Discard or Cancel (ui/06 section 7.5).

            Parameters
            ----------
            model : RulesModel
                Model the changes were made on.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        count: int = len(pane.changes)
        choices: list[tuple[str, str]] = [
            ("reapply", f"Reapply  replay your {count} change{'s' if count != 1 else ''} on the new file, then review the diff"),
            ("discard", "Discard  drop your changes and load the new file"),
            ("cancel", "Cancel   keep your changes pending, write nothing"),
        ]

        def answer(choice: Any) -> None:
            if choice == "reapply":
                pane.load_model(lambda new: (pane.rebase(new), self.save_flow(False, "Replayed on the file changed on disk.")))
            elif choice == "discard":
                def discard() -> None:
                    pane.changes.clear()
                    pane.disk_notes.clear()
                    pane.changes_changed()
                    pane.load_model()
                self.jccs.confirm(f"Discard {count} unsaved change{'s' if count != 1 else ''}?", "The file on disk is loaded.", "Discard", discard,
                                  destructive=True)
        self.jccs.push_screen(ChoiceModal(f"{model.config_label} changed on disk since it was loaded.", choices, "cancel"), answer)

    # ------------------------------------------------------------------ explain viewer actions (ui/06 section 10.5)

    def disable_from_viewer(self, rule_id: str, check_id: str | None, glob: str | None) -> None:
        """
            `Disable in this project`, `Disable for this file`, `Disable for a glob` of the Explain viewer: a pending
            change, then the save flow with its diff (never a write without it).

            Parameters
            ----------
            rule_id : str
                The rule.
            check_id : str | None
                The check of a check selector.
            glob : str | None
                Files (None: the whole project).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()

        def run(model: RulesModel) -> None:
            view: RuleView | None = model.rules.get(rule_id)
            if view is None or not pane.can_write():
                return
            if glob is None:
                if check_id:
                    self.set_check_on(view, check_id, False, "explain")
                else:
                    self.set_rule_on(view, False, "explain")
            else:
                pane.record_override(rule_id, glob, "disable", f"{view.code}:{check_id}" if check_id else view.code, True, "explain")
            self.save_flow(preview=False)
        pane.ensure_model(run)

    # ------------------------------------------------------------------ JSON (ui/06 section 8.9)

    def action_copy_json(self) -> None:
        """
            `c`: JSON of the rule (`rule --show --json`), or of the rules shown (`rule --list --json`) on a category
            node or with the filter bar focused.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        model: RulesModel | None = pane.model
        if model is None:
            return
        if pane.sub_tab == "catalogue":
            from sources.ui.tabs.rules.catalogue import CatalogueView

            catalogue: CatalogueView = pane.query_one(CatalogueView)
            ref: Any = catalogue.cursor_ref()
            if ref is None or ref.kind == "category" or catalogue.filters_focused():
                shown: list[str] = catalogue.shown_rules()
                if ref is not None and ref.kind == "category" and not catalogue.filters_focused():
                    shown = [rule_id for rule_id in shown if ref.category in model.rules[rule_id].group_keys]
                self.copy_payload(self.jccs.backend.rules.rules_list_json(model, shown), "rule --list --json", "rules.json")
                return
        view: RuleView | None = self.current_rule()
        if view is None:
            self.copy_payload(model.list_json, "rule --list --json", "rules.json")
            return
        self.copy_payload(model.rule_json[view.rule_id], f"rule --show {view.category} {view.name} --json", f"{view.name}.json")

    def copy_payload(self, text: str, what: str, file_name: str) -> None:
        """
            Copy a payload with OSC 52, or save it to a file when it is larger than 64 KiB (ui/06 section 8.9).

            Parameters
            ----------
            text : str
                The payload.
            what : str
                What it is (toast).
            file_name : str
                Default file name of the save.

            Returns
            ----------
            None
                Nothing.
        """
        if len(text.encode("utf-8")) <= COPY_LIMIT:
            self.jccs.copy(text, what)
            return
        root: Path = self.jccs.session.root or Path(self.jccs.services.cwd)

        def chosen(path: Any) -> None:
            if path is None:
                return
            self.jccs.submit(JobSpec(JobKind.EXPORT, f"Save {what}", ("rule", "--list", "--json"),
                                     self.jccs.backend.rules.write_text_body(Path(path), text), cwd=root,
                                     on_done=lambda job: self._failed(job, "Cannot save the JSON") or self.jccs.toast(f"Saved {path}")))
        self.jccs.toast(f"{what} is larger than 64 KiB: save it to a file instead of copying it.", "information")
        self.jccs.push_screen(FilePickerModal(f"Save {what}", root, value=file_name, confirm="Save"), chosen)

    # ------------------------------------------------------------------ custom rules (ui/06 section 8)

    def _custom_refusal(self) -> str | None:
        """
            Why custom rule files cannot be written now.

            Returns
            ----------
            str | None
                The reason, None when they can.
        """
        pane: Pane = self._pane()
        if pane.model is None:
            return "Loading rules..."
        if pane.install_running():
            return "Update in progress: write actions wait for it to end."
        if pane.model.rules_directory_reason is not None:
            return f"The custom rules directory is read-only: {pane.model.rules_directory_reason}"
        return None

    def _custom_ok(self) -> bool:
        """
            Whether custom rule files can be written; toasts the reason otherwise.

            Returns
            ----------
            bool
                True when they can.
        """
        reason: str | None = self._custom_refusal()
        if reason is not None:
            self.jccs.toast(reason, "warning")
        return reason is None

    def _open_after_write(self, path: Path | None, rule_id: str | None) -> None:
        """
            Open a written custom rule file in the Custom editor once the model is rebuilt.

            Parameters
            ----------
            path : Path | None
                The file.
            rule_id : str | None
                Its rule.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        if path is None:
            return

        def open_file(model: RulesModel) -> None:
            from sources.ui.tabs.rules.custom import CustomView

            if rule_id is not None and rule_id in model.rules:
                pane.select_rule(rule_id)
            pane.select_sub_tab("custom")
            pane.query_one(CustomView).open_path(path, cursor_key="title")
        pane.stale = True
        pane.load_model(open_file)

    def action_new_rule(self) -> None:
        """
            `n`: New custom rule from the template (ui/06 section 8.2).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        if not self._custom_ok() or pane.model is None:
            return
        model: RulesModel = pane.model

        def created(answer: Any) -> None:
            if not answer:
                return
            category, name, language = answer
            command: tuple[str, ...] = ("rule", "--create", category, name) + (("--language", language) if language else ())
            self._submit_write(f"Create {category}/{name}", command, self.jccs.backend.rules.create_body(model, category, name, language),
                               lambda job: self._created(job, f"{PROJECT_PACKAGE}:{category}/{name}"))
        self.jccs.push_screen(NewRuleModal(model, self.jccs.backend.rules), created)

    def _created(self, job: Job, rule_id: str) -> None:
        """
            End of a create: open the file and offer `Enable now` (preview rules stay off, plan 03 RULE-09).

            Parameters
            ----------
            job : Job
                The job.
            rule_id : str
                New rule.

            Returns
            ----------
            None
                Nothing.
        """
        if self._failed(job, f"Cannot create {rule_id}"):
            return
        outcome: FileOutcome = job.result  # type: ignore[assignment]
        pane: Pane = self._pane()

        def enable_now() -> None:
            def enable(model: RulesModel) -> None:
                view: RuleView | None = model.rules.get(rule_id)
                if view is not None and pane.can_write():
                    self.set_rule_on(view, True, "custom")
                    self.save_flow(preview=False)
            pane.ensure_model(enable)
        self.jccs.toast(f"{outcome.message}. The rule stays off until enabled (preview rule).", "information", enable_now)
        self._open_after_write(outcome.path, rule_id)

    def action_duplicate_rule(self) -> None:
        """
            `D`: duplicate the current rule as a custom rule (ui/06 section 8.3).

            Returns
            ----------
            None
                Nothing.
        """
        view: RuleView | None = self._need_rule()
        if view is not None:
            self.duplicate_flow(view.rule_id)

    def duplicate_flow(self, rule_id: str) -> None:
        """
            Confirm, then `rule --duplicate <id>`: the copy is `project:<category>/<name>` with the code
            `PRJ-<code>` and the original code as alias; there is no name to choose (SET-14).

            Parameters
            ----------
            rule_id : str
                Rule copied.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()

        def run(model: RulesModel) -> None:
            if not self._custom_ok() or rule_id not in model.rules:
                return
            target_id, code, refusal = self.jccs.backend.rules.duplicate_target(model, rule_id)
            if refusal is not None:
                self.jccs.toast(refusal, "warning")
                return
            view: RuleView = model.rules[rule_id]

            def duplicate() -> None:
                self._submit_write(f"Duplicate {rule_id}", ("rule", "--duplicate", rule_id),
                                   self.jccs.backend.rules.duplicate_body(model, rule_id),
                                   lambda job: self._file_done(job, f"Cannot duplicate {rule_id}", target_id))
            alias: str = f"; {view.code} stays its alias" if view.code != view.rule_id else ""
            self.jccs.confirm(f"Duplicate {view.code} as {target_id}?",
                              f"The copy is the custom rule {target_id}, code {code}{alias}. It runs with every ruleset.",
                              "Duplicate", duplicate)
        pane.ensure_model(run)

    def _file_done(self, job: Job, title: str, open_rule: str | None) -> None:
        """
            End of a custom file job: toast, then open the file written.

            Parameters
            ----------
            job : Job
                The job.
            title : str
                Error title.
            open_rule : str | None
                Rule to open in the Custom editor.

            Returns
            ----------
            None
                Nothing.
        """
        if self._failed(job, title):
            return
        outcome: FileOutcome = job.result  # type: ignore[assignment]
        self.jccs.toast(outcome.message)
        if open_rule is not None:
            self._open_after_write(outcome.path, open_rule)

    def action_delete_rule(self) -> None:
        """
            `Delete`: delete a custom rule after a confirmation naming the file, the section and the kept fixtures
            (`Enter` cancels, ui/06 section 8.7).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        view: RuleView | None = self._need_rule()
        if view is None or pane.model is None:
            return
        if view.builtin:
            self.jccs.toast("Built-in rules cannot be deleted; Space turns them off.", "warning")
            return
        if not self._custom_ok():
            return
        model: RulesModel = pane.model
        from sources.ui.backend.rules import project_path

        source: str = project_path(model, Path(view.source))
        body: list[str] = [f"Removes {source}"]
        if view.rule_id in model.config.rules:
            body[0] += f" and [rule:{view.rule_id}] from {model.config_label}."
        else:
            body[0] += "."
        kept: tuple[str, ...] = self.jccs.backend.rules.fixtures_of(model, view.rule_id)
        if kept:
            body.append("Kept: " + ", ".join(kept))

        def delete() -> None:
            self._submit_write(f"Delete {view.rule_id}", ("rule", "--delete", view.rule_id), self.jccs.backend.rules.delete_body(model, view.rule_id),
                               lambda job: self._deleted(job, view.rule_id))
        self.jccs.confirm(f"Delete {view.rule_id}?", "\n".join(body), "Delete", delete, destructive=True)

    def _deleted(self, job: Job, rule_id: str) -> None:
        """
            End of a delete: drop the pending changes of the rule.

            Parameters
            ----------
            job : Job
                The job.
            rule_id : str
                The rule.

            Returns
            ----------
            None
                Nothing.
        """
        if self._failed(job, f"Cannot delete {rule_id}"):
            return
        pane: Pane = self._pane()
        outcome: FileOutcome = job.result  # type: ignore[assignment]
        pane.changes.drop_rule(rule_id)
        from sources.ui.tabs.rules.custom import CustomView

        pane.query_one(CustomView).forget(outcome.path)
        pane.changes_changed()
        self.jccs.toast(outcome.message + (f"; kept {', '.join(outcome.kept)}" if outcome.kept else ""))

    def action_reset_rule(self) -> None:
        """
            `U`: reset the rule (`rule --reset`): a custom rule shows the diff of its file against the template first
            (UIR-13); every rule shows the configuration diff (ui/06 section 8.7).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        view: RuleView | None = self._need_rule()
        if view is None or pane.model is None:
            return
        model: RulesModel = pane.model
        if not view.builtin and not self._custom_ok():
            return
        file_diff, config_diff = self.jccs.backend.rules.reset_preview(model, view.rule_id)
        if config_diff and model.read_only_reason is not None:
            self.jccs.toast(f"{model.config_label} is read-only: {model.read_only_reason}", "warning")
            return
        if not file_diff and not config_diff:
            self.jccs.toast(f"{view.code} has no setting to remove and nothing to re-render.")
            return
        hunks: list[Hunk] = []
        if file_diff:
            hunks.append(Hunk("Reset replaces the whole file with the template", tuple(file_diff)))
        if config_diff:
            hunks.append(Hunk(f"Remove every setting of {view.code} from {model.config_label}", tuple(config_diff)))
        def answer(accepted: Any) -> None:
            if accepted is None:
                return
            self._submit_write(f"Reset {view.rule_id}", ("rule", "--reset", view.rule_id), self.jccs.backend.rules.reset_body(model, view.rule_id),
                               lambda job: self._reset_done(job, view.rule_id))
        title: str = (f"Reset {view.rule_id}?" if file_diff else f"Remove every setting of {view.code} from {model.config_label}?")
        self.jccs.push_screen(SettingsDiffModal(title, hunks, confirm="Reset", default_cancel=True), answer)

    def _reset_done(self, job: Job, rule_id: str) -> None:
        """
            End of a reset: drop the pending changes of the rule, reload the buffer.

            Parameters
            ----------
            job : Job
                The job.
            rule_id : str
                The rule.

            Returns
            ----------
            None
                Nothing.
        """
        if self._failed(job, f"Cannot reset {rule_id}"):
            return
        pane: Pane = self._pane()
        outcome: FileOutcome = job.result  # type: ignore[assignment]
        pane.changes.drop_rule(rule_id)
        from sources.ui.tabs.rules.custom import CustomView

        pane.query_one(CustomView).forget(outcome.path)
        pane.changes_changed()
        self.jccs.toast(outcome.message)

    def action_export_rule(self) -> None:
        """
            `O`: export the rule with its effective values (`rule --export`); an existing destination is refused and
            the picker opens again (UIR-12).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        view: RuleView | None = self._need_rule()
        if view is None or pane.model is None:
            return
        model: RulesModel = pane.model
        self._export_pick(model, view, f"{view.name}.ini")

    def _export_pick(self, model: RulesModel, view: RuleView, value: str) -> None:
        """
            Pick the destination of an export.

            Parameters
            ----------
            model : RulesModel
                The model.
            view : RuleView
                The rule.
            value : str
                Initial path.

            Returns
            ----------
            None
                Nothing.
        """
        def chosen(path: Any) -> None:
            if path is None:
                return
            target: Path = Path(path)
            if target.exists():
                self.jccs.toast(f"'{target}' already exists. Delete it first, or choose another name.", "error")
                self._export_pick(model, view, str(target))
                return
            self.jccs.submit(JobSpec(JobKind.EXPORT, f"Export {view.rule_id}", ("rule", "--export", view.rule_id, str(target)),
                                     self.jccs.backend.rules.export_body(model, view.rule_id, target), cwd=model.root,
                                     on_done=lambda job: self._file_done(job, f"Cannot export {view.rule_id}", None)))
        self.jccs.push_screen(FilePickerModal(f"Export {view.code} to", model.root, value=value, confirm="Export"), chosen)

    def action_import_rule(self) -> None:
        """
            `I`: import a rule file (ui/06 section 8.8): pick, check in a `read` job, show the result, then write.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Pane = self._pane()
        if not self._custom_ok() or pane.model is None:
            return
        model: RulesModel = pane.model

        def chosen(path: Any) -> None:
            if path is None:
                return
            source: Path = Path(path)
            self.jccs.submit(JobSpec(JobKind.READ, f"Check {source.name}", ("rule", "--validate", str(source)),
                                     self.jccs.backend.rules.import_check_body(model, source), cwd=model.root,
                                     on_done=lambda job: self._import_checked(job, model)))
        self.jccs.push_screen(FilePickerModal("Import a rule file (*.ini)", model.root, must_exist=True, confirm="Check"), chosen)

    def _import_checked(self, job: Job, model: RulesModel) -> None:
        """
            Show what an import would do, then run the chosen outcome (ui/06 section 8.8 table).

            Parameters
            ----------
            job : Job
                The check job.
            model : RulesModel
                The model.

            Returns
            ----------
            None
                Nothing.
        """
        if self._failed(job, "Cannot check the file"):
            return
        check: ImportCheck = job.result  # type: ignore[assignment]
        pane: Pane = self._pane()

        def answer(choice: Any) -> None:
            if choice is None:
                return
            if choice == "edit":
                from sources.ui.tabs.rules.custom import CustomView

                pane.select_sub_tab("custom")
                target: Path = check.target or (model.rules_directory / check.source.name)
                pane.query_one(CustomView).open_buffer(target, check.text, new=not target.exists())
                return
            if choice == "import":
                failing: int = check.validation.examples_total - check.validation.examples_passed if check.validation is not None else 0
                run = lambda: self._submit_write(f"Import {check.source.name}", ("rule", "--import", str(check.source)),  # noqa: E731
                                                 self.jccs.backend.rules.import_body(model, check, "import"),
                                                 lambda job: self._file_done(job, "Cannot import the rule", check.rule_id))
                if failing:
                    self.jccs.confirm(f"Import with {failing} failing example{'s' if failing != 1 else ''}?", "jccs test will report it.", "Import", run)
                else:
                    run()
                return
            if choice == "as":
                category, _, old_name = check.rule_id.partition(":")[2].partition("/")

                def named(new_name: Any) -> None:
                    if new_name:
                        self._submit_write(f"Import {check.source.name} as {PROJECT_PACKAGE}:{category}/{new_name}", ("#", "(no jccs rule command: import as)"),
                                           self.jccs.backend.rules.import_body(model, check, "as", new_name),
                                           lambda job: self._file_done(job, "Cannot import the rule", f"{PROJECT_PACKAGE}:{category}/{new_name}"))
                self.jccs.push_screen(InputModal("Import as", f"New name (category {category})", old_name + "_imported",
                                                 validate=lambda value: self.jccs.backend.rules.check_new_name(model, category, value),
                                                 confirm="Import"), named)
                return
            if choice == "replace":
                from sources.ui.backend.rules import unified_diff

                existing: Any = next((item for item in model.custom_files if item.rule_id == check.rule_id), None)
                old: str = existing.text if existing is not None else ""
                diff: list[str] = unified_diff(old, check.text, str(check.target))

                def replace(accepted: Any) -> None:
                    if accepted is not None:
                        self._submit_write(f"Replace {check.rule_id}", ("#", "(no jccs rule command: replace)"),
                                           self.jccs.backend.rules.import_body(model, check, "replace"),
                                           lambda job: self._file_done(job, "Cannot replace the rule", check.rule_id))
                self.jccs.push_screen(SettingsDiffModal(f"Replace {check.rule_id}? (its settings are kept)", [Hunk(str(check.target), tuple(diff))],
                                                        confirm="Replace", default_cancel=True), replace)
        self.jccs.push_screen(ImportModal(check), answer)

    def validate_file_flow(self) -> None:
        """
            `Validate a file...`: `rule --validate <path>` on any file, result in a modal (`c` copies the JSON).

            Returns
            ----------
            None
                Nothing.
        """
        root: Path = self.jccs.session.root or Path(self.jccs.services.cwd)

        def chosen(path: Any) -> None:
            if path is None:
                return
            source: Path = Path(path)
            self.jccs.submit(JobSpec(JobKind.READ, f"Validate {source.name}", ("rule", "--validate", str(source)),
                                     self.jccs.backend.rules.validate_file_body(source), cwd=root, on_done=self._file_validated))
        self.jccs.push_screen(FilePickerModal("Validate a rule file", root, must_exist=True, confirm="Validate"), chosen)

    def _file_validated(self, job: Job) -> None:
        """
            Show the result of `Validate a file...`.

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        if not isinstance(job.result, Validation):
            self._failed(job, "Cannot validate the file")
            return
        self.jccs.push_screen(ValidationModal(job.result))
