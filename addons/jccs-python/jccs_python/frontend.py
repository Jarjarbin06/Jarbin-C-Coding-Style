"""
    Frontend of the `python` language (plan 23, section 4): lossless tokens over `tokenize`, a syntax tree over `ast`
    with error nodes, the vocabulary, the project hints (target version, first-party names), the dependency digest of
    a file (the modules of the first-party packages it imports from) and the safe-fix verifier. `analyse` never raises:
    broken input gives a fallback token stream, error nodes and `unit.errors`.

    The facts of a file are its imports (`ImportFacts`) and `link` builds the project symbol index (`SymbolIndex`, plan
    28 PY4): which files import which names from a first-party module. No check reads them (no rule of the addon is of
    project scope); the project rename fixer reads the index through `FixContext.project.index()`.
"""
import ast
import hashlib
import re
import sys
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Any, TypeVar

from jccs_api.analysis import SourceFile
from jccs_api.frontend import LanguageFrontend, LanguageIndex, Verifier, Vocabulary
from jccs_api.primitives import Layer
from jccs_python.constants import ERROR_KIND, FLAG_DOCSTRING, LANGUAGE, PACKAGE_STEM, PYPROJECT_FILE, TOKEN_KINDS, TRIVIA_KINDS
from jccs_python.parsing import quiet_parse
from jccs_python.settings import read_settings, resolve_target_version, running_version
from jccs_python.tokens import PythonToken, build_tokens, fallback_lex, lex, line_starts, row_starts
from jccs_python.tree import NODE_KINDS, ParseIssue, PythonNode, build_tree, resolve_tokens
from jccs_python.verifier import PythonVerifier


__all__ = [
    "SYMBOL_INDEX_KEY",
    "ImportFacts",
    "ModuleIndex",
    "PythonFrontend",
    "PythonUnit",
    "SymbolIndex",
    "UnitMemo",
    "analyse_source",
    "first_party_names",
    "frontend_settings",
    "import_facts",
    "imported_packages",
    "indexed_paths",
    "module_index",
    "project_index",
    "relative_package",
    "unit_memo",
]


# Code contexts of the language (plan 23, section 4.4).
CONTEXTS: frozenset[str] = frozenset({"comment", "string", "docstring", "fstring", "bracket", "annotation", "decorator", "module", "class_body",
                                      "function_body"})

# Common kinds that stand for kinds of the language, so that the generic primitives of JCCS (`token_forbid`,
# `node_forbid`, `node_metric`, `naming`, ...) read Python units: loops, imports, the multi-way branch, f-string and
# t-string parts as strings, non-logical line breaks as line breaks.
ALIASES: Mapping[str, frozenset[str]] = MappingProxyType({
    "loop": frozenset({"for", "while"}),
    "import": frozenset({"import", "import_from"}),
    "switch": frozenset({"match"}),
    "case": frozenset({"match_case"}),
    "string": frozenset(kind for kind in TOKEN_KINDS if kind.startswith(("fstring_", "tstring_"))),
    "newline": frozenset({"nl"}),
})

# Hint key: the target version of the parser, (3, N).
TARGET_HINT: str = "target_version"

# Hint key: top-level names of the first-party modules (module index and `known_first_party`).
FIRST_PARTY_HINT: str = "first_party"

# Hint key: top-level names forced into the third-party group (`known_third_party`).
THIRD_PARTY_HINT: str = "third_party"

# Suffixes of importable Python files.
MODULE_SUFFIXES: frozenset[str] = frozenset({".py", ".pyw", ".pyi"})

# Folder of the `src` layout, stripped to get the import names.
SOURCE_FOLDER: str = "src"

# A Python identifier.
IDENTIFIER_PATTERN: re.Pattern[str] = re.compile(r"[^\W\d]\w*")

# `from <dots><package> import` in a text: a light scan, not a parse (`imported_packages`). It may also match words in
# strings and comments, or `raise ... from x` followed by an `import` line: that only widens a dependency digest.
FROM_IMPORT_PATTERN: re.Pattern[str] = re.compile(
    r"\bfrom\b[\s\\]*((?:\.[\s\\]*)*)([^\W\d]\w*(?:[\s\\]*\.[\s\\]*[^\W\d]\w*)*)?[\s\\]*\bimport\b"
)

# Blanks and line continuations inside a dotted name matched by FROM_IMPORT_PATTERN.
NAME_GAP_PATTERN: re.Pattern[str] = re.compile(r"[\s\\]+")

# Module indexes kept in memory (one per distinct list of indexed paths; a run has one).
INDEX_CACHE_SIZE: int = 4

# Key of the project symbol index in the `LanguageIndex` data of the language (`PythonFrontend.link`, plan 28 PY4).
SYMBOL_INDEX_KEY: str = "symbols"


class UnitMemo(dict[str, Any]):
    """
        Memo of a `PythonUnit` (`unit_memo`): a dict that also knows the tree of its unit. `clear`, which JCCS calls when
        it drops the unit once its file is checked (`ProjectContext.release`, plan 26 SPEED-04), also cuts the parent
        links of the tree: the nodes then hold no reference cycle and the unit is freed at once by reference counting,
        instead of becoming cyclic garbage the collector must walk.
        (dict)

        Attributes
        ----------
        tree : PythonNode | None
            The `file` node of the unit (None until the unit is built).
    """

    def __init__(self) -> None:
        """
            Create an empty memo.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self.tree: PythonNode | None = None

    def clear(self) -> None:
        """
            Drop every model and cut the parent links of the tree (the unit is being released: nothing reads it again).

            Returns
            ----------
            None
                Nothing.
        """
        super().clear()
        tree: PythonNode | None = self.tree
        self.tree = None
        if tree is None:
            return
        pending: list[PythonNode] = [tree]
        while pending:
            node: PythonNode = pending.pop()
            node.parent = None
            pending.extend(node.children)


@dataclass(frozen=True, slots=True)
class PythonUnit:
    """
        Analysis of one Python file.
        (dataclass)

        Attributes
        ----------
        source : SourceFile
            The file.
        tokens : tuple[PythonToken, ...]
            Lossless token stream.
        tree : PythonNode
            The `file` node.
        errors : tuple[ParseIssue, ...]
            Tokenizer and syntax errors, in file order (empty for a healthy file).
        target : tuple[int, int]
            Version the parser targeted.
        memo : dict[str, Any]
            Models derived from the unit, built once and shared by every check of the run (`unit_memo`, plan 26
            SPEED-01); it lives and dies with the unit. Not part of equality. A `UnitMemo`, whose `clear` also cuts
            the parent links of the tree when the unit is released.
    """

    source: SourceFile
    tokens: tuple[PythonToken, ...]
    tree: PythonNode
    errors: tuple[ParseIssue, ...] = ()
    target: tuple[int, int] = (sys.version_info.major, sys.version_info.minor)
    memo: dict[str, Any] = field(default_factory=UnitMemo, compare=False, repr=False)

    def __post_init__(self) -> None:
        """
            Give the memo the tree of the unit, for `UnitMemo.clear`.

            Returns
            ----------
            None
                Nothing.
        """
        if isinstance(self.memo, UnitMemo):
            self.memo.tree = self.tree


# Value built by `unit_memo`.
Memoised = TypeVar("Memoised")


def unit_memo(unit: Any, key: str, build: Callable[[], Memoised]) -> Memoised:
    """
        Model derived from a unit, built on the first call and returned as is afterwards (plan 26, SPEED-01): every
        check of a run shares it. A unit without a memo (not a `PythonUnit`) gets a fresh model each time.

        Parameters
        ----------
        unit : Any
            The unit (`PythonUnit`).
        key : str
            Name of the model, unique per kind of model and its parameters (`"layout"`, `"code"`...).
        build : Callable[[], Memoised]
            Builds the model.

        Returns
        ----------
        Memoised
            The model.
    """
    memo: dict[str, Any] | None = getattr(unit, "memo", None)
    if memo is None:
        return build()
    if key not in memo:
        memo[key] = build()
    return memo[key]


def frontend_settings(frontend: Any) -> Mapping[str, Any]:
    """
        `[addon:python]` values a frontend was configured with (`LanguageFrontend.with_settings` of JCCS).

        Parameters
        ----------
        frontend : Any
            The frontend.

        Returns
        ----------
        Mapping[str, Any]
            The typed values (empty when the project has no `[addon:python]`).
    """
    settings: Any = getattr(frontend, "settings", None)
    return settings if isinstance(settings, Mapping) else MappingProxyType({})


def module_index(paths: Iterable[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """
        Module index of a project from its paths only (plan 23, section 4.5): dotted names relative to the root and
        to `src/`, and the top-level names of the first-party modules.

        Parameters
        ----------
        paths : Iterable[str]
            Relative POSIX paths of the Python files.

        Returns
        ----------
        tuple[tuple[str, ...], tuple[str, ...]]
            Sorted dotted names, and sorted top-level names.
    """
    modules: set[str] = set()
    tops: set[str] = set()
    for path in paths:
        item: PurePosixPath = PurePosixPath(path)
        if item.suffix not in MODULE_SUFFIXES:
            continue
        parts: list[str] = [*item.parent.parts, item.stem]
        if parts and parts[-1] == PACKAGE_STEM:
            parts.pop()
        if not parts or not all(IDENTIFIER_PATTERN.fullmatch(part) for part in parts):
            continue
        modules.add(".".join(parts))
        if parts[0] == SOURCE_FOLDER and len(parts) > 1:
            modules.add(".".join(parts[1:]))
            tops.add(parts[1])
        else:
            tops.add(parts[0])
    return tuple(sorted(modules)), tuple(sorted(tops))


@dataclass(frozen=True, slots=True)
class ModuleIndex:
    """
        Module index of a project (`project_index`): what the first-party names of the hints, the check `PYGOOGLE-I1`
        and the dependency digests are built from.
        (dataclass)

        Attributes
        ----------
        modules : frozenset[str]
            Dotted names of every module (relative to the root and to `src/`).
        tops : tuple[str, ...]
            Sorted top-level names of the first-party modules.
        by_top : Mapping[str, tuple[str, ...]]
            Sorted dotted names of the modules by their first part.
    """

    modules: frozenset[str]
    tops: tuple[str, ...]
    by_top: Mapping[str, tuple[str, ...]]


def indexed_paths(sources: Iterable[SourceFile]) -> tuple[str, ...]:
    """
        Paths the module index is built from: the Python files that are neither binary nor skipped, the files JCCS
        gives to the `hints` pre-pass. The one file list of the first-party names (hints), of the module names
        (`PYGOOGLE-I1`) and of the dependency digests.

        Parameters
        ----------
        sources : Iterable[SourceFile]
            Python files of the project.

        Returns
        ----------
        tuple[str, ...]
            Their relative POSIX paths, in the given order.
    """
    return tuple(source.path for source in sources if not source.binary and source.skipped is None)


@lru_cache(maxsize=INDEX_CACHE_SIZE)
def project_index(paths: tuple[str, ...]) -> ModuleIndex:
    """
        Module index of a list of indexed paths (`indexed_paths`), memoised: a pure function of the paths, built once
        per run instead of once per check.

        Parameters
        ----------
        paths : tuple[str, ...]
            The indexed paths.

        Returns
        ----------
        ModuleIndex
            The index.
    """
    modules, tops = module_index(paths)
    by_top: dict[str, list[str]] = {}
    for module in modules:
        by_top.setdefault(module.split(".", 1)[0], []).append(module)
    return ModuleIndex(frozenset(modules), tops, MappingProxyType({top: tuple(names) for top, names in by_top.items()}))


def first_party_names(index: ModuleIndex, known_first_party: Iterable[str]) -> tuple[str, ...]:
    """
        First-party top-level names of a project: those of its module index and those of `known_first_party`.

        Parameters
        ----------
        index : ModuleIndex
            Module index of the project.
        known_first_party : Iterable[str]
            `known_first_party` of `[addon:python]`.

        Returns
        ----------
        tuple[str, ...]
            The sorted names.
    """
    return tuple(sorted(set(index.tops) | set(known_first_party)))


def relative_package(path: str, level: int, module: str | None) -> str:
    """
        Dotted package a `from` import names: its module for an absolute import, else the package of the file
        (`src/` stripped) climbed `level - 1` times, followed by the module.

        Parameters
        ----------
        path : str
            Relative path of the importing file.
        level : int
            Number of leading dots (0: absolute).
        module : str | None
            Dotted name after the dots (None for `from . import x`).

        Returns
        ----------
        str
            The package ("" when the dots climb above the root and no module follows).
    """
    if not level:
        return module or ""
    base: list[str] = list(PurePosixPath(path).parent.parts)
    if base and base[0] == SOURCE_FOLDER:
        base = base[1:]
    if level > 1:
        base = base[:len(base) - (level - 1)] if level - 1 <= len(base) else []
    return ".".join([*base, *([module] if module else [])])


def imported_packages(path: str, text: str) -> frozenset[str]:
    """
        Packages a file imports names from (`from x import y`, relative imports resolved), found by a light scan of
        its text (FROM_IMPORT_PATTERN): every `from` import of the file is seen, and a few false matches may be added.

        Parameters
        ----------
        path : str
            Relative path of the file.
        text : str
            Its decoded text.

        Returns
        ----------
        frozenset[str]
            The dotted package names.
    """
    packages: set[str] = set()
    for match in FROM_IMPORT_PATTERN.finditer(text):
        dots, name = match.group(1), match.group(2)
        package: str = relative_package(path, dots.count("."), NAME_GAP_PATTERN.sub("", name) if name else None)
        if package:
            packages.add(package)
    return frozenset(packages)


def _within(module: str, base: str) -> bool:
    """
        Whether a dotted module is a package or one of its submodules.

        Parameters
        ----------
        module : str
            The dotted module.
        base : str
            The dotted package.

        Returns
        ----------
        bool
            True when `module` is `base` or under it.
    """
    return module == base or module.startswith(base + ".")


@dataclass(frozen=True, slots=True)
class ImportFacts:
    """
        Imports of one Python file (`PythonFrontend.facts`, plan 28 PY4), relative imports resolved from its path.
        (dataclass)

        Attributes
        ----------
        names : tuple[str, ...]
            Dotted names other files import the file by (`module_index`: relative to the root and to `src/`).
        broken : bool
            The file does not parse: its imports are unknown.
        imports : tuple[tuple[str, str, str | None, bool], ...]
            `from package import name as asname`: (package, name, asname or None, whether the import is at module
            level, outside any function or class).
        modules : tuple[tuple[str, str | None, bool], ...]
            `import dotted as asname`: (dotted, asname or None, whether at module level).
        stars : tuple[str, ...]
            Packages of the `from package import *` of the file.
    """

    names: tuple[str, ...] = ()
    broken: bool = False
    imports: tuple[tuple[str, str, str | None, bool], ...] = ()
    modules: tuple[tuple[str, str | None, bool], ...] = ()
    stars: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form of the facts.

            Returns
            ----------
            dict[str, Any]
                Lists of the fields.
        """
        return {"names": list(self.names), "broken": self.broken, "imports": [list(item) for item in self.imports],
                "modules": [list(item) for item in self.modules], "stars": list(self.stars)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ImportFacts":
        """
            Facts from their JSON form.

            Parameters
            ----------
            data : Mapping[str, Any]
                Result of `to_dict`.

            Returns
            ----------
            ImportFacts
                The facts.
        """
        return cls(tuple(data.get("names", ())), bool(data.get("broken", False)),
                   tuple((str(item[0]), str(item[1]), item[2], bool(item[3])) for item in data.get("imports", ())),
                   tuple((str(item[0]), item[1], bool(item[2])) for item in data.get("modules", ())), tuple(data.get("stars", ())))

    def refers_to(self, modules: frozenset[str]) -> bool:
        """
            Whether the file may reach a name of some modules through its imports: it imports from one of them (or
            imports one of them from its package), star-imports one of them or a package holding one, or imports one
            of them or a package holding one as a module.

            Parameters
            ----------
            modules : frozenset[str]
                Dotted module names.

            Returns
            ----------
            bool
                True when it may.
        """
        if any(package in modules or f"{package}.{name}" in modules for package, name, _, _ in self.imports):
            return True
        if any(_within(module, package) for package in self.stars for module in modules):
            return True
        return any(_within(module, dotted if asname else dotted.split(".", 1)[0]) for dotted, asname, _ in self.modules for module in modules)


def import_facts(path: str, text: str) -> ImportFacts:
    """
        Imports of a Python file (plan 28, PY4), read from its syntax tree with the running interpreter.

        Parameters
        ----------
        path : str
            Relative POSIX path of the file.
        text : str
            Its decoded text.

        Returns
        ----------
        ImportFacts
            The facts (`broken` when the text does not parse).
    """
    names: tuple[str, ...] = module_index((path,))[0]
    try:
        tree: ast.AST = quiet_parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return ImportFacts(names, True)
    imports: list[tuple[str, str, str | None, bool]] = []
    modules: list[tuple[str, str | None, bool]] = []
    stars: list[str] = []
    pending: list[tuple[ast.AST, bool]] = [(tree, True)]
    while pending:
        node, top = pending.pop()
        if isinstance(node, ast.ImportFrom):
            package: str = relative_package(path, node.level, node.module)
            for alias in node.names:
                if alias.name == "*":
                    stars.append(package)
                elif package:
                    imports.append((package, alias.name, alias.asname, top))
        elif isinstance(node, ast.Import):
            modules.extend((alias.name, alias.asname, top) for alias in node.names)
        inner: bool = top and not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda)
        pending.extend((child, inner) for child in ast.iter_child_nodes(node))
    return ImportFacts(names, False, tuple(sorted(imports, key=repr)), tuple(sorted(modules, key=repr)), tuple(sorted(set(stars))))


@dataclass(frozen=True, slots=True)
class SymbolIndex:
    """
        Project symbol index of the Python files (plan 28, PY4): the module index and the imports of each file, built
        by `PythonFrontend.link` and read through `FixContext.project.index()` (`LanguageIndex.data[SYMBOL_INDEX_KEY]`).
        (dataclass)

        Attributes
        ----------
        modules : ModuleIndex
            Module index of the project.
        files : Mapping[str, ImportFacts]
            Imports of each analysed Python file, by path.
        project_files : Mapping[str, str]
            Text of the project files of the language (`pyproject.toml`), by path: they may name a module-level object
            (an entry point).
    """

    modules: ModuleIndex
    files: Mapping[str, ImportFacts]
    project_files: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    def files_of(self, modules: frozenset[str]) -> tuple[str, ...]:
        """
            Files that are one of some modules (a module and its stub both are).

            Parameters
            ----------
            modules : frozenset[str]
                Dotted module names.

            Returns
            ----------
            tuple[str, ...]
                Their paths, sorted.
        """
        return tuple(sorted(path for path, facts in self.files.items() if modules.intersection(facts.names)))

    def importers(self, modules: frozenset[str]) -> tuple[str, ...]:
        """
            Files that may reach a name of some modules through their imports (`ImportFacts.refers_to`).

            Parameters
            ----------
            modules : frozenset[str]
                Dotted module names.

            Returns
            ----------
            tuple[str, ...]
                Their paths, sorted.
        """
        return tuple(sorted(path for path, facts in self.files.items() if facts.refers_to(modules)))


def _target_of(hints: Mapping[str, Any]) -> tuple[int, int]:
    """
        Target version from the hints, else the running interpreter.

        Parameters
        ----------
        hints : Mapping[str, Any]
            Hints of the run.

        Returns
        ----------
        tuple[int, int]
            The target version.
    """
    value: Any = hints.get(TARGET_HINT) if isinstance(hints, Mapping) else None
    if isinstance(value, tuple | list) and len(value) == 2 and all(isinstance(item, int) for item in value):
        return value[0], value[1]
    return running_version()


def _broken_unit(source: SourceFile, target: tuple[int, int], error: BaseException) -> PythonUnit:
    """
        Unit of a file the frontend failed to analyse (a bug): fallback tokens and one error node.

        Parameters
        ----------
        source : SourceFile
            The file.
        target : tuple[int, int]
            Target version.
        error : BaseException
            What failed.

        Returns
        ----------
        PythonUnit
            The unit.
    """
    text: str = source.text
    tokens: tuple[PythonToken, ...] = build_tokens(text, fallback_lex(text, 0, len(text)))
    message: str = f"internal error of the Python frontend: {type(error).__name__}: {error}"
    root: PythonNode = PythonNode("file", tokens[0] if tokens else None, tokens[-1] if tokens else None)
    if tokens:
        node: PythonNode = PythonNode(ERROR_KIND, tokens[0], tokens[-1], {"message": message, "line": 1, "column": 1})
        node.parent = root
        root.children.append(node)
    return PythonUnit(source, tokens, root, (ParseIssue("syntax", message, 1, 1, 1, 1),), target)


def analyse_source(source: SourceFile, target: tuple[int, int]) -> PythonUnit:
    """
        Tokens, tree and errors of one Python file.

        Parameters
        ----------
        source : SourceFile
            The file.
        target : tuple[int, int]
            `feature_version` of the parser.

        Returns
        ----------
        PythonUnit
            The unit.
    """
    text: str = source.text
    raw, lex_errors = lex(text)
    tree = build_tree(text, raw, row_starts(text), target)
    tokens: tuple[PythonToken, ...] = build_tokens(text, raw, ((index, FLAG_DOCSTRING) for index in tree.docstring_tokens))
    resolve_tokens(tree.nodes, tokens)
    issues: list[ParseIssue] = list(tree.issues)
    if lex_errors:
        starts: tuple[int, ...] = line_starts(text)
        for error in lex_errors:
            line: int = max(_line_index(starts, error.offset), 0)
            column: int = error.offset - (starts[line] if starts else 0) + 1
            issues.append(ParseIssue("token", error.message, line + 1, column, line + 1, column))
    issues.sort(key=lambda issue: (issue.line, issue.column, issue.kind))
    return PythonUnit(source, tokens, tree.root, tuple(issues), target)


def _line_index(starts: Sequence[int], offset: int) -> int:
    """
        0-based line holding an offset.

        Parameters
        ----------
        starts : Sequence[int]
            Line starts.
        offset : int
            The offset.

        Returns
        ----------
        int
            The line index (0 for an empty text).
    """
    return max(bisect_right(starts, offset) - 1, 0)


# Project whose module index `_index_of` built last: its file mapping and the index (one entry, replaced by the next
# project; it keeps that mapping alive until then).
_LAST_INDEX: list[tuple[Any, ModuleIndex]] = []


def _index_of(project: Any) -> ModuleIndex:
    """
        Module index of a project for `dependency_digest`, built once per project (the digest is asked for every file;
        the index is a function of the whole file list, of the language of this frontend).

        Parameters
        ----------
        project : Any
            The project context (its `files`).

        Returns
        ----------
        ModuleIndex
            The index of its indexed Python files.
    """
    files: Any = project.files
    if _LAST_INDEX and _LAST_INDEX[0][0] is files:
        return _LAST_INDEX[0][1]
    index: ModuleIndex = project_index(indexed_paths(source for source in files.values() if source.language == LANGUAGE))
    _LAST_INDEX[:] = [(files, index)]
    return index


class PythonFrontend(LanguageFrontend):
    """
        Frontend of the `python` language: tokens, syntax tree, hints, verifier, and the imports of each file linked
        into the project symbol index (plan 28 PY4; no check reads them, PYTHON-18).
        (LanguageFrontend)

        Attributes
        ----------
        name : str
            `python`.
        version : str
            `1+py<major>.<minor>` of the running interpreter: tokens and trees depend on it (PYTHON-17).
        layers : frozenset[Layer]
            REPOSITORY, TEXT, TOKENS, SYNTAX and PROJECT (the module index of `PYGOOGLE-I1`, `link`).
        vocabulary : Vocabulary
            Token kinds, trivia kinds, node kinds, contexts and aliases.
    """

    name = "python"
    version = f"1+py{sys.version_info.major}.{sys.version_info.minor}"
    layers = frozenset({Layer.REPOSITORY, Layer.TEXT, Layer.TOKENS, Layer.SYNTAX, Layer.PROJECT})
    vocabulary = Vocabulary(token_kinds=TOKEN_KINDS, trivia_kinds=TRIVIA_KINDS, node_kinds=NODE_KINDS, contexts=CONTEXTS, aliases=ALIASES)

    def hints(self, sources: Sequence[SourceFile], cached: Mapping[str, Any]) -> Mapping[str, Any]:
        """
            Project hints, resolved once per run: the target version (`auto`: the `requires-python` lower bound of the
            project file `pyproject.toml`) and the first-party and third-party names. The module names are not a hint
            (adding a module would change the cache key of every Python file): `dependency_digest` gives each file the
            modules it depends on.

            Parameters
            ----------
            sources : Sequence[SourceFile]
                Python files of the project.
            cached : Mapping[str, Any]
                Unused (the index is a function of the paths).

            Returns
            ----------
            Mapping[str, Any]
                `target_version`, `first_party`, `third_party`.

            Raises
            ----------
            TargetVersionError
                `target_version` is invalid, or `pyproject.toml` cannot give it (`python:E0001`, with its path and line).
            ModuleNameError
                A module list of `[addon:python]` holds an invalid name (`python:E0002`).
        """
        settings = read_settings(frontend_settings(self))
        index: ModuleIndex = project_index(indexed_paths(sources))
        return MappingProxyType({
            TARGET_HINT: resolve_target_version(settings.target_version, self.project_files.get(PYPROJECT_FILE), path=PYPROJECT_FILE),
            FIRST_PARTY_HINT: first_party_names(index, settings.known_first_party),
            THIRD_PARTY_HINT: tuple(sorted(settings.known_third_party)),
        })

    def dependency_digest(self, path: str, project: Any) -> str:
        """
            What the findings of a file depend on besides the file and the hints (plan 26, SPEED-05): the module names
            under the top-level packages it imports names from (`PYGOOGLE-I1` reads them to tell a module from another
            name). Adding a module to a package therefore invalidates only the files that import from that package.

            Parameters
            ----------
            path : str
                Relative POSIX path of a Python file.
            project : Any
                The project context (its `files`).

            Returns
            ----------
            str
                SHA-256 of the module names, or "" when the file imports from no package of the project.
        """
        source: SourceFile | None = project.files.get(path)
        if source is None or source.binary or source.skipped is not None:
            return ""
        tops: set[str] = {package.split(".", 1)[0] for package in imported_packages(path, source.text)}
        if not tops:
            return ""
        index: ModuleIndex = _index_of(project)
        names: list[str] = [name for top in sorted(tops) for name in index.by_top.get(top, ())]
        if not names:
            return ""
        return hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> PythonUnit:
        """
            Analyse one file. Never raises.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Result of `hints` (the target version; empty: the running interpreter).

            Returns
            ----------
            PythonUnit
                The unit.
        """
        target: tuple[int, int] = _target_of(hints)
        try:
            return analyse_source(source, target)
        except Exception as error:  # noqa: BLE001 - analyse must never raise (plan 20, section 4.1)
            return _broken_unit(source, target, error)

    def facts(self, unit: Any) -> ImportFacts | None:
        """
            Imports of a unit (plan 28, PY4): what the project symbol index is linked from.

            Parameters
            ----------
            unit : Any
                A PythonUnit.

            Returns
            ----------
            ImportFacts | None
                The facts, or None for another unit.
        """
        if not isinstance(unit, PythonUnit):
            return None
        return import_facts(unit.source.path, unit.source.text)

    def link(self, facts: Mapping[str, Any], sources: Mapping[str, SourceFile]) -> LanguageIndex:
        """
            Project symbol index (plan 28, PY4): the module index of the files, their imports and the project files.

            Parameters
            ----------
            facts : Mapping[str, Any]
                Facts by path (`ImportFacts`).
            sources : Mapping[str, SourceFile]
                Files by path.

            Returns
            ----------
            LanguageIndex
                The index, holding a `SymbolIndex` under SYMBOL_INDEX_KEY.
        """
        files: dict[str, ImportFacts] = {path: item for path, item in facts.items() if isinstance(item, ImportFacts)}
        index: SymbolIndex = SymbolIndex(project_index(indexed_paths(sources.values())), MappingProxyType(files), MappingProxyType(dict(self.project_files)))
        return LanguageIndex(MappingProxyType({SYMBOL_INDEX_KEY: index}))

    def verifier(self) -> Verifier | None:
        """
            Verifier of the safe fixes.

            Returns
            ----------
            Verifier | None
                A PythonVerifier.
        """
        return PythonVerifier()
