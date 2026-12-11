import shlex
from typing import Any, ClassVar

from rich.text import Text
from textual import events, on
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import Input, Select, Static
from textual.widgets.tree import TreeNode

from sources.constants import DETECTION_SHORT, NOT_SELECTED, RULES_LOADING, SEVERITY_NAMES
from sources.ui.backend.rules import RulesModel, RuleView, natural_key
from sources.ui.modals.dialogs import ChoiceModal
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.rules.common import box, pad, rules_pane, severity_rank, severity_style, theme_style
from sources.ui.tabs.rules.keys import KEYS
from sources.ui.widgets.rule_tree import NodeRef, RuleTree


# Seconds between the last keystroke of the search and the filter (plan 17 section 5.3).
SEARCH_DEBOUNCE: float = 0.15

# Filters of the Catalogue with their values (ui/06 section 4.3); "all" is the default of each.
FILTERS: dict[str, tuple[str, ...]] = {
    "status": ("all", "preview", "stable", "deprecated"),
    "origin": ("all", "builtin", "custom"),
    "state": ("all", "on", "partly", "off", NOT_SELECTED),
    "severity": ("all", *SEVERITY_NAMES),
    "detection": ("all", "automatic", "heuristic", "manual"),
    "fixable": ("any", "safe fix", "no safe fix"),
}

# Sort keys cycled by `s` (ui/06 section 4.2).
SORT_KEYS: tuple[str, ...] = ("code", "title", "severity", "detection", "status", "origin", "fix", "hits", "state")

# Columns dropped from the right when narrow, in this order (ui/06 section 2.2).
DROP_ORDER: tuple[str, ...] = ("origin", "detection", "fix", "status")

# Columns the package and ruleset levels add before a rule line (two tree guides, ui/06 section 2).
GROUP_INDENT: int = 4

# Width of each fixed column.
COLUMN_WIDTHS: dict[str, int] = {"code": 8, "severity": 7, "detection": 5, "status": 11, "origin": 8, "fix": 5, "hits": 5}


def node_languages(model: RulesModel, key: str) -> tuple[str, ...]:
    """
        Languages a Catalogue node chooses the set of (ui/06 section 2): the language of a ruleset node, the
        languages of the sets of a package node; none for a category or the custom rules.

        Parameters
        ----------
        model : RulesModel
            The model.
        key : str
            Node key: package (`jccs`), qualified set (`jccs:epitech`) or group.

        Returns
        ----------
        tuple[str, ...]
            The languages, in the order of the sets.
    """
    if key in model.rulesets:
        return (model.rulesets[key].language,)
    if ":" in key or "/" in key:
        return ()
    return tuple(dict.fromkeys(info.language for info in model.rulesets.values() if info.package == key))


def ruleset_choices(model: RulesModel, language: str) -> list[tuple[str, str]]:
    """
        Sets of a language for the Ruleset choice: qualified name and label (`linux  Linux kernel coding style
        (selected)`).

        Parameters
        ----------
        model : RulesModel
            The model.
        language : str
            Language.

        Returns
        ----------
        list[tuple[str, str]]
            (qualified, label) pairs, in the order of the tree.
    """
    choices: list[tuple[str, str]] = []
    for qualified, info in model.rulesets.items():
        if info.language != language:
            continue
        notes: list[str] = [note for note, on in (("selected", info.selected), ("default", info.default)) if on]
        choices.append((qualified, f"{qualified}  {info.title}" + (f" ({', '.join(notes)})" if notes else "")))
    return choices


def ruleset_value(model: RulesModel, language: str, qualified: str) -> str:
    """
        Value written in `[rulesets] <language>` for a chosen set: empty for the default set, the bare name when no
        other set of the language has it, else the qualified name.

        Parameters
        ----------
        model : RulesModel
            The model.
        language : str
            Language.
        qualified : str
            Chosen set.

        Returns
        ----------
        str
            The value.
    """
    info: Any = model.rulesets[qualified]
    if info.default:
        return ""
    same: int = sum(1 for other in model.rulesets.values() if other.language == language and other.name == info.name)
    return info.name if same == 1 else qualified


class CatalogueView(Vertical):
    """
        Catalogue sub-tab (ui/06 section 4): filters, the rule tree with tri-state boxes and columns, the preview pane
        and the pending line.
        (Vertical -> CatalogueView)
    """

    BINDINGS: ClassVar[list[BindingType]] = textual_bindings(tuple(binding for binding in KEYS if binding.scope == "rules.catalogue"))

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
        self.filters: dict[str, str] = {"search": "", "category": "all", **{name: values[0] for name, values in FILTERS.items()}}
        self.sort_key: str = "code"
        self.sort_reverse: bool = False
        self.preview_forced: bool | None = None
        self._search_timer: Any = None
        self._shown: list[str] = []
        self._columns: list[str] = []
        self._building: bool = False
        self._drawn_size: tuple[int, int, int] | None = None

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(id="rules-filter-row1", classes="rules-filter-row"):
            yield Input("", placeholder="Search (rule --search)", id="rules-search")
            yield Select([("all categories", "all")], value="all", allow_blank=False, id="rules-filter-category", compact=True)
            for name in ("status", "origin", "state"):
                yield Select([(f"{name}: {value}", value) for value in FILTERS[name]], value=FILTERS[name][0], allow_blank=False,
                             id=f"rules-filter-{name}", compact=True)
        with Horizontal(id="rules-filter-row2", classes="rules-filter-row"):
            for name in ("severity", "detection", "fixable"):
                yield Select([(f"{name}: {value}", value) for value in FILTERS[name]], value=FILTERS[name][0], allow_blank=False,
                             id=f"rules-filter-{name}", compact=True)
            yield Static("", id="rules-filter-summary")
            yield Static("", id="rules-count")
        yield Static("", id="rules-tree-header")
        with Horizontal(id="rules-catalogue-body"):
            yield RuleTree(id="rules-tree")
            with VerticalScroll(id="rules-preview"):
                yield Static("", id="rules-preview-text")
        yield Static("", id="rules-empty", classes="empty-state")
        yield Static("", id="rules-pending-line")

    def default_focus(self) -> Widget | None:
        """
            The tree.

            Returns
            ----------
            Widget | None
                The widget.
        """
        return self.query_one(RuleTree)

    # ------------------------------------------------------------------ data

    def cursor_ref(self) -> NodeRef | None:
        """
            Node under the cursor.

            Returns
            ----------
            NodeRef | None
                Its reference.
        """
        return self.query_one(RuleTree).cursor_ref

    def shown_rules(self) -> list[str]:
        """
            Rule IDs the filters show, in tree order.

            Returns
            ----------
            list[str]
                The IDs.
        """
        return list(self._shown)

    def filters_focused(self) -> bool:
        """
            Whether the focus is in the filter bar.

            Returns
            ----------
            bool
                True when a filter has the focus.
        """
        focused: Widget | None = self.app.focused
        return focused is not None and any(isinstance(ancestor, Horizontal) and ancestor.has_class("rules-filter-row")
                                           for ancestor in focused.ancestors_with_self)

    def active_filters(self) -> int:
        """
            Number of filters set to another value than their default.

            Returns
            ----------
            int
                The count.
        """
        count: int = 1 if self.filters["search"] else 0
        count += 1 if self.filters["category"] != "all" else 0
        return count + sum(1 for name, values in FILTERS.items() if self.filters[name] != values[0])

    def _matches(self, view: RuleView, state: str) -> tuple[bool, bool]:
        """
            Whether a rule passes the filters, and whether only one of its checks matched the search.

            Parameters
            ----------
            view : RuleView
                The rule.
            state : str
                Its tri-state with pending changes.

            Returns
            ----------
            tuple[bool, bool]
                (shown, matched by a check).
        """
        filters: dict[str, str] = self.filters
        if filters["category"] != "all" and view.category != filters["category"]:
            return False, False
        if filters["status"] != "all" and view.status != filters["status"]:
            return False, False
        if filters["origin"] != "all" and view.origin != filters["origin"]:
            return False, False
        if filters["state"] != "all" and state != filters["state"]:
            return False, False
        if filters["severity"] != "all" and self._severity(view) != filters["severity"]:
            return False, False
        if filters["detection"] != "all" and view.detection != filters["detection"]:
            return False, False
        if filters["fixable"] == "safe fix" and not view.safe_fix:
            return False, False
        if filters["fixable"] == "no safe fix" and view.safe_fix:
            return False, False
        keyword: str = filters["search"].strip().lower()
        if not keyword:
            return True, False
        haystack: str = " ".join((view.rule_id, *view.aliases, view.title, view.summary, *view.tags)).lower()
        if keyword in haystack:
            return True, False
        if any(keyword in check.id.lower() or keyword in check.description.lower() for check in view.checks):
            return True, True
        return False, False

    def _severity(self, view: RuleView, check_id: str | None = None) -> str:
        """
            Effective severity with the pending changes.

            Parameters
            ----------
            view : RuleView
                The rule.
            check_id : str | None
                A check, None for the rule.

            Returns
            ----------
            str
                The severity.
        """
        pane: Any = rules_pane(self)
        if check_id is None:
            return pane.current_value(view.rule_id, "severity") or view.file_severity
        check: Any = view.check(check_id)
        return pane.current_value(view.rule_id, f"check.{check_id}.severity") or pane.current_value(view.rule_id, "severity") or check.file_severity

    def _sort_value(self, view: RuleView) -> Any:
        """
            Sort value of a rule for the current sort key.

            Parameters
            ----------
            view : RuleView
                The rule.

            Returns
            ----------
            Any
                The value.
        """
        pane: Any = rules_pane(self)
        key: str = self.sort_key
        if key == "title":
            return view.title.lower()
        if key == "severity":
            return severity_rank(self._severity(view))
        if key == "detection":
            return view.detection
        if key == "status":
            return view.status
        if key == "origin":
            return view.origin
        if key == "fix":
            return not view.safe_fix
        if key == "hits":
            return -(view.hits or 0)
        if key == "state":
            return ("on", "partly", "off", NOT_SELECTED).index(pane.rule_state(view))
        return natural_key(view.code)

    # ------------------------------------------------------------------ drawing

    def refresh_view(self) -> None:
        """
            Rebuild the filters, the tree and the panes from the model and the change set; a hidden view waits for
            the Resize of its next show.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.size.width:
            # Hidden (tab or sub-tab not shown): the Resize of the next show draws it at its real width.
            self._drawn_size = None
            return
        self._drawn_size = (self.app.size.width, self.size.width, self.size.height)
        pane: Any = rules_pane(self)
        model: RulesModel | None = pane.model
        self._layout()
        category_select: Select[str] = self.query_one("#rules-filter-category", Select)
        if model is not None:
            options: list[tuple[str, str]] = [("all categories", "all"), *((category, category) for category in model.categories)]
            if [value for _, value in options] != [value for _, value in getattr(self, "_category_options", [])]:
                self._category_options: list[tuple[str, str]] = options
                with category_select.prevent(Select.Changed):
                    category_select.set_options(options)
                    category_select.value = self.filters["category"] if self.filters["category"] in model.categories else "all"
        self._rebuild_tree()
        self._refresh_pending_line()
        self._refresh_preview()

    def _layout(self) -> None:
        """
            Wide (filters on two rows, preview) or narrow (one summary line, preview with `p`) layout.

            Returns
            ----------
            None
                Nothing.
        """
        narrow: bool = self.app.size.width < 120
        self.set_class(narrow, "-narrow")
        for name in ("category", "status", "origin", "state", "severity", "detection", "fixable"):
            self.query_one(f"#rules-filter-{name}").display = not narrow
        summary: Static = self.query_one("#rules-filter-summary", Static)
        summary.display = narrow
        summary.update(f"filters: {self.active_filters()} active (f)")
        preview: bool = self.preview_forced if self.preview_forced is not None else not narrow
        self.query_one("#rules-preview").display = preview

    def _columns_for(self, width: int) -> list[str]:
        """
            Columns that fit a width, dropped from the right in DROP_ORDER.

            Parameters
            ----------
            width : int
                Tree width.

            Returns
            ----------
            list[str]
                Column names (besides box, code and title).
        """
        columns: list[str] = ["severity", "detection", "status", "origin", "fix", "hits"]
        for name in DROP_ORDER:
            needed: int = 4 + COLUMN_WIDTHS["code"] + 20 + sum(COLUMN_WIDTHS[column] for column in columns) + 6
            if needed <= width:
                break
            columns.remove(name)
        return columns

    def _rebuild_tree(self) -> None:
        """
            Fill the tree with the rules the filters show; keeps expanded categories and the cursor.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        model: RulesModel | None = pane.model
        tree: RuleTree = self.query_one(RuleTree)
        empty: Static = self.query_one("#rules-empty", Static)
        header: Static = self.query_one("#rules-tree-header", Static)
        if model is None:
            tree.clear()
            for line in range(12):
                tree.root.add_leaf(Text("  " + "░" * 40, style="dim"))
            empty.display = False
            header.update(RULES_LOADING)
            self.query_one("#rules-count", Static).update(RULES_LOADING)
            return
        expanded: set[str] = {node.data.category if node.data.kind == "category" else node.data.rule_id
                              for node in self._all_nodes(tree) if node.data is not None and node.is_expanded}
        first_build: bool = not tree.root.children or any(node.data is None for node in tree.root.children)
        cursor: NodeRef | None = tree.cursor_ref
        width: int = max(tree.size.width or (self.app.size.width * 62 // 100), 60)
        self._columns = self._columns_for(width - 6)
        self._title_width = max(12, width - 6 - 4 - COLUMN_WIDTHS["code"] - sum(COLUMN_WIDTHS[column] for column in self._columns) - 4 - GROUP_INDENT)
        header.update(self._header_text())
        shown: list[str] = []
        by_group: dict[str, list[tuple[RuleView, bool]]] = {}
        for view in model.rules.values():
            visible, by_check = self._matches(view, pane.rule_state(view))
            if visible:
                by_group.setdefault(view.group, []).append((view, by_check))
        tree.clear()
        searching: bool = bool(self.filters["search"])
        parents: dict[str, TreeNode[NodeRef]] = {}
        for group in dict.fromkeys(view.group for view in model.rules.values()):
            items: list[tuple[RuleView, bool]] = by_group.get(group, [])
            if not items:
                continue
            first: RuleView = items[0][0]
            parent: TreeNode[NodeRef] = tree.root
            for key in first.group_keys[:-1]:
                if key not in parents:
                    members: list[RuleView] = [view for views in by_group.values() for view, _ in views if key in view.group_keys]
                    opened: bool = (first_build and (key not in model.rulesets or model.rulesets[key].selected)) or key in expanded or searching
                    parents[key] = parent.add(self._group_label(model, key, members), NodeRef("category", key), expand=opened)
                parent = parents[key]
            items.sort(key=lambda item: self._sort_value(item[0]), reverse=self.sort_reverse)
            category_node: TreeNode[NodeRef] = parent.add(self._group_label(model, group, [view for view, _ in items]),
                                                          NodeRef("category", group), expand=first_build or group in expanded or searching)
            for view, by_check in items:
                shown.append(view.rule_id)
                with_checks: bool = len(view.checks) > 1 or any(check.configured_enabled is not None or check.configured_severity is not None
                                                                for check in view.checks) or by_check
                ref: NodeRef = NodeRef("rule", group, view.rule_id)
                if with_checks:
                    rule_node: TreeNode[NodeRef] = category_node.add(self._rule_label(view, True), ref, expand=view.rule_id in expanded or by_check)
                    for check in view.checks:
                        rule_node.add_leaf(self._check_label(view, check.id), NodeRef("check", group, view.rule_id, check.id))
                else:
                    category_node.add_leaf(self._rule_label(view, False), ref)
        self._shown = shown
        total: int = len(model.rules)
        filtered: int = total - len(shown)
        self.query_one("#rules-count", Static).update(f"{total} rules, {len(shown)} shown ({filtered} filtered)" if filtered else f"{total} rules")
        empty.update("No rule matches the filters. x clears them.")
        empty.display = not shown
        tree.display = bool(shown)
        if cursor is not None:
            self.call_after_refresh(self._restore_cursor, cursor)

    def _restore_cursor(self, ref: NodeRef) -> None:
        """
            Put the cursor back on a node after a rebuild.

            Parameters
            ----------
            ref : NodeRef
                The node.

            Returns
            ----------
            None
                Nothing.
        """
        tree: RuleTree = self.query_one(RuleTree)
        if not tree.select_ref(ref) and ref.rule_id:
            tree.select_ref(NodeRef("rule", ref.category, ref.rule_id))

    def reveal(self, rule_id: str) -> None:
        """
            Move the cursor to a rule (its category expanded).

            Parameters
            ----------
            rule_id : str
                The rule.

            Returns
            ----------
            None
                Nothing.
        """
        tree: RuleTree = self.query_one(RuleTree)
        model: RulesModel | None = rules_pane(self).model
        if model is None or rule_id not in model.rules:
            return
        self.call_after_refresh(self._restore_cursor, NodeRef("rule", model.rules[rule_id].group, rule_id))

    def _all_nodes(self, tree: RuleTree) -> list[TreeNode[NodeRef]]:
        """
            Every node of the tree.

            Parameters
            ----------
            tree : RuleTree
                The tree.

            Returns
            ----------
            list[TreeNode[NodeRef]]
                The nodes.
        """
        result: list[TreeNode[NodeRef]] = []
        stack: list[TreeNode[NodeRef]] = list(tree.root.children)
        while stack:
            node: TreeNode[NodeRef] = stack.pop()
            result.append(node)
            stack.extend(node.children)
        return result

    def _header_text(self) -> Text:
        """
            Column titles over the tree, with the sort mark.

            Returns
            ----------
            Text
                The text.
        """
        symbols: Any = getattr(self.app, "symbols", {})
        mark: str = symbols.get("sort_descending" if self.sort_reverse else "sort_ascending", "")
        titles: dict[str, str] = {"code": "Code", "title": "Title", "severity": "Sev", "detection": "Det", "status": "Status",
                                  "origin": "Origin", "fix": "Fix", "hits": "Hit"}

        def title(name: str, width: int) -> str:
            return pad(titles[name] + (mark if self.sort_key == name else ""), width)
        parts: list[str] = [" " * (7 + GROUP_INDENT) + title("code", COLUMN_WIDTHS["code"]) + title("title", self._title_width)]
        parts.extend(title(column, COLUMN_WIDTHS[column]) for column in self._columns)
        return Text("".join(parts), style="bold")

    def _group_label(self, model: RulesModel, key: str, views: list[RuleView]) -> Text:
        """
            Label of a group node (ui/06 section 2): a package (`jccs`), a ruleset (`epitech  C-  selected`) or a
            category (`functions  C-F (7)`), with its box, number of rules shown and sum of hits.

            Parameters
            ----------
            model : RulesModel
                The model.
            key : str
                Node key: package, qualified set or group (`jccs:epitech/functions`, `project:functions`).
            views : list[RuleView]
                Rules shown under it.

            Returns
            ----------
            Text
                The label.
        """
        pane: Any = rules_pane(self)
        states: list[str] = ["off" if item == NOT_SELECTED else item for item in (pane.rule_state(view) for view in views)]
        state: str = "on" if all(item == "on" for item in states) else "off" if all(item == "off" for item in states) else "partly"
        hits: list[int] = [view.hits for view in views if view.hits is not None and pane.rule_is_on(view)]
        muted: Any = theme_style(self, "jccs-text-muted")
        text: Text = Text(f"{box(self, state)} ")
        if key in model.rulesets:
            ruleset: Any = model.rulesets[key]
            text.append(ruleset.name, style="bold")
            text.append(f"  {ruleset.title}  {ruleset.code_prefix} ({len(views)})", style=muted)
            text.append(f"  {'selected' if ruleset.selected else NOT_SELECTED}")
        elif ":" not in key:
            text.append(key, style="bold")
            text.append(f"  {'custom rules of this project' if key == 'project' else 'package'} ({len(views)})", style=muted)
        else:
            text.append(key.rpartition("/")[2] if "/" in key else key.partition(":")[2], style="bold")
            text.append(f"  {model.prefixes.get(key) or 'custom'} ({len(views)})", style=muted)
        if model.has_report:
            text.append(f"  {sum(hits)} hits")
        return text

    def _rule_label(self, view: RuleView, expandable: bool) -> Text:
        """
            Label of a rule: box, code, title and the columns.

            Parameters
            ----------
            view : RuleView
                The rule.
            expandable : bool
                Whether it has check nodes (an arrow is drawn before it).

            Returns
            ----------
            Text
                The label.
        """
        pane: Any = rules_pane(self)
        symbols: Any = getattr(self.app, "symbols", {})
        state: str = pane.rule_state(view)
        severity: str = self._severity(view)
        pending: bool = bool(pane.changes.of_rule(view.rule_id))
        text: Text = Text("" if expandable else "  ")
        text.append(box(self, state))
        text.append(symbols.get("marked", "*") if pending else " ", style=theme_style(self, "jccs-accent"))
        text.append(pad(view.code, COLUMN_WIDTHS["code"], symbols.get("ellipsis", "…")), style="bold")
        text.append(pad(view.title, self._title_width - 1, symbols.get("ellipsis", "…")) + " ")
        configured_severity: bool = pane.current_value(view.rule_id, "severity") is not None
        for column in self._columns:
            width: int = COLUMN_WIDTHS[column]
            if column == "severity":
                text.append(pad(severity + ("*" if configured_severity else ""), width), style=severity_style(self, severity))
            elif column == "detection":
                text.append(pad(DETECTION_SHORT.get(view.detection, view.detection), width))
            elif column == "status":
                text.append(pad(view.status, width))
            elif column == "origin":
                text.append(pad(view.origin, width))
            elif column == "fix":
                text.append(pad("safe" if view.safe_fix else "", width))
            elif column == "hits":
                hits: str = "" if view.hits is None else ("-" if state in ("off", NOT_SELECTED) else str(view.hits))
                text.append(hits.rjust(width - 1) + " ")
        return text

    def _check_label(self, view: RuleView, check_id: str) -> Text:
        """
            Label of a check: box, check ID, description, severity, detection, hits.

            Parameters
            ----------
            view : RuleView
                The rule.
            check_id : str
                The check.

            Returns
            ----------
            Text
                The label.
        """
        pane: Any = rules_pane(self)
        symbols: Any = getattr(self.app, "symbols", {})
        check: Any = view.check(check_id)
        on: bool = pane.check_is_on(view, check_id)
        severity: str = self._severity(view, check_id)
        configured: bool = pane.current_value(view.rule_id, f"check.{check_id}.severity") is not None
        text: Text = Text(f"{box(self, 'on' if on else 'off')} ")
        width: int = COLUMN_WIDTHS["code"] + self._title_width - 2
        text.append(pad(f"{check.id}  {check.description}".strip(), width - 1, symbols.get("ellipsis", "…")) + " ")
        for column in self._columns:
            column_width: int = COLUMN_WIDTHS[column]
            if column == "severity":
                text.append(pad(severity + ("*" if configured else ""), column_width), style=severity_style(self, severity))
            elif column == "detection":
                text.append(pad(DETECTION_SHORT.get(check.detection, check.detection), column_width))
            elif column == "fix":
                text.append(pad("safe" if check.safe_fix else "", column_width))
            elif column == "hits":
                hits: str = "" if check.hits is None else ("-" if not on or not pane.rule_is_on(view) else str(check.hits))
                text.append(hits.rjust(column_width - 1) + " ")
            else:
                text.append(" " * column_width)
        return text

    def changes_changed(self) -> None:
        """
            Redraw the labels and the pending line after a change of the change set.

            Returns
            ----------
            None
                Nothing.
        """
        model: RulesModel | None = rules_pane(self).model
        self._refresh_pending_line()
        if model is None:
            return
        tree: RuleTree = self.query_one(RuleTree)
        for node in self._all_nodes(tree):
            ref: NodeRef | None = node.data
            if ref is None:
                continue
            if ref.kind == "rule":
                node.set_label(self._rule_label(model.rules[ref.rule_id], bool(node.children)))
            elif ref.kind == "check":
                node.set_label(self._check_label(model.rules[ref.rule_id], ref.check_id))
            else:
                views: list[RuleView] = [model.rules[rule_id] for rule_id in self._shown if ref.category in model.rules[rule_id].group_keys]
                node.set_label(self._group_label(model, ref.category, views))
        self._refresh_preview()

    def _refresh_pending_line(self) -> None:
        """
            Line under the tree: the unsaved changes, else the equivalent `jccs rule` command.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        line: Static = self.query_one("#rules-pending-line", Static)
        count: int = len(pane.changes)
        if count:
            items: str = ", ".join(change.describe().replace("  ", " ") for change in list(pane.changes)[:3]) + (", ..." if count > 3 else "")
            line.update(f"{count} unsaved change{'s' if count != 1 else ''}: {items}   Ctrl+S save  d diff  u revert")
        else:
            line.update(self._equivalent_command() or "")

    def _equivalent_command(self) -> str | None:
        """
            `jccs rule --search ... --category ...` when only Search and Category are set (ui/06 section 4.3).

            Returns
            ----------
            str | None
                The command, None when other filters are set or none.
        """
        if any(self.filters[name] != values[0] for name, values in FILTERS.items()):
            return None
        parts: list[str] = ["jccs", "rule"]
        if self.filters["search"].strip():
            parts += ["--search", shlex.quote(self.filters["search"].strip())]
        else:
            parts.append("--list")
        if self.filters["category"] != "all":
            parts += ["--category", self.filters["category"]]
        return " ".join(parts) + "   (y copies it)"

    def _refresh_preview(self) -> None:
        """
            Preview pane of the cursor node (ui/06 section 4.4).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        model: RulesModel | None = pane.model
        target: Static = self.query_one("#rules-preview-text", Static)
        ref: NodeRef | None = self.cursor_ref()
        if model is None or ref is None:
            target.update("")
            return
        if ref.kind == "category":
            views: list[RuleView] = [model.rules[rule_id] for rule_id in self._shown if ref.category in model.rules[rule_id].group_keys]
            on: int = sum(1 for view in views if pane.rule_is_on(view))
            if ref.category in model.rulesets:
                ruleset: Any = model.rulesets[ref.category]
                state: str = "selected" if ruleset.selected else f"{NOT_SELECTED}: its rules run only when enabled one by one"
                head: str = f"{ruleset.qualified}  {ruleset.title}\nLanguage {ruleset.language}, codes {ruleset.code_prefix}" \
                            f"{', default set' if ruleset.default else ''}\n{state}"
            else:
                head = f"{ref.category}  {model.prefixes.get(ref.category) or ('package' if ':' not in ref.category else 'custom')}"
            target.update(Text(f"{head}\n\n{len(views)} rules shown, {on} on\n\n"
                               "Space toggles the rules shown\nc copies rule --list --json of them"))
            return
        view: RuleView = model.rules[ref.rule_id]
        text: Text = Text()
        text.append(f"{view.code}  {view.title}\n", style="bold")
        text.append(f"{view.rule_id}  {view.origin}\n\n")
        if ref.kind == "check":
            check: Any = view.check(ref.check_id)
            text.append(f"Check     {check.id}\n", style="bold")
            text.append(f"Enabled   {'on' if pane.check_is_on(view, check.id) else 'off'} ({check.enabled_origin})\n")
            text.append(f"Severity  {self._severity(view, check.id)} ({check.severity_origin})\n")
            text.append(f"Detection {check.detection}   Safe fix {'yes' if check.safe_fix else 'no'}\n")
            if check.arguments:
                text.append(f"Arguments {', '.join('@' + name for name in check.arguments)}\n")
            if check.description:
                text.append(f"\n{check.description}\n")
        else:
            state: str = pane.rule_state(view)
            off: list[str] = [check.id for check in view.checks if not pane.check_is_on(view, check.id)]
            text.append("Enabled   ")
            text.append(f"{state}" + (f": {', '.join(off)} off" if state == "partly" else "") + f"\n          {view.enabled_origin}\n")
            pending_severity: bool = pane.current_value(view.rule_id, "severity") is not None
            origin: str = ("project" if pending_severity else "rule file") + ("" if not pending_severity else f"; rule file {view.file_severity}")
            text.append(f"Severity  {self._severity(view)} ({origin})\n")
            text.append(f"Detection {view.detection}   Status {view.status}\n")
            if view.arguments:
                text.append("\nArguments\n", style="bold")
                for argument in view.arguments:
                    note: str = f"{argument.origin}" + (f" (default {argument.default})" if argument.origin != "default" else "")
                    text.append(f"  {argument.name}  {argument.value or '(empty)'}  {note}\n")
            lead: str = view.rationale or view.summary
            if lead:
                end: int = lead.find(". ")
                text.append("\nWhy\n", style="bold")
                text.append(f"  {lead if end < 0 else lead[:end + 1]}\n")
        pending: list[Any] = pane.changes.of_rule(view.rule_id)
        if pending:
            text.append("\nPending\n", style="bold")
            for change in pending:
                text.append(f"  {change.describe()}\n")
        text.append("\nEnter edit  i detail  e explain", style=theme_style(self, "jccs-text-muted"))
        target.update(text)

    # ------------------------------------------------------------------ events

    def on_resize(self, event: events.Resize) -> None:
        """
            Follow the width (columns and panes); a resize to the size already drawn (the tab shown again) does
            nothing.

            Parameters
            ----------
            event : events.Resize
                The resize.

            Returns
            ----------
            None
                Nothing.
        """
        size: tuple[int, int, int] = (self.app.size.width, event.size.width, event.size.height)
        if size == self._drawn_size or rules_pane(self).model is None:
            return
        self._drawn_size = size
        self.refresh_view()

    @on(RuleTree.NodeHighlighted)
    def _highlighted(self, event: RuleTree.NodeHighlighted[NodeRef]) -> None:
        """
            The cursor moved: select its rule for the whole tab and refresh the preview.

            Parameters
            ----------
            event : RuleTree.NodeHighlighted
                The move.

            Returns
            ----------
            None
                Nothing.
        """
        ref: NodeRef | None = event.node.data
        if ref is not None and ref.kind != "category":
            rules_pane(self).select_rule(ref.rule_id, ref.check_id or None)
        self._refresh_preview()

    @on(RuleTree.Toggled)
    def _toggled(self, event: RuleTree.Toggled) -> None:
        """
            Toggle a node.

            Parameters
            ----------
            event : RuleTree.Toggled
                The toggle.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        rules_pane(self).toggle_node(event.ref, self._shown)

    @on(RuleTree.Opened)
    def _opened(self, event: RuleTree.Opened) -> None:
        """
            Open the Editor of a rule.

            Parameters
            ----------
            event : RuleTree.Opened
                The open.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        pane: Any = rules_pane(self)
        pane.select_rule(event.ref.rule_id, event.ref.check_id or None)
        pane.select_sub_tab("editor")

    @on(RuleTree.MenuRequested)
    def _menu(self, event: RuleTree.MenuRequested) -> None:
        """
            Context menu of a rule node (ui/06 section 12.1): the entries of plan 01 section 7 plus Copy as JSON,
            Disable for a glob and Show findings.

            Parameters
            ----------
            event : RuleTree.MenuRequested
                The request.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.shell.tab import MenuEntry

        event.stop()
        pane: Any = rules_pane(self)
        model: RulesModel | None = pane.model
        ref: NodeRef = event.ref
        if model is None:
            return
        if ref.kind == "category":
            entries: list[MenuEntry] = [
                MenuEntry("Toggle the rules shown", lambda: pane.toggle_node(ref, self._shown), key="Space"),
                MenuEntry("Copy as JSON (rules shown)", pane.action_copy_json, key="c"),
            ]
            languages: tuple[str, ...] = node_languages(model, ref.category)
            if languages:
                refusal: str = self.ruleset_refusal() or ""
                entries.append(MenuEntry(f"Ruleset of {', '.join(languages)}...", (lambda: self.choose_ruleset(ref.category)) if not refusal else None, refusal, key="L"))
            self.app.open_menu(ref.category, entries, event.at)  # type: ignore[attr-defined]
            return
        view: RuleView = model.rules[ref.rule_id]
        pane.select_rule(ref.rule_id, ref.check_id or None)
        refusal: str = pane.write_refusal() or ""
        custom: str = pane._custom_refusal() or ""
        on: bool = pane.rule_is_on(view)

        def editor_override() -> None:
            from sources.ui.tabs.rules.editor import EditorView

            pane.query_one(EditorView).stale = True
            pane.query_one(EditorView).refresh_view()
            pane.query_one(EditorView).add_override("disable")
        entries = [
            MenuEntry("Show", lambda: pane.select_sub_tab("detail"), key="i"),
            MenuEntry("Explain", self.action_explain_rule, key="e"),
            MenuEntry("Enable", (lambda: pane.set_rule_on(view, True, "catalogue")) if not on and not refusal else None, refusal or ("already on" if on else "")),
            MenuEntry("Disable", (lambda: pane.set_rule_on(view, False, "catalogue")) if on and not refusal else None, refusal or ("already off" if not on else "")),
            MenuEntry("Edit arguments", lambda: pane.select_sub_tab("editor"), key="Enter"),
            MenuEntry("Duplicate as custom", (lambda: pane.duplicate_flow(view.rule_id)) if not custom else None, custom, key="D"),
            MenuEntry("Export", pane.action_export_rule, key="O"),
            MenuEntry("Delete", pane.action_delete_rule if not view.builtin and not custom else None,
                      "Built-in rules cannot be deleted; Space turns them off" if view.builtin else custom, key="Del"),
            MenuEntry("Reset", pane.action_reset_rule, key="U"),
            MenuEntry("Copy as JSON", pane.action_copy_json, key="c"),
            MenuEntry("Disable for a glob", editor_override if not refusal else None, refusal),
            MenuEntry("Show findings", pane.show_findings if view.hits is not None else None, "No check has run in this session", key="h"),
        ]
        self.app.open_menu(f"{view.code}  {view.title}", entries, event.at)  # type: ignore[attr-defined]

    @on(Input.Changed, "#rules-search")
    def _search(self, event: Input.Changed) -> None:
        """
            Filter after the debounce.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        if self._search_timer is not None:
            self._search_timer.stop()
        value: str = event.value

        def apply() -> None:
            self.filters["search"] = value
            self._rebuild_tree()
            self._refresh_preview()
            self.changes_changed()
            self._layout()
        self._search_timer = self.set_timer(SEARCH_DEBOUNCE, apply)

    @on(Input.Submitted, "#rules-search")
    def _search_done(self, event: Input.Submitted) -> None:
        """
            `Enter` in the search goes to the tree.

            Parameters
            ----------
            event : Input.Submitted
                The submit.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one(RuleTree).focus()

    @on(Select.Changed)
    def _filter(self, event: Select.Changed) -> None:
        """
            A filter changed.

            Parameters
            ----------
            event : Select.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        identifier: str = event.select.id or ""
        if not identifier.startswith("rules-filter-") or event.value is Select.NULL:
            return
        self.filters[identifier.removeprefix("rules-filter-")] = str(event.value)
        self._rebuild_tree()
        self.changes_changed()
        self._layout()

    # ------------------------------------------------------------------ actions

    def action_toggle(self) -> None:
        """
            `Space` outside the tree: toggle the cursor node.

            Returns
            ----------
            None
                Nothing.
        """
        ref: NodeRef | None = self.cursor_ref()
        if ref is not None:
            rules_pane(self).toggle_node(ref, self._shown)

    def action_open_editor(self) -> None:
        """
            `Enter`: Editor of the cursor rule.

            Returns
            ----------
            None
                Nothing.
        """
        ref: NodeRef | None = self.cursor_ref()
        if ref is not None and ref.kind != "category":
            pane: Any = rules_pane(self)
            pane.select_rule(ref.rule_id, ref.check_id or None)
            pane.select_sub_tab("editor")

    def action_show_detail(self) -> None:
        """
            `i`: Detail of the cursor rule.

            Returns
            ----------
            None
                Nothing.
        """
        ref: NodeRef | None = self.cursor_ref()
        if ref is not None and ref.kind != "category":
            pane: Any = rules_pane(self)
            pane.select_rule(ref.rule_id, ref.check_id or None)
            pane.select_sub_tab("detail")

    def action_explain_rule(self) -> None:
        """
            `e`: Explain viewer of the cursor rule (same as `E`).

            Returns
            ----------
            None
                Nothing.
        """
        code: str | None = rules_pane(self).selected_code()
        if code is not None:
            self.app.open_explain(code)  # type: ignore[attr-defined]

    def action_severity_down(self) -> None:
        """
            `<`: severity one level down.

            Returns
            ----------
            None
                Nothing.
        """
        rules_pane(self).shift_severity(self.cursor_ref(), 1)

    def action_severity_up(self) -> None:
        """
            `>`: severity one level up.

            Returns
            ----------
            None
                Nothing.
        """
        rules_pane(self).shift_severity(self.cursor_ref(), -1)

    def action_filters(self) -> None:
        """
            `f`: the filters in a ChoiceModal, one group at a time (narrow layout, ui/06 section 4.3).

            Returns
            ----------
            None
                Nothing.
        """
        model: RulesModel | None = rules_pane(self).model
        groups: list[tuple[str, str]] = [("category", f"Category: {self.filters['category']}")]
        groups.extend((name, f"{name.capitalize()}: {self.filters[name]}") for name in FILTERS)

        def group_chosen(name: Any) -> None:
            if name is None:
                return
            values: tuple[str, ...] = ("all", *(model.categories if model is not None else ())) if name == "category" else FILTERS[name]

            def value_chosen(value: Any) -> None:
                if value is None:
                    return
                self.filters[name] = str(value)
                select: Select[str] = self.query_one(f"#rules-filter-{name}", Select)
                with select.prevent(Select.Changed):
                    select.value = str(value)
                self._rebuild_tree()
                self.changes_changed()
                self._layout()
            self.app.push_screen(ChoiceModal(f"Filter: {name}", [(value, value) for value in values], self.filters[name]), value_chosen)
        self.app.push_screen(ChoiceModal("Filters", groups), group_chosen)

    def action_toggle_preview(self) -> None:
        """
            `p`: show or hide the preview pane.

            Returns
            ----------
            None
                Nothing.
        """
        shown: bool = bool(self.query_one("#rules-preview").display)
        self.preview_forced = not shown
        self._layout()
        self._refresh_preview()

    def action_show_findings(self) -> None:
        """
            `h`: Findings filtered on the rule (shared filter in `session.extra`, ui/04).

            Returns
            ----------
            None
                Nothing.
        """
        rules_pane(self).show_findings()

    def action_clear_filters(self) -> None:
        """
            `x`: clear every filter.

            Returns
            ----------
            None
                Nothing.
        """
        self.filters = {"search": "", "category": "all", **{name: values[0] for name, values in FILTERS.items()}}
        search: Input = self.query_one("#rules-search", Input)
        with search.prevent(Input.Changed):
            search.value = ""
        for name in ("category", *FILTERS):
            select: Select[str] = self.query_one(f"#rules-filter-{name}", Select)
            with select.prevent(Select.Changed):
                select.value = self.filters[name]
        self._rebuild_tree()
        self.changes_changed()
        self._layout()

    def action_focus_search(self) -> None:
        """
            `/`: focus the search.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#rules-search", Input).focus()

    def action_sort(self) -> None:
        """
            `s`: next sort key.

            Returns
            ----------
            None
                Nothing.
        """
        self.sort_key = SORT_KEYS[(SORT_KEYS.index(self.sort_key) + 1) % len(SORT_KEYS)]
        self._rebuild_tree()

    def action_reverse_sort(self) -> None:
        """
            `S`: reverse the sort.

            Returns
            ----------
            None
                Nothing.
        """
        self.sort_reverse = not self.sort_reverse
        self._rebuild_tree()

    def ruleset_refusal(self) -> str | None:
        """
            Why `[rulesets]` cannot be written now, None when it can.

            Returns
            ----------
            str | None
                The reason.
        """
        pane: Any = rules_pane(self)
        refusal: str | None = pane.write_refusal()
        if refusal is not None:
            return refusal
        if self.app.session.root is None and self.app.session.config_file is None:  # type: ignore[attr-defined]
            return "Open a project first."
        if len(pane.changes):
            return f"Save or revert the {len(pane.changes)} pending rule changes first (Ctrl+S, u)."
        return None

    def action_ruleset(self) -> None:
        """
            `L`: the Ruleset action of the cursor node (ui/06 section 2, plan 22 SET-13): on a package or ruleset node,
            choose the set of its language, then `[rulesets] <language> = <set>` is written after a diff preview.

            Returns
            ----------
            None
                Nothing.
        """
        model: RulesModel | None = rules_pane(self).model
        ref: NodeRef | None = self.cursor_ref()
        if model is None or ref is None:
            return
        key: str = ref.category if ref.kind == "category" else (model.rules[ref.rule_id].group_keys[1] if ref.rule_id in model.rules and len(model.rules[ref.rule_id].group_keys) > 1 else "")
        if not node_languages(model, key):
            self.app.toast("Put the cursor on a package or a ruleset: their language gets the set.", "warning")  # type: ignore[attr-defined]
            return
        self.choose_ruleset(key)

    def choose_ruleset(self, key: str) -> None:
        """
            Ask the language (a package with several) then its set, and propose `[rulesets] <language> = <set>`
            through the Configuration save path (validation, diff, write); the default set writes an empty value.

            Parameters
            ----------
            key : str
                Package (`jccs`) or qualified set (`jccs:linux`) of the node.

            Returns
            ----------
            None
                Nothing.
        """
        refusal: str | None = self.ruleset_refusal()
        if refusal is not None:
            self.app.toast(refusal, "warning")  # type: ignore[attr-defined]
            return
        model: RulesModel | None = rules_pane(self).model
        if model is None:
            return
        languages: tuple[str, ...] = node_languages(model, key)

        def language_chosen(language: str | None) -> None:
            if language is None or model is None:
                return
            choices: list[tuple[str, str]] = ruleset_choices(model, language)
            current: str = next((qualified for qualified, info in model.rulesets.items() if info.language == language and info.selected), choices[0][0])
            preferred: str = key if key in model.rulesets and model.rulesets[key].language == language else current
            self.app.push_screen(ChoiceModal(f"Ruleset of {language}", choices, preferred), lambda chosen: chosen and self.write_ruleset(language, chosen))
        if len(languages) == 1:
            language_chosen(languages[0])
        else:
            self.app.push_screen(ChoiceModal("Language", [(language, language) for language in languages], languages[0]), language_chosen)

    def write_ruleset(self, language: str, qualified: str) -> None:
        """
            Propose `[rulesets] <language> = <set>` to the Configuration save path: the bare set name when no other
            package has a set of that name for the language, else the qualified name; empty for the default set.

            Parameters
            ----------
            language : str
                Language.
            qualified : str
                Chosen set (`jccs:linux`).

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.tabs.project.configuration import ConfigurationView

        model: RulesModel | None = rules_pane(self).model
        if model is None:
            return
        value: str = ruleset_value(model, language, qualified)
        session: Any = self.app.session  # type: ignore[attr-defined]
        path, scope = self.app.backend.project.config_path(session.root, session.config_file)  # type: ignore[attr-defined]
        if path is None:
            return
        flag: str | None = next((item for item in session.rulesets if (item.partition("=")[0] if "=" in item else
                                                                     next((info.language for info in model.rulesets.values() if item in (info.name, info.qualified)), "")) == language), None)

        def saved() -> None:
            if flag is not None:
                self.app.toast(f"[rulesets] {language} saved; this session keeps --ruleset {flag} until jccs ui is started without it.", "warning")  # type: ignore[attr-defined]
        def propose() -> None:
            configuration: Any = self.app.pane("project").query_one(ConfigurationView)  # type: ignore[attr-defined]
            configuration.propose_change(path, scope, f"Ruleset of {language}", lambda draft: draft.set_value("rulesets", language, value),
                                         title=f"[rulesets] {language} = {value or '(default set)'}", after=saved)
        self.app.when_pane_ready("project", propose)  # type: ignore[attr-defined]

    def action_copy_command(self) -> None:
        """
            `y`: copy the equivalent `jccs rule` command of the filters.

            Returns
            ----------
            None
                Nothing.
        """
        command: str | None = self._equivalent_command()
        if command is None:
            self.app.toast("Only Search and Category have a jccs rule equivalent.", "warning")  # type: ignore[attr-defined]
            return
        self.app.copy(command.split("   ")[0], "the command")  # type: ignore[attr-defined]
