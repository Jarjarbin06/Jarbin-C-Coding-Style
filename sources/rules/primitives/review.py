from collections.abc import Iterator

from sources.analysis.syntax import Node
from sources.enums import ArgumentType, Layer, NodeKind
from sources.languages.frontend import Vocabulary
from sources.rules.arguments import ArgumentSpec
from sources.rules.definition import CheckDefinition
from sources.rules.primitives import generic
from sources.rules.primitives.base import CheckRun, Finding, Primitive, node_finding


# Target of `manual_review` that asks one question per file, on every language (TEXT layer).
FILE_TARGET: str = "file"


def _typedef_name(node: Node) -> str:
    """
        Name of an anonymous struct/union: the first name declared with it (`typedef struct {...} point_t;`).

        Parameters
        ----------
        node : Node
            A struct or union specifier.

        Returns
        ----------
        str
            The name, or "<anonymous>".
    """
    parent: Node | None = node.parent
    if parent is not None and parent.kind in (NodeKind.TYPE_DEFINITION, NodeKind.DECLARATION, NodeKind.FIELD_DECLARATION):
        for item in parent.fields.get("declarators", ()):
            if item.name:
                return item.name
    return "<anonymous>"


class ManualReview(Primitive):
    """
        Emit one review item per target, carrying a question for the human reviewer. Review items never count
        toward failure (plan 03, RULE-13). It accepts every language (plan 21, section 4.2): target `file` needs the
        TEXT layer only; on a language other than C, the other targets are the node kinds of its vocabulary (and the
        common kinds aliased to them), which need the SYNTAX layer. There, `{name}` is the name of the node, else the
        source text of the pattern it binds or of the node, shortened (`generic.node_label`).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "manual_review".
    """

    kind = "manual_review"
    layer = Layer.SYNTAX
    languages = ("*",)
    parameters = (
        ArgumentSpec("question", ArgumentType.STR, default="Does this follow the rule?", description="Question shown to the reviewer; {name} is replaced by the item name."),
        ArgumentSpec("variadic_only", ArgumentType.BOOL, default=False, description="Only variadic functions (function targets)."),
    )
    targets = ("file", "function_definition", "function_declarator", "struct_definition")
    where_keys = frozenset({"name", "storage", "context", "not_context", "field", "min_lines"})
    data_keys = frozenset({"question"})
    default_message = "{code}: {question}"

    def required_layer(self, check: CheckDefinition) -> Layer:
        """
            TEXT for target `file`, SYNTAX for the node targets.

            Parameters
            ----------
            check : CheckDefinition
                The check.

            Returns
            ----------
            Layer
                The layer.
        """
        return Layer.TEXT if (check.selection.target or self.targets[0]) == FILE_TARGET else Layer.SYNTAX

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
        return (FILE_TARGET, *sorted(vocabulary.node_names - {FILE_TARGET}))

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
                The review items.
        """
        target: str = run.selection.target or self.targets[0]
        question: str = run.parameters["question"]
        if target == FILE_TARGET:
            for source in run.files:
                if run.selection.name_matches(source.path):
                    yield Finding(source.path, 1, 1, name=source.path, review=True, node_key=source.path, data={"question": question.replace("{name}", source.path)})
            return
        for unit in run.units():
            items: list[tuple[Node, frozenset[str]]]
            variadic_only: bool = run.parameters["variadic_only"]
            if target == "function_definition":
                items = [(function.node, function.storage) for function in unit.functions if function.variadic or not variadic_only]
            elif target == "function_declarator":
                items = [(function.declarator, function.storage) for function in unit.functions + unit.prototypes if function.variadic or not variadic_only]
            else:
                items = [(node, frozenset()) for node in unit.nodes(NodeKind.STRUCT_SPECIFIER, NodeKind.UNION_SPECIFIER) if node.fields["has_body"]]
            for node, storage in sorted(items, key=lambda pair: pair[0].start_offset):
                if run.node_selected(unit, node, storage):
                    name: str = node.name or _typedef_name(node)
                    yield node_finding(unit.path, node, review=True, data={"question": question.replace("{name}", name)})
        for language_unit, vocabulary in run.language_units():
            if language_unit.tree is None:
                continue
            kinds: frozenset[str] = vocabulary.node_kinds_of(target)
            for item, ancestors in generic.nodes_of_kinds(run, language_unit, kinds):
                if generic.node_selected(run, language_unit, vocabulary, item, ancestors):
                    label: str = generic.node_label(language_unit, item)
                    yield generic.node_finding(language_unit.source.path, item, review=True, data={"question": question.replace("{name}", label)})
