import configparser
import dataclasses
import io
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.addons.discovery import DISABLE_ADDONS_VARIABLE
from sources.addons.install import install_command
from sources.addons.versions import REQUIREMENT_PATTERN
from sources.configs.editor import IniEditor
from sources.constants import ADDON_SECTION_PREFIX, FILES_SECTION, INTERNAL_ERROR_CODE, OVERRIDE_SECTION_PREFIX, ROOT_COMMAND, RULE_SECTION_PREFIX
from sources.enums import AddonState, ExitCode
from sources.errors.base import JccsError, error_message
from sources.services import Services
from sources.ui.jobs import JobContext, JobResult


# Columns of the Project > Addons table (ui/08 section 9).
ADDON_COLUMNS: tuple[str, ...] = ("Name", "Version", "Source", "API", "State", "Summary")

# Why every addon is off in a UI session started with `--no-addons` (the handler sets JCCS_DISABLE_ADDONS for every
# job, so both sources read the same here).
SESSION_DISABLED_REASON: str = f"jccs ui --no-addons or {DISABLE_ADDONS_VARIABLE}"

# Start of the message of the check refusal when no language is left to check (plan 18 ADD-23, ui/10 E140).
NO_LANGUAGE_PREFIX: str = "no language to check"

# Section and keys of `[addons]` (plan 18, section 7): `enable` in a project file, `disable` in the global file.
ADDONS_SECTION: str = "addons"
ENABLE_KEY: str = "enable"
DISABLE_KEY: str = "disable"

# End of the message of a crashed addon check: the issues URL of its manifest (`; report it at <url>`).
ISSUES_SUFFIX: re.Pattern[str] = re.compile(r"; report it at (\S+)$")

# Colour sequences of a job stderr (jobs run with FORCE_COLOR).
COLOUR_SEQUENCE: re.Pattern[str] = re.compile(r"\x1b\[[0-9;]*m")


@dataclass(frozen=True, slots=True)
class AddonRow:
    """
        One addon of Project > Addons, read from `jccs addons --list --json` (ui/08 section 9).
        (dataclass)

        Attributes
        ----------
        name : str
            Addon name.
        version : str
            Installed version, `-` for a missing addon.
        source : str
            `installed`, `path`, or `-`.
        api : str
            API of its manifest, `-` when unknown.
        state : str
            State for the project (`enabled`, `required`, `available`, `missing`, `invalid`, `disabled`).
        text : str
            Last column: summary, problem (`invalid: <reason>`) or why it is disabled.
        entry : Mapping[str, Any]
            The JSON object of the addon.
    """

    name: str
    version: str
    source: str
    api: str
    state: str
    text: str
    entry: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class AddonsOutput:
    """
        Output of one `jccs addons` command run in the UI process (read-only: manifests and imports only).
        (dataclass)

        Attributes
        ----------
        exit_code : ExitCode
            Exit code of the command.
        text : str
            Its stdout.
        data : Mapping[str, Any] | None
            The JSON document of `--json`, else None.
        error : str
            The `jccs: error:` message and hint, or "".
    """

    exit_code: ExitCode
    text: str
    data: Mapping[str, Any] | None = None
    error: str = ""


def row_text(entry: Mapping[str, Any]) -> str:
    """
        Last column of a row, as `jccs addons --list` prints it; an invalid addon reads `invalid: <reason>` (ui/10
        E136).

        Parameters
        ----------
        entry : Mapping[str, Any]
            JSON object of the addon.

        Returns
        ----------
        str
            The text.
    """
    state: str = str(entry.get("state") or "")
    if state == AddonState.DISABLED.value:
        reason: str = str(entry.get("disabled_reason") or "")
        return f"disabled by {reason}" if reason else ""
    problem: str = str(entry.get("problem") or "")
    if state == AddonState.INVALID.value:
        return f"invalid: {problem}"
    if problem:
        return problem
    summary: str = str(entry.get("summary") or "")
    required: list[str] = [str(item) for item in entry.get("required_by") or ()]
    if state == AddonState.REQUIRED.value and required:
        return f"{summary} (required by {', '.join(required)})"
    return summary


def addon_rows(data: Mapping[str, Any] | None) -> tuple[AddonRow, ...]:
    """
        Rows of the table from the `--list --json` document.

        Parameters
        ----------
        data : Mapping[str, Any] | None
            The document.

        Returns
        ----------
        tuple[AddonRow, ...]
            One row per addon, in the order of the command (sorted by name).
    """
    rows: list[AddonRow] = []
    for entry in (data or {}).get("addons", ()):
        rows.append(AddonRow(
            str(entry.get("name")),
            str(entry.get("version") or "-"),
            str(entry.get("source") or "-"),
            str(entry.get("api") or "-"),
            str(entry.get("state") or ""),
            row_text(entry),
            entry,
        ))
    return tuple(rows)


def missing_message(row: AddonRow, config: str) -> str:
    """
        Banner of an addon the project enables but that is not installed (ui/10 E135).

        Parameters
        ----------
        row : AddonRow
            The `missing` row.
        config : str
            Configuration file shown to the user (`.JCCS/.jccs.ini`).

        Returns
        ----------
        str
            The message.
    """
    if row.version != "-":
        return f"Addon {row.name} is enabled in {config} but {row.text}. Install a matching version: {install_command(row.name)}."
    return (f"Addon {row.name} is enabled in {config} but not installed. Install it: {install_command(row.name)}, "
            "or remove it from [addons] enable.")


def run_addons_command(services: Services, root: Path | None, argv: Sequence[str]) -> AddonsOutput:
    """
        Run `jccs addons ...` in the calling thread with captured streams, without colours, from the project root
        (the command reads `[addons] enable` of the project of its working directory).

        Parameters
        ----------
        services : Services
            Seams of the job (environment, injected addon candidates).
        root : Path | None
            Project root, None outside a project.
        argv : Sequence[str]
            Arguments after `addons` (`--list`, `--json`, ...).

        Returns
        ----------
        AddonsOutput
            The output; the JSON document is parsed when `--json` is given.
    """
    from sources.cli.parser import ArgumentParser
    from sources.subcommands.addons.handler import run_addons

    stdout: io.StringIO = io.StringIO()
    stderr: io.StringIO = io.StringIO()
    env: dict[str, str] = {key: value for key, value in services.env.items() if key not in ("FORCE_COLOR", "CLICOLOR_FORCE")}
    captured: Services = dataclasses.replace(services, stdout=stdout, stderr=stderr, env=env, cwd=root or services.cwd)
    try:
        parsed: Any = ArgumentParser(ROOT_COMMAND).parse(["--no-color", "addons", *argv])
        code: ExitCode = run_addons(parsed, captured)
    except JccsError as error:
        hint: str = f"\nhint: {error.hint}" if error.hint else ""
        return AddonsOutput(error.exit_code, "", None, error_message(error) + hint)
    text: str = stdout.getvalue()
    data: Mapping[str, Any] | None = None
    if "--json" in argv:
        try:
            data = json.loads(text)
        except ValueError:
            data = None
    return AddonsOutput(code, text, data)


def addons_body(root: Path | None, argv: Sequence[str]) -> Callable[[JobContext], JobResult]:
    """
        Body of a `read` job running `jccs addons ...` (ui/08 section 10: list, show, check): the output goes to the
        job stdout, an error to its stderr as the command line prints it.

        Parameters
        ----------
        root : Path | None
            Project root.
        argv : Sequence[str]
            Arguments after `addons`.

        Returns
        ----------
        Callable[[JobContext], JobResult]
            The body; the result is an AddonsOutput.
    """
    def body(context: JobContext) -> JobResult:
        output: AddonsOutput = run_addons_command(context.services, root, argv)
        if output.text:
            context.services.stdout.write(output.text)
        if output.error:
            context.services.stderr.write(f"jccs: error: {output.error}\n")
        return JobResult(output.exit_code, output)
    return body


def languages_line(report: Any) -> str:
    """
        Languages of a check report, for the Run panel (plan 18 section 7.2): the checked languages and those the
        project asks for that no loaded package provides (addons disabled). Empty for a run without addons, so that
        a vanilla project sees no change (ADD-13).

        Parameters
        ----------
        report : Any
            The CheckReport, or None.

        Returns
        ----------
        str
            `Languages: c, make, fake` with `  skipped: python (addons disabled: <reason>)`, or "".
    """
    languages: Any = getattr(report, "languages", None)
    addons: Any = getattr(report, "addons", None)
    if languages is None or (not (addons is not None and len(addons)) and not languages.skipped and not languages.skipped_addons):
        return ""
    line: str = f"Languages: {', '.join(languages.checked) or '-'}"
    if languages.skipped:
        line += f"  skipped: {', '.join(languages.skipped)}"
        if languages.reason:
            line += f" (addons disabled: {languages.reason})"
    elif languages.skipped_addons:
        line += f"  addons not loaded: {', '.join(languages.skipped_addons)}" + (f" ({languages.reason})" if languages.reason else "")
    return line


def no_language_banner(check_error: str | None) -> str | None:
    """
        Banner of Overview and Findings when the check refuses to run because no language is left to check (addons
        disabled and only addon languages selected; ui/10 E140, exit 4): the check message and hint as the CLI prints
        them, then where to see why.

        Parameters
        ----------
        check_error : str | None
            stderr of the failed check job (colour sequences are removed).

        Returns
        ----------
        str | None
            The banner, None for another failure.
    """
    lines: list[str] = [line.strip() for line in COLOUR_SEQUENCE.sub("", check_error or "").splitlines() if line.strip()]
    message: str = lines[0].removeprefix("jccs: error:").strip() if lines else ""
    if not message.startswith(NO_LANGUAGE_PREFIX):
        return None
    hint: str = next((line.removeprefix("hint:").strip() for line in lines[1:] if line.startswith("hint:")), "")
    return f"Check refused: {message[0].upper()}{message[1:]}" + (f" {hint}" if hint else "") + " Project > Addons (7) shows why."


def addons_test_argv(name: str | None, pattern: str | None, seed: int | None, timeout: float | None) -> tuple[str, ...]:
    """
        Command line of a Test run of Project > Addons (ui/08 section 9): `addons --test [<name>]` with the fields of
        the System > Self-test screen, in JSON (the job adds `-o <report>`, as for `jccs test`).

        Parameters
        ----------
        name : str | None
            Addon to test, None for every addon.
        pattern : str | None
            `--filter`.
        seed : int | None
            `--seed`.
        timeout : float | None
            `--timeout`.

        Returns
        ----------
        tuple[str, ...]
            The arguments.
    """
    argv: list[str] = ["addons", "--test"]
    if name:
        argv.append(name)
    if pattern:
        argv += ["--filter", pattern]
    if seed is not None:
        argv += ["--seed", str(seed)]
    if timeout is not None:
        argv += ["--timeout", f"{timeout:g}"]
    return tuple(argv + ["-f", "json"])


def crash_lines(rows: Sequence[Any], plural: Callable[[int, str], str]) -> list[str]:
    """
        Banner lines of the `jccs/internal-error` rows of a report (ui/10 E42 and E137): one line for the crashes of
        JCCS itself, then one line per addon whose checks crashed, naming the addon (distribution and version, from
        `data.addon`) and the issues URL its manifest declares (the end of the diagnostic message).

        Parameters
        ----------
        rows : Sequence[Any]
            FindingRow objects of the report.
        plural : Callable[[int, str], str]
            `plural(2, "internal error")` gives `2 internal errors`.

        Returns
        ----------
        list[str]
            The lines, empty without internal errors.
    """
    crashes: list[Any] = [row for row in rows if row.rule_id == INTERNAL_ERROR_CODE]
    vanilla: list[Any] = []
    by_addon: dict[str, list[Any]] = {}
    for row in crashes:
        data: Any = getattr(row.diagnostic, "data", None) or {}
        addon: str = str(data.get("addon") or "")
        if addon:
            by_addon.setdefault(addon, []).append(row)
        else:
            vanilla.append(row)
    lines: list[str] = []
    if vanilla:
        paths: list[str] = sorted({row.path for row in vanilla})
        lines.append(f"{plural(len(vanilla), 'internal error')}: a check crashed on {', '.join(paths)}. Its results are missing for that file; "
                     "report the bug with the log (System > Logs).")
    for addon, items in sorted(by_addon.items()):
        paths = sorted({row.path for row in items})
        found: re.Match[str] | None = next((match for row in items if (match := ISSUES_SUFFIX.search(row.message)) is not None), None)
        where: str = f" at {found.group(1)}" if found is not None else ""
        lines.append(f"{plural(len(items), 'internal error')} in addon {addon}: a check crashed on {', '.join(paths)}. "
                     f"Report them to the addon author{where}.")
    return lines


def list_items(value: str | None) -> list[str]:
    """
        Items of a list value as the configuration loader splits them: one per line when it spans several lines, else
        comma-separated.

        Parameters
        ----------
        value : str | None
            Raw value (IniEditor.get), None when the key is absent.

        Returns
        ----------
        list[str]
            The items, stripped.
    """
    text: str = value or ""
    separator: str = "\n" if "\n" in text else ","
    return [item.strip() for item in text.split(separator) if item.strip()]


def _write_list(editor: IniEditor, section: str, key: str, before: str | None, items: list[str]) -> None:
    """
        Write a list value back in the layout it had: comma-separated on one line, or one item per line.

        Parameters
        ----------
        editor : IniEditor
            The editor.
        section : str
            Section.
        key : str
            Key.
        before : str | None
            Raw value before the change.
        items : list[str]
            New items.

        Returns
        ----------
        None
            Nothing.
    """
    if before is not None and "\n" in before and len(items) > 1:
        editor.set(section, key, items)
    else:
        editor.set(section, key, ", ".join(items))


def requirement_name(item: str) -> str:
    """
        Addon name of an `[addons] enable` entry (`python`, `cpp>=1.0,<2`).

        Parameters
        ----------
        item : str
            The entry.

        Returns
        ----------
        str
            The name, or the entry itself when it is not a requirement.
    """
    found: re.Match[str] | None = REQUIREMENT_PATTERN.fullmatch(item)
    return found.group("name") if found is not None else item.strip()


def enable_addon(editor: IniEditor, name: str) -> bool:
    """
        Add an addon to `[addons] enable` of a project configuration (ui/08 section 9), keeping the layout of the
        list; the `[addons]` section is created when missing.

        Parameters
        ----------
        editor : IniEditor
            Editor of the draft text.
        name : str
            Addon name.

        Returns
        ----------
        bool
            Whether the list changed (False when the addon is already enabled).
    """
    before: str | None = editor.get(ADDONS_SECTION, ENABLE_KEY)
    items: list[str] = list_items(before)
    if any(requirement_name(item) == name for item in items):
        return False
    _write_list(editor, ADDONS_SECTION, ENABLE_KEY, before, [*items, name])
    return True


def _drop_items(editor: IniEditor, section: str, key: str, keep: Callable[[str], bool]) -> None:
    """
        Remove the items of a list value that `keep` refuses (the key stays, empty when no item is left).

        Parameters
        ----------
        editor : IniEditor
            The editor.
        section : str
            Section.
        key : str
            Key.
        keep : Callable[[str], bool]
            Whether an item stays.

        Returns
        ----------
        None
            Nothing.
    """
    before: str | None = editor.get(section, key)
    items: list[str] = list_items(before)
    kept: list[str] = [item for item in items if keep(item)]
    if len(kept) != len(items):
        _write_list(editor, section, key, before, kept)


def disable_addon(editor: IniEditor, name: str, languages: Sequence[str]) -> bool:
    """
        Remove an addon from a project configuration (ui/08 section 9) with everything that only exists with it, so
        that the file stays valid for `jccs check` (plan 18, section 7.2): its `[addons] enable` entry, its
        `[addon:<name>]` section, its languages in `[jccs] languages`, `[rulesets]` and `[files]`, and its rules in
        `[rules]`, `[rule:<name>:...]` and `[override:<glob>]`.

        Parameters
        ----------
        editor : IniEditor
            Editor of the draft text.
        name : str
            Addon name.
        languages : Sequence[str]
            Languages the addon provides.

        Returns
        ----------
        bool
            Whether the addon was enabled (False: nothing changed).
    """
    if not any(requirement_name(item) == name for item in list_items(editor.get(ADDONS_SECTION, ENABLE_KEY))):
        return False
    owned: set[str] = set(languages)
    prefix: str = f"{name}:"
    _drop_items(editor, ADDONS_SECTION, ENABLE_KEY, lambda item: requirement_name(item) != name)
    editor.remove_section(f"{ADDON_SECTION_PREFIX}{name}")
    if editor.get("jccs", "languages") is not None:
        _drop_items(editor, "jccs", "languages", lambda item: item not in owned)
    for language in owned:
        editor.remove_key("rulesets", language)
    parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    try:
        parser.read_string(editor.text())
    except configparser.Error:
        parser = configparser.ConfigParser(interpolation=None)
    if parser.has_section(FILES_SECTION):
        for glob, value in parser.items(FILES_SECTION):
            if value.strip().partition(":")[0] in owned:
                editor.remove_key(FILES_SECTION, glob)
    for section in editor.sections():
        if section.startswith(f"{RULE_SECTION_PREFIX}{prefix}"):
            editor.remove_section(section)
        elif section == "rules" or section.startswith(OVERRIDE_SECTION_PREFIX):
            for key in ("enable", "disable"):
                if editor.get(section, key) is not None:
                    _drop_items(editor, section, key, lambda item: not item.startswith(prefix))
    return True


def toggle_machine_disable(editor: IniEditor, name: str) -> bool:
    """
        Machine disable (ui/08 section 9): add the addon to `[addons] disable` of the global configuration, or remove
        it when it is there. The global configuration never enables an addon (ADD-04).

        Parameters
        ----------
        editor : IniEditor
            Editor of the global draft text.
        name : str
            Addon name.

        Returns
        ----------
        bool
            True when the addon is now disabled on this machine, False when it was enabled again.
    """
    before: str | None = editor.get(ADDONS_SECTION, DISABLE_KEY)
    items: list[str] = list_items(before)
    if name in items:
        _write_list(editor, ADDONS_SECTION, DISABLE_KEY, before, [item for item in items if item != name])
        return False
    _write_list(editor, ADDONS_SECTION, DISABLE_KEY, before, [*items, name])
    return True


def set_addon_settings(editor: IniEditor, name: str, values: Mapping[str, str]) -> None:
    """
        Write the `[addon:<name>]` section from the Settings form (ui/08 section 9): a non-empty value sets its key,
        an empty one removes it (back to the manifest default); the section is created when missing and removed when
        no key is left.

        Parameters
        ----------
        editor : IniEditor
            Editor of the draft text.
        name : str
            Addon name.
        values : Mapping[str, str]
            Raw value by key, "" for the default.

        Returns
        ----------
        None
            Nothing.
    """
    section: str = f"{ADDON_SECTION_PREFIX}{name}"
    for key, value in values.items():
        if value.strip():
            editor.set(section, key, value.strip())
        else:
            editor.remove_key(section, key)
    if editor.has_section(section) and not _section_has_keys(editor.text(), section):
        editor.remove_section(section)


def _section_has_keys(text: str, section: str) -> bool:
    """
        Whether a section of an INI text holds at least one key (comments and blank lines do not count).

        Parameters
        ----------
        text : str
            The text.
        section : str
            Section name.

        Returns
        ----------
        bool
            True when it holds a key.
    """
    parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(text)
    except configparser.Error:
        return True
    return parser.has_section(section) and bool(parser.options(section))


def spec_type(spec: Any) -> str:
    """
        Type of a setting as the Settings form and `jccs addons --show` print it: `int, minimum 1`, `enum: a|b`,
        `list of str`.

        Parameters
        ----------
        spec : ArgumentSpec
            The key.

        Returns
        ----------
        str
            The text.
    """
    kind: str = str(getattr(spec.type, "value", spec.type))
    if spec.choices:
        kind += ": " + "|".join(spec.choices)
    if spec.item_type is not None:
        kind += f" of {getattr(spec.item_type, 'value', spec.item_type)}"
    if spec.minimum is not None:
        kind += f", minimum {spec.minimum:g}"
    if spec.maximum is not None:
        kind += f", maximum {spec.maximum:g}"
    return kind
