from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

from sources.analysis.source import SourceFile
from sources.languages.frontend import LanguageFrontend, LanguageIndex, Unit


@runtime_checkable
class ProjectView(Protocol):
    """
        Read-only view of the project that addon primitives receive (plan 19, section 5.3): files, units, the
        cross-file index of each language and the `[addon:<name>]` settings. The C indexes of `ProjectContext` are
        not part of it.
        (Protocol)
    """

    @property
    def root(self) -> Path:
        """
            Project root.

            Returns
            ----------
            Path
                The root.
        """

    def files(self, language: str | None = None, kinds: Iterable[str] = ()) -> tuple[SourceFile, ...]:
        """
            Files of the project, optionally of one language or of some kinds.

            Parameters
            ----------
            language : str | None
                Only this language (None: every file, `other` included).
            kinds : Iterable[str]
                Only these kind identifiers (empty: every kind).

            Returns
            ----------
            tuple[SourceFile, ...]
                The files, sorted by path.
        """

    def unit(self, path: str) -> Unit | None:
        """
            Analysed unit of a file, built on first use.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            Unit | None
                The unit, or None for `other` files and files without content.
        """

    def index(self, language: str) -> LanguageIndex | None:
        """
            Cross-file index of a language.

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            LanguageIndex | None
                The index, or None for a language that is not checked.
        """

    def settings(self, addon: str) -> Mapping[str, Any]:
        """
            Typed values of the `[addon:<name>]` section of the project configuration.

            Parameters
            ----------
            addon : str
                Addon name.

            Returns
            ----------
            Mapping[str, Any]
                The values (empty when the section is absent).
        """


class ContextView:
    """
        `ProjectView` over a `ProjectContext`: what JCCS hands to addon primitives instead of the context itself (plan
        19, section 5.3). Built once per run; units and indexes come from the context and are kept.

        Attributes
        ----------
        context : Any
            The ProjectContext.
    """

    def __init__(self, context: Any, settings: Mapping[str, Mapping[str, Any]] | None = None) -> None:
        """
            Wrap a project context.

            Parameters
            ----------
            context : Any
                The ProjectContext.
            settings : Mapping[str, Mapping[str, Any]] | None
                Typed `[addon:<name>]` values by addon name (None: those of the context, `ProjectContext.addon_settings`).

            Returns
            ----------
            None
                Nothing.
        """
        self.context: Any = context
        self._settings: Mapping[str, Mapping[str, Any]] = MappingProxyType(dict(settings if settings is not None else getattr(context, "addon_settings", {})))
        self._indexes: dict[str, LanguageIndex | None] = {}

    @property
    def root(self) -> Path:
        """
            Project root.

            Returns
            ----------
            Path
                The root.
        """
        return Path(self.context.root)

    def files(self, language: str | None = None, kinds: Iterable[str] = ()) -> tuple[SourceFile, ...]:
        """
            Files of the project, optionally of one language or of some kinds.

            Parameters
            ----------
            language : str | None
                Only this language (None: every file).
            kinds : Iterable[str]
                Only these kind identifiers (empty: every kind).

            Returns
            ----------
            tuple[SourceFile, ...]
                The files, sorted by path.
        """
        wanted: frozenset[str] = frozenset(kinds)
        return tuple(
            source for source in self.context.files.values()
            if (language is None or source.language == language) and (not wanted or source.kind in wanted)
        )

    def unit(self, path: str) -> Unit | None:
        """
            Analysed unit of a file, by the frontend of its language.

            Parameters
            ----------
            path : str
                Relative POSIX path.

            Returns
            ----------
            Unit | None
                The unit, or None.
        """
        unit: Unit | None = self.context.language_unit(path)
        return unit

    def index(self, language: str) -> LanguageIndex | None:
        """
            Cross-file index of a language: `link` of its frontend over the facts of its files, built on first use.

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            LanguageIndex | None
                The index, or None when the language has no frontend in this run.
        """
        if language not in self._indexes:
            registry: Any = self.context.languages
            configured: Any = getattr(self.context, "frontend", None)
            frontend: LanguageFrontend | None = configured(language) if callable(configured) else registry.frontend(language) if registry is not None else None
            if frontend is None:
                self._indexes[language] = None
            else:
                sources: dict[str, SourceFile] = {source.path: source for source in self.files(language)}
                facts: dict[str, Any] = {}
                for path in sources:
                    unit: Unit | None = self.unit(path)
                    if unit is not None:
                        facts[path] = frontend.facts(unit)
                self._indexes[language] = frontend.link(MappingProxyType(facts), MappingProxyType(sources))
        return self._indexes[language]

    def settings(self, addon: str) -> Mapping[str, Any]:
        """
            Typed values of `[addon:<name>]`.

            Parameters
            ----------
            addon : str
                Addon name.

            Returns
            ----------
            Mapping[str, Any]
                The values (empty when absent).
        """
        return self._settings.get(addon, MappingProxyType({}))
