import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.enums import ArgumentType
from sources.errors.exceptions import ValueConversionError


# Longest regular expression accepted from a rule or config file (plan 03, section 7.4).
MAX_REGEX_LENGTH: int = 1000

# Valid argument and parameter name: snake_case words, possibly joined by dots (`placeholders.year`).
ARGUMENT_NAME_PATTERN: re.Pattern[str] = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)*")

# `{placeholder}` marker of a template (`{{` and `}}` stand for literal braces).
TEMPLATE_PLACEHOLDER_PATTERN: re.Pattern[str] = re.compile(r"\{\{|\}\}|\{([a-z][a-z0-9_]*)\}")

# Prefix of a word_set value read from a file.
WORD_SET_FILE_PREFIX: str = "file:"

# Literal booleans.
BOOLEAN_VALUES: dict[str, bool] = {"true": True, "false": False}


@dataclass(frozen=True, slots=True)
class TemplateValue:
    """
        A text template: lines with `{placeholder}` markers, matched against the start of a file.
        (dataclass)

        Attributes
        ----------
        lines : tuple[str, ...]
            Template lines.
        placeholders : tuple[str, ...]
            Placeholder names, in order of first appearance.
    """

    lines: tuple[str, ...]
    placeholders: tuple[str, ...]

    def compile(self, placeholder_patterns: dict[str, str] | None = None) -> re.Pattern[str]:
        """
            Compile the template into an anchored pattern (one line of template per line of text).

            Parameters
            ----------
            placeholder_patterns : dict[str, str] | None
                Regular expression of each placeholder (default: one or more characters).

            Returns
            ----------
            re.Pattern[str]
                The pattern; each placeholder is a named group.
        """
        patterns: dict[str, str] = placeholder_patterns or {}
        seen: set[str] = set()
        compiled_lines: list[str] = []
        for line in self.lines:
            parts: list[str] = []
            position: int = 0
            for match in TEMPLATE_PLACEHOLDER_PATTERN.finditer(line):
                parts.append(re.escape(line[position:match.start()]))
                if match.group(1) is None:
                    parts.append(re.escape(match.group()[0]))
                elif match.group(1) in seen:
                    parts.append(f"(?P={match.group(1)})")
                else:
                    seen.add(match.group(1))
                    parts.append(f"(?P<{match.group(1)}>{patterns.get(match.group(1), '.+?')})")
                position = match.end()
            parts.append(re.escape(line[position:]))
            compiled_lines.append("".join(parts))
        return re.compile("\n".join(compiled_lines))


def parse_template(text: str) -> TemplateValue:
    """
        Build a template from its text.

        Parameters
        ----------
        text : str
            Template lines joined with "\\n".

        Returns
        ----------
        TemplateValue
            The template.
    """
    names: list[str] = []
    for match in TEMPLATE_PLACEHOLDER_PATTERN.finditer(text):
        if match.group(1) and match.group(1) not in names:
            names.append(match.group(1))
    return TemplateValue(tuple(text.split("\n")), tuple(names))


def split_list(text: str) -> list[str]:
    """
        Split a list value: one item per line when it spans several lines, else comma-separated.

        Parameters
        ----------
        text : str
            The raw value.

        Returns
        ----------
        list[str]
            The non-empty, stripped items.
    """
    separator: str = "\n" if "\n" in text else ","
    return [item.strip() for item in text.split(separator) if item.strip()]


@dataclass(frozen=True, slots=True)
class ArgumentSpec:
    """
        Typed definition of a value: a rule argument (`[argument:<name>]`), a primitive parameter or a project
        config key. The same coercion is used for rule files, the project config and command-line overrides.
        (dataclass)

        Attributes
        ----------
        name : str
            Name of the value.
        type : ArgumentType
            Type of the value.
        default : Any
            Coerced default value (None when there is none).
        minimum : float | None
            Smallest accepted number (int, float, and their lists).
        maximum : float | None
            Largest accepted number (int, float, and their lists).
        choices : tuple[str, ...]
            Accepted values of an enum (also applied to list items).
        item_type : ArgumentType | None
            Type of the items of a list (str when None).
        description : str
            Human-readable description.
        required : bool
            For primitive parameters: whether a value must be given.
    """

    name: str
    type: ArgumentType
    default: Any = None
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()
    item_type: ArgumentType | None = None
    description: str = ""
    required: bool = False

    def coerce(self, raw: str, base_directory: Path | None = None) -> Any:
        """
            Convert a raw text value into a typed value.

            Parameters
            ----------
            raw : str
                The value as written (multi-line values joined with "\\n").
            base_directory : Path | None
                Directory of the defining file, used by `path` and `word_set` (`file:`) values.

            Returns
            ----------
            Any
                The typed value.

            Raises
            ----------
            ValueConversionError
                The value is not valid for this type.
        """
        if self.type is ArgumentType.LIST:
            item: ArgumentSpec = ArgumentSpec(
                self.name, self.item_type or ArgumentType.STR,
                minimum=self.minimum, maximum=self.maximum, choices=self.choices,
            )
            return tuple(item.coerce(part, base_directory) for part in split_list(raw))
        return self._coerce_scalar(raw.strip() if self.type is not ArgumentType.TEMPLATE else raw, base_directory)

    def _check_range(self, value: float, raw: str) -> None:
        """
            Enforce `minimum` and `maximum`.

            Parameters
            ----------
            value : float
                The number.
            raw : str
                The value as written.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueConversionError
                The number is out of range.
        """
        if self.minimum is not None and value < self.minimum:
            raise ValueConversionError(f"must be >= {self.minimum:g}", raw)
        if self.maximum is not None and value > self.maximum:
            raise ValueConversionError(f"must be <= {self.maximum:g}", raw)

    def _coerce_scalar(self, raw: str, base_directory: Path | None) -> Any:
        """
            Convert a raw value of a non-list type.

            Parameters
            ----------
            raw : str
                The value as written.
            base_directory : Path | None
                Directory of the defining file.

            Returns
            ----------
            Any
                The typed value.

            Raises
            ----------
            ValueConversionError
                The value is not valid for this type.
        """
        match self.type:
            case ArgumentType.INT:
                if not re.fullmatch(r"[+-]?\d+", raw):
                    raise ValueConversionError("must be an integer", raw)
                number: int = int(raw)
                self._check_range(number, raw)
                return number
            case ArgumentType.FLOAT:
                try:
                    real: float = float(raw)
                except ValueError as error:
                    raise ValueConversionError("must be a number", raw) from error
                if not math.isfinite(real):
                    raise ValueConversionError("must be a finite number", raw)
                self._check_range(real, raw)
                return real
            case ArgumentType.BOOL:
                if raw not in BOOLEAN_VALUES:
                    raise ValueConversionError("must be 'true' or 'false'", raw)
                return BOOLEAN_VALUES[raw]
            case ArgumentType.STR:
                return raw
            case ArgumentType.ENUM:
                if raw not in self.choices:
                    raise ValueConversionError("must be one of: " + ", ".join(self.choices), raw)
                return raw
            case ArgumentType.REGEX:
                if len(raw) > MAX_REGEX_LENGTH:
                    raise ValueConversionError(f"regular expressions are limited to {MAX_REGEX_LENGTH} characters", raw)
                try:
                    return re.compile(raw)
                except re.error as error:
                    raise ValueConversionError(f"invalid regular expression ({error})", raw) from error
            case ArgumentType.GLOB:
                if not raw:
                    raise ValueConversionError("must not be empty", raw)
                return raw
            case ArgumentType.PATH:
                if not raw:
                    raise ValueConversionError("must not be empty", raw)
                return (base_directory / raw) if base_directory is not None else Path(raw)
            case ArgumentType.TEMPLATE:
                return parse_template(raw)
            case ArgumentType.WORD_SET:
                return self._coerce_word_set(raw, base_directory)
        raise ValueConversionError(f"unsupported type '{self.type}'", raw)

    def _coerce_word_set(self, raw: str, base_directory: Path | None) -> frozenset[str]:
        """
            Convert a word set: inline list, or `file:<path>` (one word per line, `#` comments).

            Parameters
            ----------
            raw : str
                The value as written.
            base_directory : Path | None
                Directory of the defining file.

            Returns
            ----------
            frozenset[str]
                The words, lower-cased.

            Raises
            ----------
            ValueConversionError
                The word file cannot be read.
        """
        if not raw.startswith(WORD_SET_FILE_PREFIX):
            return frozenset(word.lower() for word in split_list(raw))
        relative: str = raw[len(WORD_SET_FILE_PREFIX):].strip()
        path: Path = (base_directory / relative) if base_directory is not None else Path(relative)
        try:
            content: str = path.read_text(encoding="utf-8")
        except OSError as error:
            raise ValueConversionError(f"cannot read word file '{path}' ({error.strerror})", raw) from error
        return frozenset(
            line.strip().lower() for line in content.splitlines()
            if line.strip() and not line.strip().startswith("#")
        )


def types_compatible(parameter: ArgumentSpec, argument: ArgumentSpec) -> bool:
    """
        Whether an argument can feed a parameter through an `@argument` reference.

        Parameters
        ----------
        parameter : ArgumentSpec
            The primitive parameter.
        argument : ArgumentSpec
            The rule argument.

        Returns
        ----------
        bool
            True when the types match (an int may feed a float; a str may feed an enum, a regex or a glob).
    """
    if parameter.type is argument.type:
        if parameter.type is ArgumentType.LIST:
            return (parameter.item_type or ArgumentType.STR) is (argument.item_type or ArgumentType.STR)
        return True
    if parameter.type is ArgumentType.FLOAT and argument.type is ArgumentType.INT:
        return True
    if parameter.type is ArgumentType.WORD_SET and argument.type is ArgumentType.LIST:
        return True
    return False


def adapt_reference_value(parameter: ArgumentSpec, value: Any) -> Any:
    """
        Adapt an argument value to the parameter it feeds (int to float, list to word set).

        Parameters
        ----------
        parameter : ArgumentSpec
            The primitive parameter.
        value : Any
            The argument value.

        Returns
        ----------
        Any
            The adapted value.
    """
    if parameter.type is ArgumentType.FLOAT and isinstance(value, int):
        return float(value)
    if parameter.type is ArgumentType.WORD_SET and isinstance(value, tuple):
        return frozenset(str(word).lower() for word in value)
    return value
