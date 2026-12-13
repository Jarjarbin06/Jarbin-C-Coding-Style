import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.enums import ArgumentType, Layer, NodeKind, TokenKind
from sources.languages.frontend import Vocabulary
from sources.rules.arguments import ArgumentSpec
from sources.rules.definition import CheckDefinition
from sources.rules.primitives import generic
from sources.rules.primitives.base import CheckRun, Finding, Primitive


# Classes of names checked by `naming` (each has a `case.<class>` parameter).
NAME_CLASSES: tuple[str, ...] = (
    "function", "variable", "constant", "parameter", "field", "tag", "typedef", "enumerator", "macro",
    "macro_parameter", "label", "file", "directory",
)


# Target of `naming` that checks file and directory names, on every language (REPOSITORY layer).
PATH_TARGET: str = "path_component"

# Name classes of a language other than C, with the common node kinds that declare them (plan 20, section 5.3).
GENERIC_NAME_CLASSES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("function", ("function_definition", "function_declaration")),
    ("parameter", ("parameter",)),
)

# Boundaries between the words of a name: underscores, digits, and lower-to-upper case changes.
WORD_SPLIT_PATTERN: re.Pattern[str] = re.compile(r"_+|(?<=[a-z0-9])(?=[A-Z])|\d+")


def name_words(name: str) -> list[str]:
    """
        Lower-cased words of a name (`get_value`, `getValue` and `GET_VALUE` all give ["get", "value"]).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        list[str]
            The words.
    """
    return [word.lower() for word in WORD_SPLIT_PATTERN.split(name) if word]


@dataclass(frozen=True, slots=True)
class NamedItem:
    """
        A declared name and where it is declared.
        (dataclass)

        Attributes
        ----------
        name : str
            The name.
        name_class : str
            Its class (see NAME_CLASSES).
        path : str
            File of the declaration.
        line : int
            1-based line.
        column : int
            1-based column.
    """

    name: str
    name_class: str
    path: str
    line: int
    column: int


def _token_item(token: Token | None, name_class: str, path: str) -> NamedItem | None:
    """
        Named item located on a token.

        Parameters
        ----------
        token : Token | None
            Name token.
        name_class : str
            Class of the name.
        path : str
            File.

        Returns
        ----------
        NamedItem | None
            The item, or None without token.
    """
    if token is None:
        return None
    return NamedItem(token.text, name_class, path, token.line, token.column)


def _declarator(node: Node) -> Node:
    """
        Declarator of a declarator or INIT_DECLARATOR node.

        Parameters
        ----------
        node : Node
            The node.

        Returns
        ----------
        Node
            The declarator.
    """
    return node.fields["declarator"] if node.kind is NodeKind.INIT_DECLARATOR else node


def _identifiers(unit: CUnit) -> Iterator[NamedItem | None]:
    """
        Every name declared in a C/H file, with its class.

        Parameters
        ----------
        unit : CUnit
            The file.

        Returns
        ----------
        Iterator[NamedItem | None]
            The items (None entries are skipped by the caller).
    """
    path: str = unit.path
    for function in unit.functions + unit.prototypes:
        yield _token_item(function.declarator.fields.get("name_token"), "function", path)
    constants: set[int] = {id(variable.node) for variable in unit.variables if variable.is_constant}
    for declaration in unit.nodes(NodeKind.DECLARATION):
        for item in declaration.fields.get("declarators", ()):
            declarator: Node = _declarator(item)
            if declarator.fields.get("declares_function"):
                continue
            yield _token_item(declarator.fields.get("name_token"), "constant" if id(item) in constants else "variable", path)
    for definition in unit.nodes(NodeKind.TYPE_DEFINITION):
        for item in definition.fields.get("declarators", ()):
            yield _token_item(_declarator(item).fields.get("name_token"), "typedef", path)
    for parameter in unit.nodes(NodeKind.PARAMETER):
        yield _token_item(parameter.fields.get("name_token"), "parameter", path)
    for field_declaration in unit.nodes(NodeKind.FIELD_DECLARATION):
        for item in field_declaration.fields.get("declarators", ()):
            yield _token_item(item.fields.get("name_token"), "field", path)
    for record in unit.nodes(NodeKind.STRUCT_SPECIFIER, NodeKind.UNION_SPECIFIER, NodeKind.ENUM_SPECIFIER):
        if record.fields.get("has_body"):
            yield _token_item(record.fields.get("name_token"), "tag", path)
    for enumerator in unit.nodes(NodeKind.ENUMERATOR):
        yield _token_item(enumerator.fields.get("name_token"), "enumerator", path)
    for label in unit.nodes(NodeKind.LABELED_STATEMENT):
        yield _token_item(label.fields.get("name_token"), "label", path)
    for macro in unit.macros:
        yield _token_item(macro.name_token, "macro", path)
        if macro.parameters:
            seen_open: bool = False
            for token in macro.directive.operand_tokens[1:]:
                if token.text == ")":
                    break
                if token.text == "(":
                    seen_open = True
                elif seen_open and token.kind is TokenKind.IDENTIFIER:
                    yield _token_item(token, "macro_parameter", path)


def declared_names(unit: CUnit) -> tuple[NamedItem, ...]:
    """
        Every name declared in a C/H file with its class, as the `naming` checks read them: the declarations a rename
        fix (`sources/fixers/rename.py`, plan 28 C12) must account for.

        Parameters
        ----------
        unit : CUnit
            The file.

        Returns
        ----------
        tuple[NamedItem, ...]
            The items, in the order of `_identifiers`.
    """
    return tuple(item for item in _identifiers(unit) if item is not None)


def _generic_identifiers(run: CheckRun, unit: Any, vocabulary: Vocabulary) -> Iterator[NamedItem]:
    """
        Names declared in a file of a language other than C: the nodes of the common kinds of GENERIC_NAME_CLASSES
        (functions and parameters), located on their name token when the node has one. The nodes come from the walk
        of the unit shared by the checks of the run (`generic.nodes_of_kinds`).

        Parameters
        ----------
        run : CheckRun
            The check run.
        unit : Any
            The unit.
        vocabulary : Vocabulary
            Vocabulary of its language.

        Returns
        ----------
        Iterator[NamedItem]
            The items.
    """
    if unit.tree is None:
        return
    classes: dict[str, str] = {kind: name_class for name_class, commons in GENERIC_NAME_CLASSES for common in commons for kind in vocabulary.node_kinds_of(common)}
    for node, _ in generic.nodes_of_kinds(run, unit, classes):
        name_class: str | None = classes.get(str(node.kind))
        name: str | None = generic.node_name(node) if name_class is not None else None
        if name_class is None or not name:
            continue
        token: Any = generic.name_token(node)
        located: Any = token if token is not None else node
        yield NamedItem(name, name_class, unit.source.path, located.line, located.column)


def _paths(run: CheckRun) -> Iterator[NamedItem]:
    """
        File names (without extension) and the directories that contain them, each directory once.

        Parameters
        ----------
        run : CheckRun
            The check run.

        Returns
        ----------
        Iterator[NamedItem]
            The items (located at 1:1 of the file).
    """
    seen: set[str] = set()
    for source in run.files:
        path: PurePosixPath = PurePosixPath(source.path)
        for index, part in enumerate(path.parts[:-1]):
            directory: str = "/".join(path.parts[:index + 1])
            if directory not in seen:
                seen.add(directory)
                yield NamedItem(part, "directory", source.path, 1, 1)
        yield NamedItem(path.stem if path.suffix else path.name, "file", source.path, 1, 1)


class Naming(Primitive):
    """
        Names of identifiers or paths. Target `path_component` accepts every language; target `identifier` accepts
        every language whose frontend gives a syntax tree (on a language other than C, the classes `function` and
        `parameter` only, from the common node kinds). Each class can be given a full-match regular expression
        (`case.<class>`); a word list can be required in the names of some classes (any word of the name, split on `_` and case
        changes, must be in `require_word`, e.g. a verb in function names) and a list of names can be forbidden
        (`forbid_names`, e.g. vague file names).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "naming".
    """

    kind = "naming"
    layer = Layer.SYNTAX
    parameters = (
        *(ArgumentSpec(f"case.{name_class}", ArgumentType.REGEX, description=f"Full-match pattern of {name_class} names.") for name_class in NAME_CLASSES),
        ArgumentSpec("require_word", ArgumentType.WORD_SET, description="Words; a name must contain one of them as an `_`-separated part."),
        ArgumentSpec("require_word_in", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=NAME_CLASSES, description="Classes where require_word applies."),
        ArgumentSpec("forbid_names", ArgumentType.WORD_SET, description="Forbidden whole names."),
        ArgumentSpec("forbid_names_in", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=NAME_CLASSES, description="Classes where forbid_names applies."),
        ArgumentSpec("exempt", ArgumentType.LIST, default=(), description="Names never checked."),
    )
    targets = ("identifier", "path_component")
    where_keys = frozenset({"name"})
    data_keys = frozenset({"class", "expected"})
    default_message = "{code}: invalid {class} name '{name}'"
    languages = ("*",)

    def required_layer(self, check: CheckDefinition) -> Layer:
        """
            REPOSITORY for target `path_component`, SYNTAX for `identifier`.

            Parameters
            ----------
            check : CheckDefinition
                The check.

            Returns
            ----------
            Layer
                The layer.
        """
        return Layer.REPOSITORY if (check.selection.target or self.targets[0]) == PATH_TARGET else Layer.SYNTAX

    def _problem(self, item: NamedItem, parameters: dict[str, Any]) -> str | None:
        """
            What is wrong with a name.

            Parameters
            ----------
            item : NamedItem
                The name.
            parameters : dict[str, Any]
                Bound parameters.

            Returns
            ----------
            str | None
                Description of the expected form, or None when the name is fine.
        """
        pattern: re.Pattern[str] | None = parameters.get(f"case.{item.name_class}")
        if pattern is not None and pattern.fullmatch(item.name) is None:
            return f"matching {pattern.pattern}"
        words: frozenset[str] | None = parameters.get("require_word")
        if words and item.name_class in parameters["require_word_in"]:
            if not any(part in words for part in name_words(item.name)):
                return "containing a word of the list"
        forbidden: frozenset[str] | None = parameters.get("forbid_names")
        if forbidden and item.name_class in parameters["forbid_names_in"] and item.name.lower() in forbidden:
            return "more explicit"
        return None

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
        parameters: dict[str, Any] = dict(run.parameters)
        exempt: frozenset[str] = frozenset(parameters["exempt"])
        items: list[NamedItem] = []
        if (run.selection.target or self.targets[0]) == PATH_TARGET:
            items.extend(_paths(run))
        else:
            for unit in run.units():
                items.extend(item for item in _identifiers(unit) if item is not None)
            for language_unit, vocabulary in run.language_units():
                items.extend(_generic_identifiers(run, language_unit, vocabulary))
        seen: set[tuple[str, int, int, str]] = set()
        for item in sorted(items, key=lambda entry: (entry.path, entry.line, entry.column)):
            key: tuple[str, int, int, str] = (item.path, item.line, item.column, item.name_class)
            if key in seen or item.name in exempt or not run.selection.name_matches(item.name):
                continue
            seen.add(key)
            problem: str | None = self._problem(item, parameters)
            if problem is not None:
                yield Finding(
                    item.path, item.line, item.column, item.line, item.column + len(item.name),
                    name=item.name, value=item.name, node_key=key, data={"class": item.name_class.replace("_", " "), "expected": problem},
                )
