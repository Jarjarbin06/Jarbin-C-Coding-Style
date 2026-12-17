"""
    The test kit of addons (plan 19, section 8; plan 18, section 12.2). Every `check_*` helper returns the problems it
    found as sentences (an empty tuple means the contract holds), so it fits any assertion style; `addon_contract_suite`
    wraps them in a JarTest group. With `addon=None` the helpers check vanilla JCCS (C and Make). Nothing here reads the
    user's global directory or the installed entry points.
"""
import ast
import importlib.util
import io
import json
import re
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import Any

from jccs_api import API_REVISION, API_VERSION
from jccs_api._rulesets import addon_set, package_catalog, ruleset_folders
from jccs_api.addon import Addon, Language, LazyRef
from sources.addons.examples import run_addon_rule_examples
from sources.analysis.source import SourceFile, build_source_file
from sources.constants import (
    CONFIG_FILE_NAME,
    BUILTIN_PACKAGE,
    IDENTIFIER_PATTERN,
    PACKAGE_SEPARATOR,
    PROJECT_DIRECTORY_NAME,
    RULESET_FILE_NAME,
)
from sources.diagnostics.model import Diagnostic
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.engine.examples import ExampleResult, run_rule_examples
from sources.engine.outcome import Outcome
from sources.enums import FixApplicability, Layer
from sources.errors.addons import AddonLoadError
from sources.errors.base import JccsError, error_message
from sources.fixers.base import Fixer
from sources.fixers.engine import FixOptions, FixOutcome, analysis_of, fix_project
from sources.fixers.model import Fix
from sources.languages.frontend import Health, LanguageFrontend, LanguageIndex, Unit, Verifier, Vocabulary
from sources.languages.kinds import VANILLA_KIND_REGISTRY
from sources.languages.model import Token
from sources.languages.registry import VANILLA_LANGUAGES
from sources.rules.arguments import ArgumentSpec
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.primitives.base import Primitive
from sources.rules.primitives.registry import PRIMITIVES
from sources.services import Services


__all__ = [
    "CheckResult",
    "FixResult",
    "SelfTestCase",
    "addon_contract_suite",
    "check_fixers",
    "check_frontend",
    "check_manifest",
    "check_primitives",
    "check_rules",
    "run_check",
    "run_fix",
]


# Self-test case identifier: no space and no `/` (it becomes a segment of `addons/<name>/selftest/<id>`).
CASE_ID_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")

# Inputs every frontend must analyse without raising (plan 20, section 4.1), besides the truncated samples.
BROKEN_INPUTS: tuple[bytes, ...] = (b"", b"\n\n\n", b"\x00\x01\x02\xff", b"\xff\xfe\xfd", b"(((([[[{{{", b"}}}])))", b"\t \r\r\n\x0c", b"\"'`")

# Words of the example problems that come from fixes (`sources/engine/examples.py`).
FIX_PROBLEM_PATTERN: re.Pattern[str] = re.compile(r"^(fix |fixes |fixing )")

# A `key = value` (or `key: value`) line of a configuration file; group 1 is the key.
KEY_PATTERN: re.Pattern[str] = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_.]*)\s*[=:]")

# Top-level packages never scanned for `sources` imports: JCCS itself.
JCCS_PACKAGES: frozenset[str] = frozenset({"jccs_api", "sources"})

# Package of the Python standard library and of built-in modules (origins that are not addon code).
NON_SOURCE_ORIGINS: frozenset[str] = frozenset({"built-in", "frozen"})


@dataclass(frozen=True, slots=True)
class SelfTestCase:
    """
        One self-test case of an addon, returned by the function of the manifest `selftest` reference and run by
        `jccs addons --test` (plan 18, section 12.3).
        (dataclass)

        Attributes
        ----------
        id : str
            Identifier, unique in the addon (`addons/<name>/selftest/<id>`).
        description : str
            One line saying what is checked.
        run : Callable[[], None]
            The check: returns on success, raises AssertionError with a message on failure.
    """

    id: str
    description: str
    run: Callable[[], None]

    def __post_init__(self) -> None:
        """
            Validate the fields.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                The id or the description is malformed, or `run` is not callable.
        """
        if not isinstance(self.id, str) or not CASE_ID_PATTERN.fullmatch(self.id):
            raise ValueError(f"Invalid self-test case id {self.id!r}: letters, digits, '_', '.' and '-' only.")
        if not isinstance(self.description, str) or not self.description.strip() or "\n" in self.description:
            raise ValueError(f"Self-test case '{self.id}' needs a one-line description.")
        if not callable(self.run):
            raise ValueError(f"Self-test case '{self.id}': 'run' must be callable.")


@dataclass(frozen=True, slots=True)
class CheckResult:
    """
        Result of an in-memory `jccs check` (`run_check`).
        (dataclass)

        Attributes
        ----------
        diagnostics : tuple[Diagnostic, ...]
            Every diagnostic, sorted like a report.
        outcome : Outcome
            Exit code and its explanation.
        report : CheckReport
            The full report (configuration, plan, project, timings).
    """

    diagnostics: tuple[Diagnostic, ...]
    outcome: Outcome
    report: CheckReport

    @property
    def codes(self) -> tuple[str, ...]:
        """
            `path:line:rule` of every diagnostic, for compact assertions.

            Returns
            ----------
            tuple[str, ...]
                The keys, in report order.
        """
        return tuple(f"{diagnostic.location.path}:{diagnostic.location.line}:{diagnostic.rule_id}" for diagnostic in self.diagnostics)

    @property
    def suppressed(self) -> tuple[Diagnostic, ...]:
        """
            Diagnostics an inline directive suppresses (plan 25; API revision 2): each has `suppressed` set, with the
            form (`jccs` or the tool of a native form), the scope, the line of the directive and its reason. They are
            not in `diagnostics`.

            Returns
            ----------
            tuple[Diagnostic, ...]
                The suppressed diagnostics, sorted like a report.
        """
        return tuple(getattr(self.report.result, "suppressed", ()))

    @property
    def suppressed_codes(self) -> tuple[str, ...]:
        """
            `path:line:rule@form` of every suppressed diagnostic, for compact assertions on native forms.

            Returns
            ----------
            tuple[str, ...]
                The keys, in report order.
        """
        return tuple(f"{item.location.path}:{item.location.line}:{item.rule_id}@{item.suppressed.form if item.suppressed is not None else ''}"
                     for item in self.suppressed)


@dataclass(frozen=True, slots=True)
class FixResult:
    """
        Result of an in-memory `jccs check --fix` (`run_fix`).
        (dataclass)

        Attributes
        ----------
        files : Mapping[str, str]
            Text of every file after fixing, by path.
        applied : tuple[Fix, ...]
            Fixes applied, in path order.
        converged : bool
            Whether fixing reached a fixpoint.
        diagnostics : tuple[Diagnostic, ...]
            Diagnostics left after fixing.
    """

    files: Mapping[str, str]
    applied: tuple[Fix, ...]
    converged: bool
    diagnostics: tuple[Diagnostic, ...]


# ---------------------------------------------------------------------------
# In-memory runs
# ---------------------------------------------------------------------------

def _set_key(text: str, section: str, key: str, value: str) -> str:
    """
        Add `key = value` to a section of a configuration text (the section is created at the end when absent).

        Parameters
        ----------
        text : str
            Content of `.JCCS/jccs.ini`.
        section : str
            Section name, without brackets.
        key : str
            Key name.
        value : str
            Value, as written in the file.

        Returns
        ----------
        str
            The new text.

        Raises
        ----------
        ValueError
            The section already sets the key (the argument and the configuration would disagree).
    """
    lines: list[str] = text.splitlines()
    header: int | None = next((index for index, line in enumerate(lines) if line.strip() == f"[{section}]"), None)
    if header is None:
        return (text.rstrip("\n") + "\n\n" if text.strip() else "") + f"[{section}]\n{key} = {value}\n"
    for line in lines[header + 1:]:
        if line.strip().startswith("["):
            break
        match: re.Match[str] | None = KEY_PATTERN.match(line)
        if match is not None and match.group(1) == key:
            raise ValueError(f"[{section}] {key} is set by the configuration and by an argument: give it once.")
    lines.insert(header + 1, f"{key} = {value}")
    return "\n".join(lines) + "\n"


def _run_config(config: str, addons: Sequence[Addon], languages: Sequence[str] | None) -> str:
    """
        Configuration of an in-memory run: the given text, with `[addons] enable` naming the addons and
        `[jccs] languages` the languages, when given.

        Parameters
        ----------
        config : str
            Content of `.JCCS/jccs.ini` given by the caller.
        addons : Sequence[Addon]
            Addons to load.
        languages : Sequence[str] | None
            Languages to check (None: the configuration decides).

        Returns
        ----------
        str
            The configuration text ("" for the defaults).

        Raises
        ----------
        ValueError
            An argument repeats a key of the configuration, or a language name is malformed.
    """
    text: str = config
    if addons:
        text = _set_key(text, "addons", "enable", ", ".join(addon.name for addon in addons))
    if languages is not None:
        names: tuple[str, ...] = (languages,) if isinstance(languages, str) else tuple(languages)
        if not names or any(not isinstance(name, str) or not IDENTIFIER_PATTERN.fullmatch(name) for name in names):
            raise ValueError(f"languages must name one language or more, got {languages!r}.")
        text = _set_key(text, "jccs", "languages", ", ".join(names))
    return text


def _write_project(root: Path, files: Mapping[str, str | bytes], config: str) -> None:
    """
        Write a scratch project: its files and `.JCCS/jccs.ini`.

        Parameters
        ----------
        root : Path
            Empty directory.
        files : Mapping[str, str | bytes]
            Content by relative POSIX path (text is written as UTF-8).
        config : str
            Content of `.JCCS/jccs.ini` ("" for none: the defaults).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ValueError
            A path is absolute or leaves the project.
    """
    (root / PROJECT_DIRECTORY_NAME).mkdir()
    if config:
        (root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).write_text(config, encoding="utf-8")
    for path, content in files.items():
        relative: Path = Path(path)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"File path {path!r} must be relative to the project.")
        target: Path = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)


def _check_in(root: Path, only: Sequence[str], addons: Sequence[Addon]) -> CheckReport:
    """
        Check a scratch project without cache, global directory or entry points: the only addons JCCS can see are
        the given manifests.

        Parameters
        ----------
        root : Path
            Project root.
        only : Sequence[str]
            Selectors replacing the active rules (empty: the configuration decides).
        addons : Sequence[Addon]
            Manifests JCCS can see (the configuration enables them).

        Returns
        ----------
        CheckReport
            The report.
    """
    candidates: tuple[Any, ...] = tuple(addon.candidate for addon in addon_set(addons))
    services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), root, addon_candidates=candidates)
    return check_project(root, CheckOptions(only=tuple(only), use_cache=False, create_project_directory=False, services=services))


def run_check(files: Mapping[str, str | bytes], config: str = "", addons: Sequence[Addon] = (), languages: Sequence[str] | None = None,
              *, only: Sequence[str] = ()) -> CheckResult:
    """
        Run `jccs check` on files held in memory, in a temporary project that is removed afterwards (plan 19,
        section 8). No cache, no history, no global configuration, no entry point: the addons are the given manifests,
        enabled in the configuration of the project.

        Parameters
        ----------
        files : Mapping[str, str | bytes]
            Content by relative POSIX path.
        config : str
            Content of `.JCCS/jccs.ini` ("" for the defaults).
        addons : Sequence[Addon]
            Addons to load: they are added to `[addons] enable` (give the addons they require too).
        languages : Sequence[str] | None
            Languages to check, written to `[jccs] languages` (None: the configuration decides).
        only : Sequence[str]
            Selectors replacing the active rules, like `--only`.

        Returns
        ----------
        CheckResult
            Diagnostics, outcome and report.

        Raises
        ----------
        ValueError
            A path leaves the project, an addon is given twice, or an argument repeats a key of the configuration.
        JccsError
            The configuration, an addon or a rule is invalid, like `jccs check`.
    """
    chosen: tuple[Addon, ...] = tuple(addons)
    text: str = _run_config(config, chosen, languages)
    with tempfile.TemporaryDirectory(prefix="jccs-api-check-") as directory:
        root: Path = Path(directory)
        _write_project(root, files, text)
        report: CheckReport = _check_in(root, only, chosen)
    return CheckResult(tuple(report.result.diagnostics), report.outcome, report)


def run_fix(files: Mapping[str, str | bytes], config: str = "", addons: Sequence[Addon] = (), languages: Sequence[str] | None = None,
            *, only: Sequence[str] = (), unsafe: bool = False) -> FixResult:
    """
        Run `jccs check --fix` on files held in memory (safe fixes only), or `jccs check --fix --unsafe-fixes` with
        `unsafe` (API revision 1); nothing is written outside a temporary project. Addons and languages work as in `run_check`; the fixers of the addons fix the files of their languages.

        Parameters
        ----------
        files : Mapping[str, str | bytes]
            Content by relative POSIX path.
        config : str
            Content of `.JCCS/jccs.ini` ("" for the defaults).
        addons : Sequence[Addon]
            Addons to load (added to `[addons] enable`).
        languages : Sequence[str] | None
            Languages to check, written to `[jccs] languages` (None: the configuration decides).
        only : Sequence[str]
            Selectors replacing the active rules.
        unsafe : bool
            Whether the unsafe fixes are applied too (`--unsafe-fixes`).

        Returns
        ----------
        FixResult
            Fixed texts, applied fixes and remaining diagnostics.

        Raises
        ----------
        ValueError
            A path leaves the project, an addon is given twice, or an argument repeats a key of the configuration.
        JccsError
            The configuration, an addon or a rule is invalid.
    """
    chosen: tuple[Addon, ...] = tuple(addons)
    text: str = _run_config(config, chosen, languages)
    contents: dict[str, bytes] = {path: content.encode("utf-8") if isinstance(content, str) else content for path, content in files.items()}
    with tempfile.TemporaryDirectory(prefix="jccs-api-fix-") as directory:
        root: Path = Path(directory)
        _write_project(root, contents, text)
        report: CheckReport = _check_in(root, only, chosen)
    options: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE})) if unsafe else FixOptions()
    outcome: FixOutcome = fix_project(report.plan, contents, analysis=analysis_of(report), options=options)
    texts: dict[str, str] = {path: content.decode("utf-8", "surrogateescape") for path, content in outcome.contents.items()}
    applied: tuple[Fix, ...] = tuple(fix for file in outcome.files for fix in file.applied)
    return FixResult(MappingProxyType(texts), applied, outcome.converged, tuple(outcome.result.diagnostics))


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

def _sequence(value: Any) -> tuple[Any, ...] | None:
    """
        Items of a primitives or fixers reference: a sequence, or the values of a mapping.

        Parameters
        ----------
        value : Any
            The resolved reference.

        Returns
        ----------
        tuple[Any, ...] | None
            The items, or None when the value is not a collection.
    """
    if isinstance(value, Mapping):
        return tuple(value.values())
    if isinstance(value, str) or not isinstance(value, Iterable):
        return None
    return tuple(value)


def _frontend_of(value: Any) -> LanguageFrontend | None:
    """
        Frontend instance of a frontend reference: an instance, or a subclass instantiated without arguments.

        Parameters
        ----------
        value : Any
            The resolved reference.

        Returns
        ----------
        LanguageFrontend | None
            The frontend, or None when the value is neither.
    """
    if isinstance(value, LanguageFrontend):
        return value
    if isinstance(value, type) and issubclass(value, LanguageFrontend):
        return value()
    return None


def _check_reference(addon: Addon, label: str, value: Any) -> list[str]:
    """
        Type checks of one resolved reference of a manifest.

        Parameters
        ----------
        addon : Addon
            The manifest.
        label : str
            Field of the reference (`primitives`, `languages.python.frontend`).
        value : Any
            Resolved object.

        Returns
        ----------
        list[str]
            Problems.
    """
    problems: list[str] = []
    if label.endswith(".frontend"):
        language: str = label.split(".")[1]
        try:
            frontend: LanguageFrontend | None = _frontend_of(value)
        except Exception as error:  # noqa: BLE001 - a frontend that cannot be built is the problem reported
            return [f"{label}: the frontend cannot be created: {type(error).__name__}: {error}"]
        if frontend is None:
            problems.append(f"{label}: expected a LanguageFrontend subclass or instance, got {type(value).__name__}")
        elif getattr(frontend, "name", None) != language:
            problems.append(f"{label}: the frontend is named {getattr(frontend, 'name', None)!r}, not '{language}'")
    elif label.endswith(".vocabulary"):
        if not isinstance(value, Vocabulary):
            problems.append(f"{label}: expected a Vocabulary, got {type(value).__name__}")
    elif label in ("primitives", "fixers"):
        expected: type = Primitive if label == "primitives" else Fixer
        items: tuple[Any, ...] | None = _sequence(value)
        if items is None:
            problems.append(f"{label}: expected a sequence of {expected.__name__} instances, got {type(value).__name__}")
        else:
            problems.extend(f"{label}: item {index} is {type(item).__name__}, not a {expected.__name__} instance"
                            for index, item in enumerate(items) if not isinstance(item, expected))
    elif label == "errors":
        if not isinstance(value, ModuleType):
            problems.append(f"errors: expected a module, got {type(value).__name__}")
        else:
            for name, item in sorted(vars(value).items()):
                if isinstance(item, type) and issubclass(item, JccsError) and item.__module__ == value.__name__ and item.code is not None:
                    if not str(item.code).startswith(f"{addon.name}{PACKAGE_SEPARATOR}"):
                        problems.append(f"errors: {name}.code {item.code!r} does not start with '{addon.name}{PACKAGE_SEPARATOR}'")
    elif label == "selftest":
        problems.extend(_check_selftest(value))
    elif label == "validate_settings":
        problems.extend(_check_settings_validator(addon, value))
    return problems


def _check_settings_validator(addon: Addon, value: Any) -> list[str]:
    """
        Check the settings validator of a manifest: callable, and it accepts the default values of the config keys
        (a project without an `[addon:<name>]` section is validated with them).

        Parameters
        ----------
        addon : Addon
            The manifest.
        value : Any
            The resolved reference.

        Returns
        ----------
        list[str]
            Problems.
    """
    if not callable(value):
        return [f"validate_settings: expected a function, got {type(value).__name__}"]
    defaults: Mapping[str, Any] = MappingProxyType({spec.name: spec.default for spec in (key.spec() for key in addon.config)})
    try:
        value(defaults)
    except Exception as error:  # noqa: BLE001 - a validator that refuses the defaults is the problem reported
        return [f"validate_settings: the default values are refused: {type(error).__name__}: {error_message(error) if isinstance(error, JccsError) else error}"]
    return []


def _check_selftest(value: Any) -> list[str]:
    """
        Check the self-test function of a manifest: callable, returns SelfTestCase objects with unique ids.

        Parameters
        ----------
        value : Any
            The resolved reference.

        Returns
        ----------
        list[str]
            Problems.
    """
    if not callable(value):
        return [f"selftest: expected a function returning SelfTestCase objects, got {type(value).__name__}"]
    try:
        cases: tuple[Any, ...] | None = _sequence(value())
    except Exception as error:  # noqa: BLE001 - a failing selftest function is the problem reported
        return [f"selftest: calling the function raised {type(error).__name__}: {error}"]
    if cases is None:
        return ["selftest: the function must return a sequence of SelfTestCase"]
    problems: list[str] = [f"selftest: item {index} is {type(case).__name__}, not a SelfTestCase"
                           for index, case in enumerate(cases) if not isinstance(case, SelfTestCase)]
    ids: list[str] = [case.id for case in cases if isinstance(case, SelfTestCase)]
    problems.extend(f"selftest: case id '{case_id}' is used twice" for case_id in sorted({item for item in ids if ids.count(item) > 1}))
    return problems


def _module_files(package: str) -> Iterator[Path]:
    """
        Python files of a top-level module or package, without importing it.

        Parameters
        ----------
        package : str
            Top-level name.

        Returns
        ----------
        Iterator[Path]
            The files (none when the module cannot be found or is built in).
    """
    try:
        spec: Any = importlib.util.find_spec(package)
    except (ImportError, ValueError):
        return
    if spec is None:
        return
    locations: Any = spec.submodule_search_locations
    if locations:
        for location in locations:
            yield from sorted(Path(location).rglob("*.py"))
    elif spec.origin and spec.origin not in NON_SOURCE_ORIGINS and spec.origin.endswith(".py"):
        yield Path(spec.origin)


def _sources_imports(path: Path) -> list[int]:
    """
        Lines of a Python file that import `sources` (absolute imports only).

        Parameters
        ----------
        path : Path
            The file.

        Returns
        ----------
        list[int]
            1-based lines (empty when the file cannot be parsed).
    """
    try:
        tree: ast.Module = ast.parse(path.read_text(encoding="utf-8"), str(path))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return []
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(alias.name == "sources" or alias.name.startswith("sources.") for alias in node.names):
            lines.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module and (node.module == "sources" or node.module.startswith("sources.")):
            lines.append(node.lineno)
    return lines


def _addon_packages(addon: Addon) -> tuple[str, ...]:
    """
        Top-level packages that hold the code of an addon: the package of the manifest and of every reference.

        Parameters
        ----------
        addon : Addon
            The manifest.

        Returns
        ----------
        tuple[str, ...]
            The names, in first-seen order.
    """
    names: list[str] = [addon.module] if addon.module and addon.module != "__main__" else []
    names.extend(reference.module for _, reference in addon.references())
    names.extend(language.frontend.__module__ for language in addon.languages if not isinstance(language.frontend, LazyRef) and hasattr(language.frontend, "__module__"))
    return tuple(dict.fromkeys(name.split(".")[0] for name in names if name))


def check_manifest(addon: Addon) -> tuple[str, ...]:
    """
        Check a manifest beyond its static validation (plan 18, section 4.3): the API version, every lazy reference
        (imports and types), the package-data directories, and that no module of the addon imports `sources`.

        Parameters
        ----------
        addon : Addon
            The manifest.

        Returns
        ----------
        tuple[str, ...]
            Problems (empty when the manifest is sound).
    """
    if not isinstance(addon, Addon):
        return (f"expected an Addon, got {type(addon).__name__}",)
    problems: list[str] = []
    major, revision = addon.api_version
    if major != API_VERSION:
        problems.append(f"api: the addon targets jccs_api {major}, this JCCS provides jccs_api {API_VERSION}")
    elif revision > API_REVISION:
        problems.append(f"api: the addon needs jccs_api {major}.{revision}, this JCCS provides {API_VERSION}.{API_REVISION}")
    for label, reference in addon.references():
        try:
            value: Any = reference.resolve()
        except AddonLoadError as error:
            problems.append(f"{label}: {error.args[0].splitlines()[0] if error.args else error}")
            continue
        problems.extend(_check_reference(addon, label, value))
    for language in addon.languages:
        if not isinstance(language.frontend, LazyRef):
            problems.extend(_check_reference(addon, f"languages.{language.name}.frontend", language.frontend))
        if language.vocabulary is not None and not isinstance(language.vocabulary, LazyRef):
            problems.extend(_check_reference(addon, f"languages.{language.name}.vocabulary", language.vocabulary))
        for kind in language.kind_ids():
            if kind in VANILLA_KIND_REGISTRY.kinds:
                problems.append(f"languages.{language.name}: kind '{kind}' is a vanilla kind")
    for label in ("rulesets", "presets"):
        relative: str | None = getattr(addon, label)
        if relative is None:
            continue
        directory: Path | None = addon.data_directory(relative)
        if directory is None or not directory.is_dir():
            problems.append(f"{label}: package-data directory '{relative}' not found next to module '{addon.module}'")
    for folder in ruleset_folders(addon):
        if not (folder / RULESET_FILE_NAME).is_file():
            problems.append(f"rulesets: '{folder.name}' has no {RULESET_FILE_NAME}")
    for package in _addon_packages(addon):
        if package in JCCS_PACKAGES:
            if package == "sources":
                problems.append("a reference points into 'sources': addons import jccs_api only")
            continue
        for path in _module_files(package):
            problems.extend(f"{path}:{line}: imports 'sources'; import jccs_api instead" for line in _sources_imports(path))
    return tuple(problems)


# ---------------------------------------------------------------------------
# Rules, primitives, fixers
# ---------------------------------------------------------------------------

def _selected(rules: Iterable[RuleDefinition], patterns: Sequence[str]) -> list[RuleDefinition]:
    """
        Rules whose ID or code matches one of the patterns.

        Parameters
        ----------
        rules : Iterable[RuleDefinition]
            Candidate rules.
        patterns : Sequence[str]
            fnmatch patterns (empty: every rule).

        Returns
        ----------
        list[RuleDefinition]
            The rules, in catalog order.
    """
    return [rule for rule in rules if not patterns or any(fnmatchcase(rule.id, item) or fnmatchcase(rule.code, item) for item in patterns)]


def _catalog(addon: Addon | None) -> tuple[RuleCatalog | None, list[str]]:
    """
        Catalog of a package, or the reason it cannot be loaded.

        Parameters
        ----------
        addon : Addon | None
            The addon, or None for vanilla JCCS.

        Returns
        ----------
        tuple[RuleCatalog | None, list[str]]
            The catalog (None on failure) and the problems.
    """
    try:
        return package_catalog(addon), []
    except JccsError as error:
        return None, [f"rules cannot be loaded: {error.args[0] if error.args else error}"]


def _examples(rule: RuleDefinition, catalog: RuleCatalog) -> list[ExampleResult]:
    """
        Results of every example of a rule, run with the addons of its catalog (their languages, primitives and
        fixers) when it has some.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        catalog : RuleCatalog
            Catalog of the package of the rule.

        Returns
        ----------
        list[ExampleResult]
            One result per example.
    """
    if catalog.addons is not None and len(catalog.addons):
        return run_addon_rule_examples(rule, catalog.addons, catalog.rulesets)
    return run_rule_examples(rule)


def _uses(rule: RuleDefinition, kinds: frozenset[str], package: str, attribute: str) -> bool:
    """
        Whether a check of a rule names one of some bare kinds of a package (`kind` or `fix_kind`).

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        kinds : frozenset[str]
            Bare kinds.
        package : str
            Package of the kinds.
        attribute : str
            `kind` or `fix_kind`.

        Returns
        ----------
        bool
            True when used.
    """
    for check in rule.checks:
        value: str | None = getattr(check, attribute)
        if not value:
            continue
        owner, separator, bare = value.partition(PACKAGE_SEPARATOR)
        if (bare in kinds and owner == package) if separator else value in kinds:
            return True
    return False


def check_rules(addon: Addon | None = None, *, rules: Sequence[str] = ()) -> tuple[str, ...]:
    """
        Every rule file of the package loads (codes, prefixes and selectors checked together) and every example of
        every rule passes: good examples report nothing, bad examples report exactly their `expect` lines, fixes reach
        a fixpoint and are idempotent (plan 18, section 12.2).

        Parameters
        ----------
        addon : Addon | None
            The addon, or None for the rules of vanilla JCCS.
        rules : Sequence[str]
            fnmatch patterns on rule IDs or codes restricting the examples run (empty: every rule).

        Returns
        ----------
        tuple[str, ...]
            Problems (empty when every rule loads and every example passes).
    """
    catalog, problems = _catalog(addon)
    if catalog is None:
        return tuple(problems)
    for rule in _selected(catalog.rules.values(), rules):
        result: ExampleResult
        for result in _examples(rule, catalog):
            problems.extend(f"{rule.id} ({rule.code}) example {result.example_id}: {problem}" for problem in result.problems)
    return tuple(problems)


def _primitive_problems(primitive: Any, languages: frozenset[str] | None) -> list[str]:
    """
        Contract of one primitive: declarations of the right types, a bare snake_case kind, valid languages.

        Parameters
        ----------
        primitive : Any
            The primitive.
        languages : frozenset[str] | None
            Languages it may name (None: no restriction).

        Returns
        ----------
        list[str]
            Problems.
    """
    if not isinstance(primitive, Primitive):
        return [f"{type(primitive).__name__} is not a Primitive instance"]
    kind: Any = getattr(primitive, "kind", None)
    label: str = f"primitive {kind!r}"
    problems: list[str] = []
    if not isinstance(kind, str) or not IDENTIFIER_PATTERN.fullmatch(kind):
        problems.append(f"{label}: kind must be a bare snake_case name (the registry adds the package)")
    if not isinstance(getattr(primitive, "layer", None), Layer):
        problems.append(f"{label}: layer must be a Layer")
    declared: Any = primitive.languages
    if not isinstance(declared, tuple) or not all(isinstance(item, str) for item in declared):
        problems.append(f"{label}: languages must be a tuple of language names or '*'")
    elif languages is not None:
        problems.extend(f"{label}: unknown language '{item}'" for item in declared if item != "*" and item not in languages)
    names: list[str] = []
    for spec in primitive.parameters:
        if not isinstance(spec, ArgumentSpec):
            problems.append(f"{label}: parameter {spec!r} is not an ArgumentSpec")
        else:
            names.append(spec.name)
    problems.extend(f"{label}: parameter '{name}' is declared twice" for name in sorted({item for item in names if names.count(item) > 1}))
    if not isinstance(primitive.targets, tuple) or not all(isinstance(item, str) for item in primitive.targets):
        problems.append(f"{label}: targets must be a tuple of strings")
    for attribute in ("where_keys", "data_keys"):
        value: Any = getattr(primitive, attribute)
        if not isinstance(value, frozenset) or not all(isinstance(item, str) for item in value):
            problems.append(f"{label}: {attribute} must be a frozenset of strings")
    if not isinstance(primitive.default_message, str) or not primitive.default_message.strip():
        problems.append(f"{label}: default_message must be a non-empty string")
    return problems


def _package_items(addon: Addon | None, attribute: str, vanilla: Mapping[str, Any]) -> tuple[tuple[Any, ...], list[str]]:
    """
        Primitives or fixers of a package.

        Parameters
        ----------
        addon : Addon | None
            The addon, or None for vanilla JCCS.
        attribute : str
            `primitives` or `fixers`.
        vanilla : Mapping[str, Any]
            The vanilla items by kind.

        Returns
        ----------
        tuple[tuple[Any, ...], list[str]]
            The items and the problems met while resolving them.
    """
    if addon is None:
        return tuple(vanilla.values()), []
    reference: LazyRef | None = getattr(addon, attribute)
    if reference is None:
        return (), []
    try:
        items: tuple[Any, ...] | None = _sequence(reference.resolve())
    except AddonLoadError as error:
        return (), [f"{attribute}: {error.args[0] if error.args else error}"]
    if items is None:
        return (), [f"{attribute}: the reference is not a sequence"]
    return items, []


def _known_languages(addon: Addon | None) -> frozenset[str]:
    """
        Languages a package may name: the vanilla ones and those the addon provides.

        Parameters
        ----------
        addon : Addon | None
            The addon, or None.

        Returns
        ----------
        frozenset[str]
            The names.
    """
    return frozenset(VANILLA_LANGUAGES.languages) | frozenset(language.name for language in (addon.languages if addon is not None else ()))


def _example_keys(rule: RuleDefinition, catalog: RuleCatalog) -> list[tuple[str, tuple[str, ...]]]:
    """
        Findings of every example of a rule.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        catalog : RuleCatalog
            Catalog of the package of the rule.

        Returns
        ----------
        list[tuple[str, tuple[str, ...]]]
            (example id, produced findings) per example.
    """
    return [(result.example_id, result.actual) for result in _examples(rule, catalog)]


def check_primitives(addon: Addon | None = None, *, rules: Sequence[str] = ()) -> tuple[str, ...]:
    """
        Contracts of the primitives of a package (plan 21, section 4): types of the declarations, bare unique kinds,
        known languages, and determinism: the examples of every rule using them give the same findings twice.

        Parameters
        ----------
        addon : Addon | None
            The addon, or None for the vanilla primitives.
        rules : Sequence[str]
            fnmatch patterns restricting the rules whose examples are run twice (empty: every rule).

        Returns
        ----------
        tuple[str, ...]
            Problems.
    """
    primitives, problems = _package_items(addon, "primitives", PRIMITIVES)
    languages: frozenset[str] = _known_languages(addon)
    kinds: list[str] = []
    for primitive in primitives:
        problems.extend(_primitive_problems(primitive, languages))
        if isinstance(primitive, Primitive) and isinstance(getattr(primitive, "kind", None), str):
            kinds.append(primitive.kind)
    problems.extend(f"primitive '{kind}' is declared twice" for kind in sorted({item for item in kinds if kinds.count(item) > 1}))
    catalog, catalog_problems = _catalog(addon)
    problems.extend(catalog_problems)
    if catalog is None or not kinds:
        return tuple(problems)
    package: str = addon.name if addon is not None else BUILTIN_PACKAGE
    for rule in _selected(catalog.rules.values(), rules):
        if _uses(rule, frozenset(kinds), package, "kind") and _example_keys(rule, catalog) != _example_keys(rule, catalog):
            problems.append(f"{rule.id}: its examples give different findings on two runs (a primitive is not deterministic)")
    return tuple(problems)


def check_fixers(addon: Addon | None = None, *, rules: Sequence[str] = ()) -> tuple[str, ...]:
    """
        Contracts of the fixers of a package (plan 21, section 6): a bare unique kind, a description, known languages,
        used by at least one rule of the package, and idempotent on the examples of those rules.

        Parameters
        ----------
        addon : Addon | None
            The addon, or None for the vanilla fixers.
        rules : Sequence[str]
            fnmatch patterns restricting the rules whose examples are fixed (empty: every rule).

        Returns
        ----------
        tuple[str, ...]
            Problems.
    """
    from sources.constants import INTERNAL_FIXER_KINDS
    from sources.fixers.registry import FIXERS

    fixers, problems = _package_items(addon, "fixers", FIXERS)
    languages: frozenset[str] = _known_languages(addon)
    kinds: list[str] = []
    for fixer in fixers:
        if not isinstance(fixer, Fixer):
            problems.append(f"{type(fixer).__name__} is not a Fixer instance")
            continue
        label: str = f"fixer {fixer.kind!r}"
        if not isinstance(fixer.kind, str) or not IDENTIFIER_PATTERN.fullmatch(fixer.kind):
            problems.append(f"{label}: kind must be a bare snake_case name")
        else:
            kinds.append(fixer.kind)
        if not isinstance(fixer.description, str) or not fixer.description.strip():
            problems.append(f"{label}: description must be a non-empty string")
        declared: Any = getattr(fixer, "languages", ("*",))
        if not isinstance(declared, tuple) or any(not isinstance(item, str) or (item != "*" and item not in languages) for item in declared):
            problems.append(f"{label}: languages must name known languages or '*'")
    problems.extend(f"fixer '{kind}' is declared twice" for kind in sorted({item for item in kinds if kinds.count(item) > 1}))
    catalog, catalog_problems = _catalog(addon)
    problems.extend(catalog_problems)
    if catalog is None:
        return tuple(problems)
    package: str = addon.name if addon is not None else BUILTIN_PACKAGE
    every: tuple[RuleDefinition, ...] = tuple(catalog.rules.values())
    internal: frozenset[str] = INTERNAL_FIXER_KINDS if addon is None else frozenset()
    problems.extend(f"fixer '{kind}' is used by no rule of the package" for kind in kinds
                    if kind not in internal and not any(_uses(rule, frozenset({kind}), package, "fix_kind") for rule in every))
    for rule in _selected(every, rules):
        if not _uses(rule, frozenset(kinds), package, "fix_kind"):
            continue
        for result in _examples(rule, catalog):
            problems.extend(f"{rule.id} example {result.example_id}: {problem}" for problem in result.problems if FIX_PROBLEM_PATTERN.match(problem))
    return tuple(problems)


# ---------------------------------------------------------------------------
# Frontends
# ---------------------------------------------------------------------------

def _resolve_frontend(language: str | Language | LanguageFrontend | type) -> tuple[LanguageFrontend | None, Language | None, str]:
    """
        Frontend to check, from a vanilla language name, a manifest `Language`, a frontend or a frontend class.

        Parameters
        ----------
        language : str | Language | LanguageFrontend | type
            What to check.

        Returns
        ----------
        tuple[LanguageFrontend | None, Language | None, str]
            The frontend (None with the reason), the manifest language when given, and the reason of a failure.
    """
    if isinstance(language, str):
        frontend: LanguageFrontend | None = VANILLA_LANGUAGES.frontend(language)
        return frontend, None, "" if frontend is not None else f"'{language}' is not a vanilla language; pass its Language or frontend"
    manifest: Language | None = language if isinstance(language, Language) else None
    value: Any = language.frontend if manifest is not None else language
    try:
        resolved: Any = value.resolve() if isinstance(value, LazyRef) else value
        frontend = _frontend_of(resolved)
    except Exception as error:  # noqa: BLE001 - the failure is the problem reported
        return None, manifest, f"the frontend cannot be loaded: {type(error).__name__}: {error}"
    if frontend is None:
        return None, manifest, f"expected a LanguageFrontend, got {type(resolved).__name__}"
    return frontend, manifest, ""


def _source_of(path: str, raw: bytes, frontend: LanguageFrontend, manifest: Language | None) -> SourceFile:
    """
        Source file of a sample, with the kind and language the frontend sees in a run.

        Parameters
        ----------
        path : str
            Relative path of the sample.
        raw : bytes
            Its content.
        frontend : LanguageFrontend
            The frontend.
        manifest : Language | None
            The manifest language, when given.

        Returns
        ----------
        SourceFile
            The file.
    """
    if manifest is None and frontend.name in VANILLA_LANGUAGES.languages:
        source: SourceFile = build_source_file(path, raw)
        if source.language == frontend.name:
            return source
        kind: str | None = VANILLA_KIND_REGISTRY.first_kind(frontend.name)
        return build_source_file(path, raw, kind=kind, language=frontend.name)
    kinds: tuple[Any, ...] = manifest.kind_specs("") if manifest is not None else ()
    chosen: str = next((spec.id for spec in kinds if any(claim.matches(path, raw[:256]) for claim in spec.claims)), kinds[0].id if kinds else f"{frontend.name}:source")
    return build_source_file(path, raw, kind=chosen, language=frontend.name)


def _shape(unit: Any) -> tuple[Any, ...]:
    """
        Comparable shape of a unit: its tokens (kind, text, offset) and the kinds of its nodes in walk order.

        Parameters
        ----------
        unit : Any
            The unit.

        Returns
        ----------
        tuple[Any, ...]
            The shape.
    """
    tokens: tuple[tuple[str, str, int], ...] = tuple((str(token.kind), token.text, token.offset) for token in unit.tokens)
    walk: Any = getattr(unit.tree, "walk", None)
    nodes: tuple[str, ...] = tuple(str(node.kind) for node in walk()) if callable(walk) else ()
    return tokens, nodes


def _unit_problems(label: str, frontend: LanguageFrontend, source: SourceFile, unit: Any, strict_kinds: bool) -> list[str]:
    """
        Problems of one analysed unit: shape, lossless tokens, positions, kinds of the vocabulary.

        Parameters
        ----------
        label : str
            Sample label for messages.
        frontend : LanguageFrontend
            The frontend.
        source : SourceFile
            The analysed file.
        unit : Any
            The unit.
        strict_kinds : bool
            Whether token and node kinds must belong to the vocabulary.

        Returns
        ----------
        list[str]
            Problems.
    """
    if not isinstance(unit, Unit):
        return [f"{label}: analyse returned {type(unit).__name__}, not a Unit (source, tokens, tree)"]
    problems: list[str] = []
    if unit.source is not source:
        problems.append(f"{label}: unit.source is not the analysed file")
    tokens: Sequence[Any] = tuple(unit.tokens)
    vocabulary: Vocabulary = frontend.vocabulary
    if tokens:
        if "".join(token.text for token in tokens) != source.text:
            problems.append(f"{label}: tokens are not lossless (joining their text does not give the file back)")
        for position, token in enumerate(tokens):
            if not isinstance(token, Token):
                problems.append(f"{label}: token {position} lacks the Token attributes (kind, text, index, offset, line, column, end_line, end_column)")
                break
            if token.index != position:
                problems.append(f"{label}: token {position} has index {token.index}")
                break
            if source.position(token.offset) != (token.line, token.column):
                problems.append(f"{label}: token {position} ({token.text!r}) is at {source.position(token.offset)}, not ({token.line}, {token.column})")
                break
            if strict_kinds and vocabulary.token_kinds and str(token.kind) not in vocabulary.token_kinds:
                problems.append(f"{label}: token kind '{token.kind}' is not in the vocabulary")
                break
    walk: Any = getattr(unit.tree, "walk", None)
    if unit.tree is not None and strict_kinds and vocabulary.node_kinds and callable(walk):
        unknown: set[str] = {str(node.kind) for node in walk()} - vocabulary.node_kinds
        if unknown:
            problems.append(f"{label}: node kind(s) not in the vocabulary: " + ", ".join(sorted(unknown)))
    return problems


def _facts_problems(label: str, frontend: LanguageFrontend, unit: Any) -> tuple[list[str], Any]:
    """
        Facts of a unit: they serialise to JSON and survive a `to_dict` / `from_dict` round trip.

        Parameters
        ----------
        label : str
            Sample label for messages.
        frontend : LanguageFrontend
            The frontend.
        unit : Any
            The unit.

        Returns
        ----------
        tuple[list[str], Any]
            Problems and the facts (None when absent or broken).
    """
    try:
        facts: Any = frontend.facts(unit)
    except Exception as error:  # noqa: BLE001 - the failure is the problem reported
        return [f"{label}: facts raised {type(error).__name__}: {error}"], None
    if facts is None or not hasattr(facts, "to_dict"):
        return [], facts
    try:
        data: Any = facts.to_dict()
        json.dumps(data)
        if hasattr(type(facts), "from_dict") and type(facts).from_dict(json.loads(json.dumps(data))) != facts:
            return [f"{label}: facts change through to_dict/from_dict"], facts
    except Exception as error:  # noqa: BLE001 - the failure is the problem reported
        return [f"{label}: facts do not round-trip through JSON: {type(error).__name__}: {error}"], facts
    return [], facts


def _identity_problems(frontend: LanguageFrontend, manifest: Language | None) -> list[str]:
    """
        Declarations of a frontend: name, version, layers and vocabulary.

        Parameters
        ----------
        frontend : LanguageFrontend
            The frontend.
        manifest : Language | None
            The manifest language, when given.

        Returns
        ----------
        list[str]
            Problems.
    """
    problems: list[str] = []
    name: Any = getattr(frontend, "name", None)
    if not isinstance(name, str) or not IDENTIFIER_PATTERN.fullmatch(name):
        problems.append(f"frontend name {name!r} must be a snake_case language name")
    if manifest is not None and name != manifest.name:
        problems.append(f"frontend name {name!r} differs from the language '{manifest.name}'")
    if not isinstance(frontend.version, str) or not frontend.version.strip():
        problems.append("frontend version must be a non-empty string (part of every cache key)")
    layers: Any = frontend.layers
    if not isinstance(layers, frozenset) or not all(isinstance(layer, Layer) for layer in layers) or Layer.TEXT not in layers:
        problems.append("frontend layers must be a frozenset of Layer that holds TEXT")
    vocabulary: Any = frontend.vocabulary
    if not isinstance(vocabulary, Vocabulary):
        problems.append("frontend vocabulary must be a Vocabulary")
        return problems
    if not vocabulary.trivia_kinds <= vocabulary.token_kinds:
        problems.append("vocabulary: trivia kinds must be token kinds")
    for alias, kinds in vocabulary.aliases.items():
        if not kinds <= vocabulary.node_kinds | vocabulary.token_kinds:
            problems.append(f"vocabulary: alias '{alias}' names unknown node or token kinds")
    return problems


def _verifier_problems(frontend: LanguageFrontend, units: Sequence[Any]) -> list[str]:
    """
        A verifier, when the frontend has one, accepts a unit unchanged and measures its health.

        Parameters
        ----------
        frontend : LanguageFrontend
            The frontend.
        units : Sequence[Any]
            Units of the samples.

        Returns
        ----------
        list[str]
            Problems.
    """
    try:
        verifier: Any = frontend.verifier()
    except Exception as error:  # noqa: BLE001 - the failure is the problem reported
        return [f"verifier raised {type(error).__name__}: {error}"]
    if verifier is None:
        return []
    if not isinstance(verifier, Verifier):
        return [f"verifier must be a Verifier or None, got {type(verifier).__name__}"]
    problems: list[str] = []
    for unit in units:
        try:
            if not isinstance(verifier.health(unit), Health):
                problems.append(f"{unit.source.path}: verifier.health must return a Health")
            reason: str | None = verifier.same_program(unit, unit)
            if reason is not None:
                problems.append(f"{unit.source.path}: the verifier refuses an unchanged unit: {reason}")
        except Exception as error:  # noqa: BLE001 - the failure is the problem reported
            problems.append(f"{unit.source.path}: verifier raised {type(error).__name__}: {error}")
    return problems


def check_frontend(language: str | Language | LanguageFrontend | type, samples: Mapping[str, str | bytes]) -> tuple[str, ...]:
    """
        Contract of a frontend (plan 20, sections 4 and 10) on sample files: declarations, `analyse` never raises (also
        on truncated and broken inputs), lossless tokens, positions, kinds of the vocabulary, determinism, facts that
        round-trip through JSON, a `link` that accepts them, and a verifier that accepts an unchanged unit.

        Parameters
        ----------
        language : str | Language | LanguageFrontend | type
            A vanilla language name (`c`, `make`), a manifest `Language`, a frontend or a frontend class.
        samples : Mapping[str, str | bytes]
            Sample files by relative path (text is encoded as UTF-8).

        Returns
        ----------
        tuple[str, ...]
            Problems.
    """
    frontend, manifest, reason = _resolve_frontend(language)
    if frontend is None:
        return (reason,)
    problems: list[str] = _identity_problems(frontend, manifest)
    if not samples:
        return (*problems, "no sample file given")
    raws: dict[str, bytes] = {path: content.encode("utf-8") if isinstance(content, str) else content for path, content in samples.items()}
    sources: dict[str, SourceFile] = {path: _source_of(path, raw, frontend, manifest) for path, raw in raws.items()}
    try:
        hints: Any = frontend.hints(tuple(sources.values()), MappingProxyType({}))
    except Exception as error:  # noqa: BLE001 - the failure is the problem reported
        return (*problems, f"hints raised {type(error).__name__}: {error}")
    if not isinstance(hints, Mapping):
        return (*problems, f"hints must return a mapping, got {type(hints).__name__}")
    units: list[Any] = []
    facts: dict[str, Any] = {}
    for path, source in sources.items():
        try:
            unit: Any = frontend.analyse(source, hints)
            again: Any = frontend.analyse(source, hints)
        except Exception as error:  # noqa: BLE001 - analyse must never raise
            problems.append(f"{path}: analyse raised {type(error).__name__}: {error}")
            continue
        found: list[str] = _unit_problems(path, frontend, source, unit, strict_kinds=True)
        problems.extend(found)
        if found:
            continue
        if _shape(unit) != _shape(again):
            problems.append(f"{path}: two analyses of the same file differ (the frontend is not deterministic)")
        fact_problems, fact = _facts_problems(path, frontend, unit)
        problems.extend(fact_problems)
        if fact is not None:
            facts[path] = fact
        units.append(unit)
        raw: bytes = raws[path]
        for index, broken in enumerate((raw[:len(raw) // 2], raw[:len(raw) // 3] + b"\xff(", *BROKEN_INPUTS)):
            label: str = f"{path} (broken input {index})"
            broken_source: SourceFile = build_source_file(path, broken, kind=source.kind, language=source.language)
            try:
                problems.extend(_unit_problems(label, frontend, broken_source, frontend.analyse(broken_source, hints), strict_kinds=False))
            except Exception as error:  # noqa: BLE001 - analyse must never raise
                problems.append(f"{label}: analyse raised {type(error).__name__}: {error}")
    try:
        index_value: Any = frontend.link(MappingProxyType(facts), MappingProxyType(sources))
        if not isinstance(index_value, LanguageIndex):
            problems.append(f"link must return a LanguageIndex, got {type(index_value).__name__}")
    except Exception as error:  # noqa: BLE001 - the failure is the problem reported
        problems.append(f"link raised {type(error).__name__}: {error}")
    problems.extend(_verifier_problems(frontend, units))
    return tuple(problems)


# ---------------------------------------------------------------------------
# JarTest suite
# ---------------------------------------------------------------------------

def addon_contract_suite(addon: Addon | None = None, samples: Mapping[str, Mapping[str, str | bytes]] | None = None) -> Any:
    """
        A JarTest group of every check of the kit, ready to be fetched by the addon's `tests/__main__.py` (plan 18,
        section 12.2). It needs `jarbin-toolkit-jartest` installed next to JCCS (JCCS has no `addon-dev` extra yet).

        Parameters
        ----------
        addon : Addon | None
            The addon, or None for vanilla JCCS.
        samples : Mapping[str, Mapping[str, str | bytes]] | None
            Sample files of each language, by language name, for `check_frontend` (languages without samples are not
            checked).

        Returns
        ----------
        Any
            The JarTest group (tests `manifest`, `rules`, `primitives`, `fixers` and `frontend_<language>`).
    """
    from jarbin_toolkit_jartest import Assertion, JarTest

    def _test(check: Callable[[], tuple[str, ...]], what: str) -> Callable[[], None]:
        """
            Wrap a check into a JarTest test function.

            Parameters
            ----------
            check : Callable[[], tuple[str, ...]]
                The check.
            what : str
                Label of the assertion.

            Returns
            ----------
            Callable[[], None]
                The test.
        """
        def test() -> None:
            """
                Run the check and assert it found no problem.

                Returns
                ----------
                None
                    Nothing.
            """
            problems: tuple[str, ...] = check()
            Assertion(not problems, f"{what}: " + "; ".join(problems[:10]) + (f" (+{len(problems) - 10} more)" if len(problems) > 10 else ""))

        return test

    module: ModuleType = ModuleType(f"jccs_api_contract_{addon.name if addon is not None else BUILTIN_PACKAGE}")
    checks: list[tuple[str, Callable[[], tuple[str, ...]], str]] = []
    if addon is not None:
        checks.append(("manifest", lambda: check_manifest(addon), "manifest"))
    checks.extend((("rules", lambda: check_rules(addon), "rules"), ("primitives", lambda: check_primitives(addon), "primitives"),
                   ("fixers", lambda: check_fixers(addon), "fixers")))
    languages: dict[str, Any] = {language.name: language for language in addon.languages} if addon is not None else {name: name for name in VANILLA_LANGUAGES.languages}
    for name, files in (samples or {}).items():
        target: Any = languages.get(name, name)
        checks.append((f"frontend_{name}", lambda target=target, files=files: check_frontend(target, files), f"frontend {name}"))
    for label, check, what in checks:
        test: Callable[[], None] = _test(check, what)
        test.__name__ = test.__qualname__ = label
        setattr(module, f"JT_{label}", test)
    suite: Any = JarTest()
    suite.fetch(module=module)
    return suite
