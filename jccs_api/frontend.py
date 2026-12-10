"""
    The frontend interface (plan 19, section 5.2; plan 20, section 4). An addon subclasses `LanguageFrontend` and
    implements `analyse`; the other hooks have neutral defaults (API-S5). A text-only language returns `TextUnit`s.
"""
from sources.languages.frontend import Health, LanguageFrontend, LanguageIndex, TextUnit, Verifier, Vocabulary
from sources.languages.kinds import KindSpec as FileKindSpec
from sources.languages.model import ProjectHints


__all__ = [
    "FileKindSpec",
    "Health",
    "LanguageFrontend",
    "LanguageIndex",
    "ProjectHints",
    "TextUnit",
    "Verifier",
    "Vocabulary",
]
