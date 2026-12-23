"""
    Primitives of the C++ addon: expressions and project family (plan 24, section 7.5). Expression primitives read the
    syntax tree (`cast`, `new_expression`, `call`, `switch`, `for_statement`...); the include primitives read the
    directive nodes and, for the PROJECT ones, the include graph of the C++ index; `file_suffix` reads file names only.
"""
import posixpath
import re
from collections.abc import Iterator, Mapping
from types import MappingProxyType
from typing import Any

from jccs_api.analysis import SourceFile
from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, ProjectView, project_view, token_finding
from jccs_cpp.constants import ADDON_NAME, CONDITIONAL_OPEN_DIRECTIVES, CONDITIONAL_TEST_DIRECTIVES, DETAIL, DETAIL_MESSAGE, INCLUDE_GROUPS, LANGUAGES, NON_IDENTIFIER
from jccs_cpp.facts import guard_of, paths_by_name, resolve_include, transitive_includes
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.classes import base_name, cpp_units, finding_at, integer_value, is_header
from jccs_cpp.settings import project_identifier, standard_of
from jccs_cpp.unit import CppUnit, project_memo


__all__ = [
    "PRIMITIVES",
    "Allocation",
    "CastStyle",
    "ConditionForm",
    "FileSuffix",
    "IncludeGraph",
    "IncludeGuard",
    "IncludeOrder",
    "IncludePosition",
    "IncrementForm",
    "LoopVariable",
    "MacroUsage",
    "MagicNumber",
    "NullPointer",
    "OwnHeader",
    "RangeFor",
    "SwitchForm",
    "base_includes",
    "ends_case",
    "include_group",
    "loop_container",
    "modified_names",
    "switch_sections",
    "value_unused",
]


# Kinds of casts `cpp:cast_style` can forbid.
CAST_KINDS: tuple[str, ...] = ("c_style", "functional_builtin", "static_cast", "const_cast", "reinterpret_cast", "dynamic_cast")

# Allocation forms `cpp:allocation` can forbid.
ALLOCATION_KINDS: tuple[str, ...] = ("new", "delete", "malloc", "calloc", "realloc", "free", "smart_pointer_new")

# C allocation functions.
C_ALLOCATORS: frozenset[str] = frozenset({"malloc", "calloc", "realloc", "free"})

# Smart pointer templates whose construction from `new` R.22 and R.23 report, and their factory function.
SMART_FACTORIES: Mapping[str, str] = MappingProxyType({"shared_ptr": "make_shared", "unique_ptr": "make_unique"})

# First standard that has `std::make_unique`.
MAKE_UNIQUE_STANDARD: int = 14

# Statement kinds that end a case without falling through.
JUMP_KINDS: frozenset[str] = frozenset({"break", "return", "throw", "continue", "goto", "co_return"})

# Functions that never return (a case that ends in a call to one of them does not fall through).
NO_RETURN_FUNCTIONS: frozenset[str] = frozenset({"exit", "abort", "terminate", "quick_exit", "_Exit"})

# Control statements whose `condition` field holds a condition.
CONDITION_HOLDERS: frozenset[str] = frozenset({"if", "while_statement", "do_statement", "for_statement", "conditional"})

# Readable name of each include group.
GROUP_LABELS: Mapping[str, str] = MappingProxyType({
    "related": "related header", "c_system": "C system header", "cpp_std": "C++ standard library header",
    "other": "other library header", "project": "project header",
})

# Suffixes a related header may drop from the stem of the source file (`foo_test.cc` -> `foo.h`).
TEST_SUFFIXES: tuple[str, ...] = ("_test", "_unittest")

# Header suffixes of the `cpp:header` kind.
HEADER_SUFFIXES: tuple[str, ...] = (".hpp", ".hh", ".hxx", ".h++", ".ipp", ".tpp", ".h")

# Placeholder pattern of `cpp:include_guard`.
PLACEHOLDER: re.Pattern[str] = re.compile(r"\{([A-Z]+)\}")

# Placeholders `cpp:include_guard` and `cpp:macro_usage` know.
PLACEHOLDERS: frozenset[str] = frozenset({"PROJECT", "PATH", "FILE"})

# An identifier in the argument of a directive (`#if FMT_SAFE_DURATION_CAST`, `defined(X)`).
DIRECTIVE_IDENTIFIER: re.Pattern[str] = re.compile(r"[A-Za-z_]\w*")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _detail(path: str, node: CppNode, detail: str, name: str | None = None) -> Finding:
    """
        Finding at the first token of a node.

        Parameters
        ----------
        path : str
            File.
        node : CppNode
            The node.
        detail : str
            `{detail}` of the message.
        name : str | None
            `{name}`.

        Returns
        ----------
        Finding
            The finding.
    """
    return Finding(path, node.line, node.column, name=name if name is not None else node.name, node_key=(node.line, node.column),
                   data=MappingProxyType({DETAIL: detail}))


def _root_name(view: ProjectView) -> str:
    """
        Name of the project root directory.

        Parameters
        ----------
        view : ProjectView
            The project.

        Returns
        ----------
        str
            The name.
    """
    root: Any = view.root
    if callable(root):
        root = root()
    return str(getattr(root, "name", "") or "")


def _directives(unit: CppUnit) -> list[CppNode]:
    """
        Directive nodes of a unit (`include`, `macro_definition`, `directive`), in source order.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        list[CppNode]
            The nodes.
    """
    return sorted((node for node in unit.tree.walk() if node.kind in ("include", "macro_definition", "directive")), key=lambda node: node.start_offset)


def _directive_token(unit: CppUnit, name: str) -> CppToken | None:
    """
        First directive token of a name (`#ifndef`), or None.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        name : str
            Directive name.

        Returns
        ----------
        CppToken | None
            The token.
    """
    return next((token for token in unit.tokens if token.kind == "directive" and token.text.lstrip("#%:").strip() == name), None)


def _identifier(text: str) -> str:
    """
        Upper-case identifier of a text: every run of non-identifier characters becomes `_`.

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        str
            The identifier part.
    """
    return NON_IDENTIFIER.sub("_", text).strip("_").upper()


def _project_paths(view: ProjectView) -> frozenset[str]:
    """
        Relative paths of the C++ files of the project.

        Parameters
        ----------
        view : ProjectView
            The project.

        Returns
        ----------
        frozenset[str]
            The paths.
    """
    return project_memo(view, "paths", lambda: frozenset(source.path for source in view.files(ADDON_NAME)))


def _paths_by_name(view: ProjectView) -> dict[str, tuple[str, ...]]:
    """
        Relative paths of the C++ files of the project by file name (`paths_by_name`), built once per run.

        Parameters
        ----------
        view : ProjectView
            The project.

        Returns
        ----------
        dict[str, tuple[str, ...]]
            Sorted paths by base name (shared: read only).
    """
    return project_memo(view, "paths_by_name", lambda: paths_by_name(_project_paths(view)))


# ---------------------------------------------------------------------------
# cpp:cast_style
# ---------------------------------------------------------------------------

class CastStyle(Primitive):
    """
        Casts of a forbidden form: C-style casts, functional casts to built-in types, and named casts (ES.49, ES.50,
        Type.1, Google casting and RTTI).
        (Primitive)

        Attributes
        ----------
        kind : str
            `cast_style`.
        layer : Layer
            SYNTAX.
    """

    kind = "cast_style"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("forbid", ArgumentType.LIST, default=("c_style", "functional_builtin"), item_type=ArgumentType.ENUM, choices=CAST_KINDS,
                     description="Cast forms reported."),
        ArgumentSpec("allow_void_cast", ArgumentType.BOOL, default=False, description="Accept the C-style cast to void, `(void)x`."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the casts of a forbidden form.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per cast.
        """
        forbid: frozenset[str] = frozenset(run.parameters.get("forbid", ()))
        allow_void: bool = bool(run.parameters.get("allow_void_cast"))
        for source, unit in cpp_units(run):
            for node in unit.nodes("cast"):
                style: str = str(node.fields.get("style", ""))
                target: str = str(node.fields.get("type", ""))
                if style == "c_style" and "c_style" in forbid and not (allow_void and target.strip() == "void"):
                    yield _detail(source.path, node, f"C-style cast to {target}", name=target)
                elif style == "functional" and node.fields.get("builtin") and "functional_builtin" in forbid:
                    yield _detail(source.path, node, f"functional cast to the built-in type {target}", name=target)
                elif style == "named" and str(node.fields.get("operator", "")) in forbid:
                    yield _detail(source.path, node, f"{node.fields.get('operator')}<{target}>", name=str(node.fields.get("operator")))


# ---------------------------------------------------------------------------
# cpp:null_pointer
# ---------------------------------------------------------------------------

def _is_zero(node: Any) -> bool:
    """
        Whether an expression is the literal `0`.

        Parameters
        ----------
        node : Any
            The expression.

        Returns
        ----------
        bool
            True for `0`.
    """
    return isinstance(node, CppNode) and node.kind == "number" and str(node.fields.get("text", "")) == "0"


class NullPointer(Primitive):
    """
        Null pointers written `NULL` (ES.47, Google), and the literal `0` used as a pointer: assigned to, compared with
        or returned as a variable or function the same file declares as a pointer (heuristic).
        (Primitive)

        Attributes
        ----------
        kind : str
            `null_pointer`.
        layer : Layer
            SYNTAX.
    """

    kind = "null_pointer"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("forbid_null", ArgumentType.BOOL, default=True, description="Report the NULL macro."),
        ArgumentSpec("forbid_zero", ArgumentType.ENUM, default="heuristic", choices=("heuristic", "off"), description="Report 0 used as a pointer."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report `NULL` and `0` used as null pointers.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for source, unit in cpp_units(run):
            if run.parameters.get("forbid_null", True):
                for token in unit.tokens:
                    if token.kind == "identifier" and token.text == "NULL" and not token.in_directive:
                        yield token_finding(source.path, token, data=MappingProxyType({DETAIL: "NULL used as a null pointer: write nullptr"}))
            if run.parameters.get("forbid_zero", "heuristic") == "heuristic":
                yield from self._zeros(source.path, unit)

    @staticmethod
    def _zeros(path: str, unit: CppUnit) -> Iterator[Finding]:
        """
            Report `0` used as a pointer of the file.

            Parameters
            ----------
            path : str
                File.
            unit : CppUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        pointers: set[str] = {str(node.name) for node in unit.nodes("declarator", "parameter") if "*" in str(node.fields.get("pointer", "")) and node.name}
        message: str = "0 used as a null pointer: write nullptr"
        for node in unit.tree.walk():
            if node.kind == "declarator" and node.name in pointers and "*" in str(node.fields.get("pointer", "")):
                initializer: Any = node.fields.get("initializer")
                if isinstance(initializer, CppNode) and _is_zero(initializer.fields.get("value")):
                    yield _detail(path, initializer.fields["value"], message, name=node.name)
            elif node.kind == "binary" and node.fields.get("operator") in ("=", "==", "!="):
                left: Any = node.fields.get("left")
                right: Any = node.fields.get("right")
                for named, other in ((left, right), (right, left)):
                    if isinstance(named, CppNode) and named.kind == "identifier" and named.name in pointers and _is_zero(other):
                        yield _detail(path, other, message, name=named.name)
            elif node.kind == "return" and _is_zero(node.fields.get("value")):
                function: CppNode | None = node.nearest("function_definition", "lambda")
                if function is not None and function.kind == "function_definition" and "*" in str(function.fields.get("pointer", "")):
                    yield _detail(path, node.fields["value"], message, name=function.name)


# ---------------------------------------------------------------------------
# cpp:allocation
# ---------------------------------------------------------------------------

def _smart_pointer(node: CppNode) -> str | None:
    """
        Smart pointer template a `new` expression is handed to directly (`std::shared_ptr<T>(new T)`,
        `std::unique_ptr<T> p(new T)`), or None.

        Parameters
        ----------
        node : CppNode
            A `new_expression`.

        Returns
        ----------
        str | None
            `shared_ptr` or `unique_ptr`.
    """
    parent: CppNode | None = node.parent
    if parent is not None and parent.kind == "braced_init":
        parent = parent.parent
    if parent is None:
        return None
    if parent.kind == "call":
        name: str = base_name(str(parent.fields.get("name", "")))
        return name if name in SMART_FACTORIES else None
    if parent.kind == "initializer" and parent.parent is not None and parent.parent.kind == "declarator":
        declaration: CppNode | None = parent.parent.parent
        if declaration is not None and parent.fields.get("style") != "=":
            name = base_name(str(declaration.fields.get("type", "")))
            return name if name in SMART_FACTORIES else None
    return None


class Allocation(Primitive):
    """
        Explicit memory management: `new` and `delete` (ES.60), the C allocation functions (R.10), and smart pointers
        built from `new` instead of `make_shared` (R.22) or `make_unique` (R.23, from C++14).
        (Primitive)

        Attributes
        ----------
        kind : str
            `allocation`.
        layer : Layer
            SYNTAX.
    """

    kind = "allocation"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("forbid", ArgumentType.LIST, default=ALLOCATION_KINDS, item_type=ArgumentType.ENUM, choices=ALLOCATION_KINDS,
                     description="Allocation forms reported."),
        ArgumentSpec("smart_pointers", ArgumentType.LIST, default=tuple(SMART_FACTORIES), item_type=ArgumentType.ENUM, choices=tuple(SMART_FACTORIES),
                     description="Smart pointers whose construction from new `smart_pointer_new` reports."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the forbidden allocation forms.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        forbid: frozenset[str] = frozenset(run.parameters.get("forbid", ()))
        smart: set[str] = set(run.parameters.get("smart_pointers", ()))
        if standard_of(project_view(run).settings(ADDON_NAME)) < MAKE_UNIQUE_STANDARD:
            smart.discard("unique_ptr")
        for source, unit in cpp_units(run):
            for node in unit.tree.walk():
                if node.kind == "new_expression" and not node.fields.get("placement"):
                    pointer: str | None = _smart_pointer(node) if "smart_pointer_new" in forbid else None
                    if pointer in smart:
                        yield _detail(source.path, node, f"{pointer} built from new: use std::{SMART_FACTORIES[str(pointer)]}", name=pointer)
                    if "new" in forbid:
                        yield _detail(source.path, node, f"naked new of {node.fields.get('type', '')}", name="new")
                elif node.kind == "delete_expression" and "delete" in forbid:
                    yield _detail(source.path, node, "naked delete", name="delete")
                elif node.kind == "call":
                    called: str = str(node.fields.get("name", ""))
                    plain: str = called.removeprefix("::").removeprefix("std::")
                    if plain in C_ALLOCATORS and plain in forbid and not node.fields.get("member"):
                        yield _detail(source.path, node, f"call to {called}", name=called)


# ---------------------------------------------------------------------------
# cpp:macro_usage
# ---------------------------------------------------------------------------

def _guard_macro(unit: CppUnit) -> str:
    """
        Macro of the `#ifndef` include guard of a file ("" without one).

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        str
            The macro.
    """
    return str(guard_of(unit.tokens).get("macro", ""))


def _macro_body(unit: CppUnit, node: CppNode) -> list[CppToken]:
    """
        Replacement list of a macro definition (its tokens after the name and the parameters, trivia excluded).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            A `macro_definition`.

        Returns
        ----------
        list[CppToken]
            The tokens.
    """
    return [token for token in unit.tokens[node.first.index:node.last.index + 1] if token.in_macro_body and token.kind not in ("whitespace", "comment", "line_splice")] \
        if node.first is not None and node.last is not None else []


def _expand(pattern: str, values: Mapping[str, str]) -> str:
    """
        Replace the placeholders of a name pattern and turn the result into an identifier (`__` collapsed).

        Parameters
        ----------
        pattern : str
            Pattern such as `{PROJECT}_{PATH}_{FILE}_H_`.
        values : Mapping[str, str]
            Placeholder values.

        Returns
        ----------
        str
            The name.
    """
    text: str = PLACEHOLDER.sub(lambda match: values.get(match.group(1), ""), pattern)
    return re.sub(r"_{2,}", "_", NON_IDENTIFIER.sub("_", text)).lstrip("_")


def _check_placeholders(pattern: str) -> None:
    """
        Refuse a pattern with an unknown placeholder.

        Parameters
        ----------
        pattern : str
            The pattern.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ValueError
            A placeholder is unknown.
    """
    unknown: list[str] = sorted(set(PLACEHOLDER.findall(pattern)) - PLACEHOLDERS)
    if unknown:
        raise ValueError(f"unknown placeholder {{{unknown[0]}}} in '{pattern}' (known: {{PROJECT}}, {{PATH}}, {{FILE}})")


class MacroUsage(Primitive):
    """
        Macro definitions: object-like macros with a value and function-like macros (ES.31, Enum.1), macros defined in
        headers or never `#undef`ined, and exported macros without the project prefix (Google preprocessor macros).
        The include guard macro is never reported, and an object-like macro that a conditional directive of its file
        tests (`#if X`, `#ifdef X`, `defined(X)`) is a configuration switch, not a constant (plan 37, HARDEN-23).
        `integer_only` and `skip_integers` split the object-like macros between two checks, so that a macro gets one
        finding.
        (Primitive)

        Attributes
        ----------
        kind : str
            `macro_usage`.
        layer : Layer
            TOKENS.
    """

    kind = "macro_usage"
    layer = Layer.TOKENS
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("forbid_object_like_values", ArgumentType.BOOL, default=True, description="Report object-like macros with a replacement list."),
        ArgumentSpec("integer_only", ArgumentType.BOOL, default=False, description="With forbid_object_like_values: only macros whose value is an integer literal."),
        ArgumentSpec("skip_integers", ArgumentType.BOOL, default=False,
                     description="With forbid_object_like_values: leave out the macros whose value is an integer literal (an integer_only check reports them)."),
        ArgumentSpec("forbid_function_like", ArgumentType.BOOL, default=True, description="Report function-like macros."),
        ArgumentSpec("allow", ArgumentType.WORD_SET, default=frozenset(), description="Macro names never reported (lower-cased)."),
        ArgumentSpec("in_headers", ArgumentType.ENUM, default="allow", choices=("allow", "forbid_except_guard"), description="Report macros defined in headers."),
        ArgumentSpec("require_undef", ArgumentType.BOOL, default=False, description="Report macros not #undef-ined later in the same file."),
        ArgumentSpec("prefix", ArgumentType.STR, default="", description="Prefix of exported macros (defined in a header, never #undef-ined); `{PROJECT}_` allowed."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def validate(self, parameters: Mapping[str, Any], check: Any) -> None:
        """
            Refuse an unknown placeholder in `prefix`.

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound parameters.
            check : Any
                The check.

            Returns
            ----------
            None
                Nothing.
        """
        _check_placeholders(str(parameters.get("prefix", "") or ""))

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the macro definitions the parameters forbid.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: Mapping[str, Any] = run.parameters
        allow: frozenset[str] = frozenset(parameters.get("allow", frozenset()))
        view: ProjectView = project_view(run)
        prefix_pattern: str = str(parameters.get("prefix", "") or "")
        prefix: str = _expand(prefix_pattern, {"PROJECT": project_identifier(view.settings(ADDON_NAME), _root_name(view))}) if prefix_pattern else ""
        if prefix_pattern.endswith("_") and not prefix.endswith("_"):
            prefix += "_"
        for source, unit in cpp_units(run):
            guard: str = _guard_macro(unit)
            directives: list[CppNode] = _directives(unit)
            tested: frozenset[str] = _tested_macros(directives)
            header: bool = is_header(source)
            for position, node in enumerate(directives):
                name: str = str(node.fields.get("name", ""))
                if node.kind != "macro_definition" or not name or name == guard or name.lower() in allow:
                    continue
                undefined: bool = any(later.kind == "directive" and later.fields.get("name") == "undef"
                                      and str(later.fields.get("argument", "")).split(" ")[0] == name for later in directives[position + 1:])
                body: list[CppToken] = _macro_body(unit, node)
                if node.fields.get("function_like"):
                    if parameters.get("forbid_function_like", True):
                        yield finding_at(source.path, node, f"function-like macro {name}: use a function or a template", name=name)
                elif body and parameters.get("forbid_object_like_values", True) and name not in tested:
                    integer: bool = integer_value(_number_node(body)) is not None
                    if (integer or not parameters.get("integer_only")) and not (integer and parameters.get("skip_integers")):
                        what: str = "an integer constant: use an enumeration or a constexpr" if integer else "a constant: use a constexpr or const variable"
                        yield finding_at(source.path, node, f"macro {name} defines {what}", name=name)
                if parameters.get("in_headers") == "forbid_except_guard" and header:
                    yield finding_at(source.path, node, f"macro {name} is defined in a header", name=name)
                if parameters.get("require_undef") and not undefined:
                    yield finding_at(source.path, node, f"macro {name} is never #undef-ined after its use", name=name)
                if prefix and header and not undefined and not name.startswith(prefix):
                    yield finding_at(source.path, node, f"exported macro {name} does not start with {prefix}", name=name)


def _tested_macros(directives: list[CppNode]) -> frozenset[str]:
    """
        Names a conditional directive of a file tests (`#if X`, `#elif X > 1`, `#ifdef X`, `#if defined(X)`).

        Parameters
        ----------
        directives : list[CppNode]
            Directive nodes of the file.

        Returns
        ----------
        frozenset[str]
            The names.
    """
    return frozenset(name for node in directives if node.kind == "directive" and node.fields.get("name") in CONDITIONAL_TEST_DIRECTIVES
                     for name in DIRECTIVE_IDENTIFIER.findall(str(node.fields.get("argument", ""))))


def _number_node(tokens: list[CppToken]) -> CppNode | None:
    """
        Number node of a macro body that is a single integer literal (optionally signed or in parentheses).

        Parameters
        ----------
        tokens : list[CppToken]
            Replacement list.

        Returns
        ----------
        CppNode | None
            A `number` (or `unary`) node, or None.
    """
    texts: list[CppToken] = [token for token in tokens if token.text not in ("(", ")")]
    if len(texts) == 1 and texts[0].kind == "number":
        return CppNode("number", texts[0], texts[0], (), text=texts[0].text)
    if len(texts) == 2 and texts[0].text in ("-", "+") and texts[1].kind == "number":
        return CppNode("unary", texts[0], texts[1], (CppNode("number", texts[1], texts[1], (), text=texts[1].text),), operator=texts[0].text,
                       operand=CppNode("number", texts[1], texts[1], (), text=texts[1].text), postfix=False)
    return None


# ---------------------------------------------------------------------------
# cpp:magic_number
# ---------------------------------------------------------------------------

def _number_value(text: str) -> float | None:
    """
        Numeric value of a literal text (separators and suffixes removed), or None.

        Parameters
        ----------
        text : str
            The literal.

        Returns
        ----------
        float | None
            The value.
    """
    cleaned: str = text.replace("'", "")
    integer: int | None = integer_value(CppNode("number", None, None, (), text=cleaned))
    if integer is not None:
        return float(integer)
    try:
        return float(re.sub(r"[fFlL]+$", "", cleaned))
    except ValueError:
        return None


def _skipped(node: CppNode, skip: frozenset[str]) -> bool:
    """
        Whether a number lies in a context `cpp:magic_number` skips.

        Parameters
        ----------
        node : CppNode
            A `number` node.
        skip : frozenset[str]
            Skipped contexts.

        Returns
        ----------
        bool
            True when skipped.
    """
    ancestor: CppNode | None = node.parent
    while ancestor is not None:
        kind: str = ancestor.kind
        if kind == "enumerator" and "enumerator" in skip:
            return True
        if kind == "template_id" and "template_argument" in skip:
            return True
        if kind in ("static_assert", "attribute"):
            return True
        if kind == "case" and "case_label" in skip:
            return True
        if kind == "declarator" and ancestor.parent is not None:
            declaration: CppNode = ancestor.parent
            specifiers: frozenset[str] = declaration.fields.get("specifiers", frozenset())
            constant: bool = "const" in specifiers or "constexpr" in specifiers or "constinit" in specifiers
            if constant and "constant_initializer" in skip:
                return True
            if declaration.kind == "field_declaration" and "default_member_initializer" in skip:
                return True
        if kind in ("function_definition", "lambda", "block"):
            return False
        ancestor = ancestor.parent
    return False


class MagicNumber(Primitive):
    """
        Literal numbers in code other than the allowed ones (ES.45), outside constant initialisers, enumerators, default
        member initialisers and template arguments.
        (Primitive)

        Attributes
        ----------
        kind : str
            `magic_number`.
        layer : Layer
            SYNTAX.
    """

    kind = "magic_number"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("allow", ArgumentType.LIST, default=("0", "1"), description="Literal values never reported."),
        ArgumentSpec("skip_contexts", ArgumentType.LIST, item_type=ArgumentType.ENUM,
                     default=("constant_initializer", "enumerator", "default_member_initializer", "template_argument"),
                     choices=("constant_initializer", "enumerator", "default_member_initializer", "template_argument", "case_label"),
                     description="Contexts where literals are never reported."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report magic numbers.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per literal.
        """
        allowed: set[float] = {value for value in (_number_value(str(item)) for item in run.parameters.get("allow", ())) if value is not None}
        skip: frozenset[str] = frozenset(run.parameters.get("skip_contexts", ()))
        for source, unit in cpp_units(run):
            for node in unit.nodes("number"):
                text: str = str(node.fields.get("text", ""))
                value: float | None = _number_value(text)
                if value is None or value in allowed or _skipped(node, skip):
                    continue
                yield _detail(source.path, node, f"magic number {text}: name it with a constant", name=text)


# ---------------------------------------------------------------------------
# cpp:range_for
# ---------------------------------------------------------------------------

def loop_container(condition: Any, variable: str) -> str | None:
    """
        Container a loop condition bounds an index by (`i < v.size()`, `i != std::size(v)`), or None.

        Parameters
        ----------
        condition : Any
            The condition.
        variable : str
            Loop index.

        Returns
        ----------
        str | None
            The container name.
    """
    if not isinstance(condition, CppNode) or condition.kind != "binary" or condition.fields.get("operator") not in ("<", "!="):
        return None
    left: Any = condition.fields.get("left")
    right: Any = condition.fields.get("right")
    if not isinstance(left, CppNode) or left.kind != "identifier" or left.name != variable or not isinstance(right, CppNode) or right.kind != "call":
        return None
    callee: Any = right.fields.get("callee")
    arguments: list[Any] = list(right.fields.get("arguments", ()))
    if right.fields.get("member") and isinstance(callee, CppNode) and callee.fields.get("operator") == "." and not arguments:
        receiver: Any = callee.fields.get("left")
        member: Any = callee.fields.get("right")
        if isinstance(receiver, CppNode) and receiver.kind == "identifier" and isinstance(member, CppNode) and member.name in ("size", "length"):
            return receiver.name
    if str(right.fields.get("name", "")) in ("std::size", "size") and len(arguments) == 1 and isinstance(arguments[0], CppNode) and arguments[0].kind == "identifier":
        return arguments[0].name
    return None


def modified_names(node: CppNode) -> Iterator[tuple[str, CppNode]]:
    """
        Names an expression or statement modifies directly (assignment targets, `++` and `--` operands).

        Parameters
        ----------
        node : CppNode
            The subtree.

        Returns
        ----------
        Iterator[tuple[str, CppNode]]
            (name, modifying node) pairs.
    """
    for item in node.walk():
        target: Any = None
        if item.kind == "binary" and item.fields.get("assignment"):
            target = item.fields.get("left")
        elif item.kind == "unary" and item.fields.get("operator") in ("++", "--"):
            target = item.fields.get("operand")
        if isinstance(target, CppNode) and target.kind == "identifier" and target.name:
            yield target.name, item


class RangeFor(Primitive):
    """
        Index loops over a whole container that a range-for would write (ES.71): `for (... i = 0; i < v.size(); ++i)`
        whose body uses the index only as `v[i]` and never changes it.
        (Primitive)

        Attributes
        ----------
        kind : str
            `range_for`.
        layer : Layer
            SYNTAX.
    """

    kind = "range_for"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("min_standard", ArgumentType.INT, default=11, minimum=11, maximum=23, description="Standard from which the loops are reported."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the index loops a range-for would write.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per loop.
        """
        if standard_of(project_view(run).settings(ADDON_NAME)) < int(run.parameters.get("min_standard", 11)):
            return
        for source, unit in cpp_units(run):
            for node in unit.nodes("for_statement"):
                init: Any = node.fields.get("init")
                body: Any = node.fields.get("body")
                if not isinstance(init, CppNode) or init.kind != "variable_declaration" or not isinstance(body, CppNode):
                    continue
                declarators: list[CppNode] = [child for child in init.children if child.kind == "declarator"]
                if len(declarators) != 1:
                    continue
                variable: str = str(declarators[0].name)
                initializer: Any = declarators[0].fields.get("initializer")
                if not isinstance(initializer, CppNode) or integer_value(initializer.fields.get("value")) != 0:
                    continue
                container: str | None = loop_container(node.fields.get("condition"), variable)
                increment: Any = node.fields.get("increment")
                if container is None or not isinstance(increment, CppNode) or increment.kind != "unary" or increment.fields.get("operator") != "++":
                    continue
                if any(name == variable for name, _ in modified_names(body)):
                    continue
                uses: list[CppNode] = [item for item in body.walk() if item.kind == "identifier" and item.name == variable]
                if uses and all(self._subscript(use, container) for use in uses):
                    yield _detail(source.path, node, f"loop over every element of {container} by index: use a range-for", name=container)

    @staticmethod
    def _subscript(use: CppNode, container: str) -> bool:
        """
            Whether an index use is `container[index]`.

            Parameters
            ----------
            use : CppNode
                The identifier node.
            container : str
                Container name.

            Returns
            ----------
            bool
                True for a subscript of the container.
        """
        parent: CppNode | None = use.parent
        if parent is None or parent.kind != "binary" or parent.fields.get("operator") != "[]" or parent.fields.get("right") is not use:
            return False
        left: Any = parent.fields.get("left")
        return isinstance(left, CppNode) and left.kind == "identifier" and left.name == container


# ---------------------------------------------------------------------------
# cpp:switch_form
# ---------------------------------------------------------------------------

def ends_case(node: CppNode) -> bool:
    """
        Whether a statement never falls through to the next statement: jumps, `[[fallthrough]];`, calls of functions
        that never return, blocks ending in one, and `if`/`else` whose both branches terminate.

        Parameters
        ----------
        node : CppNode
            A statement.

        Returns
        ----------
        bool
            True when the statement ends the case.
    """
    if node.kind in JUMP_KINDS:
        return True
    if node.kind == "expression_statement":
        expression: Any = node.fields.get("expression")
        if node.fields.get("empty") and any(child.kind == "attribute" and "fallthrough" in child.fields.get("names", ()) for child in node.children):
            return True
        if isinstance(expression, CppNode) and expression.kind == "throw":
            return True
        if isinstance(expression, CppNode) and expression.kind == "call":
            return base_name(str(expression.fields.get("name", ""))) in NO_RETURN_FUNCTIONS
        return False
    if node.kind == "block":
        statements: list[CppNode] = [child for child in node.children if child.kind not in ("comment", "directive")]
        return bool(statements) and ends_case(statements[-1])
    if node.kind == "if":
        then: Any = node.fields.get("then")
        other: Any = node.fields.get("else_")
        if isinstance(other, CppNode) and other.kind == "else":
            branch: list[CppNode] = [child for child in other.children if child.kind != "comment"]
            other = branch[-1] if branch else None
        return isinstance(then, CppNode) and isinstance(other, CppNode) and ends_case(then) and ends_case(other)
    return False


def switch_sections(body: CppNode) -> list[tuple[list[CppNode], list[CppNode]]]:
    """
        Sections of a switch body: the labels (`case`, `default`) and the statements after them.

        Parameters
        ----------
        body : CppNode
            The switch block.

        Returns
        ----------
        list[tuple[list[CppNode], list[CppNode]]]
            (labels, statements) pairs.
    """
    sections: list[tuple[list[CppNode], list[CppNode]]] = []
    for child in body.children:
        if child.kind in ("comment", "directive"):
            continue
        if child.kind in ("case", "default"):
            if not sections or sections[-1][1]:
                sections.append(([], []))
            sections[-1][0].append(child)
        elif sections:
            sections[-1][1].append(child)
    return sections


class SwitchForm(Primitive):
    """
        Switch statements: implicit fallthrough from a non-empty case (ES.78, Google), and switches without `default`
        that are not on an enumeration of the project (Google; heuristic: every case label names an enumerator).
        (Primitive)

        Attributes
        ----------
        kind : str
            `switch_form`.
        layer : Layer
            SYNTAX.
    """

    kind = "switch_form"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("fallthrough", ArgumentType.ENUM, default="annotated", choices=("annotated", "ignore"),
                     description="`annotated`: report a non-empty case that falls through without [[fallthrough]]."),
        ArgumentSpec("require_default", ArgumentType.BOOL, default=False, description="Report a switch without default that is not on an enumeration."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report fallthroughs and missing defaults.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        enumerators: tuple[frozenset[str], frozenset[str]] | None = None
        for source, unit in cpp_units(run):
            for node in unit.nodes("switch"):
                body: Any = node.fields.get("body")
                if not isinstance(body, CppNode) or body.kind != "block":
                    continue
                sections: list[tuple[list[CppNode], list[CppNode]]] = switch_sections(body)
                if run.parameters.get("fallthrough", "annotated") == "annotated":
                    for (labels, statements), following in zip(sections, sections[1:]):
                        if statements and not ends_case(statements[-1]):
                            yield _detail(source.path, following[0][0], "implicit fallthrough into this case: end the previous case or write [[fallthrough]];")
                if run.parameters.get("require_default") and not any(label.kind == "default" for labels, _ in sections for label in labels):
                    if enumerators is None:
                        view: ProjectView = project_view(run)
                        enumerators = project_memo(view, "enumerations", lambda: self._enumerations(view))
                    if not self._on_enumeration([label for labels, _ in sections for label in labels], enumerators):
                        yield _detail(source.path, node, "switch without a default case", name="switch")

    @staticmethod
    def _enumerations(view: ProjectView) -> tuple[frozenset[str], frozenset[str]]:
        """
            Names of the enumerations and of the enumerators of the C++ files of the project.

            Parameters
            ----------
            view : ProjectView
                The project.

            Returns
            ----------
            tuple[frozenset[str], frozenset[str]]
                (enumeration names, enumerator names).
        """
        enums: set[str] = set()
        values: set[str] = set()
        for source in view.files(ADDON_NAME):
            unit: Any = view.unit(source.path)
            if not isinstance(unit, CppUnit):
                continue
            for node in unit.nodes("enum_definition"):
                if node.name:
                    enums.add(node.name)
                values.update(str(child.name) for child in node.children if child.kind == "enumerator")
        return frozenset(enums), frozenset(values)

    @staticmethod
    def _on_enumeration(labels: list[CppNode], enumerations: tuple[frozenset[str], frozenset[str]]) -> bool:
        """
            Whether every case label names an enumerator of the project (`kRed`, `Color::kRed`).

            Parameters
            ----------
            labels : list[CppNode]
                The case labels.
            enumerations : tuple[frozenset[str], frozenset[str]]
                (enumeration names, enumerator names).

            Returns
            ----------
            bool
                True for a switch on an enumeration.
        """
        enums, values = enumerations
        if not labels:
            return False
        for label in labels:
            value: Any = label.fields.get("value")
            if not isinstance(value, CppNode) or not value.name:
                return False
            parts: list[str] = str(value.name).split("::")
            if value.kind == "qualified_name" and len(parts) >= 2 and (parts[-2] in enums or parts[-1] in values):
                continue
            if value.kind == "identifier" and value.name in values:
                continue
            return False
        return True


# ---------------------------------------------------------------------------
# cpp:loop_variable, cpp:condition_form, cpp:increment_form
# ---------------------------------------------------------------------------

class LoopVariable(Primitive):
    """
        Loop control variables of a `for` statement modified both in its increment and in its body (ES.86): direct
        assignments and `++`/`--` only.
        (Primitive)

        Attributes
        ----------
        kind : str
            `loop_variable`.
        layer : Layer
            SYNTAX.
    """

    kind = "loop_variable"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the modifications of loop control variables in loop bodies.

            Parameters
            ----------
            run : CheckRun
                Project and files.

            Returns
            ----------
            Iterator[Finding]
                One finding per modification.
        """
        for source, unit in cpp_units(run):
            for node in unit.nodes("for_statement"):
                increment: Any = node.fields.get("increment")
                body: Any = node.fields.get("body")
                if not isinstance(increment, CppNode) or not isinstance(body, CppNode):
                    continue
                controlled: frozenset[str] = frozenset(name for name, _ in modified_names(increment))
                for name, item in modified_names(body):
                    if name in controlled:
                        yield _detail(source.path, item, f"loop control variable {name} is modified in the loop body", name=name)


def _conditions(node: Any) -> Iterator[CppNode]:
    """
        The comparisons of a condition: the condition itself and the operands of `&&`, `||` and `!` in it.

        Parameters
        ----------
        node : Any
            A condition.

        Returns
        ----------
        Iterator[CppNode]
            The nodes.
    """
    if not isinstance(node, CppNode):
        return
    yield node
    if node.kind == "binary" and node.fields.get("operator") in ("&&", "||"):
        yield from _conditions(node.fields.get("left"))
        yield from _conditions(node.fields.get("right"))
    elif node.kind == "unary" and node.fields.get("operator") == "!":
        yield from _conditions(node.fields.get("operand"))


class ConditionForm(Primitive):
    """
        Redundant `==` and `!=` comparisons with `true`, `false` or `nullptr` in conditions (ES.87).
        (Primitive)

        Attributes
        ----------
        kind : str
            `condition_form`.
        layer : Layer
            SYNTAX.
    """

    kind = "condition_form"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("forbid_compare_to", ArgumentType.LIST, default=("true", "false", "nullptr"), item_type=ArgumentType.ENUM,
                     choices=("true", "false", "nullptr"), description="Values a condition must not compare with."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the redundant comparisons.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per comparison.
        """
        forbidden: frozenset[str] = frozenset(run.parameters.get("forbid_compare_to", ()))
        for source, unit in cpp_units(run):
            for holder in unit.tree.walk():
                if holder.kind not in CONDITION_HOLDERS:
                    continue
                for node in _conditions(holder.fields.get("condition")):
                    if node.kind != "binary" or node.fields.get("operator") not in ("==", "!="):
                        continue
                    for side in (node.fields.get("left"), node.fields.get("right")):
                        if isinstance(side, CppNode) and side.kind == "identifier" and side.fields.get("keyword") and side.name in forbidden:
                            yield _detail(source.path, node, f"redundant {node.fields.get('operator')} {side.name} in a condition", name=side.name)
                            break


def value_unused(node: CppNode) -> bool:
    """
        Whether the value of an expression is discarded: an expression statement, the increment of a `for`, or an
        operand of a comma operator whose value is discarded.

        Parameters
        ----------
        node : CppNode
            The expression.

        Returns
        ----------
        bool
            True when unused.
    """
    parent: CppNode | None = node.parent
    if parent is None:
        return False
    if parent.kind == "expression_statement":
        return True
    if parent.kind == "for_statement" and parent.fields.get("increment") is node:
        return True
    if parent.kind == "binary" and parent.fields.get("operator") == "," and not parent.fields.get("parenthesised"):
        return value_unused(parent)
    return False


class IncrementForm(Primitive):
    """
        Postfix `++` and `--` whose value is unused (Google preincrement and predecrement).
        (Primitive)

        Attributes
        ----------
        kind : str
            `increment_form`.
        layer : Layer
            SYNTAX.
    """

    kind = "increment_form"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("prefer", ArgumentType.ENUM, default="prefix", choices=("prefix",), description="Form required when the value is unused."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the postfix increments and decrements whose value is unused.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per operator.
        """
        for source, unit in cpp_units(run):
            for node in unit.nodes("unary"):
                operator: str = str(node.fields.get("operator", ""))
                if operator in ("++", "--") and node.fields.get("postfix") and value_unused(node):
                    operand: Any = node.fields.get("operand")
                    name: str = operand.name if isinstance(operand, CppNode) and operand.name else "x"
                    yield _detail(source.path, node, f"{name}{operator} with its value unused: write {operator}{name}", name=name)


# ---------------------------------------------------------------------------
# cpp:include_guard, cpp:include_position, cpp:include_order
# ---------------------------------------------------------------------------

class IncludeGuard(Primitive):
    """
        Include guard of headers (SF.8, Google define guard): a `#define` guard, `#pragma once`, or either; optionally
        a guard macro named after a pattern of `{PROJECT}`, `{PATH}` and `{FILE}`.
        (Primitive)

        Attributes
        ----------
        kind : str
            `include_guard`.
        layer : Layer
            TOKENS.
    """

    kind = "include_guard"
    layer = Layer.TOKENS
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("style", ArgumentType.ENUM, default="guard", choices=("guard", "pragma_once", "either"), description="Accepted protection."),
        ArgumentSpec("pattern", ArgumentType.STR, default="any", description="Guard macro name: `any`, or a pattern such as {PROJECT}_{PATH}_{FILE}_H_."),
        ArgumentSpec("strip_dirs", ArgumentType.LIST, default=(), description="Leading directories left out of {PATH}."),
    )
    data_keys = frozenset({DETAIL, "expected"})
    default_message = DETAIL_MESSAGE

    def validate(self, parameters: Mapping[str, Any], check: Any) -> None:
        """
            Refuse an unknown placeholder in `pattern`.

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound parameters.
            check : Any
                The check.

            Returns
            ----------
            None
                Nothing.
        """
        _check_placeholders(str(parameters.get("pattern", "any") or "any"))

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report headers without the expected protection or with a wrongly named guard.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                At most one finding per header.
        """
        view: ProjectView = project_view(run)
        style: str = str(run.parameters.get("style", "guard"))
        pattern: str = str(run.parameters.get("pattern", "any") or "any")
        project: str | None = None
        for source, unit in cpp_units(run):
            if not is_header(source):
                continue
            found: dict[str, str] = guard_of(unit.tokens)
            expected: str = ""
            if pattern != "any":
                if project is None:
                    project = project_identifier(view.settings(ADDON_NAME), _root_name(view))
                expected = self.expected_guard(source.path, pattern, project, tuple(run.parameters.get("strip_dirs", ())))
            if found["style"] == "none" and style != "pragma_once":
                suggestion: str = f" #ifndef {expected}" if expected else " #define guard"
                yield Finding(source.path, 1, 1, name=source.path, data=MappingProxyType({DETAIL: f"header has no include guard: add a{suggestion}", "expected": expected}))
            elif found["style"] == "none":
                yield Finding(source.path, 1, 1, name=source.path, data=MappingProxyType({DETAIL: "header has no #pragma once", "expected": "#pragma once"}))
            elif found["style"] == "pragma_once" and style == "guard":
                token: CppToken | None = _directive_token(unit, "pragma")
                line, column = (token.line, token.column) if token is not None else (1, 1)
                yield Finding(source.path, line, column, name=source.path,
                              data=MappingProxyType({DETAIL: "#pragma once is not standard: use a #define guard", "expected": expected}))
            elif found["style"] == "guard" and style == "pragma_once":
                token = _directive_token(unit, "ifndef") or _directive_token(unit, "if")
                line, column = (token.line, token.column) if token is not None else (1, 1)
                yield Finding(source.path, line, column, name=found["macro"], data=MappingProxyType({DETAIL: "use #pragma once", "expected": "#pragma once"}))
            elif found["style"] == "guard" and expected and found["macro"] != expected:
                token = _directive_token(unit, "ifndef") or _directive_token(unit, "if")
                line, column = (token.line, token.column) if token is not None else (1, 1)
                yield Finding(source.path, line, column, name=found["macro"],
                              data=MappingProxyType({DETAIL: f"include guard {found['macro']} should be {expected}", "expected": expected}))

    @staticmethod
    def expected_guard(path: str, pattern: str, project: str, strip_dirs: tuple[str, ...]) -> str:
        """
            Guard macro a header must use.

            Parameters
            ----------
            path : str
                Relative path of the header.
            pattern : str
                Pattern with `{PROJECT}`, `{PATH}`, `{FILE}`.
            project : str
                `{PROJECT}` value.
            strip_dirs : tuple[str, ...]
                Leading directories removed from `{PATH}`.

            Returns
            ----------
            str
                The macro name.
        """
        parts: list[str] = path.split("/")
        directories: list[str] = parts[:-1]
        while directories and directories[0] in strip_dirs:
            directories.pop(0)
        stem: str = posixpath.splitext(parts[-1])[0]
        return _expand(pattern, {"PROJECT": project, "PATH": _identifier("_".join(directories)), "FILE": _identifier(stem)}).upper()


class IncludePosition(Primitive):
    """
        `#include` directives after the first declaration of a file (SF.4); other directives before an include (guards,
        `#pragma once`, `#define`) are accepted.
        (Primitive)

        Attributes
        ----------
        kind : str
            `include_position`.
        layer : Layer
            TOKENS.
    """

    kind = "include_position"
    layer = Layer.TOKENS
    languages = LANGUAGES
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the includes that follow code.

            Parameters
            ----------
            run : CheckRun
                Project and files.

            Returns
            ----------
            Iterator[Finding]
                One finding per late include.
        """
        for source, unit in cpp_units(run):
            code: CppToken | None = next((token for token in unit.tokens if token.is_significant), None)
            if code is None:
                continue
            for node in _directives(unit):
                if node.kind == "include" and node.start_offset > code.offset:
                    yield _detail(source.path, node, f"#include {node.fields.get('text', '')} after the first declaration (line {code.line})",
                                  name=str(node.fields.get("target", "")))


def include_group(source: SourceFile, node: CppNode, resolved: bool) -> str:
    """
        Group of an include in the Google order.

        Parameters
        ----------
        source : SourceFile
            Including file.
        node : CppNode
            The `include` node.
        resolved : bool
            Whether the include resolves to a project file.

        Returns
        ----------
        str
            One of INCLUDE_GROUPS.
    """
    target: str = str(node.fields.get("target", ""))
    extension: str = posixpath.splitext(target)[1]
    if not is_header(source):
        stem: str = posixpath.splitext(posixpath.basename(source.path))[0]
        for suffix in TEST_SUFFIXES:
            stem = stem.removesuffix(suffix)
        if extension in HEADER_SUFFIXES and posixpath.splitext(posixpath.basename(target))[0] == stem and not node.fields.get("angled"):
            return "related"
    if node.fields.get("angled"):
        if extension == ".h":
            return "c_system"
        return "cpp_std" if not extension else "other"
    return "project" if resolved else "other"


def base_includes(unit: CppUnit) -> list[CppNode]:
    """
        Includes of a file outside conditional blocks (the include guard block counts as outside).

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        list[CppNode]
            The include nodes.
    """
    base: int = 1 if guard_of(unit.tokens)["style"] == "guard" else 0
    depth: int = 0
    found: list[CppNode] = []
    for node in _directives(unit):
        name: str = str(node.fields.get("name", ""))
        if node.kind == "directive" and name in CONDITIONAL_OPEN_DIRECTIVES:
            depth += 1
        elif node.kind == "directive" and name == "endif":
            depth -= 1
        elif node.kind == "include" and depth <= base:
            found.append(node)
    return found


class IncludeOrder(Primitive):
    """
        Order of the includes of a file in the Google groups (related header, C system, C++ standard, other libraries,
        project), with one blank line between groups and alphabetical order inside a group; includes inside
        conditional blocks are not checked. Other libraries and project headers are told apart by resolution in the
        project (heuristic).
        (Primitive)

        Attributes
        ----------
        kind : str
            `include_order`.
        layer : Layer
            TOKENS.
    """

    kind = "include_order"
    layer = Layer.TOKENS
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("groups", ArgumentType.LIST, default=INCLUDE_GROUPS, item_type=ArgumentType.ENUM, choices=INCLUDE_GROUPS, description="Order of the groups."),
        ArgumentSpec("blank_line_between", ArgumentType.BOOL, default=True, description="Report two groups without a blank line between them."),
        ArgumentSpec("alphabetical", ArgumentType.BOOL, default=True, description="Report includes out of alphabetical order inside a group."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the includes out of order.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per misplaced include.
        """
        view: ProjectView = project_view(run)
        paths: frozenset[str] = _project_paths(view)
        names: dict[str, tuple[str, ...]] = _paths_by_name(view)
        order: tuple[str, ...] = tuple(run.parameters.get("groups", INCLUDE_GROUPS))
        for source, unit in cpp_units(run):
            previous: CppNode | None = None
            previous_group: str = ""
            highest: int = -1
            for node in base_includes(unit):
                target: str = str(node.fields.get("target", ""))
                group: str = include_group(source, node, resolve_include(source.path, target, paths, names) is not None)
                rank: int = order.index(group) if group in order else len(order)
                if rank < highest:
                    yield _detail(source.path, node, f"{GROUP_LABELS[group]} {node.fields.get('text')} after a {GROUP_LABELS[order[highest]]}", name=target)
                elif previous is not None and group == previous_group and run.parameters.get("alphabetical", True) and target.lower() < str(previous.fields.get("target")).lower():
                    yield _detail(source.path, node, f"{node.fields.get('text')} is not in alphabetical order", name=target)
                elif (previous is not None and group != previous_group and run.parameters.get("blank_line_between", True)
                      and node.line == previous.end_line + 1):
                    yield _detail(source.path, node, f"no blank line between the {GROUP_LABELS[previous_group]}s and the {GROUP_LABELS[group]}s", name=target)
                highest = max(highest, rank)
                previous, previous_group = node, group


# ---------------------------------------------------------------------------
# cpp:include_graph, cpp:own_header
# ---------------------------------------------------------------------------

class IncludeGraph(Primitive):
    """
        Include graph of the project: cycles (SF.9), quoted form for files relative to the includer and angle brackets
        elsewhere (SF.12), `.` and `..` in include paths and project headers in angle brackets (Google), forbidden
        standard headers (Google).
        (Primitive)

        Attributes
        ----------
        kind : str
            `include_graph`.
        layer : Layer
            PROJECT.
    """

    kind = "include_graph"
    layer = Layer.PROJECT
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.LIST, default=("cycles",), item_type=ArgumentType.ENUM,
                     choices=("cycles", "form", "relative_paths", "quoted_project", "forbidden_headers"), description="What is checked."),
        ArgumentSpec("forbidden_headers", ArgumentType.WORD_SET, default=frozenset(), description="Headers that must not be included (without delimiters)."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the includes that break the checks.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per include and check.
        """
        view: ProjectView = project_view(run)
        checks: frozenset[str] = frozenset(run.parameters.get("check", ()))
        forbidden: frozenset[str] = frozenset(run.parameters.get("forbidden_headers", frozenset()))
        index: Any = view.index(ADDON_NAME)
        paths: frozenset[str] = _project_paths(view)
        names: dict[str, tuple[str, ...]] = _paths_by_name(view)
        for source, unit in cpp_units(run):
            for node in _directives(unit):
                if node.kind != "include":
                    continue
                target: str = str(node.fields.get("target", ""))
                text: str = str(node.fields.get("text", ""))
                angled: bool = bool(node.fields.get("angled"))
                resolved: str | None = resolve_include(source.path, target, paths, names)
                relative: str = posixpath.normpath(posixpath.join(posixpath.dirname(source.path), target)) if target else ""
                if "cycles" in checks and index is not None and resolved is not None:
                    if resolved == source.path or source.path in transitive_includes(index, resolved):
                        yield _detail(source.path, node, f"#include {text} closes an include cycle back to {source.path}", name=target)
                if "form" in checks:
                    if angled and relative in paths:
                        yield _detail(source.path, node, f"#include {text} names a file relative to this one: use quotes", name=target)
                    elif not angled and relative not in paths and resolved is not None:
                        yield _detail(source.path, node, f"#include {text} is not relative to this file: use angle brackets", name=target)
                if "relative_paths" in checks and any(part in (".", "..") for part in target.split("/")):
                    yield _detail(source.path, node, f"#include {text} uses . or ..: write the path from the project source directory", name=target)
                if "quoted_project" in checks and angled and resolved is not None:
                    yield _detail(source.path, node, f"#include {text} names a project header: use quotes", name=target)
                if "forbidden_headers" in checks and angled and target.lower() in forbidden:
                    yield _detail(source.path, node, f"#include {text}: this standard library header is not allowed", name=target)


class OwnHeader(Primitive):
    """
        Source files that do not include the project header of the same stem (SF.5, heuristic: the interface of
        `shape.cpp` is `shape.h`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `own_header`.
        layer : Layer
            PROJECT.
    """

    kind = "own_header"
    layer = Layer.PROJECT
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("header_suffixes", ArgumentType.LIST, default=HEADER_SUFFIXES, description="Suffixes of the headers looked for."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the source files that do not include their own header.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per file.
        """
        view: ProjectView = project_view(run)
        suffixes: tuple[str, ...] = tuple(run.parameters.get("header_suffixes", HEADER_SUFFIXES))
        paths: frozenset[str] = _project_paths(view)
        names: dict[str, tuple[str, ...]] = _paths_by_name(view)
        headers: dict[str, list[str]] = {}
        for path in sorted(paths):
            stem, extension = posixpath.splitext(posixpath.basename(path))
            if extension in suffixes:
                headers.setdefault(stem, []).append(path)
        for source, unit in cpp_units(run):
            if is_header(source):
                continue
            stem = posixpath.splitext(posixpath.basename(source.path))[0]
            own: list[str] = headers.get(stem, [])
            if not own:
                continue
            included: set[str | None] = {resolve_include(source.path, str(node.fields.get("target", "")), paths, names)
                                         for node in _directives(unit) if node.kind == "include"}
            if not included & set(own):
                yield Finding(source.path, 1, 1, name=own[0], data=MappingProxyType({DETAIL: f"{source.path} does not include its interface {own[0]}"}))


# ---------------------------------------------------------------------------
# cpp:file_suffix
# ---------------------------------------------------------------------------

class FileSuffix(Primitive):
    """
        File suffixes of the C++ files (NL.27, SF.1): one suffix per kind across the project (`consistent`: the most
        frequent one wins, the `source` and `header` parameters break ties), or the fixed `source` and `header` ones.
        (Primitive)

        Attributes
        ----------
        kind : str
            `file_suffix`.
        layer : Layer
            REPOSITORY.
    """

    kind = "file_suffix"
    layer = Layer.REPOSITORY
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("mode", ArgumentType.ENUM, default="consistent", choices=("consistent", "fixed"), description="Consistent suffixes, or the fixed ones."),
        ArgumentSpec("source", ArgumentType.STR, default=".cpp", description="Suffix of source files."),
        ArgumentSpec("header", ArgumentType.STR, default=".h", description="Suffix of header files."),
    )
    data_keys = frozenset({DETAIL, "expected"})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the files whose suffix is not the expected one of their kind.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per file.
        """
        view: ProjectView = project_view(run)
        wanted: dict[bool, str] = {False: str(run.parameters.get("source", ".cpp")), True: str(run.parameters.get("header", ".h"))}
        if run.parameters.get("mode", "consistent") == "consistent":
            counts: dict[bool, dict[str, int]] = {False: {}, True: {}}
            for source in view.files(ADDON_NAME):
                suffix: str = posixpath.splitext(source.path)[1]
                table: dict[str, int] = counts[is_header(source)]
                table[suffix] = table.get(suffix, 0) + 1
            for header, table in counts.items():
                if table:
                    wanted[header] = max(sorted(table), key=lambda item: (table[item], item == wanted[header]))
        for source in run.files:
            suffix = posixpath.splitext(source.path)[1]
            expected: str = wanted[is_header(source)]
            if suffix != expected:
                kind: str = "header" if is_header(source) else "source file"
                yield Finding(source.path, 1, 1, name=source.path, value=suffix,
                              data=MappingProxyType({DETAIL: f"{kind} suffix {suffix or '(none)'}: the project uses {expected}", "expected": expected}))


# Primitive instances of this family, registered by `jccs_cpp.primitives.PRIMITIVES`.
PRIMITIVES: tuple[Any, ...] = (
    CastStyle(), NullPointer(), Allocation(), MacroUsage(), MagicNumber(), RangeFor(), SwitchForm(), LoopVariable(), ConditionForm(),
    IncrementForm(), IncludeGuard(), IncludePosition(), IncludeOrder(), IncludeGraph(), OwnHeader(), FileSuffix(),
)
