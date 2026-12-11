"""
    Frontend of the `cpp` language (plan 24, sections 5.6 to 5.8): the hooks of plan 20 on top of the hand-written
    lexer and parser. `hints` collects the type and template names of every C++ file, `analyse` lexes and parses one
    file with them and with `[addon:cpp] standard`, `facts` and `link` build the cross-file index, `dependency_digest`
    ties the results of a file to its included headers and base classes, and `verifier` proves the safe fixes.
"""
import hashlib
from collections.abc import Mapping, Sequence
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jccs_api.analysis import SourceFile
from jccs_api.frontend import LanguageFrontend, LanguageIndex, Verifier, Vocabulary
from jccs_api.primitives import Layer, project_view
from jccs_cpp.facts import CppFacts, build_facts, build_index, transitive_includes
from jccs_cpp.hints import FileNames, collect_names
from jccs_cpp.lexer import TOKEN_KINDS, TRIVIA_KINDS, CppToken, tokenize
from jccs_cpp.nodes import ALIASES, CONTEXTS, NODE_KINDS
from jccs_cpp.settings import standard_of
from jccs_cpp.unit import CppUnit, analyse_source
from jccs_cpp.verifier import CppVerifier


__all__ = ["CppFrontend", "LANGUAGE", "VOCABULARY"]


# Name of the language.
LANGUAGE: str = "cpp"

# What the frontend produces (plan 24, section 5.5).
VOCABULARY: Vocabulary = Vocabulary(token_kinds=TOKEN_KINDS, trivia_kinds=TRIVIA_KINDS, node_kinds=NODE_KINDS, contexts=CONTEXTS,
                                    aliases=ALIASES)


class CppFrontend(LanguageFrontend):
    """
        Frontend of the `cpp` language. It reads `[addon:cpp] standard` from `settings` (set by JCCS through
        `with_settings`); without settings it analyses C++20.
        (LanguageFrontend)

        Attributes
        ----------
        name : str
            `cpp`.
        version : str
            Analysis version (part of every cache key; bumped on every analysis change, CPP-21).
        layers : frozenset[Layer]
            Every layer: REPOSITORY, TEXT, TOKENS, SYNTAX, PROJECT.
        vocabulary : Vocabulary
            Token kinds, node kinds, contexts and common-kind aliases.
    """

    name = LANGUAGE
    version = "1"
    layers = frozenset({Layer.REPOSITORY, Layer.TEXT, Layer.TOKENS, Layer.SYNTAX, Layer.PROJECT})
    vocabulary = VOCABULARY
    _digest_index: tuple[Any, LanguageIndex | None] | None = None
    _token_cache: dict[tuple[str, int], tuple[str, tuple[CppToken, ...]]] | None = None

    @property
    def standard(self) -> int:
        """
            C++ standard of the project (`[addon:cpp] standard`, default 20).

            Returns
            ----------
            int
                11, 14, 17, 20 or 23.
        """
        return standard_of(self.settings)

    def hints(self, sources: Sequence[SourceFile], cached: Mapping[str, Any]) -> Mapping[str, Any]:
        """
            Lexical pre-pass over every C++ file: type and template names of the project (plan 24, section 5.6).

            Parameters
            ----------
            sources : Sequence[SourceFile]
                Files of the language.
            cached : Mapping[str, Any]
                Names already known, by path (`{"types": [...], "templates": [...]}`).

            Returns
            ----------
            Mapping[str, Any]
                `types` and `templates` (frozensets of names), `standard` (int).
        """
        standard: int = self.standard
        types: set[str] = set()
        templates: set[str] = set()
        self._token_cache = {}
        for source in sources:
            known: Any = cached.get(source.path) if isinstance(cached, Mapping) else None
            if isinstance(known, Mapping) and isinstance(known.get("types"), Sequence | frozenset | set):
                types.update(str(name) for name in known["types"])
                templates.update(str(name) for name in known.get("templates", ()))
                continue
            tokens: tuple[CppToken, ...] = tokenize(source.text, standard)
            self._token_cache[(source.path, standard)] = (source.text, tokens)
            names: FileNames = collect_names(tokens)
            types.update(names.types)
            templates.update(names.templates)
        return MappingProxyType({"types": frozenset(types), "templates": frozenset(templates), "standard": standard})

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> CppUnit:
        """
            Lex and parse one file with the hints and the standard. Never raises: broken code gives error nodes.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Result of `hints` (empty: the file's own names only).

            Returns
            ----------
            CppUnit
                The unit.
        """
        standard: int = self.standard
        types: Any = hints.get("types", ()) if isinstance(hints, Mapping) else ()
        templates: Any = hints.get("templates", ()) if isinstance(hints, Mapping) else ()
        cached: tuple[str, tuple[CppToken, ...]] | None = self._token_cache.pop((source.path, standard), None) if self._token_cache else None
        tokens: tuple[CppToken, ...] = cached[1] if cached is not None and cached[0] == source.text else tokenize(source.text, standard)
        if not types and not templates:
            names: FileNames = collect_names(tokens)
            types, templates = names.types, names.templates
        return analyse_source(source, types, templates, standard, tokens)

    def facts(self, unit: Any) -> CppFacts | None:
        """
            Facts of a unit (plan 24, section 5.7).

            Parameters
            ----------
            unit : Any
                A CppUnit.

            Returns
            ----------
            CppFacts | None
                The facts, or None for another unit.
        """
        if not isinstance(unit, CppUnit):
            return None
        return build_facts(unit.tree, unit.tokens)

    def link(self, facts: Mapping[str, Any], sources: Mapping[str, SourceFile]) -> LanguageIndex:
        """
            Cross-file index: classes, out-of-class members, include graph, files by stem, fact digests.

            Parameters
            ----------
            facts : Mapping[str, Any]
                Facts by path.
            sources : Mapping[str, SourceFile]
                Files by path.

            Returns
            ----------
            LanguageIndex
                The index.
        """
        return build_index(facts)

    def dependency_digest(self, path: str, project: Any) -> str:
        """
            Digest of what the findings of a file depend on besides the file: the facts of the project headers it
            includes (transitively), of the files that define its base classes, and of the files that define the
            classes it defines members of.

            Parameters
            ----------
            path : str
                Relative POSIX path.
            project : Any
                The project context.

            Returns
            ----------
            str
                The digest ("" when the file depends on no other file).
        """
        cached: tuple[Any, LanguageIndex | None] | None = self._digest_index
        if cached is None or cached[0] is not project:
            cached = (project, project_view(SimpleNamespace(project=project)).index(LANGUAGE))
            self._digest_index = cached
        index: LanguageIndex | None = cached[1]
        if index is None:
            return ""
        data: Mapping[str, Any] = index.data
        files: Mapping[str, CppFacts] = data.get("facts", {})
        related: set[str] = set(transitive_includes(index, path))
        own: CppFacts | None = files.get(path)
        if own is not None:
            names: set[str] = {base["name"].split("<")[0].split("::")[-1] for item in own.classes for base in item["bases"]}
            names.update(item["member_of"].split("<")[0].split("::")[-1] for item in own.functions if item["member_of"])
            for name in names:
                for qualified in data.get("classes_by_name", {}).get(name, ()):
                    related.update(data.get("classes", {}).get(qualified, ()))
        related.discard(path)
        if not related:
            return ""
        digests: Mapping[str, str] = data.get("digests", {})
        text: str = "\n".join(f"{item}:{digests.get(item, '')}" for item in sorted(related))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def verifier(self) -> Verifier | None:
        """
            Verifier of the safe fixes (plan 24, section 5.8).

            Returns
            ----------
            Verifier | None
                A CppVerifier.
        """
        return CppVerifier()
