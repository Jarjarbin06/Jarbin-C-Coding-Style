import dataclasses
import difflib
import re
import string
from collections.abc import Iterable, Mapping
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any

from sources.configs.ini import IniDocument, IniEntry, IniSection, parse_ini
from sources.constants import (
    ARGUMENT_KEYS,
    ARGUMENT_KEY_SCHEMAS,
    ARGUMENT_NAME_PATTERN,
    BUILTIN_PACKAGE,
    CHECK_GENERIC_KEYS,
    C_LANGUAGE,
    EDITORCONFIG_PROPERTY_TYPES,
    EPITECH_KEYS,
    EXAMPLE_FILE_KEYS,
    EXAMPLE_KEYS,
    IDENTIFIER_PATTERN,
    OTHER_KIND,
    PACKAGE_SEPARATOR,
    PROGRAM_VERSION,
    PROJECT_PACKAGE,
    RESERVED_KINDS,
    RULE_KEYS,
    RULE_KEY_SCHEMAS,
    RULE_SCHEMA_VERSION,
    RULE_SECTION_SCHEMAS,
    STANDARD_PLACEHOLDERS,
    SUPPORTED_RULE_SCHEMAS,
    VANILLA_FIXER_LANGUAGES,
    WHERE_FIELD_NAME_PATTERN,
    WHERE_FIELD_PREFIX,
    WHERE_KEYS,
    WHERE_KEY_SCHEMAS,
    WHERE_PREFIX,
)
from sources.enums import (
    ArgumentType,
    BananaSupport,
    CodeContext,
    Detection,
    ExampleKind,
    FixApplicability,
    Layer,
    NodeKind,
    ReportMode,
    RuleStatus,
    SeverityLevel,
    StorageFilter,
)
from sources.errors.config import RuleDefinitionError
from sources.errors.internal import RegistryError
from sources.errors.usage import ValueConversionError
from sources.rules.arguments import ArgumentSpec, adapt_reference_value, types_compatible
from sources.rules.definition import (
    CheckDefinition,
    EditorconfigBinding,
    EpitechInfo,
    ExampleDefinition,
    ExampleFile,
    ExpectedFinding,
    ParameterValue,
    RuleDefinition,
    Selection,
)
from sources.rules.primitives.base import Primitive
from sources.fixers.names import FIXER_NAME_REGISTRY
from sources.registries.registry import Registry
from sources.rules.primitives.registry import PRIMITIVE_REGISTRY
from sources.languages.kinds import VANILLA_KIND_REGISTRY, KindRegistry
from sources.rules.rulesets import StandardInfo, read_standard
from sources.utils.versions import check_constraint


# Value meaning "every file kind" in `applies_to`.
ANY_FILE_KIND: str = "any"

# Argument types that may have an empty default (empty collection or empty text).
EMPTY_DEFAULT_TYPES: frozenset[ArgumentType] = frozenset({ArgumentType.LIST, ArgumentType.WORD_SET, ArgumentType.STR})

# One entry of `[rule] requires`: a package name, then an optional version constraint (`python>=1.2`).
REQUIREMENT_PATTERN: re.Pattern[str] = re.compile(r"([a-z][a-z0-9_-]*)\s*((?:[<>=!~]=?|==)\s*[0-9][0-9A-Za-z.]*(?:\s*,\s*(?:[<>=!~]=?|==)\s*[0-9][0-9A-Za-z.]*)*)?")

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



def _join_specifiers(items: tuple[str, ...]) -> tuple[str, ...]:
    """
        Join the list items of `requires` that a comma split inside one requirement (`jccs>=1.0,<4` gives `jccs>=1.0`
        and `<4`): an item that starts with an operator continues the previous one.

        Parameters
        ----------
        items : tuple[str, ...]
            Items as split by the list reader.

        Returns
        ----------
        tuple[str, ...]
            One item per requirement.
    """
    joined: list[str] = []
    for item in items:
        if joined and item.strip()[:1] in ("<", ">", "=", "!", "~"):
            joined[-1] = f"{joined[-1]},{item.strip()}"
        else:
            joined.append(item.strip())
    return tuple(joined)

class RuleFileReader:
    """
        Read and validate one rule file (schema 2 to 5) into a RuleDefinition.

        Attributes
        ----------
        path : Path
            The rule file.
        display : str
            Path shown in error messages.
        document : IniDocument
            The parsed file.
        kinds : KindRegistry
            File kinds of the loaded languages (`applies_to`, `where.file_kind`).
        language : str
            Language of the rule being read (set by `read`).
        package : str
            Package of the rule being read (set by `read`).
        schema : int
            Schema of the rule being read (set by `read`); gates the `where.*` keys of WHERE_KEY_SCHEMAS.
        primitives : Registry[Primitive]
            Primitives of the run.
        fixers : Registry[str]
            Fixer names of the run.
        languages : Any
            LanguageRegistry of the run.
        packages : Mapping[str, str]
            Loaded packages and their versions.
        fixer_languages : Mapping[str, tuple[str, ...]]
            Languages of each fixer, by `fix.kind` name (REG-11).
    """

    def __init__(self, path: Path, text: str, display: str, kinds: KindRegistry = VANILLA_KIND_REGISTRY, *, primitives: Registry[Primitive] = PRIMITIVE_REGISTRY,
                 fixers: Registry[str] = FIXER_NAME_REGISTRY, languages: Any = None, packages: Mapping[str, str] | None = None,
                 fixer_languages: Mapping[str, tuple[str, ...]] | None = None) -> None:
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
            kinds : KindRegistry
                File kinds of the loaded languages.
            primitives : Registry[Primitive]
                Primitives of the run (vanilla, then the enabled addons).
            fixers : Registry[str]
                Fixer names of the run.
            languages : Any
                LanguageRegistry of the run (None: the vanilla languages), for layers and verifiers.
            packages : Mapping[str, str] | None
                Loaded packages and their versions, for `requires` (None: only `jccs`).
            fixer_languages : Mapping[str, tuple[str, ...]] | None
                Languages of each fixer by `fix.kind` name (None: the vanilla fixers); a fixer missing from it is
                accepted for every language.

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
        self.kinds: KindRegistry = kinds
        self.language: str = "c"
        self.package: str = PROJECT_PACKAGE
        self.schema: int = int(RULE_SCHEMA_VERSION)
        self.primitives: Registry[Primitive] = primitives
        self.fixers: Registry[str] = fixers
        if languages is None:
            from sources.languages.registry import VANILLA_LANGUAGES

            languages = VANILLA_LANGUAGES
        self.languages: Any = languages
        self.packages: Mapping[str, str] = packages if packages is not None else MappingProxyType({BUILTIN_PACKAGE: PROGRAM_VERSION})
        self.fixer_languages: Mapping[str, tuple[str, ...]] = fixer_languages if fixer_languages is not None else VANILLA_FIXER_LANGUAGES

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

    def _search_packages(self) -> tuple[str, ...]:
        """
            Packages a bare `kind` or `fix.kind` resolves in: the rule's addon then vanilla, or vanilla only for a
            vanilla or custom rule (plan 21, REG-03).

            Returns
            ----------
            tuple[str, ...]
                The packages, in order.
        """
        if self.package in (BUILTIN_PACKAGE, PROJECT_PACKAGE):
            return (BUILTIN_PACKAGE,)
        return (self.package, BUILTIN_PACKAGE)

    def _requires(self, rule: IniSection) -> tuple[str, ...]:
        """
            Read `[rule] requires` (schema 4): packages and version constraints the rule needs, each present among the
            loaded packages (plan 21, section 5.2).

            Parameters
            ----------
            rule : IniSection
                The `[rule]` section.

            Returns
            ----------
            tuple[str, ...]
                The requirements as written.

            Raises
            ----------
            RuleDefinitionError
                A requirement is malformed, names a package that is not loaded, or a version it does not match.
        """
        items: tuple[str, ...] = _join_specifiers(self._list(rule, "requires"))
        for item in items:
            match: re.Match[str] | None = REQUIREMENT_PATTERN.fullmatch(item.strip())
            if match is None:
                raise self._error(f"Invalid requirement '{item}' in requires.", rule.entries["requires"].line, "Write <package> or <package><op><version>, e.g. python>=1.2.")
            name, constraint = match.group(1), match.group(2) or ""
            version: str | None = self.packages.get(name)
            if version is None:
                raise self._error(f"The rule requires the package '{name}', which is not loaded.", rule.entries["requires"].line,
                                  f"Install and enable the addon {name}, or remove it from requires.")
            if constraint:
                try:
                    compatible: bool = check_constraint(constraint, version)
                except ValueError as error:
                    raise self._error(f"Invalid requirement '{item}': {error}.", rule.entries["requires"].line) from None
                if not compatible:
                    raise self._error(f"The rule requires {item}, but {name} {version} is loaded.", rule.entries["requires"].line)
        return items

    def _custom_language(self, rule: IniSection, default: str) -> str:
        """
            Language of a custom rule: the one language its `applies_to` names (a 2.x custom rule written for
            Makefiles with `applies_to = make` is a Make rule), else the default.

            Parameters
            ----------
            rule : IniSection
                The `[rule]` section.
            default : str
                Language used when `applies_to` names none (C).

            Returns
            ----------
            str
                The language.

            Raises
            ----------
            RuleDefinitionError
                `applies_to` names kinds of several languages.
        """
        languages: set[str] = set()
        for item in self._list(rule, "applies_to"):
            if item.strip() == ANY_FILE_KIND:
                continue
            resolved: frozenset[str] | None = self.kinds.resolve(item)
            languages.update(self.kinds.language_of(kind) for kind in resolved or () if kind != OTHER_KIND)
        if len(languages) > 1:
            raise self._error(f"applies_to names files of several languages ({', '.join(sorted(languages))}).", rule.entries["applies_to"].line,
                              "A rule checks one language: split it into one rule per language.")
        return next(iter(languages)) if languages else default

    def _file_kinds(self, section: IniSection, key: str) -> frozenset[str] | None:
        """
            Read an `applies_to` / `where.file_kind` value: kinds (`c`, `h`, `make`, `other`, `c:source`), a language
            (`c`, `c:*`) or `any` (plan 20, section 3.1). Every kind must belong to the language of the rule, or be
            `other`; `any` keeps meaning every kind.

            Parameters
            ----------
            section : IniSection
                The section.
            key : str
                The key.

            Returns
            ----------
            frozenset[str] | None
                The kinds, or None when absent.

            Raises
            ----------
            RuleDefinitionError
                A kind is unknown, or belongs to another language.
        """
        items: tuple[str, ...] = self._list(section, key)
        if not items:
            return None
        kinds: set[str] = set()
        for item in items:
            resolved: frozenset[str] | None = self.kinds.resolve(item)
            if resolved is None:
                expected: str = ", ".join(sorted(self.kinds.of_language(self.language))) + ", other or any"
                raise self._error(f"Unknown file kind '{item}' in {key}.", section.entries[key].line, f"Expected {expected}.")
            if item.strip() != ANY_FILE_KIND:
                foreign: list[str] = sorted(kind for kind in resolved if kind != OTHER_KIND and self.kinds.language_of(kind) != self.language)
                if foreign:
                    raise self._error(f"File kind '{item}' in {key} belongs to language {self.kinds.language_of(foreign[0])}, not {self.language}.", section.entries[key].line,
                                      "A rule checks the files of its own language: put it in a ruleset of that language.")
            kinds.update(resolved)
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

    def _read_editorconfig(self, arguments: Mapping[str, ArgumentSpec]) -> dict[str, EditorconfigBinding]:
        """
            Read the `editorconfig` keys of the `[argument:<name>]` sections (schema 6, plan 36 POLISH-04): the
            property must be known and fit the argument type, and the bounds (int arguments only) must lie within the
            bounds of the argument.

            Parameters
            ----------
            arguments : Mapping[str, ArgumentSpec]
                Arguments read by `_read_arguments`.

            Returns
            ----------
            dict[str, EditorconfigBinding]
                Bindings by argument name.

            Raises
            ----------
            RuleDefinitionError
                A key is used before schema 6, or a binding is invalid.
        """
        bindings: dict[str, EditorconfigBinding] = {}
        for name, section in self.document.sections.items():
            if not name.startswith("argument:"):
                continue
            argument: str = name[len("argument:"):]
            for key, since in ARGUMENT_KEY_SCHEMAS.items():
                if key in section.entries and self.schema < since:
                    raise self._error(f"The key '{key}' needs schema {since}.", section.entries[key].line, f"Set 'schema = {RULE_SCHEMA_VERSION}'.")
            prop: str | None = section.text("editorconfig")
            if prop is None:
                if "editorconfig.min" in section.entries or "editorconfig.max" in section.entries:
                    raise self._error(f"Argument '{argument}' has editorconfig bounds without 'editorconfig'.", section.line)
                continue
            spec: ArgumentSpec = arguments[argument]
            prop = prop.strip().lower()
            wanted: str | None = EDITORCONFIG_PROPERTY_TYPES.get(prop)
            if wanted is None:
                raise self._error(f"Unknown .editorconfig property '{prop}' for argument '{argument}'.", section.entries["editorconfig"].line,
                                  "Properties: " + ", ".join(sorted(EDITORCONFIG_PROPERTY_TYPES)) + ".")
            if spec.type.value != wanted:
                raise self._error(f"The .editorconfig property '{prop}' needs an argument of type {wanted}, not {spec.type.value}.", section.entries["editorconfig"].line)
            bounds: dict[str, float | None] = {}
            for bound in ("min", "max"):
                key = f"editorconfig.{bound}"
                text: str | None = section.text(key)
                if text is not None and wanted != "int":
                    raise self._error(f"'{key}' applies to an int argument only.", section.entries[key].line)
                try:
                    bounds[bound] = float(text) if text is not None else None
                except ValueError:
                    raise self._error(f"Invalid {key} '{text}' for argument '{argument}'.", section.entries[key].line) from None
            low, high = bounds["min"], bounds["max"]
            if (low is not None and spec.minimum is not None and low < spec.minimum) or (high is not None and spec.maximum is not None and high > spec.maximum) \
                    or (low is not None and high is not None and low > high):
                raise self._error(f"The editorconfig bounds of argument '{argument}' lie outside its own bounds.", section.line)
            bindings[argument] = EditorconfigBinding(prop, low, high)
        return bindings

    def _vocabulary(self) -> Any:
        """
            Vocabulary the kinds of a rule are read with: None for C (its rules name the C enums), else the vocabulary
            of the frontend of the rule's language (plan 21, section 4.3).

            Returns
            ----------
            Vocabulary | None
                The vocabulary, or None for C and for a language without frontend.
        """
        if self.language == C_LANGUAGE:
            return None
        frontend: Any = self.languages.frontend(self.language)
        return frontend.vocabulary if frontend is not None else None

    def _vocabulary_items(self, section: IniSection, key: str, known: frozenset[str], label: str) -> frozenset[str]:
        """
            Read a list of kinds or contexts named with the vocabulary of the rule's language.

            Parameters
            ----------
            section : IniSection
                The `[check:*]` section.
            key : str
                The key (`where.node`, `where.context`, `where.not_context`).
            known : frozenset[str]
                Names of the vocabulary.
            label : str
                What the names are (`node kind`, `context`).

            Returns
            ----------
            frozenset[str]
                The names.

            Raises
            ----------
            RuleDefinitionError
                A name is unknown to the language.
        """
        items: tuple[str, ...] = self._list(section, key)
        for item in items:
            if item not in known:
                close: list[str] = difflib.get_close_matches(item, sorted(known), n=1)
                hint: str = f"Did you mean '{close[0]}'?" if close else ("Known: " + ", ".join(sorted(known)) + "." if known else f"Language {self.language} has none.")
                raise self._error(f"Invalid value for '{key}': '{item}' is not a {label} of language {self.language}.", section.entries[key].line, hint)
        return frozenset(items)

    def _read_selection(self, section: IniSection, primitive: Primitive, check_id: str) -> Selection:
        """
            Read the `target` and `where.*` keys of a check. On a language other than C, targets, node kinds and
            contexts are names of the vocabulary of its frontend (plan 21, section 4.3).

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
        vocabulary: Any = self._vocabulary()
        targets: tuple[str, ...] = primitive.accepted_targets(vocabulary)
        target: str | None = section.text("target")
        if target is not None and target not in targets:
            hint: str = f"Expected one of: {', '.join(targets)}." if targets else f"{primitive.kind} takes no target."
            raise self._error(f"Invalid target '{target}' for check '{check_id}'.", section.entries["target"].line, hint)
        values: dict[str, Any] = {}
        fields: dict[str, frozenset[str]] = {}
        for key, entry in section.entries.items():
            if not key.startswith(WHERE_PREFIX) or entry.is_empty:
                continue
            where: str = key[len(WHERE_PREFIX):]
            family: str = "field" if where == "field" or where.startswith(WHERE_FIELD_PREFIX) else where
            if family not in WHERE_KEYS:
                raise self._error(f"Unknown key '{key}' in [{section.name}].", entry.line, _suggest(where, WHERE_KEYS - {"field"} | {"field.<name>"}))
            if family != "file_kind" and family not in primitive.where_keys:
                raise self._error(f"'{key}' is not supported by {primitive.kind}.", entry.line)
            if self.schema < WHERE_KEY_SCHEMAS.get(family, 0):
                raise self._error(f"The key '{key}' needs schema {WHERE_KEY_SCHEMAS[family]}.", entry.line, f"Set 'schema = {RULE_SCHEMA_VERSION}'.")
            try:
                match family:
                    case "field":
                        field: str = where[len(WHERE_FIELD_PREFIX):]
                        if WHERE_FIELD_NAME_PATTERN.fullmatch(field) is None:
                            raise self._error(f"Invalid key '{key}': the field name must be an identifier.", entry.line, "Write where.field.<name> = <value>[, <value>...].")
                        fields[field] = frozenset(self._list(section, key))
                    case "min_lines":
                        if not entry.value.strip().isdigit() or int(entry.value) < 1:
                            raise ValueError(f"expected a positive integer, not '{entry.value.strip()}'")
                        values["min_lines"] = int(entry.value)
                    case "file_kind":
                        values["file_kinds"] = self._file_kinds(section, key)
                    case "context" | "not_context" if vocabulary is not None:
                        values["contexts" if where == "context" else "not_contexts"] = self._vocabulary_items(section, key, vocabulary.contexts, "context")
                    case "node" if vocabulary is not None:
                        values["nodes"] = self._vocabulary_items(section, key, vocabulary.node_names, "node kind")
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
        return Selection(target=target, fields=tuple(sorted(fields.items())), **values)

    def _language_spec(self, primitive: Primitive, spec: ArgumentSpec | None) -> ArgumentSpec | None:
        """
            Specification of a parameter for the rule's language: on a language other than C, a parameter of
            `Primitive.vocabulary_parameters` takes the token or node names of the frontend vocabulary as choices.

            Parameters
            ----------
            primitive : Primitive
                The primitive of the check.
            spec : ArgumentSpec | None
                The specification the primitive declares.

            Returns
            ----------
            ArgumentSpec | None
                The specification to coerce with (None when the key is unknown).
        """
        vocabulary: Any = self._vocabulary()
        if spec is None or vocabulary is None or spec.name not in primitive.vocabulary_parameters:
            return spec
        names: frozenset[str] = vocabulary.token_names if primitive.vocabulary_parameters[spec.name] == "token" else vocabulary.node_names
        return dataclasses.replace(spec, choices=tuple(sorted(names)))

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
            spec: ArgumentSpec | None = self._language_spec(primitive, primitive.parameter(key))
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
                raise self._error(f"kind = {kind} is not supported: checks are primitives of the catalogue or of an addon.", section.entries["kind"].line,
                                  "Use a primitive of the catalogue, or one of an enabled addon (kind = <addon>:<name>).")
            try:
                entry = self.primitives.resolve(kind, packages=self._search_packages())
            except RegistryError as error:
                hint: str = ("Did you mean " + " or ".join(f"'{item}'" for item in error.suggestions) + "?") if error.suggestions else \
                    f"Available: {', '.join(sorted(item.name for item in self.primitives.items(BUILTIN_PACKAGE)))}."
                raise self._error(f"Unknown primitive '{kind}'.", section.entries["kind"].line, hint) from None
            kind = entry.name if entry.package == BUILTIN_PACKAGE else entry.qualified
            if section.text("entry") is not None:
                raise self._error("'entry' is only used by kind = python or plugin.", section.entries["entry"].line)
            primitive: Primitive = entry.item
            if not primitive.accepts_language(self.language):
                raise self._error(f"Primitive {entry.qualified} does not support language {self.language}.", section.entries["kind"].line,
                                  "Languages it supports: " + ", ".join(primitive.supported_languages()) + ".")
            frontend: Any = self.languages.frontend(self.language)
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
            if fix_kind is not None:
                try:
                    fixer_entry = self.fixers.resolve(fix_kind, packages=self._search_packages())
                except RegistryError as error:
                    names: list[str] = sorted(item.name for item in self.fixers.items(BUILTIN_PACKAGE))
                    close: list[str] = difflib.get_close_matches(fix_kind, names, n=1)
                    hint = f"Did you mean '{close[0]}'?" if close else "Known fix kinds: " + ", ".join(names) + "."
                    raise self._error(f"Check '{check_id}' has an unknown fix.kind '{fix_kind}'.", section.entries["fix.kind"].line, hint) from None
                fix_kind = fixer_entry.name if fixer_entry.package == BUILTIN_PACKAGE else fixer_entry.qualified
                fixer_languages: tuple[str, ...] = self.fixer_languages.get(fix_kind, ("*",))
                if "*" not in fixer_languages and self.language not in fixer_languages:
                    raise self._error(f"Fixer {fixer_entry.qualified} does not support language {self.language}.", section.entries["fix.kind"].line,
                                      "Languages it supports: " + ", ".join(fixer_languages) + ".")
            if fix is FixApplicability.SAFE and frontend is not None and frontend.verifier() is None:
                raise self._error(f"Check '{check_id}' has fix = safe, but language {self.language} has no fix verifier.", section.entries["fix"].line,
                                  "Use fix = unsafe: safe fixes need a verifier of the language.")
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
            needed: Layer = primitive.required_layer(check)
            if frontend is not None and needed not in frontend.layers:
                provided: str = max(frontend.layers).name if frontend.layers else "nothing"
                raise self._error(f"Language {self.language} provides {provided} only; {entry.qualified} needs {needed.name}.", section.entries["kind"].line)
            try:
                bound: dict[str, Any] = bind_parameters(primitive, check, {name: spec.default for name, spec in arguments.items()})
                if frontend is not None and Layer.TOKENS in frontend.layers:
                    primitive.check_vocabulary(check, bound, self.language, frontend.vocabulary)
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
        self.language = language
        self.package = package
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
        self.schema = int(schema)
        for key, since in RULE_KEY_SCHEMAS.items():
            if key in rule.entries and int(schema) < since:
                raise self._error(f"The key '{key}' needs schema {since}.", rule.entries[key].line, f"Set 'schema = {RULE_SCHEMA_VERSION}'.")
        for section_name, since in RULE_SECTION_SCHEMAS.items():
            if section_name in self.document.sections and int(schema) < since:
                raise self._error(f"The section [{section_name}] needs schema {since}.", self.document.sections[section_name].line, f"Set 'schema = {RULE_SCHEMA_VERSION}'.")
        written_language: str | None = rule.text("language")
        if written_language is not None:
            if written_language not in self.languages.languages:
                raise self._error(f"Unknown language '{written_language}'.", rule.entries["language"].line, "Languages: " + ", ".join(self.languages.languages) + ".")
            if package != PROJECT_PACKAGE and written_language != language:
                raise self._error(f"The rule says language {written_language}, but its ruleset checks {language}.", rule.entries["language"].line)
            self.language = language = written_language
        elif package == PROJECT_PACKAGE:
            self.language = language = self._custom_language(rule, language)
        requires: tuple[str, ...] = self._requires(rule)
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
        bindings: dict[str, EditorconfigBinding] = self._read_editorconfig(arguments)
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
            origin="builtin" if package == BUILTIN_PACKAGE else "custom" if package == PROJECT_PACKAGE else f"addon:{package}",
            code=rule.text("code") or epitech.ref or rule_id,
            title=rule.text("title") or name.replace("_", " ").capitalize(),
            summary=rule.text("summary") or "",
            rationale=rule.text("rationale") or "",
            advice=rule.text("advice") or "",
            applies_to=self._file_kinds(rule, "applies_to") or self.kinds.of_language(language),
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
            requires=requires,
            package=package,
            ruleset=ruleset,
            language=language,
            rulesets=restriction,
            standard=standard,
            editorconfig=MappingProxyType(bindings),
        )



def reader_registries(addons: Any) -> dict[str, Any]:
    """
        Registries a `RuleFileReader` uses for a run with addons (plan 21): file kinds, primitives, fixer names,
        languages and package versions.

        Parameters
        ----------
        addons : Any
            `AddonSet`, or None for vanilla.

        Returns
        ----------
        dict[str, Any]
            Keyword arguments of `RuleFileReader` (empty for vanilla).
    """
    if addons is None or not len(addons):
        return {}
    return {
        "kinds": addons.kinds,
        "primitives": addons.primitives,
        "fixers": addons.fixer_names,
        "languages": addons.languages,
        "packages": MappingProxyType({BUILTIN_PACKAGE: PROGRAM_VERSION, **addons.versions}),
        "fixer_languages": addons.fixer_languages,
    }

def load_rule_file(path: Path, categories_root: Path, *, builtin: bool, package: str | None = None, ruleset: str | None = None, language: str = "c",
                   addons: Any = None) -> RuleDefinition:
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
        addons : Any
            `AddonSet` of the run, whose primitives, fixers, file kinds and languages the rule may use (None: vanilla).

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
    return RuleFileReader(path, text, display, **reader_registries(addons)).read(category, name, builtin, owner, ruleset, language)


def load_rule_text(text: str, category: str, name: str, *, base_directory: Path | None = None, package: str = PROJECT_PACKAGE, ruleset: str | None = None, language: str = "c",
                   addons: Any = None) -> RuleDefinition:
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
        addons : Any
            `AddonSet` of the run, whose primitives, fixers, file kinds and languages the rule may use (None: vanilla).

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
    return RuleFileReader(path, text, f"{category}/{name}.ini", **reader_registries(addons)).read(category, name, ruleset is not None, package, ruleset, language)
