"""
    Project hints of the Python fixers (plan 28, PY5). A fixer analyses its file and decides what it may write with the
    same hints as the check that reported it: the target version (`[addon:python] target_version`, `auto` resolved from
    `requires-python`), the first-party and the third-party top-level names. They come from the read-only project view
    of the fix context (`FixContext.project.hints()`, plan 28 C5); a context built without a project (unit tests) gets
    the running interpreter, no first-party names and the `known_*` values of `FixContext.project.settings()` if any.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from jccs_api.fixers import FixContext
from jccs_python.constants import FIRST_PARTY_HINT, TARGET_HINT, THIRD_PARTY_HINT
from jccs_python.frontend import PythonFrontend
from jccs_python.settings import read_settings, running_version


__all__ = ["FixHints", "fix_hints", "fix_unit"]


@dataclass(frozen=True, slots=True)
class FixHints:
    """
        What the Python fixers read from the project of a fix.
        (dataclass)

        Attributes
        ----------
        target_version : tuple[int, int]
            Oldest Python version the project runs on (the running interpreter without a project).
        first_party : frozenset[str]
            Top-level names of the project's own modules.
        third_party : frozenset[str]
            Top-level names declared third party (`known_third_party`).
    """

    target_version: tuple[int, int]
    first_party: frozenset[str]
    third_party: frozenset[str]


def _names(value: Any) -> frozenset[str]:
    """
        Names of a hint or setting holding a sequence of names.

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        frozenset[str]
            The names (empty for anything else).
    """
    if isinstance(value, (tuple, list, frozenset, set)):
        return frozenset(str(item) for item in value)
    return frozenset()


def fix_hints(context: FixContext) -> FixHints:
    """
        Hints of the project of a fix (plan 28, PY5): the hints of the Python pre-pass of the run when the view has a
        project, else the running interpreter and the `known_*` settings.

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        FixHints
            The hints.
    """
    project: Any = getattr(context, "project", None)
    hints: Mapping[str, Any] = {}
    settings: Mapping[str, Any] = {}
    if project is not None and getattr(project, "available", False):
        try:
            hints = project.hints() or {}
            settings = project.settings() or {}
        except Exception:  # noqa: BLE001 - a broken view gives the defaults, the fix is then refused or proven as usual
            hints, settings = {}, {}
    target: Any = hints.get(TARGET_HINT)
    version: tuple[int, int] = running_version()
    if isinstance(target, (tuple, list)) and len(target) == 2 and all(isinstance(item, int) for item in target):
        version = (int(target[0]), int(target[1]))
    try:
        values: Any = read_settings(settings)
        known_first, known_third = frozenset(values.known_first_party), frozenset(values.known_third_party)
    except Exception:  # noqa: BLE001 - invalid settings are reported by the configuration, not by a fixer
        known_first, known_third = frozenset(), frozenset()
    first: frozenset[str] = _names(hints.get(FIRST_PARTY_HINT)) if FIRST_PARTY_HINT in hints else known_first
    third: frozenset[str] = _names(hints.get(THIRD_PARTY_HINT)) if THIRD_PARTY_HINT in hints else known_third
    return FixHints(version, first, third)


def fix_unit(context: FixContext) -> Any:
    """
        Unit of the file of a fix, analysed as the check analysed it: by the configured frontend with the project hints
        (`FixContext.project.analyse`), else by a new frontend with no hints (running interpreter as target).

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        Any
            The PythonUnit.
    """
    project: Any = getattr(context, "project", None)
    unit: Any = None
    if project is not None and getattr(project, "available", False):
        try:
            unit = project.analyse(context.source)
        except Exception:  # noqa: BLE001 - fall back on the frontend of the addon
            unit = None
    if unit is None or not hasattr(unit, "tokens"):
        unit = PythonFrontend().analyse(context.source, {})
    return unit
