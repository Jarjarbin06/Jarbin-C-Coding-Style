from typing import Any, ClassVar

from rich.text import Text
from textual import on
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import DataTable, Input, Select, Static

from sources.constants import CUSTOM_GROUP, INTERNAL_GROUP, RULES_LOADING, SEVERITY_NAMES
from sources.ui.backend.rules import ExplainEntry, RulesModel, RuleView
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.rules.common import rules_pane, severity_style, theme_style
from sources.ui.tabs.rules.keys import KEYS


# Groupings cycled by `g` (ui/06 section 9).
GROUPINGS: tuple[str, ...] = ("category", "severity", "flat")

# Kinds of the Kind filter.
KINDS: tuple[str, ...] = ("all", "builtin", "custom", "internal")

# Prefix of the keys of group header rows.
GROUP_ROW: str = "group:"


class ExplainBrowser(Horizontal):
    """
        Explain sub-tab (ui/06 section 9): every code of `explain --list` for the project, grouped, searchable, with a
        preview; `Enter` opens the Explain viewer.
        (Horizontal -> ExplainBrowser)
    """

    BINDINGS: ClassVar[list[BindingType]] = textual_bindings(tuple(binding for binding in KEYS if binding.scope == "rules.explain"))

    def __init__(self, **kwargs: Any) -> None:
        """
            Create the view.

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
        self.grouping: str = "category"
        self.kind: str = "all"
        self.search: str = ""
        self._rows: dict[str, ExplainEntry] = {}

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(id="rules-explain-main"):
            with Horizontal(id="rules-explain-bar"):
                yield Input("", placeholder="Search code, title, id, alias", id="rules-explain-search")
                yield Select([(f"group: {name}", name) for name in GROUPINGS], value="category", allow_blank=False, id="rules-explain-group", compact=True)
                yield Select([(f"kind: {name}", name) for name in KINDS], value="all", allow_blank=False, id="rules-explain-kind", compact=True)
                yield Static("", id="rules-explain-count")
            yield DataTable(id="rules-explain-table", cursor_type="row", zebra_stripes=False)
            yield Static("", id="rules-explain-empty", classes="empty-state")
        with VerticalScroll(id="rules-explain-preview"):
            yield Static("", id="rules-explain-preview-text")

    def on_mount(self) -> None:
        """
            Columns of the table.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one(DataTable)
        table.add_column("Code", key="code", width=18)
        table.add_column("Title", key="title", width=26)
        table.add_column("Kind", key="kind", width=9)
        table.add_column("Sev", key="severity", width=6)
        table.add_column("State", key="state", width=7)

    def default_focus(self) -> Widget | None:
        """
            The table.

            Returns
            ----------
            Widget | None
                The widget.
        """
        return self.query_one(DataTable)

    def current_entry(self) -> ExplainEntry | None:
        """
            Entry of the cursor row.

            Returns
            ----------
            ExplainEntry | None
                The entry, None on a group row.
        """
        table: DataTable[Any] = self.query_one(DataTable)
        if not table.row_count:
            return None
        try:
            key: Any = table.coordinate_to_cell_key(table.cursor_coordinate).row_key
        except Exception:
            return None
        return self._rows.get(str(key.value))

    def _visible(self, model: RulesModel) -> list[ExplainEntry]:
        """
            Entries passing the search and the Kind filter.

            Parameters
            ----------
            model : RulesModel
                The model.

            Returns
            ----------
            list[ExplainEntry]
                The entries, in `explain --list` order.
        """
        needle: str = self.search.strip().lower()
        result: list[ExplainEntry] = []
        for entry in model.explain_entries:
            if self.kind != "all" and entry.kind != self.kind:
                continue
            if needle:
                view: RuleView | None = model.rule(entry.rule_id)
                haystack: str = " ".join((entry.code, entry.title, entry.rule_id or "", *(view.aliases if view is not None else ()))).lower()
                if needle not in haystack:
                    continue
            result.append(entry)
        return result

    def _group(self, entry: ExplainEntry) -> str:
        """
            Group of an entry for the current grouping.

            Parameters
            ----------
            entry : ExplainEntry
                The entry.

            Returns
            ----------
            str
                The group title ("" when flat).
        """
        if self.grouping == "flat":
            return ""
        if self.grouping == "severity":
            return INTERNAL_GROUP if entry.kind == "internal" else entry.severity
        return entry.group

    def refresh_view(self) -> None:
        """
            Fill the table.

            Returns
            ----------
            None
                Nothing.
        """
        model: RulesModel | None = rules_pane(self).model
        table: DataTable[Any] = self.query_one(DataTable)
        narrow: bool = self.app.size.width < 120
        self.query_one("#rules-explain-preview").display = not narrow
        current: ExplainEntry | None = self.current_entry()
        table.clear()
        self._rows = {}
        empty: Static = self.query_one("#rules-explain-empty", Static)
        if model is None:
            self.query_one("#rules-explain-count", Static).update(RULES_LOADING)
            empty.display = False
            return
        entries: list[ExplainEntry] = self._visible(model)
        groups: dict[str, list[ExplainEntry]] = {}
        for entry in entries:
            groups.setdefault(self._group(entry), []).append(entry)
        order: list[str] = list(groups)
        if self.grouping == "category":
            order = [name for name in groups if name not in (CUSTOM_GROUP, INTERNAL_GROUP)] + [name for name in (CUSTOM_GROUP, INTERNAL_GROUP) if name in groups]
        elif self.grouping == "severity":
            order = [name for name in SEVERITY_NAMES if name in groups] + [name for name in groups if name not in SEVERITY_NAMES]
        target_row: int | None = None
        for name in order:
            if name:
                table.add_row(Text(name, style="bold"), "", "", "", "", key=f"{GROUP_ROW}{name}")
            for entry in groups[name]:
                key: str = f"{entry.code}|{entry.rule_id or ''}"
                self._rows[key] = entry
                code: Text = Text(("  " if name else "") + entry.code)
                severity: Text = Text(entry.severity, style=severity_style(self, entry.severity))
                table.add_row(code, entry.title, entry.kind, severity, entry.state, key=key)
                if current is not None and entry == current:
                    target_row = table.row_count - 1
        total: int = len(model.explain_entries)
        self.query_one("#rules-explain-count", Static).update(f"{total} codes, {len(entries)} match   jccs explain --list" if len(entries) != total
                                                             else f"{total} codes   jccs explain --list")
        empty.update("No code matches. Clear the search or the Kind filter.")
        empty.display = not entries
        table.display = bool(entries)
        if target_row is not None:
            table.move_cursor(row=target_row)
        elif table.row_count > 1 and order and order[0]:
            table.move_cursor(row=1)
        self._preview()

    def _preview(self) -> None:
        """
            Preview of the cursor entry: title line, status line, lead of Why and of Fix.

            Returns
            ----------
            None
                Nothing.
        """
        model: RulesModel | None = rules_pane(self).model
        entry: ExplainEntry | None = self.current_entry()
        target: Static = self.query_one("#rules-explain-preview-text", Static)
        if model is None or entry is None:
            target.update("")
            return
        text: Text = Text()
        text.append(f"{entry.code}  {entry.title}\n", style="bold")
        view: RuleView | None = model.rule(entry.rule_id)
        if view is None:
            text.append("Detection: internal\n")
        else:
            text.append(f"{view.rule_id}\n{view.severity}  {view.detection}  {view.status}  {entry.state}\n")
            lead: str = view.rationale or view.summary
            if lead:
                end: int = lead.find(". ")
                text.append("\nWhy\n", style="bold")
                text.append(f"  {lead if end < 0 else lead[:end + 1]}\n")
            text.append("\nFix\n", style="bold")
            fix: str = "Safe fix available." if view.safe_fix else "No safe fix."
            if view.advice:
                fix += " " + view.advice.split(". ")[0].rstrip(".") + "."
            text.append(f"  {fix}\n")
        text.append("\nEnter full explanation (E)", style=theme_style(self, "jccs-text-muted"))
        target.update(text)

    # ------------------------------------------------------------------ events

    @on(DataTable.RowHighlighted)
    def _highlighted(self, event: DataTable.RowHighlighted) -> None:
        """
            The cursor moved: preview, and select the rule for the whole tab.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The move.

            Returns
            ----------
            None
                Nothing.
        """
        entry: ExplainEntry | None = self._rows.get(str(event.row_key.value))
        if entry is not None and entry.rule_id:
            rules_pane(self).select_rule(entry.rule_id)
        self._preview()

    @on(DataTable.RowSelected)
    def _selected(self, event: DataTable.RowSelected) -> None:
        """
            `Enter` or a double click: the Explain viewer.

            Parameters
            ----------
            event : DataTable.RowSelected
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.action_open_viewer()

    @on(Input.Changed, "#rules-explain-search")
    def _search(self, event: Input.Changed) -> None:
        """
            Search typed.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        self.search = event.value
        self.refresh_view()

    @on(Input.Submitted, "#rules-explain-search")
    def _search_done(self, event: Input.Submitted) -> None:
        """
            `Enter` in the search goes to the table.

            Parameters
            ----------
            event : Input.Submitted
                The submit.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one(DataTable).focus()

    @on(Select.Changed)
    def _select(self, event: Select.Changed) -> None:
        """
            Grouping or Kind changed.

            Parameters
            ----------
            event : Select.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        if event.value is Select.NULL:
            return
        if event.select.id == "rules-explain-group":
            self.grouping = str(event.value)
        elif event.select.id == "rules-explain-kind":
            self.kind = str(event.value)
        else:
            return
        event.stop()
        self.refresh_view()

    # ------------------------------------------------------------------ actions

    def action_open_viewer(self) -> None:
        """
            `Enter`: the Explain viewer of the entry (a code shared by several rules is opened by rule ID).

            Returns
            ----------
            None
                Nothing.
        """
        code: str | None = rules_pane(self).selected_code()
        if code is not None:
            self.app.open_explain(code)  # type: ignore[attr-defined]

    def action_copy_code(self) -> None:
        """
            `y`: copy the code.

            Returns
            ----------
            None
                Nothing.
        """
        entry: ExplainEntry | None = self.current_entry()
        if entry is not None:
            self.app.copy(entry.code, entry.code)  # type: ignore[attr-defined]

    def action_copy_list_json(self) -> None:
        """
            `c`: copy `explain --list --json`.

            Returns
            ----------
            None
                Nothing.
        """
        model: RulesModel | None = rules_pane(self).model
        if model is not None:
            rules_pane(self).copy_payload(model.explain_list_json, "explain --list --json", "codes.json")

    def action_cycle_group(self) -> None:
        """
            `g`: next grouping.

            Returns
            ----------
            None
                Nothing.
        """
        self.grouping = GROUPINGS[(GROUPINGS.index(self.grouping) + 1) % len(GROUPINGS)]
        select: Select[str] = self.query_one("#rules-explain-group", Select)
        with select.prevent(Select.Changed):
            select.value = self.grouping
        self.refresh_view()

    def action_focus_search(self) -> None:
        """
            `/`: focus the search.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#rules-explain-search", Input).focus()
