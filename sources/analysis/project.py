from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from types import MappingProxyType

from sources.analysis.directives import Include, MacroDefinition
from sources.analysis.parser import collect_typedef_names
from sources.analysis.source import SourceFile, build_source_file
from sources.analysis.tokens import Token
from sources.analysis.unit import CallInfo, CUnit, FunctionInfo, ReferenceInfo, TypedefInfo, VariableInfo, build_unit, lex_unit
from sources.enums import FileKind


def _group[T](items: Iterable[tuple[str, T]]) -> MappingProxyType[str, tuple[T, ...]]:
    """
        Group (name, value) pairs into a read-only mapping name -> values.

        Parameters
        ----------
        items : Iterable[tuple[str, T]]
            The pairs, in order.

        Returns
        ----------
        MappingProxyType[str, tuple[T, ...]]
            The grouped values, in the order of the pairs.
    """
    grouped: dict[str, list[T]] = {}
    for name, value in items:
        grouped.setdefault(name, []).append(value)
    return MappingProxyType({name: tuple(values) for name, values in grouped.items()})


@dataclass(frozen=True, slots=True)
class ProjectContext:
    """
        The whole project, loaded in memory once and shared (read-only) by every rule: every file, the analysis
        of every C/H file, and cross-file indexes (functions, calls, references, variables, typedefs, macros,
        include graph).
        (dataclass)

        Attributes
        ----------
        root : str
            Display name of the project root (absolute path, or "." for in-memory projects).
        files : Mapping[str, SourceFile]
            Every loaded file, by relative POSIX path, sorted by path.
        units : Mapping[str, CUnit]
            Analysis of every C/H file, by relative path.
        type_names : frozenset[str]
            Typedef names declared anywhere in the project.
        function_definitions : Mapping[str, tuple[FunctionInfo, ...]]
            Function definitions by name.
        function_prototypes : Mapping[str, tuple[FunctionInfo, ...]]
            Function prototypes by name.
        calls : Mapping[str, tuple[CallInfo, ...]]
            Calls by called name.
        references : Mapping[str, tuple[ReferenceInfo, ...]]
            Uses of names in expressions (calls included), by name.
        variables : Mapping[str, tuple[VariableInfo, ...]]
            File-scope variables and static locals by name.
        typedefs : Mapping[str, tuple[TypedefInfo, ...]]
            Typedef declarations by name.
        macros : Mapping[str, tuple[MacroDefinition, ...]]
            Macro definitions by name.
        includes : Mapping[str, tuple[Include, ...]]
            `#include` directives by including file.
    """

    root: str
    files: Mapping[str, SourceFile]
    units: Mapping[str, CUnit]
    type_names: frozenset[str]
    function_definitions: Mapping[str, tuple[FunctionInfo, ...]]
    function_prototypes: Mapping[str, tuple[FunctionInfo, ...]]
    calls: Mapping[str, tuple[CallInfo, ...]]
    references: Mapping[str, tuple[ReferenceInfo, ...]]
    variables: Mapping[str, tuple[VariableInfo, ...]]
    typedefs: Mapping[str, tuple[TypedefInfo, ...]]
    macros: Mapping[str, tuple[MacroDefinition, ...]]
    includes: Mapping[str, tuple[Include, ...]]

    def file(self, path: str) -> SourceFile:
        """
            Get a file by its relative path.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            SourceFile
                The file.

            Raises
            ----------
            KeyError
                The file is not part of the project.
        """
        return self.files[path]

    def unit(self, path: str) -> CUnit | None:
        """
            Get the analysis of a C/H file.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            CUnit | None
                The unit, or None when the file is not a C/H file of the project.
        """
        return self.units.get(path)

    def files_of_kind(self, *kinds: FileKind) -> tuple[SourceFile, ...]:
        """
            Files of the given kinds, sorted by path.

            Parameters
            ----------
            *kinds : FileKind
                Accepted kinds.

            Returns
            ----------
            tuple[SourceFile, ...]
                The files.
        """
        return tuple(source for source in self.files.values() if source.kind in kinds)

    def function_exists(self, name: str) -> bool:
        """
            Whether a function with this name is defined somewhere in the project.

            Parameters
            ----------
            name : str
                Function name.

            Returns
            ----------
            bool
                True when a definition exists.
        """
        return name in self.function_definitions

    def is_called(self, name: str) -> bool:
        """
            Whether a function with this name is called somewhere in the project.

            Parameters
            ----------
            name : str
                Function name.

            Returns
            ----------
            bool
                True when at least one call exists.
        """
        return name in self.calls

    def callers(self, name: str) -> tuple[CallInfo, ...]:
        """
            Every call to a function.

            Parameters
            ----------
            name : str
                Function name.

            Returns
            ----------
            tuple[CallInfo, ...]
                The calls.
        """
        return self.calls.get(name, ())

    def is_used_outside(self, name: str, path: str) -> bool:
        """
            Whether a name is used (called or referenced) in another C file than `path`. Uses inside headers
            count for every C file, since a header is part of each file that includes it.

            Parameters
            ----------
            name : str
                Function or variable name.
            path : str
                File that defines the name.

            Returns
            ----------
            bool
                True when another translation unit uses the name.
        """
        return any(reference.path != path for reference in self.references.get(name, ()))

    def resolve_include(self, include: Include, from_path: str) -> str | None:
        """
            Find the project file an `#include "..."` refers to: relative to the including file first, then
            to the project root, then by unique file name.

            Parameters
            ----------
            include : Include
                The include directive.
            from_path : str
                File that contains the directive.

            Returns
            ----------
            str | None
                Relative path of the included project file, or None (system or unknown header).
        """
        if not include.target:
            return None
        candidates: list[str] = [
            str(PurePosixPath(from_path).parent / include.target),
            include.target,
        ]
        for candidate in candidates:
            normalised: str = str(PurePosixPath(*[part for part in PurePosixPath(candidate).parts if part != "."]))
            if normalised in self.files:
                return normalised
        name: str = PurePosixPath(include.target).name
        matches: list[str] = [path for path in self.files if PurePosixPath(path).name == name]
        return matches[0] if len(matches) == 1 else None


def build_project_context(
        contents: Mapping[str, bytes],
        *,
        root: str = ".",
        skipped: Mapping[str, str] | None = None,
        extra_type_names: Iterable[str] = (),
) -> ProjectContext:
    """
        Load a whole project in memory: decode every file, then lex all C/H files, collect the typedef names
        of the whole project, and parse every C/H file with them (so a file can use a type declared in
        another one).

        Parameters
        ----------
        contents : Mapping[str, bytes]
            Content of every file, by relative POSIX path.
        root : str
            Display name of the project root.
        skipped : Mapping[str, str] | None
            Files listed without content, with the reason (e.g. too large).
        extra_type_names : Iterable[str]
            Typedef names declared outside these files (re-analysis of one file of a larger project).

        Returns
        ----------
        ProjectContext
            The project context.
    """
    files: dict[str, SourceFile] = {}
    for path in sorted(set(contents) | set(skipped or {})):
        reason: str | None = (skipped or {}).get(path)
        files[path] = build_source_file(path, b"" if reason else contents[path], skipped=reason)
    tokens: dict[str, tuple[Token, ...]] = {path: lex_unit(source) for path, source in files.items() if source.is_c_like}
    type_names: set[str] = set(extra_type_names)
    for stream in tokens.values():
        type_names.update(collect_typedef_names(stream))
    units: dict[str, CUnit] = {path: build_unit(files[path], type_names, stream) for path, stream in tokens.items()}
    every_unit: list[CUnit] = list(units.values())
    return ProjectContext(
        root=root,
        files=MappingProxyType(files),
        units=MappingProxyType(units),
        type_names=frozenset(type_names),
        function_definitions=_group((function.name, function) for unit in every_unit for function in unit.functions),
        function_prototypes=_group((function.name, function) for unit in every_unit for function in unit.prototypes),
        calls=_group((call.name, call) for unit in every_unit for call in unit.calls),
        references=_group((reference.name, reference) for unit in every_unit for reference in unit.references),
        variables=_group((variable.name, variable) for unit in every_unit for variable in unit.variables),
        typedefs=_group((typedef.name, typedef) for unit in every_unit for typedef in unit.typedefs),
        macros=_group((macro.name, macro) for unit in every_unit for macro in unit.macros),
        includes=MappingProxyType({unit.path: unit.includes for unit in every_unit}),
    )
