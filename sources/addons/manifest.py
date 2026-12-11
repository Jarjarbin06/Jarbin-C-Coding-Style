from typing import Any

from sources.addons.discovery import AddonCandidate
from sources.errors.addons import AddonApiError, AddonLoadError


def _supported_api() -> tuple[int, int]:
    """
        API version and revision of the running `jccs_api`.

        Returns
        ----------
        tuple[int, int]
            (major, revision).
    """
    from jccs_api import API_REVISION, API_VERSION

    return API_VERSION, API_REVISION


def supported_api() -> tuple[int, int]:
    """
        API version and revision this JCCS provides to addons, for the modules outside `sources/addons/` that must
        not import `jccs_api` (API-03), such as the API check of `jccs update` (plan 18, section 8).

        Returns
        ----------
        tuple[int, int]
            (major, revision).
    """
    return _supported_api()


def check_api(manifest: Any, candidate: AddonCandidate, supported: tuple[int, int] | None = None) -> None:
    """
        Refuse a manifest written for another `jccs_api` major version, or a newer revision (plan 18, section 8).

        Parameters
        ----------
        manifest : Any
            The `Addon`.
        candidate : AddonCandidate
            Where it comes from.
        supported : tuple[int, int] | None
            (major, revision) of the running API; None reads `jccs_api`.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AddonApiError
            The API is not supported.
    """
    major, revision = supported or _supported_api()
    wanted_major, wanted_revision = manifest.api_version
    if wanted_major != major:
        side: str = "JCCS" if wanted_major > major else f"{candidate.distribution}"
        raise AddonApiError(
            f"{candidate.label} targets API {wanted_major}; this JCCS provides API {major}.",
            f"Update {side}.",
        )
    if wanted_revision > revision:
        raise AddonApiError(
            f"{candidate.label} needs API {major} revision {wanted_revision}; this JCCS provides revision {revision}.",
            "Update JCCS.",
        )


def validate_manifest(value: Any, candidate: AddonCandidate, supported: tuple[int, int] | None = None) -> Any:
    """
        Static checks of a manifest at load time (plan 18, section 4.3, steps 1 to 3 and 5 to 7); `requires` are
        checked by the loader, lazy references when first used.

        Parameters
        ----------
        value : Any
            The object the entry point names.
        candidate : AddonCandidate
            Where it comes from.
        supported : tuple[int, int] | None
            (major, revision) of the running API; None reads `jccs_api`.

        Returns
        ----------
        Any
            The `Addon`.

        Raises
        ----------
        AddonLoadError
            The object is not a valid manifest for this candidate.
        AddonApiError
            It targets an unsupported API.
    """
    from jccs_api.addon import RESERVED_NAMES, Addon

    if not isinstance(value, Addon):
        raise AddonLoadError(
            f"{candidate.label}: the entry point '{candidate.name} = {candidate.value}' names a {type(value).__name__}, not a jccs_api.Addon.",
            "Point the entry point to the Addon object of the manifest module.",
        )
    if value.name != candidate.name:
        raise AddonLoadError(
            f"{candidate.label}: the manifest is named '{value.name}' but its entry point is '{candidate.name}'.",
            "The entry point name, the manifest name and the distribution suffix (jccs-<name>) must be the same.",
        )
    if value.name in RESERVED_NAMES:
        raise AddonLoadError(f"{candidate.label}: the name '{value.name}' is reserved by JCCS.")
    check_api(value, candidate, supported)
    for label in ("rulesets", "presets"):
        relative: str | None = getattr(value, label)
        directory: Any = value.data_directory(relative)
        if relative is not None and (directory is None or not directory.is_dir()):
            raise AddonLoadError(f"{candidate.label}: the {label} directory '{relative}' is not in the package.",
                                 "Ship it as package data next to the manifest module.")
    rulesets: Any = value.data_directory(value.rulesets)
    if rulesets is not None and rulesets.is_dir():
        from sources.constants import RULESET_FILE_NAME

        for folder in sorted(path for path in rulesets.iterdir() if path.is_dir() and not path.name.startswith(("_", "."))):
            if not (folder / RULESET_FILE_NAME).is_file():
                raise AddonLoadError(f"{candidate.label}: the ruleset folder '{folder.name}' has no {RULESET_FILE_NAME}.")
    return value
