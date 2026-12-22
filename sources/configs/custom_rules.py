import difflib
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sources.configs.editor import IniEditor
from sources.configs.ini import IniDocument, parse_ini
from sources.constants import DEFAULT_CUSTOM_PREFIX, IDENTIFIER_PATTERN
from sources.engine.examples import run_rule_examples
from sources.errors.base import error_message
from sources.errors.config import BareRuleIdError, RuleDefinitionError, UnknownSelectorError
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UnknownRuleError, UsageError
from sources.outputs.report import write_atomically
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_text
from sources.rules.template import render_rule_skeleton


@dataclass(frozen=True, slots=True)
class ImportedRule:
    """
        A rule file read for `rule --import`: its text, its ID and the rule it loads as.
        (dataclass)

        Attributes
        ----------
        text : str
            Content of the file.
        category : str
            Category of its `[rule] id`.
        name : str
            Name of its `[rule] id`.
        rule : RuleDefinition
            The loaded rule.
    """

    text: str
    category: str
    name: str
    rule: RuleDefinition


def custom_file(rules_directory: Path, category: str, name: str) -> Path:
    """
        Location of a custom rule file.

        Parameters
        ----------
        rules_directory : Path
            Custom rules directory of the project.
        category : str
            Category of the rule.
        name : str
            Name of the rule.

        Returns
        ----------
        Path
            The file path.
    """
    return rules_directory / category / f"{name}.ini"


def find_rule(catalog: RuleCatalog, reference: str) -> RuleDefinition:
    """
        Rule named on the command line by its qualified ID or its code (plan 22, SET-04).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        reference : str
            Qualified ID (`jccs:epitech/functions/number_of_lines`), code (`C-F4`) or alias.

        Returns
        ----------
        RuleDefinition
            The rule.

        Raises
        ----------
        UsageError
            The reference is a 2.x ID (`functions/number_of_lines`).
        UnknownRuleError
            No rule has this ID or code.
    """
    try:
        return catalog.get(reference)
    except BareRuleIdError as error:
        raise UsageError(error_message(error), error.hint) from None
    except UnknownSelectorError:
        raise UnknownRuleError(reference, difflib.get_close_matches(reference, [*catalog.rules, *(rule.code for rule in catalog.rules.values())], n=2)) from None

def check_identifier(value: str, what: str) -> None:
    """
        Require a snake_case category or rule name.

        Parameters
        ----------
        value : str
            The name.
        what : str
            "category" or "rule name".

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            The name is not snake_case.
    """
    if not IDENTIFIER_PATTERN.fullmatch(value):
        raise UsageError(f"Invalid {what} '{value}'.", "Use snake_case: lowercase letters, digits and underscores, starting with a letter.")


def fixture_paths(text: str, display: str) -> list[str]:
    """
        Fixture files referenced by a rule file.

        Parameters
        ----------
        text : str
            Rule file content.
        display : str
            File name for error messages.

        Returns
        ----------
        list[str]
            Relative fixture paths.

        Raises
        ----------
        IniSyntaxError
            The text breaks the INI dialect.
    """
    document: IniDocument = parse_ini(text, display)
    return [section.text("fixture") for section in document.sections.values() if section.text("fixture")]  # type: ignore[misc]


def install_rule(text: str, source_directory: Path, target: Path) -> None:
    """
        Write a custom rule file and copy the fixtures it references.

        Parameters
        ----------
        text : str
            Rule file content.
        source_directory : Path
            Directory the fixtures are read from.
        target : Path
            Destination rule file.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectEnvironmentError
            A file cannot be read or written.
    """
    write_atomically(target, text)
    for fixture in fixture_paths(text, str(target)):
        source: Path = source_directory / fixture
        destination: Path = target.parent / fixture
        if source.resolve() == destination.resolve():
            continue
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        except OSError as error:
            raise ProjectEnvironmentError(f"Cannot copy fixture '{source}': {error.strerror}.") from None


def require_new(path: Path) -> None:
    """
        Refuse to overwrite an existing file (exit 4, plan 02 section 5).

        Parameters
        ----------
        path : Path
            Destination.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectEnvironmentError
            The file exists.
    """
    if path.exists():
        raise ProjectEnvironmentError(f"'{path}' already exists.", "Delete it first, or choose another name.")


def read_rule_file(path: Path) -> tuple[str, str, str]:
    """
        Read a rule file and find its category and name from its `id`.

        Parameters
        ----------
        path : Path
            The rule file.

        Returns
        ----------
        tuple[str, str, str]
            (content, category, name).

        Raises
        ----------
        ProjectEnvironmentError
            The file cannot be read.
        RuleDefinitionError
            The file has no valid `id`.
        IniSyntaxError
            The file breaks the INI dialect.
    """
    try:
        text: str = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ProjectEnvironmentError(f"Cannot read '{path}': {error}.") from None
    category, name = rule_id_of(text, str(path))
    return text, category, name


def rule_id_of(text: str, display: str) -> tuple[str, str]:
    """
        Category and name of the `[rule] id` of a rule file text.

        Parameters
        ----------
        text : str
            Content of the rule file.
        display : str
            File name for error messages.

        Returns
        ----------
        tuple[str, str]
            (category, name).

        Raises
        ----------
        RuleDefinitionError
            The text has no valid `id`.
        IniSyntaxError
            The text breaks the INI dialect.
    """
    document: IniDocument = parse_ini(text, display)
    section = document.sections.get("rule")
    rule_id: str = (section.text("id") if section is not None else None) or ""
    category, _, name = rule_id.partition("/")
    if not IDENTIFIER_PATTERN.fullmatch(category) or not IDENTIFIER_PATTERN.fullmatch(name):
        raise RuleDefinitionError(f"Invalid or missing rule id '{rule_id}'.", "Expected 'id = <category>/<name>' in [rule].", path=display)
    return category, name


def check_language(language: str) -> None:
    """
        Refuse a language `rule --create --language` cannot write a rule for.

        Parameters
        ----------
        language : str
            The language given.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            The language is not loaded.
    """
    from sources.languages.registry import VANILLA_LANGUAGES

    languages: tuple[str, ...] = VANILLA_LANGUAGES.languages
    if language not in languages:
        close: list[str] = difflib.get_close_matches(language, languages, n=1)
        raise UsageError(f"Unknown language '{language}'." + (f" Did you mean '{close[0]}'?" if close else ""), "Languages: " + ", ".join(languages) + ".")


def create_rule(rules_directory: Path, category: str, name: str, language: str | None = None) -> Path:
    """
        `rule --create`: write a new custom rule skeleton (valid, in preview), `project:<category>/<name>`.

        Parameters
        ----------
        rules_directory : Path
            Custom rules directory.
        category : str
            Category.
        name : str
            Rule name.
        language : str | None
            `--language`: language written in `[rule] language` (None: unset, a C rule).

        Returns
        ----------
        Path
            The file written.

        Raises
        ----------
        UsageError
            Invalid name, or unknown language.
        ProjectEnvironmentError
            The file exists or cannot be written.
    """
    check_new_name(category, name)
    if language is not None:
        check_language(language)
    target: Path = custom_file(rules_directory, category, name)
    require_new(target)
    write_atomically(target, render_rule_skeleton(category, name, language))
    return target

def check_new_name(category: str, name: str) -> None:
    """
        Validation of the category and name of a new custom rule (`--create`). Custom rule IDs are
        `project:<category>/<name>`, so they never clash with the rules of a set (plan 22, SET-06).

        Parameters
        ----------
        category : str
            Category.
        name : str
            Rule name.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            Invalid name.
    """
    check_identifier(category, "category")
    check_identifier(name, "rule name")

def duplicate_text(rule: RuleDefinition, custom_prefix: str = DEFAULT_CUSTOM_PREFIX) -> str:
    """
        Text of the copy of a rule as a custom rule (SET-14): same `<category>/<name>`, code `<custom prefix><code>`
        (`PRJ-C-F4`), the original code as its only alias, Epitech reference cleared; loaded once to prove it is
        valid.

        Parameters
        ----------
        rule : RuleDefinition
            The rule copied.
        custom_prefix : str
            Prefix of custom rule codes.

        Returns
        ----------
        str
            The text.

        Raises
        ----------
        RuleDefinitionError
            The copy does not load.
    """
    source: Path = Path(rule.source)
    editor: IniEditor = IniEditor(source.read_text(encoding="utf-8"))
    has_code: bool = rule.code != rule.id
    editor.set("rule", "code", f"{custom_prefix}{rule.code}" if has_code else "")
    editor.set("rule", "aliases", rule.code if has_code else "")
    if editor.has_section("epitech"):
        editor.set("epitech", "ref", "")
    text: str = editor.text()
    load_rule_text(text, rule.category, rule.name, base_directory=source.parent.parent)
    return text

def duplicate_rule(rules_directory: Path, load_catalog: Callable[[], RuleCatalog], reference: str, custom_prefix: str = DEFAULT_CUSTOM_PREFIX) -> Path:
    """
        `rule --duplicate`: copy a rule of any set into the project as `project:<category>/<name>`, with its
        fixtures (SET-14).

        Parameters
        ----------
        rules_directory : Path
            Custom rules directory.
        load_catalog : Callable[[], RuleCatalog]
            Loads the known rules.
        reference : str
            Qualified ID or code of the rule copied.
        custom_prefix : str
            Prefix of custom rule codes.

        Returns
        ----------
        Path
            The file written.

        Raises
        ----------
        UsageError
            The reference is a 2.x ID, or names a custom rule.
        UnknownRuleError
            No such rule.
        ProjectEnvironmentError
            The target exists or cannot be written.
    """
    rule: RuleDefinition = find_rule(load_catalog(), reference)
    if rule.custom:
        raise UsageError(f"'{rule.id}' is already a custom rule of the project.", "Edit its file, or copy it by hand under another name.")
    target: Path = custom_file(rules_directory, rule.category, rule.name)
    require_new(target)
    text: str = duplicate_text(rule, custom_prefix)
    install_rule(text, Path(rule.source).parent, target)
    return target

def delete_rule(rules_directory: Path, catalog: RuleCatalog, reference: str) -> Path:
    """
        `rule --delete`: remove a custom rule file (fixtures are kept; the project settings are removed by the
        caller with `rule_settings.reset_rule`).

        Parameters
        ----------
        rules_directory : Path
            Custom rules directory.
        catalog : RuleCatalog
            Known rules.
        reference : str
            Qualified ID or code.

        Returns
        ----------
        Path
            The file removed.

        Raises
        ----------
        UsageError
            The rule belongs to a ruleset.
        UnknownRuleError
            No such rule.
        ProjectEnvironmentError
            The file cannot be removed.
    """
    rule: RuleDefinition = find_rule(catalog, reference)
    if not rule.custom:
        raise UsageError(f"'{rule.id}' belongs to the ruleset {rule.qualified_set} and cannot be deleted.", f"Turn it off with: rule --disable {rule.code}")
    target: Path = custom_file(rules_directory, rule.category, rule.name)
    if not target.is_file():
        raise UnknownRuleError(rule.id)
    try:
        target.unlink()
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot delete '{target}': {error.strerror}.") from None
    return target

def reset_selectors(rule: RuleDefinition) -> tuple[str, ...]:
    """
        Selectors whose sections `rule --reset` removes: the qualified ID, the code and the aliases of the rule.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.

        Returns
        ----------
        tuple[str, ...]
            The selectors.
    """
    return rule.selectors

def reset_rule_file(rules_directory: Path, rule: RuleDefinition) -> Path | None:
    """
        File part of `rule --reset`: a custom rule file is re-rendered from the template, in the language of the
        rule.

        Parameters
        ----------
        rules_directory : Path
            Custom rules directory.
        rule : RuleDefinition
            The rule.

        Returns
        ----------
        Path | None
            The file re-rendered, None for a rule of a set.

        Raises
        ----------
        ProjectEnvironmentError
            The file cannot be written.
    """
    if not rule.custom:
        return None
    target: Path = custom_file(rules_directory, rule.category, rule.name)
    if not target.is_file():
        return None
    write_atomically(target, render_rule_skeleton(rule.category, rule.name, None if rule.language == "c" else rule.language))
    return target

def export_text(rule: RuleDefinition, configured: dict[str, str], config_file: Path) -> str:
    """
        Text of `rule --export`: the rule definition with the effective argument values of the project as
        defaults; examples that fail with those values are removed (and the status lowered to preview when a
        stable rule loses its good or bad example), each change explained in a header comment.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        configured : dict[str, str]
            Raw values set for it in the project config.
        config_file : Path
            Project config file (named in the header).

        Returns
        ----------
        str
            The text.

        Raises
        ----------
        RuleDefinitionError
            The exported text does not load.
    """
    editor: IniEditor = IniEditor(Path(rule.source).read_text(encoding="utf-8"))
    for argument in rule.arguments:
        if argument in configured:
            editor.set(f"argument:{argument}", "default", configured[argument])
    header: list[str] = [f"# Exported by jccs from {rule.source}", f"# with the argument values of {config_file}."]
    exported: RuleDefinition = load_rule_text(editor.text(), rule.category, rule.name, base_directory=Path(rule.source).parent.parent)
    failing: list[str] = [result.example_id for result in run_rule_examples(exported) if not result.passed]
    for example_id in failing:
        for section in [section for section in editor.sections() if section == f"example:{example_id}" or section.startswith(f"example:{example_id}:")]:
            editor.remove_section(section)
        header.append(f"# Example '{example_id}' was removed: it does not match the exported values.")
    kinds: set[str] = {example.kind.value for example in exported.examples if example.id not in failing}
    if failing and exported.status.value == "stable" and kinds != {"good", "bad"}:
        editor.set("rule", "status", "preview")
        header.append("# Status set to preview: a stable rule needs a good and a bad example.")
    editor.lines[0:0] = [*header, ""]
    return editor.text()


def export_rule(catalog: RuleCatalog, reference: str, configured_of: dict[str, str] | None, config_file: Path, target: Path) -> Path:
    """
        `rule --export`: write the rule definition with its effective argument values (project config applied).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        reference : str
            Qualified ID or code.
        configured_of : dict[str, str] | None
            Raw values set for the rule in the project config (None: none).
        config_file : Path
            Project config file.
        target : Path
            Destination.

        Returns
        ----------
        Path
            The file written.

        Raises
        ----------
        UsageError
            The reference is a 2.x ID.
        UnknownRuleError
            No such rule.
        ProjectEnvironmentError
            The destination exists or cannot be written.
    """
    rule: RuleDefinition = find_rule(catalog, reference)
    require_new(target)
    write_atomically(target, export_text(rule, configured_of or {}, config_file))
    return target

def read_import(source: Path) -> ImportedRule:
    """
        Read and load a rule file for `rule --import`, as the custom rule `project:<category>/<name>`.

        Parameters
        ----------
        source : Path
            The rule file.

        Returns
        ----------
        ImportedRule
            The file and its rule.

        Raises
        ----------
        RuleDefinitionError
            The file is not a valid rule.
        IniSyntaxError
            The file breaks the INI dialect.
        ProjectEnvironmentError
            The file cannot be read.
    """
    text, category, name = read_rule_file(source)
    imported: RuleDefinition = load_rule_text(text, category, name, base_directory=source.parent.parent)
    return ImportedRule(text, category, name, imported)


def import_rule(rules_directory: Path, load_catalog: Callable[[], RuleCatalog], source: Path, custom_prefix: str = DEFAULT_CUSTOM_PREFIX) -> Path:
    """
        `rule --import`: validate an external rule file and install it as a custom rule (with its fixtures).

        Parameters
        ----------
        rules_directory : Path
            Custom rules directory.
        load_catalog : Callable[[], RuleCatalog]
            Loads the rules of the project (built-in and custom), after the file checks, like the command.
        source : Path
            The rule file.
        custom_prefix : str
            Prefix of custom rule codes.

        Returns
        ----------
        Path
            The file written.

        Raises
        ----------
        RuleDefinitionError
            The file is invalid, or its code or selectors clash with another rule.
        ProjectEnvironmentError
            The target exists, or a file cannot be read or written.
    """
    imported: ImportedRule = read_import(source)
    code: str = imported.rule.code
    if custom_prefix and code != imported.rule.id and not code.startswith(custom_prefix):
        raise RuleDefinitionError(
            f"Code '{code}' of '{source.name}' does not start with '{custom_prefix}', the prefix of the custom rules.",
            f"A rule exported from a ruleset keeps its code: give it a code that starts with '{custom_prefix}' in the file, "
            f"or copy the rule with: jccs rule --duplicate {code}",
            path=str(source),
        )
    target: Path = custom_file(rules_directory, imported.category, imported.name)
    require_new(target)
    catalog: RuleCatalog = load_catalog()
    RuleCatalog([*catalog.rules.values(), imported.rule], catalog.rulesets, custom_prefix=custom_prefix)
    install_rule(imported.text, source.parent, target)
    return target
