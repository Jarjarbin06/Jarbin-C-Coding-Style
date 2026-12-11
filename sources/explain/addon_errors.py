import inspect
from types import ModuleType
from typing import Any

from sources.enums import ExplanationKind
from sources.errors.base import JccsError
from sources.explain.model import Explanation


def _error_classes(module: ModuleType) -> list[type[JccsError]]:
    """
        Error classes defined by an addon errors module (and its submodules' names it exports).

        Parameters
        ----------
        module : ModuleType
            The module the manifest `errors` reference names.

        Returns
        ----------
        list[type[JccsError]]
            The subclasses of JccsError it holds, with a `code`.
    """
    return [value for _, value in inspect.getmembers(module, inspect.isclass) if issubclass(value, JccsError) and getattr(value, "code", None)]


def _addon_of(identifier: str, services: Any, addons: Any) -> Any:
    """
        The loaded addon whose package prefixes an identifier: from the project's addons, else the installed addon of
        that name (plan 18 section 5.2: `explain <package>:<code>` loads that installed addon).

        Parameters
        ----------
        identifier : str
            `<addon>:<code>`.
        services : Services
            Environment and injected candidates.
        addons : AddonSet | None
            Addons of the project.

        Returns
        ----------
        LoadedAddon | None
            The addon, or None when no installed addon has that name or it cannot be loaded.
    """
    from sources.addons.addon_set import LoadedAddon
    from sources.addons.loader import import_candidate

    package: str = identifier.partition(":")[0]
    if addons is not None and package in addons:
        return addons.get(package)
    if services is None:
        return None
    for candidate in services.candidates():
        if candidate.name == package and candidate.problem is None:
            try:
                return LoadedAddon(candidate, import_candidate(candidate))
            except JccsError:
                return None
    return None


def explain_addon_error(identifier: str, services: Any, addons: Any = None) -> Explanation | None:
    """
        Explanation of an error code defined by an addon (`sample:E0001`, plan 18 sections 9.1 and 11.3): the class
        docstring (first paragraph as title, the rest as rationale), its `advice`, and the addon issues page.

        Parameters
        ----------
        identifier : str
            The identifier given to `jccs explain`.
        services : Services | None
            Environment and injected candidates.
        addons : AddonSet | None
            Addons of the project.

        Returns
        ----------
        Explanation | None
            The explanation, or None when the identifier is not an error code of an addon.
    """
    from sources.addons.addon_set import resolve_reference

    if ":" not in identifier:
        return None
    addon: Any = _addon_of(identifier, services, addons)
    if addon is None or addon.manifest.errors is None:
        return None
    try:
        module: Any = resolve_reference(addon, "errors", addon.manifest.errors)
    except JccsError:
        return None
    for error in _error_classes(module):
        if str(error.code).lower() != identifier.lower():
            continue
        # Docstring paragraphs without the `(Base -> Class)` line of the code conventions.
        paragraphs: list[str] = [" ".join(line.strip() for line in block.splitlines() if line.strip() and not line.strip().startswith("("))
                                 for block in inspect.cleandoc(error.__doc__ or "").split("\n\n")]
        lines: list[str] = [item for item in paragraphs if item and not item.startswith("(")]
        title: str = lines[0].rstrip(".") if lines else error.__name__
        rationale: str = " ".join(line for line in lines[1:] if not line.startswith("Attributes")) or (lines[0] if lines else "")
        return Explanation(
            kind=ExplanationKind.INTERNAL, code=str(error.code), rule_id=None, title=title, severity=None, default_severity=None,
            detection=None, status=None, builtin=False, source=f"addon {addon.name} {addon.version}", enabled=None,
            rationale=rationale, rationale_origin="rationale", summary="", advice=str(getattr(error, "advice", "") or ""),
            doc=addon.manifest.issues or addon.manifest.homepage, arguments=(), checks=(), examples=(), selected_check=None, turn_off=None,
        )
    return None
