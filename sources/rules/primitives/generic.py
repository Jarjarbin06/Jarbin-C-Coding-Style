from collections.abc import Iterable, Iterator, Mapping, Sequence
from itertools import repeat
from operator import itemgetter
from typing import Any

from sources.constants import TOKEN_KIND_CONTEXTS
from sources.languages.frontend import Vocabulary
from sources.rules.primitives.base import CheckRun, Finding


# Key of the walk of a unit's tree grouped by node kind, in the unit's `memo` or in the project memo (`nodes_by_kind`).
WALK_MEMO_KEY: str = "generic:nodes_by_kind"

# A walked node: (position in the walk, node, ancestors from the root to the parent).
WalkEntry = tuple[int, Any, tuple[Any, ...]]

# Fields of an unnamed node whose node is the part a label shows (a destructuring pattern), tried in this order.
LABEL_FIELDS: tuple[str, ...] = ("binding", "pattern", "target")

# Longest label made from the source text of an unnamed node; a longer text is cut and ends with LABEL_ELLIPSIS.
LABEL_MAX_LENGTH: int = 40

# End of a label cut at LABEL_MAX_LENGTH.
LABEL_ELLIPSIS: str = "..."

# Label of an unnamed node whose source text cannot be read.
ANONYMOUS_LABEL: str = "<anonymous>"


def expand_nodes(vocabulary: Vocabulary, names: Iterable[str]) -> frozenset[str]:
    """
        Node kinds of a language that some names stand for (kinds or common kinds, `Vocabulary.node_kinds_of`).

        Parameters
        ----------
        vocabulary : Vocabulary
            Vocabulary of the language.
        names : Iterable[str]
            Node kinds or common kinds.

        Returns
        ----------
        frozenset[str]
            The node kinds.
    """
    return frozenset().union(*(vocabulary.node_kinds_of(str(name)) for name in names))


def expand_tokens(vocabulary: Vocabulary, names: Iterable[str]) -> frozenset[str]:
    """
        Token kinds of a language that some names stand for (kinds or common kinds, `Vocabulary.token_kinds_of`).

        Parameters
        ----------
        vocabulary : Vocabulary
            Vocabulary of the language.
        names : Iterable[str]
            Token kinds or common kinds.

        Returns
        ----------
        frozenset[str]
            The token kinds.
    """
    return frozenset().union(*(vocabulary.token_kinds_of(str(name)) for name in names))


def walk_nodes(root: Any) -> Iterator[tuple[Any, tuple[Any, ...]]]:
    """
        Every node of a tree in source order (depth first), with its ancestors, through the generic `Node` protocol
        (`children`) only. The ancestors tuple of a node is built once and shared by all its children; a leaf builds
        none (plan 26, SPEED-01).

        Parameters
        ----------
        root : Any
            Root node.

        Returns
        ----------
        Iterator[tuple[Any, tuple[Any, ...]]]
            (node, ancestors from the root to the parent) pairs.
    """
    stack: list[tuple[Any, tuple[Any, ...]]] = [(root, ())]
    while stack:
        node, ancestors = stack.pop()
        yield node, ancestors
        children: Any = node.children
        if not children:
            continue
        if not isinstance(children, Sequence):
            children = tuple(children)
        stack.extend(zip(reversed(children), repeat((*ancestors, node))))


def _group_by_kind(root: Any) -> Mapping[str, tuple[WalkEntry, ...]]:
    """
        One walk of a tree (`walk_nodes`), grouped by node kind.

        Parameters
        ----------
        root : Any
            Root node.

        Returns
        ----------
        Mapping[str, tuple[WalkEntry, ...]]
            (position, node, ancestors) entries by node kind, each in source order.
    """
    grouped: dict[str, list[WalkEntry]] = {}
    for position, (node, ancestors) in enumerate(walk_nodes(root)):
        entries: list[WalkEntry] | None = grouped.get(node.kind)
        if entries is None:
            grouped[node.kind] = [(position, node, ancestors)]
        else:
            entries.append((position, node, ancestors))
    return {kind: tuple(entries) for kind, entries in grouped.items()}


def nodes_of_kinds(run: CheckRun, unit: Any, kinds: Iterable[str]) -> Iterator[tuple[Any, tuple[Any, ...]]]:
    """
        Nodes of some kinds of a unit's tree, with their ancestors, in source order: what `walk_nodes(unit.tree)`
        filtered by kind gives. The tree is walked once per unit and shared by every check of the run (plan 26,
        SPEED-01): in the unit's own `memo` dict when it has one (it lives and dies with the unit), else in a single
        slot of the project memo that keeps the last tree walked (checks run file by file).

        Parameters
        ----------
        run : CheckRun
            The check run.
        unit : Any
            The unit; its `tree` is walked.
        kinds : Iterable[str]
            Wanted node kinds.

        Returns
        ----------
        Iterator[tuple[Any, tuple[Any, ...]]]
            (node, ancestors from the root to the parent) pairs.
    """
    tree: Any = unit.tree
    grouped: Mapping[str, tuple[WalkEntry, ...]] | None = None
    memo: Any = getattr(unit, "memo", None)
    project_memo: Any = getattr(run.project, "_memo", None)
    if isinstance(memo, dict):
        grouped = memo.get(WALK_MEMO_KEY)
        if grouped is None:
            grouped = memo[WALK_MEMO_KEY] = _group_by_kind(tree)
    elif isinstance(project_memo, dict):
        slot: tuple[Any, Mapping[str, tuple[WalkEntry, ...]]] | None = project_memo.get(WALK_MEMO_KEY)
        if slot is not None and slot[0] is tree:
            grouped = slot[1]
        else:
            grouped = _group_by_kind(tree)
            project_memo[WALK_MEMO_KEY] = (tree, grouped)
    else:
        grouped = _group_by_kind(tree)
    found: list[tuple[WalkEntry, ...]] = [grouped[kind] for kind in kinds if kind in grouped]
    if len(found) == 1:
        for _, node, ancestors in found[0]:
            yield node, ancestors
        return
    for _, node, ancestors in sorted((entry for entries in found for entry in entries), key=itemgetter(0)):
        yield node, ancestors


def node_name(node: Any) -> str | None:
    """
        Name of a generic node: its `name` attribute, else its `name` field (a string, or a token whose text is the
        name), else its `name_token` field.

        Parameters
        ----------
        node : Any
            The node.

        Returns
        ----------
        str | None
            The name, or None for an unnamed node.
    """
    name: Any = getattr(node, "name", None)
    if isinstance(name, str):
        return name
    for key in ("name", "name_token"):
        value: Any = node.fields.get(key)
        if isinstance(value, str):
            return value
        if isinstance(getattr(value, "text", None), str):
            return value.text
    return None


def node_text(text: str, node: Any) -> str | None:
    """
        Source text of a generic node, from the offset of its first token to the end of its last token.

        Parameters
        ----------
        text : str
            Text of the file of the node.
        node : Any
            The node.

        Returns
        ----------
        str | None
            The text, or None when the tokens give no offsets.
    """
    first: Any = getattr(node, "first", None)
    last: Any = getattr(node, "last", None)
    start: Any = getattr(first, "offset", None)
    end: Any = getattr(last, "offset", None)
    if not isinstance(start, int) or not isinstance(end, int) or not isinstance(getattr(last, "text", None), str):
        return None
    return text[start:end + len(last.text)]


def node_label(unit: Any, node: Any) -> str:
    """
        Readable label of a generic node: its name (`node_name`), else the source text of the pattern it binds (its
        first LABEL_FIELDS field that holds a node, such as the `{a, b}` of `const {a, b} = x`) or of the node itself,
        on one line and cut at LABEL_MAX_LENGTH characters, else ANONYMOUS_LABEL.

        Parameters
        ----------
        unit : Any
            Unit of the node (its `source.text` is read).
        node : Any
            The node.

        Returns
        ----------
        str
            The label.
    """
    name: str | None = node_name(node)
    if name:
        return name
    shown: Any = next((value for key in LABEL_FIELDS if hasattr(value := node.fields.get(key), "fields")), node)
    source: Any = getattr(getattr(unit, "source", None), "text", None)
    text: str | None = node_text(source, shown) if isinstance(source, str) else None
    label: str = " ".join(text.split()) if text else ""
    if not label:
        return ANONYMOUS_LABEL
    return label if len(label) <= LABEL_MAX_LENGTH else label[:LABEL_MAX_LENGTH - len(LABEL_ELLIPSIS)] + LABEL_ELLIPSIS


def name_token(node: Any) -> Any:
    """
        Token holding the name of a generic node (`name_token` field, or a `name` field that is a token).

        Parameters
        ----------
        node : Any
            The node.

        Returns
        ----------
        Any
            The token, or None.
    """
    for key in ("name_token", "name"):
        value: Any = node.fields.get(key)
        if isinstance(getattr(value, "text", None), str) and isinstance(getattr(value, "line", None), int):
            return value
    return None


def token_contexts(token: Any, vocabulary: Vocabulary) -> frozenset[str]:
    """
        Code contexts of a generic token: `comment` and `string` from its kind (through the common token kinds), plus
        the contexts the token declares itself in a `contexts` attribute.

        Parameters
        ----------
        token : Any
            The token.
        vocabulary : Vocabulary
            Vocabulary of its language.

        Returns
        ----------
        frozenset[str]
            The contexts.
    """
    contexts: set[str] = {context for context in TOKEN_KIND_CONTEXTS if token.kind in vocabulary.token_kinds_of(context)}
    declared: Any = getattr(token, "contexts", None)
    if isinstance(declared, Iterable) and not isinstance(declared, str):
        contexts.update(str(item) for item in declared)
    return frozenset(contexts)


def node_contexts(ancestors: tuple[Any, ...], vocabulary: Vocabulary, unit: Any = None, node: Any = None) -> frozenset[str]:
    """
        Code contexts of a generic node: the kinds of its ancestors (and the common kinds aliased to them) that the
        vocabulary lists as contexts, plus the positional contexts its unit gives when the unit has a
        `node_contexts(node)` method (a context that no ancestor kind names, such as `condition`).

        Parameters
        ----------
        ancestors : tuple[Any, ...]
            Ancestors of the node.
        vocabulary : Vocabulary
            Vocabulary of its language.
        unit : Any
            Unit of the node, or None (no positional contexts).
        node : Any
            The node, or None (no positional contexts).

        Returns
        ----------
        frozenset[str]
            The contexts.
    """
    contexts: set[str] = set()
    for ancestor in ancestors:
        kind: str = str(ancestor.kind)
        if kind in vocabulary.contexts:
            contexts.add(kind)
        contexts.update(name for name, kinds in vocabulary.aliases.items() if kind in kinds and name in vocabulary.contexts)
    positional: Any = getattr(unit, "node_contexts", None) if node is not None else None
    if callable(positional):
        contexts.update(str(item) for item in positional(node))
    return frozenset(contexts)


def node_selected(run: CheckRun, unit: Any, vocabulary: Vocabulary, node: Any, ancestors: tuple[Any, ...]) -> bool:
    """
        Whether a generic node passes the `where.*` filters of a check (node kind, name, storage, fields, lines,
        context). The contexts are computed only when `where.context` or `where.not_context` is set.

        Parameters
        ----------
        run : CheckRun
            The check run.
        unit : Any
            Unit of the node (its optional `node_contexts(node)` method gives positional contexts).
        vocabulary : Vocabulary
            Vocabulary of the node's language.
        node : Any
            The node.
        ancestors : tuple[Any, ...]
            Its ancestors.

        Returns
        ----------
        bool
            True when the node is selected.
    """
    selection = run.selection
    if selection.nodes and node.kind not in expand_nodes(vocabulary, selection.nodes):
        return False
    if not selection.name_matches(node_name(node)):
        return False
    if not selection.storage_matches(frozenset(node.fields.get("storage", frozenset()))):
        return False
    if selection.fields and not selection.fields_match(node.fields):
        return False
    if not selection.lines_match(node.line, node.end_line):
        return False
    if not selection.filters_contexts:
        return True
    return selection.contexts_match(node_contexts(ancestors, vocabulary, unit, node), frozenset())  # type: ignore[arg-type]


def node_finding(path: str, node: Any, **values: Any) -> Finding:
    """
        Finding located on a whole generic node.

        Parameters
        ----------
        path : str
            File of the node.
        node : Any
            The node.
        **values : Any
            Other Finding fields.

        Returns
        ----------
        Finding
            The finding (`node_key` is the node).
    """
    values.setdefault("name", node_name(node))
    return Finding(path, node.line, node.column, node.end_line, node.end_column, node_key=id(node), **values)
