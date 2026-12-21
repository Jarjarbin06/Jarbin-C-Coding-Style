from collections import OrderedDict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from sources.analysis.source import SourceFile
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.constants import C_LANGUAGE
from sources.enums import NodeKind
from sources.languages.frontend import LanguageIndex, Unit
from sources.languages.view import ContextView


# Key of the name uses of the project in the memo of a `ProjectContext`: every `FixProject` of one run shares them, so
# the units of the files that use a name are read once per name (plan 28, C5).
USES_MEMO_KEY: str = "fix:uses"

# Key of the memo of a project that keeps the units `FixProject.analyse` built for texts that are not those of the
# project (candidate fixed texts), most recent last (plan 30): the proofs and the verification of one fix analyse the
# same text more than once.
ANALYSED_MEMO_KEY: str = "fix:analysed"

# Candidate texts whose unit `FixProject.analyse` keeps per project (ANALYSED_MEMO_KEY).
ANALYSED_KEPT: int = 32

# Kinds of name uses the memo holds: every use in an expression, the calls, the definitions.
USE_KINDS: tuple[str, ...] = ("uses", "callers", "definitions")


@dataclass(frozen=True, slots=True)
class NameUse:
    """
        Where a project file uses, calls or defines a name (plan 28, C5): what a fixer needs to tell whether a change is
        visible outside its file, and to edit the other places later (multi-file fixes, C6).
        (dataclass)

        Attributes
        ----------
        path : str
            Relative POSIX path of the file.
        line : int
            1-based line of the name (of the called expression for a call).
        column : int
            1-based column of the name.
        offset : int
            Character offset of the name in the decoded text of the file.
        function : str | None
            Function the use sits in (None outside functions, and for a definition).
    """

    path: str
    line: int
    column: int
    offset: int
    function: str | None


class FixProject:
    """
        Read-only view of the project that a fixer receives in `FixContext.project` (plan 28, C5): the files, their
        units and the cross-file index of each language (as `ProjectView` gives them to primitives), the project
        settings and frontend hints the check used, and the C indexes a fixer asks about (uses, calls, definitions,
        includes, macros). Every answer comes from the project context of the run and is cached in its memo, so a view
        is cheap to build: the engine builds one per fix, bound to the file being fixed. A view without a project (the
        default of `FixContext`, used by unit tests) answers empty.

        Attributes
        ----------
        path : str
            Relative POSIX path of the file being fixed ("" without a project).
    """

    __slots__ = ("_context", "_path", "_view")

    def __init__(self, context: Any = None, path: str = "") -> None:
        """
            Bind a view to a project context and to the file being fixed.

            Parameters
            ----------
            context : Any
                The ProjectContext of the run (None: an empty view).
            path : str
                Relative POSIX path of the file being fixed.

            Returns
            ----------
            None
                Nothing.
        """
        self._context: Any = context
        self._path: str = path
        self._view: ContextView | None = None

    @property
    def path(self) -> str:
        """
            File the view is bound to.

            Returns
            ----------
            str
                Relative POSIX path ("" without a project).
        """
        return self._path

    @property
    def available(self) -> bool:
        """
            Whether the view reads a project (False for the default view of a hand-built `FixContext`).

            Returns
            ----------
            bool
                True when a project context backs the view.
        """
        return self._context is not None

    def _context_view(self) -> ContextView | None:
        """
            The `ContextView` of the project, built on first use (its indexes are shared through the memo of the
            context, plan 26 SPEED-06).

            Returns
            ----------
            ContextView | None
                The view, or None without a project.
        """
        if self._context is None:
            return None
        if self._view is None:
            self._view = ContextView(self._context)
        return self._view

    def _language(self, language: str | None) -> str:
        """
            A language, or that of the file being fixed.

            Parameters
            ----------
            language : str | None
                The language (None: that of the file).

            Returns
            ----------
            str
                The language ("" when unknown).
        """
        if language is not None:
            return language
        source: SourceFile | None = self._context.files.get(self._path) if self._context is not None else None
        return source.language if source is not None else ""

    def files(self, language: str | None = None, kinds: Iterable[str] = ()) -> tuple[SourceFile, ...]:
        """
            Files of the project, optionally of one language or of some kinds (`ProjectView.files`).

            Parameters
            ----------
            language : str | None
                Only this language (None: every file).
            kinds : Iterable[str]
                Only these kind identifiers (empty: every kind).

            Returns
            ----------
            tuple[SourceFile, ...]
                The files, sorted by path (empty without a project).
        """
        view: ContextView | None = self._context_view()
        return view.files(language, kinds) if view is not None else ()

    def unit(self, path: str | None = None) -> Unit | None:
        """
            Unit of a project file, as the check analysed it: the frontend of its language, configured with the project
            settings and given the project hints (`ProjectView.unit`).

            Parameters
            ----------
            path : str | None
                Relative POSIX path (None: the file being fixed).

            Returns
            ----------
            Unit | None
                The unit, or None for `other` files, files without content and without a project.
        """
        view: ContextView | None = self._context_view()
        return view.unit(self._path if path is None else path) if view is not None else None

    def index(self, language: str | None = None) -> LanguageIndex | None:
        """
            Cross-file index of a language (`LanguageFrontend.link` over the facts of its files), linked once per run.

            Parameters
            ----------
            language : str | None
                The language (None: that of the file being fixed).

            Returns
            ----------
            LanguageIndex | None
                The index, or None when the language has no frontend in this run or without a project.
        """
        view: ContextView | None = self._context_view()
        return view.index(self._language(language)) if view is not None else None

    def settings(self, addon: str | None = None) -> Mapping[str, Any]:
        """
            Typed values of an `[addon:<name>]` section of the project configuration (`[addon:cpp] standard`,
            `[addon:python] known_first_party`...), as the frontends of the run received them.

            Parameters
            ----------
            addon : str | None
                Addon name (None: the addon that provides the language of the file being fixed).

            Returns
            ----------
            Mapping[str, Any]
                The values (empty when the section is absent, for a vanilla language and without a project).
        """
        view: ContextView | None = self._context_view()
        if view is None:
            return MappingProxyType({})
        if addon is None:
            registry: Any = self._context.languages
            origin: Any = registry.origin(self._language(None)) if registry is not None and hasattr(registry, "origin") else None
            if origin is None:
                return MappingProxyType({})
            addon = str(origin.addon)
        return view.settings(addon)

    def hints(self, language: str | None = None) -> Mapping[str, Any]:
        """
            Hints the frontend of a language received when the files were checked (`LanguageFrontend.hints`: the C
            typedef names, the Python `target_version`, `first_party`, `third_party`...), computed once per run.

            Parameters
            ----------
            language : str | None
                The language (None: that of the file being fixed).

            Returns
            ----------
            Mapping[str, Any]
                The hints (empty without frontend, when the pre-pass failed, and without a project).
        """
        if self._context is None:
            return MappingProxyType({})
        name: str = self._language(language)
        if name == C_LANGUAGE:
            return MappingProxyType({"type_names": self._context.type_names})
        hints: Mapping[str, Any] = self._context.language_hints(name) if name else MappingProxyType({})
        return hints

    def analyse(self, source: SourceFile) -> Unit | None:
        """
            Analyse a text (the file being fixed, or a candidate fixed text) with the frontend of its language as the
            check did: configured with the project settings and given the project hints. A fixer that re-analyses calls
            this instead of building a frontend of its own. The text of a project file gives the unit of the project
            (`ProjectContext.language_unit`), and the last ANALYSED_KEPT other texts keep theirs (plan 30): the unit
            depends only on the text, the frontend and the hints, and fixers never change a unit.

            Parameters
            ----------
            source : SourceFile
                The file (its `language` chooses the frontend).

            Returns
            ----------
            Unit | None
                The unit, or None without a frontend for the language and without a project.
        """
        if self._context is None or not source.language:
            return None
        frontend: Any = self._context.frontend(source.language)
        if frontend is None:
            return None
        known: SourceFile | None = self._context.files.get(source.path)
        project_unit: Any = getattr(self._context, "language_unit", None)
        if known is not None and callable(project_unit) and known.raw == source.raw and known.language == source.language and known.kind == source.kind:
            shared: Unit | None = project_unit(source.path)
            if shared is not None:
                return shared
        memo: Any = self._context._memo.setdefault(ANALYSED_MEMO_KEY, OrderedDict())
        key: tuple[str, str, str, bytes] = (source.path, source.language, source.kind, source.raw)
        unit: Unit | None = memo.get(key)
        if unit is not None:
            memo.move_to_end(key)
            return unit
        unit = frontend.analyse(source, self.hints(source.language))
        memo[key] = unit
        while len(memo) > ANALYSED_KEPT:
            memo.popitem(last=False)
        return unit

    def is_used_outside(self, name: str) -> bool:
        """
            Whether another C translation unit than the file being fixed uses a name (called or referenced); a use in
            a header counts for every file, since a header is part of each file that includes it.

            Parameters
            ----------
            name : str
                Function or variable name.

            Returns
            ----------
            bool
                True when another file uses the name (False without a project).
        """
        return self._context is not None and self._context.is_used_outside(name, self._path)

    def _cached(self, kind: str, name: str) -> tuple[NameUse, ...]:
        """
            Uses of one kind of a name, read from the units of the files that hold them and kept in the memo of the
            context.

            Parameters
            ----------
            kind : str
                One of USE_KINDS.
            name : str
                The name.

            Returns
            ----------
            tuple[NameUse, ...]
                The uses, by path then offset.
        """
        if self._context is None:
            return ()
        memo: dict[tuple[str, str], tuple[NameUse, ...]] = self._context._memo.setdefault(USES_MEMO_KEY, {})
        key: tuple[str, str] = (kind, name)
        if key not in memo:
            memo[key] = tuple(sorted(self._collect(kind, name), key=lambda use: (use.path, use.offset)))
        return memo[key]

    def _collect(self, kind: str, name: str) -> Iterable[NameUse]:
        """
            Uses of one kind of a name, from the C units of the files whose facts mention it.

            Parameters
            ----------
            kind : str
                One of USE_KINDS.
            name : str
                The name.

            Returns
            ----------
            Iterable[NameUse]
                The uses.
        """
        context: Any = self._context
        if kind == "uses":
            for path in dict.fromkeys(context.references.get(name, ())):
                unit: Any = context.unit(path)
                for reference in unit.references if unit is not None else ():
                    if reference.name == name:
                        yield _use(path, reference.node, reference.function)
        elif kind == "callers":
            for path in dict.fromkeys(located.path for located in context.callers(name)):
                unit = context.unit(path)
                for call in unit.calls if unit is not None else ():
                    if call.name == name:
                        yield _use(path, call.node, call.caller)
        else:
            paths: Iterable[str] = (located.path for located in (*context.function_definitions.get(name, ()), *context.variables.get(name, ())))
            for path in dict.fromkeys(paths):
                unit = context.unit(path)
                if unit is None:
                    continue
                for function in unit.functions:
                    if function.name == name and function.is_definition:
                        yield _name_use(path, function.declarator, function.declarator)
                for variable in unit.variables:
                    if variable.name == name and variable.is_definition and not variable.local:
                        declarator: Node = variable.node.fields["declarator"] if variable.node.kind is NodeKind.INIT_DECLARATOR else variable.node
                        yield _name_use(path, declarator, variable.node)

    def uses(self, name: str) -> tuple[NameUse, ...]:
        """
            Every use of a name in a C expression of the project (calls included), with its position.

            Parameters
            ----------
            name : str
                The name.

            Returns
            ----------
            tuple[NameUse, ...]
                The uses, by path then offset (empty without a project).
        """
        return self._cached("uses", name)

    def callers(self, name: str) -> tuple[NameUse, ...]:
        """
            Every call to a C function of the project, with the position of the call and the calling function.

            Parameters
            ----------
            name : str
                Function name.

            Returns
            ----------
            tuple[NameUse, ...]
                The calls, by path then offset (empty without a project).
        """
        return self._cached("callers", name)

    def definitions(self, name: str) -> tuple[NameUse, ...]:
        """
            Every C function definition and file-scope variable definition of a name in the project (static locals
            excluded), at the position of the declared name.

            Parameters
            ----------
            name : str
                The name.

            Returns
            ----------
            tuple[NameUse, ...]
                The definitions, by path then offset (empty without a project).
        """
        return self._cached("definitions", name)

    def resolve_include(self, target: str, from_path: str | None = None) -> str | None:
        """
            Project file an `#include "target"` refers to: relative to the including file first, then to the project
            root, then by unique file name (as the checks resolve it).

            Parameters
            ----------
            target : str
                The quoted target of the directive.
            from_path : str | None
                File that holds the directive (None: the file being fixed).

            Returns
            ----------
            str | None
                Relative path of the included project file, or None (system or unknown header, or no project).
        """
        if self._context is None or not target:
            return None
        resolved: str | None = self._context.resolve_include(_Target(target), self._path if from_path is None else from_path)
        return resolved

    def macro_names(self) -> frozenset[str]:
        """
            Names of the macros the C files of the project define.

            Returns
            ----------
            frozenset[str]
                The names (empty without a project).
        """
        if self._context is None:
            return frozenset()
        return frozenset(self._context.macros)


@dataclass(frozen=True, slots=True)
class _Target:
    """
        An include target, in the shape `ProjectContext.resolve_include` reads.
        (dataclass)

        Attributes
        ----------
        target : str
            The quoted target.
    """

    target: str


def _use(path: str, node: Node, function: str | None) -> NameUse:
    """
        Use at the start of a node.

        Parameters
        ----------
        path : str
            The file.
        node : Node
            The node.
        function : str | None
            Function the node sits in.

        Returns
        ----------
        NameUse
            The use.
    """
    return NameUse(path, node.line, node.column, node.start_offset, function)


def _name_use(path: str, declarator: Node, fallback: Node) -> NameUse:
    """
        Definition at the name token of a declarator (at the start of `fallback` when it has none).

        Parameters
        ----------
        path : str
            The file.
        declarator : Node
            The declarator.
        fallback : Node
            Node used when the declarator has no name token.

        Returns
        ----------
        NameUse
            The definition.
    """
    token: Token | None = declarator.fields.get("name_token")
    if token is None:
        return _use(path, fallback, None)
    return NameUse(path, token.line, token.column, token.offset, None)

