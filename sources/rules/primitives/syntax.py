import re
from collections.abc import Iterator, Mapping
from typing import Any

from sources.analysis.syntax import Node
from sources.analysis.unit import CUnit, FunctionInfo
from sources.enums import ArgumentType, Layer, NodeKind
from sources.languages.frontend import Vocabulary
from sources.rules.arguments import ArgumentSpec
from sources.rules.definition import CheckDefinition
from sources.rules.primitives import generic
from sources.rules.primitives.base import CheckRun, Finding, Primitive, node_finding, unknown_vocabulary


# Prefix of a `measure` that counts descendant nodes of a kind, e.g. "count:function_definition".
COUNT_MEASURE_PREFIX: str = "count:"

# Measures of `node_metric` that are not node counts, with the targets they apply to (None: every target).
NODE_MEASURES: dict[str, frozenset[str] | None] = {
    "body_lines": frozenset({"function_definition"}),
    "named_parameters": frozenset({"function_definition", "function_declarator"}),
    "fields": frozenset({"struct_definition"}),
    "lines": None,
}

# Form of the node kind of a `count:<node kind>` measure.
COUNT_KIND_PATTERN: re.Pattern[str] = re.compile(r"[a-z_][a-z0-9_]*")

# Target of `node_metric` that measures the whole file (its root node).
FILE_TARGET: str = "file"


def _over_limit(value: int, parameters: Mapping[str, Any]) -> int | None:
    """
        Compare a measure with the `max` and `min` parameters.

        Parameters
        ----------
        value : int
            The measure.
        parameters : Mapping[str, Any]
            Bound parameters.

        Returns
        ----------
        int | None
            The broken limit, or None.
    """
    if parameters.get("max") is not None and value > parameters["max"]:
        return parameters["max"]
    if parameters.get("min") is not None and value < parameters["min"]:
        return parameters["min"]
    return None


class NodeMetric(Primitive):
    """
        Measure syntax items (lines, function body lines, parameter count, struct fields, number of descendant nodes
        of a kind) and compare the measure with `max` / `min`. For `count:<node>` measures, `where.*` filters
        the counted nodes; otherwise it filters the measured items. It accepts every language whose frontend gives a
        syntax tree: on a language other than C, the targets and counted kinds are node kinds of its vocabulary (or
        common kinds aliased to them), read through the generic `Node` protocol.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "node_metric".
    """

    kind = "node_metric"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("measure", ArgumentType.STR, required=True, description="lines, body_lines, named_parameters, fields or count:<node kind>."),
        ArgumentSpec("max", ArgumentType.INT, minimum=0, description="Largest accepted measure."),
        ArgumentSpec("min", ArgumentType.INT, minimum=0, description="Smallest accepted measure."),
    )
    targets = ("function_definition", "function_declarator", "struct_definition", "file")
    where_keys = frozenset({"name", "storage", "node", "context", "not_context", "field", "min_lines"})
    default_message = "{code}: {value} is over the limit of {limit}"
    languages = ("*",)

    def validate(self, parameters: Mapping[str, Any], check: CheckDefinition) -> None:
        """
            Check the measure name and that a limit is given.

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound parameter values.
            check : CheckDefinition
                The check definition.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                Unknown measure, measure not available for the target, or no limit.
        """
        measure: str = parameters["measure"]
        target: str = check.selection.target or self.targets[0]
        applies: frozenset[str] | None = NODE_MEASURES.get(measure)
        if measure.startswith(COUNT_MEASURE_PREFIX):
            kind: str = measure[len(COUNT_MEASURE_PREFIX):]
            if COUNT_KIND_PATTERN.fullmatch(kind) is None:
                raise ValueError(f"unknown node kind '{kind}' in measure '{measure}'")
        elif measure not in NODE_MEASURES:
            raise ValueError(f"unknown measure '{measure}' (expected {', '.join(NODE_MEASURES)} or count:<node>)")
        elif applies is not None and target not in applies:
            raise ValueError(f"measure '{measure}' does not apply to target '{target}'")
        if parameters.get("max") is None and parameters.get("min") is None:
            raise ValueError("node_metric needs 'max', 'min' or both")

    def accepted_targets(self, vocabulary: Vocabulary | None) -> tuple[str, ...]:
        """
            `targets` for C; `file` and the node names of the vocabulary for another language.

            Parameters
            ----------
            vocabulary : Vocabulary | None
                Vocabulary of the rule's language (None for C).

            Returns
            ----------
            tuple[str, ...]
                The targets.
        """
        if vocabulary is None:
            return self.targets
        return (*sorted(vocabulary.node_names - {FILE_TARGET}), FILE_TARGET)

    def check_vocabulary(self, check: CheckDefinition, parameters: Mapping[str, Any], language: str, vocabulary: Vocabulary) -> None:
        """
            Also require the kind of a `count:<node kind>` measure to be a node name of the language.

            Parameters
            ----------
            check : CheckDefinition
                The check.
            parameters : Mapping[str, Any]
                Bound parameter values.
            language : str
                Language of the rule.
            vocabulary : Vocabulary
                Vocabulary of its frontend.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                A kind or a context is unknown to the language.
        """
        super().check_vocabulary(check, parameters, language, vocabulary)
        measure: str = parameters["measure"]
        if measure.startswith(COUNT_MEASURE_PREFIX) and measure[len(COUNT_MEASURE_PREFIX):] not in vocabulary.node_names:
            raise ValueError(f"unknown node kind '{measure[len(COUNT_MEASURE_PREFIX):]}' in measure '{measure}'")

    def _items(self, run: CheckRun, unit: CUnit, target: str, filtered: bool) -> Iterator[tuple[Node, Node, FunctionInfo | None]]:
        """
            Items measured in a file.

            Parameters
            ----------
            run : CheckRun
                The check run.
            unit : CUnit
                The file.
            target : str
                The target.
            filtered : bool
                Whether `where.*` filters the items (False for count measures).

            Returns
            ----------
            Iterator[tuple[Node, Node, FunctionInfo | None]]
                (item node, node to report on, function information when relevant).
        """
        if target == "file":
            yield unit.tree, unit.tree, None
            return
        if target in ("function_definition", "function_declarator"):
            functions: tuple[FunctionInfo, ...] = unit.functions if target == "function_definition" else unit.functions + unit.prototypes
            for function in sorted(functions, key=lambda info: info.declarator.start_offset):
                item: Node = function.node if target == "function_definition" else function.declarator
                if not filtered or run.node_selected(unit, item, function.storage):
                    yield item, item, function
            return
        for record in unit.nodes(NodeKind.STRUCT_SPECIFIER, NodeKind.UNION_SPECIFIER):
            if record.fields["has_body"] and (not filtered or run.node_selected(unit, record)):
                yield record, record, None

    def _measure(self, run: CheckRun, unit: CUnit, item: Node, function: FunctionInfo | None, measure: str) -> int:
        """
            Measure one item.

            Parameters
            ----------
            run : CheckRun
                The check run.
            unit : CUnit
                The file.
            item : Node
                The item.
            function : FunctionInfo | None
                Function information of the item, if any.
            measure : str
                The measure.

            Returns
            ----------
            int
                The measure.
        """
        if measure == "lines":
            return item.end_line - item.line + 1
        if measure == "body_lines":
            body: Node = item.fields["body"]
            return max(body.end_line - body.line - 1, 0)
        if measure == "named_parameters":
            return len(function.parameters) if function is not None else 0
        if measure == "fields":
            return sum(max(len(member.fields.get("declarators", ())), 1) for member in item.children if member.kind is NodeKind.FIELD_DECLARATION)
        kind: NodeKind = NodeKind(measure[len(COUNT_MEASURE_PREFIX):])
        nodes: list[Node] = unit.nodes(kind) if item.kind is NodeKind.TRANSLATION_UNIT else list(item.descendants(kind))
        return sum(1 for node in nodes if run.node_selected(unit, node))

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        target: str = run.selection.target or self.targets[0]
        measure: str = run.parameters["measure"]
        counting: bool = measure.startswith(COUNT_MEASURE_PREFIX)
        yield from self._generic(run, target, measure, counting)
        for unit in run.units():
            for item, located, function in self._items(run, unit, target, not counting):
                value: int = self._measure(run, unit, item, function, measure)
                limit: int | None = _over_limit(value, run.parameters)
                if limit is None:
                    continue
                if target == "file":
                    yield Finding(unit.path, 1, 1, value=value, limit=limit, node_key=unit.path)
                elif target == "function_declarator" and located.fields.get("name_token") is not None:
                    name_token = located.fields["name_token"]
                    yield Finding(unit.path, name_token.line, name_token.column, name_token.end_line, name_token.end_column, name=located.name, value=value, limit=limit, node_key=id(located))
                else:
                    yield node_finding(unit.path, located, value=value, limit=limit)

    def _generic_measure(self, run: CheckRun, unit: Any, vocabulary: Vocabulary, item: Any, measure: str) -> int:
        """
            Measure one item of a language other than C (generic `Node` protocol): `lines` (lines of the item),
            `body_lines` (lines strictly inside its `body` field node, else `lines`), `named_parameters` (its
            `parameter` nodes outside nested functions), `fields` (its direct `field_declaration` children) and
            `count:<kind>` (its selected descendants of that kind).

            Parameters
            ----------
            run : CheckRun
                The check run.
            unit : Any
                Unit of the item.
            vocabulary : Vocabulary
                Vocabulary of the language.
            item : Any
                The item node.
            measure : str
                The measure.

            Returns
            ----------
            int
                The measure.
        """
        if measure == "lines":
            return item.end_line - item.line + 1
        if measure == "body_lines":
            body: Any = item.fields.get("body")
            if body is not None and hasattr(body, "end_line"):
                return max(body.end_line - body.line - 1, 0)
            return item.end_line - item.line + 1
        if measure == "named_parameters":
            functions: frozenset[str] = vocabulary.node_kinds_of("function_definition") | vocabulary.node_kinds_of("function_declaration")
            parameters: frozenset[str] = vocabulary.node_kinds_of("parameter")
            return sum(1 for node, ancestors in generic.walk_nodes(item) if node.kind in parameters and not any(above.kind in functions for above in ancestors[1:]))
        if measure == "fields":
            return sum(1 for child in item.children if child.kind in vocabulary.node_kinds_of("field_declaration"))
        kinds: frozenset[str] = vocabulary.node_kinds_of(measure[len(COUNT_MEASURE_PREFIX):])
        return sum(1 for node, ancestors in generic.walk_nodes(item) if node is not item and node.kind in kinds and generic.node_selected(run, unit, vocabulary, node, ancestors))

    def _generic(self, run: CheckRun, target: str, measure: str, counting: bool) -> Iterator[Finding]:
        """
            The check on the files of a language other than C.

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.
            target : str
                The target.
            measure : str
                The measure.
            counting : bool
                Whether the measure is a `count:<kind>` (then `where.*` filters the counted nodes).

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        for unit, vocabulary in run.language_units():
            if unit.tree is None:
                continue
            path: str = unit.source.path
            if target == FILE_TARGET:
                items: list[Any] = [unit.tree]
            else:
                kinds: frozenset[str] = vocabulary.node_kinds_of(target)
                items = [node for node, ancestors in generic.nodes_of_kinds(run, unit, kinds) if counting or generic.node_selected(run, unit, vocabulary, node, ancestors)]
            for item in items:
                value: int = self._generic_measure(run, unit, vocabulary, item, measure)
                limit: int | None = _over_limit(value, run.parameters)
                if limit is None:
                    continue
                if target == FILE_TARGET:
                    yield Finding(path, 1, 1, value=value, limit=limit, node_key=path)
                else:
                    yield generic.node_finding(path, item, value=value, limit=limit)
