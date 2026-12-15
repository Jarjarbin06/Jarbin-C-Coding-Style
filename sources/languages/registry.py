from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from sources.constants import VANILLA_COMMENT_MARKERS
from sources.languages.c.frontend import CFrontend
from sources.languages.frontend import LanguageFrontend
from sources.languages.kinds import VANILLA_KIND_REGISTRY, KindRegistry
from sources.languages.make.frontend import MakeFrontend


@dataclass(frozen=True, slots=True)
class LanguageOrigin:
    """
        The addon that provides a language (plan 18, section 9.3): named by `jccs/analysis-error`, and whose
        `[addon:<name>]` values and declared project files configure the frontend (`LanguageFrontend.with_settings`,
        `with_project_files`).
        (dataclass)

        Attributes
        ----------
        addon : str
            Addon name.
        version : str
            Installed version of the addon.
        issues : str
            Where to report its bugs ("" when unknown).
        project_files : tuple[str, ...]
            Project files the language reads (`Language.project_files`), relative to the project root.
        comment_syntax : tuple[str, ...]
            Line comment markers of the language (`Language.comment_syntax`), for inline suppression (plan 25).
        native_suppressions : tuple[Any, ...]
            Native suppression forms of the language (`Language.native_suppressions`, plan 25 section 6).
    """

    addon: str
    version: str
    issues: str = ""
    project_files: tuple[str, ...] = ()
    comment_syntax: tuple[str, ...] = ()
    native_suppressions: tuple[Any, ...] = ()


class LanguageRegistry:
    """
        The languages of a run: their frontends and file kinds (plan 20, section 3). Vanilla registers C and Make;
        addons add theirs (plan 18).

        Attributes
        ----------
        frontends : Mapping[str, LanguageFrontend]
            Frontend of each language, by name.
        kinds : KindRegistry
            File kinds of every language.
        origins : Mapping[str, LanguageOrigin]
            Addon of each addon language, by language name (the vanilla languages have none).
    """

    def __init__(self, frontends: Iterable[LanguageFrontend], kinds: KindRegistry, origins: Mapping[str, LanguageOrigin] | None = None) -> None:
        """
            Index the frontends.

            Parameters
            ----------
            frontends : Iterable[LanguageFrontend]
                One frontend per language.
            kinds : KindRegistry
                File kinds of those languages.
            origins : Mapping[str, LanguageOrigin] | None
                Addon of each addon language (None: no addon language).

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                Two frontends share a language, or a language has no frontend.
        """
        indexed: dict[str, LanguageFrontend] = {}
        for frontend in frontends:
            if frontend.name in indexed:
                raise ValueError(f"Language '{frontend.name}' is registered twice.")
            indexed[frontend.name] = frontend
        missing: list[str] = [language for language in kinds.languages if language not in indexed]
        if missing:
            raise ValueError("No frontend for language(s): " + ", ".join(missing) + ".")
        self.frontends: Mapping[str, LanguageFrontend] = MappingProxyType(indexed)
        self.kinds: KindRegistry = kinds
        self.origins: Mapping[str, LanguageOrigin] = MappingProxyType(dict(origins or {}))

    @property
    def languages(self) -> tuple[str, ...]:
        """
            Languages, in registration order.

            Returns
            ----------
            tuple[str, ...]
                The names.
        """
        return tuple(self.frontends)

    def frontend(self, language: str) -> LanguageFrontend | None:
        """
            Frontend of a language.

            Parameters
            ----------
            language : str
                The language ("" for `other` files).

            Returns
            ----------
            LanguageFrontend | None
                The frontend, or None.
        """
        return self.frontends.get(language)

    def origin(self, language: str) -> LanguageOrigin | None:
        """
            Addon that provides a language.

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            LanguageOrigin | None
                Its addon, or None for a vanilla or unknown language.
        """
        return self.origins.get(language)

    def comment_markers(self, language: str) -> tuple[str, ...]:
        """
            Line comment markers of a language (plan 25, section 5.2): the vanilla ones, or what its addon declares.

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            tuple[str, ...]
                The markers (empty when unknown).
        """
        origin: LanguageOrigin | None = self.origins.get(language)
        if origin is not None:
            return origin.comment_syntax
        return VANILLA_COMMENT_MARKERS.get(language, ())

    def native_forms(self, language: str) -> tuple[Any, ...]:
        """
            Native suppression forms of a language (plan 25, section 6): what its addon declares (none for C and Make).

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            tuple[NativeSuppression, ...]
                The forms.
        """
        origin: LanguageOrigin | None = self.origins.get(language)
        return origin.native_suppressions if origin is not None else ()

    def project_files(self, languages: Iterable[str] | None = None) -> tuple[str, ...]:
        """
            Project files some languages read (`Language.project_files` of their addons), without duplicates.

            Parameters
            ----------
            languages : Iterable[str] | None
                The languages (None: every language).

            Returns
            ----------
            tuple[str, ...]
                Relative POSIX paths, sorted.
        """
        wanted: frozenset[str] | None = frozenset(languages) if languages is not None else None
        return tuple(sorted({path for language, origin in self.origins.items() if wanted is None or language in wanted for path in origin.project_files}))


def vanilla_languages() -> LanguageRegistry:
    """
        Registry of the vanilla languages, C and Make.

        Returns
        ----------
        LanguageRegistry
            A new registry.
    """
    return LanguageRegistry((CFrontend(), MakeFrontend()), VANILLA_KIND_REGISTRY)


# Languages of every run until addons are loaded (plan 18).
VANILLA_LANGUAGES: LanguageRegistry = vanilla_languages()
