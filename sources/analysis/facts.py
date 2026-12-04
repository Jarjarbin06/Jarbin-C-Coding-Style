from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sources.analysis.lexer import tokenize
from sources.analysis.parser import collect_typedef_names
from sources.analysis.source import SourceFile
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit, FunctionInfo, ParameterInfo
from sources.enums import TokenKind


# Version of the `FileFacts.to_dict()` layout; `from_dict` refuses any other value.
FACTS_FORMAT: int = 1


def _sorted(values: frozenset[str]) -> list[str]:
    """
        Sorted list of a set of words (JSON form of storage and qualifier sets).

        Parameters
        ----------
        values : frozenset[str]
            The words.

        Returns
        ----------
        list[str]
            The words, sorted.
    """
    return sorted(values)


@dataclass(frozen=True, slots=True)
class ParameterFact:
    """
        One parameter of a function, without syntax nodes.
        (dataclass)

        Attributes
        ----------
        name : str | None
            Parameter name (None in prototypes without names).
        type_text : str
            Declared type, as written (tokens separated by spaces).
        pointer_depth : int
            Number of `*` in the declarator.
        record_kind : str | None
            "struct" or "union" when the parameter type is a struct/union written directly, else None.
        qualifiers : frozenset[str]
            Qualifiers of the parameter specifiers (`const`, `volatile`...).
    """

    name: str | None
    type_text: str
    pointer_depth: int
    record_kind: str | None
    qualifiers: frozenset[str]

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form.

            Returns
            ----------
            dict[str, Any]
                The fact as plain data.
        """
        return {"name": self.name, "type_text": self.type_text, "pointer_depth": self.pointer_depth, "record_kind": self.record_kind, "qualifiers": _sorted(self.qualifiers)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ParameterFact":
        """
            Rebuild a fact from its JSON form.

            Parameters
            ----------
            data : Mapping[str, Any]
                Output of `to_dict`.

            Returns
            ----------
            ParameterFact
                The fact.
        """
        return cls(data["name"], data["type_text"], int(data["pointer_depth"]), data["record_kind"], frozenset(data["qualifiers"]))


@dataclass(frozen=True, slots=True)
class FunctionFact:
    """
        A function definition or prototype, without syntax nodes.
        (dataclass)

        Attributes
        ----------
        name : str
            Function name.
        storage : frozenset[str]
            Storage class and function specifiers (`static`, `inline`...).
        parameters : tuple[ParameterFact, ...]
            Parameters (empty for `(void)` and `()`).
        variadic : bool
            Whether the parameter list ends with `...`.
        empty_parameter_list : bool
            Whether the parameter list is `()`.
        is_definition : bool
            True for a definition (with body), False for a prototype.
    """

    name: str
    storage: frozenset[str]
    parameters: tuple[ParameterFact, ...]
    variadic: bool
    empty_parameter_list: bool
    is_definition: bool

    @property
    def is_static(self) -> bool:
        """
            Whether the function has internal linkage.

            Returns
            ----------
            bool
                True for `static` functions.
        """
        return "static" in self.storage

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form.

            Returns
            ----------
            dict[str, Any]
                The fact as plain data.
        """
        return {
            "name": self.name, "storage": _sorted(self.storage), "parameters": [parameter.to_dict() for parameter in self.parameters],
            "variadic": self.variadic, "empty_parameter_list": self.empty_parameter_list, "is_definition": self.is_definition,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "FunctionFact":
        """
            Rebuild a fact from its JSON form.

            Parameters
            ----------
            data : Mapping[str, Any]
                Output of `to_dict`.

            Returns
            ----------
            FunctionFact
                The fact.
        """
        return cls(
            data["name"], frozenset(data["storage"]), tuple(ParameterFact.from_dict(item) for item in data["parameters"]),
            bool(data["variadic"]), bool(data["empty_parameter_list"]), bool(data["is_definition"]),
        )


@dataclass(frozen=True, slots=True)
class VariableFact:
    """
        A file-scope variable or a `static` local, without syntax nodes.
        (dataclass)

        Attributes
        ----------
        name : str
            Variable name.
        storage : frozenset[str]
            Storage class specifiers.
        is_definition : bool
            False for `extern` declarations without initialiser.
        is_constant : bool
            Whether the variable itself is constant.
        local : bool
            True for a `static` variable declared inside a function.
    """

    name: str
    storage: frozenset[str]
    is_definition: bool
    is_constant: bool
    local: bool

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form.

            Returns
            ----------
            dict[str, Any]
                The fact as plain data.
        """
        return {"name": self.name, "storage": _sorted(self.storage), "is_definition": self.is_definition, "is_constant": self.is_constant, "local": self.local}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "VariableFact":
        """
            Rebuild a fact from its JSON form.

            Parameters
            ----------
            data : Mapping[str, Any]
                Output of `to_dict`.

            Returns
            ----------
            VariableFact
                The fact.
        """
        return cls(data["name"], frozenset(data["storage"]), bool(data["is_definition"]), bool(data["is_constant"]), bool(data["local"]))


@dataclass(frozen=True, slots=True)
class TypedefFact:
    """
        A name declared by `typedef`, without syntax nodes.
        (dataclass)

        Attributes
        ----------
        name : str
            Type name.
        record_kind : str | None
            "struct", "union" or "enum" when the type is one of them without pointer, else None.
    """

    name: str
    record_kind: str | None

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form.

            Returns
            ----------
            dict[str, Any]
                The fact as plain data.
        """
        return {"name": self.name, "record_kind": self.record_kind}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "TypedefFact":
        """
            Rebuild a fact from its JSON form.

            Parameters
            ----------
            data : Mapping[str, Any]
                Output of `to_dict`.

            Returns
            ----------
            TypedefFact
                The fact.
        """
        return cls(data["name"], data["record_kind"])


@dataclass(frozen=True, slots=True)
class CallFact:
    """
        A call to a named function, without syntax nodes.
        (dataclass)

        Attributes
        ----------
        name : str
            Called name.
        caller : str | None
            Name of the function containing the call (None outside functions).
    """

    name: str
    caller: str | None

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form.

            Returns
            ----------
            dict[str, Any]
                The fact as plain data.
        """
        return {"name": self.name, "caller": self.caller}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "CallFact":
        """
            Rebuild a fact from its JSON form.

            Parameters
            ----------
            data : Mapping[str, Any]
                Output of `to_dict`.

            Returns
            ----------
            CallFact
                The fact.
        """
        return cls(data["name"], data["caller"])


@dataclass(frozen=True, slots=True)
class MacroFact:
    """
        A `#define` directive, without tokens.
        (dataclass)

        Attributes
        ----------
        name : str
            Macro name.
        parameters : tuple[str, ...] | None
            Parameter names of a function-like macro, or None for an object-like macro.
        body : str
            Replacement list, as written (trivia included).
    """

    name: str
    parameters: tuple[str, ...] | None
    body: str

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form.

            Returns
            ----------
            dict[str, Any]
                The fact as plain data.
        """
        return {"name": self.name, "parameters": None if self.parameters is None else list(self.parameters), "body": self.body}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "MacroFact":
        """
            Rebuild a fact from its JSON form.

            Parameters
            ----------
            data : Mapping[str, Any]
                Output of `to_dict`.

            Returns
            ----------
            MacroFact
                The fact.
        """
        return cls(data["name"], None if data["parameters"] is None else tuple(data["parameters"]), data["body"])


@dataclass(frozen=True, slots=True)
class IncludeFact:
    """
        An `#include` directive, without tokens.
        (dataclass)

        Attributes
        ----------
        target : str
            Included path, without its delimiters (empty when the operand is a macro).
        system : bool
            True for `<...>`, False for `"..."`.
    """

    target: str
    system: bool

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form.

            Returns
            ----------
            dict[str, Any]
                The fact as plain data.
        """
        return {"target": self.target, "system": self.system}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "IncludeFact":
        """
            Rebuild a fact from its JSON form.

            Parameters
            ----------
            data : Mapping[str, Any]
                Output of `to_dict`.

            Returns
            ----------
            IncludeFact
                The fact.
        """
        return cls(data["target"], bool(data["system"]))


@dataclass(frozen=True, slots=True)
class FileFacts:
    """
        Everything the cross-file indexes of the project and the `Layer.PROJECT` primitives need to know about
        one C or H file, as plain data that survives a JSON round trip (plan 09, section 8).

        Facts depend only on the content of the file and on the typedef names of the whole project used to
        parse it (`ProjectContext.type_names`): the same (content, type names) always gives the same facts. They
        hold no path (a cache may share them between identical files), no line numbers (moving code does not
        change them) and no syntax nodes or tokens.
        (dataclass)

        Attributes
        ----------
        functions : tuple[FunctionFact, ...]
            Function definitions, in source order.
        prototypes : tuple[FunctionFact, ...]
            Function prototypes, in source order.
        variables : tuple[VariableFact, ...]
            File-scope variables and `static` locals, in source order.
        typedefs : tuple[TypedefFact, ...]
            Typedef names, in source order.
        calls : tuple[CallFact, ...]
            Calls to named functions, one per call, in source order.
        references : tuple[str, ...]
            Names used in expressions (calls included), sorted, without duplicates.
        macros : tuple[MacroFact, ...]
            `#define` directives, in source order.
        includes : tuple[IncludeFact, ...]
            `#include` directives, in source order.
        identifiers : tuple[str, ...]
            Text of every identifier token of the file (code, directives and macro bodies), sorted, without
            duplicates: the names a check on this file may look up in the project (dependency digest).
    """

    functions: tuple[FunctionFact, ...]
    prototypes: tuple[FunctionFact, ...]
    variables: tuple[VariableFact, ...]
    typedefs: tuple[TypedefFact, ...]
    calls: tuple[CallFact, ...]
    references: tuple[str, ...]
    macros: tuple[MacroFact, ...]
    includes: tuple[IncludeFact, ...]
    identifiers: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form (only dicts, lists, strings, numbers, booleans and None); `from_dict` rebuilds an equal object.

            Returns
            ----------
            dict[str, Any]
                The facts as plain data.
        """
        return {
            "format": FACTS_FORMAT,
            "functions": [item.to_dict() for item in self.functions],
            "prototypes": [item.to_dict() for item in self.prototypes],
            "variables": [item.to_dict() for item in self.variables],
            "typedefs": [item.to_dict() for item in self.typedefs],
            "calls": [item.to_dict() for item in self.calls],
            "references": list(self.references),
            "macros": [item.to_dict() for item in self.macros],
            "includes": [item.to_dict() for item in self.includes],
            "identifiers": list(self.identifiers),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "FileFacts":
        """
            Rebuild facts from their JSON form.

            Parameters
            ----------
            data : Mapping[str, Any]
                Output of `to_dict` (possibly after a JSON round trip).

            Returns
            ----------
            FileFacts
                The facts.

            Raises
            ----------
            ValueError
                The data is malformed or has another format version (a stale or corrupted cache entry).
        """
        try:
            if data["format"] != FACTS_FORMAT:
                raise ValueError(f"unsupported facts format '{data['format']}'")
            return cls(
                functions=tuple(FunctionFact.from_dict(item) for item in data["functions"]),
                prototypes=tuple(FunctionFact.from_dict(item) for item in data["prototypes"]),
                variables=tuple(VariableFact.from_dict(item) for item in data["variables"]),
                typedefs=tuple(TypedefFact.from_dict(item) for item in data["typedefs"]),
                calls=tuple(CallFact.from_dict(item) for item in data["calls"]),
                references=tuple(str(name) for name in data["references"]),
                macros=tuple(MacroFact.from_dict(item) for item in data["macros"]),
                includes=tuple(IncludeFact.from_dict(item) for item in data["includes"]),
                identifiers=tuple(str(name) for name in data["identifiers"]),
            )
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"malformed facts: {error!r}") from error


def lexical_typedef_names(source: SourceFile, tokens: tuple[Token, ...] | None = None) -> frozenset[str]:
    """
        Typedef names a C or H file declares, found from its tokens only (no parsing). The result depends on
        the content of the file only; the union over the project is `ProjectContext.type_names`.

        Parameters
        ----------
        source : SourceFile
            The file.
        tokens : tuple[Token, ...] | None
            Its tokens when already lexed.

        Returns
        ----------
        frozenset[str]
            The typedef names.
    """
    return frozenset(collect_typedef_names(tokens if tokens is not None else tokenize(source.text)))


def _parameter_fact(parameter: ParameterInfo) -> ParameterFact:
    """
        Fact of one parameter.

        Parameters
        ----------
        parameter : ParameterInfo
            The parameter.

        Returns
        ----------
        ParameterFact
            Its fact.
    """
    return ParameterFact(parameter.name, parameter.type_text, parameter.pointer_depth, parameter.record_kind, frozenset(parameter.node.fields["qualifiers"]))


def _function_fact(function: FunctionInfo) -> FunctionFact:
    """
        Fact of one function definition or prototype.

        Parameters
        ----------
        function : FunctionInfo
            The function.

        Returns
        ----------
        FunctionFact
            Its fact.
    """
    return FunctionFact(
        function.name, frozenset(function.storage), tuple(_parameter_fact(parameter) for parameter in function.parameters),
        function.variadic, function.empty_parameter_list, function.is_definition,
    )


def extract_facts(unit: CUnit) -> FileFacts:
    """
        Facts of an analysed C or H file (see `FileFacts`).

        Parameters
        ----------
        unit : CUnit
            The unit.

        Returns
        ----------
        FileFacts
            Its facts.
    """
    return FileFacts(
        functions=tuple(_function_fact(function) for function in unit.functions),
        prototypes=tuple(_function_fact(function) for function in unit.prototypes),
        variables=tuple(VariableFact(variable.name, frozenset(variable.storage), variable.is_definition, variable.is_constant, variable.local) for variable in unit.variables),
        typedefs=tuple(TypedefFact(typedef.name, typedef.record_kind) for typedef in unit.typedefs),
        calls=tuple(CallFact(call.name, call.caller) for call in unit.calls),
        references=tuple(sorted({reference.name for reference in unit.references})),
        macros=tuple(MacroFact(macro.name, macro.parameters, "".join(token.text for token in macro.body)) for macro in unit.macros),
        includes=tuple(IncludeFact(include.target, include.system) for include in unit.includes),
        identifiers=tuple(sorted({token.text for token in unit.tokens if token.kind is TokenKind.IDENTIFIER})),
    )
