import re
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, run_check
from sources.analysis.project import ProjectContext, build_project_context
from sources.configs.project import ProjectConfig
from sources.diagnostics.model import Diagnostic
from sources.engine.plan import build_plan
from sources.engine.runner import run_plan
from sources.rules.catalog import RuleCatalog
from sources.rules.loader import load_rule_text
from sources.rules.primitives.generic import WALK_MEMO_KEY, _group_by_kind, node_contexts, node_label, nodes_of_kinds, walk_nodes
from sources.rules.primitives.text import _bytes_pattern
from tests.JT.helpers import suite_exit_code
from tests.JT.LANG.demo_addon.addon import ADDON as DEMO


def _run(checks: str, files: dict[str, bytes], applies_to: str = "c, h", arguments: str = "") -> list[Diagnostic]:
    """
        Run a one-rule catalog made of the given checks on an in-memory project.

        Parameters
        ----------
        checks : str
            `[check:*]` sections.
        files : dict[str, bytes]
            Project files.
        applies_to : str
            File kinds of the rule.
        arguments : str
            `[argument:*]` sections.

        Returns
        ----------
        list[Diagnostic]
            Diagnostics of the rule.
    """
    text: str = f"[rule]\nschema = 5\nid = demo/sample\nseverity = minor\napplies_to = {applies_to}\n{arguments}{checks}"
    rule = load_rule_text(text, "demo", "sample")
    plan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/sample",))
    result = run_plan(plan, build_project_context(files))
    return [diagnostic for diagnostic in result.diagnostics if diagnostic.rule_id == "project:demo/sample"]


def _keys(diagnostics: list[Diagnostic]) -> list[str]:
    """
        "path:line:column:check" of diagnostics.

        Parameters
        ----------
        diagnostics : list[Diagnostic]
            The diagnostics.

        Returns
        ----------
        list[str]
            The keys, in report order.
    """
    return [f"{item.location.path}:{item.location.line}:{item.location.column}:{item.check_id}" for item in diagnostics]


# ---------------------------------------------------------------------------
# Text primitives
# ---------------------------------------------------------------------------

def JT_text_regex_targets() -> None:
    """
        text_regex works on lines, decoded text and raw bytes.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {"a.c": b"int x;\r\nint  y;\n"}
    Assertion.eq(_keys(_run("[check:x]\nkind = text_regex\npattern = \\s{2}\n", files)), ["a.c:2:4:x"], "line mode")
    Assertion.eq(_keys(_run("[check:x]\nkind = text_regex\non = bytes\npattern = \\r\n", files)), ["a.c:1:7:x"], "bytes mode")
    Assertion.eq(_keys(_run("[check:x]\nkind = text_regex\non = text\npattern = ;\\r?\\nint\n", files)), ["a.c:1:6:x"], "text mode across lines")


def JT_text_regex_require() -> None:
    """
        A required pattern is reported where the anchor says when it is missing; empty files are skipped.

        Returns
        ----------
        None
            Nothing.
    """
    check: str = "[check:x]\nkind = text_regex\non = bytes\npattern = ^/\\*\nmode = require\nanchor = file_start\n"
    Assertion.eq(_keys(_run(check, {"a.c": b"int x;\n", "b.c": b"/* ok */\n", "e.c": b""})), ["a.c:1:1:x"], "invalid require result")


def JT_line_metric_measures() -> None:
    """
        line_metric counts visual columns (tabs expanded) or characters.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {"a.c": b"\tab\nabcde\n"}
    visual = _run("[check:x]\nkind = line_metric\ntab_width = 4\nmax = 5\n", files)
    Assertion.eq(_keys(visual), ["a.c:1:3:x"], "tab not expanded")
    Assertion.eq((visual[0].data["value"], visual[0].data["limit"]), (6, 5), "invalid value and limit")
    Assertion.eq(_keys(_run("[check:x]\nkind = line_metric\nmeasure = characters\nmax = 4\n", files)), ["a.c:2:5:x"], "character measure")


def JT_blank_lines_regions() -> None:
    """
        blank_lines counts leading, trailing and between-function blank lines; comments do not count.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {"a.c": b"\n\nint a(void)\n{\n}\n/* doc */\nint b(void)\n{\n}\n\n\n"}
    Assertion.eq(_keys(_run("[check:x]\nkind = blank_lines\nregion = file_start\nmax = 0\n", files)), ["a.c:1:1:x"], "leading")
    Assertion.eq(_keys(_run("[check:x]\nkind = blank_lines\nregion = file_end\nmax = 1\n", files)), ["a.c:11:1:x"], "trailing")
    between = _run("[check:x]\nkind = blank_lines\nregion = between:function_definition\nexact = 1\n", files)
    Assertion.eq(_keys(between), ["a.c:7:1:x"], "between functions")
    Assertion.eq(between[0].data["value"], 0, "comment counted as blank")


# ---------------------------------------------------------------------------
# Token and syntax primitives
# ---------------------------------------------------------------------------

def JT_token_forbid_contexts() -> None:
    """
        token_forbid skips strings and comments by default, and honours where.context.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {"a.c": b"/* goto */\nint f(void)\n{\n    char *s = \"goto\";\n    goto end; // goto\nend:\n    return 0;\n}\n"}
    Assertion.eq(_keys(_run("[check:x]\nkind = token_forbid\nvalues = goto\n", files)), ["a.c:5:5:x"], "goto outside code reported")
    comments = _run("[check:x]\nkind = token_forbid\nkinds = comment\nwhere.context = function_body\n", files)
    Assertion.eq(_keys(comments), ["a.c:5:15:x"], "comment context")
    by_name = _run("[check:x]\nkind = token_forbid\nkinds = identifier\nwhere.name = ^en\n", files)
    Assertion.eq(_keys(by_name), ["a.c:5:10:x", "a.c:6:1:x"], "name filter")


def JT_node_metric_targets() -> None:
    """
        node_metric measures declarators (prototypes included), structs and files (with storage filters).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {
        "a.c": b"struct s { int a, b; char c; };\nint p(int a, int b, int c);\nstatic int f(void)\n{\n    return 0;\n}\nint g(void)\n{\n    return 1;\n}\n",
    }
    Assertion.eq(_keys(_run("[check:x]\nkind = node_metric\ntarget = function_declarator\nmeasure = named_parameters\nmax = 2\n", files)), ["a.c:2:5:x"], "declarators")
    Assertion.eq(_keys(_run("[check:x]\nkind = node_metric\ntarget = struct_definition\nmeasure = fields\nmax = 2\n", files)), ["a.c:1:1:x"], "fields")
    exported = _run("[check:x]\nkind = node_metric\ntarget = file\nmeasure = count:function_definition\nwhere.storage = not static\nmax = 0\n", files)
    Assertion.eq((_keys(exported), exported[0].data["value"]), (["a.c:1:1:x"], 1), "storage filter on counted nodes")


def JT_report_modes() -> None:
    """
        `report` keeps one finding per line or per file.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {"a.c": b"int a; int b;\nint c;\n"}
    check: str = "[check:x]\nkind = token_forbid\nvalues = int\n"
    Assertion.eq(len(_run(check, files)), 3, "each")
    Assertion.eq(len(_run(check + "report = once_per_line\n", files)), 2, "once_per_line")
    Assertion.eq(len(_run(check + "report = once_per_file\n", files)), 1, "once_per_file")


def JT_message_rendering() -> None:
    """
        Messages use the standard placeholders, finding data and rule arguments.

        Returns
        ----------
        None
            Nothing.
    """
    arguments: str = "[argument:limit_name]\ntype = str\ndefault = width\n"
    check: str = "[check:x]\nkind = line_metric\nmax = 3\nmessage = {code}/{check} {path}:{line} {value}>{limit} {limit_name}\n"
    diagnostics = _run(check, {"a.c": b"abcd\n"}, arguments=arguments)
    Assertion.eq(diagnostics[0].message, "project:demo/sample/x a.c:1 4>3 width", "invalid message")


# ---------------------------------------------------------------------------
# Review and project primitives
# ---------------------------------------------------------------------------

def JT_manual_review_items() -> None:
    """
        manual_review emits review items carrying the question.

        Returns
        ----------
        None
            Nothing.
    """
    check: str = "[check:x]\nkind = manual_review\ntarget = function_definition\ndetection = manual\nquestion = Is '{name}' fine?\n"
    items = _run(check, {"a.c": b"int f(void)\n{\n    return 0;\n}\n"})
    Assertion.eq(_keys(items), ["a.c:1:1:x"], "invalid review items")
    Assertion(items[0].review and items[0].is_manual, "review item not flagged")
    Assertion.eq(items[0].message, "project:demo/sample: Is 'f' fine?", "invalid question")


def JT_symbol_linkage_project_context() -> None:
    """
        symbol_linkage uses the project context: symbols used by another file are fine, exempt names too.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {
        "lib.c": b"int shared = 0;\nint local_only = 0;\nint used(void)\n{\n    return local_only;\n}\nint lonely(void)\n{\n    return 0;\n}\n",
        "main.c": b"int main(void)\n{\n    return used() + shared;\n}\n",
        "lib.h": b"int lonely(void);\n",
    }
    check: str = "[check:x]\nkind = symbol_linkage\nexempt = main\n"
    Assertion.eq(_keys(_run(check, files)), ["lib.c:2:5:x", "lib.c:7:5:x"], "invalid unused symbols")
    only_functions = _run("[check:x]\nkind = symbol_linkage\nsymbol_kinds = function\nexempt = main\n", files)
    Assertion.eq(_keys(only_functions), ["lib.c:7:5:x"], "symbol_kinds ignored")


# ---------------------------------------------------------------------------
# Shared walks and caches (plan 26)
# ---------------------------------------------------------------------------

class _FakeNode:
    """
        Node of a fake tree: only the generic `kind` and `children` of the `Node` protocol.

        Attributes
        ----------
        kind : str
            Node kind.
        name : str
            Name used by the assertions.
        lazy : bool
            Whether `children` gives an iterator instead of a list.
    """

    def __init__(self, kind: str, name: str, children: list["_FakeNode"] | None = None, lazy: bool = False) -> None:
        """
            Build a node.

            Parameters
            ----------
            kind : str
                Node kind.
            name : str
                Name used by the assertions.
            children : list[_FakeNode] | None
                Child nodes (None: a leaf).
            lazy : bool
                Whether `children` gives an iterator instead of a list.

            Returns
            ----------
            None
                Nothing.
        """
        self.kind: str = kind
        self.name: str = name
        self._children: list[_FakeNode] = children or []
        self.lazy: bool = lazy

    @property
    def children(self) -> Any:
        """
            Child nodes, as a list or as an iterator.

            Returns
            ----------
            Any
                The children.
        """
        return iter(self._children) if self.lazy else self._children


def _fake_tree(lazy: bool = False) -> _FakeNode:
    """
        Fake tree `a(file) [b(block) [d(leaf), e(block) [f(leaf)]], c(leaf)]`.

        Parameters
        ----------
        lazy : bool
            Whether every node gives its children as an iterator.

        Returns
        ----------
        _FakeNode
            The root.
    """
    f: _FakeNode = _FakeNode("leaf", "f", lazy=lazy)
    e: _FakeNode = _FakeNode("block", "e", [f], lazy=lazy)
    b: _FakeNode = _FakeNode("block", "b", [_FakeNode("leaf", "d", lazy=lazy), e], lazy=lazy)
    return _FakeNode("file", "a", [b, _FakeNode("leaf", "c", lazy=lazy)], lazy=lazy)


def _names(pairs: Iterator[tuple[Any, tuple[Any, ...]]]) -> list[tuple[str, str]]:
    """
        "node" and "ancestors" names of (node, ancestors) pairs of a fake tree.

        Parameters
        ----------
        pairs : Iterator[tuple[Any, tuple[Any, ...]]]
            The pairs.

        Returns
        ----------
        list[tuple[str, str]]
            (node name, ancestor names joined) pairs, in order.
    """
    return [(node.name, "".join(item.name for item in ancestors)) for node, ancestors in pairs]


def _filtered_walk(tree: Any, kinds: set[Any]) -> list[tuple[Any, tuple[Any, ...]]]:
    """
        `walk_nodes` filtered by kind: what `nodes_of_kinds` must give.

        Parameters
        ----------
        tree : Any
            Root node.
        kinds : set[Any]
            Wanted kinds.

        Returns
        ----------
        list[tuple[Any, tuple[Any, ...]]]
            (node, ancestors) pairs, in source order.
    """
    return [(node, ancestors) for node, ancestors in walk_nodes(tree) if node.kind in kinds]


def _same_pairs(found: list[tuple[Any, tuple[Any, ...]]], expected: list[tuple[Any, tuple[Any, ...]]]) -> bool:
    """
        Whether two lists of (node, ancestors) pairs hold the same node objects, in the same order.

        Parameters
        ----------
        found : list[tuple[Any, tuple[Any, ...]]]
            Pairs found.
        expected : list[tuple[Any, tuple[Any, ...]]]
            Pairs expected.

        Returns
        ----------
        bool
            True when nodes and ancestors are the same objects.
    """
    return len(found) == len(expected) and all(
        node is other and len(ancestors) == len(others) and all(x is y for x, y in zip(ancestors, others))
        for (node, ancestors), (other, others) in zip(found, expected)
    )


def JT_walk_nodes_ancestors() -> None:
    """
        `walk_nodes` gives every node depth first in source order with its ancestors from the root, whether the
        children are a list or an iterator; a leaf root gives itself only.

        Returns
        ----------
        None
            Nothing.
    """
    expected: list[tuple[str, str]] = [("a", ""), ("b", "a"), ("d", "ab"), ("e", "ab"), ("f", "abe"), ("c", "a")]
    Assertion.eq(_names(walk_nodes(_fake_tree())), expected, "invalid walk of a list tree")
    Assertion.eq(_names(walk_nodes(_fake_tree(lazy=True))), expected, "invalid walk of an iterator tree")
    Assertion.eq(_names(walk_nodes(_FakeNode("leaf", "x"))), [("x", "")], "invalid walk of a leaf")


def JT_group_by_kind_source_order() -> None:
    """
        `_group_by_kind` walks once and groups (position, node, ancestors) entries by kind, each in source order.

        Returns
        ----------
        None
            Nothing.
    """
    grouped = _group_by_kind(_fake_tree())
    Assertion.eq(sorted(grouped), ["block", "file", "leaf"], "invalid kinds")
    shape: dict[str, list[tuple[int, str, str]]] = {kind: [(position, node.name, "".join(item.name for item in ancestors)) for position, node, ancestors in entries] for kind, entries in grouped.items()}
    Assertion.eq(shape, {"file": [(0, "a", "")], "block": [(1, "b", "a"), (3, "e", "ab")], "leaf": [(2, "d", "ab"), (4, "f", "abe"), (5, "c", "a")]}, "invalid groups")
    Assertion(all(isinstance(entries, tuple) for entries in grouped.values()), "a group is not a tuple")


def JT_nodes_of_kinds_c_unit() -> None:
    """
        On a C unit (no `memo`), `nodes_of_kinds` gives what `walk_nodes` filtered by kind gives, for one kind, several
        kinds in any order and absent kinds; the walk is kept in one slot of the project memo, compared by tree
        identity, and replaced by the tree of the next unit.

        Returns
        ----------
        None
            Nothing.
    """
    code: bytes = b"int f(int a)\n{\n    while (a)\n        a--;\n    for (;;)\n        break;\n    return a;\n}\nint g(void)\n{\n    do {\n    } while (0);\n    return 0;\n}\n"
    project: ProjectContext = build_project_context({"a.c": code, "b.c": b"int h(void)\n{\n    return 1;\n}\n"})
    run: Any = SimpleNamespace(project=project)
    unit: Any = project.unit("a.c")
    kinds: list[Any] = sorted({node.kind for node, _ in walk_nodes(unit.tree)}, key=str)
    Assertion(len(kinds) > 3, "the C tree has too few kinds")
    for wanted in ([kinds[0]], kinds[:3], list(reversed(kinds[:3])), kinds, ["no_such_kind"], []):
        found: list[tuple[Any, tuple[Any, ...]]] = list(nodes_of_kinds(run, unit, wanted))
        Assertion(_same_pairs(found, _filtered_walk(unit.tree, set(wanted))), f"invalid nodes of {wanted}")
    slot: Any = project._memo.get(WALK_MEMO_KEY)
    Assertion(slot is not None and slot[0] is unit.tree, "walk not kept in the project memo")
    list(nodes_of_kinds(run, unit, kinds[:1]))
    Assertion(project._memo[WALK_MEMO_KEY][1] is slot[1], "walk of the same tree done again")
    other: Any = project.unit("b.c")
    found_other: list[tuple[Any, tuple[Any, ...]]] = list(nodes_of_kinds(run, other, kinds))
    Assertion(_same_pairs(found_other, _filtered_walk(other.tree, set(kinds))), "invalid nodes of the second unit")
    Assertion(project._memo[WALK_MEMO_KEY][0] is other.tree, "slot not replaced by the next tree")
    again: list[tuple[Any, tuple[Any, ...]]] = list(nodes_of_kinds(run, unit, kinds))
    Assertion(_same_pairs(again, _filtered_walk(unit.tree, set(kinds))), "stale walk given for the first unit")


def JT_nodes_of_kinds_fake_unit() -> None:
    """
        On a fake unit, the walk is kept in the unit's `memo` dict when it has one (the project memo stays
        untouched), in the project memo otherwise, and done each time when neither has a memo; the nodes are the
        same in every case.

        Returns
        ----------
        None
            Nothing.
    """
    tree: _FakeNode = _fake_tree()
    project_memo: dict[str, Any] = {}
    run: Any = SimpleNamespace(project=SimpleNamespace(_memo=project_memo))
    with_memo: Any = SimpleNamespace(tree=tree, memo={})
    Assertion.eq(_names(nodes_of_kinds(run, with_memo, ["leaf"])), [("d", "ab"), ("f", "abe"), ("c", "a")], "one kind")
    Assertion.eq(_names(nodes_of_kinds(run, with_memo, ["leaf", "block"])), [("b", "a"), ("d", "ab"), ("e", "ab"), ("f", "abe"), ("c", "a")], "two kinds")
    Assertion.eq(_names(nodes_of_kinds(run, with_memo, ("block", "file", "missing"))), [("a", ""), ("b", "a"), ("e", "ab")], "kinds with a missing one")
    grouped: Any = with_memo.memo.get(WALK_MEMO_KEY)
    Assertion(grouped is not None and WALK_MEMO_KEY not in project_memo, "walk not kept in the unit memo only")
    list(nodes_of_kinds(run, with_memo, ["leaf"]))
    Assertion(with_memo.memo[WALK_MEMO_KEY] is grouped, "walk of the unit done again")
    without_memo: Any = SimpleNamespace(tree=tree)
    Assertion.eq(_names(nodes_of_kinds(run, without_memo, ["block"])), [("b", "a"), ("e", "ab")], "unit without memo")
    Assertion(project_memo[WALK_MEMO_KEY][0] is tree, "walk not kept in the project memo")
    not_a_dict: Any = SimpleNamespace(tree=_fake_tree(lazy=True), memo=None)
    bare_run: Any = SimpleNamespace(project=SimpleNamespace())
    Assertion.eq(_names(nodes_of_kinds(bare_run, not_a_dict, ["leaf", "file"])), [("a", ""), ("d", "ab"), ("f", "abe"), ("c", "a")], "no memo at all")
    Assertion.eq(_names(nodes_of_kinds(bare_run, not_a_dict, [])), [], "no kind")


def JT_manual_review_generic_walk() -> None:
    """
        `manual_review` on an addon language (generic walk by kind) gives one review item per function, in source
        order, with its question, run after run; the C path is unchanged.

        Returns
        ----------
        None
            Nothing.
    """
    review: str = "demo:demo/review/functions"
    files: dict[str, str] = {"a.demo": "fn first(a)\n    print a\nend\nfn second(b)\n    while b\n    end\nend\n", "b.demo": "fn third()\nend\n"}
    for _ in range(2):
        result: CheckResult = run_check(files, addons=(DEMO,), only=(review,))
        Assertion.eq(result.codes, (f"a.demo:1:{review}", f"a.demo:4:{review}", f"b.demo:1:{review}"), "invalid review items")
        Assertion.eq([item.message.split(": ", 1)[1] for item in result.diagnostics], ["Does first do one thing?", "Does second do one thing?", "Does third do one thing?"], "invalid questions")
        Assertion(all(item.review for item in result.diagnostics), "not review items")
    check: str = "[check:x]\nkind = manual_review\ntarget = function_definition\ndetection = manual\nquestion = Is '{name}' fine?\n"
    items: list[Diagnostic] = _run(check, {"a.c": b"int f(void)\n{\n    return 0;\n}\nstatic int g(void)\n{\n    return 1;\n}\n"})
    Assertion.eq(_keys(items), ["a.c:1:1:x", "a.c:5:1:x"], "invalid C review items")


def JT_text_regex_bytes_pattern_cache() -> None:
    """
        `_bytes_pattern` compiles a bytes pattern once per pattern and flags, without `re.UNICODE`; `text_regex` with
        `on = bytes` gives the same findings run after run.

        Returns
        ----------
        None
            Nothing.
    """
    first: re.Pattern[bytes] = _bytes_pattern("\\r$", re.UNICODE)
    Assertion(_bytes_pattern("\\r$", re.UNICODE) is first, "pattern compiled twice")
    Assertion(_bytes_pattern("\\r$", re.UNICODE | re.IGNORECASE) is not first, "flags ignored by the cache")
    Assertion(_bytes_pattern("\\n", re.UNICODE) is not first, "pattern ignored by the cache")
    Assertion.eq(first.pattern, b"\\r$", "invalid bytes pattern")
    Assertion(not first.flags & re.UNICODE, "re.UNICODE kept")
    Assertion.eq(_bytes_pattern("\udcff", 0).pattern, b"\xff", "surrogateescape not used")
    Assertion.eq(_bytes_pattern("é", re.UNICODE).pattern, "é".encode(), "invalid UTF-8 pattern")
    files: dict[str, bytes] = {"a.c": b"int x;\r\nint y;\r\n", "b.c": b"int z;\r\n"}
    check: str = "[check:x]\nkind = text_regex\non = bytes\npattern = \\r\n"
    expected: list[str] = ["a.c:1:7:x", "a.c:2:7:x", "b.c:1:7:x"]
    Assertion.eq(_keys(_run(check, files)), expected, "invalid bytes findings")
    Assertion.eq(_keys(_run(check, files)), expected, "bytes findings changed on a second run")


# ---------------------------------------------------------------------------
# Generic selection: field and size filters, positional contexts (3.4.0)
# ---------------------------------------------------------------------------

# Custom rule of the `demo` language run by `_demo_codes`: one `{kind}` check with `{body}` lines.
DEMO_RULE: str = "[rule]\nschema = 5\nid = team/ask\nlanguage = demo\nseverity = info\n[check:x]\nkind = {kind}\n{body}\n"

# A demo file: a function `f` of 9 lines with an unknown call, a known call, a loop and a nested function `g`.
DEMO_FILE: str = "fn f(a)\n    call g\n    call f\n    print a\n    while a\n        print a\n        call h\n    end\nend\nfn g()\nend\n"


def _demo_codes(kind: str, body: str) -> list[str]:
    """
        Run a custom rule of the `demo` language on DEMO_FILE and give "line:column" of its diagnostics.

        Parameters
        ----------
        kind : str
            Primitive of the check.
        body : str
            Other lines of the check.

        Returns
        ----------
        list[str]
            "line:column" of each diagnostic, in report order.
    """
    files: dict[str, str] = {"a.demo": DEMO_FILE, ".JCCS/rules/team/ask.ini": DEMO_RULE.format(kind=kind, body=body)}
    result: CheckResult = run_check(files, addons=(DEMO,), only=("project:team/ask",))
    return [f"{item.location.line}:{item.location.column}" for item in result.diagnostics]


def _review(body: str) -> list[str]:
    """
        `_demo_codes` of a `manual_review` check.

        Parameters
        ----------
        body : str
            Target and `where.*` lines.

        Returns
        ----------
        list[str]
            "line:column" of each review item.
    """
    return _demo_codes("manual_review", "detection = manual\n" + body)


def JT_where_field_filters() -> None:
    """
        `where.field.<name>` keeps the nodes whose field, written as text, is one of the values: booleans
        (`true`, `false`), strings as written, `none` for a missing field, several values for any of them; several
        fields must all match.

        Returns
        ----------
        None
            Nothing.
    """
    every: list[str] = ["2:5", "3:5", "4:5", "6:9", "7:9"]
    Assertion.eq(_review("target = statement\n"), every, "no filter")
    Assertion.eq(_review("target = statement\nwhere.field.unknown_call = true\n"), ["7:9"], "boolean true")
    Assertion.eq(_review("target = statement\nwhere.field.unknown_call = false\n"), ["2:5", "3:5", "4:5", "6:9"], "boolean false")
    Assertion.eq(_review("target = statement\nwhere.field.verb = print\n"), ["4:5", "6:9"], "string")
    Assertion.eq(_review("target = statement\nwhere.field.verb = Print\n"), [], "string compared as written")
    Assertion.eq(_review("target = statement\nwhere.field.verb = print, call\n"), every, "several values")
    Assertion.eq(_review("target = statement\nwhere.field.verb = call\nwhere.field.unknown_call = false\n"), ["2:5", "3:5"], "several fields")
    Assertion.eq(_review("target = statement\nwhere.field.missing = none\n"), every, "missing field is none")
    Assertion.eq(_review("target = statement\nwhere.field.verb = none\n"), [], "present field is not none")
    Assertion.eq(_demo_codes("node_forbid", "node = statement\nwhere.field.verb = call\n"), ["2:5", "3:5", "7:9"], "node_forbid")


def JT_where_min_lines() -> None:
    """
        `where.min_lines` keeps the nodes that span at least that many lines, for `manual_review`, `node_forbid` and
        the counted nodes of `node_metric`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_review("target = function_definition\n"), ["1:1", "10:1"], "no filter")
    Assertion.eq(_review("target = function_definition\nwhere.min_lines = 9\n"), ["1:1"], "nine lines")
    Assertion.eq(_review("target = function_definition\nwhere.min_lines = 2\n"), ["1:1", "10:1"], "two lines")
    Assertion.eq(_review("target = function_definition\nwhere.min_lines = 10\n"), [], "ten lines")
    Assertion.eq(_demo_codes("node_forbid", "node = loop\nwhere.min_lines = 4\n"), ["5:5"], "node_forbid")
    Assertion.eq(_demo_codes("node_forbid", "node = loop\nwhere.min_lines = 5\n"), [], "node_forbid too short")
    Assertion.eq(_demo_codes("node_metric", "target = function\nmeasure = lines\nmax = 1\nwhere.min_lines = 3\n"), ["1:1"], "node_metric items")


def JT_where_positional_contexts() -> None:
    """
        A unit with a `node_contexts(node)` method gives positional contexts (`in_loop` of the demo unit) that
        `where.context` and `where.not_context` select, in union with the contexts of the ancestor kinds
        (`function`); without the method, only the ancestor kinds count.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_review("target = statement\nwhere.context = in_loop\n"), ["6:9", "7:9"], "positional context")
    Assertion.eq(_review("target = statement\nwhere.not_context = in_loop\n"), ["2:5", "3:5", "4:5"], "positional not_context")
    Assertion.eq(_review("target = statement\nwhere.context = function\n"), ["2:5", "3:5", "4:5", "6:9", "7:9"], "ancestor context")
    Assertion.eq(_demo_codes("node_metric", "target = function\nmeasure = count:statement\nmax = 1\nwhere.context = in_loop\n"), ["1:1"], "node_metric counted nodes")
    tree: Any = SimpleNamespace(kind="function", children=[])
    vocabulary: Any = DEMO.languages[0].frontend.resolve().vocabulary
    node: Any = SimpleNamespace(kind="statement")
    Assertion.eq(node_contexts((tree,), vocabulary), frozenset({"function"}), "ancestor kinds only")
    Assertion.eq(node_contexts((tree,), vocabulary, SimpleNamespace(), node), frozenset({"function"}), "unit without the method")
    unit: Any = SimpleNamespace(node_contexts=lambda item: frozenset({"in_loop"}) if item is node else frozenset())
    Assertion.eq(node_contexts((tree,), vocabulary, unit, node), frozenset({"function", "in_loop"}), "union with the unit contexts")


def JT_where_filters_c_unchanged() -> None:
    """
        On C, the selection is unchanged without the new keys, and `where.field.<name>` / `where.min_lines` filter the
        C nodes the same way (enumeration and string fields, lines).

        Returns
        ----------
        None
            Nothing.
    """
    code: bytes = b"int f(void)\n{\n    return 0;\n}\nstatic char g(void)\n{\n    return 1;\n}\nint h(void) { return 2; }\n"
    check: str = "[check:x]\nkind = manual_review\ntarget = function_definition\ndetection = manual\n"
    Assertion.eq(_keys(_run(check, {"a.c": code})), ["a.c:1:1:x", "a.c:5:1:x", "a.c:9:1:x"], "no filter")
    Assertion.eq(_keys(_run(check + "where.storage = static\n", {"a.c": code})), ["a.c:5:1:x"], "storage")
    Assertion.eq(_keys(_run(check + "where.field.return_type = int\n", {"a.c": code})), ["a.c:1:1:x", "a.c:9:1:x"], "string field")
    Assertion.eq(_keys(_run(check + "where.min_lines = 2\n", {"a.c": code})), ["a.c:1:1:x", "a.c:5:1:x"], "min_lines")
    forbid: str = "[check:x]\nkind = node_forbid\nnode = return_statement\nwhere.context = function_body\n"
    Assertion.eq(len(_run(forbid, {"a.c": code})), 3, "C contexts")


def JT_manual_review_label() -> None:
    """
        On an addon language, `{name}` of `manual_review` is the name of the node, else its source text on one line,
        cut at 40 characters with `...`; `node_label` reads the pattern a node binds (`binding`) before the node.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "a.demo": "fn f(a)\n    call   g\n    print " + "a" * 50 + "\nend\n",
        ".JCCS/rules/team/ask.ini": DEMO_RULE.format(kind="manual_review", body="detection = manual\ntarget = statement\nquestion = <{name}>"),
    }
    result: CheckResult = run_check(files, addons=(DEMO,), only=("project:team/ask",))
    long: str = ("print " + "a" * 50)[:37] + "..."
    Assertion.eq([item.message.split(": ", 1)[1] for item in result.diagnostics], ["<call g>", f"<{long}>"], "labels")
    Assertion.eq(len(long), 40, "label length")
    token: Any = SimpleNamespace(offset=6, text="{a, b}")
    pattern: Any = SimpleNamespace(first=token, last=token, fields={})
    unit: Any = SimpleNamespace(source=SimpleNamespace(text="const {a, b} = x;"))
    declarator: Any = SimpleNamespace(first=token, last=SimpleNamespace(offset=15, text="x"), fields={"binding": pattern})
    Assertion.eq(node_label(unit, declarator), "{a, b}", "pattern label")
    Assertion.eq(node_label(unit, SimpleNamespace(first=None, last=None, fields={})), "<anonymous>", "no text")
    Assertion.eq(node_label(unit, SimpleNamespace(first=None, last=None, fields={"name": "named"})), "named", "name first")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/rules/primitives/.
JTT_JCCS_RULES_Primitives: JarTest = JarTest()
JTT_JCCS_RULES_Primitives.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Primitives.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Primitives))
