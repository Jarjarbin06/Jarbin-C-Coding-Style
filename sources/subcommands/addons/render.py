import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sources.addons.discovery import AddonCandidate
from sources.addons.inspection import api_text, peek_manifest, preset_files, rule_count, ruleset_names
from sources.addons.install import install_command
from sources.addons.loader import AddonStatus
from sources.constants import (
    ADDON_ENTRY_POINT_GROUP,
    ADDONS_SCHEMA_VERSION,
    CONFIG_FILE_NAME,
    PROJECT_DIRECTORY_NAME,
    REFERENCE_FIELDS,
    TEXT_INDENT,
    VANILLA_LANGUAGES,
)
from sources.enums import AddonState
from sources.outputs.terminal.style import Style


# Text of a lazy reference that `--show` does not import.
UNCHECKED: str = "unchecked (run jccs addons --check)"

# Text of an empty field of the text output.
NONE_TEXT: str = "-"

# Width of the field names of `--show`.
FIELD_WIDTH: int = 13

# Results of one addon of `--check`.
RESULT_OK: str = "ok"
RESULT_ERROR: str = "error"


@dataclass(frozen=True, slots=True)
class CheckRow:
    """
        Result of the full load of one addon (`jccs addons --check`).
        (dataclass)

        Attributes
        ----------
        candidate : AddonCandidate
            The addon.
        status : AddonStatus | None
            Its state for the project.
        result : str
            `ok`, `error`, or `disabled` (skipped).
        problem : str
            The error, or why the addon was skipped; "" when it loads.
    """

    candidate: AddonCandidate
    status: AddonStatus | None
    result: str
    problem: str = ""


def _state_text(state: str, style: Style) -> str:
    """
        A state or result word, coloured (the word is always written, never only a colour).

        Parameters
        ----------
        state : str
            The word (padded or not).
        style : Style
            Styling.

        Returns
        ----------
        str
            The styled word.
    """
    word: str = state.strip()
    if word in (AddonState.ENABLED, AddonState.REQUIRED, RESULT_OK):
        return style.success(state)
    if word in (AddonState.MISSING, AddonState.INVALID, RESULT_ERROR):
        return style.error(state)
    if word == AddonState.DISABLED:
        return style.dim(state)
    return state


def _json_value(value: Any) -> Any:
    """
        A manifest value as JSON (tuples and sets become lists, enums their value).

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        Any
            The JSON value.
    """
    if isinstance(value, frozenset | set):
        return sorted(_json_value(item) for item in value)
    if isinstance(value, tuple | list):
        return [_json_value(item) for item in value]
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    return str(getattr(value, "value", value))


def _value_text(value: Any) -> str:
    """
        A config key default as the text output shows it.

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        str
            The text.
    """
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, frozenset | set):
        return ", ".join(sorted(str(item) for item in value))
    if isinstance(value, tuple | list):
        return ", ".join(str(item) for item in value)
    return str(value)


def _api(status: AddonStatus | None, candidate: AddonCandidate | None) -> str:
    """
        API of an addon: from its manifest, or read from the refused manifest of an invalid addon.

        Parameters
        ----------
        status : AddonStatus | None
            Its state.
        candidate : AddonCandidate | None
            Where it is installed.

        Returns
        ----------
        str
            The API, or "" when unknown.
    """
    if status is not None and status.manifest is not None:
        return api_text(status.manifest)
    if status is not None and status.state is AddonState.INVALID and candidate is not None:
        return api_text(peek_manifest(candidate))
    return ""


def _entry(name: str, candidate: AddonCandidate | None, status: AddonStatus | None, reason: str) -> dict[str, Any]:
    """
        JSON object of one addon, with the same keys for every state.

        Parameters
        ----------
        name : str
            Addon name.
        candidate : AddonCandidate | None
            Where it is installed (None for a missing addon).
        status : AddonStatus | None
            Its state for the project.
        reason : str
            Why it is disabled, or "".

        Returns
        ----------
        dict[str, Any]
            The object.
    """
    manifest: Any = status.manifest if status is not None else None
    return {
        "name": name,
        "version": candidate.version if candidate is not None else None,
        "distribution": candidate.distribution if candidate is not None else None,
        "source": candidate.source.value if candidate is not None else None,
        "location": str(candidate.location) if candidate is not None and candidate.location is not None else None,
        "api": _api(status, candidate) or None,
        "state": status.state.value if status is not None else AddonState.AVAILABLE.value,
        "title": manifest.title if manifest is not None else None,
        "summary": manifest.summary if manifest is not None else None,
        "problem": status.problem if status is not None else None,
        "disabled_reason": reason or None,
        "required_by": list(status.required_by) if status is not None else [],
        "constraint": status.constraint if status is not None else "",
        "languages": [language.name for language in manifest.languages] if manifest is not None else [],
    }


def _payload(entries: list[dict[str, Any]]) -> str:
    """
        The JSON document of `jccs addons --json` (schema ADDONS_SCHEMA_VERSION).

        Parameters
        ----------
        entries : list[dict[str, Any]]
            One object per addon.

        Returns
        ----------
        str
            The JSON text, ending with a newline.
    """
    return json.dumps({"schema_version": ADDONS_SCHEMA_VERSION, "addons": entries, "vanilla_languages": list(VANILLA_LANGUAGES)}, indent=2) + "\n"


def _row_text(status: AddonStatus, reason: str) -> str:
    """
        Last column of a listing row: the summary, the problem, or why the addon is disabled.

        Parameters
        ----------
        status : AddonStatus
            The addon.
        reason : str
            Why it is disabled, or "".

        Returns
        ----------
        str
            The text.
    """
    if status.state is AddonState.DISABLED:
        return f"disabled by {reason}" if reason else ""
    if status.problem:
        return status.problem
    summary: str = status.manifest.summary if status.manifest is not None else ""
    if status.state is AddonState.REQUIRED and status.required_by:
        return f"{summary} (required by {', '.join(status.required_by)})"
    return summary


def _aligned(rows: list[list[str]], styled: int, style: Style) -> list[str]:
    """
        Rows of columns, each column padded to its widest cell (the last one is not padded).

        Parameters
        ----------
        rows : list[list[str]]
            The cells, plain text.
        styled : int
            Index of the column holding the state word, coloured after padding.
        style : Style
            Styling.

        Returns
        ----------
        list[str]
            The lines.
    """
    if not rows:
        return []
    widths: list[int] = [max(len(row[index]) for row in rows) for index in range(len(rows[0]))]
    lines: list[str] = []
    for row in rows:
        cells: list[str] = []
        for index, cell in enumerate(row):
            padded: str = cell if index == len(row) - 1 else cell.ljust(widths[index])
            cells.append(_state_text(padded, style) if index == styled else padded)
        lines.append((TEXT_INDENT + "  ".join(cells)).rstrip())
    return lines


def render_list_text(statuses: Sequence[AddonStatus], reason_of: Callable[[str], str], style: Style) -> str:
    """
        Text output of `jccs addons` (plan 18, section 6.2): one row per addon, the vanilla languages, and how to
        enable an available addon.

        Parameters
        ----------
        statuses : Sequence[AddonStatus]
            The addons.
        reason_of : Callable[[str], str]
            Why an addon is disabled (by name).
        style : Style
            Styling.

        Returns
        ----------
        str
            The text, ending with a newline.
    """
    vanilla: str = f"Vanilla languages: {', '.join(VANILLA_LANGUAGES)}."
    if not statuses:
        return "\n".join((
            f"Addons ({ADDON_ENTRY_POINT_GROUP} entry points): none installed.",
            vanilla,
            f"Install an addon with: {install_command('<name>')}",
        )) + "\n"
    rows: list[list[str]] = []
    for status in statuses:
        candidate: AddonCandidate | None = status.candidate
        api: str = _api(status, candidate)
        rows.append([
            status.name,
            candidate.version if candidate is not None else NONE_TEXT,
            candidate.source.value if candidate is not None else NONE_TEXT,
            f"api {api or NONE_TEXT}",
            status.state.value,
            _row_text(status, reason_of(status.name)),
        ])
    lines: list[str] = [f"Addons ({ADDON_ENTRY_POINT_GROUP} entry points):", *_aligned(rows, 4, style), vanilla]
    available: list[str] = [status.name for status in statuses if status.state is AddonState.AVAILABLE]
    if available:
        lines.append(f"Enable an addon in {PROJECT_DIRECTORY_NAME}/{CONFIG_FILE_NAME}: [addons] enable = {available[0]}")
    return "\n".join(lines) + "\n"


def render_list_json(statuses: Sequence[AddonStatus], reason_of: Callable[[str], str]) -> str:
    """
        JSON output of `jccs addons --json`.

        Parameters
        ----------
        statuses : Sequence[AddonStatus]
            The addons.
        reason_of : Callable[[str], str]
            Why an addon is disabled (by name).

        Returns
        ----------
        str
            The JSON text.
    """
    return _payload([_entry(status.name, status.candidate, status, reason_of(status.name) if status.state is AddonState.DISABLED else "")
                     for status in statuses])


def _details(candidate: AddonCandidate, manifest: Any) -> dict[str, Any]:
    """
        Manifest fields of `--show` (manifest only: lazy references are not imported).

        Parameters
        ----------
        candidate : AddonCandidate
            The addon.
        manifest : Any
            Its validated `Addon`, or None when it was not imported.

        Returns
        ----------
        dict[str, Any]
            The fields.
    """
    details: dict[str, Any] = {"install_command": install_command(candidate.name)}
    if manifest is None:
        return details
    details.update({
        "homepage": manifest.homepage,
        "issues": manifest.issues,
        "docs_url": manifest.docs_url,
        "requires": list(manifest.requires),
        "languages": [
            {"name": language.name, "kinds": {kind: list(patterns) for kind, patterns in language.kinds.items()}, "shebangs": list(language.shebangs),
             "project_files": list(language.project_files)}
            for language in manifest.languages
        ],
        "config": [
            {"name": key.name, "type": _json_value(key.type), "default": _json_value(key.default), "minimum": key.minimum, "maximum": key.maximum,
             "choices": list(key.choices), "description": key.description}
            for key in manifest.config
        ],
        "rulesets": list(ruleset_names(manifest)),
        "presets": [path.name for path in preset_files(manifest)],
        "rules": rule_count(manifest),
        "references": {label: ("unchecked" if getattr(manifest, label) is not None else None) for label in REFERENCE_FIELDS},
        "validate_settings": getattr(manifest, "validate_settings", None) is not None,
    })
    return details


def render_show_json(candidate: AddonCandidate, status: AddonStatus | None, reason: str) -> str:
    """
        JSON output of `jccs addons --show <name> --json`: the listing object plus `details`.

        Parameters
        ----------
        candidate : AddonCandidate
            The addon.
        status : AddonStatus | None
            Its state.
        reason : str
            Why it is disabled, or "".

        Returns
        ----------
        str
            The JSON text.
    """
    entry: dict[str, Any] = _entry(candidate.name, candidate, status, reason)
    entry["details"] = _details(candidate, status.manifest if status is not None else None)
    return _payload([entry])


def _field(name: str, value: str) -> str:
    """
        One `name  value` line of `--show`.

        Parameters
        ----------
        name : str
            Field name.
        value : str
            Its value ("" shows `-`).

        Returns
        ----------
        str
            The line.
    """
    return f"{TEXT_INDENT}{name.ljust(FIELD_WIDTH)} {value or NONE_TEXT}"


def _key_text(key: Any) -> str:
    """
        A config key of a manifest as `--show` prints it: `width (int, default 80, minimum 1): Longest line.`

        Parameters
        ----------
        key : ConfigKey
            The key.

        Returns
        ----------
        str
            The text.
    """
    parts: list[str] = [str(getattr(key.type, "value", key.type)), f"default {_value_text(key.default)}"]
    if key.minimum is not None:
        parts.append(f"minimum {_value_text(key.minimum)}")
    if key.maximum is not None:
        parts.append(f"maximum {_value_text(key.maximum)}")
    if key.choices:
        parts.append(f"choices {', '.join(key.choices)}")
    return f"{key.name} ({', '.join(parts)})" + (f": {key.description}" if key.description else "")


def render_show_text(candidate: AddonCandidate, status: AddonStatus | None, reason: str, style: Style) -> str:
    """
        Text output of `jccs addons --show <name>`: manifest fields, languages and their file kinds, project files,
        config keys and their `validate_settings` function, rulesets, presets, rules count, the lazy references (unchecked) and the install command.

        Parameters
        ----------
        candidate : AddonCandidate
            The addon.
        status : AddonStatus | None
            Its state.
        reason : str
            Why it is disabled, or "".
        style : Style
            Styling.

        Returns
        ----------
        str
            The text, ending with a newline.
    """
    manifest: Any = status.manifest if status is not None else None
    state: str = status.state.value if status is not None else AddonState.AVAILABLE.value
    header: str = f"{candidate.name} {candidate.version}" + (f": {manifest.title}" if manifest is not None else "")
    lines: list[str] = [style.bold(header)]
    if manifest is not None:
        lines.append(manifest.summary)
    lines.append("")
    lines.extend((
        _field("distribution", candidate.distribution),
        _field("source", candidate.source.value),
        _field("location", str(candidate.location) if candidate.location is not None else ""),
        _field("api", _api(status, candidate)),
        _field("state", _state_text(state, style) + (f" ({reason})" if reason else "")),
    ))
    if status is not None and status.problem:
        lines.append(_field("problem", status.problem))
    if manifest is not None:
        details: dict[str, Any] = _details(candidate, manifest)
        lines.extend((
            _field("homepage", manifest.homepage or ""),
            _field("issues", manifest.issues or ""),
            _field("docs_url", manifest.docs_url or ""),
            _field("requires", ", ".join(manifest.requires)),
            _field("languages", ", ".join(language.name for language in manifest.languages)),
        ))
        pad: str = TEXT_INDENT + " " * (FIELD_WIDTH + 1)
        kinds: list[tuple[str, str]] = []
        for language in manifest.languages:
            kinds.extend((f"{language.name}:{kind}", " ".join(patterns)) for kind, patterns in language.kinds.items())
            if language.shebangs:
                kinds.append((f"{language.name} shebangs", " ".join(language.shebangs)))
        width: int = max((len(label) for label, _ in kinds), default=0)
        lines.extend(f"{pad}{label.ljust(width)}  {patterns}" for label, patterns in kinds)
        project_files: list[str] = [f"{language.name}: {' '.join(language.project_files)}" for language in manifest.languages if language.project_files]
        lines.append(_field("project_files", project_files[0] if project_files else ""))
        lines.extend(f"{pad}{text}" for text in project_files[1:])
        lines.append(_field("config", f"[addon:{candidate.name}]" if manifest.config else ""))
        lines.extend(f"{pad}{_key_text(key)}" for key in manifest.config)
        lines.append(_field("validation", f"validate_settings, {UNCHECKED}" if details["validate_settings"] else ""))
        lines.extend((
            _field("rulesets", ", ".join(details["rulesets"])),
            _field("presets", ", ".join(details["presets"])),
            _field("rules", str(details["rules"])),
        ))
        lines.extend(_field(label, UNCHECKED if getattr(manifest, label) is not None else "") for label in REFERENCE_FIELDS)
    elif state == AddonState.DISABLED:
        lines.append(_field("manifest", f"not imported (disabled by {reason})"))
    lines.append(_field("install", install_command(candidate.name)))
    return "\n".join(lines) + "\n"


def render_check_text(rows: Sequence[CheckRow], style: Style) -> str:
    """
        Text output of `jccs addons --check`: one row per addon (`ok`, `error` and the problem, or `disabled`), then
        a summary.

        Parameters
        ----------
        rows : Sequence[CheckRow]
            The results.
        style : Style
            Styling.

        Returns
        ----------
        str
            The text, ending with a newline.
    """
    if not rows:
        return f"Addons ({ADDON_ENTRY_POINT_GROUP} entry points): none installed, nothing to check.\n"
    table: list[list[str]] = [[row.candidate.name, row.candidate.version, row.result, row.problem] for row in rows]
    broken: int = sum(1 for row in rows if row.result == RESULT_ERROR)
    passed: int = sum(1 for row in rows if row.result == RESULT_OK)
    skipped: int = len(rows) - broken - passed
    summary: str = f"{len(rows)} addon{'s' if len(rows) != 1 else ''} checked: {passed} ok, {broken} broken"
    summary += f", {skipped} disabled." if skipped else "."
    return "\n".join((f"Checking addons ({ADDON_ENTRY_POINT_GROUP} entry points):", *_aligned(table, 2, style), summary)) + "\n"


def render_test_empty(installed: bool) -> str:
    """
        Text output of `jccs addons --test` when there is no addon to test.

        Parameters
        ----------
        installed : bool
            Whether some addon is installed (then every one is disabled on this machine).

        Returns
        ----------
        str
            The text, ending with a newline.
    """
    if not installed:
        return f"Addons ({ADDON_ENTRY_POINT_GROUP} entry points): none installed, nothing to test.\n"
    return "No addon to test: every installed addon is disabled on this machine ([addons] disable of the global config).\n"


def render_check_json(rows: Sequence[CheckRow]) -> str:
    """
        JSON output of `jccs addons --check --json`: the listing object plus `check` (`result`, `problem`).

        Parameters
        ----------
        rows : Sequence[CheckRow]
            The results.

        Returns
        ----------
        str
            The JSON text.
    """
    entries: list[dict[str, Any]] = []
    for row in rows:
        entry: dict[str, Any] = _entry(row.candidate.name, row.candidate, row.status, row.problem if row.result == AddonState.DISABLED else "")
        entry["check"] = {"result": row.result, "problem": row.problem if row.result == RESULT_ERROR else None}
        entries.append(entry)
    return _payload(entries)
