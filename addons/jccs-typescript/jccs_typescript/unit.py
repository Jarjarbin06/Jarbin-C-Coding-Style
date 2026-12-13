"""
    Analysis of one TypeScript file (plan 27, section 5.7, hook `analyse`): lex and parse with the kind of the file
    (`tsx` turns JSX on, `declaration` makes every declaration ambient), place the comment, JSDoc and directive nodes in
    the tree, and give the code contexts of tokens and nodes. The analysis never raises: an internal failure gives a
    tree with one error node (`fallback` set).

    Every model derived from a unit goes through `unit_memo` (plan 27, section 5.10): built once per file, shared by
    every check, released with the unit. `UnitMemo.clear`, which JCCS calls when it releases the unit, also cuts the
    parent links of the tree, so the unit is freed by reference counting, without the cyclic collector.
"""
from bisect import bisect_right
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

from jccs_api.analysis import SourceFile
from jccs_typescript.constants import CONFIDENCE_FULL, CONFIDENCE_PARTIAL, DECLARATION_KIND, SOURCE_KIND, TSX_KIND
from jccs_typescript.lexer import TsToken, tokenize
from jccs_typescript.nodes import EXPRESSION_KINDS, JSX_KINDS, TYPE_KINDS, TsNode
from jccs_typescript.parser import parse


__all__ = ["TypeScriptUnit", "UnitMemo", "analyse_source", "kind_of", "project_memo", "unit_memo"]


# Contexts that mean "inside something": a token outside all of them is at file scope.
SCOPED_CONTEXTS: frozenset[str] = frozenset({
    "module_body", "namespace_body", "class_body", "interface_body", "function_body", "arrow_body", "static_block",
})

# Node kinds whose children receive no comment node (it is placed in the enclosing statement or member).
NO_EXTRA_KINDS: frozenset[str] = EXPRESSION_KINDS | TYPE_KINDS | JSX_KINDS | {"parameter", "variable_declarator", "decorator", "binding_pattern"}

# Control statements whose parenthesised header is a `control_header` context.
CONTROL_KINDS: frozenset[str] = frozenset({
    "if", "while_statement", "do_statement", "switch", "for_statement", "for_in_statement", "for_of_statement", "with_statement",
})

# Function-like kinds and the context of their body.
BODY_CONTEXTS: dict[str, str] = {
    "function_declaration": "function_body", "function_expression": "function_body", "method_declaration": "function_body",
    "constructor": "function_body", "accessor": "function_body", "arrow_function": "arrow_body", "property_assignment": "function_body",
}

# Memo key of every node of the tree, in walk order.
NODES_KEY: str = "nodes:"

# Memo key of the context spans of the tree.
SPANS_KEY: str = "typescript:context_spans"

# Memo key of the structural contexts of every token.
TOKEN_CONTEXTS_KEY: str = "typescript:token_contexts"

# Memo key of the significant tokens.
SIGNIFICANT_KEY: str = "typescript:significant"


class UnitMemo(dict[str, Any]):
    """
        Memo of a `TypeScriptUnit` (`unit_memo`): a dict that also knows the tree of its unit. `clear`, which JCCS calls
        when it drops the unit once its file is checked (`ProjectContext.release`, plan 26 SPEED-04), also cuts the
        parent links of the tree: the nodes then hold no reference cycle and the unit is freed at once by reference
        counting.
        (dict)

        Attributes
        ----------
        tree : TsNode | None
            The `file` node of the unit (None until the unit is built, and after `clear`).
    """

    def __init__(self) -> None:
        """
            Create an empty memo.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self.tree: TsNode | None = None

    def clear(self) -> None:
        """
            Drop every model and cut the parent links of the tree (the unit is being released: nothing reads it
            again). The walk is a loop over an explicit stack.

            Returns
            ----------
            None
                Nothing.
        """
        super().clear()
        tree: TsNode | None = self.tree
        self.tree = None
        if tree is None:
            return
        pending: list[TsNode] = [tree]
        pop: Any = pending.pop
        extend: Any = pending.extend
        while pending:
            node: TsNode = pop()
            node.parent = None
            extend(node.children)


@dataclass(frozen=True, slots=True)
class TypeScriptUnit:
    """
        Analysis of one TypeScript file: lossless tokens, syntax tree, error regions and code contexts.
        (dataclass)

        Attributes
        ----------
        source : SourceFile
            The file.
        tokens : tuple[TsToken, ...]
            Lossless token stream (the tokens of the parse, rescans included).
        tree : TsNode
            Root `file` node.
        kind : str
            Kind of the file without the language: `source`, `declaration` or `tsx`.
        errors : tuple[TsNode, ...]
            Error nodes, in source order.
        fallback : str
            Reason of an internal failure of the parser ("" when the parse went through).
        memo : dict[str, Any]
            Models derived from the unit, built once and shared by every check of the run (`unit_memo`); a
            `UnitMemo`, whose `clear` also cuts the parent links of the tree. Not part of equality.
    """

    source: SourceFile
    tokens: tuple[TsToken, ...]
    tree: TsNode
    kind: str = SOURCE_KIND
    errors: tuple[TsNode, ...] = ()
    fallback: str = ""
    memo: dict[str, Any] = field(default_factory=UnitMemo, compare=False, repr=False)

    def __post_init__(self) -> None:
        """
            Give the memo the tree of the unit, for `UnitMemo.clear`.

            Returns
            ----------
            None
                Nothing.
        """
        if isinstance(self.memo, UnitMemo):
            self.memo.tree = self.tree

    @property
    def confidence(self) -> str:
        """
            `full` without error node, else `partial`.

            Returns
            ----------
            str
                The confidence.
        """
        return CONFIDENCE_PARTIAL if self.errors else CONFIDENCE_FULL

    @property
    def error_regions(self) -> tuple[tuple[int, int], ...]:
        """
            (start, end) character offsets of the error nodes.

            Returns
            ----------
            tuple[tuple[int, int], ...]
                The regions, in source order.
        """
        return tuple((node.start_offset, node.end_offset) for node in self.errors)

    @property
    def jsx(self) -> bool:
        """
            Whether JSX syntax was on (kind `tsx`).

            Returns
            ----------
            bool
                True for a TSX file.
        """
        return self.kind == TSX_KIND

    @property
    def significant(self) -> tuple[TsToken, ...]:
        """
            Tokens the parser reads: no trivia, no comment directive, no hashbang (memoised).

            Returns
            ----------
            tuple[TsToken, ...]
                The tokens.
        """
        return unit_memo(self, SIGNIFICANT_KEY, lambda: tuple(token for token in self.tokens if token.is_significant))

    def nodes(self, *kinds: str) -> tuple[TsNode, ...]:
        """
            Nodes of some kinds, in source order, picked from the memoised walk of the tree.

            Parameters
            ----------
            *kinds : str
                Kinds kept (none: every node).

            Returns
            ----------
            tuple[TsNode, ...]
                The nodes.
        """
        every: tuple[TsNode, ...] = unit_memo(self, NODES_KEY, lambda: tuple(self.tree.walk()))
        if not kinds:
            return every
        wanted: frozenset[str] = frozenset(kinds)
        key: str = NODES_KEY + ",".join(sorted(wanted))
        return unit_memo(self, key, lambda: tuple(node for node in every if node.kind in wanted))

    def _spans(self) -> tuple[list[tuple[int, int, str]], dict[int, list[tuple[int, int, str]]]]:
        """
            Context spans of the structural nodes, sorted, and the spans of each owner node (memoised).

            Returns
            ----------
            tuple[list[tuple[int, int, str]], dict[int, list[tuple[int, int, str]]]]
                (start, end, context) spans, and the spans by id of their node.
        """
        return unit_memo(self, SPANS_KEY, lambda: _collect_spans(self.nodes()))

    def offset_contexts(self, offset: int) -> frozenset[str]:
        """
            Structural contexts of a character offset.

            Parameters
            ----------
            offset : int
                0-based character offset.

            Returns
            ----------
            frozenset[str]
                The contexts (`file_scope`, `function_body`, `condition`...).
        """
        contexts: set[str] = {context for start, end, context in self._spans()[0] if start <= offset < end}
        if not contexts & SCOPED_CONTEXTS:
            contexts.add("file_scope")
        return frozenset(contexts)

    def token_contexts(self, token: TsToken) -> frozenset[str]:
        """
            Contexts of a token: its own (`comment`, `string`) and the structural ones.

            Parameters
            ----------
            token : TsToken
                A token of this unit.

            Returns
            ----------
            frozenset[str]
                The contexts.
        """
        every: list[frozenset[str]] = unit_memo(self, TOKEN_CONTEXTS_KEY, lambda: _token_contexts(self.tokens, self._spans()[0]))
        structural: frozenset[str] = every[token.index] if 0 <= token.index < len(every) else self.offset_contexts(token.offset)
        kind: str = token.kind
        if kind in ("comment", "jsdoc", "directive"):
            return structural | {"comment"}
        if kind == "string" or kind.startswith("template_"):
            return structural | {"string"}
        return structural

    def node_contexts(self, node: TsNode) -> frozenset[str]:
        """
            Contexts a node lies in: the contexts created by its ancestors that hold its first token.

            Parameters
            ----------
            node : TsNode
                A node of this unit.

            Returns
            ----------
            frozenset[str]
                The contexts.
        """
        owners: dict[int, list[tuple[int, int, str]]] = self._spans()[1]
        offset: int = node.start_offset
        contexts: set[str] = set()
        ancestor: TsNode | None = node.parent
        while ancestor is not None:
            for start, end, context in owners.get(id(ancestor), ()):
                if start <= offset < end:
                    contexts.add(context)
            ancestor = ancestor.parent
        if node.kind in ("comment", "jsdoc", "directive", "triple_slash_directive"):
            contexts.add("comment")
        elif node.kind in ("string", "template_literal"):
            contexts.add("string")
        if not contexts & SCOPED_CONTEXTS:
            contexts.add("file_scope")
        return frozenset(contexts)


def _collect_spans(nodes: Sequence[TsNode]) -> tuple[list[tuple[int, int, str]], dict[int, list[tuple[int, int, str]]]]:
    """
        Context spans of the structural nodes (plan 27, section 5.5), in one pass over the nodes.

        Parameters
        ----------
        nodes : Sequence[TsNode]
            Every node of the tree.

        Returns
        ----------
        tuple[list[tuple[int, int, str]], dict[int, list[tuple[int, int, str]]]]
            Sorted (start, end, context) spans, and the spans by id of their node.
    """
    spans: list[tuple[int, int, str]] = []
    owners: dict[int, list[tuple[int, int, str]]] = {}

    def add(owner: TsNode, start: int, end: int, context: str) -> None:
        """
            Record a span of a node.

            Parameters
            ----------
            owner : TsNode
                The node that creates the context.
            start : int
                First offset.
            end : int
                Offset after the last one.
            context : str
                The context.

            Returns
            ----------
            None
                Nothing.
        """
        if end > start:
            spans.append((start, end, context))
            owners.setdefault(id(owner), []).append((start, end, context))

    for node in nodes:
        kind: str = node.kind
        fields: Any = node.fields
        if kind in BODY_CONTEXTS:
            body: Any = fields.get("body")
            if isinstance(body, TsNode):
                add(node, node.start_offset, body.start_offset, "function_header")
                add(node, body.start_offset, body.end_offset, BODY_CONTEXTS[kind])
            elif kind != "property_assignment":
                add(node, node.start_offset, node.end_offset, "function_header")
        elif kind in ("class_declaration", "class_expression", "interface_declaration"):
            opening: Any = fields.get("open")
            if isinstance(opening, TsToken):
                add(node, opening.offset, node.end_offset, "class_body" if kind != "interface_declaration" else "interface_body")
        elif kind == "namespace_declaration":
            body = fields.get("body")
            if isinstance(body, TsNode):
                add(node, body.start_offset, body.end_offset, "module_body" if fields.get("string_name") or fields.get("global") else "namespace_body")
        elif kind == "static_block":
            body = fields.get("body")
            if isinstance(body, TsNode):
                add(node, body.start_offset, body.end_offset, "static_block")
        elif kind in CONTROL_KINDS:
            opening = fields.get("open_paren")
            closing: Any = fields.get("close_paren")
            if isinstance(opening, TsToken) and isinstance(closing, TsToken):
                add(node, opening.offset, closing.offset + 1, "control_header")
                if kind.startswith("for_"):
                    add(node, opening.offset, closing.offset + 1, "for_header")
            condition: Any = fields.get("condition")
            if isinstance(condition, TsNode):
                add(node, condition.start_offset, condition.end_offset, "condition")
        elif kind == "decorator":
            add(node, node.start_offset, node.end_offset, "decorator")
        elif kind in ("template_literal", "tagged_template", "template_literal_type"):
            add(node, node.start_offset, node.end_offset, "template")
        if kind in TYPE_KINDS:
            parent: TsNode | None = node.parent
            if parent is None or parent.kind not in TYPE_KINDS:
                add(node, node.start_offset, node.end_offset, "type_literal" if kind == "type_literal" else "type_annotation")
                if kind == "type_literal":
                    add(node, node.start_offset, node.end_offset, "type_annotation")
            elif kind == "type_literal":
                add(node, node.start_offset, node.end_offset, "type_literal")
        elif kind in JSX_KINDS:
            parent = node.parent
            if parent is None or parent.kind not in JSX_KINDS:
                add(node, node.start_offset, node.end_offset, "jsx")
        initializer: Any = fields.get("initializer") if fields else None
        if isinstance(initializer, TsNode):
            add(node, initializer.start_offset, initializer.end_offset, "initializer")
    spans.sort()
    return spans, owners


def _token_contexts(tokens: Sequence[TsToken], spans: list[tuple[int, int, str]]) -> list[frozenset[str]]:
    """
        Structural contexts of every token, by a sweep over the sorted spans.

        Parameters
        ----------
        tokens : Sequence[TsToken]
            Every token of the unit.
        spans : list[tuple[int, int, str]]
            Sorted context spans.

        Returns
        ----------
        list[frozenset[str]]
            Contexts by token index.
    """
    result: list[frozenset[str]] = []
    active: list[tuple[int, str]] = []
    position: int = 0
    current: frozenset[str] = frozenset({"file_scope"})
    changed: bool = False
    for token in tokens:
        offset: int = token.offset
        while position < len(spans) and spans[position][0] <= offset:
            active.append((spans[position][1], spans[position][2]))
            position += 1
            changed = True
        kept: list[tuple[int, str]] = [item for item in active if item[0] > offset]
        if len(kept) != len(active):
            active = kept
            changed = True
        if changed:
            contexts: set[str] = {context for _, context in active}
            if not contexts & SCOPED_CONTEXTS:
                contexts.add("file_scope")
            current = frozenset(contexts)
            changed = False
        result.append(current)
    return result


def _place(tree: TsNode, extras: Iterable[TsNode]) -> None:
    """
        Put comment, JSDoc and directive nodes into the deepest node of the tree that holds them (expressions, types
        and JSX excluded), in source order among its children.

        Parameters
        ----------
        tree : TsNode
            The root.
        extras : Iterable[TsNode]
            Nodes to place, in source order.

        Returns
        ----------
        None
            Nothing.
    """
    starts: dict[int, list[int]] = {}
    pending: dict[int, tuple[TsNode, list[TsNode]]] = {}
    for extra in extras:
        offset: int = extra.start_offset
        holder: TsNode = tree
        while True:
            children: tuple[TsNode, ...] = holder.children
            if not children:
                break
            keys: list[int] | None = starts.get(id(holder))
            if keys is None:
                keys = [child.start_offset for child in children]
                starts[id(holder)] = keys
            position: int = bisect_right(keys, offset) - 1
            if position < 0:
                break
            child: TsNode = children[position]
            if child.kind in NO_EXTRA_KINDS or not child.start_offset <= offset < child.end_offset:
                break
            holder = child
        pending.setdefault(id(holder), (holder, []))[1].append(extra)
    for holder, items in pending.values():
        for item in items:
            item.parent = holder
        holder.children = tuple(sorted((*holder.children, *items), key=lambda node: node.start_offset))


def _fallback_tokens(text: str) -> tuple[TsToken, ...]:
    """
        Tokens of a text the lexer itself failed on: one `unknown` token (lossless).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        tuple[TsToken, ...]
            The tokens.
    """
    if not text:
        return ()
    lines: list[str] = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return (TsToken("unknown", text, 0, 0, 1, 1, len(lines), len(lines[-1]) + 1),)


def kind_of(source: SourceFile) -> str:
    """
        Kind of a file without the language (`source`, `declaration`, `tsx`), from its qualified kind, else from its
        name.

        Parameters
        ----------
        source : SourceFile
            The file.

        Returns
        ----------
        str
            The kind.
    """
    qualified: str = source.kind or ""
    kind: str = qualified.split(":", 1)[1] if ":" in qualified else ""
    if kind in (SOURCE_KIND, DECLARATION_KIND, TSX_KIND):
        return kind
    name: str = source.path.rsplit("/", 1)[-1].lower()
    if name.endswith(".tsx"):
        return TSX_KIND
    if name.endswith((".d.ts", ".d.mts", ".d.cts")):
        return DECLARATION_KIND
    return SOURCE_KIND


def analyse_source(source: SourceFile, kind: str | None = None) -> TypeScriptUnit:
    """
        Analyse one file. Never raises.

        Parameters
        ----------
        source : SourceFile
            The file.
        kind : str | None
            `source`, `declaration` or `tsx` (None: from the file, `kind_of`).

        Returns
        ----------
        TypeScriptUnit
            The unit.
    """
    file_kind: str = kind if kind is not None else kind_of(source)
    text: str = source.text
    fallback: str = ""
    items: list[TsNode]
    tokens: tuple[TsToken, ...]
    try:
        items, tokens = parse(text, file_kind == TSX_KIND, file_kind == DECLARATION_KIND)
    except Exception as error:  # noqa: BLE001 - the frontend never raises (plan 20, section 4.1)
        fallback = f"{type(error).__name__}: {error}"
        try:
            tokens = tokenize(text)
        except Exception:  # noqa: BLE001 - the last resort keeps the text in one token
            tokens = _fallback_tokens(text)
        significant: list[TsToken] = [token for token in tokens if token.is_significant]
        items = [TsNode("error", significant[0], significant[-1], (), {"reason": f"internal parser failure ({fallback})"})] if significant else []
    tree: TsNode = TsNode("file", tokens[0] if tokens else None, tokens[-1] if tokens else None, tuple(items), {"kind": file_kind})
    extras: list[TsNode] = []
    for token in tokens:
        token_kind: str = token.kind
        if token_kind == "comment" or token_kind == "jsdoc":
            extras.append(TsNode(token_kind, token, token))
        elif token_kind == "directive":
            extras.append(TsNode("triple_slash_directive" if token.text.startswith("///") else "directive", token, token, (),
                                 {"directive": token.directive}))
    if extras:
        _place(tree, extras)
    every: tuple[TsNode, ...] = tuple(tree.walk())
    errors: tuple[TsNode, ...] = tuple(node for node in every if node.kind == "error")
    unit: TypeScriptUnit = TypeScriptUnit(source, tokens, tree, file_kind, errors, fallback)
    unit.memo[NODES_KEY] = every
    return unit


# Value built by `unit_memo`.
Memoised = TypeVar("Memoised")


def unit_memo(unit: Any, key: str, build: Callable[[], Memoised]) -> Memoised:
    """
        Model derived from a unit, built on the first call and returned as is afterwards (plan 26, SPEED-01): every
        check of a run shares it. A unit without a memo gets a fresh model each time.

        Parameters
        ----------
        unit : Any
            The unit (`TypeScriptUnit`).
        key : str
            Name of the model, unique per kind of model and its parameters.
        build : Callable[[], Memoised]
            Builds the model.

        Returns
        ----------
        Memoised
            The model.
    """
    memo: dict[str, Any] | None = getattr(unit, "memo", None)
    if memo is None:
        return build()
    if key not in memo:
        memo[key] = build()
    return memo[key]


# Project-wide models of the last project asked (`project_memo`): (holder of the project, models by key). One project
# at a time: a new run replaces the models of the previous one. It never holds a unit, a tree or tokens.
_PROJECT_MEMO: list[Any] = [None, {}]


def project_memo(view: Any, key: str, build: Callable[[], Memoised]) -> Memoised:
    """
        Model derived from the whole project (every TypeScript file or the cross-file index), built once per run and
        shared by every check and every file (plan 26, step 6). Built before the process pool forks, it is inherited by
        the workers; built in a worker, it is built once per worker instead of once per file.

        Parameters
        ----------
        view : Any
            The project view (`ProjectView`); the models live as long as its project context.
        key : str
            Name of the model, unique per kind of model and its parameters.
        build : Callable[[], Memoised]
            Builds the model.

        Returns
        ----------
        Memoised
            The model.
    """
    holder: Any = getattr(view, "context", view)
    if _PROJECT_MEMO[0] is not holder:
        _PROJECT_MEMO[0] = holder
        _PROJECT_MEMO[1] = {}
    models: dict[str, Any] = _PROJECT_MEMO[1]
    if key not in models:
        models[key] = build()
    return models[key]
