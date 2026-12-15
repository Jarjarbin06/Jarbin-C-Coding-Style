"""
    Type primitives (plan 27, section 7.6): types, array types, type parameters, assertions, API annotations, overloads
    and callback types. Each primitive reads the syntax tree of the unit, the scope model (`scopes`) to tell built-in
    type names from shadowed ones, and models built once per unit through `unit_memo` (comment lines, overload groups,
    type parameter uses, value returns). Types are compared as normalised token text, never by assignability (plan 27,
    section 7.6 notes): no primitive of this module needs a type checker.
"""
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from jccs_api.analysis import SourceFile
from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, ProjectView, project_view
from jccs_typescript.constants import LANGUAGES
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.scopes import Binding, Reference, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, unit_memo


__all__ = [
    "PRIMITIVES",
    "ApiAnnotations",
    "ArrayType",
    "Assertions",
    "CallbackTypes",
    "Overloads",
    "TypeParameters",
    "Types",
    "array_form",
    "array_replacement",
    "literal_kind",
    "type_key",
]


# Key of the free text of a finding, usable as `{detail}` in messages.
DETAIL: str = "detail"

# Default message of the primitives of this module.
DETAIL_MESSAGE: str = "{code}: {detail}"

# Checks of `typescript:types`.
TYPES_CHECKS: tuple[str, ...] = (
    "inferrable_annotations", "redundant_type_arguments", "nullable_aliases", "type_literal_aliases", "index_key_names", "any",
    "any_explanation", "empty_object_type", "wrapper_types", "function_type", "structural_classes",
)

# Wrapper object types and the primitive type each one stands for (`Object` has no primitive: `object` is not the
# same type, it refuses primitives).
WRAPPER_PRIMITIVES: MappingProxyType = MappingProxyType({
    "Number": "number", "String": "string", "Boolean": "boolean", "Symbol": "symbol", "Object": "object",
})

# Default wrapper names of `wrapper_types` (every wrapper).
DEFAULT_WRAPPER_NAMES: tuple[str, ...] = ("Number", "String", "Boolean", "Symbol", "Object")

# Flags of a class field whose annotation is not inferred from its initializer (plan 28, T-83): an ambient or abstract
# field has no initializer to infer from, an optional or definite one is invalid with an initializer.
UNINFERRED_FIELD_FLAGS: tuple[str, ...] = ("declare", "abstract", "optional", "definite")

# Choices of `object_type` of `typescript:types` (plan 28, T-79): `none` leaves `Object` alone (`object` refuses the
# primitives that `Object` accepts), `object` writes the non-primitive type.
OBJECT_TYPE_CHOICES: tuple[str, ...] = ("none", "object")

# Key names of an index signature that say nothing about the keys (Google `#indexable-types`: give the key a
# meaningful label); compared in lower case.
GENERIC_KEY_NAMES: frozenset[str] = frozenset({
    "key", "keys", "k", "index", "idx", "i", "j", "x", "s", "str", "string", "n", "num", "number", "prop", "property", "field", "item",
})

# Comment text that suppresses a lint warning on the next or the same line: the ESLint and TSLint forms the guides
# show. An `any` they introduce is accepted (Google `#any-type`).
LINT_SUPPRESSION_PATTERN: re.Pattern[str] = re.compile(r"(?:eslint-disable(?:-next-line|-line)?|tslint:disable(?:-next-line|-line)?)\b")

# The JCCS directive of plan 25: it suppresses the finding itself (JCCS counts it as suppressed, and reports the
# directive unused when nothing matches), so it never exempts an `any`; it still needs an explanation.
JCCS_SUPPRESSION_PATTERN: re.Pattern[str] = re.compile(r"\bjccs:\s*ignore\b")

# Explanation written in a suppression comment itself after ` -- ` (ESLint description, JCCS reason).
SUPPRESSION_REASON: re.Pattern[str] = re.compile(r"\s--\s*\w")

# Letters of a comment that explains something (a comment of punctuation only explains nothing).
WORD_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z]{2,}")

# Node kinds that start a statement or a member: the line above one of them holds the comments that introduce it.
STATEMENT_LIKE_KINDS: frozenset[str] = frozenset({
    "variable_statement", "expression_statement", "return", "throw", "if", "for_statement", "for_in_statement", "for_of_statement",
    "while_statement", "do_statement", "switch", "function_declaration", "class_declaration", "interface_declaration", "type_alias",
    "enum_declaration", "export_declaration", "property_declaration", "method_declaration", "constructor", "accessor",
    "property_signature", "method_signature", "index_signature", "call_signature", "construct_signature", "parameter",
})

# Checks of `typescript:array_type` forms.
ARRAY_FORMS: tuple[str, ...] = ("brackets", "generic", "ignore")

# Choices of the `readonly` parameter of `typescript:array_type`: readonly arrays follow the simple and complex forms
# (`readonly T[]` and `ReadonlyArray<T>`), or are not checked.
READONLY_FORMS: tuple[str, ...] = ("same", "ignore")

# Type kinds that need parentheses as the element of `T[]`.
LOOSE_TYPE_KINDS: frozenset[str] = frozenset({
    "union_type", "intersection_type", "function_type", "constructor_type", "conditional_type", "type_operator", "infer_type",
    "type_predicate",
})

# Type kinds that are simple array elements (Google `#arrayt-type`: alphanumeric characters and dots only).
BASE_SIMPLE_KINDS: frozenset[str] = frozenset({"keyword_type", "this_type"})

# Checks of `typescript:type_parameters`.
TYPE_PARAMETER_CHECKS: tuple[str, ...] = ("unused", "return_only", "used_once")

# Function-like owners of type parameters (the checks on signatures apply to them).
FUNCTION_OWNERS: frozenset[str] = frozenset({
    "function_declaration", "function_expression", "arrow_function", "method_declaration", "method_signature", "call_signature",
    "construct_signature", "function_type", "constructor_type",
})

# Owners whose declarations may merge with others (`respect_merging`).
MERGING_OWNERS: frozenset[str] = frozenset({"interface_declaration", "class_declaration"})

# Checks of `typescript:assertions`.
ASSERTION_CHECKS: tuple[str, ...] = ("angle_syntax", "double_through_any", "object_literal")

# Node kinds of type assertions.
ASSERTION_KINDS: tuple[str, ...] = ("as_expression", "type_assertion")

# Checks of `typescript:api_annotations`.
API_CHECKS: tuple[str, ...] = ("exported_values", "return_types")

# Function expressions whose signature is the type of a variable they initialise.
FUNCTION_VALUE_KINDS: frozenset[str] = frozenset({"arrow_function", "function_expression"})

# Node kinds of functions (the owner of a `return`).
FUNCTION_LIKE_KINDS: frozenset[str] = frozenset({
    "function_declaration", "function_expression", "arrow_function", "method_declaration", "constructor", "accessor",
})

# Checks of `typescript:overloads`.
OVERLOAD_CHECKS: tuple[str, ...] = ("callback_arity", "trailing_parameters", "single_position_union", "general_before_specific", "signature_count")

# Node kinds that hold a statement list or a member list where overload signatures follow each other.
OVERLOAD_CONTAINERS: tuple[str, ...] = ("file", "block", "class_declaration", "class_expression", "interface_declaration", "type_literal")

# Node kinds of overload signatures and implementations.
SIGNATURE_KINDS: frozenset[str] = frozenset({
    "function_declaration", "method_declaration", "method_signature", "call_signature", "construct_signature",
})

# Node kinds placed in statement and member lists that never break a run of overloads.
COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive", "triple_slash_directive"})

# Normalised types more general than any other at one parameter position (`general_before_specific`).
GENERAL_TYPES: frozenset[str] = frozenset({"any", "unknown", "object"})

# Checks of `typescript:callback_types`.
CALLBACK_CHECKS: tuple[str, ...] = ("any_return", "optional_parameters")

# Node kinds whose `type` field makes a function type a callback (a parameter or a property).
CALLBACK_HOLDERS: frozenset[str] = frozenset({"parameter", "property_signature", "property_declaration"})

# Type kinds a callback type may be wrapped in (`((x) => void) | undefined`).
CALLBACK_WRAPPERS: frozenset[str] = frozenset({"parenthesized_type", "union_type"})

# Closing punctuators before which a trailing comma is dropped by the normalisation of types.
CLOSERS: frozenset[str] = frozenset({")", "]", "}", ">"})

# Memo key of the comment model of a unit.
COMMENTS_MEMO_KEY: str = "typescript:type_rules:comments"

# Memo key of the type parameter uses of a unit.
TYPE_PARAMETERS_MEMO_KEY: str = "typescript:type_rules:type_parameters"

# Memo key of the overload groups of a unit.
OVERLOADS_MEMO_KEY: str = "typescript:type_rules:overloads"

# Memo key of the functions of a unit that return a value.
RETURNS_MEMO_KEY: str = "typescript:type_rules:value_returns"

# Memo key of the normalised type texts of a unit, by node.
TYPE_KEYS_MEMO_KEY: str = "typescript:type_rules:type_keys"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def ts_units(run: CheckRun) -> Iterator[tuple[SourceFile, TypeScriptUnit]]:
    """
        The files of a check run that have a TypeScript unit, with their units.

        Parameters
        ----------
        run : CheckRun
            The run.

        Returns
        ----------
        Iterator[tuple[SourceFile, TypeScriptUnit]]
            (file, unit) pairs, in the order of the run.
    """
    view: ProjectView = project_view(run)
    for source in run.files:
        unit: Any = view.unit(source.path)
        if isinstance(unit, TypeScriptUnit):
            yield source, unit


def finding(path: str, node: TsNode, detail: str, name: str | None = None) -> Finding:
    """
        Finding at the first token of a node, with its `{detail}`.

        Parameters
        ----------
        path : str
            File.
        node : TsNode
            The node.
        detail : str
            `{detail}` of the message.
        name : str | None
            `{name}` (the name of the node when None).

        Returns
        ----------
        Finding
            The finding.
    """
    return Finding(path, node.line, node.column, name=name if name is not None else node.name, node_key=(node.line, node.column),
                   data=MappingProxyType({DETAIL: detail}))


def node_text(unit: TypeScriptUnit, node: TsNode) -> str:
    """
        Source text of a node.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The node.

        Returns
        ----------
        str
            The text, from its first token to its last.
    """
    return unit.source.text[node.start_offset:node.end_offset]


def unwrap(node: Any, *kinds: str) -> Any:
    """
        The operand of nested wrappers of some kinds (`parenthesized`, `parenthesized_type`), through their `expression`
        or `type` field.

        Parameters
        ----------
        node : Any
            The node.
        *kinds : str
            Wrapper kinds.

        Returns
        ----------
        Any
            The innermost operand (the node itself when it is no wrapper).
    """
    current: Any = node
    while isinstance(current, TsNode) and current.kind in kinds:
        inner: Any = current.fields.get("expression", current.fields.get("type"))
        if not isinstance(inner, TsNode):
            break
        current = inner
    return current


def literal_kind(node: Any) -> str:
    """
        Kind of a literal expression: `string` (a string or a template without substitution), `number` (signed too),
        `bigint`, `boolean`, `regexp`, `null`, or "" for anything else.

        Parameters
        ----------
        node : Any
            The expression.

        Returns
        ----------
        str
            The kind.
    """
    if not isinstance(node, TsNode):
        return ""
    kind: str = node.kind
    if kind in ("string", "number", "bigint", "boolean", "null"):
        return kind
    if kind == "regex":
        return "regexp"
    if kind == "template_literal":
        parts: Any = node.fields.get("parts", ())
        return "string" if len(parts) == 1 and getattr(parts[0], "kind", "") == "template_string" else ""
    if kind == "unary" and node.fields.get("operator") in ("-", "+"):
        argument: Any = node.fields.get("argument")
        return literal_kind(argument) if isinstance(argument, TsNode) and argument.kind in ("number", "bigint") else ""
    return ""


def has_simple_binding(node: TsNode) -> bool:
    """
        Whether a variable declarator or a parameter binds one identifier (not a destructuring pattern).

        Parameters
        ----------
        node : TsNode
            The declarator or parameter.

        Returns
        ----------
        bool
            True for a plain name.
    """
    binding: Any = node.fields.get("binding")
    return isinstance(binding, TsNode) and binding.kind == "identifier"


def is_global_type(model: ScopeModel, node: TsNode) -> bool:
    """
        Whether a type reference names a type the file does not declare: no binding of the name (type meaning) in the
        file, ambient declarations, imports and type parameters included (plan 27, section 2.2).

        Parameters
        ----------
        model : ScopeModel
            Scopes of the unit.
        node : TsNode
            A `type_reference`.

        Returns
        ----------
        bool
            True for a built-in name.
    """
    reference: Reference | None = model.reference_of(node)
    return reference is not None and reference.binding is None


def type_key(unit: TypeScriptUnit, node: Any) -> str:
    """
        Normalised text of a type (plan 27, section 7.6): the significant tokens joined by one space, parameter names
        of the signatures inside it dropped, `;` member separators read as `,`, and trailing commas dropped. Two types
        compare equal by this text, never by assignability. Cached per unit and node.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : Any
            The type node (None for a missing type).

        Returns
        ----------
        str
            The text ("" for a missing type).
    """
    if not isinstance(node, TsNode) or node.first is None or node.last is None:
        return ""
    cache: dict[int, str] = unit_memo(unit, TYPE_KEYS_MEMO_KEY, dict)
    known: str | None = cache.get(id(node))
    if known is not None:
        return known
    skipped: set[int] = set()
    for parameter in node.descendants("parameter"):
        name_node: TsNode | None = next((child for child in parameter.children if child.kind == "identifier"), None)
        if name_node is not None and name_node.first is not None and has_simple_binding(parameter):
            skipped.add(name_node.first.index)
    tokens: tuple[TsToken, ...] = unit.tokens
    texts: list[str] = []
    for token in tokens[node.first.index:node.last.index + 1]:
        if not token.is_significant or token.index in skipped:
            continue
        text: str = "," if token.text == ";" else token.text
        if text in CLOSERS and texts and texts[-1] == ",":
            texts.pop()
        texts.append(text)
    if texts and texts[-1] == ",":
        texts.pop()
    result: str = " ".join(texts)
    cache[id(node)] = result
    return result


def _within(node: TsNode, container: Any) -> bool:
    """
        Whether a node lies inside the span of another node.

        Parameters
        ----------
        node : TsNode
            The node.
        container : Any
            The other node (None: never).

        Returns
        ----------
        bool
            True when inside.
    """
    return isinstance(container, TsNode) and container.start_offset <= node.start_offset < container.end_offset


# ---------------------------------------------------------------------------
# Comments around a type (suppressions and explanations)
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class CommentLines:
    """
        Comments of a unit by line, and the lines that hold code, built once per unit.
        (dataclass)

        Attributes
        ----------
        comments : dict[int, list[TsToken]]
            Comment tokens by the lines they cover.
        code_lines : frozenset[int]
            Lines that hold a significant token.
    """

    comments: dict[int, list[TsToken]]
    code_lines: frozenset[int]


def comment_lines(unit: TypeScriptUnit) -> CommentLines:
    """
        Comment model of a unit (memoised).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        CommentLines
            The model.
    """

    def build() -> CommentLines:
        """
            Read the tokens once.

            Returns
            ----------
            CommentLines
                The model.
        """
        comments: dict[int, list[TsToken]] = {}
        code: set[int] = set()
        for token in unit.tokens:
            if token.kind in ("comment", "jsdoc"):
                for line in range(token.line, token.end_line + 1):
                    comments.setdefault(line, []).append(token)
            elif token.is_significant:
                code.update(range(token.line, token.end_line + 1))
        return CommentLines(comments, frozenset(code))

    return unit_memo(unit, COMMENTS_MEMO_KEY, build)


def introducing_comments(unit: TypeScriptUnit, node: TsNode) -> list[TsToken]:
    """
        Comments that introduce a node: those on its line, and the comment-only lines directly above its line and above
        the first line of its statement or member.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The node.

        Returns
        ----------
        list[TsToken]
            The comment tokens, without duplicates.
    """
    model: CommentLines = comment_lines(unit)
    statement: TsNode | None = node if node.kind in STATEMENT_LIKE_KINDS else node.nearest(*STATEMENT_LIKE_KINDS)
    starts: list[int] = [node.line]
    if statement is not None and statement.line != node.line:
        starts.append(statement.line)
    found: dict[int, TsToken] = {}
    for token in model.comments.get(node.line, ()):
        found[token.index] = token
    for start in starts:
        line: int = start - 1
        while line >= 1 and line in model.comments and line not in model.code_lines:
            for token in model.comments[line]:
                found[token.index] = token
            line -= 1
    return [found[index] for index in sorted(found)]


def _comment_words(token: TsToken) -> str:
    """
        Text of a comment without its markers.

        Parameters
        ----------
        token : TsToken
            The comment.

        Returns
        ----------
        str
            The text.
    """
    text: str = token.text
    if text.startswith("//"):
        return text[2:]
    return text.removeprefix("/**").removeprefix("/*").removesuffix("*/").replace("*", " ")


def suppression_state(unit: TypeScriptUnit, node: TsNode, lint_only: bool = False) -> tuple[bool, bool]:
    """
        Whether a suppression comment introduces a node, and whether a comment explains it (another comment with
        words, or a reason after ` -- ` in the suppression itself).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The node.
        lint_only : bool
            Whether only the ESLint and TSLint forms count as suppressions (a JCCS directive is then a plain comment).

        Returns
        ----------
        tuple[bool, bool]
            (suppressed, explained).
    """
    suppressed: bool = False
    explained: bool = False
    for token in introducing_comments(unit, node):
        words: str = _comment_words(token)
        if LINT_SUPPRESSION_PATTERN.search(words) or not lint_only and JCCS_SUPPRESSION_PATTERN.search(words):
            suppressed = True
            if SUPPRESSION_REASON.search(words):
                explained = True
        elif WORD_PATTERN.search(words):
            explained = True
    return suppressed, explained


# ---------------------------------------------------------------------------
# typescript:types
# ---------------------------------------------------------------------------

def _is_exported(model: ScopeModel, declarator: TsNode) -> bool:
    """
        Whether a variable declarator or a declaration is exported (`export` on it or on its statement, or a later
        `export { name }`).

        Parameters
        ----------
        model : ScopeModel
            Scopes of the unit.
        declarator : TsNode
            The declaring node.

        Returns
        ----------
        bool
            True when exported.
    """
    holder: TsNode | None = declarator.parent if declarator.kind == "variable_declarator" else declarator
    if holder is not None and holder.fields.get("exported"):
        return True
    name_node: TsNode | None = next((child for child in declarator.children if child.kind == "identifier"), None)
    binding: Binding | None = model.binding_of(name_node) if name_node is not None else None
    return binding is not None and binding.exported


class Types(Primitive):
    """
        Type annotations and type expressions (plan 27, section 7.6): inferrable annotations, repeated type arguments,
        nullable type aliases, type literal aliases, index signature key names, `any` (with or without the suppression
        exemption) and its explanation, the `{}` type, wrapper types, the `Function` type, and object literals typed by
        classes. Built-in names count only when no declaration of the file binds them as a type.
        (Primitive)

        Attributes
        ----------
        kind : str
            `types`.
        layer : Layer
            SYNTAX.
    """

    kind = "types"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default=TYPES_CHECKS[0], choices=TYPES_CHECKS, description="What the check reports."),
        ArgumentSpec("wrapper_names", ArgumentType.LIST, default=DEFAULT_WRAPPER_NAMES, item_type=ArgumentType.ENUM, choices=DEFAULT_WRAPPER_NAMES,
                     description="Wrapper type names reported by wrapper_types."),
        ArgumentSpec("any_allow_with_suppression", ArgumentType.BOOL, default=True,
                     description="With check = any: accept an any introduced by a lint suppression comment."),
        ArgumentSpec("object_type", ArgumentType.ENUM, default=OBJECT_TYPE_CHOICES[0], choices=OBJECT_TYPE_CHOICES,
                     description="With check = wrapper_types: what the primitive_types fix writes for Object (none: Object is left alone)."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the types of the selected check.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings, per file in source order.
        """
        check: str = str(run.parameters.get("check", TYPES_CHECKS[0]))
        wrappers: frozenset[str] = frozenset(run.parameters.get("wrapper_names", DEFAULT_WRAPPER_NAMES))
        allow_suppressed: bool = bool(run.parameters.get("any_allow_with_suppression", True))
        handlers: dict[str, Callable[[str, TypeScriptUnit], Iterator[Finding]]] = {
            "inferrable_annotations": self._inferrable, "redundant_type_arguments": self._type_arguments, "nullable_aliases": self._nullable,
            "type_literal_aliases": self._literal_aliases, "index_key_names": self._index_keys, "empty_object_type": self._empty_object,
            "function_type": lambda path, unit: self._named_types(path, unit, frozenset({"Function"})),
            "wrapper_types": lambda path, unit: self._named_types(path, unit, wrappers), "structural_classes": self._structural,
            "any": lambda path, unit: self._any(path, unit, allow_suppressed), "any_explanation": self._any_explanation,
        }
        handler: Callable[[str, TypeScriptUnit], Iterator[Finding]] = handlers[check]
        for source, unit in ts_units(run):
            yield from sorted(handler(source.path, unit), key=lambda item: (item.line, item.column))

    @staticmethod
    def _inferrable(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            Annotations trivially inferred from the initializer (Google `#type-inference`): `string`, `number` or
            `boolean` on a variable, a parameter or a class field (plan 28, T-83: not `declare`, `abstract`, optional
            or definite) initialised with a literal of that kind, `RegExp` with a regular
            expression literal, and the class of a `new` initializer written the same way. Exported variables are
            skipped (their annotation documents the API).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        model: ScopeModel = scopes(unit)
        for node in unit.nodes("variable_declarator", "parameter", "property_declaration"):
            annotation: Any = node.fields.get("type")
            initializer: Any = node.fields.get("initializer")
            if not isinstance(annotation, TsNode) or not isinstance(initializer, TsNode):
                continue
            if node.kind == "property_declaration":
                if any(node.fields.get(name) for name in UNINFERRED_FIELD_FLAGS):
                    continue
            elif not has_simple_binding(node):
                continue
            if node.kind == "variable_declarator" and _is_exported(model, node):
                continue
            literal: str = literal_kind(initializer)
            text: str = node_text(unit, annotation)
            if annotation.kind == "keyword_type" and literal in ("string", "number", "boolean") and annotation.fields.get("keyword") == literal:
                yield finding(path, annotation, f"the type {text} of {node.name} is inferred from its {literal} literal initializer", node.name)
            elif (annotation.kind == "type_reference" and annotation.fields.get("name") == "RegExp" and literal == "regexp"
                  and is_global_type(model, annotation)):
                yield finding(path, annotation, f"the type RegExp of {node.name} is inferred from its regular expression literal", node.name)
            elif (initializer.kind == "new_expression" and annotation.kind == "type_reference" and not annotation.fields.get("type_arguments")
                  and not initializer.fields.get("type_arguments") and annotation.fields.get("name") == initializer.fields.get("name")
                  and initializer.fields.get("name")):
                yield finding(path, annotation, f"the type {text} of {node.name} is inferred from its new expression", node.name)

    @staticmethod
    def _type_arguments(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            Annotations that repeat the generic class of a `new` initializer (Google `#type-inference`): the same type
            arguments written twice, or written on the annotation instead of the `new` expression.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for node in unit.nodes("variable_declarator", "parameter"):
            annotation: Any = node.fields.get("type")
            initializer: Any = node.fields.get("initializer")
            if (not isinstance(annotation, TsNode) or annotation.kind != "type_reference" or not isinstance(initializer, TsNode)
                    or initializer.kind != "new_expression"):
                continue
            arguments: Sequence[Any] = annotation.fields.get("type_arguments") or ()
            if not arguments or not initializer.fields.get("name") or annotation.fields.get("name") != initializer.fields.get("name"):
                continue
            written: Sequence[Any] = initializer.fields.get("type_arguments") or ()
            text: str = node_text(unit, annotation)
            if not written:
                yield finding(path, annotation, f"the annotation {text} of {node.name} only gives type arguments: write them on the new expression",
                              node.name)
            elif [type_key(unit, item) for item in arguments] == [type_key(unit, item) for item in written]:
                yield finding(path, annotation, f"the annotation {text} of {node.name} repeats the type arguments of its new expression", node.name)

    @staticmethod
    def _nullable(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            Type aliases whose top-level union includes `null` or `undefined` (Google `#nullableundefined-type-aliases`).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                One finding per `null` or `undefined` member.
        """
        for alias in unit.nodes("type_alias"):
            root: Any = unwrap(alias.fields.get("type"), "parenthesized_type")
            if not isinstance(root, TsNode) or root.kind != "union_type":
                continue
            pending: list[TsNode] = list(reversed(root.children))
            while pending:
                member: TsNode = unwrap(pending.pop(), "parenthesized_type")
                if member.kind == "union_type":
                    pending.extend(reversed(member.children))
                elif member.kind == "keyword_type" and member.fields.get("keyword") in ("null", "undefined"):
                    keyword: str = str(member.fields.get("keyword"))
                    yield finding(path, member, f"the type alias {alias.name} includes {keyword}: add it where the alias is used", alias.name)

    @staticmethod
    def _literal_aliases(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            Type aliases of an object type literal (Google `#prefer-interfaces-over-type-literal-aliases`).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the `type` keyword.
        """
        for alias in unit.nodes("type_alias"):
            value: Any = alias.fields.get("type")
            if isinstance(value, TsNode) and value.kind == "type_literal":
                yield finding(path, alias, f"the type alias {alias.name} names an object type: declare an interface", alias.name)

    @staticmethod
    def _index_keys(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            Index signatures whose key has a name that says nothing about the keys (Google `#indexable-types`).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the key.
        """
        for signature in unit.nodes("index_signature"):
            key: Any = signature.fields.get("parameter")
            if isinstance(key, TsNode) and key.name is not None and key.name.lower() in GENERIC_KEY_NAMES:
                yield finding(path, key, f"the index signature key '{key.name}' says nothing about the keys: give it a meaningful name")

    @staticmethod
    def _any(path: str, unit: TypeScriptUnit, allow_suppressed: bool) -> Iterator[Finding]:
        """
            The `any` type (Google `#any-type`, Do's and Don'ts `#any`), except, when allowed, an `any` introduced by an
            ESLint or TSLint suppression comment (a JCCS directive suppresses the finding through JCCS instead).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            allow_suppressed : bool
                Whether a suppression comment exempts it.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for node in unit.nodes("keyword_type"):
            if node.fields.get("keyword") != "any":
                continue
            if allow_suppressed and suppression_state(unit, node, lint_only=True)[0]:
                continue
            yield finding(path, node, "the any type: write unknown or a more specific type", "any")

    @staticmethod
    def _any_explanation(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            An `any` whose suppression comment comes without an explanation (Google `#suppressing-any-lint-warnings`).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for node in unit.nodes("keyword_type"):
            if node.fields.get("keyword") != "any":
                continue
            suppressed, explained = suppression_state(unit, node)
            if suppressed and not explained:
                yield finding(path, node, "the suppression of this any does not say why any is legitimate here", "any")

    @staticmethod
    def _empty_object(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            The `{}` type (Google `#-type`): an empty object type literal.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for node in unit.nodes("type_literal"):
            if not node.fields.get("members"):
                yield finding(path, node, "the {} type accepts every value but null and undefined: prefer unknown, object or Record<string, T>", "{}")

    @staticmethod
    def _named_types(path: str, unit: TypeScriptUnit, names: frozenset[str]) -> Iterator[Finding]:
        """
            References to built-in types of some names (`String`, `Function`...) that the file does not declare.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            names : frozenset[str]
                The names.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        model: ScopeModel = scopes(unit)
        for node in unit.nodes("type_reference"):
            name: Any = node.fields.get("name")
            if name not in names or not is_global_type(model, node):
                continue
            if name == "Function":
                yield finding(path, node, "the Function type: write a function type such as (...args: unknown[]) => unknown", name)
            else:
                yield finding(path, node, f"the wrapper type {name}: write {WRAPPER_PRIMITIVES[name]}", name)

    @staticmethod
    def _structural(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            Object literals typed by a class of the file (Google `#use-structural-types`): a variable or a property
            annotated with the class and initialised with an object literal.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the type.
        """
        model: ScopeModel = scopes(unit)
        for node in unit.nodes("variable_declarator", "property_declaration", "parameter"):
            annotation: Any = node.fields.get("type")
            initializer: Any = unwrap(node.fields.get("initializer"), "parenthesized")
            if (not isinstance(annotation, TsNode) or annotation.kind != "type_reference" or not isinstance(initializer, TsNode)
                    or initializer.kind != "object_literal"):
                continue
            binding: Binding | None = model.binding_of(annotation)
            if binding is not None and binding.kind == "class":
                yield finding(path, annotation, f"an object literal typed by the class {binding.name}: declare an interface for the structure",
                              binding.name)


# ---------------------------------------------------------------------------
# typescript:array_type
# ---------------------------------------------------------------------------

def _base_simple(node: Any) -> bool:
    """
        Whether a type is a simple array element: a keyword, `this`, or a (dotted) name without type arguments.

        Parameters
        ----------
        node : Any
            The type.

        Returns
        ----------
        bool
            True when simple.
    """
    if not isinstance(node, TsNode):
        return False
    return node.kind in BASE_SIMPLE_KINDS or (node.kind == "type_reference" and not node.fields.get("type_arguments"))


def _simple(node: Any) -> bool:
    """
        Whether a type is simple, or a non-readonly `T[]` (at any depth) of a simple type (Google `#arrayt-type`:
        `string[][]`).

        Parameters
        ----------
        node : Any
            The type.

        Returns
        ----------
        bool
            True when simple.
    """
    current: Any = node
    while isinstance(current, TsNode) and current.kind == "array_type" and not _readonly_operator(current):
        current = current.fields.get("element")
    return _base_simple(current)


def _readonly_operator(node: TsNode) -> TsNode | None:
    """
        The `readonly` operator applied to an array type, if any.

        Parameters
        ----------
        node : TsNode
            An `array_type`.

        Returns
        ----------
        TsNode | None
            The `type_operator`, or None.
    """
    parent: TsNode | None = node.parent
    if parent is not None and parent.kind == "type_operator" and parent.fields.get("operator") == "readonly" and parent.fields.get("type") is node:
        return parent
    return None


def array_form(model: ScopeModel, node: TsNode) -> tuple[str, bool, TsNode, bool] | None:
    """
        How a node writes an array type: (`brackets` or `generic`, readonly, element type, simple element), or None when
        the node is not an array type (a readonly operator over `T[]` stands for its array; the `array_type` under it is
        not read alone; `Array` and `ReadonlyArray` count only when the file does not declare them).

        Parameters
        ----------
        model : ScopeModel
            Scopes of the unit.
        node : TsNode
            An `array_type`, a `type_operator` or a `type_reference`.

        Returns
        ----------
        tuple[str, bool, TsNode, bool] | None
            The form.
    """
    kind: str = node.kind
    if kind == "array_type":
        element: Any = node.fields.get("element")
        if _readonly_operator(node) is not None or not isinstance(element, TsNode):
            return None
        return "brackets", False, element, _simple(element)
    if kind == "type_operator" and node.fields.get("operator") == "readonly":
        operand: Any = node.fields.get("type")
        if isinstance(operand, TsNode) and operand.kind == "array_type" and isinstance(operand.fields.get("element"), TsNode):
            element = operand.fields["element"]
            return "brackets", True, element, _base_simple(element)
        return None
    if kind == "type_reference" and node.fields.get("name") in ("Array", "ReadonlyArray"):
        arguments: Sequence[Any] = node.fields.get("type_arguments") or ()
        if len(arguments) != 1 or not isinstance(arguments[0], TsNode) or not is_global_type(model, node):
            return None
        readonly: bool = node.fields.get("name") == "ReadonlyArray"
        return "generic", readonly, arguments[0], _base_simple(arguments[0]) if readonly else _simple(arguments[0])
    return None


def array_replacement(unit: TypeScriptUnit, node: TsNode, form: tuple[str, bool, TsNode, bool]) -> str:
    """
        The other spelling of an array type: `Array<T>` for `T[]` and the reverse, `ReadonlyArray<T>` for
        `readonly T[]` and the reverse (the element parenthesised after `[]` when it needs it, unparenthesised inside
        `<>`).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The array type node.
        form : tuple[str, bool, TsNode, bool]
            Its form (`array_form`).

        Returns
        ----------
        str
            The replacement text.
    """
    written, readonly, element, _ = form
    if written == "brackets":
        inner: TsNode = unwrap(element, "parenthesized_type")
        return f"{'ReadonlyArray' if readonly else 'Array'}<{node_text(unit, inner)}>"
    text: str = node_text(unit, element)
    if element.kind in LOOSE_TYPE_KINDS:
        text = f"({text})"
    return f"{'readonly ' if readonly else ''}{text}[]"


class ArrayType(Primitive):
    """
        Array type spelling (Google `#arrayt-type`): simple element types (keywords and dotted names, and non-readonly
        arrays of them) in `T[]` and `readonly T[]`, complex ones in `Array<T>` and `ReadonlyArray<T>`, at each nesting
        level.
        (Primitive)

        Attributes
        ----------
        kind : str
            `array_type`.
        layer : Layer
            SYNTAX.
    """

    kind = "array_type"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("simple", ArgumentType.ENUM, default="brackets", choices=ARRAY_FORMS, description="Form of arrays of simple types."),
        ArgumentSpec("complex", ArgumentType.ENUM, default="generic", choices=ARRAY_FORMS, description="Form of arrays of complex types."),
        ArgumentSpec("readonly", ArgumentType.ENUM, default="same", choices=READONLY_FORMS,
                     description="Readonly arrays: the same forms (readonly T[] for simple types only, ReadonlyArray<T> otherwise), or not checked."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report array types written in the other form.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        simple: str = str(run.parameters.get("simple", "brackets"))
        complex_form: str = str(run.parameters.get("complex", "generic"))
        readonly_checked: bool = run.parameters.get("readonly", "same") == "same"
        for source, unit in ts_units(run):
            model: ScopeModel = scopes(unit)
            for node in unit.nodes("array_type", "type_operator", "type_reference"):
                form: tuple[str, bool, TsNode, bool] | None = array_form(model, node)
                if form is None or (form[1] and not readonly_checked):
                    continue
                expected: str = simple if form[3] else complex_form
                if expected == "ignore" or expected == form[0]:
                    continue
                written: str = node_text(unit, node)
                label: str = "simple" if form[3] else "complex"
                yield finding(source.path, node, f"{written} is an array of a {label} type: write {array_replacement(unit, node, form)}", written)


# ---------------------------------------------------------------------------
# typescript:type_parameters
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class TypeParameterUse:
    """
        Uses of one type parameter of a unit.
        (dataclass)

        Attributes
        ----------
        node : TsNode
            The `type_parameter`.
        owner : TsNode
            The declaration that owns it.
        references : list[TsNode]
            Nodes that name it, outside its own constraint and default.
        merged : bool
            Whether the owner may merge with other declarations (merged in the file, ambient module augmentation, or a
            global interface of a script file).
    """

    node: TsNode
    owner: TsNode
    references: list[TsNode]
    merged: bool


def _may_merge(model: ScopeModel, owner: TsNode) -> bool:
    """
        Whether an interface or a class may have other declarations its type parameters are used in.

        Parameters
        ----------
        model : ScopeModel
            Scopes of the unit.
        owner : TsNode
            The declaration.

        Returns
        ----------
        bool
            True when it may.
    """
    if owner.kind not in MERGING_OWNERS:
        return False
    name_node: TsNode | None = next((child for child in owner.children if child.kind == "identifier"), None)
    binding: Binding | None = model.binding_of(name_node) if name_node is not None else None
    if binding is not None and len(binding.declarations) > 1:
        return True
    namespace: TsNode | None = owner.nearest("namespace_declaration")
    while namespace is not None:
        if namespace.fields.get("string_name") or namespace.fields.get("global"):
            return True
        namespace = namespace.nearest("namespace_declaration")
    return owner.kind == "interface_declaration" and not model.is_module and owner.nearest("namespace_declaration", "block") is None


def type_parameter_uses(unit: TypeScriptUnit) -> list[TypeParameterUse]:
    """
        Uses of every type parameter of a unit (memoised).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        list[TypeParameterUse]
            The uses, in source order.
    """

    def build() -> list[TypeParameterUse]:
        """
            Resolve every type parameter once.

            Returns
            ----------
            list[TypeParameterUse]
                The uses.
        """
        model: ScopeModel = scopes(unit)
        result: list[TypeParameterUse] = []
        for node in unit.nodes("type_parameter"):
            owner: TsNode | None = node.parent
            binding: Binding | None = model.binding_of(node)
            if owner is None or binding is None:
                continue
            references: list[TsNode] = [reference.node for reference in binding.references if not _within(reference.node, node)]
            result.append(TypeParameterUse(node, owner, references, _may_merge(model, owner)))
        return result

    return unit_memo(unit, TYPE_PARAMETERS_MEMO_KEY, build)


class TypeParameters(Primitive):
    """
        Type parameters that are never used (Do's and Don'ts `#generics`), used only in the return type (Google
        `#return-type-only-generics`), or named once in a function signature (More on Functions
        `#type-parameters-should-appear-twice`). Uses are resolved by the scopes of the file, shadowing included.
        (Primitive)

        Attributes
        ----------
        kind : str
            `type_parameters`.
        layer : Layer
            SYNTAX.
    """

    kind = "type_parameters"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default=TYPE_PARAMETER_CHECKS[0], choices=TYPE_PARAMETER_CHECKS, description="What the check reports."),
        ArgumentSpec("respect_merging", ArgumentType.BOOL, default=True,
                     description="With check = unused: skip interfaces and classes whose other declarations may use the parameter."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the type parameters of the selected check.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        check: str = str(run.parameters.get("check", TYPE_PARAMETER_CHECKS[0]))
        respect_merging: bool = bool(run.parameters.get("respect_merging", True))
        for source, unit in ts_units(run):
            for use in type_parameter_uses(unit):
                name: str = str(use.node.name)
                if check == "unused":
                    if not use.references and not (respect_merging and use.merged):
                        yield finding(source.path, use.node, f"the type parameter {name} is never used", name)
                    continue
                if use.owner.kind not in FUNCTION_OWNERS or not use.references:
                    continue
                body: Any = use.owner.fields.get("body")
                signature: list[TsNode] = [reference for reference in use.references if not _within(reference, body)]
                if check == "return_only":
                    returned: Any = use.owner.fields.get("return_type")
                    if signature and all(_within(reference, returned) for reference in signature):
                        yield finding(source.path, use.node, f"the type parameter {name} appears only in the return type", name)
                elif len(signature) == 1:
                    yield finding(source.path, use.node, f"the type parameter {name} appears only once in the signature", name)


# ---------------------------------------------------------------------------
# typescript:assertions
# ---------------------------------------------------------------------------

class Assertions(Primitive):
    """
        Type assertions (Google `#type-assertion-syntax`, `#double-assertions`, `#type-assertions-and-object-literals`):
        the angle-bracket form, a double assertion through `any`, and an object literal asserted to a type (`as const`
        accepted when allowed).
        (Primitive)

        Attributes
        ----------
        kind : str
            `assertions`.
        layer : Layer
            SYNTAX.
    """

    kind = "assertions"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default=ASSERTION_CHECKS[0], choices=ASSERTION_CHECKS, description="What the check reports."),
        ArgumentSpec("allow_as_const", ArgumentType.BOOL, default=True, description="With check = object_literal: accept `as const`."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the assertions of the selected check.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        check: str = str(run.parameters.get("check", ASSERTION_CHECKS[0]))
        allow_const: bool = bool(run.parameters.get("allow_as_const", True))
        for source, unit in ts_units(run):
            for node in unit.nodes(*ASSERTION_KINDS):
                if check == "angle_syntax":
                    if node.kind == "type_assertion" and node.fields.get("style") == "angle":
                        yield finding(source.path, node, f"angle-bracket assertion {node_text(unit, node)}: write it with as")
                    continue
                inner: Any = unwrap(node.fields.get("expression"), "parenthesized")
                if check == "double_through_any":
                    target: Any = inner.fields.get("type") if isinstance(inner, TsNode) and inner.kind in ASSERTION_KINDS else None
                    if isinstance(target, TsNode) and target.kind == "keyword_type" and target.fields.get("keyword") == "any":
                        yield finding(source.path, target, "double assertion through any: assert to unknown first", "any")
                elif isinstance(inner, TsNode) and inner.kind == "object_literal" and not (allow_const and node.fields.get("const")):
                    yield finding(source.path, node, "an object literal asserted to a type: annotate the variable instead")


# ---------------------------------------------------------------------------
# typescript:api_annotations
# ---------------------------------------------------------------------------

def value_returns(unit: TypeScriptUnit) -> frozenset[int]:
    """
        Ids of the functions of a unit that return a value: a `return` with an argument whose nearest function is
        them, or an arrow function with an expression body (memoised).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        frozenset[int]
            The ids.
    """

    def build() -> frozenset[int]:
        """
            Read the returns once.

            Returns
            ----------
            frozenset[int]
                The ids.
        """
        owners: set[int] = set()
        for node in unit.nodes("return"):
            function: TsNode | None = node.nearest(*FUNCTION_LIKE_KINDS) if isinstance(node.fields.get("argument"), TsNode) else None
            if function is not None:
                owners.add(id(function))
        for node in unit.nodes("arrow_function"):
            body: Any = node.fields.get("body")
            if isinstance(body, TsNode) and body.kind != "block":
                owners.add(id(node))
        return frozenset(owners)

    return unit_memo(unit, RETURNS_MEMO_KEY, build)


class ApiAnnotations(Primitive):
    """
        Annotations of the exported API (Google `#exported-api`, `#return-types`, as the guide's text and examples of
        `isolatedDeclarations` read): exported variables and non-private properties of exported classes whose
        initializer is not a literal (nor a function, nor an assertion that states the type), and exported functions
        that return a value without a return type. Exports are read from the file: `export` on the declaration or a
        later `export { name }`.
        (Primitive)

        Attributes
        ----------
        kind : str
            `api_annotations`.
        layer : Layer
            SYNTAX.
    """

    kind = "api_annotations"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default=API_CHECKS[0], choices=API_CHECKS, description="What the check reports."),
        ArgumentSpec("literal_initializers_infer", ArgumentType.BOOL, default=True,
                     description="With check = exported_values: accept a literal initializer without annotation."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the exported declarations of the selected check.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        check: str = str(run.parameters.get("check", API_CHECKS[0]))
        literals: bool = bool(run.parameters.get("literal_initializers_infer", True))
        for source, unit in ts_units(run):
            if unit.kind == "declaration":
                continue
            found: Iterator[Finding] = self._values(source.path, unit, literals) if check == "exported_values" else self._returns(source.path, unit)
            yield from sorted(found, key=lambda item: (item.line, item.column))

    @staticmethod
    def _needs_annotation(initializer: Any, literals: bool) -> bool:
        """
            Whether an initializer leaves the type of an exported declaration to inference.

            Parameters
            ----------
            initializer : Any
                The initializer.
            literals : bool
                Whether literals are inferred well enough.

            Returns
            ----------
            bool
                True when an annotation is needed.
        """
        value: Any = unwrap(initializer, "parenthesized")
        if not isinstance(value, TsNode):
            return False
        if value.kind in FUNCTION_VALUE_KINDS or value.kind in ASSERTION_KINDS:
            return False
        return not (literals and literal_kind(value))

    def _values(self, path: str, unit: TypeScriptUnit, literals: bool) -> Iterator[Finding]:
        """
            Exported variables and non-private properties of exported classes without annotation.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            literals : bool
                Whether literal initializers are accepted.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the name.
        """
        model: ScopeModel = scopes(unit)
        for node in unit.nodes("variable_declarator"):
            if (has_simple_binding(node) and node.fields.get("type") is None and _is_exported(model, node)
                    and self._needs_annotation(node.fields.get("initializer"), literals)):
                yield finding(path, node, f"the exported variable {node.name} has no type annotation")
        for node in unit.nodes("property_declaration"):
            owner: TsNode | None = node.parent
            if (owner is None or owner.kind != "class_declaration" or not _is_exported(model, owner) or node.fields.get("type") is not None
                    or node.fields.get("visibility") == "private" or node.fields.get("private_name")):
                continue
            if self._needs_annotation(node.fields.get("initializer"), literals):
                yield finding(path, node, f"the property {node.name} of the exported class {owner.name} has no type annotation")

    @staticmethod
    def _returns(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            Exported functions (declarations, and function values of exported variables) that return a value without a
            return type; implementations of overloads are skipped (their signatures are the API).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the function.
        """
        model: ScopeModel = scopes(unit)
        returning: frozenset[int] = value_returns(unit)
        for node in unit.nodes("function_declaration"):
            if node.fields.get("body") is None or node.fields.get("return_type") is not None or id(node) not in returning:
                continue
            name_node: TsNode | None = next((child for child in node.children if child.kind == "identifier"), None)
            binding: Binding | None = model.binding_of(name_node) if name_node is not None else None
            if binding is not None and len(binding.declarations) > 1:
                continue
            if node.fields.get("exported") or (binding is not None and binding.exported):
                yield finding(path, node, f"the exported function {node.name or 'default'} returns a value without a return type", node.name or "default")
        for node in unit.nodes("variable_declarator"):
            function: Any = unwrap(node.fields.get("initializer"), "parenthesized")
            if (node.fields.get("type") is None and isinstance(function, TsNode) and function.kind in FUNCTION_VALUE_KINDS
                    and function.fields.get("return_type") is None and id(function) in returning and _is_exported(model, node)):
                yield finding(path, node, f"the exported function {node.name} returns a value without a return type")


# ---------------------------------------------------------------------------
# typescript:overloads
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class Signature:
    """
        One overload signature or implementation, normalised for comparison.
        (dataclass)

        Attributes
        ----------
        node : TsNode
            The declaration.
        parameters : tuple[tuple[str, bool, bool], ...]
            (normalised type, optional, rest) of each parameter.
        callbacks : tuple[TsNode | None, ...]
            The function type of each parameter (parentheses removed), or None.
        returns : str
            Normalised return type.
        implementation : bool
            Whether it has a body.
    """

    node: TsNode
    parameters: tuple[tuple[str, bool, bool], ...]
    callbacks: tuple[TsNode | None, ...]
    returns: str
    implementation: bool


def _signature_key(node: TsNode) -> str | None:
    """
        Name that groups consecutive signatures (static and instance methods apart), or None for a member that cannot
        be compared (a computed name).

        Parameters
        ----------
        node : TsNode
            The declaration.

        Returns
        ----------
        str | None
            The key.
    """
    if node.kind == "call_signature":
        return "()"
    if node.kind == "construct_signature":
        return "new()"
    if node.fields.get("computed_name") or not node.name:
        return None
    return f"{'static ' if node.fields.get('static') else ''}{node.name}"


def _signature(unit: TypeScriptUnit, node: TsNode) -> Signature:
    """
        The normalised signature of a declaration.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The declaration.

        Returns
        ----------
        Signature
            The signature.
    """
    parameters: list[tuple[str, bool, bool]] = []
    callbacks: list[TsNode | None] = []
    for parameter in node.fields.get("parameters") or ():
        annotation: Any = parameter.fields.get("type")
        parameters.append((type_key(unit, annotation), bool(parameter.fields.get("optional")), bool(parameter.fields.get("rest"))))
        inner: Any = unwrap(annotation, "parenthesized_type")
        callbacks.append(inner if isinstance(inner, TsNode) and inner.kind == "function_type" else None)
    return Signature(node, tuple(parameters), tuple(callbacks), type_key(unit, node.fields.get("return_type")),
                     node.kind in ("function_declaration", "method_declaration") and node.fields.get("body") is not None)


def overload_groups(unit: TypeScriptUnit) -> list[list[Signature]]:
    """
        Groups of consecutive signatures of one name in one statement or member list, with two signatures or more, or
        one signature and an implementation (memoised).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        list[list[Signature]]
            The groups, in source order.
    """

    def build() -> list[list[Signature]]:
        """
            Read every list once.

            Returns
            ----------
            list[list[Signature]]
                The groups.
        """
        groups: list[list[Signature]] = []
        for container in unit.nodes(*OVERLOAD_CONTAINERS):
            items: Sequence[Any] = container.children if container.kind in ("file", "block") else (container.fields.get("members") or ())
            current: list[Signature] = []
            current_key: str | None = None
            for item in items:
                if not isinstance(item, TsNode) or item.kind in COMMENT_KINDS:
                    continue
                declaration: Any = item.fields.get("declaration") if item.kind == "export_declaration" else item
                key: str | None = _signature_key(declaration) if isinstance(declaration, TsNode) and declaration.kind in SIGNATURE_KINDS else None
                if key is not None and key == current_key and not current[-1].implementation:
                    current.append(_signature(unit, declaration))
                    continue
                if len(current) > 1:
                    groups.append(current)
                current = [_signature(unit, declaration)] if key is not None else []
                current_key = key
            if len(current) > 1:
                groups.append(current)
        groups.sort(key=lambda group: group[0].node.start_offset)
        return groups

    return unit_memo(unit, OVERLOADS_MEMO_KEY, build)


def _differences(first: Signature, second: Signature) -> list[int]:
    """
        Parameter positions where two signatures of the same length differ (type or optionality).

        Parameters
        ----------
        first : Signature
            One signature.
        second : Signature
            The other.

        Returns
        ----------
        list[int]
            The positions.
    """
    return [index for index, (one, other) in enumerate(zip(first.parameters, second.parameters)) if one[:2] != other[:2]]


def _has_rest(signature: Signature) -> bool:
    """
        Whether a signature has a rest parameter.

        Parameters
        ----------
        signature : Signature
            The signature.

        Returns
        ----------
        bool
            True when it has.
    """
    return any(rest for _, _, rest in signature.parameters)


def _callback_arity(unit: TypeScriptUnit, first: TsNode | None, second: TsNode | None) -> bool:
    """
        Whether two callback types differ only by their number of parameters: equal return types, and the parameters
        of one are the first parameters of the other.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        first : TsNode | None
            One function type.
        second : TsNode | None
            The other.

        Returns
        ----------
        bool
            True when they do.
    """
    if first is None or second is None:
        return False
    one: Signature = _signature(unit, first)
    other: Signature = _signature(unit, second)
    if one.returns != other.returns or len(one.parameters) == len(other.parameters):
        return False
    shorter, longer = sorted((one.parameters, other.parameters), key=len)
    return longer[:len(shorter)] == shorter


class Overloads(Primitive):
    """
        Overload signatures (Do's and Don'ts `#overloads-and-callbacks`, `#ordering`, `#use-optional-parameters`,
        `#use-union-types`; More on Functions `#overload-signatures-and-the-implementation-signature`). Signatures are
        compared as normalised token text (`type_key`), never by assignability.
        (Primitive)

        Attributes
        ----------
        kind : str
            `overloads`.
        layer : Layer
            SYNTAX.
    """

    kind = "overloads"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default=OVERLOAD_CHECKS[0], choices=OVERLOAD_CHECKS, description="What the check reports."),
        ArgumentSpec("same_return_required", ArgumentType.BOOL, default=True,
                     description="Compare two overloads only when their return types are equal (trailing_parameters, single_position_union, callback_arity)."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the overloads of the selected check.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        check: str = str(run.parameters.get("check", OVERLOAD_CHECKS[0]))
        same_return: bool = bool(run.parameters.get("same_return_required", True))
        for source, unit in ts_units(run):
            for group in overload_groups(unit):
                if check == "signature_count":
                    signatures: list[Signature] = [item for item in group if not item.implementation]
                    if len(signatures) == 1 and group[-1].implementation:
                        node: TsNode = signatures[0].node
                        yield finding(source.path, node, f"{node.name} has a single overload signature above its implementation: write two or more, or none")
                    continue
                yield from self._pairs(source.path, unit, [item for item in group if not item.implementation], check, same_return)

    @staticmethod
    def _pairs(path: str, unit: TypeScriptUnit, signatures: list[Signature], check: str, same_return: bool) -> Iterator[Finding]:
        """
            Compare every pair of signatures of a group; each signature is reported once.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            signatures : list[Signature]
                Bodiless signatures, in source order.
            check : str
                The check.
            same_return : bool
                Whether return types must be equal.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        reported: set[int] = set()
        for later_index, later in enumerate(signatures):
            for earlier in signatures[:later_index]:
                returns_match: bool = earlier.returns == later.returns or not same_return
                detail: str = ""
                target: Signature = later
                if check == "trailing_parameters":
                    shorter, longer = sorted((earlier.parameters, later.parameters), key=len)
                    if (returns_match and len(shorter) < len(longer) and not _has_rest(earlier) and not _has_rest(later)
                            and [item[:2] for item in longer[:len(shorter)]] == [item[:2] for item in shorter]):
                        detail = f"differs from the overload on line {earlier.node.line} only by trailing parameters: make them optional"
                elif len(earlier.parameters) == len(later.parameters) and not _has_rest(earlier) and not _has_rest(later):
                    positions: list[int] = _differences(earlier, later)
                    if len(positions) != 1:
                        continue
                    position: int = positions[0]
                    arity: bool = _callback_arity(unit, earlier.callbacks[position], later.callbacks[position])
                    if check == "callback_arity" and returns_match and arity:
                        detail = f"differs from the overload on line {earlier.node.line} only by the arity of a callback: write one overload with the longest callback"
                    elif (check == "single_position_union" and returns_match and not arity
                          and earlier.parameters[position][0] != later.parameters[position][0]):
                        detail = f"differs from the overload on line {earlier.node.line} only at parameter {position + 1}: write one overload with a union type"
                    elif check == "general_before_specific":
                        general: str = earlier.parameters[position][0]
                        if general in GENERAL_TYPES and later.parameters[position][0] not in GENERAL_TYPES:
                            target = earlier
                            detail = f"is more general at parameter {position + 1} ({general}) than the overload on line {later.node.line}: put it after the specific one"
                if detail and id(target.node) not in reported:
                    reported.add(id(target.node))
                    subject: str = f"this overload of {target.node.name}" if target.node.name else f"this {target.node.kind.replace('_', ' ')}"
                    yield finding(path, target.node, f"{subject} {detail}")


# ---------------------------------------------------------------------------
# typescript:callback_types
# ---------------------------------------------------------------------------

def is_callback(node: TsNode) -> bool:
    """
        Whether a function type is the type of a parameter or a property (through parentheses and unions).

        Parameters
        ----------
        node : TsNode
            A `function_type`.

        Returns
        ----------
        bool
            True for a callback type.
    """
    child: TsNode = node
    parent: TsNode | None = node.parent
    while parent is not None and parent.kind in CALLBACK_WRAPPERS:
        child = parent
        parent = parent.parent
    return parent is not None and parent.kind in CALLBACK_HOLDERS and parent.fields.get("type") is child


class CallbackTypes(Primitive):
    """
        Callback types (Do's and Don'ts `#return-types-of-callbacks`, `#optional-parameters-in-callbacks`): the type of
        a parameter or a property that is a function type returning `any`, or with optional parameters.
        (Primitive)

        Attributes
        ----------
        kind : str
            `callback_types`.
        layer : Layer
            SYNTAX.
    """

    kind = "callback_types"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default=CALLBACK_CHECKS[0], choices=CALLBACK_CHECKS, description="What the check reports."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the callback types of the selected check.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        check: str = str(run.parameters.get("check", CALLBACK_CHECKS[0]))
        for source, unit in ts_units(run):
            for node in unit.nodes("function_type"):
                if not is_callback(node):
                    continue
                if check == "any_return":
                    returned: Any = node.fields.get("return_type")
                    if isinstance(returned, TsNode) and returned.kind == "keyword_type" and returned.fields.get("keyword") == "any":
                        yield finding(source.path, returned, "a callback type returns any: write void when the value is ignored", "any")
                    continue
                for parameter in node.fields.get("parameters") or ():
                    if parameter.fields.get("optional"):
                        yield finding(source.path, parameter, f"the callback parameter {parameter.name} is optional: callers may always pass it")


# Primitive instances of this family, in the order of the plan.
PRIMITIVES: tuple[Primitive, ...] = (Types(), ArrayType(), TypeParameters(), Assertions(), ApiAnnotations(), Overloads(), CallbackTypes())
