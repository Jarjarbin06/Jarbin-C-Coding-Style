"""
    `jccs_api`: the public API of JCCS for addons (plan 19). An addon imports this package only, never `sources`.

    Every name in `__all__` of a `jccs_api` module is public; nothing else is (API-S1). Within API version 1 (the whole
    JCCS 3.x series) no public name is removed or narrowed; additions increment `API_REVISION`.
"""
from jccs_api.addon import Addon, ConfigKey, Language, LazyRef, NativeExample, NativePosition, NativeScope, NativeSuppression, NextLine, ref
from sources.enums import ExitCode
from sources.errors.addons import AddonApiError, AddonError
from sources.errors.base import JccsError


__all__ = [
    "API_REVISION",
    "API_VERSION",
    "Addon",
    "AddonError",
    "ConfigKey",
    "ExitCode",
    "JccsError",
    "Language",
    "LazyRef",
    "NativeExample",
    "NativePosition",
    "NativeScope",
    "NativeSuppression",
    "NextLine",
    "ref",
    "require",
]


# Major version of the public API: 1 for the whole JCCS 3.x series (plan 19, section 7; ADD-08).
API_VERSION: int = 1

# Additions made to API_VERSION since its first release; incremented with every new public name (API-S3). 2: native
# suppression forms and their examples (plan 25, JCCS 3.5.0). 3: rule files of schema 6, the `editorconfig` keys of
# `[argument:*]` (plan 36 POLISH-04, JCCS 3.9.0): an addon whose rule files use them requires (1, 3). 4: lazy source
# files, `SourceFile.lazy` and `build_source_file(lazy=)` (plan 38 MEM-03, JCCS 3.9.2).
API_REVISION: int = 4


def require(revision: int | tuple[int, int]) -> None:
    """
        Fail early when the running JCCS lacks API additions an addon needs (plan 19, section 7).

        Parameters
        ----------
        revision : int | tuple[int, int]
            Minimum `API_REVISION` of the current major version, or (major, minimum revision).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AddonApiError
            The running API is another major version, or an older revision.
    """
    major, minimum = revision if isinstance(revision, tuple) else (API_VERSION, revision)
    if isinstance(major, bool) or isinstance(minimum, bool) or not isinstance(major, int) or not isinstance(minimum, int) or minimum < 0:
        raise TypeError(f"require() takes a revision or (major, revision), not {revision!r}.")
    if major != API_VERSION:
        side: str = "JCCS" if major > API_VERSION else "the addon"
        raise AddonApiError(f"The addon needs jccs_api {major}.x; this JCCS provides jccs_api {API_VERSION}.{API_REVISION}.", f"Update {side}.")
    if minimum > API_REVISION:
        raise AddonApiError(f"The addon needs jccs_api {major}.{minimum} or newer; this JCCS provides jccs_api {API_VERSION}.{API_REVISION}.", "Update JCCS.")
