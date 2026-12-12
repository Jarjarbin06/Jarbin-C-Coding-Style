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


def node_contexts(ancestors: tuple[Any, ...], vocabulary: Vocabulary) -> frozenset[str]:
    """
        Code contexts of a generic node: the kinds of its ancestors (and the common kinds aliased to them) that the
        vocabulary lists as contexts.

        Parameters
        ----------
        ancestors : tuple[Any, ...]
            Ancestors of the node.
        vocabulary : Vocabulary
            Vocabulary of its language.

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
    return frozenset(contexts)


def node_selected(run: CheckRun, vocabulary: Vocabulary, node: Any, ancestors: tuple[Any, ...]) -> bool:
    """
        Whether a generic node passes the `where.*` filters of a check (node kind, name, storage, context).

        Parameters
        ----------
        run : CheckRun
            The check run.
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
    return selection.contexts_match(node_contexts(ancestors, vocabulary), frozenset())  # type: ignore[arg-type]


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
