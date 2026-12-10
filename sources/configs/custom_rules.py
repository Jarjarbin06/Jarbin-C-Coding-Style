import difflib
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sources.configs.editor import IniEditor
from sources.configs.ini import IniDocument, parse_ini
from sources.constants import IDENTIFIER_PATTERN
from sources.engine.examples import run_rule_examples
from sources.errors.config import RuleDefinitionError
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UnknownRuleError, UsageError
from sources.outputs.report import write_atomically
from sources.rules.catalog import BUILTIN_RULES_DIRECTORY, RuleCatalog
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


def builtin_file(category: str, name: str) -> Path:
    """
        Location of a built-in rule file (it may not exist).

        Parameters
        ----------
        category : str
            Category.
        name : str
            Name.

        Returns
        ----------
        Path
            The file path.
    """
    return BUILTIN_RULES_DIRECTORY / category / f"{name}.ini"


def find_rule(catalog: RuleCatalog, category: str, name: str) -> RuleDefinition:
    """
        Rule named by a `<category> <rule>` pair.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        category : str
            Category.
        name : str
            Rule name.

        Returns
        ----------
        RuleDefinition
            The rule.

        Raises
        ----------
        UnknownRuleError
            No rule has this ID.
    """
    rule_id: str = f"{category}/{name}"
    rule: RuleDefinition | None = catalog.rules.get(rule_id)
    if rule is None:
        raise UnknownRuleError(rule_id, difflib.get_close_matches(rule_id, list(catalog.rules), n=2))
    return rule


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


def builtin_names() -> frozenset[str]:
    """
        Names of the built-in rules (custom rules may not reuse them, RULE-10).

        Returns
        ----------
        frozenset[str]
            The names.
    """
    return frozenset(path.stem for path in BUILTIN_RULES_DIRECTORY.glob("*/*.ini"))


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


def create_rule(rules_directory: Path, category: str, name: str) -> Path:
    """
        `rule --create`: write a new custom rule skeleton (valid, in preview).

        Parameters
        ----------
        rules_directory : Path
            Custom rules directory.
        category : str
            Category.
        name : str
            Rule name.

        Returns
        ----------
        Path
            The file written.

        Raises
        ----------
        UsageError
            Invalid name, or the name of a built-in rule.
        ProjectEnvironmentError
            The file exists or cannot be written.
    """
    check_new_name(category, name)
    target: Path = custom_file(rules_directory, category, name)
    require_new(target)
    write_atomically(target, render_rule_skeleton(category, name))
    return target


def check_new_name(category: str, name: str, hint: str = "Custom rules cannot reuse built-in rule names; choose another name.") -> None:
    """
        Validation of the category and name of a new custom rule (`--create`, `--duplicate`).

        Parameters
        ----------
        category : str
            Category.
        name : str
            Rule name.
        hint : str
            Hint of the built-in name refusal.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            Invalid name, or the name of a built-in rule.
    """
    check_identifier(category, "category")
    check_identifier(name, "rule name")
    if name in builtin_names():
        raise UsageError(f"'{name}' is the name of a built-in rule.", hint)


def duplicate_text(rule: RuleDefinition, category: str, new_name: str) -> str:
    """
        Text of a copy of a rule under a new name: ID rewritten, code, aliases and Epitech reference cleared, loaded
        once to prove it is valid.

        Parameters
        ----------
        rule : RuleDefinition
            The rule copied.
        category : str
            Category (the rule's).
        new_name : str
            Name of the copy.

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
    editor.set("rule", "id", f"{category}/{new_name}")
    editor.set("rule", "code", "")
    editor.set("rule", "aliases", "")
    if editor.has_section("epitech"):
        editor.set("epitech", "ref", "")
    text: str = editor.text()
    load_rule_text(text, category, new_name, base_directory=source.parent.parent)
    return text


def duplicate_rule(rules_directory: Path, load_catalog: Callable[[], RuleCatalog], category: str, name: str, new_name: str) -> Path:
    """
        `rule --duplicate`: copy a rule under a new name in the same category, as a custom rule (its Epitech
        reference, code and aliases are cleared so that selectors stay unique), with its fixtures.

        Parameters
        ----------
        rules_directory : Path
            Custom rules directory.
        load_catalog : Callable[[], RuleCatalog]
            Loads the known rules (called after the name checks, like the command).
        category : str
            Category.
        name : str
            Rule name.
        new_name : str
            Name of the copy.

        Returns
        ----------
        Path
            The file written.

        Raises
        ----------
        UsageError
            Invalid new name.
        UnknownRuleError
            No such rule.
        ProjectEnvironmentError
            The target exists or cannot be written.
    """
    check_identifier(new_name, "rule name")
    if new_name in builtin_names():
        raise UsageError(f"'{new_name}' is the name of a built-in rule.", "Choose another name.")
    rule: RuleDefinition = find_rule(load_catalog(), category, name)
    target: Path = custom_file(rules_directory, category, new_name)
    require_new(target)
    text: str = duplicate_text(rule, category, new_name)
    install_rule(text, Path(rule.source).parent, target)
    return target


def delete_rule(rules_directory: Path, category: str, name: str) -> Path:
    """
        `rule --delete`: remove a custom rule file (fixtures are kept; the project settings are removed by the
        caller with `rule_settings.reset_rule`).

        Parameters
        ----------
        rules_directory : Path
            Custom rules directory.
        category : str
            Category.
        name : str
            Rule name.

        Returns
        ----------
        Path
            The file removed.

        Raises
        ----------
        UsageError
            The rule is built-in.
        UnknownRuleError
            No such custom rule.
        ProjectEnvironmentError
            The file cannot be removed.
    """
    target: Path = custom_file(rules_directory, category, name)
    if not target.is_file():
        if builtin_file(category, name).is_file():
            raise UsageError(f"'{category}/{name}' is a built-in rule and cannot be deleted.", f"Turn it off with: rule --disable {category} {name}")
        raise UnknownRuleError(f"{category}/{name}")
    try:
        target.unlink()
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot delete '{target}': {error.strerror}.") from None
    return target


def reset_selectors(rules_directory: Path, category: str, name: str) -> tuple[str, ...]:
    """
        Selectors whose sections `rule --reset` removes: the rule ID, plus the aliases of a built-in rule.

        Parameters
        ----------
        rules_directory : Path
            Custom rules directory.
        category : str
            Category.
        name : str
            Rule name.

        Returns
        ----------
        tuple[str, ...]
            The selectors.

        Raises
        ----------
        UnknownRuleError
            Neither a custom nor a built-in rule.
    """
    target: Path = custom_file(rules_directory, category, name)
    builtin: bool = builtin_file(category, name).is_file()
    if not target.is_file() and not builtin:
        raise UnknownRuleError(f"{category}/{name}")
    rule_id: str = f"{category}/{name}"
    if builtin:
        return RuleCatalog.load().get(rule_id).selectors
    return (rule_id,)


def reset_rule_file(rules_directory: Path, category: str, name: str) -> Path | None:
    """
        File part of `rule --reset`: a custom rule file is re-rendered from the template.

        Parameters
        ----------
        rules_directory : Path
            Custom rules directory.
        category : str
            Category.
        name : str
            Rule name.

        Returns
        ----------
        Path | None
            The file re-rendered, None for a built-in rule.

        Raises
        ----------
        ProjectEnvironmentError
            The file cannot be written.
    """
    target: Path = custom_file(rules_directory, category, name)
    if not target.is_file():
        return None
    write_atomically(target, render_rule_skeleton(category, name))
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


def export_rule(catalog: RuleCatalog, category: str, name: str, configured_of: dict[str, str] | None, config_file: Path, target: Path) -> Path:
    """
        `rule --export`: write the rule definition with its effective argument values (project config applied).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        category : str
            Category.
        name : str
            Rule name.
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
        UnknownRuleError
            No such rule.
        ProjectEnvironmentError
            The destination exists or cannot be written.
    """
    rule: RuleDefinition = find_rule(catalog, category, name)
    require_new(target)
    write_atomically(target, export_text(rule, configured_of or {}, config_file))
    return target


def read_import(source: Path) -> ImportedRule:
    """
        Read and load a rule file for `rule --import` (the built-in name refusal comes first, like the command).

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
        UsageError
            The rule reuses a built-in rule name.
        RuleDefinitionError
            The file is not a valid rule.
        IniSyntaxError
            The file breaks the INI dialect.
        ProjectEnvironmentError
            The file cannot be read.
    """
    text, category, name = read_rule_file(source)
    if name in builtin_names():
        raise UsageError(f"'{name}' is the name of a built-in rule.", "Rename the rule (id) before importing it.")
    imported: RuleDefinition = load_rule_text(text, category, name, base_directory=source.parent.parent)
    return ImportedRule(text, category, name, imported)


def import_rule(rules_directory: Path, load_catalog: Callable[[], RuleCatalog], source: Path) -> Path:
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

        Returns
        ----------
        Path
            The file written.

        Raises
        ----------
        UsageError
            The rule reuses a built-in rule name.
        RuleDefinitionError
            The file is invalid, or its selectors clash with another rule.
        ProjectEnvironmentError
            The target exists, or a file cannot be read or written.
    """
    imported: ImportedRule = read_import(source)
    target: Path = custom_file(rules_directory, imported.category, imported.name)
    require_new(target)
    RuleCatalog([*load_catalog().rules.values(), imported.rule])
    install_rule(imported.text, source.parent, target)
    return target
