import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.constants import (
    INSTALL_ROOT,
    PROGRAM_AUTHOR,
    PROGRAM_CONTACT,
    PROGRAM_LICENSE,
    PROGRAM_LICENSE_URL,
    PROGRAM_NAME,
    PROGRAM_URL,
    PROGRAM_VERSION,
    RUNTIME_DEPENDENCIES,
    STATUS_FAIL,
)
from sources.errors.base import JccsError
from sources.services import Services
from sources.setup.environment import builtin_rules_status, dependency_status, python_status
from sources.utils.build_info import collect_build_info


# Version of the `info --json` / `--plain` output contract (plan 02, section 6).
INFO_SCHEMA_VERSION: int = 2

# Versions of the `check --format json` report contract this program writes (plan 08, section 8); 3.0.0 writes 2 only
# (plan 22, section 7.1).
REPORT_SCHEMA_VERSIONS: tuple[int, ...] = (2,)

# License file of the installation.
LICENSE_FILE: Path = INSTALL_ROOT / "LICENSE"

# Query flags of `info`, in display order (mutually exclusive).
QUERY_FLAGS: tuple[str, ...] = ("version", "author", "contact", "build", "rules_count", "schema", "config_path", "check_env", "license", "addons")

# Keys of the full `info --json` object, in order.
SUMMARY_KEYS: tuple[str, ...] = ("version", "author", "contact", "build", "rules_count", "config_path", "license")

# Status of an environment check.
STATUS_OK: str = "ok"
STATUS_WARN: str = "warn"

# Statuses of the addon lines of `info --check-env` (plan 18, section 11.5): an invalid or missing addon fails the
# check like STATUS_FAIL; a disabled one does not.
STATUS_INVALID: str = "invalid"
STATUS_MISSING: str = "missing"
STATUS_DISABLED: str = "disabled"

# Statuses of `info --check-env` that make the environment broken (exit 4).
FAILING_STATUSES: frozenset[str] = frozenset({STATUS_FAIL, STATUS_INVALID, STATUS_MISSING})


@dataclass(frozen=True, slots=True)
class EnvironmentCheck:
    """
        One line of `info --check-env`.
        (dataclass)

        Attributes
        ----------
        name : str
            What is checked.
        status : str
            "ok", "warn" (does not change the exit code) or "fail" (exit 4); for an addon line, "ok", "invalid" or
            "missing" (exit 4), or "disabled".
        detail : str
            What was found.
    """

    name: str
    status: str
    detail: str


def rules_count(services: Services) -> dict[str, Any]:
    """
        Counts of the rule catalog of the project (the rules of every ruleset plus its custom rules).

        Parameters
        ----------
        services : Services
            Process seams (working directory).

        Returns
        ----------
        dict[str, Any]
            categories, rules, builtin, custom, checks, fixable_checks; by_ruleset: the number of rules of each
            qualified set (`jccs:epitech`), custom rules under `project` (plan 22, section 7); by_package: the number
            of rules of each package (`jccs`, an addon, `project`); by_language: the number of rules of each language
            (plan 21, section 8).

        Raises
        ----------
        JccsError
            Invalid project config or custom rule.
    """
    from sources.configs.project import PROJECT_DIRECTORY_NAME, find_project_root, load_project_config
    from sources.constants import PROJECT_PACKAGE
    from sources.rules.catalog import RuleCatalog

    directory: Path = find_project_root(services.cwd) / PROJECT_DIRECTORY_NAME
    config = load_project_config(directory if directory.is_dir() else None)
    custom: Path | None = config.custom_rules_directory
    catalog = RuleCatalog.load([custom] if custom is not None and custom.is_dir() else [], custom_prefix=config.custom_prefix)
    rules = list(catalog.rules.values())
    by_ruleset: dict[str, int] = {}
    by_package: dict[str, int] = {}
    by_language: dict[str, int] = {}
    for rule in rules:
        key: str = rule.qualified_set or PROJECT_PACKAGE
        by_ruleset[key] = by_ruleset.get(key, 0) + 1
        by_package[rule.package] = by_package.get(rule.package, 0) + 1
        by_language[rule.language] = by_language.get(rule.language, 0) + 1
    return {
        "categories": len({rule.category for rule in rules}),
        "rules": len(rules),
        "builtin": sum(1 for rule in rules if rule.builtin),
        "custom": sum(1 for rule in rules if rule.custom),
        "checks": sum(len(rule.checks) for rule in rules),
        "fixable_checks": sum(1 for rule in rules for check in rule.checks if check.fix_kind),
        "by_ruleset": dict(sorted(by_ruleset.items())),
        "by_package": dict(sorted(by_package.items())),
        "by_language": dict(sorted(by_language.items())),
    }


def config_path(services: Services) -> dict[str, str]:
    """
        Paths JCCS uses for the project of the working directory (same entries as `jccs --paths`).

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        dict[str, str]
            Path by name.

        Raises
        ----------
        JccsError
            Invalid project config.
    """
    from sources.configs.project import project_paths

    return {name: str(path) for name, path in project_paths(services.cwd)}


def license_info() -> dict[str, str | None]:
    """
        License information.

        Returns
        ----------
        dict[str, str | None]
            SPDX identifier, URL of the text, local license file.
    """
    return {"spdx": PROGRAM_LICENSE, "url": PROGRAM_LICENSE_URL, "file": str(LICENSE_FILE) if LICENSE_FILE.is_file() else None}


def addon_rows(services: Services, *, no_addons: bool = False) -> list[dict[str, Any]]:
    """
        One row per installed (or enabled but missing) addon for `info --addons` and the `addons` key of `info --json`
        (plan 18, section 11.5): name, version, state for the project of the working directory, API. Manifests only.

        Parameters
        ----------
        services : Services
            Process seams (working directory, candidates).
        no_addons : bool
            Whether `--no-addons` was given (every addon is then `disabled`).

        Returns
        ----------
        list[dict[str, Any]]
            The rows, sorted by name (empty without addon).
    """
    from sources.addons.inspection import api_text, peek_manifest
    from sources.configs.project import find_project_root
    from sources.enums import AddonState
    from sources.setup.addons import installed_statuses

    rows: list[dict[str, Any]] = []
    for status in installed_statuses(services, find_project_root(services.cwd), no_addons=no_addons):
        manifest: Any = status.manifest
        if manifest is None and status.state is AddonState.INVALID and status.candidate is not None:
            manifest = peek_manifest(status.candidate)
        rows.append({
            "name": status.name,
            "version": status.candidate.version if status.candidate is not None else None,
            "state": status.state.value,
            "api": api_text(manifest) or None,
        })
    return rows


def info_value(name: str, services: Services, *, no_addons: bool = False) -> Any:
    """
        Value of one `info` key (`jccs info --<key>`).

        Parameters
        ----------
        name : str
            Key (a query flag name, except `schema` and `check_env`).
        services : Services
            Process seams.
        no_addons : bool
            Whether `--no-addons` was given (`addons`).

        Returns
        ----------
        Any
            The value (JSON-compatible).

        Raises
        ----------
        JccsError
            Invalid project config or custom rule (`rules_count`, `config_path`).
    """
    getters: dict[str, Callable[[], Any]] = {
        "version": lambda: PROGRAM_VERSION,
        "author": lambda: PROGRAM_AUTHOR,
        "contact": lambda: PROGRAM_CONTACT,
        "build": lambda: collect_build_info().as_dict(),
        "rules_count": lambda: rules_count(services),
        "config_path": lambda: config_path(services),
        "license": license_info,
        "addons": lambda: addon_rows(services, no_addons=no_addons),
    }
    return getters[name]()


def info_summary(services: Services, *, no_addons: bool = False) -> dict[str, Any]:
    """
        Full `info` object (`jccs info --json`). Keys that depend on the project (rules, paths) are null when the
        project config or a custom rule is invalid, so the summary always works. The `addons` key is added only when
        an addon is installed or enabled (plan 18, ADD-13: the vanilla object stays the same).

        Parameters
        ----------
        services : Services
            Process seams.
        no_addons : bool
            Whether `--no-addons` was given.

        Returns
        ----------
        dict[str, Any]
            The object (fixed key order).
    """
    data: dict[str, Any] = {"schema_version": INFO_SCHEMA_VERSION, "name": PROGRAM_NAME, "url": PROGRAM_URL}
    for key in SUMMARY_KEYS:
        try:
            data[key] = info_value(key, services)
        except JccsError:
            data[key] = None
    data["report_schema_versions"] = list(REPORT_SCHEMA_VERSIONS)
    addons: list[dict[str, Any]] = addon_rows(services, no_addons=no_addons)
    if addons:
        data["addons"] = addons
    return data


def environment_checks(services: Services, *, dependencies: dict[str, str] = RUNTIME_DEPENDENCIES, no_addons: bool = False) -> list[EnvironmentCheck]:
    """
        Preflight checks of `info --check-env` (plan 08, section 8): Python version, pinned dependencies and the
        built-in rule catalog must be right (fail); git and the project config only warn. Then one `addon.<name>`
        line per installed or enabled addon (plan 18, section 11.5): `ok`, `invalid` or `missing` (both fail), or
        `disabled`.

        Parameters
        ----------
        services : Services
            Process seams.
        dependencies : dict[str, str]
            Distribution name -> required version.
        no_addons : bool
            Whether `--no-addons` was given.

        Returns
        ----------
        list[EnvironmentCheck]
            One entry per check, in a fixed order.
    """
    checks: list[EnvironmentCheck] = []
    python_ok, python_text = python_status()
    checks.append(EnvironmentCheck("python", STATUS_OK if python_ok else STATUS_FAIL, python_text))
    for name, ok, text in dependency_status(dependencies):
        checks.append(EnvironmentCheck(name, STATUS_OK if ok else STATUS_FAIL, text))
    rules_ok, rules_text, _ = builtin_rules_status()
    checks.append(EnvironmentCheck("builtin_rules", STATUS_OK if rules_ok else STATUS_FAIL, rules_text))
    git: str | None = shutil.which("git", path=services.env.get("PATH"))
    checks.append(EnvironmentCheck("git", STATUS_OK, git) if git else EnvironmentCheck("git", STATUS_WARN, "not found (.gitignore support and git build info disabled)"))
    try:
        counts: dict[str, int] = rules_count(services)
        paths: dict[str, str] = config_path(services)
        checks.append(EnvironmentCheck("project", STATUS_OK, f"{paths['root']} ({counts['custom']} custom rule(s))"))
    except JccsError as error:
        checks.append(EnvironmentCheck("project", STATUS_WARN, str(error.args[0]).splitlines()[0] if error.args else type(error).__name__))
    checks.extend(addon_checks(services, no_addons=no_addons))
    return checks


def addon_checks(services: Services, *, no_addons: bool = False) -> list[EnvironmentCheck]:
    """
        `addon.<name>` lines of `info --check-env` (plan 18, section 11.5), manifests only.

        Parameters
        ----------
        services : Services
            Process seams.
        no_addons : bool
            Whether `--no-addons` was given.

        Returns
        ----------
        list[EnvironmentCheck]
            One line per installed or enabled addon, sorted by name.
    """
    from sources.configs.project import find_project_root
    from sources.enums import AddonState
    from sources.setup.addons import installed_statuses

    checks: list[EnvironmentCheck] = []
    for status in installed_statuses(services, find_project_root(services.cwd), no_addons=no_addons):
        version: str = status.candidate.version if status.candidate is not None else "-"
        if status.state is AddonState.INVALID:
            checks.append(EnvironmentCheck(f"addon.{status.name}", STATUS_INVALID, status.problem or "invalid manifest"))
        elif status.state is AddonState.MISSING:
            checks.append(EnvironmentCheck(f"addon.{status.name}", STATUS_MISSING, status.problem or "not installed"))
        elif status.state is AddonState.DISABLED:
            checks.append(EnvironmentCheck(f"addon.{status.name}", STATUS_DISABLED, f"{version} (addons are disabled)"))
        else:
            checks.append(EnvironmentCheck(f"addon.{status.name}", STATUS_OK, f"{version} ({status.state.value})"))
    return checks


def flatten(prefix: str, value: Any) -> list[tuple[str, str]]:
    """
        `key=value` records of a value, nested keys joined with dots.

        Parameters
        ----------
        prefix : str
            Key of the value.
        value : Any
            The value.

        Returns
        ----------
        list[tuple[str, str]]
            (key, text) records; a list of objects with a `name` (the `addons` rows) gives one key per object and
            field (`addons.python.version`).
    """
    if isinstance(value, dict):
        records: list[tuple[str, str]] = []
        for key, item in value.items():
            records.extend(flatten(f"{prefix}.{key}" if prefix else str(key), item))
        return records
    if isinstance(value, (list, tuple)) and value and all(isinstance(item, dict) and "name" in item for item in value):
        named: list[tuple[str, str]] = []
        for item in value:
            named.extend(flatten(f"{prefix}.{item['name']}", {key: field for key, field in item.items() if key != "name"}))
        return named
    if isinstance(value, (list, tuple)):
        return [(prefix, ",".join(str(item) for item in value))]
    if isinstance(value, bool):
        return [(prefix, "true" if value else "false")]
    return [(prefix, "" if value is None else str(value).replace("\n", " "))]


def render_plain(data: dict[str, Any]) -> str:
    """
        `--plain`: one uncoloured `key=value` record per line.

        Parameters
        ----------
        data : dict[str, Any]
            The values.

        Returns
        ----------
        str
            The records.
    """
    return "\n".join(f"{key}={text}" for key, text in flatten("", data)) + "\n"
