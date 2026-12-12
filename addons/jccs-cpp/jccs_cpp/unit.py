"""
    Analysis of one C++ file (plan 24, section 5.6, hook `analyse`): lex with the standard of the project, parse with the
    hints, place the comment and directive nodes in the tree, and compute the code contexts of tokens and nodes in one
    walk. The analysis never raises: an internal failure gives a tree with one error node (`fallback` set).
"""
from bisect import bisect_right
from collections.abc import Callable, Iterable, Sequence
from typing import Any, TypeVar

from jccs_api.analysis import SourceFile
from jccs_cpp.constants import EXPRESSION_KINDS, INCLUDE_DIRECTIVES
from jccs_cpp.lexer import CppToken, tokenize
from jccs_cpp.nodes import CppNode
from jccs_cpp.parser import parse


__all__ = ["CppUnit", "analyse_source", "directive_nodes", "project_memo", "unit_memo"]


# Contexts that mean "inside something": a token outside all of them is at file scope.
SCOPED_CONTEXTS: frozenset[str] = frozenset({"namespace_scope", "class_body", "function_body", "lambda_body"})

# Node kinds whose children receive no comment or directive (they are placed in the enclosing statement).
NO_EXTRA_KINDS: frozenset[str] = EXPRESSION_KINDS | {"lambda", "declarator", "initializer", "parameter", "attribute"}


class CppUnit:
    """
        Analysis of one C++ file: lossless tokens, syntax tree, error regions and code contexts.

        Attributes
        ----------
        source : SourceFile
            The file.
        tokens : tuple[CppToken, ...]
            Lossless token stream.
        tree : CppNode
            Root `file` node.
        standard : int
            C++ standard the file was analysed with.
        errors : tuple[CppNode, ...]
            Error nodes, in source order.
        confidence : str
            `full` without error node, else `partial`.
        error_regions : tuple[tuple[int, int], ...]
            (start, end) character offsets of the error nodes.
        fallback : str
            Reason of an internal failure of the parser ("" when the parse went through).
        memo : dict[str, Any]
            Models derived from the unit, built once and shared by every check of the run (`unit_memo`, plan 26
            SPEED-01); JCCS empties it when it releases the unit after its file is checked.
    """

    __slots__ = ("source", "tokens", "tree", "standard", "errors", "confidence", "error_regions", "fallback", "_spans", "_owners",
                 "_token_contexts", "memo")

    def __init__(self, source: SourceFile, tokens: tuple[CppToken, ...], tree: CppNode, standard: int, fallback: str = "") -> None:
        """
            Build the unit and its context spans.

            Parameters
            ----------
            source : SourceFile
                The file.
            tokens : tuple[CppToken, ...]
                Its tokens.
            tree : CppNode
                Its tree, comments and directives placed.
            standard : int
                The C++ standard used.
            fallback : str
                Reason of an internal parser failure, or "".

            Returns
            ----------
            None
                Nothing.
        """
        self.source: SourceFile = source
        self.tokens: tuple[CppToken, ...] = tokens
        self.tree: CppNode = tree
        self.standard: int = standard
        self.fallback: str = fallback
        self.errors: tuple[CppNode, ...] = tuple(node for node in tree.walk() if node.kind == "error")
        self.confidence: str = "partial" if self.errors else "full"
        self.error_regions: tuple[tuple[int, int], ...] = tuple((node.start_offset, node.end_offset) for node in self.errors)
        self._spans: list[tuple[int, int, str]] = []
        self._owners: dict[int, list[tuple[int, int, str]]] = {}
        self._token_contexts: list[frozenset[str]] | None = None
        self.memo: dict[str, Any] = {}
        self._collect_spans()

    @property
    def significant(self) -> tuple[CppToken, ...]:
        """
            Tokens the parser reads: no trivia, no line splice, no directive line.

            Returns
            ----------
            tuple[CppToken, ...]
                The tokens.
        """
        return tuple(token for token in self.tokens if token.is_significant)

    def _span(self, owner: CppNode, start: int, end: int, context: str) -> None:
        """
            Record that the offsets [start, end) of a node are in a context.

            Parameters
            ----------
            owner : CppNode
                Node that creates the context.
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
            self._spans.append((start, end, context))
            self._owners.setdefault(id(owner), []).append((start, end, context))

    def _collect_spans(self) -> None:
        """
            Context spans of the structural nodes (one walk over the tree).

            Returns
            ----------
            None
                Nothing.
        """
        for node in self.tree.walk():
            kind: str = node.kind
            fields: dict[str, Any] = node.fields
            if kind == "function_definition":
                body: Any = fields.get("body")
                if isinstance(body, CppNode):
                    self._span(node, node.start_offset, body.start_offset, "function_header")
                    self._span(node, body.start_offset, body.end_offset, "function_body")
            elif kind == "function_declaration":
                self._span(node, node.start_offset, node.end_offset, "function_header")
            elif kind == "lambda":
                body = fields.get("body")
                if isinstance(body, CppNode):
                    self._span(node, body.start_offset, body.end_offset, "lambda_body")
            elif kind in ("class_definition", "namespace_definition"):
                opening: Any = fields.get("open")
                closing: Any = fields.get("close")
                if isinstance(opening, CppToken):
                    end: int = closing.end_offset if isinstance(closing, CppToken) else node.end_offset
                    self._span(node, opening.offset, end, "class_body" if kind == "class_definition" else "namespace_scope")
            elif kind == "template_declaration":
                header_end: Any = fields.get("header_end")
                if isinstance(header_end, CppToken):
                    self._span(node, node.start_offset, header_end.end_offset, "template_header")
            elif kind in ("if", "while_statement", "switch", "do_statement", "for_statement", "range_for_statement"):
                opening = fields.get("open_paren")
                closing = fields.get("close_paren")
                if isinstance(opening, CppToken) and isinstance(closing, CppToken):
                    self._span(node, opening.offset, closing.end_offset, "control_header")
                    if kind in ("for_statement", "range_for_statement"):
                        self._span(node, opening.offset, closing.end_offset, "for_header")
                condition: Any = fields.get("condition")
                if isinstance(condition, CppNode):
                    self._span(node, condition.start_offset, condition.end_offset, "condition")
            elif kind in ("initializer", "member_initializer"):
                self._span(node, node.start_offset, node.end_offset, "initializer")
            elif kind == "attribute":
                self._span(node, node.start_offset, node.end_offset, "attribute")
        self._spans.sort()

    def _all_token_contexts(self) -> list[frozenset[str]]:
        """
            Structural contexts of every token, by a sweep over the sorted spans (computed once, on first use).

            Returns
            ----------
            list[frozenset[str]]
                Contexts by token index.
        """
        result: list[frozenset[str]] = []
        active: list[tuple[int, str]] = []
        span_index: int = 0
        current: frozenset[str] = frozenset({"file_scope"})
        changed: bool = False
        for token in self.tokens:
            offset: int = token.offset
            while span_index < len(self._spans) and self._spans[span_index][0] <= offset:
                active.append((self._spans[span_index][1], self._spans[span_index][2]))
                span_index += 1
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
        contexts: set[str] = {context for start, end, context in self._spans if start <= offset < end}
        if not contexts & SCOPED_CONTEXTS:
            contexts.add("file_scope")
        return frozenset(contexts)

    def token_contexts(self, token: CppToken) -> frozenset[str]:
        """
            Contexts of a token: its own (`comment`, `string`, `preprocessor`, `macro_body`) and the structural ones.

            Parameters
            ----------
            token : CppToken
                A token of this unit.

            Returns
            ----------
            frozenset[str]
                The contexts.
        """
        if self._token_contexts is None:
            self._token_contexts = self._all_token_contexts()
        structural: frozenset[str] = (self._token_contexts[token.index] if 0 <= token.index < len(self._token_contexts)
                                      else self.offset_contexts(token.offset))
        own: set[str] = set()
        if token.kind == "comment":
            own.add("comment")
        if token.kind in ("string", "char", "header_name"):
            own.add("string")
        if token.in_directive:
            own.add("preprocessor")
        if token.in_macro_body:
            own.add("macro_body")
        return structural | own if own else structural

    def node_contexts(self, node: CppNode) -> frozenset[str]:
        """
            Contexts a node lies in: the contexts created by its ancestors that hold its first token.

            Parameters
            ----------
            node : CppNode
                A node of this unit.

            Returns
            ----------
            frozenset[str]
                The contexts.
        """
        offset: int = node.start_offset
        contexts: set[str] = set()
        ancestor: CppNode | None = node.parent
        while ancestor is not None:
            for start, end, context in self._owners.get(id(ancestor), ()):
                if start <= offset < end:
                    contexts.add(context)
            ancestor = ancestor.parent
        if node.kind in ("directive", "include", "macro_definition"):
            contexts.add("preprocessor")
        elif node.kind == "comment":
            contexts.add("comment")
        elif node.kind in ("string", "char"):
            contexts.add("string")
        if not contexts & SCOPED_CONTEXTS:
            contexts.add("file_scope")
        return frozenset(contexts)

    def nodes(self, *kinds: str) -> list[CppNode]:
        """
            Nodes of some kinds, in source order.

            Parameters
            ----------
            *kinds : str
                Kinds kept (none: every node).

            Returns
            ----------
            list[CppNode]
                The nodes.
        """
        key: str = "nodes:" + ",".join(sorted(set(kinds)))
        found: tuple[CppNode, ...] = unit_memo(self, key, lambda: self._select(frozenset(kinds)))
        return list(found)

    def _select(self, wanted: frozenset[str]) -> tuple[CppNode, ...]:
        """
            Nodes of some kinds, in source order, picked from the memoised walk of the tree.

            Parameters
            ----------
            wanted : frozenset[str]
                Kinds kept (empty: every node).

            Returns
            ----------
            tuple[CppNode, ...]
                The nodes.
        """
        every: tuple[CppNode, ...] = unit_memo(self, "nodes:", lambda: tuple(self.tree.walk()))
        if not wanted:
            return every
        return tuple(node for node in every if node.kind in wanted)


def _line_tokens(tokens: Sequence[CppToken], index: int) -> int:
    """
        Index after the last token of the directive line that starts at an index (its newline excluded).

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Every token.
        index : int
            Index of the `directive` token.

        Returns
        ----------
        int
            Index of the newline that ends the line, or the number of tokens.
    """
    position: int = index + 1
    while position < len(tokens) and tokens[position].in_directive:
        position += 1
    return position


def directive_nodes(tokens: Sequence[CppToken]) -> list[CppNode]:
    """
        One node per preprocessor directive line: `include` (fields `name`, `target`, `angled`, `text`),
        `macro_definition` (fields `name`, `function_like`), or `directive` (fields `name`, `argument`).

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Every token of the file.

        Returns
        ----------
        list[CppNode]
            The nodes, in source order.
    """
    nodes: list[CppNode] = []
    for index, token in enumerate(tokens):
        if token.kind != "directive":
            continue
        end: int = _line_tokens(tokens, index)
        line: list[CppToken] = list(tokens[index:end])
        meaningful: list[CppToken] = [item for item in line if item.kind not in ("whitespace", "line_splice")]
        last: CppToken = meaningful[-1] if meaningful else token
        name: str = token.text.lstrip("#%:").strip()
        operands: list[CppToken] = [item for item in meaningful[1:] if item.kind != "comment"]
        if name in INCLUDE_DIRECTIVES:
            target_token: CppToken | None = operands[0] if operands else None
            text: str = target_token.text if target_token is not None else ""
            angled: bool = target_token is not None and target_token.kind == "header_name"
            target: str = text[1:-1] if len(text) >= 2 and text[0] in "<\"" and text[-1] in ">\"" else text
            nodes.append(CppNode("include", token, last, (), name=name, target=target, angled=angled, text=text))
        elif name == "define":
            macro: CppToken | None = operands[0] if operands else None
            function_like: bool = False
            if macro is not None:
                following: int = macro.index + 1
                function_like = following < len(tokens) and tokens[following].text == "(" and tokens[following].in_directive
            nodes.append(CppNode("macro_definition", token, last, (), name=macro.text if macro is not None else "", function_like=function_like,
                                 name_token=macro))
        else:
            argument: str = " ".join(item.text for item in operands)
            nodes.append(CppNode("directive", token, last, (), name=name, argument=argument))
    return nodes


def _place(tree: CppNode, extras: Iterable[CppNode]) -> None:
    """
        Put comment and directive nodes into the deepest node of the tree that holds them (expressions excluded), in
        source order among its children.

        Parameters
        ----------
        tree : CppNode
            The root.
        extras : Iterable[CppNode]
            Nodes to place.

        Returns
        ----------
        None
            Nothing.
    """
    starts: dict[int, list[int]] = {}
    pending: dict[int, tuple[CppNode, list[CppNode]]] = {}
    for extra in extras:
        offset: int = extra.start_offset
        holder: CppNode = tree
        while True:
            children: list[CppNode] = holder.children
            if not children:
                break
            keys: list[int] | None = starts.get(id(holder))
            if keys is None:
                keys = [child.start_offset for child in children]
                starts[id(holder)] = keys
            position: int = bisect_right(keys, offset) - 1
            if position < 0:
                break
            child: CppNode = children[position]
            if child.kind in NO_EXTRA_KINDS or not child.start_offset <= offset < child.end_offset:
                break
            holder = child
        pending.setdefault(id(holder), (holder, []))[1].append(extra)
    for holder, items in pending.values():
        for item in items:
            item.parent = holder
        holder.children = sorted([*holder.children, *items], key=lambda node: node.start_offset)


def _fallback_tree(tokens: Sequence[CppToken], reason: str) -> CppNode:
    """
        Tree of a file the parser failed on internally: one error node over its significant tokens.

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Every token.
        reason : str
            The failure.

        Returns
        ----------
        CppNode
            The `file` node.
    """
    significant: list[CppToken] = [token for token in tokens if token.is_significant]
    children: list[CppNode] = [CppNode("error", significant[0], significant[-1], (), reason=reason)] if significant else []
    return CppNode("file", tokens[0] if tokens else None, tokens[-1] if tokens else None, children)


def analyse_source(source: SourceFile, types: Iterable[str], templates: Iterable[str], standard: int,
                   tokens: tuple[CppToken, ...] | None = None) -> CppUnit:
    """
        Analyse one file. Never raises.

        Parameters
        ----------
        source : SourceFile
            The file.
        types : Iterable[str]
            Type names of the project.
        templates : Iterable[str]
            Template names of the project.
        standard : int
            C++ standard.
        tokens : tuple[CppToken, ...] | None
            Tokens of the text with this standard, when already lexed (None: lex it).

        Returns
        ----------
        CppUnit
            The unit.
    """
    if tokens is None:
        tokens = tokenize(source.text, standard)
    fallback: str = ""
    try:
        tree, _ = parse(tokens, types, templates, standard)
    except Exception as error:  # noqa: BLE001 - the frontend never raises (plan 20, section 4.1)
        fallback = f"{type(error).__name__}: {error}"
        tree = _fallback_tree(tokens, f"internal parser failure ({fallback})")
    extras: list[CppNode] = directive_nodes(tokens)
    extras.extend(CppNode("comment", token, token, (), text=token.text, style="line" if token.text.startswith("//") else "block",
                          terminated=token.terminated) for token in tokens if token.kind == "comment" and not token.in_directive)
    extras.sort(key=lambda node: node.start_offset)
    _place(tree, extras)
    return CppUnit(source, tokens, tree, standard, fallback)


# Value built by `unit_memo`.
Memoised = TypeVar("Memoised")


def unit_memo(unit: Any, key: str, build: Callable[[], Memoised]) -> Memoised:
    """
        Model derived from a unit, built on the first call and returned as is afterwards (plan 26, SPEED-01): every
        check of a run shares it. A unit without a memo gets a fresh model each time.

        Parameters
        ----------
        unit : Any
            The unit (`CppUnit`).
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
# at a time: a new run replaces the models of the previous one.
_PROJECT_MEMO: list[Any] = [None, {}]


def project_memo(view: Any, key: str, build: Callable[[], Memoised]) -> Memoised:
    """
        Model derived from the whole project (every C++ file or the cross-file index), built once per run and shared
        by every check and every file (plan 26, step 6). Built before the process pool forks, it is inherited by the
        workers; built in a worker, it is built once per worker instead of once per file.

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
