from collections.abc import Iterable, Mapping
from types import MappingProxyType

from sources.languages.c.frontend import CFrontend
from sources.languages.frontend import LanguageFrontend
from sources.languages.kinds import VANILLA_KIND_REGISTRY, KindRegistry
from sources.languages.make.frontend import MakeFrontend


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
    """

    def __init__(self, frontends: Iterable[LanguageFrontend], kinds: KindRegistry) -> None:
        """
            Index the frontends.

            Parameters
            ----------
            frontends : Iterable[LanguageFrontend]
                One frontend per language.
            kinds : KindRegistry
                File kinds of those languages.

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
