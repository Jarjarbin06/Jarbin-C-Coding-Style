from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from sources.configs.ini import IniDocument, IniSection, parse_ini
from sources.constants import (
    BUILTIN_PACKAGE,
    BUILTIN_RULESETS_DIRECTORY,
    IDENTIFIER_PATTERN,
    VANILLA_LANGUAGES,
    RULESET_FILE_NAME,
)
from sources.errors.config import RuleDefinitionError


# Keys of the `[ruleset]` section of a `ruleset.ini`.
RULESET_KEYS: frozenset[str] = frozenset({"name", "language", "title", "summary", "code_prefix", "default", "silent", "follows"})

# Keys of the `[standard]` section of a `ruleset.ini` and of a rule file (schema 4).
STANDARD_KEYS: frozenset[str] = frozenset({"name", "version", "url", "ref"})

# Separator between the package and the set of a qualified ruleset name (`jccs:linux`).
PACKAGE_SEPARATOR: str = ":"

# Separator between a language and a set in a `--ruleset` value (`c=linux`).
LANGUAGE_SEPARATOR: str = "="


@dataclass(frozen=True, slots=True)
class StandardInfo:
    """
        `[standard]` section: the published style guide a ruleset (or one of its rules) follows (plan 22, section 3.1).
        (dataclass)

        Attributes
        ----------
        name : str
            Name of the guide.
        version : str
            Version of the guide ("" when unknown).
        url : str
            Link to the guide ("" when unknown).
        ref : str
            Section of the guide a rule cites ("" for a ruleset).
    """

    name: str = ""
    version: str = ""
    url: str = ""
    ref: str = ""


@dataclass(frozen=True, slots=True)
class Ruleset:
    """
        A named collection of rules of one language that implements one convention (plan 22, section 3).
        (dataclass)

        Attributes
        ----------
        package : str
            Who provides it (`jccs` for the built-in sets).
        name : str
            Set name, unique inside its package.
        language : str
            Language its rules check.
        title : str
            Display name.
        summary : str
            One line shown by `rule --list-rulesets`, `init` and the UI.
        standard : StandardInfo
            The published guide it follows.
        code_prefix : str
            Prefix of every rule code of the set (SET-07).
        default : bool
            Whether it is the default set of its language.
        silent : tuple[str, ...]
            Categories on which its guide says nothing (SET-15).
        directory : Path
            Folder holding `ruleset.ini` and the `<category>/<name>.ini` rule files.
        follows : tuple[str, str] | None
            `(language, set)` of `follows = <language>=<set>`: a default set that is selected only while that
            language uses that set (the Makefile rules of `jccs:make` follow `c=epitech`), or None.
    """

    package: str
    name: str
    language: str
    title: str
    summary: str
    standard: StandardInfo
    code_prefix: str
    default: bool
    silent: tuple[str, ...]
    directory: Path
    follows: tuple[str, str] | None = None

    @property
    def qualified(self) -> str:
        """
            Qualified name of the set.

            Returns
            ----------
            str
                `<package>:<name>` (`jccs:linux`).
        """
        return f"{self.package}{PACKAGE_SEPARATOR}{self.name}"


def _list(section: IniSection | None, key: str) -> tuple[str, ...]:
    """
        Comma-separated list value of a section.

        Parameters
        ----------
        section : IniSection | None
            The section (None: no section).
        key : str
            The key.

        Returns
        ----------
        tuple[str, ...]
            The items, without blanks.
    """
    text: str = (section.text(key) if section is not None else None) or ""
    return tuple(item.strip() for item in text.split(",") if item.strip())


def read_standard(section: IniSection | None, display: str) -> StandardInfo:
    """
        Read a `[standard]` section.

        Parameters
        ----------
        section : IniSection | None
            The section (None: no section).
        display : str
            File name for error messages.

        Returns
        ----------
        StandardInfo
            The guide reference.

        Raises
        ----------
        RuleDefinitionError
            The section has an unknown key.
    """
    if section is None:
        return StandardInfo()
    for key in section.entries:
        if key not in STANDARD_KEYS:
            raise RuleDefinitionError(f"Unknown key '{key}' in [standard].", "Expected one of: " + ", ".join(sorted(STANDARD_KEYS)) + ".", path=display, line=section.entries[key].line)
    return StandardInfo(section.text("name") or "", section.text("version") or "", section.text("url") or "", section.text("ref") or "")


def load_ruleset(directory: Path, package: str, languages: Iterable[str] = VANILLA_LANGUAGES) -> Ruleset:
    """
        Load the `ruleset.ini` of a ruleset folder.

        Parameters
        ----------
        directory : Path
            The ruleset folder.
        package : str
            Package providing the set.
        languages : Iterable[str]
            Languages a set may belong to (vanilla, plus the languages of the loaded addons).

        Returns
        ----------
        Ruleset
            The set.

        Raises
        ----------
        RuleDefinitionError
            The file is missing or invalid, or its name does not match its folder.
        IniSyntaxError
            The file breaks the INI dialect.
    """
    path: Path = directory / RULESET_FILE_NAME
    display: str = str(path)
    try:
        text: str = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise RuleDefinitionError(f"Cannot read the ruleset file: {error}.", path=display) from None
    document: IniDocument = parse_ini(text, display)
    for name in document.sections:
        if name not in ("ruleset", "standard"):
            raise RuleDefinitionError(f"Unknown section [{name}].", "Expected [ruleset] and [standard].", path=display)
    section: IniSection | None = document.sections.get("ruleset")
    if section is None:
        raise RuleDefinitionError("Missing [ruleset] section.", path=display)
    for key in section.entries:
        if key not in RULESET_KEYS:
            raise RuleDefinitionError(f"Unknown key '{key}' in [ruleset].", "Expected one of: " + ", ".join(sorted(RULESET_KEYS)) + ".", path=display, line=section.entries[key].line)
    name: str = section.text("name") or ""
    if name != directory.name or not IDENTIFIER_PATTERN.fullmatch(name):
        raise RuleDefinitionError(f"Ruleset name '{name}' does not match its folder '{directory.name}'.", path=display, line=section.line)
    language: str = section.text("language") or ""
    known: tuple[str, ...] = tuple(languages)
    if language not in known:
        raise RuleDefinitionError(f"Unknown language '{language}'.", "Expected one of: " + ", ".join(known) + ".", path=display, line=section.line)
    prefix: str = section.text("code_prefix") or ""
    if not prefix:
        raise RuleDefinitionError("The ruleset has no code_prefix.", "Set 'code_prefix = <PREFIX>-'.", path=display, line=section.line)
    default: str = (section.text("default") or "false").lower()
    if default not in ("true", "false"):
        raise RuleDefinitionError(f"Invalid default '{default}'.", "Expected true or false.", path=display, line=section.line)
    follows_text: str = (section.text("follows") or "").strip()
    follows: tuple[str, str] | None = None
    if follows_text:
        followed_language, separator, followed_set = follows_text.partition(LANGUAGE_SEPARATOR)
        if not separator or followed_language.strip() not in known or not IDENTIFIER_PATTERN.fullmatch(followed_set.strip()):
            raise RuleDefinitionError(f"Invalid follows '{follows_text}'.", "Expected <language>=<set>, e.g. c=epitech.", path=display, line=section.entries["follows"].line)
        follows = (followed_language.strip(), followed_set.strip())
    return Ruleset(
        package=package,
        name=name,
        language=language,
        title=section.text("title") or name,
        summary=section.text("summary") or "",
        standard=read_standard(document.sections.get("standard"), display),
        code_prefix=prefix,
        default=default == "true",
        silent=_list(section, "silent"),
        directory=directory,
        follows=follows,
    )


def builtin_rulesets() -> tuple[Ruleset, ...]:
    """
        The rulesets shipped with JCCS (`sources/rules/sets/<set>/`).

        Returns
        ----------
        tuple[Ruleset, ...]
            The sets, sorted by name.

        Raises
        ----------
        RuleDefinitionError
            A `ruleset.ini` is missing or invalid.
    """
    if not BUILTIN_RULESETS_DIRECTORY.is_dir():
        return ()
    folders: list[Path] = sorted(path for path in BUILTIN_RULESETS_DIRECTORY.iterdir() if path.is_dir() and not path.name.startswith(("_", ".")))
    return tuple(load_ruleset(folder, BUILTIN_PACKAGE) for folder in folders)


class RulesetRegistry:
    """
        Every known ruleset, by qualified name, with the default set of each language (plan 22, section 5). Packages
        other than `jccs` (addons, plan 21) add their sets the same way.

        Attributes
        ----------
        rulesets : Mapping[str, Ruleset]
            Sets by qualified name, sorted.
    """

    def __init__(self, rulesets: Iterable[Ruleset]) -> None:
        """
            Index the sets.

            Parameters
            ----------
            rulesets : Iterable[Ruleset]
                The sets.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            RuleDefinitionError
                Two sets share a qualified name, two sets of a language share a code prefix, or a language has two
                default sets.
        """
        indexed: dict[str, Ruleset] = {}
        prefixes: dict[tuple[str, str], str] = {}
        defaults: dict[str, str] = {}
        for ruleset in rulesets:
            if ruleset.qualified in indexed:
                raise RuleDefinitionError(f"Ruleset '{ruleset.qualified}' is defined twice.", path=str(ruleset.directory))
            other: str | None = prefixes.get((ruleset.language, ruleset.code_prefix))
            if other is not None:
                raise RuleDefinitionError(f"Rulesets '{other}' and '{ruleset.qualified}' share the code prefix '{ruleset.code_prefix}'.", path=str(ruleset.directory))
            if ruleset.default and ruleset.language in defaults:
                raise RuleDefinitionError(f"Language '{ruleset.language}' has two default rulesets: '{defaults[ruleset.language]}' and '{ruleset.qualified}'.", path=str(ruleset.directory))
            indexed[ruleset.qualified] = ruleset
            prefixes[(ruleset.language, ruleset.code_prefix)] = ruleset.qualified
            if ruleset.default:
                defaults[ruleset.language] = ruleset.qualified
        self.rulesets: Mapping[str, Ruleset] = MappingProxyType(dict(sorted(indexed.items())))
        self._defaults: Mapping[str, str] = MappingProxyType(defaults)

    @classmethod
    def builtin(cls) -> "RulesetRegistry":
        """
            Registry of the built-in sets.

            Returns
            ----------
            RulesetRegistry
                The registry.
        """
        return cls(builtin_rulesets())

    @property
    def languages(self) -> tuple[str, ...]:
        """
            Languages that have at least one set.

            Returns
            ----------
            tuple[str, ...]
                The languages, sorted.
        """
        return tuple(sorted({ruleset.language for ruleset in self.rulesets.values()}))

    def of_language(self, language: str) -> tuple[Ruleset, ...]:
        """
            Sets of one language.

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            tuple[Ruleset, ...]
                The sets, sorted by qualified name.
        """
        return tuple(ruleset for ruleset in self.rulesets.values() if ruleset.language == language)

    def default(self, language: str) -> Ruleset | None:
        """
            Default set of a language.

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            Ruleset | None
                The set marked `default`, else the only set of the language, else None.
        """
        if language in self._defaults:
            return self.rulesets[self._defaults[language]]
        candidates: tuple[Ruleset, ...] = self.of_language(language)
        return candidates[0] if len(candidates) == 1 else None

    def find(self, name: str, language: str | None = None) -> tuple[Ruleset, ...]:
        """
            Sets a bare or qualified name designates.

            Parameters
            ----------
            name : str
                `<set>` or `<package>:<set>`.
            language : str | None
                Only sets of this language (None: every language).

            Returns
            ----------
            tuple[Ruleset, ...]
                Matching sets (several when a bare name exists in several languages or packages).
        """
        text: str = name.strip()
        matches: list[Ruleset] = []
        for ruleset in self.rulesets.values():
            if language is not None and ruleset.language != language:
                continue
            if text in (ruleset.qualified, ruleset.name):
                matches.append(ruleset)
        return tuple(matches)

    def names_hint(self, language: str | None = None) -> str:
        """
            Hint listing the sets, for unknown-set errors.

            Parameters
            ----------
            language : str | None
                Only sets of this language (None: every language).

            Returns
            ----------
            str
                `Known rulesets of c: epitech, gnu, linux.` (or of every language).
        """
        names: list[str] = sorted(ruleset.name for ruleset in self.rulesets.values() if language is None or ruleset.language == language)
        scope: str = f" of {language}" if language is not None else ""
        return f"Known rulesets{scope}: " + (", ".join(names) or "none") + "."

    def selection(self, chosen: Mapping[str, str] | None = None) -> "RulesetSelection":
        """
            Selection of one set per language: the chosen ones (already validated, qualified), else the defaults. A
            default set that `follows` another language is selected only while that language uses the followed set
            (`jccs:make` with `c=epitech`); otherwise its language has no set and no rule of it runs, unless chosen.

            Parameters
            ----------
            chosen : Mapping[str, str] | None
                Qualified set per language.

            Returns
            ----------
            RulesetSelection
                The selection.
        """
        given: Mapping[str, str] = chosen or {}
        sets: dict[str, str] = {}
        followers: list[Ruleset] = []
        for language in self.languages:
            default: Ruleset | None = self.default(language)
            if language in given:
                sets[language] = given[language]
            elif default is not None and default.follows is not None:
                followers.append(default)
            elif default is not None:
                sets[language] = default.qualified
        for follower in followers:
            followed: str | None = sets.get(follower.follows[0]) if follower.follows is not None else None
            if follower.follows is not None and followed is not None and followed.partition(PACKAGE_SEPARATOR)[2] == follower.follows[1]:
                sets[follower.language] = follower.qualified
        return RulesetSelection(MappingProxyType(dict(sorted(sets.items()))), MappingProxyType({language: qualified for language, qualified in sets.items() if language in self._defaults and self._defaults[language] != qualified}))


@dataclass(frozen=True, slots=True)
class RulesetSelection:
    """
        The set each language uses for one run (plan 22, section 5.2).
        (dataclass)

        Attributes
        ----------
        sets : Mapping[str, str]
            Qualified set per language.
        non_default : Mapping[str, str]
            The entries of `sets` that are not the default set of their language (text report header).
    """

    sets: Mapping[str, str]
    non_default: Mapping[str, str]

    @property
    def qualified(self) -> frozenset[str]:
        """
            Qualified names of the selected sets.

            Returns
            ----------
            frozenset[str]
                The names.
        """
        return frozenset(self.sets.values())

    def names(self) -> frozenset[str]:
        """
            Bare names of the selected sets (for the `rulesets =` restriction of custom rules).

            Returns
            ----------
            frozenset[str]
                The names.
        """
        return frozenset(value.partition(PACKAGE_SEPARATOR)[2] for value in self.sets.values())

    def text(self) -> str:
        """
            `c=linux, python=pep8`: bare set per language (reports, history).

            Returns
            ----------
            str
                The text.
        """
        return ", ".join(f"{language}={qualified.partition(PACKAGE_SEPARATOR)[2]}" for language, qualified in self.sets.items())


def parse_ruleset_values(registry: RulesetRegistry, values: Iterable[str]) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """
        Resolve `--ruleset` values or `[rulesets]` entries written as `<set>` or `<language>=<set>` (SET-13).

        Parameters
        ----------
        registry : RulesetRegistry
            Known sets.
        values : Iterable[str]
            The values.

        Returns
        ----------
        tuple[dict[str, str], list[tuple[str, str]]]
            Qualified set per language, and the problems as (message, hint).
    """
    chosen: dict[str, str] = {}
    problems: list[tuple[str, str]] = []
    for value in values:
        language, separator, name = value.strip().partition(LANGUAGE_SEPARATOR)
        if not separator:
            language, name = "", language
        language, name = language.strip(), name.strip()
        known: tuple[str, ...] = tuple(dict.fromkeys((*VANILLA_LANGUAGES, *registry.languages)))
        if language and language not in known:
            problems.append((f"Unknown language '{language}' in ruleset '{value}'.", "Expected one of: " + ", ".join(known) + "."))
            continue
        matches: tuple[Ruleset, ...] = registry.find(name, language or None)
        if not matches:
            problems.append((f"Unknown ruleset '{value}'.", registry.names_hint(language or None)))
            continue
        if len(matches) > 1:
            listed: str = ", ".join(f"{ruleset.language} ({ruleset.qualified})" for ruleset in matches)
            problems.append((f"Ruleset '{name}': which language? {listed}.", f"Write <language>={name}."))
            continue
        chosen[matches[0].language] = matches[0].qualified
    return chosen, problems
