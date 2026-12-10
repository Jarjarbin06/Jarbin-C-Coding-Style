import difflib
import re
import string
from collections.abc import Iterable, Mapping
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any

from sources.configs.ini import IniDocument, IniEntry, IniSection, parse_ini
from sources.constants import (
    ARGUMENT_NAME_PATTERN,
    BUILTIN_PACKAGE,
    FIX_KINDS,
    IDENTIFIER_PATTERN,
    PROJECT_PACKAGE,
    RESERVED_KINDS,
    RULE_KEY_SCHEMAS,
    RULE_SCHEMA_VERSION,
    RULE_SECTION_SCHEMAS,
    STANDARD_PLACEHOLDERS,
    SUPPORTED_RULE_SCHEMAS,
)
from sources.enums import (
    ArgumentType,
    BananaSupport,
    CodeContext,
    Detection,
    ExampleKind,
    FileKind,
    FixApplicability,
    NodeKind,
    ReportMode,
    RuleStatus,
    SeverityLevel,
    StorageFilter,
)
from sources.errors.config import RuleDefinitionError
from sources.errors.usage import ValueConversionError
from sources.rules.arguments import ArgumentSpec, adapt_reference_value, types_compatible
from sources.rules.definition import (
    CheckDefinition,
    EpitechInfo,
    ExampleDefinition,
    ExampleFile,
    ExpectedFinding,
    ParameterValue,
    RuleDefinition,
    Selection,
)
from sources.rules.primitives.base import Primitive
from sources.rules.primitives.registry import PRIMITIVES
from sources.rules.rulesets import PACKAGE_SEPARATOR, StandardInfo, read_standard


# Value meaning "every file kind" in `applies_to`.
ANY_FILE_KIND: str = "any"

# Keys of the `[rule]` section.
RULE_KEYS: frozenset[str] = frozenset({
    "schema", "id", "code", "title", "summary", "rationale", "advice", "applies_to", "severity", "detection", "status",
    "since", "deprecated_by", "aliases", "tags", "docs_url", "suppressible", "requires_jccs", "supersedes",
    "conflicts_with", "rulesets",
})

# Keys of the `[epitech]` section.
EPITECH_KEYS: frozenset[str] = frozenset({"ref", "version", "banana", "manual_part"})

# Keys of an `[argument:*]` section.
ARGUMENT_KEYS: frozenset[str] = frozenset({"type", "default", "min", "max", "choices", "item_type", "description"})

# Keys every `[check:*]` section accepts, whatever its primitive.
CHECK_GENERIC_KEYS: frozenset[str] = frozenset({
    "kind", "entry", "description", "severity", "detection", "applies_to", "target", "report", "message", "fix", "fix.kind",
})

# Prefix of the selection keys of a check.
WHERE_PREFIX: str = "where."

# `where.*` keys known by the engine (each primitive accepts a subset).
WHERE_KEYS: frozenset[str] = frozenset({"file_kind", "context", "not_context", "node", "name", "storage"})

# Keys of an `[example:*]` section.
EXAMPLE_KEYS: frozenset[str] = frozenset({"kind", "description", "expect"})

# Keys of an `[example:*:file:*]` section.
EXAMPLE_FILE_KEYS: frozenset[str] = frozenset({"code", "fixture", "final_newline"})

# Argument types that may have an empty default (empty collection or empty text).
EMPTY_DEFAULT_TYPES: frozenset[ArgumentType] = frozenset({ArgumentType.LIST, ArgumentType.WORD_SET, ArgumentType.STR})

# Prefix of a parameter value that references an argument.
REFERENCE_PREFIX: str = "@"


def _suggest(word: str, candidates: Iterable[str]) -> str | None:
    """
        "Did you mean" hint for an unknown key.

        Parameters
        ----------
        word : str
            The unknown word.
        candidates : Iterable[str]
            Known words.

        Returns
        ----------
        str | None
            The hint, or None.
    """
    matches: list[str] = difflib.get_close_matches(word, sorted(candidates), n=1)
    return f"Did you mean '{matches[0]}'?" if matches else None


def bind_parameters(primitive: Primitive, check: CheckDefinition, argument_values: Mapping[str, Any]) -> dict[str, Any]:
    """
        Compute the parameter values a primitive receives: literals, `@argument` references resolved with the
        effective argument values, and primitive defaults for missing keys.

        Parameters
        ----------
        primitive : Primitive
            The primitive of the check.
        check : CheckDefinition
            The check.
        argument_values : Mapping[str, Any]
            Effective value of every argument of the rule.

        Returns
        ----------
        dict[str, Any]
            Parameter values by key.

        Raises
        ----------
        ValueError
            The primitive rejects the combination of values.
    """
    values: dict[str, Any] = {}
    for spec in primitive.parameters:
        parameter: ParameterValue | None = check.parameters.get(spec.name)
        if parameter is None:
            values[spec.name] = spec.default
        elif parameter.reference is not None:
            values[spec.name] = adapt_reference_value(spec, argument_values[parameter.reference])
        else:
            values[spec.name] = parameter.value
    primitive.validate(values, check)
    return values


class RuleFileReader:
    """
        Read and validate one rule file (schema 2 or 3) into a RuleDefinition.

        Attributes
        ----------
        path : Path
            The rule file.
        display : str
            Path shown in error messages.
        document : IniDocument
            The parsed file.
    """

    def __init__(self, path: Path, text: str, display: str) -> None:
        """
            Parse the file.

            Parameters
            ----------
            path : Path
                The rule file.
            text : str
                Its content.
            display : str
                Path shown in error messages.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            IniSyntaxError
                The file breaks the INI dialect.
        """
        self.path: Path = path
        self.display: str = display
        self.document: IniDocument = parse_ini(text, display)

    def _error(self, message: str, line: int | None, hint: str | None = None) -> RuleDefinitionError:
        """
            Build a located rule error.

            Parameters
            ----------
            message : str
                Description of the problem.
            line : int | None
                Line of the problem.
            hint : str | None
                Optional suggestion.

            Returns
            ----------
            RuleDefinitionError
                The error (to raise).
        """
        return RuleDefinitionError(message, hint, path=self.display, line=line)

    def _check_keys(self, section: IniSection, allowed: Iterable[str]) -> None:
        """
            Reject unknown keys of a section.

            Parameters
            ----------
            section : IniSection
                The section.
            allowed : Iterable[str]
                Accepted keys.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            RuleDefinitionError
                A key is unknown.
        """
        known: set[str] = set(allowed)
        for key, entry in section.entries.items():
            if key not in known:
                raise self._error(f"Unknown key '{key}' in [{section.name}].", entry.line, _suggest(key, known))

    def _enum[E](self, section: IniSection, key: str, enum: type[E], default: E | None) -> E | None:
        """
            Read an enumerated value.

            Parameters
            ----------
            section : IniSection
                The section.
            key : str
                The key.
            enum : type[E]
                Enumeration of accepted values.
            default : E | None
                Value when the key is absent or empty.

            Returns
            ----------
            E | None
                The value.

            Raises
            ----------
            RuleDefinitionError
                The value is not accepted.
        """
        text: str | None = section.text(key)
        if text is None:
            return default
        try:
            return enum(text)  # type: ignore[call-arg]
        except ValueError:
            choices: str = ", ".join(str(member.value) for member in enum)  # type: ignore[attr-defined]
            raise self._error(f"Invalid {key} '{text}'.", section.entries[key].line, f"Expected one of: {choices}.") from None

    def _bool(self, section: IniSection, key: str, default: bool) -> bool:
        """
            Read a boolean (`true` / `false`).

            Parameters
            ----------
            section : IniSection
                The section.
            key : str
                The key.
            default : bool
                Value when the key is absent or empty.

            Returns
            ----------
            bool
                The value.

            Raises
            ----------
            RuleDefinitionError
                The value is not a boolean.
        """
        text: str | None = section.text(key)
        if text is None:
            return default
        if text not in ("true", "false"):
            raise self._error(f"Invalid {key} '{text}'.", section.entries[key].line, "Expected 'true' or 'false'.")
        return text == "true"

    def _list(self, section: IniSection, key: str) -> tuple[str, ...]:
        """
            Read a comma-separated or multi-line list of words.

            Parameters
            ----------
            section : IniSection
                The section.
            key : str
                The key.

            Returns
            ----------
            tuple[str, ...]
                The items.
        """
        text: str | None = section.text(key)
        if text is None:
            return ()
        separator: str = "\n" if "\n" in text else ","
        return tuple(item.strip() for item in text.split(separator) if item.strip())

    def _file_kinds(self, section: IniSection, key: str) -> frozenset[FileKind] | None:
        """
            Read an `applies_to` / `where.file_kind` value.

            Parameters
            ----------
            section : IniSection
                The section.
            key : str
                The key.

            Returns
            ----------
            frozenset[FileKind] | None
                The kinds, or None when absent.

            Raises
            ----------
            RuleDefinitionError
                A kind is unknown.
        """
        items: tuple[str, ...] = self._list(section, key)
        if not items:
            return None
        if ANY_FILE_KIND in items:
            return frozenset(FileKind)
        kinds: set[FileKind] = set()
        for item in items:
            try:
                kinds.add(FileKind(item))
            except ValueError:
                raise self._error(f"Unknown file kind '{item}' in {key}.", section.entries[key].line, "Expected c, h, make, other or any.") from None
        return frozenset(kinds)

    # ------------------------------------------------------------------
    # Sections
    # ------------------------------------------------------------------

    def _read_arguments(self) -> dict[str, ArgumentSpec]:
        """
            Read every `[argument:<name>]` section.

            Returns
            ----------
            dict[str, ArgumentSpec]
                Arguments by name.

            Raises
            ----------
            RuleDefinitionError
                An argument is invalid.
        """
        arguments: dict[str, ArgumentSpec] = {}
        for name, section in self.document.sections.items():
            if not name.startswith("argument:"):
                continue
            argument: str = name[len("argument:"):]
            if not ARGUMENT_NAME_PATTERN.fullmatch(argument):
                raise self._error(f"Invalid argument name '{argument}'.", section.line, "Use snake_case.")
            self._check_keys(section, ARGUMENT_KEYS)
            kind: ArgumentType | None = self._enum(section, "type", ArgumentType, None)
            if kind is None:
                raise self._error(f"Argument '{argument}' has no type.", section.line)
            item_type: ArgumentType | None = self._enum(section, "item_type", ArgumentType, None)
            bounds: dict[str, float | None] = {}
            for bound in ("min", "max"):
                text: str | None = section.text(bound)
                try:
                    bounds[bound] = float(text) if text is not None else None
                except ValueError:
                    raise self._error(f"Invalid {bound} '{text}' for argument '{argument}'.", section.entries[bound].line) from None
            spec: ArgumentSpec = ArgumentSpec(
                name=argument,
                type=kind,
                minimum=bounds["min"],
                maximum=bounds["max"],
                choices=self._list(section, "choices"),
                item_type=item_type,
                description=section.text("description") or "",
            )
            if kind is ArgumentType.ENUM and not spec.choices:
                raise self._error(f"Enum argument '{argument}' has no choices.", section.line)
            default_entry: IniEntry | None = section.get("default")
            default: Any
            if default_entry is None or default_entry.is_empty:
                if kind not in EMPTY_DEFAULT_TYPES:
                    raise self._error(f"Argument '{argument}' has no default value.", section.line)
                default = spec.coerce("", self.path.parent)
            else:
                try:
                    default = spec.coerce(default_entry.value, self.path.parent)
                except ValueConversionError as error:
                    raise self._error(f"Invalid default '{error.raw}' for argument '{argument}': {error.reason}.", default_entry.line) from None
            arguments[argument] = ArgumentSpec(
                spec.name, spec.type, default, spec.minimum, spec.maximum, spec.choices, spec.item_type, spec.description,
            )
        return arguments

    def _read_selection(self, section: IniSection, primitive: Primitive, check_id: str) -> Selection:
        """
            Read the `target` and `where.*` keys of a check.

            Parameters
            ----------
            section : IniSection
                The `[check:*]` section.
            primitive : Primitive
                Its primitive.
            check_id : str
                Check identifier.

            Returns
            ----------
            Selection
                The selection.

            Raises
            ----------
            RuleDefinitionError
                A key is not supported by the primitive or has an invalid value.
        """
        target: str | None = section.text("target")
        if target is not None and target not in primitive.targets:
            hint: str = f"Expected one of: {', '.join(primitive.targets)}." if primitive.targets else f"{primitive.kind} takes no target."
            raise self._error(f"Invalid target '{target}' for check '{check_id}'.", section.entries["target"].line, hint)
        values: dict[str, Any] = {}
        for key, entry in section.entries.items():
            if not key.startswith(WHERE_PREFIX) or entry.is_empty:
                continue
            where: str = key[len(WHERE_PREFIX):]
            if where not in WHERE_KEYS:
                raise self._error(f"Unknown key '{key}' in [{section.name}].", entry.line, _suggest(where, WHERE_KEYS))
            if where != "file_kind" and where not in primitive.where_keys:
                raise self._error(f"'{key}' is not supported by {primitive.kind}.", entry.line)
            try:
                match where:
                    case "file_kind":
                        values["file_kinds"] = self._file_kinds(section, key)
                    case "context" | "not_context":
                        values["contexts" if where == "context" else "not_contexts"] = frozenset(CodeContext(item) for item in self._list(section, key))
                    case "node":
                        values["nodes"] = frozenset(NodeKind(item) for item in self._list(section, key))
                    case "name":
                        values["name"] = re.compile(entry.value)
                    case "storage":
                        values["storage"] = StorageFilter(entry.value)
            except (ValueError, re.error) as error:
                raise self._error(f"Invalid value for '{key}': {error}.", entry.line) from None
        return Selection(target=target, **values)

    def _read_parameters(self, section: IniSection, primitive: Primitive, arguments: Mapping[str, ArgumentSpec]) -> dict[str, ParameterValue]:
        """
            Read the primitive-specific keys of a check, coercing literals and checking `@argument` references.

            Parameters
            ----------
            section : IniSection
                The `[check:*]` section.
            primitive : Primitive
                Its primitive.
            arguments : Mapping[str, ArgumentSpec]
                Arguments of the rule.

            Returns
            ----------
            dict[str, ParameterValue]
                Parameters by key.

            Raises
            ----------
            RuleDefinitionError
                A key is unknown, a value is invalid, a reference is unknown or of an incompatible type, or a
                required parameter is missing.
        """
        parameters: dict[str, ParameterValue] = {}
        known: set[str] = {spec.name for spec in primitive.parameters}
        for key, entry in section.entries.items():
            if key in CHECK_GENERIC_KEYS or key.startswith(WHERE_PREFIX):
                continue
            spec: ArgumentSpec | None = primitive.parameter(key)
            if spec is None:
                raise self._error(f"Unknown key '{key}' for {primitive.kind} in [{section.name}].", entry.line, _suggest(key, known | CHECK_GENERIC_KEYS))
            if entry.is_empty:
                continue
            raw: str = entry.value
            if raw.startswith(REFERENCE_PREFIX):
                reference: str = raw[len(REFERENCE_PREFIX):]
                if reference not in arguments:
                    raise self._error(f"'{raw}' references an unknown argument.", entry.line, _suggest(reference, arguments))
                if not types_compatible(spec, arguments[reference]):
                    raise self._error(
                        f"Argument '{reference}' ({arguments[reference].type}) cannot feed '{key}' ({spec.type}).", entry.line,
                    )
                parameters[key] = ParameterValue(key, raw, entry.line, reference, None)
                continue
            try:
                value: Any = spec.coerce(raw, self.path.parent)
            except ValueConversionError as error:
                raise self._error(f"Invalid value '{error.raw}' for '{key}': {error.reason}.", entry.line) from None
            parameters[key] = ParameterValue(key, raw, entry.line, None, value)
        for spec in primitive.parameters:
            if spec.required and spec.name not in parameters:
                raise self._error(f"{primitive.kind} requires '{spec.name}' in [{section.name}].", section.line)
        return parameters

    def _check_message(self, message: str, primitive: Primitive, arguments: Mapping[str, ArgumentSpec], line: int) -> None:
        """
            Reject message templates with unknown placeholders.

            Parameters
            ----------
            message : str
                The template.
            primitive : Primitive
                The primitive of the check.
            arguments : Mapping[str, ArgumentSpec]
                Arguments of the rule.
            line : int
                Line of the message.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            RuleDefinitionError
                The template is malformed or uses an unknown placeholder.
        """
        allowed: set[str] = set(STANDARD_PLACEHOLDERS) | set(primitive.data_keys) | set(arguments)
        try:
            fields: list[str | None] = [name for _, name, _, _ in string.Formatter().parse(message)]
        except ValueError as error:
            raise self._error(f"Malformed message template: {error}.", line, "Write literal braces as {{ and }}.") from None
        for name in fields:
            if name is not None and name.split(".")[0].split("[")[0] not in allowed:
                raise self._error(f"Unknown placeholder '{{{name}}}' in message.", line, _suggest(name, allowed))

    def _read_checks(self, rule: IniSection, arguments: Mapping[str, ArgumentSpec], rule_detection: Detection) -> list[CheckDefinition]:
        """
            Read every `[check:<id>]` section.

            Parameters
            ----------
            rule : IniSection
                The `[rule]` section.
            arguments : Mapping[str, ArgumentSpec]
                Arguments of the rule.
            rule_detection : Detection
                Default detection level of the rule.

            Returns
            ----------
            list[CheckDefinition]
                The checks, in file order.

            Raises
            ----------
            RuleDefinitionError
                A check is invalid.
        """
        checks: list[CheckDefinition] = []
        for name, section in self.document.sections.items():
            if not name.startswith("check:"):
                continue
            check_id: str = name[len("check:"):]
            if not IDENTIFIER_PATTERN.fullmatch(check_id):
                raise self._error(f"Invalid check ID '{check_id}'.", section.line, "Use snake_case.")
            kind: str | None = section.text("kind")
            if kind is None:
                raise self._error(f"Check '{check_id}' has no kind.", section.line)
            if kind in RESERVED_KINDS:
                raise self._error(f"kind = {kind} is not supported yet.", section.entries["kind"].line, "Use a primitive of the catalogue.")
            if kind not in PRIMITIVES:
                raise self._error(f"Unknown primitive '{kind}'.", section.entries["kind"].line, f"Available: {', '.join(sorted(PRIMITIVES))}.")
            if section.text("entry") is not None:
                raise self._error("'entry' is only used by kind = python or plugin.", section.entries["entry"].line)
            primitive: Primitive = PRIMITIVES[kind]
            detection: Detection | None = self._enum(section, "detection", Detection, None)
            if (detection or rule_detection) is Detection.MANUAL and kind != "manual_review":
                raise self._error(f"Check '{check_id}' is manual but its kind is '{kind}'.", section.line, "Manual checks use kind = manual_review.")
            message: str = section.text("message") or ""
            if message:
                self._check_message(message, primitive, arguments, section.entries["message"].line)
            fix: FixApplicability = self._enum(section, "fix", FixApplicability, FixApplicability.NONE)  # type: ignore[assignment]
            fix_kind: str | None = section.text("fix.kind")
            if fix is not FixApplicability.NONE and fix_kind is None:
                raise self._error(f"Check '{check_id}' has fix = {fix} but no fix.kind.", section.line)
            if fix_kind is not None and fix_kind not in FIX_KINDS:
                close: list[str] = difflib.get_close_matches(fix_kind, sorted(FIX_KINDS), n=1)
                hint: str = f"Did you mean '{close[0]}'?" if close else "Known fix kinds: " + ", ".join(sorted(FIX_KINDS)) + "."
                raise self._error(f"Check '{check_id}' has an unknown fix.kind '{fix_kind}'.", section.entries["fix.kind"].line, hint)
            check: CheckDefinition = CheckDefinition(
                id=check_id,
                kind=kind,
                description=section.text("description") or "",
                severity=self._enum(section, "severity", SeverityLevel, None),
                detection=detection,
                applies_to=self._file_kinds(section, "applies_to"),
                selection=self._read_selection(section, primitive, check_id),
                parameters=MappingProxyType(self._read_parameters(section, primitive, arguments)),
                report=self._enum(section, "report", ReportMode, ReportMode.EACH),  # type: ignore[arg-type]
                message=message,
                fix=fix,
                fix_kind=fix_kind,
                line=section.line,
            )
            try:
                bind_parameters(primitive, check, {name: spec.default for name, spec in arguments.items()})
            except ValueError as error:
                raise self._error(f"Invalid check '{check_id}': {error}.", section.line) from None
            checks.append(check)
        if not checks:
            raise self._error("A rule needs at least one [check:<id>] section.", rule.line)
        return checks

    def _read_expect(self, section: IniSection, check_ids: set[str], single_file: str | None) -> tuple[ExpectedFinding, ...]:
        """
            Read the `expect` list of an example.

            Parameters
            ----------
            section : IniSection
                The `[example:*]` section.
            check_ids : set[str]
                Checks of the rule.
            single_file : str | None
                Path of the only file of the example (lets entries omit the path).

            Returns
            ----------
            tuple[ExpectedFinding, ...]
                The expected findings.

            Raises
            ----------
            RuleDefinitionError
                An entry is malformed or names an unknown check.
        """
        entry: IniEntry | None = section.get("expect")
        if entry is None or entry.is_empty:
            return ()
        expected: list[ExpectedFinding] = []
        for item in (part.strip() for part in entry.value.split("\n") if part.strip()):
            parts: list[str] = item.rsplit(":", 3)
            if len(parts) == 3 and single_file is not None:
                parts.insert(0, single_file)
            if len(parts) != 4 or not parts[1].isdigit() or not parts[2].isdigit():
                raise self._error(f"Invalid expect entry '{item}'.", entry.line, "Expected '<path>:<line>:<column>:<check_id>' (path optional with a single file).")
            if parts[3] not in check_ids:
                raise self._error(f"Expect entry '{item}' names an unknown check.", entry.line, _suggest(parts[3], check_ids))
            expected.append(ExpectedFinding(parts[0], int(parts[1]), int(parts[2]), parts[3]))
        return tuple(expected)

    def _read_example_file(self, section: IniSection, file_path: str) -> ExampleFile:
        """
            Read one `[example:<id>:file:<path>]` section.

            Parameters
            ----------
            section : IniSection
                The section.
            file_path : str
                Path of the file inside the example project.

            Returns
            ----------
            ExampleFile
                The file.

            Raises
            ----------
            RuleDefinitionError
                The section has no content, both contents, or an unreadable fixture.
        """
        self._check_keys(section, EXAMPLE_FILE_KEYS)
        if PurePosixPath(file_path).is_absolute() or ".." in PurePosixPath(file_path).parts:
            raise self._error(f"Example file path '{file_path}' must be relative and stay inside the example.", section.line)
        code: IniEntry | None = section.get("code")
        fixture: str | None = section.text("fixture")
        has_code: bool = code is not None and not code.is_empty
        if has_code == (fixture is not None):
            raise self._error(f"[{section.name}] needs exactly one of 'code' and 'fixture'.", section.line)
        if fixture is not None:
            try:
                return ExampleFile(file_path, (self.path.parent / fixture).read_bytes())
            except OSError as error:
                raise self._error(f"Cannot read fixture '{fixture}': {error.strerror}.", section.entries["fixture"].line) from None
        assert code is not None
        if not code.is_code:
            raise self._error("Example code lines must start with '|'.", code.line)
        text: str = code.value
        if self._bool(section, "final_newline", True):
            text += "\n"
        return ExampleFile(file_path, text.encode("utf-8"))

    def _read_examples(self, check_ids: set[str]) -> list[ExampleDefinition]:
        """
            Read every `[example:<id>]` with its files.

            Parameters
            ----------
            check_ids : set[str]
                Checks of the rule.

            Returns
            ----------
            list[ExampleDefinition]
                The examples, in file order.

            Raises
            ----------
            RuleDefinitionError
                An example is invalid.
        """
        files: dict[str, list[ExampleFile]] = {}
        headers: dict[str, IniSection] = {}
        for name, section in self.document.sections.items():
            if not name.startswith("example:"):
                continue
            parts: list[str] = name.split(":", 3)
            if len(parts) == 2:
                if not IDENTIFIER_PATTERN.fullmatch(parts[1]):
                    raise self._error(f"Invalid example ID '{parts[1]}'.", section.line, "Use snake_case.")
                headers[parts[1]] = section
            elif len(parts) == 4 and parts[2] == "file" and parts[3]:
                files.setdefault(parts[1], []).append(self._read_example_file(section, parts[3]))
            else:
                raise self._error(f"Invalid section [{name}].", section.line, "Expected [example:<id>] or [example:<id>:file:<path>].")
        for example_id in files:
            if example_id not in headers:
                raise self._error(f"Files given for example '{example_id}' without an [example:{example_id}] section.", None)
        examples: list[ExampleDefinition] = []
        for example_id, section in headers.items():
            self._check_keys(section, EXAMPLE_KEYS)
            kind: ExampleKind | None = self._enum(section, "kind", ExampleKind, None)
            if kind is None:
                raise self._error(f"Example '{example_id}' has no kind (good or bad).", section.line)
            example_files: list[ExampleFile] = files.get(example_id, [])
            if not example_files:
                raise self._error(f"Example '{example_id}' has no [example:{example_id}:file:<path>] section.", section.line)
            single: str | None = example_files[0].path if len(example_files) == 1 else None
            expect: tuple[ExpectedFinding, ...] = self._read_expect(section, check_ids, single)
            if kind is ExampleKind.BAD and not expect:
                raise self._error(f"Bad example '{example_id}' expects no finding.", section.line)
            examples.append(ExampleDefinition(example_id, kind, section.text("description") or "", expect, tuple(example_files)))
        return examples

    def read(self, category: str, name: str, builtin: bool, package: str = PROJECT_PACKAGE, ruleset: str | None = None, language: str = "c") -> RuleDefinition:
        """
            Validate the whole file and build the rule. Its qualified ID comes from where it is loaded from:
            `<package>:<set>/<category>/<name>` for a rule of a set, `project:<category>/<name>` for a custom rule
            (plan 22, section 4.1).

            Parameters
            ----------
            category : str
                Category expected from the file location.
            name : str
                Rule name expected from the file location.
            builtin : bool
                Whether the rule ships with JCCS.
            package : str
                Package of the rule (`jccs`, `project`).
            ruleset : str | None
                Set of the rule (None for a custom rule).
            language : str
                Language of the set (custom rules: `c`).

            Returns
            ----------
            RuleDefinition
                The rule.

            Raises
            ----------
            RuleDefinitionError
                The content is not a valid rule.
        """
        for section_name, section in self.document.sections.items():
            if section_name not in ("rule", "epitech", "standard") and not section_name.startswith(("argument:", "check:", "example:")):
                raise self._error(f"Unknown section [{section_name}].", section.line)
        rule: IniSection | None = self.document.sections.get("rule")
        if rule is None:
            raise self._error("Missing [rule] section.", None)
        self._check_keys(rule, RULE_KEYS)
        schema: str | None = rule.text("schema")
        if schema not in SUPPORTED_RULE_SCHEMAS:
            raise self._error(
                f"Unsupported schema '{schema}'.",
                rule.entries["schema"].line if "schema" in rule.entries else rule.line,
                f"This JCCS reads schemas {', '.join(SUPPORTED_RULE_SCHEMAS)}.",
            )
        for key, since in RULE_KEY_SCHEMAS.items():
            if key in rule.entries and int(schema) < since:
                raise self._error(f"The key '{key}' needs schema {since}.", rule.entries[key].line, f"Set 'schema = {RULE_SCHEMA_VERSION}'.")
        for section_name, since in RULE_SECTION_SCHEMAS.items():
            if section_name in self.document.sections and int(schema) < since:
                raise self._error(f"The section [{section_name}] needs schema {since}.", self.document.sections[section_name].line, f"Set 'schema = {RULE_SCHEMA_VERSION}'.")
        local_id: str | None = rule.text("id")
        if local_id != f"{category}/{name}":
            raise self._error(f"Rule id '{local_id}' does not match its location '{category}/{name}'.", rule.entries["id"].line if "id" in rule.entries else rule.line)
        restriction: tuple[str, ...] = self._list(rule, "rulesets")
        if restriction and package != PROJECT_PACKAGE:
            raise self._error("Only custom rules may restrict themselves with 'rulesets'.", rule.entries["rulesets"].line)
        for item in restriction:
            if not IDENTIFIER_PATTERN.fullmatch(item.partition(PACKAGE_SEPARATOR)[2] or item):
                raise self._error(f"Invalid ruleset name '{item}' in 'rulesets'.", rule.entries["rulesets"].line, "Write set names such as 'linux, gnu'.")
        rule_id: str = f"{package}{PACKAGE_SEPARATOR}{ruleset}/{local_id}" if ruleset is not None else f"{package}{PACKAGE_SEPARATOR}{local_id}"
        standard: StandardInfo = read_standard(self.document.sections.get("standard"), self.display)
        severity: SeverityLevel | None = self._enum(rule, "severity", SeverityLevel, None)
        if severity is None:
            raise self._error("The rule has no severity.", rule.line, "Expected one of: info, minor, major, fatal.")
        detection: Detection = self._enum(rule, "detection", Detection, Detection.AUTOMATIC)  # type: ignore[assignment]
        status: RuleStatus = self._enum(rule, "status", RuleStatus, RuleStatus.PREVIEW)  # type: ignore[assignment]
        epitech: EpitechInfo = EpitechInfo()
        epitech_section: IniSection | None = self.document.sections.get("epitech")
        if epitech_section is not None:
            self._check_keys(epitech_section, EPITECH_KEYS)
            version_text: str | None = epitech_section.text("version")
            if version_text is not None and not version_text.isdigit():
                raise self._error(f"Invalid Epitech version '{version_text}'.", epitech_section.entries["version"].line)
            epitech = EpitechInfo(
                ref=epitech_section.text("ref"),
                version=int(version_text) if version_text is not None else None,
                banana=self._enum(epitech_section, "banana", BananaSupport, None),
                manual_part=epitech_section.text("manual_part") or "",
            )
        arguments: dict[str, ArgumentSpec] = self._read_arguments()
        checks: list[CheckDefinition] = self._read_checks(rule, arguments, detection)
        examples: list[ExampleDefinition] = self._read_examples({check.id for check in checks})
        if status is RuleStatus.STABLE:
            kinds: set[ExampleKind] = {example.kind for example in examples}
            if kinds != {ExampleKind.GOOD, ExampleKind.BAD}:
                raise self._error("A stable rule needs at least one good and one bad example.", rule.line)
        return RuleDefinition(
            id=rule_id,
            category=category,
            name=name,
            source=self.display,
            builtin=builtin,
            code=rule.text("code") or epitech.ref or rule_id,
            title=rule.text("title") or name.replace("_", " ").capitalize(),
            summary=rule.text("summary") or "",
            rationale=rule.text("rationale") or "",
            advice=rule.text("advice") or "",
            applies_to=self._file_kinds(rule, "applies_to") or frozenset({FileKind.C, FileKind.H}),
            severity=severity,
            detection=detection,
            status=status,
            since=rule.text("since") or "",
            deprecated_by=rule.text("deprecated_by") or "",
            aliases=self._list(rule, "aliases"),
            tags=self._list(rule, "tags"),
            docs_url=rule.text("docs_url") or "",
            suppressible=self._bool(rule, "suppressible", True) and severity is not SeverityLevel.FATAL,
            requires_jccs=rule.text("requires_jccs") or "",
            supersedes=self._list(rule, "supersedes"),
            conflicts_with=self._list(rule, "conflicts_with"),
            epitech=epitech,
            arguments=MappingProxyType(arguments),
            checks=tuple(checks),
            examples=tuple(examples),
            package=package,
            ruleset=ruleset,
            language=language,
            rulesets=restriction,
            standard=standard,
        )


def load_rule_file(path: Path, categories_root: Path, *, builtin: bool, package: str | None = None, ruleset: str | None = None, language: str = "c") -> RuleDefinition:
    """
        Load one rule file located at `<categories_root>/<category>/<name>.ini`.

        Parameters
        ----------
        path : Path
            The rule file.
        categories_root : Path
            Directory holding the category directories (a ruleset folder, or a custom rules directory).
        builtin : bool
            Whether the rule ships with JCCS.
        package : str | None
            Package of the rule (None: `jccs` for a built-in rule, `project` for a custom one).
        ruleset : str | None
            Set of the rule (None for a custom rule).
        language : str
            Language of the set.

        Returns
        ----------
        RuleDefinition
            The rule.

        Raises
        ----------
        RuleDefinitionError
            The file is misplaced, unreadable or invalid.
        IniSyntaxError
            The file breaks the INI dialect.
    """
    relative: PurePosixPath = PurePosixPath(path.relative_to(categories_root).as_posix())
    display: str = str(path)
    if len(relative.parts) != 2 or relative.suffix != ".ini":
        raise RuleDefinitionError("Rule files must be stored as <category>/<name>.ini.", path=display)
    category, name = relative.parts[0], relative.stem
    for part in (category, name):
        if not IDENTIFIER_PATTERN.fullmatch(part):
            raise RuleDefinitionError(f"Invalid category or rule name '{part}'.", "Use snake_case.", path=display)
    try:
        text: str = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise RuleDefinitionError(f"Cannot read the rule file: {error}.", path=display) from None
    owner: str = package or (BUILTIN_PACKAGE if builtin else PROJECT_PACKAGE)
    return RuleFileReader(path, text, display).read(category, name, builtin, owner, ruleset, language)


def load_rule_text(text: str, category: str, name: str, *, base_directory: Path | None = None, package: str = PROJECT_PACKAGE, ruleset: str | None = None, language: str = "c") -> RuleDefinition:
    """
        Load a rule from text, as a custom rule `project:<category>/<name>` (used by tests and by `rule --validate`
        on unsaved content).

        Parameters
        ----------
        text : str
            Content of the rule file.
        category : str
            Category of the rule.
        name : str
            Name of the rule.
        base_directory : Path | None
            Directory used to resolve fixtures and word files.
        package : str
            Package of the rule (`project` by default; `jccs` for a rule of a built-in set).
        ruleset : str | None
            Set of the rule (None for a custom rule).
        language : str
            Language of the set.

        Returns
        ----------
        RuleDefinition
            The rule.

        Raises
        ----------
        RuleDefinitionError
            The content is not a valid rule.
        IniSyntaxError
            The text breaks the INI dialect.
    """
    path: Path = (base_directory or Path(".")) / category / f"{name}.ini"
    return RuleFileReader(path, text, f"{category}/{name}.ini").read(category, name, ruleset is not None, package, ruleset, language)
