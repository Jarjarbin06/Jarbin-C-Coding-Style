import hashlib
import json
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Any

from sources.analysis.directives import Include
from sources.analysis.facts import CallFact, FileFacts, FunctionFact, IncludeFact, MacroFact, TypedefFact, VariableFact, extract_facts, lexical_typedef_names
from sources.analysis.source import SourceFile, build_source_file
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit, build_unit, lex_unit
from sources.constants import (
    CONTEXT_BATCH,
    CONTEXT_TOKEN_CACHE_BYTES,
    CONTEXT_UNIT_KEEP_BYTES,
    CONTEXT_UNITS_KEPT,
    KEPT_UNITS_MEMO_KEY,
    PROGRESS_CONTEXT,
    PROGRESS_PARSING,
    PROGRESS_READING,
    TOKEN_BYTES_PER_SOURCE_BYTE,
    UNIT_BYTES_PER_SOURCE_BYTE,
)
from sources.enums import FileKind
from sources.errors.config import ConfigError


# Bytes of the `typedef` keyword: a file without them declares no typedef name (`lexical_typedef_names`).
TYPEDEF_KEYWORD: bytes = b"typedef"

# Version of the dependency digest rule; changing the rule changes every digest.
DIGEST_VERSION: int = 1


@dataclass(frozen=True, slots=True)
class Located[T]:
    """
        A fact of one file of the project, with the path of that file (entry of the cross-file indexes).
        (dataclass)

        Attributes
        ----------
        path : str
            File of the fact.
        item : T
            The fact (`FunctionFact`, `VariableFact`, `TypedefFact`, `CallFact`, `MacroFact`).
    """

    path: str
    item: T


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


def _hash_lines(lines: list[str]) -> str:
    """
        Order-independent hash of text entries (sorted first, multiplicity kept).

        Parameters
        ----------
        lines : list[str]
            The entries.

        Returns
        ----------
        str
            Hexadecimal SHA-256.
    """
    return hashlib.sha256("\n".join(sorted(lines)).encode("utf-8", "surrogatepass")).hexdigest()


class TokenCache:
    """
        Tokens of the most recently lexed C/H files, bounded by an estimate of their size in bytes (plan 38, MEM-01):
        the lex pass of a project context puts the tokens of each file here instead of keeping them all, and the parse
        pass (or a later `LazyUnits[path]`) takes them back instead of lexing again; the oldest are dropped first.

        Attributes
        ----------
        limit : int
            Largest estimated size kept, in bytes.
        size : int
            Estimated size kept now, in bytes.
    """

    def __init__(self, limit: int = CONTEXT_TOKEN_CACHE_BYTES) -> None:
        """
            Prepare an empty cache.

            Parameters
            ----------
            limit : int
                Largest estimated size kept, in bytes.

            Returns
            ----------
            None
                Nothing.
        """
        self.limit: int = limit
        self.size: int = 0
        self._entries: OrderedDict[str, tuple[int, tuple[Token, ...]]] = OrderedDict()

    def put(self, path: str, source: SourceFile, tokens: tuple[Token, ...]) -> None:
        """
            Keep the tokens of a file, dropping the oldest entries past the limit (a file larger than the limit is not
            kept).

            Parameters
            ----------
            path : str
                Relative POSIX path.
            source : SourceFile
                The file (its size gives the estimate).
            tokens : tuple[Token, ...]
                Its tokens.

            Returns
            ----------
            None
                Nothing.
        """
        cost: int = len(source.raw) * TOKEN_BYTES_PER_SOURCE_BYTE
        self.take(path)
        if cost > self.limit:
            return
        self._entries[path] = (cost, tokens)
        self.size += cost
        while self.size > self.limit:
            _, (dropped, _) = self._entries.popitem(last=False)
            self.size -= dropped

    def take(self, path: str) -> tuple[Token, ...] | None:
        """
            Remove and give the tokens of a file.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            tuple[Token, ...] | None
                The tokens, or None when they are not kept.
        """
        entry: tuple[int, tuple[Token, ...]] | None = self._entries.pop(path, None)
        if entry is None:
            return None
        self.size -= entry[0]
        return entry[1]


class LazyUnits(Mapping[str, CUnit]):
    """
        Analysis of the C/H files of a project, built on first access and kept until `release` (plan 09, section 8;
        plan 26, section 6): listing, counting and membership tests parse nothing; `units[path]` lexes and parses
        that file only, with the typedef names of the whole project, again after a `release`.
        (Mapping)

        Attributes
        ----------
        built : tuple[str, ...]
            Paths whose unit exists already, sorted.
        released : frozenset[str]
            Paths whose unit was dropped by `release` and not built again since.
        parsed : frozenset[str]
            Paths parsed at least once: built now or released.
    """

    def __init__(self, sources: Mapping[str, SourceFile], type_names: frozenset[str], keep: bool = True, tokens: TokenCache | None = None) -> None:
        """
            Prepare the lazy mapping.

            Parameters
            ----------
            sources : Mapping[str, SourceFile]
                The C/H files with content, by relative path, sorted by path.
            type_names : frozenset[str]
                Typedef names of the whole project.
            keep : bool
                Whether a unit built on access is kept until `release`; False keeps only the `CONTEXT_UNITS_KEPT` most
                recent ones (plan 38, MEM-01: the units of a check are built for its checks and released after them).
            tokens : TokenCache | None
                Tokens kept by the lex pass of the context, used instead of lexing a file again.

            Returns
            ----------
            None
                Nothing.
        """
        self._sources: Mapping[str, SourceFile] = sources
        self._type_names: frozenset[str] = type_names
        self._units: dict[str, CUnit] = {}
        self._released: set[str] = set()
        self._keep: bool = keep
        self._tokens: TokenCache | None = tokens

    def __getitem__(self, path: str) -> CUnit:
        """
            The unit of a file, built on first access.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            CUnit
                The unit.

            Raises
            ----------
            KeyError
                The file is not a C/H file of the project.
        """
        unit: CUnit | None = self._units.get(path)
        if unit is None:
            source: SourceFile = self._sources[path]
            unit = build_unit(source, self._type_names, self._tokens.take(path) if self._tokens is not None else None)
            self._units[path] = unit
            self._released.discard(path)
            if not self._keep:
                while len(self._units) > CONTEXT_UNITS_KEPT:
                    self.release(next(iter(self._units)))
        return unit

    def __iter__(self) -> Iterator[str]:
        """
            Paths of the C/H files, sorted (parses nothing).

            Returns
            ----------
            Iterator[str]
                The paths.
        """
        return iter(self._sources)

    def __len__(self) -> int:
        """
            Number of C/H files (parses nothing).

            Returns
            ----------
            int
                The count.
        """
        return len(self._sources)

    def __contains__(self, path: object) -> bool:
        """
            Whether a path is a C/H file of the project (parses nothing).

            Parameters
            ----------
            path : object
                Relative POSIX path.

            Returns
            ----------
            bool
                True for a C/H file with content.
        """
        return path in self._sources

    def store(self, unit: CUnit) -> None:
        """
            Keep a unit built by the caller with the same typedef names (no second parse later).

            Parameters
            ----------
            unit : CUnit
                The unit.

            Returns
            ----------
            None
                Nothing.
        """
        self._units[unit.path] = unit
        self._released.discard(unit.path)

    def release(self, path: str) -> CUnit | None:
        """
            Drop the unit of a file (plan 26, section 6): the next `units[path]` parses the file again.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            CUnit | None
                The dropped unit, or None when it was not built.
        """
        unit: CUnit | None = self._units.pop(path, None)
        if unit is not None:
            self._released.add(path)
        return unit

    @property
    def built(self) -> tuple[str, ...]:
        """
            Paths whose unit exists already.

            Returns
            ----------
            tuple[str, ...]
                The paths, sorted.
        """
        return tuple(sorted(self._units))

    @property
    def released(self) -> frozenset[str]:
        """
            Paths whose unit was dropped by `release` and not built again since.

            Returns
            ----------
            frozenset[str]
                The paths.
        """
        return frozenset(self._released)

    @property
    def parsed(self) -> frozenset[str]:
        """
            Paths parsed at least once by this mapping: built now or dropped by `release`.

            Returns
            ----------
            frozenset[str]
                The paths.
        """
        return frozenset(self._units) | self._released


@dataclass(frozen=True, slots=True)
class ProjectContext:
    """
        The whole project, shared (read-only) by every rule: every file, the per-file facts of every C/H file,
        the cross-file indexes built from those facts only (functions, calls, references, variables, typedefs,
        macros, include graph), and the analysis of each C/H file, built lazily on first `unit(path)` and dropped by
        `release(path)` once the checks of the file ran.
        (dataclass)

        Attributes
        ----------
        root : str
            Display name of the project root (absolute path, or "." for in-memory projects).
        files : Mapping[str, SourceFile]
            Every loaded file, by relative POSIX path, sorted by path.
        units : LazyUnits
            Analysis of every C/H file, by relative path (built on first access).
        type_names : frozenset[str]
            Typedef names declared anywhere in the project.
        facts : Mapping[str, FileFacts]
            Facts of every C/H file, by relative path.
        function_definitions : Mapping[str, tuple[Located[FunctionFact], ...]]
            Function definitions by name.
        function_prototypes : Mapping[str, tuple[Located[FunctionFact], ...]]
            Function prototypes by name.
        calls : Mapping[str, tuple[Located[CallFact], ...]]
            Calls by called name.
        references : Mapping[str, tuple[str, ...]]
            Files that use a name in an expression (calls included), by name, in path order.
        variables : Mapping[str, tuple[Located[VariableFact], ...]]
            File-scope variables and static locals by name.
        typedefs : Mapping[str, tuple[Located[TypedefFact], ...]]
            Typedef declarations by name.
        macros : Mapping[str, tuple[Located[MacroFact], ...]]
            Macro definitions by name.
        includes : Mapping[str, tuple[IncludeFact, ...]]
            `#include` directives by including file.
        languages : Any
            The LanguageRegistry of the run: frontend and file kinds of every language (plan 20).
        addon_settings : Mapping[str, Mapping[str, Any]]
            Typed `[addon:<name>]` values, read by addon primitives through `ProjectView.settings` (plan 18, 7.3).
        project_files : Mapping[str, str]
            Text of the project files the languages of the run declare (`Language.project_files`), by relative path,
            read once from the project root; each frontend receives those of its language (`frontend`).
        file_kinds : tuple[tuple[str, str], ...]
            `[files]` entries the files were detected with, as (glob, value), kept so that a re-analysis of one file
            (the fix verification) gives it the same kind and language.
        checked : tuple[str, ...] | None
            Languages checked (`[jccs] languages`), kept for the same reason (None: every language).
        lexical_names : Mapping[str, frozenset[str]]
            Lexical typedef names of each C/H file (`lexical_typedef_names`), from the lex pass of the context or the
            cache, so that the cache stores them without the units (plan 38, MEM-01).
    """

    root: str
    files: Mapping[str, SourceFile]
    units: LazyUnits
    type_names: frozenset[str]
    facts: Mapping[str, FileFacts]
    function_definitions: Mapping[str, tuple[Located[FunctionFact], ...]]
    function_prototypes: Mapping[str, tuple[Located[FunctionFact], ...]]
    calls: Mapping[str, tuple[Located[CallFact], ...]]
    references: Mapping[str, tuple[str, ...]]
    variables: Mapping[str, tuple[Located[VariableFact], ...]]
    typedefs: Mapping[str, tuple[Located[TypedefFact], ...]]
    macros: Mapping[str, tuple[Located[MacroFact], ...]]
    includes: Mapping[str, tuple[IncludeFact, ...]]
    languages: Any = None
    addon_settings: Mapping[str, Mapping[str, Any]] = field(default_factory=lambda: MappingProxyType({}))
    project_files: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    file_kinds: tuple[tuple[str, str], ...] = ()
    checked: tuple[str, ...] | None = None
    lexical_names: Mapping[str, frozenset[str]] = field(default_factory=lambda: MappingProxyType({}))
    _memo: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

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
            Get the analysis of a C/H file, parsing it on first access.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            CUnit | None
                The unit, or None when the file is not a C/H file of the project.
        """
        return self.units[path] if path in self.units else None

    def frontend(self, language: str) -> Any:
        """
            Frontend of a language configured for this project: `LanguageFrontend.with_settings` with the
            `[addon:<name>]` values of the addon that provides the language (plan 24, section 6), then
            `with_project_files` with the project files the language declares, built once.

            Parameters
            ----------
            language : str
                The language ("" for `other` files).

            Returns
            ----------
            Any
                The LanguageFrontend, or None for `other` files and languages without frontend.
        """
        if not language or self.languages is None:
            return None
        frontends: dict[str, Any] = self._memo.setdefault("frontends", {})
        if language not in frontends:
            frontend: Any = self.languages.frontend(language)
            origin: Any = self.languages.origin(language) if frontend is not None and hasattr(self.languages, "origin") else None
            if frontend is not None and origin is not None:
                frontend = frontend.with_settings(self.addon_settings.get(origin.addon, MappingProxyType({})))
                frontend = frontend.with_project_files({path: self.project_files[path] for path in origin.project_files if path in self.project_files})
            frontends[language] = frontend
        return frontends[language]

    def language_hints(self, language: str) -> Mapping[str, Any]:
        """
            Result of the `hints` pre-pass of a language over its files (built once). A frontend that raises gives
            empty hints and an analysis failure on every file of the language (`analysis_failure`), except for a
            `ConfigError`: a setting or a project file the frontend refuses stops the run as a configuration error.

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            Mapping[str, Any]
                The hints (empty without frontend or when the pre-pass raised).

            Raises
            ----------
            ConfigError
                The pre-pass refused a setting or a project file (the addon's own subclass).
        """
        key: str = f"hints:{language}"
        if key not in self._memo:
            frontend: Any = self.frontend(language)
            hints: Mapping[str, Any] = MappingProxyType({})
            if frontend is not None:
                try:
                    hints = frontend.hints([item for item in self.files.values() if item.language == language and not item.binary and item.skipped is None], {})
                except ConfigError:
                    raise
                except Exception as error:  # noqa: BLE001 - a frontend bug is reported as jccs/analysis-error
                    self._memo.setdefault("hint_failures", {})[language] = error
            self._memo[key] = hints
        return self._memo[key]

    def hints_failure(self, language: str) -> BaseException | None:
        """
            Exception the `hints` pre-pass of a language raised, once `language_hints(language)` was asked.

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            BaseException | None
                The exception, or None.
        """
        failure: BaseException | None = self._memo.get("hint_failures", {}).get(language)
        return failure

    def language_unit(self, path: str) -> Any:
        """
            Analysis of any file by the frontend of its language (plan 20, LANG-06): the CUnit of a C file, the unit
            of the language's frontend otherwise (built on first access, kept until `release`). A frontend that raises
            on the file gives None and an analysis failure (`analysis_failure`, plan 20 section 6.3).

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            Any
                The unit, or None for `other` files, files without content, languages without frontend and files
                whose analysis raised.
        """
        if path in self.units:
            return self.units[path]
        source: SourceFile | None = self.files.get(path)
        if source is None or not source.language or source.binary or source.skipped is not None or self.languages is None:
            return None
        frontend: Any = self.frontend(source.language)
        if frontend is None:
            return None
        cache: dict[str, Any] = self._memo.setdefault("language_units", {})
        if path not in cache:
            hints: Mapping[str, Any] = self.language_hints(source.language)
            if self.hints_failure(source.language) is not None:
                cache[path] = None
            else:
                try:
                    cache[path] = frontend.analyse(source, hints)
                except Exception as error:  # noqa: BLE001 - a frontend bug is reported as jccs/analysis-error
                    self._memo.setdefault("unit_failures", {})[path] = error
                    cache[path] = None
        return cache[path]

    def analysis_failure(self, path: str) -> BaseException | None:
        """
            Exception the frontend raised while analysing a file (its `hints` pre-pass or its `analyse`), once
            `language_unit(path)` was asked.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            BaseException | None
                The exception, or None when the analysis did not raise (or did not run yet).
        """
        failure: BaseException | None = self._memo.get("unit_failures", {}).get(path)
        if failure is not None:
            return failure
        source: SourceFile | None = self.files.get(path)
        if source is None or "language_units" not in self._memo or path not in self._memo["language_units"]:
            return None
        return self.hints_failure(source.language)

    def release(self, path: str) -> None:
        """
            Drop the analysis of a file once its checks ran (plan 26, section 6): its C unit or its language unit,
            whose `memo` (models derived from the unit, plan 26 SPEED-01) is emptied too, so that a model still
            referenced elsewhere does not keep the others alive. A later `unit(path)` or `language_unit(path)` builds
            it again, the same; a unit built again stays until the next `release` of its path. The analysis failures
            and the None units (no frontend, analysis or hints that raised) are kept, so `analysis_failure` gives the
            same answer.

            A project whose memo holds KEPT_UNITS_MEMO_KEY (the fix engine, plan 30) keeps the units of the most recent
            released paths, up to its cap in estimated bytes (plan 38, MEM-05), and drops the oldest ones instead.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            None
                Nothing.
        """
        kept: Any = self._memo.get(KEPT_UNITS_MEMO_KEY)
        if kept is not None:
            cap, order = kept
            source: SourceFile | None = self.files.get(path)
            order[path] = len(source.raw) * UNIT_BYTES_PER_SOURCE_BYTE if source is not None else 0
            order.move_to_end(path)
            dropped: list[str] = []
            while len(order) > 1 and sum(order.values()) > cap:
                oldest: str = next(iter(order))
                del order[oldest]
                dropped.append(oldest)
            for item in dropped:
                self._drop(item)
            return
        self._drop(path)

    def _drop(self, path: str) -> None:
        """
            Drop the C unit or the language unit of a file (`release`).

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            None
                Nothing.
        """
        if path in self.units:
            self.units.release(path)
            return
        cache: dict[str, Any] = self._memo.get("language_units", {})
        unit: Any = cache.get(path)
        if unit is not None:
            del cache[path]
            memo: Any = getattr(unit, "memo", None)
            if isinstance(memo, dict):
                memo.clear()

    def files_of_language(self, language: str) -> tuple[SourceFile, ...]:
        """
            Files of a language, sorted by path.

            Parameters
            ----------
            language : str
                The language ("" for `other` files).

            Returns
            ----------
            tuple[SourceFile, ...]
                The files.
        """
        return tuple(source for source in self.files.values() if source.language == language)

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

    def callers(self, name: str) -> tuple[Located[CallFact], ...]:
        """
            Every call to a function.

            Parameters
            ----------
            name : str
                Function name.

            Returns
            ----------
            tuple[Located[CallFact], ...]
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
        return any(user != path for user in self.references.get(name, ()))

    def resolve_include(self, include: Include | IncludeFact, from_path: str) -> str | None:
        """
            Find the project file an `#include "..."` refers to: relative to the including file first, then
            to the project root, then by unique file name.

            Parameters
            ----------
            include : Include | IncludeFact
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
        matches: tuple[str, ...] = self._files_by_name().get(PurePosixPath(include.target).name, ())
        return matches[0] if len(matches) == 1 else None

    def _files_by_name(self) -> Mapping[str, tuple[str, ...]]:
        """
            Project files by file name (last path component), built once.

            Returns
            ----------
            Mapping[str, tuple[str, ...]]
                The paths of each file name, in path order.
        """
        index: Mapping[str, tuple[str, ...]] | None = self._memo.get("file_names")
        if index is None:
            index = _group((PurePosixPath(path).name, path) for path in self.files)
            self._memo["file_names"] = index
        return index

    def included_files(self, path: str) -> tuple[str, ...]:
        """
            Project files a file includes, directly or through other included files.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            tuple[str, ...]
                The resolved included files (the file itself excluded), sorted.
        """
        seen: set[str] = set()
        pending: list[str] = [path]
        while pending:
            current: str = pending.pop()
            for target in self._resolved_includes(current):
                if target != path and target not in seen:
                    seen.add(target)
                    pending.append(target)
        return tuple(sorted(seen))

    def _name_digests(self) -> tuple[Mapping[str, str], Mapping[str, str]]:
        """
            Hash of the cross-file facts of every name, over the whole project, built once: declarations
            (function definitions and prototypes with their parameters, variables, typedefs, macros) and uses
            (which files call or reference the name, with the calling function).

            Returns
            ----------
            tuple[Mapping[str, str], Mapping[str, str]]
                Declaration hash by name, use hash by name (hexadecimal SHA-256).
        """
        digests: tuple[Mapping[str, str], Mapping[str, str]] | None = self._memo.get("names")
        if digests is None:
            declarations: dict[str, list[str]] = {}
            uses: dict[str, list[str]] = {}
            for path, facts in self.facts.items():
                groups: tuple[tuple[str, tuple[Any, ...]], ...] = (
                    ("function", facts.functions), ("prototype", facts.prototypes), ("variable", facts.variables),
                    ("typedef", facts.typedefs), ("macro", facts.macros),
                )
                for kind, items in groups:
                    for item in items:
                        declarations.setdefault(item.name, []).append(f"{path}\0{kind}\0{json.dumps(item.to_dict(), sort_keys=True)}")
                for call in facts.calls:
                    uses.setdefault(call.name, []).append(f"{path}\0call\0{call.caller}")
                for name in facts.references:
                    uses.setdefault(name, []).append(f"{path}\0reference")
            digests = (
                {name: _hash_lines(entries) for name, entries in declarations.items()},
                {name: _hash_lines(entries) for name, entries in uses.items()},
            )
            self._memo["names"] = digests
        return digests

    def _resolved_includes(self, path: str) -> tuple[str, ...]:
        """
            Project files a file includes directly (memoised).

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            tuple[str, ...]
                The resolved files, in directive order.
        """
        key: str = f"includes:{path}"
        resolved: tuple[str, ...] | None = self._memo.get(key)
        if resolved is None:
            targets: list[str | None] = [self.resolve_include(include, path) for include in self.includes.get(path, ())]
            resolved = tuple(target for target in targets if target is not None)
            self._memo[key] = resolved
        return resolved

    def _facts_digest(self, path: str) -> str:
        """
            Hash of all the facts of one file (memoised); a file without facts (an included `.def` or `.inc` that no
            language checks, plan 37 HARDEN-06) is hashed by its content.

            Parameters
            ----------
            path : str
                Relative POSIX path of a C/H file.

            Returns
            ----------
            str
                Hexadecimal SHA-256.
        """
        key: str = f"facts:{path}"
        digest: str | None = self._memo.get(key)
        if digest is None:
            facts: FileFacts | None = self.facts.get(path)
            if facts is not None:
                digest = hashlib.sha256(json.dumps(facts.to_dict(), sort_keys=True).encode("utf-8", "surrogatepass")).hexdigest()
            else:
                source: SourceFile | None = self.files.get(path)
                digest = hashlib.sha256(b"content\0" + (source.raw if source is not None else b"")).hexdigest()
            self._memo[key] = digest
        return digest

    def dependency_digest(self, path: str) -> str:
        """
            Hash of every cross-file fact a check run on `path` may read (plan 09, section 8). Rule
            (conservative), on top of the path:
            - for every identifier written in `path` (used, defined, type word, callee, macro name...), the
              declarations of that name in the whole project: function definitions and prototypes with their
              parameters, variables, typedefs, macros, with the file of each;
            - for every function and variable `path` defines (the names `is_used_outside` is asked about), the
              uses of that name in the whole project: which files reference it, and every call with its caller;
            - the resolved path and all the facts of every project file `path` includes, directly or not.
            Each name contributes one hash over the whole project, so a change in another file changes the
            digest only if it changes a fact about one of these names (or an included file). The file's own
            facts are part of these hashes, which costs nothing: its content is in the cache key anyway. Line
            numbers are not facts, so moving code in another file changes no digest. Non-C/H files read no
            cross-file fact: their digest depends on their path only. With the same content, the same project
            typedef names and the same digest, the checks of `path` give the same results.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            str
                Hexadecimal SHA-256.
        """
        hasher: Any = hashlib.sha256()

        def feed(*parts: str) -> None:
            """
                Add text parts to the hash, each followed by a NUL separator.

                Parameters
                ----------
                *parts : str
                    The parts.

                Returns
                ----------
                None
                    Nothing.
            """
            for part in parts:
                hasher.update(part.encode("utf-8", "surrogatepass"))
                hasher.update(b"\0")

        feed("jccs-dependencies", str(DIGEST_VERSION), path)
        facts: FileFacts | None = self.facts.get(path)
        if facts is None:
            return hasher.hexdigest()
        declarations, uses = self._name_digests()
        for name in facts.identifiers:
            feed("declarations", name, declarations.get(name, ""))
        for name in sorted({item.name for item in facts.functions} | {item.name for item in facts.variables}):
            feed("uses", name, uses.get(name, ""))
        for header in self.included_files(path):
            feed("include", header, self._facts_digest(header))
        return hasher.hexdigest()


def build_project_context(
        contents: Mapping[str, bytes],
        *,
        root: str = ".",
        skipped: Mapping[str, str] | None = None,
        facts: Mapping[str, FileFacts] | None = None,
        lexical_names: Mapping[str, frozenset[str]] | None = None,
        extra_type_names: Iterable[str] = (),
        languages: Any = None,
        checked: Iterable[str] | None = None,
        file_kinds: Iterable[tuple[str, str]] = (),
        addon_settings: Mapping[str, Mapping[str, Any]] | None = None,
        project_files: Mapping[str, str] | None = None,
        progress: Callable[[str, int, int], None] | None = None,
        known_files: Mapping[str, SourceFile] | None = None,
        stop: Callable[[], bool] | None = None,
        keep_units: bool = True,
        targets: Iterable[str] = (),
        parse_context: bool = True,
) -> ProjectContext:
    """
        Load a whole project: decode every file, collect the typedef names of the whole project (lexing only),
        get the facts of every C/H file and build the cross-file indexes from them. Facts given by the caller
        are used as they are; the other files are parsed (with the project typedef names) and their units are
        kept. Files whose facts were given are parsed only on first `unit(path)` (plan 09, section 8).

        Parameters
        ----------
        contents : Mapping[str, bytes]
            Content of every file, by relative POSIX path.
        root : str
            Display name of the project root.
        skipped : Mapping[str, str] | None
            Files listed without content, with the reason (e.g. too large).
        facts : Mapping[str, FileFacts] | None
            Known facts by path. They must come from the same content parsed with the same project typedef
            names (`extract_facts` on `ProjectContext.unit(path)`); the caller keys them accordingly.
        lexical_names : Mapping[str, frozenset[str]] | None
            Known `lexical_typedef_names` by path (same content); the other files are lexed.
        extra_type_names : Iterable[str]
            Typedef names declared outside these files (re-analysis of one file of a larger project).
        languages : Any
            LanguageRegistry of the run (None: the vanilla languages, C and Make).
        checked : Iterable[str] | None
            Languages checked (`[jccs] languages`); files of the others are `other` (None: every language).
        file_kinds : Iterable[tuple[str, str]]
            `[files]` entries as (glob, value), applied before detection (plan 20, section 3.3).
        addon_settings : Mapping[str, Mapping[str, Any]] | None
            Typed `[addon:<name>]` values of the project.
        project_files : Mapping[str, str] | None
            Text of the declared project files, by relative path (`sources/engine/scanner.py:read_project_files`).
        progress : Callable[[str, int, int], None] | None
            Called with (`PROGRESS_CONTEXT`, files done, files) every `CONTEXT_BATCH` files decoded and detected (plan
            36, POLISH-05), then with (`PROGRESS_READING` or `PROGRESS_PARSING`, files done, files of the step) after
            each C/H file lexed, then parsed; a step with no file to process is not reported.
        known_files : Mapping[str, SourceFile] | None
            Files already loaded by path, used as they are instead of being decoded and detected again; they must come
            from the same content, `[files]` entries, languages and checked languages (the fix verification replaces
            one file of a project, `sources/fixers/scope.py`).
        stop : Callable[[], bool] | None
            Asked before each C/H file to lex or parse (`RunBudget.expired` of `check --timeout`): once it answers True,
            the files left are neither lexed nor parsed, and have no facts; the run then checks none of them.
        keep_units : bool
            Whether the units parsed for the facts are kept (the fix engine and the tests); False keeps only the facts
            and the typedef names of every file, and the tokens of the most recent ones in a `TokenCache` (plan 38,
            MEM-01): a check builds each unit again when its checks run, and releases it after them.
        targets : Iterable[str]
            With `keep_units` False, the files the run checks: the units of the first of them, in path order (the order
            of the checks), are kept up to `CONTEXT_UNIT_KEEP_BYTES` estimated bytes, so that a project that fits is
            parsed once; the other files keep only their bytes (lazy `SourceFile`, plan 38 MEM-03).
        parse_context : bool
            Whether the C/H files outside `targets` are parsed for their facts; False when no rule of C reads the facts of
            other files (no rule at the project layer, plan 38 MEM-02): they are lexed for their typedef names only, and
            have no facts. Ignored without `targets`.

        Returns
        ----------
        ProjectContext
            The project context.
    """
    from sources.languages.kinds import assign_kind
    from sources.languages.registry import VANILLA_LANGUAGES

    registry: Any = languages if languages is not None else VANILLA_LANGUAGES
    checked_targets: frozenset[str] = frozenset(targets)
    entries: tuple[tuple[str, str], ...] = tuple(file_kinds)
    checked_languages: tuple[str, ...] | None = tuple(checked) if checked is not None else None
    known_facts: Mapping[str, FileFacts] = facts or {}
    known_names: Mapping[str, frozenset[str]] = lexical_names or {}
    files: dict[str, SourceFile] = {}
    every: list[str] = sorted(set(contents) | set(skipped or {}))
    if progress is not None and every:
        progress(PROGRESS_CONTEXT, 0, len(every))
    for done, path in enumerate(every, 1):
        if progress is not None and (done % CONTEXT_BATCH == 0 or done == len(every)):
            progress(PROGRESS_CONTEXT, done, len(every))
        loaded: SourceFile | None = (known_files or {}).get(path)
        if loaded is not None:
            files[path] = loaded
            continue
        reason: str | None = (skipped or {}).get(path)
        raw: bytes = b"" if reason else contents[path]
        kind: str = assign_kind(path, raw[:256], registry=registry.kinds, languages=checked_languages, files=entries)
        # A file the run does not check keeps only its bytes (plan 38, MEM-03): its text is decoded when a rule reads it.
        files[path] = build_source_file(path, raw, skipped=reason, kind=kind, language=registry.kinds.language_of(kind),
                                        lazy=not keep_units and path not in checked_targets)
    c_files: dict[str, SourceFile] = {path: source for path, source in files.items() if source.is_c_like}
    tokens: TokenCache = TokenCache() if not keep_units else TokenCache(limit=sum(len(source.raw) for source in c_files.values()) * TOKEN_BYTES_PER_SOURCE_BYTE)
    type_names: set[str] = set(extra_type_names)
    to_lex: int = sum(1 for path in c_files if path not in known_names)
    lexed: int = 0
    file_names: dict[str, frozenset[str]] = {}
    for path, source in c_files.items():
        names: frozenset[str] | None = known_names.get(path)
        if names is None:
            if stop is not None and stop():
                break
            if TYPEDEF_KEYWORD not in source.raw:
                # No `typedef` token can come from a file without the word (plan 38, MEM-01): its names are known
                # without lexing it, and the parse pass lexes it once.
                names = frozenset()
            else:
                lexed_tokens: tuple[Token, ...] = lex_unit(source)
                names = lexical_typedef_names(source, lexed_tokens)
                tokens.put(path, source, lexed_tokens)
            lexed += 1
            if progress is not None:
                progress(PROGRESS_READING, lexed, to_lex)
        file_names[path] = names
        type_names.update(names)
    frozen_names: frozenset[str] = frozenset(type_names)
    units: LazyUnits = LazyUnits(MappingProxyType(c_files), frozen_names, keep=keep_units, tokens=tokens if not keep_units else None)
    kept_bytes: int = 0
    every_facts: dict[str, FileFacts] = {}
    to_parse: int = sum(1 for path in c_files if path not in known_facts and (parse_context or not checked_targets or path in checked_targets))
    parsed: int = 0
    for path, source in c_files.items():
        given: FileFacts | None = known_facts.get(path)
        if given is None and not parse_context and checked_targets and path not in checked_targets:
            continue
        if given is None:
            if stop is not None and stop():
                break
            unit: CUnit = build_unit(source, frozen_names, tokens.take(path))
            estimate: int = len(source.raw) * UNIT_BYTES_PER_SOURCE_BYTE
            if keep_units or (path in checked_targets and kept_bytes + estimate <= CONTEXT_UNIT_KEEP_BYTES):
                units.store(unit)
                kept_bytes += estimate
            given = extract_facts(unit)
            parsed += 1
            if progress is not None:
                progress(PROGRESS_PARSING, parsed, to_parse)
        every_facts[path] = given
    ordered: list[tuple[str, FileFacts]] = list(every_facts.items())
    return ProjectContext(
        root=root,
        files=MappingProxyType(files),
        units=units,
        type_names=frozen_names,
        facts=MappingProxyType(every_facts),
        function_definitions=_group((item.name, Located(path, item)) for path, data in ordered for item in data.functions),
        function_prototypes=_group((item.name, Located(path, item)) for path, data in ordered for item in data.prototypes),
        calls=_group((item.name, Located(path, item)) for path, data in ordered for item in data.calls),
        references=_group((name, path) for path, data in ordered for name in data.references),
        variables=_group((item.name, Located(path, item)) for path, data in ordered for item in data.variables),
        typedefs=_group((item.name, Located(path, item)) for path, data in ordered for item in data.typedefs),
        macros=_group((item.name, Located(path, item)) for path, data in ordered for item in data.macros),
        includes=MappingProxyType({path: data.includes for path, data in ordered}),
        languages=registry,
        addon_settings=MappingProxyType(dict(addon_settings or {})),
        project_files=MappingProxyType(dict(project_files or {})),
        file_kinds=entries,
        checked=checked_languages,
        lexical_names=MappingProxyType(file_names),
    )
