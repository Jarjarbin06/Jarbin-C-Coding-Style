from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

from sources.analysis.source import SourceFile
from sources.constants import CONTEXT_UNIT_KEEP_BYTES, UNIT_BYTES_PER_SOURCE_BYTE
from sources.languages.frontend import LanguageFrontend, LanguageIndex, Unit


# Key of the cross-file indexes in the memo of a `ProjectContext`: every `ContextView` of a project shares them, so an
# index is linked once per run even when each check builds its own view (`project_view`, plan 26, SPEED-06).
INDEXES_MEMO_KEY: str = "view:indexes"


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
        19, section 5.3). Units come from the context; the indexes are kept in the memo of the context (`_memo`), so
        every view of one context shares them (plan 26, SPEED-06).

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
        memo: Any = getattr(context, "_memo", None)
        self._indexes: dict[str, LanguageIndex | None] = memo.setdefault(INDEXES_MEMO_KEY, {}) if isinstance(memo, dict) else {}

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
            self.link_index(language, None)
        return self._indexes[language]

    def frontend(self, language: str) -> LanguageFrontend | None:
        """
            Frontend of a language, configured for the project when the context configures it.

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            LanguageFrontend | None
                The frontend, or None when the language has no frontend in this run.
        """
        registry: Any = self.context.languages
        configured: Any = getattr(self.context, "frontend", None)
        frontend: LanguageFrontend | None = configured(language) if callable(configured) else registry.frontend(language) if registry is not None else None
        return frontend

    def link_index(self, language: str, known: Mapping[str, Any] | None) -> LanguageIndex | None:
        """
            Link the cross-file index of a language and keep it in the memo of the context. The facts of a file come
            from `known` when given (the process pool computes them in its workers before it forks the checks, plan
            26 step 6: a path missing from it has no unit), else from the unit of the file.

            Parameters
            ----------
            language : str
                The language.
            known : Mapping[str, Any] | None
                Facts by path of the files whose unit exists (None: build the units here).

            Returns
            ----------
            LanguageIndex | None
                The index, or None when the language has no frontend in this run.
        """
        frontend: LanguageFrontend | None = self.frontend(language)
        if frontend is None:
            self._indexes[language] = None
            return None
        sources: dict[str, SourceFile] = {source.path: source for source in self.files(language)}
        facts: dict[str, Any] = {}
        built: dict[str, Any] = getattr(self.context, "_memo", {}).get("language_units", {})
        kept: int = 0
        for path in sources:
            if known is not None:
                if path in known:
                    facts[path] = known[path]
                continue
            existed: bool = path in built
            unit: Unit | None = self.unit(path)
            if unit is not None:
                facts[path] = frontend.facts(unit)
            kept += len(sources[path].raw) * UNIT_BYTES_PER_SOURCE_BYTE
            if not existed and kept > CONTEXT_UNIT_KEEP_BYTES and hasattr(self.context, "release"):
                # Past the budget the unit built for the facts is not kept (plan 38, MEM-06): a check builds it again.
                self.context.release(path)
        index: LanguageIndex = frontend.link(MappingProxyType(facts), MappingProxyType(sources))
        self._indexes[language] = index
        return index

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
