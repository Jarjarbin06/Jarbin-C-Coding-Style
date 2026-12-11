"""
    The frontend interface (plan 19, section 5.2; plan 20, section 4). An addon subclasses `LanguageFrontend` and
    implements `analyse`; the other hooks have neutral defaults (API-S5). A text-only language returns `TextUnit`s.
    `LanguageFrontend.settings` holds the `[addon:<name>]` values of the project and `project_files` the text of the
    project files its `Language` declares; `syntax_errors` gives the regions reported as `jccs/syntax-error`;
    `TokenVerifier` is the generic safe-fix verifier (same significant tokens, LANG-09) a frontend can return from
    `verifier()`.
"""
from sources.languages.frontend import Health, LanguageFrontend, LanguageIndex, TextUnit, TokenVerifier, Verifier, Vocabulary
from sources.languages.kinds import KindSpec as FileKindSpec
from sources.languages.model import ProjectHints


__all__ = [
    "FileKindSpec",
    "Health",
    "LanguageFrontend",
    "LanguageIndex",
    "ProjectHints",
    "TextUnit",
    "TokenVerifier",
    "Verifier",
    "Vocabulary",
]
