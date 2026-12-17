"""
    Frontend of the `typescript` language (plan 27, section 5.7): the hooks of plan 20 on top of the lazy lexer and the
    error-tolerant parser.

    - `hints` reads the project configuration once (the tsconfig of `[addon:typescript] tsconfig` with its `extends`
      chain, and `package.json`) from the project files JCCS hands over; it never lexes a TypeScript file (it runs
      serially in the parent before the process pool, plan 27 section 5.10). An unreadable tsconfig stops the run with
      `typescript:E0003`.
    - `analyse` lexes and parses one file with its kind (`tsx` turns JSX on, `declaration` makes every declaration
      ambient).
    - `facts` and `link` give the per-file facts and the `ModuleIndex` (section 5.8); JCCS links the index once, before
      the checks fork.
    - `dependency_digest` ties the results of a file to what its rules read from other files only.
    - `verifier` gives the `TypeScriptVerifier` (section 5.9).
"""
import hashlib
import json
from collections.abc import Mapping, Sequence
from types import MappingProxyType, SimpleNamespace
from typing import Any, Self

from jccs_api.analysis import SourceFile
from jccs_api.frontend import LanguageFrontend, LanguageIndex, Verifier
from jccs_api.primitives import Layer, project_view
from jccs_typescript.constants import LANGUAGE, NODES_KEY
from jccs_typescript.facts import ModuleIndex, TsFacts, build_facts, build_index
from jccs_typescript.nodes import VOCABULARY
from jccs_typescript.project import ProjectConfig, read_project_config
from jccs_typescript.settings import entry_points_of, tsconfig_of
from jccs_typescript.unit import TypeScriptUnit, analyse_source, unit_memo
from jccs_typescript.verifier import TypeScriptVerifier


__all__ = ["TypeScriptFrontend"]


# Memo key of the facts of a unit.
FACTS_KEY: str = "typescript:facts"


class TypeScriptFrontend(LanguageFrontend):
    """
        Frontend of the `typescript` language.
        (LanguageFrontend)

        Attributes
        ----------
        name : str
            `typescript`.
        version : str
            Analysis version (part of every cache key; bumped on every analysis change).
        layers : frozenset[Layer]
            REPOSITORY, TEXT, TOKENS, SYNTAX and PROJECT.
        vocabulary : Vocabulary
            Token kinds, node kinds, contexts and common-kind aliases (plan 27, section 5.5).
    """

    name = LANGUAGE
    version = "5"
    layers = frozenset({Layer.REPOSITORY, Layer.TEXT, Layer.TOKENS, Layer.SYNTAX, Layer.PROJECT})
    vocabulary = VOCABULARY
    _config: tuple[Any, ProjectConfig] | None = None

    def project_config(self) -> ProjectConfig:
        """
            Project configuration of the project this frontend analyses (its settings and project files), read once
            per configured frontend.

            Returns
            ----------
            ProjectConfig
                The configuration.

            Raises
            ----------
            TsconfigError
                The tsconfig file, or a parent of its chain, is present but unreadable (`typescript:E0003`).
        """
        files: Mapping[str, str] = self.project_files
        key: Any = (tsconfig_of(self.settings), entry_points_of(self.settings), tuple(sorted(files.items())))
        cached: tuple[Any, ProjectConfig] | None = self._config
        if cached is None or cached[0] != key:
            cached = (key, read_project_config(files, self.settings))
            self._config = cached
        return cached[1]

    def with_project_files(self, files: Mapping[str, str]) -> Self:
        """
            The frontend given the project files of one project (JCCS calls it once per run, after `with_settings`):
            the project configuration is read at once, so that an unreadable tsconfig stops the run before any file is
            analysed.

            Parameters
            ----------
            files : Mapping[str, str]
                Text by relative POSIX path.

            Returns
            ----------
            Self
                The configured frontend.

            Raises
            ----------
            TsconfigError
                The tsconfig file, or a parent of its chain, is present but unreadable (`typescript:E0003`).
        """
        configured: Self = super().with_project_files(files)
        configured.project_config()
        return configured

    def hints(self, sources: Sequence[SourceFile], cached: Mapping[str, Any]) -> Mapping[str, Any]:
        """
            Project pre-pass: the project configuration, read from the project files only (no TypeScript file is
            lexed). The hints hold nothing that changes when a file is added.

            Parameters
            ----------
            sources : Sequence[SourceFile]
                TypeScript files of the project (not read).
            cached : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Mapping[str, Any]
                `tsconfig` (the file read, "" for none), `jsx`, `module_detection`.

            Raises
            ----------
            TsconfigError
                The tsconfig file is present but unreadable (`typescript:E0003`).
        """
        config: ProjectConfig = self.project_config()
        return MappingProxyType({"tsconfig": config.tsconfig, "jsx": config.jsx, "module_detection": config.module_detection})

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> TypeScriptUnit:
        """
            Lex and parse one file with its kind. Never raises: broken code gives error nodes.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Result of `hints` (not read: the kind of the file decides JSX).

            Returns
            ----------
            TypeScriptUnit
                The unit.
        """
        return analyse_source(source)

    def facts(self, unit: Any) -> TsFacts | None:
        """
            Facts of a unit (plan 27, section 5.8), memoised in the unit.

            Parameters
            ----------
            unit : Any
                A TypeScriptUnit.

            Returns
            ----------
            TsFacts | None
                The facts, or None for another unit.
        """
        if not isinstance(unit, TypeScriptUnit):
            return None
        return unit_memo(unit, FACTS_KEY, lambda: build_facts(unit.tree, unit.tokens, unit.memo.get(NODES_KEY)))

    def link(self, facts: Mapping[str, Any], sources: Mapping[str, SourceFile]) -> LanguageIndex:
        """
            Module index of the project (plan 27, section 5.8).

            Parameters
            ----------
            facts : Mapping[str, Any]
                Facts by path.
            sources : Mapping[str, SourceFile]
                Files by path (not read: the facts hold what the index needs).

            Returns
            ----------
            LanguageIndex
                The ModuleIndex.

            Raises
            ----------
            TsconfigError
                The tsconfig file is present but unreadable (`typescript:E0003`).
        """
        return build_index(facts, self.project_config())

    def dependency_digest(self, path: str, project: Any) -> str:
        """
            Digest of what the rules of a file read from other files (plan 27, section 5.7): the names other files
            import from it, the resolution and exports of the modules it imports from, and the project classes its
            classes extend or implement. Deterministic; "" when the file depends on no other file.

            Parameters
            ----------
            path : str
                Relative POSIX path.
            project : Any
                The project context.

            Returns
            ----------
            str
                SHA-256 of the dependencies, or "".
        """
        index: Any = project_view(SimpleNamespace(project=project)).index(LANGUAGE)
        if not isinstance(index, ModuleIndex):
            return ""
        payload: dict[str, Any] = index.dependency_payload(path)
        if not payload:
            return ""
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()

    def verifier(self) -> Verifier | None:
        """
            Verifier of the safe fixes (plan 27, section 5.9).

            Returns
            ----------
            Verifier | None
                A TypeScriptVerifier.
        """
        return TypeScriptVerifier()
