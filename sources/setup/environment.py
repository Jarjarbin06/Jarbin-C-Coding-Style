import sys
from importlib import metadata

from sources.constants import MINIMUM_PYTHON, RUNTIME_DEPENDENCIES


def python_status() -> tuple[bool, str]:
    """
        Whether the running Python is recent enough (`info --check-env`, `doctor` install.python).

        Returns
        ----------
        tuple[bool, str]
            Success and a message such as "3.12.7 (>= 3.12 required)".
    """
    current: str = ".".join(str(part) for part in sys.version_info[:3])
    minimum: str = ".".join(str(part) for part in MINIMUM_PYTHON)
    return sys.version_info[:2] >= MINIMUM_PYTHON, f"{current} (>= {minimum} required)"


def dependency_status(dependencies: dict[str, str] = RUNTIME_DEPENDENCIES) -> list[tuple[str, bool, str]]:
    """
        Installed version of each pinned runtime dependency (`info --check-env`, `doctor` install.dependencies).

        Parameters
        ----------
        dependencies : dict[str, str]
            Distribution name -> required version.

        Returns
        ----------
        list[tuple[str, bool, str]]
            Name, success and message of each dependency, in order.
    """
    results: list[tuple[str, bool, str]] = []
    for name, required in dependencies.items():
        try:
            installed: str = metadata.version(name)
        except metadata.PackageNotFoundError:
            results.append((name, False, f"not installed ({required} required)"))
            continue
        ok: bool = installed == required
        results.append((name, ok, installed if ok else f"{installed} installed, {required} required"))
    return results


def builtin_rules_status() -> tuple[bool, str, int]:
    """
        Whether the built-in rulesets and their rules load (`info --check-env`, `doctor` install.rules).

        Returns
        ----------
        tuple[bool, str, int]
            Success, a message, and the number of rules (0 on failure).
    """
    try:
        from sources.rules.catalog import RuleCatalog

        catalog: RuleCatalog = RuleCatalog.load()
        count: int = len(catalog.rules)
        sets: int = len(catalog.rulesets.rulesets)
    except Exception as error:  # noqa: BLE001 - any failure to load the built-in rules is the finding
        return False, str(error).splitlines()[0] if str(error) else type(error).__name__, 0
    return True, f"{count} built-in rules of {sets} ruleset{'s' if sets != 1 else ''} load", count
