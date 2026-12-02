import json
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.constants import (
    MINIMUM_PYTHON,
    PROGRAM_AUTHOR,
    PROGRAM_CONTACT,
    PROGRAM_LICENSE,
    PROGRAM_LICENSE_URL,
    PROGRAM_NAME,
    PROGRAM_URL,
    PROGRAM_VERSION,
    RUNTIME_DEPENDENCIES,
)
from sources.enums import ExitCode
from sources.errors.exceptions import JccsError
from sources.services import Services
from sources.utils.build_info import INSTALL_ROOT, collect_build_info


# Version of the `info --json` / `--plain` output contract (plan 02, section 6).
INFO_SCHEMA_VERSION: int = 1

# Versions of the `check --format json` report contract this program writes (plan 08, section 8).
REPORT_SCHEMA_VERSIONS: tuple[int, ...] = (1,)

# JSON Schema of the `check --format json` report (plan 08, section 4).
REPORT_SCHEMA_FILE: Path = INSTALL_ROOT / "sources" / "outputs" / "json" / "report.schema.json"

# License file of the installation.
LICENSE_FILE: Path = INSTALL_ROOT / "LICENSE"

# Query flags of `info`, in display order (mutually exclusive).
QUERY_FLAGS: tuple[str, ...] = ("version", "author", "contact", "build", "rules_count", "schema", "config_path", "check_env", "license")

# Keys of the full `info --json` object, in order.
SUMMARY_KEYS: tuple[str, ...] = ("version", "author", "contact", "build", "rules_count", "config_path", "license")

# Status of an environment check.
STATUS_OK: str = "ok"
STATUS_WARN: str = "warn"
STATUS_FAIL: str = "fail"

# License notice printed by `info --license`.
LICENSE_NOTICE: str = (
    "This program is free software: you can redistribute it and/or modify it under the terms of the GNU General "
    "Public License as published by the Free Software Foundation, either version 3 of the License, or (at your "
    "option) any later version. It comes with ABSOLUTELY NO WARRANTY."
)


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
            "ok", "warn" (does not change the exit code) or "fail" (exit 4).
        detail : str
            What was found.
    """

    name: str
    status: str
    detail: str


def _rules_count(services: Services) -> dict[str, int]:
    """
        Counts of the rule catalog of the project (built-in rules plus its custom rules).

        Parameters
        ----------
        services : Services
            Process seams (working directory).

        Returns
        ----------
        dict[str, int]
            categories, rules, builtin, custom, checks, fixable_checks.

        Raises
        ----------
        JccsError
            Invalid project config or custom rule.
    """
    from sources.configs.project import PROJECT_DIRECTORY_NAME, find_project_root, load_project_config
    from sources.rules.catalog import RuleCatalog

    directory: Path = find_project_root(services.cwd) / PROJECT_DIRECTORY_NAME
    config = load_project_config(directory if directory.is_dir() else None)
    custom: Path | None = config.custom_rules_directory
    catalog = RuleCatalog.load([custom]) if custom is not None and custom.is_dir() else RuleCatalog.load()
    rules = list(catalog.rules.values())
    return {
        "categories": len({rule.category for rule in rules}),
        "rules": len(rules),
        "builtin": sum(1 for rule in rules if rule.builtin),
        "custom": sum(1 for rule in rules if not rule.builtin),
        "checks": sum(len(rule.checks) for rule in rules),
        "fixable_checks": sum(1 for rule in rules for check in rule.checks if check.fix_kind),
    }


def _config_path(services: Services) -> dict[str, str]:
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
    from sources.subcommands.runner import project_paths

    return {name: str(path) for name, path in project_paths(services.cwd)}


def _license() -> dict[str, str | None]:
    """
        License information.

        Returns
        ----------
        dict[str, str | None]
            SPDX identifier, URL of the text, local license file.
    """
    return {"spdx": PROGRAM_LICENSE, "url": PROGRAM_LICENSE_URL, "file": str(LICENSE_FILE) if LICENSE_FILE.is_file() else None}


def _value(name: str, services: Services) -> Any:
    """
        Value of one `info` key.

        Parameters
        ----------
        name : str
            Key (a query flag name).
        services : Services
            Process seams.

        Returns
        ----------
        Any
            The value (JSON-compatible).
    """
    getters: dict[str, Callable[[], Any]] = {
        "version": lambda: PROGRAM_VERSION,
        "author": lambda: PROGRAM_AUTHOR,
        "contact": lambda: PROGRAM_CONTACT,
        "build": lambda: collect_build_info().as_dict(),
        "rules_count": lambda: _rules_count(services),
        "config_path": lambda: _config_path(services),
        "license": _license,
    }
    return getters[name]()


def _summary(services: Services) -> dict[str, Any]:
    """
        Full `info` object. Keys that depend on the project (rules, paths) are null when the project config or
        a custom rule is invalid, so the summary always works.

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        dict[str, Any]
            The object (fixed key order).
    """
    data: dict[str, Any] = {"schema_version": INFO_SCHEMA_VERSION, "name": PROGRAM_NAME, "url": PROGRAM_URL}
    for key in SUMMARY_KEYS:
        try:
            data[key] = _value(key, services)
        except JccsError:
            data[key] = None
    data["report_schema_versions"] = list(REPORT_SCHEMA_VERSIONS)
    return data


def environment_checks(services: Services, *, dependencies: dict[str, str] = RUNTIME_DEPENDENCIES) -> list[EnvironmentCheck]:
    """
        Preflight checks of `info --check-env` (plan 08, section 8): Python version, pinned dependencies and the
        built-in rule catalog must be right (fail); git and the project config only warn.

        Parameters
        ----------
        services : Services
            Process seams.
        dependencies : dict[str, str]
            Distribution name -> required version.

        Returns
        ----------
        list[EnvironmentCheck]
            One entry per check, in a fixed order.
    """
    checks: list[EnvironmentCheck] = []
    current: str = ".".join(str(part) for part in sys.version_info[:3])
    minimum: str = ".".join(str(part) for part in MINIMUM_PYTHON)
    checks.append(EnvironmentCheck("python", STATUS_OK if sys.version_info[:2] >= MINIMUM_PYTHON else STATUS_FAIL, f"{current} (>= {minimum} required)"))
    for name, required in dependencies.items():
        try:
            installed: str = metadata.version(name)
        except metadata.PackageNotFoundError:
            checks.append(EnvironmentCheck(name, STATUS_FAIL, f"not installed ({required} required)"))
            continue
        status: str = STATUS_OK if installed == required else STATUS_FAIL
        checks.append(EnvironmentCheck(name, status, installed if status == STATUS_OK else f"{installed} installed, {required} required"))
    try:
        from sources.rules.catalog import RuleCatalog

        catalog = RuleCatalog.load()
        checks.append(EnvironmentCheck("builtin_rules", STATUS_OK, f"{len(catalog.rules)} rules load"))
    except Exception as error:  # noqa: BLE001 - any failure to load the built-in rules is the finding
        checks.append(EnvironmentCheck("builtin_rules", STATUS_FAIL, str(error).splitlines()[0] if str(error) else type(error).__name__))
    git: str | None = shutil.which("git", path=services.env.get("PATH"))
    checks.append(EnvironmentCheck("git", STATUS_OK, git) if git else EnvironmentCheck("git", STATUS_WARN, "not found (.gitignore support and git build info disabled)"))
    try:
        counts: dict[str, int] = _rules_count(services)
        paths: dict[str, str] = _config_path(services)
        checks.append(EnvironmentCheck("project", STATUS_OK, f"{paths['root']} ({counts['custom']} custom rule(s))"))
    except JccsError as error:
        checks.append(EnvironmentCheck("project", STATUS_WARN, str(error.args[0]).splitlines()[0] if error.args else type(error).__name__))
    return checks


def _flatten(prefix: str, value: Any) -> list[tuple[str, str]]:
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
            (key, text) records.
    """
    if isinstance(value, dict):
        records: list[tuple[str, str]] = []
        for key, item in value.items():
            records.extend(_flatten(f"{prefix}.{key}" if prefix else str(key), item))
        return records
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
    return "\n".join(f"{key}={text}" for key, text in _flatten("", data)) + "\n"


def _build_line(build: dict[str, Any]) -> str:
    """
        One-line description of the build.

        Parameters
        ----------
        build : dict[str, Any]
            `build` value.

        Returns
        ----------
        str
            e.g. "git 1a2b3c4 (2026-12-02T10:00:00+01:00, dirty) - CPython 3.12.3 on Linux x86_64".
    """
    runtime: dict[str, str] = build["runtime"]
    commit: str = build["commit"][:7] if build["commit"] != "unknown" else build["commit"]
    details: list[str] = [build["date"]] + (["dirty"] if build["dirty"] else [])
    origin: str = f"{build['source']} {build['version']}" if build["source"] != "git" else f"git {commit}"
    return f"{origin} ({', '.join(details)}) - {runtime['implementation']} {runtime['python']} on {runtime['platform']}"


def _rules_line(counts: dict[str, int] | None) -> str:
    """
        One-line description of the rule catalog.

        Parameters
        ----------
        counts : dict[str, int] | None
            `rules_count` value.

        Returns
        ----------
        str
            The line.
    """
    if counts is None:
        return "unavailable (invalid project config or custom rule)"
    return (
        f"{counts['rules']} rules in {counts['categories']} categories ({counts['builtin']} built-in, {counts['custom']} custom); "
        f"{counts['checks']} checks, {counts['fixable_checks']} fixable"
    )


class _Painter:
    """
        Optional colours of the human output (the styling library is imported only when colours are on).

        Attributes
        ----------
        style : Any
            Style adapter, or None.
    """

    def __init__(self, enabled: bool) -> None:
        """
            Create the painter.

            Parameters
            ----------
            enabled : bool
                Whether colours are used.

            Returns
            ----------
            None
                Nothing.
        """
        self.style: Any = None
        if enabled:
            from sources.outputs.terminal.style import Style

            self.style = Style(True)

    def paint(self, kind: str, text: str) -> str:
        """
            Colour a text.

            Parameters
            ----------
            kind : str
                Style method name (bold, success, failure, notice...).
            text : str
                The text.

            Returns
            ----------
            str
                The text, coloured when enabled.
        """
        return getattr(self.style, kind)(text) if self.style is not None else text


def render_human(query: str | None, value: Any, painter: _Painter) -> str:
    """
        Human output of `info` (no --json/--plain).

        Parameters
        ----------
        query : str | None
            Query flag, or None for the summary.
        value : Any
            Its value (the full object for the summary).
        painter : _Painter
            Colours.

        Returns
        ----------
        str
            The text, with a final newline.
    """
    if query in ("version", "author", "contact"):
        return f"{value}\n"
    if query == "build":
        runtime: dict[str, str] = value["runtime"]
        dirty: str = "unknown" if value["dirty"] is None else "yes" if value["dirty"] else "no"
        rows: list[tuple[str, str]] = [
            ("source", value["source"]), ("version", value["version"]), ("date", value["date"]), ("commit", value["commit"]),
            ("dirty", dirty), ("runtime", f"{runtime['implementation']} {runtime['python']} on {runtime['platform']}"),
        ]
        return "".join(f"{painter.paint('bold', key + ':')} {text}\n" for key, text in rows)
    if query == "rules_count":
        return (
            f"categories: {value['categories']}\nrules: {value['rules']} ({value['builtin']} built-in, {value['custom']} custom)\n"
            f"checks: {value['checks']} ({value['fixable_checks']} fixable)\n"
        )
    if query == "config_path":
        return "".join(f"{name}: {path}\n" for name, path in value.items())
    if query == "license":
        local: str = f"\nLicense file: {value['file']}" if value["file"] else ""
        return f"{value['spdx']}\n{LICENSE_NOTICE}\nFull text: {value['url']}{local}\n"
    build: str = _build_line(value["build"]) if value.get("build") else "unknown"
    rows = [
        ("Author", f"{value['author']} <{value['contact']}>"),
        ("Home", value["url"]),
        ("License", value["license"]["spdx"] if value.get("license") else PROGRAM_LICENSE),
        ("Build", build),
        ("Rules", _rules_line(value.get("rules_count"))),
    ]
    width: int = max(len(key) for key, _ in rows) + 1
    lines: list[str] = [painter.paint("bold", f"{value['name']} {value['version']}")]
    lines.extend(painter.paint("bold", (key + ":").ljust(width)) + f" {text}" for key, text in rows)
    return "\n".join(lines) + "\n"


def _render_checks(checks: list[EnvironmentCheck], mode: str, painter: _Painter) -> str:
    """
        Output of `info --check-env`.

        Parameters
        ----------
        checks : list[EnvironmentCheck]
            The checks.
        mode : str
            "human", "plain" or "json".
        painter : _Painter
            Colours.

        Returns
        ----------
        str
            The text.
    """
    healthy: bool = all(check.status != STATUS_FAIL for check in checks)
    if mode == "json":
        payload: dict[str, Any] = {
            "schema_version": INFO_SCHEMA_VERSION,
            "check_env": {"healthy": healthy, "checks": [{"name": check.name, "status": check.status, "detail": check.detail} for check in checks]},
        }
        return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if mode == "plain":
        records: list[str] = [f"check_env.{check.name}={check.status} {check.detail}" for check in checks]
        return "\n".join(records + [f"check_env.healthy={'true' if healthy else 'false'}"]) + "\n"
    colours: dict[str, str] = {STATUS_OK: "success", STATUS_WARN: "notice", STATUS_FAIL: "failure"}
    width: int = max(len(check.name) for check in checks)
    lines: list[str] = [f"  {painter.paint(colours[check.status], f'{check.status:<4}')}  {check.name:<{width}}  {check.detail}" for check in checks]
    problems: int = sum(1 for check in checks if check.status == STATUS_FAIL)
    verdict: str = painter.paint("success", "healthy") if healthy else painter.paint("failure", f"broken ({problems} problem(s))")
    return "\n".join(lines + [f"Environment: {verdict}"]) + "\n"


def run_info(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs info` (plan 02, section 6): one query flag at most (`--version`, `--author`, `--contact`, `--build`,
        `--rules-count`, `--schema`, `--config-path`, `--check-env`, `--license`), or a summary; `--json` for a
        JSON object (`schema_version` included), `--plain` for `key=value` records. Never imports the engine.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK, or ENVIRONMENT when `--check-env` finds a problem.

        Raises
        ----------
        JccsError
            Invalid project config (`--rules-count`, `--config-path`).
    """
    flags: CommandArguments = arguments.command
    query: str | None = next((name for name in QUERY_FLAGS if flags[name].is_called), None)
    mode: str = "json" if flags["json"].is_called else "plain" if flags["plain"].is_called else "human"
    painter: _Painter = _Painter(mode == "human" and services.color_enabled(services.stdout, disabled=bool(arguments.value("no_color"))))
    if query == "schema":
        schema: Any = json.loads(REPORT_SCHEMA_FILE.read_text(encoding="utf-8"))
        services.stdout.write(json.dumps(schema, ensure_ascii=False, separators=(",", ":")) + "\n" if mode == "plain" else json.dumps(schema, indent=2, ensure_ascii=False) + "\n")
        return ExitCode.OK
    if query == "check_env":
        checks: list[EnvironmentCheck] = environment_checks(services)
        services.stdout.write(_render_checks(checks, mode, painter))
        return ExitCode.ENVIRONMENT if any(check.status == STATUS_FAIL for check in checks) else ExitCode.OK
    data: dict[str, Any]
    if query is None:
        data = _summary(services)
        value: Any = data
    else:
        value = _value(query, services)
        data = {"schema_version": INFO_SCHEMA_VERSION, query: value}
    if mode == "json":
        services.stdout.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    elif mode == "plain":
        services.stdout.write(render_plain(data if query is None else {query: value}))
    else:
        services.stdout.write(render_human(query, value, painter))
    return ExitCode.OK

