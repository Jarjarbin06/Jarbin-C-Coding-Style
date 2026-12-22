import json
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.constants import (
    FAILING_STATUSES,
    INFO_SCHEMA_VERSION,
    PROGRAM_LICENSE,
    QUERY_FLAGS,
    REPORT_SCHEMA_FILE,
    STATUS_DISABLED,
    STATUS_FAIL,
    STATUS_INVALID,
    STATUS_MISSING,
    STATUS_OK,
    STATUS_WARN,
)
from sources.enums import ExitCode
from sources.services import Services
from sources.setup.info import (
    EnvironmentCheck,
    environment_checks,
    info_summary,
    info_value,
    render_plain,
)


# Names kept importable from this module after the move of the data logic to sources/setup/info.py (UIJ-07).
__all__: list[str] = ["REPORT_SCHEMA_FILE", "EnvironmentCheck", "environment_checks", "render_plain", "render_human", "run_info"]

# License notice printed by `info --license`.
LICENSE_NOTICE: str = (
    "This program is free software: you can redistribute it and/or modify it under the terms of the GNU General "
    "Public License as published by the Free Software Foundation, either version 3 of the License, or (at your "
    "option) any later version. It comes with ABSOLUTELY NO WARRANTY."
)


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


def _rules_line(counts: dict[str, Any] | None) -> str:
    """
        One-line description of the rule catalog.

        Parameters
        ----------
        counts : dict[str, Any] | None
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


def _addons_text(rows: list[dict[str, Any]]) -> str:
    """
        `info --addons` as text: one aligned `name version state api` line per addon (plan 18, section 11.5).

        Parameters
        ----------
        rows : list[dict[str, Any]]
            `addons` value.

        Returns
        ----------
        str
            The lines, or one line saying that no addon is installed.
    """
    if not rows:
        return "No addon installed.\n"
    cells: list[tuple[str, str, str, str]] = [(row["name"], row["version"] or "-", row["state"], f"api {row['api'] or '-'}") for row in rows]
    widths: list[int] = [max(len(cell[index]) for cell in cells) for index in range(3)]
    return "".join(f"{name:<{widths[0]}}  {version:<{widths[1]}}  {state:<{widths[2]}}  {api}\n" for name, version, state, api in cells)


def _addons_line(rows: list[dict[str, Any]]) -> str:
    """
        Addons row of the `info` summary.

        Parameters
        ----------
        rows : list[dict[str, Any]]
            `addons` value.

        Returns
        ----------
        str
            e.g. "python 1.0.0 (enabled), cpp 1.2.0 (available)".
    """
    return ", ".join(f"{row['name']} {row['version'] or '-'} ({row['state']})" for row in rows)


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
    if query in ("version", "author", "contact", "cache_key"):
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
            + "".join(f"ruleset {name}: {count}\n" for name, count in value.get("by_ruleset", {}).items())
            + "".join(f"package {name}: {count}\n" for name, count in value.get("by_package", {}).items())
            + "".join(f"language {name}: {count}\n" for name, count in value.get("by_language", {}).items())
        )
    if query == "config_path":
        return "".join(f"{name}: {path}\n" for name, path in value.items())
    if query == "addons":
        return _addons_text(value)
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
    if value.get("addons"):
        rows.append(("Addons", _addons_line(value["addons"])))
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
    healthy: bool = all(check.status not in FAILING_STATUSES for check in checks)
    if mode == "json":
        payload: dict[str, Any] = {
            "schema_version": INFO_SCHEMA_VERSION,
            "check_env": {"healthy": healthy, "checks": [{"name": check.name, "status": check.status, "detail": check.detail} for check in checks]},
        }
        return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if mode == "plain":
        records: list[str] = [f"check_env.{check.name}={check.status} {check.detail}" for check in checks]
        return "\n".join(records + [f"check_env.healthy={'true' if healthy else 'false'}"]) + "\n"
    colours: dict[str, str] = {STATUS_OK: "success", STATUS_WARN: "notice", STATUS_FAIL: "failure", STATUS_INVALID: "failure", STATUS_MISSING: "failure",
                               STATUS_DISABLED: "dim"}
    width: int = max(len(check.name) for check in checks)
    status_width: int = max(4, *(len(check.status) for check in checks))
    lines: list[str] = [f"  {painter.paint(colours[check.status], f'{check.status:<{status_width}}')}  {check.name:<{width}}  {check.detail}" for check in checks]
    problems: int = sum(1 for check in checks if check.status in FAILING_STATUSES)
    verdict: str = painter.paint("success", "healthy") if healthy else painter.paint("failure", f"broken ({problems} problem(s))")
    return "\n".join(lines + [f"Environment: {verdict}"]) + "\n"


def run_info(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs info` (plan 02, section 6): one query flag at most (`--version`, `--author`, `--contact`, `--build`,
        `--rules-count`, `--schema`, `--config-path`, `--check-env`, `--license`, `--addons`, `--cache-key`), or a summary; `--json` for a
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
    no_addons: bool = bool(arguments.value("no_addons"))
    mode: str = "json" if flags["json"].is_called else "plain" if flags["plain"].is_called else "human"
    painter: _Painter = _Painter(mode == "human" and services.color_enabled(services.stdout, disabled=bool(arguments.value("no_color"))))
    if query == "schema":
        schema: Any = json.loads(REPORT_SCHEMA_FILE.read_text(encoding="utf-8"))
        services.stdout.write(json.dumps(schema, ensure_ascii=False, separators=(",", ":")) + "\n" if mode == "plain" else json.dumps(schema, indent=2, ensure_ascii=False) + "\n")
        return ExitCode.OK
    if query == "check_env":
        checks: list[EnvironmentCheck] = environment_checks(services, no_addons=no_addons)
        services.stdout.write(_render_checks(checks, mode, painter))
        return ExitCode.ENVIRONMENT if any(check.status in FAILING_STATUSES for check in checks) else ExitCode.OK
    data: dict[str, Any]
    if query is None:
        data = info_summary(services, no_addons=no_addons)
        value: Any = data
    else:
        value = info_value(query, services, no_addons=no_addons)
        data = {"schema_version": INFO_SCHEMA_VERSION, query: value}
    if mode == "json":
        services.stdout.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    elif mode == "plain":
        services.stdout.write(render_plain(data if query is None else {query: value}))
    else:
        services.stdout.write(render_human(query, value, painter))
    return ExitCode.OK
