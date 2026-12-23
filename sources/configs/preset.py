import difflib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from sources.configs.project import load_config_text
from sources.constants import (
    BUILTIN_PACKAGE,
    BUILTIN_PRESETS_DIRECTORY,
    COMMENT_PREFIXES,
    GLOBAL_PRESETS_DIRECTORY_NAME,
    NO_PRESET,
    PACKAGE_SEPARATOR,
    PRESET_EXTENDS_DEPTH,
    PRESET_FILE_SUFFIX,
    PRESET_KEYS,
    PRESET_NAME_PATTERN,
    MIGRATION_GUIDE,
    MIN_PRESET_SCHEMA_VERSION,
    PRESET_SCHEMA_VERSION,
    PRESET_SECTION_SCHEMAS,
    PRESET_SECTION,
    PROGRAM_VERSION,
)
from sources.enums import PresetSource
from sources.errors.base import JccsError, error_message
from sources.errors.config import ConfigError, PresetError
from sources.errors.usage import UnknownPresetError, ValueConversionError
from sources.rules.arguments import ArgumentSpec
from sources.utils.versions import check_constraint


@dataclass(frozen=True, slots=True)
class AddonPresets:
    """
        Presets shipped by one installed addon (plan 18, section 7.5), found from its manifest only.
        (dataclass)

        Attributes
        ----------
        addon : str
            Addon name: its presets are named `<addon>:<preset>`.
        directory : Path
            Its `presets` package-data directory.
        enable : tuple[str, ...]
            Addons a preset of it enables: the addon, then the addons it requires (recursively).
        settings : tuple[tuple[str, tuple[ArgumentSpec, ...]], ...]
            Keys of the `[addon:<name>]` section of each addon of `enable`, as argument specs.
    """

    addon: str
    directory: Path
    enable: tuple[str, ...] = ()
    settings: tuple[tuple[str, tuple[ArgumentSpec, ...]], ...] = ()


@dataclass(frozen=True, slots=True)
class PresetEntry:
    """
        One `key = value` entry of a preset, kept as written so that it is rendered with its layout.
        (dataclass)

        Attributes
        ----------
        key : str
            The key (lower case, as `jccs.ini` reads it).
        values : tuple[str, ...]
            Text after `=` (may be empty), then the continuation lines, stripped.
        comments : tuple[str, ...]
            Comment lines written directly above the key.
        line : int
            1-based line of the key in its file.
    """

    key: str
    values: tuple[str, ...]
    comments: tuple[str, ...] = ()
    line: int = 0

    @property
    def text(self) -> str:
        """
            Value as `jccs.ini` reads it: the lines joined with newlines, without empty lines.

            Returns
            ----------
            str
                The value ("" when empty).
        """
        return "\n".join(value for value in self.values if value)


@dataclass(frozen=True, slots=True)
class PresetSection:
    """
        One section of a preset.
        (dataclass)

        Attributes
        ----------
        name : str
            Section name (`jccs`, `rule:C-O4`, `override:tests/**`...).
        comments : tuple[str, ...]
            Comment lines written directly above the header.
        entries : Mapping[str, PresetEntry]
            Entries by key, in file order.
        line : int
            1-based line of the header in its file.
    """

    name: str
    comments: tuple[str, ...] = ()
    entries: Mapping[str, PresetEntry] = field(default_factory=lambda: MappingProxyType({}))
    line: int = 0


@dataclass(frozen=True, slots=True)
class Preset:
    """
        A loaded preset (plan 16, section 2): its description and the `jccs.ini` sections it sets, with the
        sections of the presets it extends merged under it.
        (dataclass)

        Attributes
        ----------
        name : str
            Name of the preset.
        description : str
            What it is for (may hold several lines).
        source : PresetSource
            Where it was found.
        path : Path
            Its file.
        chain : tuple[str, ...]
            Names of the presets applied, the deepest base first and this preset last.
        min_jccs_version : str
            Oldest JCCS version able to use it ("" for any).
        sections : Mapping[str, PresetSection]
            Sections copied into `jccs.ini` (every section but `[preset]`), merged with its bases.
        addons : tuple[str, ...]
            Addons writing it enables (`[addons] enable`): the addon of every addon preset of the chain and the
            addons they require (plan 18, section 7.5); empty for a vanilla chain.
        addon_settings : tuple[tuple[str, tuple[ArgumentSpec, ...]], ...]
            Keys of the `[addon:<name>]` section of each addon of `addons`, written as commented blocks.
    """

    name: str
    description: str
    source: PresetSource
    path: Path
    chain: tuple[str, ...]
    min_jccs_version: str = ""
    sections: Mapping[str, PresetSection] = field(default_factory=lambda: MappingProxyType({}))
    addons: tuple[str, ...] = ()
    addon_settings: tuple[tuple[str, tuple[ArgumentSpec, ...]], ...] = ()

    @property
    def summary(self) -> str:
        """
            First line of the description.

            Returns
            ----------
            str
                The line ("" without description).
        """
        return self.description.split("\n", 1)[0]

    @property
    def rulesets(self) -> dict[str, str]:
        """
            Ruleset of each language the preset selects (its `[rulesets]` section, plan 22, SET-10).

            Returns
            ----------
            dict[str, str]
                Set as written, by language (empty when the preset selects none).
        """
        section: PresetSection | None = self.sections.get("rulesets")
        if section is None:
            return {}
        return {key: entry.text for key, entry in section.entries.items() if entry.text}


@dataclass(frozen=True, slots=True)
class PresetListing:
    """
        One preset found by `available_presets`, loaded or not.
        (dataclass)

        Attributes
        ----------
        name : str
            Name (the file name without `.ini`).
        source : PresetSource
            Where it was found.
        path : Path
            Its file.
        preset : Preset | None
            The loaded preset, or None when it is invalid.
        error : str
            Why it is invalid ("" when valid).
        addon : str
            Addon that ships it ("" for a vanilla preset).
    """

    name: str
    source: PresetSource
    path: Path
    preset: Preset | None = None
    error: str = ""
    addon: str = ""

    @property
    def source_label(self) -> str:
        """
            Source as `jccs init --list-presets` prints it: `built-in`, `global`, or `addon:<name>`.

            Returns
            ----------
            str
                The label.
        """
        return f"{self.source.value}{PACKAGE_SEPARATOR}{self.addon}" if self.addon else self.source.value


def parse_preset_text(text: str, path: str) -> dict[str, PresetSection]:
    """
        Read the sections, entries and comments of a preset. The dialect is the one of `jccs.ini` (keys followed by
        `=` or `:`, values continued on indented lines, full-line comments); values are only split here, they are
        validated by `load_config_text`.

        Parameters
        ----------
        text : str
            Content of the preset file.
        path : str
            File name used in messages.

        Returns
        ----------
        dict[str, PresetSection]
            Sections by name, in file order.

        Raises
        ----------
        PresetError
            A line is outside any section, a section or a key is repeated, or a line is neither a section, a key,
            a value line nor a comment.
    """
    sections: dict[str, PresetSection] = {}
    current: str | None = None
    entries: dict[str, PresetEntry] = {}
    comments: list[str] = []
    key: str | None = None
    values: list[str] = []
    key_line: int = 0
    key_comments: tuple[str, ...] = ()
    header_comments: tuple[str, ...] = ()
    header_line: int = 0

    def close_entry() -> None:
        """
            Store the entry being read, if any.

            Returns
            ----------
            None
                Nothing.
        """
        nonlocal key, values
        if key is not None:
            entries[key] = PresetEntry(key, tuple(values), key_comments, key_line)
        key = None
        values = []

    def close_section() -> None:
        """
            Store the section being read, if any.

            Returns
            ----------
            None
                Nothing.
        """
        nonlocal entries
        close_entry()
        if current is not None:
            sections[current] = PresetSection(current, header_comments, MappingProxyType(dict(entries)), header_line)
        entries = {}

    for number, raw in enumerate(text.lstrip("﻿").splitlines(), start=1):
        stripped: str = raw.strip()
        indented: bool = raw[:1] in (" ", "\t")
        if not stripped:
            comments = []
            continue
        if stripped.startswith(COMMENT_PREFIXES):
            if not indented:
                comments.append(stripped)
            continue
        if indented:
            if key is None:
                raise PresetError("Indented line outside of a value.", "Remove the indentation or put it under a key.", path=path, line=number)
            values.append(stripped)
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            close_section()
            name: str = stripped[1:-1].strip()
            if not name:
                raise PresetError("Empty section name.", path=path, line=number)
            if name in sections:
                raise PresetError(f"Duplicate section [{name}].", path=path, line=number)
            current, header_comments, header_line = name, tuple(comments), number
            comments = []
            continue
        positions: list[int] = [index for index in (stripped.find("="), stripped.find(":")) if index > 0]
        if not positions:
            raise PresetError(f"Invalid line '{stripped}'.", "Expected '[section]', 'key = value' or a comment.", path=path, line=number)
        if current is None:
            raise PresetError(f"Key line '{stripped}' outside of any section.", "Start the file with [preset].", path=path, line=number)
        close_entry()
        split: int = min(positions)
        name = stripped[:split].strip().lower()
        if name in entries:
            raise PresetError(f"Duplicate key '{name}' in [{current}].", path=path, line=number)
        key, key_line, key_comments = name, number, tuple(comments)
        values = [stripped[split + 1:].strip()]
        comments = []
    close_section()
    return sections


def _meta_value(section: PresetSection, spec: ArgumentSpec, path: str) -> object:
    """
        Typed value of a `[preset]` key, or its default.

        Parameters
        ----------
        section : PresetSection
            The `[preset]` section.
        spec : ArgumentSpec
            The key.
        path : str
            Preset file, for messages.

        Returns
        ----------
        object
            The value.

        Raises
        ----------
        PresetError
            The value does not match the type of the key.
    """
    entry: PresetEntry | None = section.entries.get(spec.name)
    if entry is None or not entry.text:
        return spec.default
    try:
        return spec.coerce(entry.text)
    except ValueConversionError as error:
        raise PresetError(f"Invalid value '{error.raw}' for '{spec.name}' in [{PRESET_SECTION}]: {error.reason}.", path=path, line=entry.line) from None


def is_preset_path(value: str) -> bool:
    """
        Whether a `--preset` or `extends` value names a file rather than a preset.

        Parameters
        ----------
        value : str
            The value.

        Returns
        ----------
        bool
            True when it holds a `/` or ends with `.ini`.
    """
    return "/" in value or value.endswith(PRESET_FILE_SUFFIX)


def global_presets_directory(global_directory: Path | None) -> Path | None:
    """
        Folder of the presets written by the user.

        Parameters
        ----------
        global_directory : Path | None
            Global directory, or None without one.

        Returns
        ----------
        Path | None
            `<global>/presets`, or None.
    """
    return global_directory / GLOBAL_PRESETS_DIRECTORY_NAME if global_directory is not None else None


def find_preset(value: str, global_directory: Path | None, relative_to: Path, addons: Sequence[AddonPresets] = ()) -> tuple[Path, PresetSource] | None:
    """
        File of a preset (plan 16, section 2.4): a path (relative to `relative_to`), else a built-in preset, else a
        preset of the global directory. A global preset never shadows a built-in one. `<addon>:<preset>` names a
        preset of an installed addon, `jccs:<preset>` a vanilla one (plan 18, section 7.5).

        Parameters
        ----------
        value : str
            Name or path.
        global_directory : Path | None
            Global directory, or None.
        relative_to : Path
            Directory a relative path starts from.
        addons : Sequence[AddonPresets]
            Presets of the installed addons.

        Returns
        ----------
        tuple[Path, PresetSource] | None
            The file and where it was found, or None when nothing matches.
    """
    if is_preset_path(value):
        path: Path = (relative_to / Path(value).expanduser()).resolve()
        return (path, PresetSource.FILE) if path.is_file() else None
    package, separator, bare = value.partition(PACKAGE_SEPARATOR)
    if separator and package != BUILTIN_PACKAGE:
        owner: AddonPresets | None = next((item for item in addons if item.addon == package), None)
        if owner is None or not PRESET_NAME_PATTERN.fullmatch(bare) or not (owner.directory / f"{bare}{PRESET_FILE_SUFFIX}").is_file():
            return None
        return owner.directory / f"{bare}{PRESET_FILE_SUFFIX}", PresetSource.ADDON
    value = bare if separator else value
    if not PRESET_NAME_PATTERN.fullmatch(value):
        return None
    builtin: Path = BUILTIN_PRESETS_DIRECTORY / f"{value}{PRESET_FILE_SUFFIX}"
    if builtin.is_file():
        return builtin, PresetSource.BUILTIN
    folder: Path | None = global_presets_directory(global_directory)
    if folder is not None and (folder / f"{value}{PRESET_FILE_SUFFIX}").is_file():
        return folder / f"{value}{PRESET_FILE_SUFFIX}", PresetSource.GLOBAL
    return None


def _merge(base: Mapping[str, PresetSection], child: Mapping[str, PresetSection]) -> dict[str, PresetSection]:
    """
        Sections of a preset over the sections of its base: per key, the child wins; comments of the child replace
        the ones of the base when it has some.

        Parameters
        ----------
        base : Mapping[str, PresetSection]
            Sections of the base.
        child : Mapping[str, PresetSection]
            Sections of the preset.

        Returns
        ----------
        dict[str, PresetSection]
            The merged sections, base order first.
    """
    merged: dict[str, PresetSection] = dict(base)
    for name, section in child.items():
        below: PresetSection | None = merged.get(name)
        if below is None:
            merged[name] = section
            continue
        entries: dict[str, PresetEntry] = dict(below.entries)
        for key, entry in section.entries.items():
            entries[key] = entry if entry.comments or key not in entries else PresetEntry(key, entry.values, entries[key].comments, entry.line)
        merged[name] = PresetSection(name, section.comments or below.comments, MappingProxyType(entries), section.line)
    return merged


def _owner(path: Path, addons: Sequence[AddonPresets]) -> AddonPresets | None:
    """
        Addon whose presets directory holds a preset file.

        Parameters
        ----------
        path : Path
            The preset file.
        addons : Sequence[AddonPresets]
            Presets of the installed addons.

        Returns
        ----------
        AddonPresets | None
            The addon, or None.
    """
    return next((item for item in addons if item.directory == path.parent), None)


def _with_addons(text: str, section: PresetSection | None, enabled: tuple[str, ...]) -> str:
    """
        Text of a preset of an addon as it is validated: its `[addons] enable` holds the addons that writing it
        enables, so that its `[addon:<name>]` sections are accepted. The lines of the file keep their numbers, except
        after an `[addons]` section that has no `enable` key (one line is added under its header).

        Parameters
        ----------
        text : str
            The preset file.
        section : PresetSection | None
            Its `[addons]` section, or None.
        enabled : tuple[str, ...]
            Addons the preset enables (none for a vanilla preset: the text is returned as is).

        Returns
        ----------
        str
            The text to validate.
    """
    if not enabled:
        return text
    if section is None:
        return text + "\n[addons]\nenable = " + ", ".join(enabled) + "\n"
    lines: list[str] = text.split("\n")
    entry: PresetEntry | None = section.entries.get("enable")
    if entry is None:
        lines.insert(section.line, "enable = " + ", ".join(enabled))
        return "\n".join(lines)
    items: list[str] = [item.strip() for value in entry.values for item in value.split(",") if item.strip()]
    lines[entry.line - 1] = "enable = " + ", ".join((*items, *enabled))
    for index in range(entry.line, entry.line - 1 + len(entry.values)):
        lines[index] = ""
    return "\n".join(lines)


def load_preset_file(path: Path, source: PresetSource, global_directory: Path | None, seen: tuple[Path, ...] = (),
                     addons: Sequence[AddonPresets] = ()) -> Preset:
    """
        Load and validate a preset file and the presets it extends (plan 16, section 2.1). A preset of an addon is
        named `<addon>:<preset>` and enables its addon (plan 18, section 7.5).

        Parameters
        ----------
        path : Path
            The preset file.
        source : PresetSource
            Where it was found.
        global_directory : Path | None
            Global directory, for `extends` by name.
        seen : tuple[Path, ...]
            Files of the presets that extend this one (cycle detection).
        addons : Sequence[AddonPresets]
            Presets of the installed addons (`extends = <addon>:<preset>`, and the addon of an addon preset).

        Returns
        ----------
        Preset
            The preset.

        Raises
        ----------
        PresetError
            The file cannot be read, its `[preset]` section is invalid, its `extends` chain is broken, or its
            content is not valid `jccs.ini` content.
    """
    text_path: str = str(path)
    if path in seen:
        raise PresetError("The extends chain loops back to this preset.", "Remove one of the extends keys.", path=text_path)
    if len(seen) >= PRESET_EXTENDS_DEPTH:
        raise PresetError(f"The extends chain is longer than {PRESET_EXTENDS_DEPTH} presets.", path=text_path)
    try:
        text: str = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise PresetError(f"Cannot read the preset: {getattr(error, 'strerror', None) or error}.", path=text_path) from None
    sections: dict[str, PresetSection] = parse_preset_text(text, text_path)
    meta: PresetSection | None = sections.pop(PRESET_SECTION, None)
    if meta is None:
        raise PresetError(f"No [{PRESET_SECTION}] section.", "A preset starts with [preset] and its name and description keys.", path=text_path)
    known: list[str] = [spec.name for spec in PRESET_KEYS]
    for key, entry in meta.entries.items():
        if key not in known:
            close: list[str] = difflib.get_close_matches(key, known, n=1)
            raise PresetError(f"Unknown key '{key}' in [{PRESET_SECTION}].", f"Did you mean '{close[0]}'?" if close else "Keys: " + ", ".join(known) + ".", path=text_path, line=entry.line)
    values: dict[str, object] = {spec.name: _meta_value(meta, spec, text_path) for spec in PRESET_KEYS}
    name: str = str(values["name"])
    if not name:
        raise PresetError(f"[{PRESET_SECTION}] has no name.", f"Add: name = {path.stem}", path=text_path, line=meta.line)
    if not PRESET_NAME_PATTERN.fullmatch(name) or name == NO_PRESET:
        raise PresetError(f"Invalid preset name '{name}'.", f"Use lower-case letters, digits, '-' and '_' ('{NO_PRESET}' is reserved).", path=text_path, line=meta.entries["name"].line)
    if source is not PresetSource.FILE and name != path.stem:
        raise PresetError(f"The preset is named '{name}' but its file is '{path.name}'.", f"Rename the file to {name}{PRESET_FILE_SUFFIX} or set name = {path.stem}.", path=text_path, line=meta.entries["name"].line)
    if not values["description"]:
        raise PresetError(f"[{PRESET_SECTION}] has no description.", "Add a description line: it is shown by jccs init --list-presets and the wizard.", path=text_path, line=meta.line)
    schema: int = int(values["schema"])  # type: ignore[call-overload]
    if schema > PRESET_SCHEMA_VERSION:
        raise PresetError(f"This preset uses the preset format {schema}; JCCS {PROGRAM_VERSION} reads up to {PRESET_SCHEMA_VERSION}.", "Update JCCS.", path=text_path)
    if schema < MIN_PRESET_SCHEMA_VERSION:
        raise PresetError(
            f"preset schema {schema} is from JCCS 2.x; JCCS 3.0.0 and later need preset schema {MIN_PRESET_SCHEMA_VERSION}.",
            f"Rule IDs are qualified since 3.0.0. See the migration guide: {MIGRATION_GUIDE}", path=text_path,
            line=meta.entries["schema"].line if "schema" in meta.entries else meta.line,
        )
    for section_name, needed in PRESET_SECTION_SCHEMAS.items():
        if section_name in sections and schema < needed:
            raise PresetError(f"[{section_name}] needs the preset schema {needed} (this preset declares schema = {schema}).", f"Set schema = {needed} in [preset].",
                              path=text_path, line=sections[section_name].line)
    minimum: str = str(values["min_jccs_version"])
    if minimum:
        try:
            compatible: bool = check_constraint(f">={minimum}", PROGRAM_VERSION)
        except ValueError:
            raise PresetError(f"Invalid min_jccs_version '{minimum}': expected a version such as 3.9 or 3.9.1.", path=text_path, line=meta.entries["min_jccs_version"].line) from None
        if not compatible:
            raise PresetError(f"This preset needs JCCS {minimum} or newer (running {PROGRAM_VERSION}).", "Update JCCS.", path=text_path)
    owner: AddonPresets | None = _owner(path, addons) if source is PresetSource.ADDON else None
    enabled: tuple[str, ...] = owner.enable if owner is not None else ()
    settings: tuple[tuple[str, tuple[ArgumentSpec, ...]], ...] = owner.settings if owner is not None else ()
    checked: str = _with_addons(text, sections.get("addons"), enabled)
    try:
        load_config_text(checked, text_path, path.parent, ignored_sections=(PRESET_SECTION,))
    except ConfigError as error:
        raise PresetError(bare_message(error, text_path), error.hint, path=text_path, line=error.line) from None
    if owner is not None:
        name = f"{owner.addon}{PACKAGE_SEPARATOR}{name}"
    chain: tuple[str, ...] = (name,)
    base_name: str = str(values["extends"])
    if base_name:
        found: tuple[Path, PresetSource] | None = find_preset(base_name, global_directory, path.parent, addons)
        if found is None:
            raise PresetError(f"Unknown preset '{base_name}' in extends.", "Give a preset name (jccs init --list-presets) or a path to a preset file.", path=text_path, line=meta.entries["extends"].line)
        base: Preset = load_preset_file(found[0], found[1], global_directory, (*seen, path), addons)
        sections = _merge(base.sections, sections)
        chain = (*base.chain, name)
        minimum = minimum or base.min_jccs_version
        enabled = tuple(dict.fromkeys((*base.addons, *enabled)))
        known: set[str] = {addon for addon, _ in base.addon_settings}
        settings = (*base.addon_settings, *(item for item in settings if item[0] not in known))
    return Preset(name, str(values["description"]), source, path, chain, minimum, MappingProxyType(sections), enabled, settings)


def bare_message(error: JccsError, path: str) -> str:
    """
        Message of a configuration error without the location prefix that `ConfigError` adds (it is added again
        by the PresetError that wraps it).

        Parameters
        ----------
        error : JccsError
            The error.
        path : str
            File named in the prefix.

        Returns
        ----------
        str
            The message.
    """
    message: str = error_message(error)
    line: int | None = getattr(error, "line", None)
    for prefix in (f"{path}:{line}: ", f"{path}: "):
        if message.startswith(prefix):
            return message[len(prefix):]
    return message


def load_preset(value: str, global_directory: Path | None, cwd: Path, addons: Sequence[AddonPresets] = ()) -> Preset:
    """
        Load the preset named by `--preset` or a wizard answer: a name (`<addon>:<preset>` for a preset of an
        addon) or a path.

        Parameters
        ----------
        value : str
            Name or path.
        global_directory : Path | None
            Global directory, or None.
        cwd : Path
            Directory a relative path starts from.
        addons : Sequence[AddonPresets]
            Presets of the installed addons.

        Returns
        ----------
        Preset
            The preset.

        Raises
        ----------
        UnknownPresetError
            No preset has this name and no file has this path.
        PresetError
            The preset is invalid.
    """
    found: tuple[Path, PresetSource] | None = find_preset(value, global_directory, cwd, addons)
    if found is None:
        names: list[str] = [listing.name for listing in available_presets(global_directory, addons)]
        raise UnknownPresetError(value, difflib.get_close_matches(value, names, n=3), is_preset_path(value))
    return load_preset_file(found[0], found[1], global_directory, addons=addons)


def available_presets(global_directory: Path | None, addons: Sequence[AddonPresets] = ()) -> list[PresetListing]:
    """
        Every preset that `--preset <name>` can name: the built-in ones, then the ones of the global directory, then
        the ones of the installed addons (`<addon>:<preset>`, plan 18 section 11.7), each loaded (an invalid one is
        listed with its error). A global preset that has the name of a built-in one is listed as invalid: the
        built-in one wins.

        Parameters
        ----------
        global_directory : Path | None
            Global directory, or None.
        addons : Sequence[AddonPresets]
            Presets of the installed addons.

        Returns
        ----------
        list[PresetListing]
            The presets, sorted by name within each source.
    """
    listings: list[PresetListing] = []
    builtin_names: set[str] = set()
    folders: list[tuple[Path | None, PresetSource]] = [(BUILTIN_PRESETS_DIRECTORY, PresetSource.BUILTIN), (global_presets_directory(global_directory), PresetSource.GLOBAL)]
    for folder, source in folders:
        if folder is None or not folder.is_dir():
            continue
        for path in sorted(folder.glob(f"*{PRESET_FILE_SUFFIX}")):
            if not path.is_file():
                continue
            if source is PresetSource.GLOBAL and path.stem in builtin_names:
                listings.append(PresetListing(path.stem, source, path, error=f"has the name of a built-in preset, which wins; rename {path.name}"))
                continue
            if source is PresetSource.BUILTIN:
                builtin_names.add(path.stem)
            if not PRESET_NAME_PATTERN.fullmatch(path.stem) or path.stem == NO_PRESET:
                listings.append(PresetListing(path.stem, source, path, error="invalid file name (lower-case letters, digits, '-' and '_')"))
                continue
            try:
                listings.append(PresetListing(path.stem, source, path, load_preset_file(path, source, global_directory, addons=addons)))
            except JccsError as error:
                listings.append(PresetListing(path.stem, source, path, error=error_message(error).splitlines()[0]))
    for owner in sorted(addons, key=lambda item: item.addon):
        for path in sorted(owner.directory.glob(f"*{PRESET_FILE_SUFFIX}")) if owner.directory.is_dir() else ():
            if not path.is_file():
                continue
            name: str = f"{owner.addon}{PACKAGE_SEPARATOR}{path.stem}"
            if not PRESET_NAME_PATTERN.fullmatch(path.stem) or path.stem == NO_PRESET:
                listings.append(PresetListing(name, PresetSource.ADDON, path, error="invalid file name (lower-case letters, digits, '-' and '_')", addon=owner.addon))
                continue
            try:
                listings.append(PresetListing(name, PresetSource.ADDON, path, load_preset_file(path, PresetSource.ADDON, global_directory, addons=addons), addon=owner.addon))
            except JccsError as error:
                listings.append(PresetListing(name, PresetSource.ADDON, path, error=error_message(error).splitlines()[0], addon=owner.addon))
    return listings
