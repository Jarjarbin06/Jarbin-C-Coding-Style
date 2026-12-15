"""
    The addon manifest (plan 18, section 4): `Addon`, `Language`, `ConfigKey` and the lazy references `ref` and
    `LazyRef`. Every object validates its static fields when it is created, so a plain import of the manifest in the
    addon's test suite catches a mistake. References are only checked when resolved (`jccs_api.testing.check_manifest`).
"""
import importlib
import importlib.util
import re
import string
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from types import MappingProxyType, ModuleType
from typing import Any

from sources.enums import ArgumentType, NativePosition, NativeScope, NextLine
from sources.errors.addons import AddonLoadError


__all__ = ["Addon", "ConfigKey", "Language", "LazyRef", "NativeExample", "NativePosition", "NativeScope", "NativeSuppression", "NextLine", "RESERVED_NAMES", "ref"]


# Names an addon or a language can never take: keywords, aliases and selector prefixes of JCCS (plan 18, ADD-03),
# the vanilla languages, and the packages of built-in and custom rules.
RESERVED_NAMES: frozenset[str] = frozenset({"jccs", "project", "none", "all", "any", "other", "language", "c", "h", "make"})

# Addon name: lower-case letters and digits, words joined by `-` (plan 18, section 2).
ADDON_NAME_PATTERN: re.Pattern[str] = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")

# Language, file kind and config key name: snake_case.
IDENTIFIER_PATTERN: re.Pattern[str] = re.compile(r"[a-z][a-z0-9_]*")

# Target of a lazy reference: `package.module` or `package.module:attribute.path`.
REFERENCE_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*(:[A-Za-z_]\w*(\.[A-Za-z_]\w*)*)?")

# One entry of `requires`: an addon name and an optional PEP 440 specifier list (`cpp>=1.0,<2`).
REQUIREMENT_PATTERN: re.Pattern[str] = re.compile(
    r"(?P<name>[a-z][a-z0-9]*(-[a-z0-9]+)*)\s*(?P<spec>(==|!=|<=|>=|<|>|~=)\s*[0-9A-Za-z.*+!-]+(\s*,\s*(==|!=|<=|>=|<|>|~=)\s*[0-9A-Za-z.*+!-]+)*)?"
)

# Shebang word claimed by a language (`python3`, `node`).
SHEBANG_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z0-9._+-]+")

# Placeholders accepted by `docs_url` (plan 21).
DOCS_URL_FIELDS: frozenset[str] = frozenset({"category", "name", "code", "id", "set"})

# Characters that make a file kind pattern a glob rather than an exact file name.
GLOB_CHARACTERS: frozenset[str] = frozenset("*?[")

# Python types accepted as the default of a config key, by key type.
DEFAULT_TYPES: Mapping[ArgumentType, tuple[type, ...]] = MappingProxyType({
    ArgumentType.INT: (int,),
    ArgumentType.FLOAT: (int, float),
    ArgumentType.BOOL: (bool,),
    ArgumentType.STR: (str,),
    ArgumentType.ENUM: (str,),
    ArgumentType.REGEX: (str,),
    ArgumentType.LIST: (tuple, list),
    ArgumentType.GLOB: (str,),
    ArgumentType.PATH: (str,),
    ArgumentType.TEMPLATE: (str,),
    ArgumentType.WORD_SET: (tuple, list, frozenset, str),
})

# Key types that accept `minimum` and `maximum`.
BOUNDED_TYPES: frozenset[ArgumentType] = frozenset({ArgumentType.INT, ArgumentType.FLOAT, ArgumentType.LIST})

# Fields of `Addon` that MUST be lazy references (ADD-07), in the order `Addon.references` gives them.
REFERENCE_FIELDS: tuple[str, ...] = ("primitives", "fixers", "errors", "selftest", "validate_settings")

# Modules skipped when looking for the module that creates a manifest.
INTERNAL_MODULES: frozenset[str] = frozenset({__name__, "dataclasses"})


def _invalid(owner: str, message: str, hint: str | None = None) -> AddonLoadError:
    """
        Error of an invalid manifest object.

        Parameters
        ----------
        owner : str
            What is invalid (`addon 'python'`, `language 'python'`).
        message : str
            What is wrong.
        hint : str | None
            How to fix it.

        Returns
        ----------
        AddonLoadError
            The error, to raise.
    """
    return AddonLoadError(f"Invalid {owner}: {message}", hint)


def _text(owner: str, label: str, value: Any, *, required: bool = True, one_line: bool = True) -> None:
    """
        Refuse a field that is not a (non-empty, one-line) string.

        Parameters
        ----------
        owner : str
            What holds the field.
        label : str
            Field name.
        value : Any
            Its value.
        required : bool
            Whether it must not be empty.
        one_line : bool
            Whether it must fit on one line.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AddonLoadError
            The value is not acceptable.
    """
    if not isinstance(value, str):
        raise _invalid(owner, f"'{label}' must be a string, not {type(value).__name__}.")
    if required and not value.strip():
        raise _invalid(owner, f"'{label}' is empty.")
    if one_line and ("\n" in value or "\r" in value):
        raise _invalid(owner, f"'{label}' must fit on one line.")


def _strings(owner: str, label: str, value: Any) -> tuple[str, ...]:
    """
        Normalise a sequence of strings to a tuple (a lone string is refused, it is a common mistake).

        Parameters
        ----------
        owner : str
            What holds the field.
        label : str
            Field name.
        value : Any
            Its value.

        Returns
        ----------
        tuple[str, ...]
            The strings.

        Raises
        ----------
        AddonLoadError
            The value is a string or holds something else than strings.
    """
    if isinstance(value, str) or not isinstance(value, Sequence | frozenset | set):
        raise _invalid(owner, f"'{label}' must be a tuple of strings.", f"Write {label}=(\"...\",) for a single item.")
    items: tuple[Any, ...] = tuple(value)
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise _invalid(owner, f"'{label}' holds {item!r}, expected a non-empty string.")
    return items


def _calling_module() -> str:
    """
        Name of the module that creates a manifest object (the first frame outside this module and `dataclasses`).

        Returns
        ----------
        str
            The module name ("" when unknown).
    """
    frame: Any = sys._getframe(1)
    while frame is not None:
        name: str = frame.f_globals.get("__name__", "")
        if name not in INTERNAL_MODULES:
            return name
        frame = frame.f_back
    return ""


def _project_files(owner: str, value: Any) -> tuple[str, ...]:
    """
        Normalise the `project_files` of a language: distinct relative POSIX file paths, without glob characters.

        Parameters
        ----------
        owner : str
            What holds the field.
        value : Any
            Its value.

        Returns
        ----------
        tuple[str, ...]
            The paths, in declaration order.

        Raises
        ----------
        AddonLoadError
            A path is absolute, a glob, leaves the project, or is repeated.
    """
    paths: tuple[str, ...] = _strings(owner, "project_files", value)
    for path in paths:
        parts: tuple[str, ...] = PurePosixPath(path).parts
        if (path.startswith("/") or "\\" in path or set(path) & GLOB_CHARACTERS or any(character.isspace() for character in path)
                or path.endswith("/") or ".." in parts or "." in path.split("/") or PurePosixPath(path).as_posix() != path):
            raise _invalid(owner, f"project file {path!r} must be a file path relative to the project root, without glob.",
                           'Write project_files=("pyproject.toml",).')
    repeated: list[str] = sorted({path for path in paths if paths.count(path) > 1})
    if repeated:
        raise _invalid(owner, f"project file '{repeated[0]}' is declared twice.")
    return paths


@dataclass(frozen=True)
class LazyRef:
    """
        A lazy reference to a module or a module attribute, imported on first `resolve` only (plan 18, section 4.2),
        so that importing a manifest stays cheap.
        (dataclass)

        Attributes
        ----------
        target : str
            `package.module` or `package.module:attribute` (dotted attributes allowed).
    """

    target: str
    _cache: dict[str, Any] = field(default_factory=dict, init=False, repr=False, compare=False, hash=False)

    def __post_init__(self) -> None:
        """
            Validate the target.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                The target is not `module` or `module:attribute`.
        """
        if not isinstance(self.target, str) or not REFERENCE_PATTERN.fullmatch(self.target):
            raise _invalid(f"reference {self.target!r}", "expected 'package.module' or 'package.module:attribute'.")

    @property
    def module(self) -> str:
        """
            Module part of the target.

            Returns
            ----------
            str
                The dotted module name.
        """
        return self.target.partition(":")[0]

    @property
    def attribute(self) -> str | None:
        """
            Attribute part of the target.

            Returns
            ----------
            str | None
                The dotted attribute path, or None for a reference to a module.
        """
        return self.target.partition(":")[2] or None

    @property
    def resolved(self) -> bool:
        """
            Whether the reference was already imported.

            Returns
            ----------
            bool
                True after a successful `resolve`.
        """
        return "value" in self._cache

    def resolve(self) -> Any:
        """
            Import the module and fetch the attribute, once; later calls return the same object.

            Returns
            ----------
            Any
                The module or the attribute.

            Raises
            ----------
            AddonLoadError
                The module cannot be imported or the attribute does not exist.
        """
        if "value" not in self._cache:
            try:
                value: Any = importlib.import_module(self.module)
            except Exception as error:  # noqa: BLE001 - any failure of the addon module becomes a load error
                raise AddonLoadError(f"Cannot import '{self.module}' of the reference '{self.target}': {type(error).__name__}: {error}") from error
            for part in (self.attribute or "").split("."):
                if not part:
                    continue
                if not hasattr(value, part):
                    raise AddonLoadError(f"The reference '{self.target}' names a missing attribute '{part}'.")
                value = getattr(value, part)
            self._cache["value"] = value
        return self._cache["value"]


def ref(target: str) -> LazyRef:
    """
        Lazy reference to `module:attribute` (or to a module), resolved on first use (plan 18, section 4.2).

        Parameters
        ----------
        target : str
            `package.module:attribute` or `package.module`.

        Returns
        ----------
        LazyRef
            The reference.

        Raises
        ----------
        AddonLoadError
            The target is malformed.
    """
    return LazyRef(target)


# Tool name of a native suppression form (`noqa`, `clang-tidy`): lower-case letters, digits, `-` and `_`.
TOOL_NAME_PATTERN: re.Pattern[str] = re.compile(r"[a-z][a-z0-9_-]*")


@dataclass(frozen=True)
class NativeExample:
    """
        An example comment of a native suppression form, run by `jccs addons --test` (plan 25, section 6.2): the
        form must be the first of its language that reads the comment, and its names must resolve to the codes given.
        (dataclass)

        Attributes
        ----------
        comment : str
            The comment as written in a file: a line comment with its marker (`# noqa: E501`), or a block comment
            with its opener and closer (`/* eslint-disable eqeqeq */`), on one line or several.
        codes : tuple[str, ...]
            JCCS codes of the language its names suppress, in any order; empty for a bare form, or for names that
            belong to the other tool only.
    """

    comment: str
    codes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """
            Validate the example: a non-empty comment and a tuple of codes.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                A field is invalid.
        """
        if not isinstance(self.comment, str) or not self.comment.strip():
            raise _invalid("native suppression example", "'comment' must be the non-empty text of a comment.")
        codes: Any = (self.codes,) if isinstance(self.codes, str) else self.codes
        if not isinstance(codes, (tuple, list)) or any(not isinstance(code, str) or not code for code in codes):
            raise _invalid(f"native suppression example {self.comment!r}", "'codes' must be a tuple of JCCS codes.")
        object.__setattr__(self, "codes", tuple(codes))


@dataclass(frozen=True)
class NativeSuppression:
    """
        A suppression comment of another tool that JCCS honours in the files of a language (plan 25, section 6.2):
        `# noqa: E501`, `// NOLINT(...)`, `// eslint-disable-next-line ...`. Each project chooses the honoured tools
        with `[suppressions] native`.
        (dataclass)

        Attributes
        ----------
        tool : str
            Tool name used by `[suppressions] native` (`noqa`, `pylint`, `clang-tidy`).
        marker : str
            Literal the pre-scan looks for in the file text (`noqa`, `NOLINT`).
        pattern : str
            Regular expression searched in one comment segment, marker included (`# noqa: E501`); the named group
            `names` holds the list of names. A match whose `names` group is empty is a bare (blanket) form: recognised,
            never honoured (`jccs/ignored-suppression`).
        scope : NativeScope
            LINE, NEXT_LINE, BEGIN, END or FILE.
        next_line : NextLine
            For NEXT_LINE: the very next line (PHYSICAL, the tool's meaning) or the next code line (CODE).
        separator : str
            Regular expression that separates the names (`,`; `[ \t]*,[ \t]*|[ \t]+` for commas or spaces, as ruff
            reads `# noqa: E501 W291`); spaces around each name are trimmed. It never matches an empty string.
        names : Mapping[str, str | tuple[str, ...]]
            Native name -> JCCS code of the language (`line-too-long` -> `PYPEP8-E501`), or several codes when rules
            of different rulesets check the same statement (one per set: the active set decides); a name absent from
            it is looked up among the codes and aliases of the language, and is skipped when unknown (it belongs to
            the other tool).
        case_sensitive : bool
            Whether the pattern and the names match with case (flake8 `noqa`: no; clang-tidy `NOLINT`: yes).
        header_file : bool
            For a BEGIN form: a begin never closed that stands before the first code token covers the whole file
            (ESLint `/* eslint-disable rule */` at the top of a file); otherwise it is reported as not honoured.
        position : NativePosition
            ANY; HEADER for a file form that stands before the first code token (after it, the form is reported as
            never honoured); TRAILING for a form honoured only after code on the same line. Forms are tried in
            declaration order: the first that matches (and whose position allows the comment) wins.
        examples : tuple[NativeExample, ...]
            Example comments, each one a test of `jccs addons --test` (a TRAILING form's examples stand after code).
    """

    tool: str
    marker: str
    pattern: str
    scope: NativeScope = NativeScope.LINE
    next_line: NextLine = NextLine.PHYSICAL
    separator: str = ","
    names: Mapping[str, str | tuple[str, ...]] = field(default_factory=lambda: MappingProxyType({}))
    case_sensitive: bool = False
    position: NativePosition = NativePosition.ANY
    header_file: bool = False
    examples: tuple[NativeExample, ...] = ()

    def __post_init__(self) -> None:
        """
            Validate the form: tool name, marker, pattern that compiles with a `names` group, enumerations, names.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                A field is invalid.
        """
        owner: str = f"native suppression form {self.tool!r}"
        if not isinstance(self.tool, str) or not TOOL_NAME_PATTERN.fullmatch(self.tool):
            raise _invalid(owner, "'tool' must be a lower-case name such as 'noqa' or 'clang-tidy'.")
        if not isinstance(self.marker, str) or not self.marker.strip() or "\n" in self.marker:
            raise _invalid(owner, "'marker' must be a non-empty one-line literal.")
        if not isinstance(self.separator, str) or not self.separator:
            raise _invalid(owner, "'separator' must be a non-empty regular expression.")
        try:
            separator: re.Pattern[str] = re.compile(self.separator)
        except re.error as error:
            raise _invalid(owner, f"'separator' does not compile: {error}.") from None
        if separator.fullmatch(""):
            raise _invalid(owner, "'separator' must not match an empty string.", "Write `,` or `[ \\t]*,[ \\t]*|[ \\t]+`.")
        try:
            compiled: re.Pattern[str] = re.compile(self.pattern, 0 if self.case_sensitive else re.IGNORECASE)
        except (re.error, TypeError) as error:
            raise _invalid(owner, f"'pattern' does not compile: {error}.") from None
        if "names" not in compiled.groupindex:
            raise _invalid(owner, "'pattern' needs a named group 'names' that holds the list of names.", "Write (?P<names>...).")
        for name, kind in (("scope", NativeScope), ("next_line", NextLine), ("position", NativePosition)):
            value: Any = getattr(self, name)
            try:
                object.__setattr__(self, name, kind(value))
            except ValueError:
                raise _invalid(owner, f"'{name}' must be one of: " + ", ".join(item.value for item in kind) + ".") from None
        if not isinstance(self.header_file, bool) or self.header_file and self.scope is not NativeScope.BEGIN:
            raise _invalid(owner, "'header_file' is a boolean, for a BEGIN form only.")
        if not isinstance(self.names, Mapping):
            raise _invalid(owner, "'names' must map native names to JCCS codes.")
        names: dict[str, tuple[str, ...]] = {}
        for key, value in self.names.items():
            codes: tuple[Any, ...] = (value,) if isinstance(value, str) else tuple(value) if isinstance(value, (list, tuple)) else (None,)
            if not isinstance(key, str) or not key or not codes or any(not isinstance(code, str) or not code for code in codes):
                raise _invalid(owner, "'names' must map native names to a JCCS code or a tuple of codes.")
            names[key] = codes
        object.__setattr__(self, "names", MappingProxyType(names))
        examples: Any = tuple(self.examples) if isinstance(self.examples, (tuple, list)) else None
        if examples is None or any(not isinstance(example, NativeExample) for example in examples):
            raise _invalid(owner, "'examples' must be a tuple of NativeExample.")
        object.__setattr__(self, "examples", examples)

    def compiled(self) -> re.Pattern[str]:
        """
            The pattern, compiled with the case rule of the form.

            Returns
            ----------
            re.Pattern[str]
                The compiled pattern.
        """
        return re.compile(self.pattern, 0 if self.case_sensitive else re.IGNORECASE)


@dataclass(frozen=True)
class Language:
    """
        A language an addon provides (plan 20, section 3): its file kinds with the patterns that claim files, its
        shebang words and its frontend.
        (dataclass)

        Attributes
        ----------
        name : str
            Language name (`python`), unique among the loaded packages.
        kinds : Mapping[str, tuple[str, ...]]
            File kind name -> patterns: an exact file name (`SConstruct`) or a glob (`*.py`, `src/**/*.inl`). The
            first kind is the one `[files] *.x = <language>` gives.
        frontend : Any
            `ref(...)` to the `LanguageFrontend` subclass or instance (or the object itself).
        shebangs : tuple[str, ...]
            Interpreter words of `#!` lines (`python3`), for files without a claimed extension; they claim the first
            kind.
        vocabulary : Any
            `Vocabulary`, `ref(...)` to one, or None to take the frontend's.
        comment_syntax : tuple[str, ...] | None
            Line comment markers of the language (`#`), or None when unknown.
        project_files : tuple[str, ...]
            Small text files of the project the frontend reads to resolve a setting (`pyproject.toml`), relative to the
            project root: JCCS reads them once per run and gives their text to the frontend
            (`LanguageFrontend.project_files`), and their content enters the cache keys of the files of the language.
        native_suppressions : tuple[NativeSuppression, ...]
            Suppression comments of other tools honoured in the files of the language (plan 25, section 6; API
            revision 2).
    """

    name: str
    kinds: Mapping[str, tuple[str, ...]]
    frontend: Any
    shebangs: tuple[str, ...] = ()
    vocabulary: Any = None
    comment_syntax: tuple[str, ...] | None = None
    project_files: tuple[str, ...] = ()
    native_suppressions: tuple[NativeSuppression, ...] = ()

    def __post_init__(self) -> None:
        """
            Validate and normalise the fields.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                A field is invalid.
        """
        owner: str = f"language {self.name!r}"
        if not isinstance(self.name, str) or not IDENTIFIER_PATTERN.fullmatch(self.name):
            raise _invalid(owner, "the name must be snake_case (lower-case letters, digits and '_').")
        if self.name in RESERVED_NAMES:
            raise _invalid(owner, f"'{self.name}' is reserved by JCCS.", "Choose another language name.")
        if not isinstance(self.kinds, Mapping) or not self.kinds:
            raise _invalid(owner, "'kinds' must map at least one kind name to its patterns.", 'Write kinds={"source": ("*.ext",)}.')
        kinds: dict[str, tuple[str, ...]] = {}
        for kind, patterns in self.kinds.items():
            if not isinstance(kind, str) or not IDENTIFIER_PATTERN.fullmatch(kind):
                raise _invalid(owner, f"kind name {kind!r} must be snake_case.")
            items: tuple[str, ...] = _strings(owner, f"kinds[{kind!r}]", patterns)
            if not items:
                raise _invalid(owner, f"kind '{kind}' has no pattern.")
            for pattern in items:
                if any(character.isspace() for character in pattern) or pattern.startswith("/") or ".." in PurePosixPath(pattern).parts:
                    raise _invalid(owner, f"pattern {pattern!r} of kind '{kind}' must be a file name or a relative glob.")
            kinds[kind] = items
        object.__setattr__(self, "kinds", MappingProxyType(kinds))
        shebangs: tuple[str, ...] = _strings(owner, "shebangs", self.shebangs)
        for word in shebangs:
            if not SHEBANG_PATTERN.fullmatch(word):
                raise _invalid(owner, f"shebang word {word!r} must be an interpreter name such as 'python3'.")
        object.__setattr__(self, "shebangs", shebangs)
        if self.frontend is None or isinstance(self.frontend, str):
            raise _invalid(owner, "'frontend' must be ref('module:Class') or the frontend itself.")
        if isinstance(self.vocabulary, str):
            raise _invalid(owner, "'vocabulary' must be a Vocabulary, ref('module:attribute') or None.")
        if self.comment_syntax is not None:
            markers: tuple[str, ...] = (self.comment_syntax,) if isinstance(self.comment_syntax, str) else _strings(owner, "comment_syntax", self.comment_syntax)
            if not markers or any(not marker.strip() or "\n" in marker for marker in markers):
                raise _invalid(owner, "'comment_syntax' must hold one-line, non-empty markers.")
            object.__setattr__(self, "comment_syntax", markers)
        object.__setattr__(self, "project_files", _project_files(owner, self.project_files))
        forms: tuple[Any, ...] = tuple(self.native_suppressions) if isinstance(self.native_suppressions, (list, tuple)) else (None,)
        if any(not isinstance(form, NativeSuppression) for form in forms):
            raise _invalid(owner, "'native_suppressions' must be a tuple of NativeSuppression.")
        if forms and not self.comment_syntax:
            raise _invalid(owner, "native suppression forms need 'comment_syntax'.", "Declare the line comment markers of the language.")
        object.__setattr__(self, "native_suppressions", forms)

    def kind_ids(self) -> tuple[str, ...]:
        """
            Qualified kinds of the language, in declaration order.

            Returns
            ----------
            tuple[str, ...]
                `<language>:<kind>` identifiers.
        """
        return tuple(f"{self.name}:{kind}" for kind in self.kinds)

    def kind_specs(self, package: str) -> tuple[Any, ...]:
        """
            File kinds of the language as JCCS registers them (`sources.languages.kinds.KindSpec`): an exact file name
            claims with strength 3, a glob with 2, a shebang word (first kind) with 1 (plan 20, section 3.2).

            Parameters
            ----------
            package : str
                Addon providing the language.

            Returns
            ----------
            tuple[Any, ...]
                The KindSpec objects.
        """
        from sources.constants import GLOB_STRENGTH, NAME_STRENGTH, SHEBANG_STRENGTH
        from sources.languages.kinds import Claim, KindSpec

        specs: list[Any] = []
        for position, (kind, patterns) in enumerate(self.kinds.items()):
            claims: list[Claim] = [
                Claim(pattern, GLOB_STRENGTH if set(pattern) & GLOB_CHARACTERS or "/" in pattern else NAME_STRENGTH)
                for pattern in patterns
            ]
            if position == 0:
                claims.extend(Claim(word, SHEBANG_STRENGTH) for word in self.shebangs)
            specs.append(KindSpec(f"{self.name}:{kind}", self.name, kind, tuple(claims), package))
        return tuple(specs)


@dataclass(frozen=True)
class ConfigKey:
    """
        One key of the `[addon:<name>]` section of `jccs.ini` (plan 18, section 7.3), typed like a rule argument.
        (dataclass)

        Attributes
        ----------
        name : str
            Key name (snake_case).
        type : ArgumentType
            Value type (a string such as "int" is accepted and converted).
        default : Any
            Value when the key is absent (None: no value).
        minimum : float | None
            Smallest accepted number (int, float, list items).
        maximum : float | None
            Largest accepted number.
        choices : tuple[str, ...]
            Accepted values of an `enum` key.
        description : str
            One line shown in the generated configuration template.
    """

    name: str
    type: ArgumentType
    default: Any = None
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()
    description: str = ""

    def __post_init__(self) -> None:
        """
            Validate and normalise the fields.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                A field is invalid.
        """
        owner: str = f"config key {self.name!r}"
        if not isinstance(self.name, str) or not IDENTIFIER_PATTERN.fullmatch(self.name):
            raise _invalid(owner, "the name must be snake_case.")
        try:
            kind: ArgumentType = ArgumentType(self.type)
        except ValueError:
            raise _invalid(owner, f"unknown type {self.type!r}.", "Expected one of: " + ", ".join(item.value for item in ArgumentType) + ".") from None
        object.__setattr__(self, "type", kind)
        _text(owner, "description", self.description, required=False)
        choices: tuple[str, ...] = _strings(owner, "choices", self.choices)
        object.__setattr__(self, "choices", choices)
        if kind is ArgumentType.ENUM and not choices:
            raise _invalid(owner, "an enum key needs 'choices'.")
        if choices and kind not in (ArgumentType.ENUM, ArgumentType.LIST):
            raise _invalid(owner, f"'choices' only applies to enum and list keys, not {kind.value}.")
        for label, bound in (("minimum", self.minimum), ("maximum", self.maximum)):
            if bound is None:
                continue
            if kind not in BOUNDED_TYPES:
                raise _invalid(owner, f"'{label}' only applies to int, float and list keys, not {kind.value}.")
            if isinstance(bound, bool) or not isinstance(bound, int | float):
                raise _invalid(owner, f"'{label}' must be a number.")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise _invalid(owner, f"minimum {self.minimum} is greater than maximum {self.maximum}.")
        self._check_default(owner, kind)

    def _check_default(self, owner: str, kind: ArgumentType) -> None:
        """
            Refuse a default of the wrong type or out of range; lists become tuples.

            Parameters
            ----------
            owner : str
                Label for messages.
            kind : ArgumentType
                The key type.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                The default does not fit the key.
        """
        value: Any = self.default
        if value is None:
            return
        accepted: tuple[type, ...] = DEFAULT_TYPES[kind]
        if not isinstance(value, accepted) or (isinstance(value, bool) and kind is not ArgumentType.BOOL):
            raise _invalid(owner, f"default {value!r} is not a valid {kind.value} value.")
        if kind is ArgumentType.ENUM and value not in self.choices:
            raise _invalid(owner, f"default {value!r} is not one of the choices.")
        if kind is ArgumentType.REGEX:
            try:
                re.compile(value)
            except re.error as error:
                raise _invalid(owner, f"default {value!r} is not a valid regular expression: {error}.") from None
        if isinstance(value, list):
            object.__setattr__(self, "default", tuple(value))
        if kind in (ArgumentType.INT, ArgumentType.FLOAT):
            if self.minimum is not None and value < self.minimum:
                raise _invalid(owner, f"default {value} is below the minimum {self.minimum}.")
            if self.maximum is not None and value > self.maximum:
                raise _invalid(owner, f"default {value} is above the maximum {self.maximum}.")

    def spec(self) -> Any:
        """
            The key as a JCCS value specification (`sources.rules.arguments.ArgumentSpec`), used by the configuration
            reader.

            Returns
            ----------
            Any
                The ArgumentSpec.
        """
        from sources.rules.arguments import ArgumentSpec

        return ArgumentSpec(self.name, self.type, self.default, self.minimum, self.maximum, self.choices, description=self.description)


@dataclass(frozen=True, kw_only=True)
class Addon:
    """
        The manifest of an addon (plan 18, section 4.1): what the entry point `jccs.addons` of the distribution
        `jccs-<name>` points to. Heavy parts are lazy references (`ref`), so that importing the manifest is cheap.
        (dataclass)

        Attributes
        ----------
        name : str
            Addon name: entry point name and distribution suffix (`jccs-<name>`), prefix of its qualified names.
        api : int | tuple[int, int]
            `jccs_api` major version it is written for, or (major, minimum revision).
        title : str
            Display name.
        summary : str
            One line shown by `jccs addons` and `--list-presets`.
        homepage : str | None
            Project page URL.
        issues : str | None
            Where to report bugs (URL), printed with every internal error of the addon.
        docs_url : str | None
            Rule documentation URL template with `{category}`, `{name}`, `{code}`, `{id}`.
        languages : tuple[Language, ...]
            Languages it provides.
        primitives : LazyRef | None
            Reference to a sequence of primitive instances.
        fixers : LazyRef | None
            Reference to a sequence of fixer instances.
        rulesets : str | None
            Package-data directory of the rulesets (`<set>/ruleset.ini`, `<set>/<category>/<name>.ini`), relative to
            the package of the manifest module.
        presets : str | None
            Package-data directory of the presets (`<name>.ini`).
        config : tuple[ConfigKey, ...]
            Keys of `[addon:<name>]`.
        errors : LazyRef | None
            Reference to the module of the addon errors (for `jccs explain <code>`).
        selftest : LazyRef | None
            Reference to a function returning `SelfTestCase`s.
        requires : tuple[str, ...]
            Other addons it needs, with PEP 440 constraints (`"cpp>=1.0"`).
        validate_settings : LazyRef | None
            Reference to a function `(values: Mapping[str, Any]) -> None` that validates the typed `[addon:<name>]`
            values beyond their types when the configuration is loaded, and raises a `ConfigError` subclass of the addon
            (with `key=` the key at fault) for a bad value.
        module : str
            Module that created the manifest (recorded automatically); package data is found next to it.
    """

    name: str
    api: int | tuple[int, int]
    title: str
    summary: str
    homepage: str | None = None
    issues: str | None = None
    docs_url: str | None = None
    languages: tuple[Language, ...] = ()
    primitives: LazyRef | None = None
    fixers: LazyRef | None = None
    rulesets: str | None = None
    presets: str | None = None
    config: tuple[ConfigKey, ...] = ()
    errors: LazyRef | None = None
    selftest: LazyRef | None = None
    requires: tuple[str, ...] = ()
    validate_settings: LazyRef | None = None
    module: str = field(default="", compare=False)

    def __post_init__(self) -> None:
        """
            Validate and normalise the static fields; references are left unresolved.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                A field is invalid.
        """
        owner: str = f"addon {self.name!r}"
        if not isinstance(self.name, str) or not ADDON_NAME_PATTERN.fullmatch(self.name):
            raise _invalid(owner, "the name must be lower-case letters and digits, words joined by '-'.")
        if self.name in RESERVED_NAMES:
            raise _invalid(owner, f"'{self.name}' is reserved by JCCS.", "Choose another addon name (the distribution is jccs-<name>).")
        self._check_api(owner)
        _text(owner, "title", self.title)
        _text(owner, "summary", self.summary)
        for label in ("homepage", "issues"):
            value: Any = getattr(self, label)
            if value is not None:
                _text(owner, label, value)
                if not value.startswith(("https://", "http://")):
                    raise _invalid(owner, f"'{label}' must be an http(s) URL.")
        self._check_docs_url(owner)
        self._check_languages(owner)
        for label in REFERENCE_FIELDS:
            value = getattr(self, label)
            if value is not None and not isinstance(value, LazyRef):
                raise _invalid(owner, f"'{label}' must be ref('module:attribute'), not {type(value).__name__}.", "Heavy parts are lazy references, imported only when used.")
        for label in ("rulesets", "presets"):
            value = getattr(self, label)
            if value is not None:
                _text(owner, label, value)
                path: PurePosixPath = PurePosixPath(value)
                if path.is_absolute() or ".." in path.parts or "\\" in value:
                    raise _invalid(owner, f"'{label}' must be a directory relative to the package of the manifest.")
        self._check_config(owner)
        self._check_requires(owner)
        if not isinstance(self.module, str):
            raise _invalid(owner, "'module' must be a module name.")
        if not self.module:
            object.__setattr__(self, "module", _calling_module())

    def _check_api(self, owner: str) -> None:
        """
            Refuse an `api` that is not a major version or a (major, revision) pair.

            Parameters
            ----------
            owner : str
                Label for messages.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                The value is malformed.
        """
        value: Any = self.api
        parts: tuple[Any, ...] = (value,) if not isinstance(value, tuple | list) else tuple(value)
        if not 1 <= len(parts) <= 2 or any(isinstance(part, bool) or not isinstance(part, int) or part < 0 for part in parts) or parts[0] < 1:
            raise _invalid(owner, f"'api' must be a major version (1) or (major, revision), not {value!r}.")
        object.__setattr__(self, "api", parts[0] if len(parts) == 1 else (parts[0], parts[1]))

    def _check_docs_url(self, owner: str) -> None:
        """
            Refuse a `docs_url` that is not a URL template with known placeholders.

            Parameters
            ----------
            owner : str
                Label for messages.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                The template is invalid.
        """
        if self.docs_url is None:
            return
        _text(owner, "docs_url", self.docs_url)
        if not self.docs_url.startswith(("https://", "http://")):
            raise _invalid(owner, "'docs_url' must be an http(s) URL.")
        try:
            fields: set[str] = {name for _, name, _, _ in string.Formatter().parse(self.docs_url) if name is not None}
        except ValueError as error:
            raise _invalid(owner, f"'docs_url' is not a valid template: {error}.") from None
        unknown: set[str] = fields - DOCS_URL_FIELDS
        if unknown:
            raise _invalid(owner, "'docs_url' uses unknown placeholder(s): " + ", ".join(sorted(unknown)) + ".",
                           "Use {category}, {name}, {code}, {id} or {set}.")

    def _check_languages(self, owner: str) -> None:
        """
            Refuse languages that are not `Language` objects or share a name.

            Parameters
            ----------
            owner : str
                Label for messages.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                A language is invalid or repeated.
        """
        if isinstance(self.languages, Language) or not isinstance(self.languages, Sequence):
            raise _invalid(owner, "'languages' must be a tuple of Language.", "Write languages=(Language(...),).")
        languages: tuple[Any, ...] = tuple(self.languages)
        seen: set[str] = set()
        for language in languages:
            if not isinstance(language, Language):
                raise _invalid(owner, f"'languages' holds {type(language).__name__}, expected Language.")
            if language.name in seen:
                raise _invalid(owner, f"language '{language.name}' is declared twice.")
            seen.add(language.name)
        object.__setattr__(self, "languages", languages)

    def _check_config(self, owner: str) -> None:
        """
            Refuse config keys that are not `ConfigKey` objects or share a name.

            Parameters
            ----------
            owner : str
                Label for messages.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                A key is invalid or repeated.
        """
        if isinstance(self.config, ConfigKey) or not isinstance(self.config, Sequence):
            raise _invalid(owner, "'config' must be a tuple of ConfigKey.", "Write config=(ConfigKey(...),).")
        keys: tuple[Any, ...] = tuple(self.config)
        seen: set[str] = set()
        for key in keys:
            if not isinstance(key, ConfigKey):
                raise _invalid(owner, f"'config' holds {type(key).__name__}, expected ConfigKey.")
            if key.name in seen:
                raise _invalid(owner, f"config key '{key.name}' is declared twice.")
            seen.add(key.name)
        object.__setattr__(self, "config", keys)

    def _check_requires(self, owner: str) -> None:
        """
            Refuse malformed requirements, a requirement on the addon itself, or the same addon twice.

            Parameters
            ----------
            owner : str
                Label for messages.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            AddonLoadError
                A requirement is invalid.
        """
        requires: tuple[str, ...] = _strings(owner, "requires", self.requires)
        seen: set[str] = set()
        for requirement in requires:
            match: re.Match[str] | None = REQUIREMENT_PATTERN.fullmatch(requirement.strip())
            if match is None:
                raise _invalid(owner, f"requirement {requirement!r} must be '<addon>' or '<addon><specifier>' such as 'cpp>=1.0'.")
            name: str = match.group("name")
            if name == self.name:
                raise _invalid(owner, "an addon cannot require itself.")
            if name in RESERVED_NAMES:
                raise _invalid(owner, f"requirement '{name}' is not an addon name.")
            if name in seen:
                raise _invalid(owner, f"addon '{name}' is required twice.")
            seen.add(name)
        object.__setattr__(self, "requires", requires)

    @property
    def api_version(self) -> tuple[int, int]:
        """
            API major version and minimum revision the addon needs.

            Returns
            ----------
            tuple[int, int]
                (major, revision); the revision is 0 when `api` is a bare major.
        """
        return self.api if isinstance(self.api, tuple) else (self.api, 0)

    @property
    def required_names(self) -> tuple[str, ...]:
        """
            Names of the required addons, without their constraints.

            Returns
            ----------
            tuple[str, ...]
                The names, in declaration order.
        """
        return tuple(match.group("name") for match in (REQUIREMENT_PATTERN.fullmatch(item.strip()) for item in self.requires) if match is not None)

    def references(self) -> Iterator[tuple[str, LazyRef]]:
        """
            Every lazy reference of the manifest, with the field that holds it.

            Returns
            ----------
            Iterator[tuple[str, LazyRef]]
                (field label, reference), e.g. ("languages.python.frontend", ref).
        """
        for language in self.languages:
            for label in ("frontend", "vocabulary"):
                value: Any = getattr(language, label)
                if isinstance(value, LazyRef):
                    yield f"languages.{language.name}.{label}", value
        for label in REFERENCE_FIELDS:
            value = getattr(self, label)
            if value is not None:
                yield label, value

    def package_directory(self) -> Path | None:
        """
            Directory of the package that holds the manifest module, where package data is looked up.

            Returns
            ----------
            Path | None
                The directory, or None when the module cannot be located.
        """
        if not self.module:
            return None
        module: ModuleType | None = sys.modules.get(self.module)
        origin: str | None = getattr(module, "__file__", None) if module is not None else None
        if origin is None:
            try:
                spec: Any = importlib.util.find_spec(self.module)
            except (ImportError, ValueError):
                return None
            origin = spec.origin if spec is not None else None
        return Path(origin).resolve().parent if origin else None

    def data_directory(self, relative: str | None) -> Path | None:
        """
            Absolute directory of a package-data path of the manifest (`rulesets`, `presets`).

            Parameters
            ----------
            relative : str | None
                The path as written in the manifest.

            Returns
            ----------
            Path | None
                The directory (it may not exist), or None when `relative` is None or the package is unknown.
        """
        base: Path | None = self.package_directory()
        if relative is None or base is None:
            return None
        return base / relative
