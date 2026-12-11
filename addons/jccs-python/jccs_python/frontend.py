"""
    Frontend of the `python` language (plan 23, section 4): lossless tokens over `tokenize`, a syntax tree over `ast`
    with error nodes, the vocabulary, the project hints (target version, module index) and the safe-fix verifier.
    `analyse` never raises: broken input gives a fallback token stream, error nodes and `unit.errors`.
"""
import re
import sys
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Any

from jccs_api.analysis import SourceFile
from jccs_api.frontend import LanguageFrontend, Verifier, Vocabulary
from jccs_api.primitives import Layer
from jccs_python.addon import PYPROJECT_FILE
from jccs_python.settings import read_settings, resolve_target_version, running_version
from jccs_python.tokens import FLAG_DOCSTRING, TOKEN_KINDS, TRIVIA_KINDS, PythonToken, build_tokens, fallback_lex, lex, line_starts, row_starts
from jccs_python.tree import ERROR_KIND, NODE_KINDS, ParseIssue, PythonNode, build_tree, resolve_tokens
from jccs_python.verifier import PythonVerifier


__all__ = [
    "PythonFrontend",
    "PythonUnit",
    "analyse_source",
    "frontend_settings",
    "module_index",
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

# Hint key: dotted names of every Python module of the project (relative to the root and to `src/`).
MODULES_HINT: str = "modules"

# Hint key: top-level names of the first-party modules (module index and `known_first_party`).
FIRST_PARTY_HINT: str = "first_party"

# Hint key: top-level names forced into the third-party group (`known_third_party`).
THIRD_PARTY_HINT: str = "third_party"

# Suffixes of importable Python files.
MODULE_SUFFIXES: frozenset[str] = frozenset({".py", ".pyw", ".pyi"})

# Folder of the `src` layout, stripped to get the import names.
SOURCE_FOLDER: str = "src"

# Module file of a package.
PACKAGE_FILE: str = "__init__"

# A Python identifier.
IDENTIFIER_PATTERN: re.Pattern[str] = re.compile(r"[^\W\d]\w*")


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
    """

    source: SourceFile
    tokens: tuple[PythonToken, ...]
    tree: PythonNode
    errors: tuple[ParseIssue, ...] = ()
    target: tuple[int, int] = (sys.version_info.major, sys.version_info.minor)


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
        if parts and parts[-1] == PACKAGE_FILE:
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


class PythonFrontend(LanguageFrontend):
    """
        Frontend of the `python` language: tokens, syntax tree, hints and verifier. No facts and no link (PYTHON-18).
        (LanguageFrontend)

        Attributes
        ----------
        name : str
            `python`.
        version : str
            `1+py<major>.<minor>` of the running interpreter: tokens and trees depend on it (PYTHON-17).
        layers : frozenset[Layer]
            REPOSITORY, TEXT, TOKENS and SYNTAX.
        vocabulary : Vocabulary
            Token kinds, trivia kinds, node kinds, contexts and aliases.
    """

    name = "python"
    version = f"1+py{sys.version_info.major}.{sys.version_info.minor}"
    layers = frozenset({Layer.REPOSITORY, Layer.TEXT, Layer.TOKENS, Layer.SYNTAX})
    vocabulary = Vocabulary(token_kinds=TOKEN_KINDS, trivia_kinds=TRIVIA_KINDS, node_kinds=NODE_KINDS, contexts=CONTEXTS, aliases=ALIASES)

    def hints(self, sources: Sequence[SourceFile], cached: Mapping[str, Any]) -> Mapping[str, Any]:
        """
            Project hints, resolved once per run: the target version (`auto`: the `requires-python` lower bound of the
            project file `pyproject.toml`) and the module index.

            Parameters
            ----------
            sources : Sequence[SourceFile]
                Python files of the project.
            cached : Mapping[str, Any]
                Unused (the index is a function of the paths).

            Returns
            ----------
            Mapping[str, Any]
                `target_version`, `modules`, `first_party`, `third_party`.

            Raises
            ----------
            TargetVersionError
                `target_version` is invalid, or `pyproject.toml` cannot give it (`python:E0001`, with its path and line).
            ModuleNameError
                A module list of `[addon:python]` holds an invalid name (`python:E0002`).
        """
        settings = read_settings(frontend_settings(self))
        modules, tops = module_index(source.path for source in sources)
        return MappingProxyType({
            TARGET_HINT: resolve_target_version(settings.target_version, self.project_files.get(PYPROJECT_FILE), path=PYPROJECT_FILE),
            MODULES_HINT: modules,
            FIRST_PARTY_HINT: tuple(sorted(set(tops) | set(settings.known_first_party))),
            THIRD_PARTY_HINT: tuple(sorted(settings.known_third_party)),
        })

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

    def verifier(self) -> Verifier | None:
        """
            Verifier of the safe fixes.

            Returns
            ----------
            Verifier | None
                A PythonVerifier.
        """
        return PythonVerifier()
