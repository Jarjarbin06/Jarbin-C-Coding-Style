from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sources.configs.custom_rules import read_rule_file, rule_id_of
from sources.configs.project import ProjectConfig, find_project_root
from sources.constants import (
    BUILTIN_RULESETS_DIRECTORY,
    PACKAGE_SEPARATOR,
    PROGRAM_VERSION,
    PROJECT_DIRECTORY_NAME,
    RULE_VALIDATE_SCHEMA_VERSION,
)
from sources.engine.examples import ExampleResult, run_rule_examples
from sources.engine.plan import ActivePlan, build_plan
from sources.enums import RuleStatus
from sources.errors.base import JccsError, error_message
from sources.errors.config import ConfigError, IniSyntaxError, RuleDefinitionError
from sources.errors.environment import ProjectEnvironmentError
from sources.rules.catalog import RuleCatalog, rule_in_scope
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_file, load_rule_text
from sources.rules.rulesets import Ruleset, RulesetRegistry
from sources.utils.versions import check_constraint


@dataclass(slots=True)
class RuleValidation:
    """
        Result of `rule --validate` on a file or on an unsaved text (plan ui/06 section 8.5).
        (dataclass)

        Attributes
        ----------
        path : Path
            The file (or the place the text will be written).
        rule : RuleDefinition | None
            The loaded rule, None when it does not load.
        problems : list[dict[str, Any]]
            `line`, `message` and `hint` of each problem, in the order `rule --validate` prints them.
        notes : list[dict[str, Any]]
            `line`, `message` and `hint` of each remark that does not make the rule invalid, but that the author
            should know (the rule does not run in the project, an argument is unused, no example...).
        examples_run : bool
            Whether the examples ran.
        examples_total : int
            Number of examples run.
        examples_passed : int
            Number of examples that passed.
    """

    path: Path
    rule: RuleDefinition | None = None
    problems: list[dict[str, Any]] = field(default_factory=list)
    notes: list[dict[str, Any]] = field(default_factory=list)
    examples_run: bool = False
    examples_total: int = 0
    examples_passed: int = 0

    @property
    def valid(self) -> bool:
        """
            Whether no problem was found.

            Returns
            ----------
            bool
                True when valid.
        """
        return not self.problems

    @property
    def loads(self) -> bool:
        """
            Whether the rule loads (examples may still fail).

            Returns
            ----------
            bool
                True when the rule loaded.
        """
        return self.rule is not None

    def payload(self) -> dict[str, Any]:
        """
            JSON object of `rule --validate --json`.

            Returns
            ----------
            dict[str, Any]
                The object.
        """
        return {"schema_version": RULE_VALIDATE_SCHEMA_VERSION, "path": str(self.path), "valid": self.valid, "problems": list(self.problems), "notes": list(self.notes)}

    def problem(self, message: str, hint: str | None = None, line: int | None = None) -> None:
        """
            Add a problem (the rule is invalid).

            Parameters
            ----------
            message : str
                What is wrong.
            hint : str | None
                How to fix it.
            line : int | None
                Line of the file, when known.

            Returns
            ----------
            None
                Nothing.
        """
        self.problems.append({"line": line, "message": message, "hint": hint})

    def note(self, message: str, hint: str | None = None) -> None:
        """
            Add a note (the rule stays valid).

            Parameters
            ----------
            message : str
                What the author should know.
            hint : str | None
                What to do about it.

            Returns
            ----------
            None
                Nothing.
        """
        self.notes.append({"line": None, "message": message, "hint": hint})


def _problem(error: RuleDefinitionError | IniSyntaxError) -> dict[str, Any]:
    """
        Problem entry of a load error.

        Parameters
        ----------
        error : RuleDefinitionError | IniSyntaxError
            The error.

        Returns
        ----------
        dict[str, Any]
            `line`, `message` and `hint`.
    """
    return {"line": error.line, "message": str(error.args[0]) if error.args else "invalid rule", "hint": error.hint}


def _run_examples(result: RuleValidation) -> None:
    """
        Run the examples of a loaded rule and add one problem per failing expectation.

        Parameters
        ----------
        result : RuleValidation
            The validation, with its rule.

        Returns
        ----------
        None
            Nothing.
    """
    assert result.rule is not None
    try:
        examples: list[ExampleResult] = run_rule_examples(result.rule)
    except JccsError as error:
        result.problem(f"the examples cannot run: {_bare(error)}", error.hint)
        return
    result.examples_run = True
    result.examples_total = len(examples)
    result.examples_passed = sum(1 for example in examples if example.passed)
    for example in examples:
        for problem in example.problems:
            result.problems.append({"line": None, "message": f"example '{example.example_id}': {problem}", "hint": None})


@dataclass(frozen=True, slots=True)
class _Origin:
    """
        Where a validated rule file belongs: a built-in ruleset, or the custom rules of a project.
        (dataclass)

        Attributes
        ----------
        ruleset : Ruleset | None
            The built-in set of the file (None for a custom rule).
        root : Path | None
            Root of the project of a custom rule (None for a built-in rule).
        config : ProjectConfig | None
            Configuration of that project (None when it has none or it does not load).
        rules_directory : Path | None
            Custom rules directory of that project.
        addons : Any
            `AddonSet` the project enables (None: no addon), whose languages, primitives and fixers its rules may use.
    """

    ruleset: Ruleset | None
    root: Path | None
    config: ProjectConfig | None
    rules_directory: Path | None
    addons: Any = None


def _origin(path: Path, result: RuleValidation) -> _Origin:
    """
        Find where a rule file belongs: a file of `sources/rules/sets/<set>/<category>/` is a rule of that set, any
        other file is a custom rule of the project around it (its configuration is loaded; a broken configuration is a
        problem).

        Parameters
        ----------
        path : Path
            The rule file.
        result : RuleValidation
            The validation, for problems.

        Returns
        ----------
        _Origin
            The origin.
    """
    resolved: Path = path.resolve()
    try:
        relative: tuple[str, ...] = resolved.relative_to(BUILTIN_RULESETS_DIRECTORY.resolve()).parts
    except ValueError:
        relative = ()
    if len(relative) == 3:
        registry: RulesetRegistry = RulesetRegistry.builtin()
        found: tuple[Ruleset, ...] = registry.find(relative[0])
        if found:
            return _Origin(found[0], None, None, None)
    root: Path = find_project_root(resolved.parent)
    directory: Path = root / PROJECT_DIRECTORY_NAME
    if not directory.is_dir():
        return _Origin(None, None, None, None)
    try:
        from sources.addons.project import load_project
        from sources.services import Services

        config, addons = load_project(directory, Services.from_process())
    except (ConfigError, ProjectEnvironmentError) as error:
        result.problem(f"the configuration of the project {root} does not load: {error_message(error)}",
                       error.hint or "Fix .JCCS/.jccs.ini first: jccs check refuses to run until then.")
        return _Origin(None, root, None, directory / "rules")
    return _Origin(None, root, config, config.custom_rules_directory or directory / "rules", addons)


def _load(text: str, category: str, name: str, path: Path, origin: _Origin) -> RuleDefinition:
    """
        Load the text as the rule it will be: a rule of its built-in set, or a custom rule.

        Parameters
        ----------
        text : str
            Content of the file.
        category : str
            Category of its `id`.
        name : str
            Name of its `id`.
        path : Path
            The file.
        origin : _Origin
            Where it belongs.

        Returns
        ----------
        RuleDefinition
            The rule.

        Raises
        ----------
        RuleDefinitionError
            The text is not a valid rule.
        IniSyntaxError
            The text breaks the INI dialect.
    """
    if origin.ruleset is not None:
        return load_rule_text(text, category, name, base_directory=path.parent.parent, package=origin.ruleset.package,
                              ruleset=origin.ruleset.name, language=origin.ruleset.language)
    return load_rule_text(text, category, name, base_directory=path.parent.parent, addons=origin.addons)


def _check_location(result: RuleValidation, path: Path, category: str, name: str, origin: _Origin) -> None:
    """
        The file name must repeat the `id`, and so must its folder when the file is where jccs loads it from (a
        ruleset folder or the custom rules directory: `--import` places other files itself); a custom rule outside the
        custom rules directory of its project is never loaded by `jccs check` (a note).

        Parameters
        ----------
        result : RuleValidation
            The validation.
        path : Path
            The file.
        category : str
            Category of the `id`.
        name : str
            Name of the `id`.
        origin : _Origin
            Where it belongs.

        Returns
        ----------
        None
            Nothing.
    """
    if path.suffix != ".ini":
        result.problem(f"the file must have the .ini extension: {name}.ini", "jccs loads only <category>/<name>.ini files.")
    if path.stem != name:
        result.problem(f"the file must be named {name}.ini to match id {category}/{name}", f"Rename the file, or set id = {category}/{path.stem}.")
    loaded_from_folder: bool = origin.ruleset is not None or (origin.rules_directory is not None and path.resolve().parent.parent == origin.rules_directory.resolve())
    if loaded_from_folder and path.parent.name != category:
        result.problem(f"the file must be in a folder named {category} to match id {category}/{name} (it is in {path.parent.name}/)",
                       f"Move it to {category}/{name}.ini, or set id = {path.parent.name}/{name}.")
    if origin.ruleset is None and origin.rules_directory is not None:
        try:
            inside: bool = path.resolve().parent.parent == origin.rules_directory.resolve()
        except OSError:
            inside = False
        if not inside:
            result.note(f"jccs check does not load this file: it is not in the custom rules directory of the project ({origin.rules_directory})",
                        f"Install it with: jccs rule --import {path}")
    elif origin.ruleset is None:
        result.note("no JCCS project around this file (no .JCCS/ folder): it is checked alone, without the custom rules it could conflict with",
                    "Install it in a project with: jccs rule --import <file>, then validate it there.")


def _catalog(result: RuleValidation, rule: RuleDefinition, path: Path, origin: _Origin) -> RuleCatalog | None:
    """
        The catalog the rule will join (built-in sets, and the other custom rules of its project), with the rule in it.
        The code prefix of the rule is checked first; then its ID, code and selectors are checked against every other
        rule. A broken other file of the project is a note: it is skipped.

        Parameters
        ----------
        result : RuleValidation
            The validation.
        rule : RuleDefinition
            The rule.
        path : Path
            Its file.
        origin : _Origin
            Where it belongs.

        Returns
        ----------
        RuleCatalog | None
            The catalog with the rule, None when the rule clashes with another one.
    """
    prefix: str = origin.config.custom_prefix if origin.config is not None else ProjectConfig().custom_prefix
    builtin: RuleCatalog = RuleCatalog.load(addons=origin.addons)
    try:
        RuleCatalog([rule], builtin.rulesets, custom_prefix=prefix, addons=origin.addons)
    except RuleDefinitionError as error:
        result.problem(_bare(error), error.hint)
    resolved: Path = path.resolve()
    others: list[RuleDefinition] = [item for item in builtin.rules.values() if Path(item.source).resolve() != resolved]
    if origin.ruleset is None and origin.rules_directory is not None and origin.rules_directory.is_dir():
        for other_path in sorted(origin.rules_directory.glob("*/*.ini")):
            if other_path.resolve() == resolved:
                continue
            try:
                others.append(load_rule_file(other_path, origin.rules_directory, builtin=False, addons=origin.addons))
            except (RuleDefinitionError, IniSyntaxError) as error:
                result.note(f"another rule file of the project does not load, so the clashes with it were not checked: {other_path}",
                            f"Run: jccs rule --validate {other_path}")
    for other in others:
        if other.id == rule.id:
            result.problem(f"the rule id {rule.id} is already used by {other.source}", "Two files cannot define the same rule: rename one of them.")
            return None
    try:
        return RuleCatalog([*others, rule], builtin.rulesets, custom_prefix="", addons=origin.addons)
    except RuleDefinitionError as error:
        result.problem(_bare(error), error.hint)
        return None


def _bare(error: JccsError) -> str:
    """
        Message of an error without the file it names (the validation prints the file itself).

        Parameters
        ----------
        error : JccsError
            The error.

        Returns
        ----------
        str
            The message.
    """
    message: str = error_message(error)
    path: str | None = getattr(error, "path", None)
    return message[len(path) + 2:] if path and message.startswith(path + ": ") else message


def _qualified(rule: RuleDefinition, name: str) -> str:
    """
        Qualified ID of a rule named by `supersedes` or `conflicts_with` (a `<category>/<name>` is in the same set).

        Parameters
        ----------
        rule : RuleDefinition
            The rule that names it.
        name : str
            The name as written.

        Returns
        ----------
        str
            The qualified ID.
    """
    return name if PACKAGE_SEPARATOR in name else rule.id[:-len(rule.local_id)] + name


def _check_references(result: RuleValidation, rule: RuleDefinition, catalog: RuleCatalog) -> None:
    """
        `supersedes`, `conflicts_with` and `deprecated_by` must name known rules other than the rule itself;
        `rulesets` must name rulesets of the language of the rule; `requires_jccs` must be a valid constraint.

        Parameters
        ----------
        result : RuleValidation
            The validation.
        rule : RuleDefinition
            The rule.
        catalog : RuleCatalog
            Every known rule, the rule included.

        Returns
        ----------
        None
            Nothing.
    """
    for key, names in (("supersedes", rule.supersedes), ("conflicts_with", rule.conflicts_with)):
        for name in names:
            target: str = _qualified(rule, name)
            if target == rule.id:
                result.problem(f"'{key}' names the rule itself ({name})", f"Remove {name} from {key}.")
            elif target not in catalog.rules:
                result.problem(f"'{key}' names an unknown rule: {name}", "Write the qualified ID of a known rule, as jccs rule --list shows it.")
    if rule.deprecated_by:
        try:
            replacement: RuleDefinition = catalog.get(_qualified(rule, rule.deprecated_by) if "/" in rule.deprecated_by else rule.deprecated_by)
            if replacement.id == rule.id:
                result.problem("'deprecated_by' names the rule itself", "Name the rule that replaces it.")
        except ConfigError:
            result.problem(f"'deprecated_by' names an unknown rule: {rule.deprecated_by}", "Write the code or the qualified ID of the rule that replaces it.")
        if rule.status is not RuleStatus.DEPRECATED:
            result.note(f"'deprecated_by' is set but the status is {rule.status.value}", "Set status = deprecated, or empty deprecated_by.")
    for name in rule.rulesets:
        if not catalog.rulesets.find(name, rule.language):
            result.problem(f"'rulesets' names an unknown ruleset: {name}", catalog.rulesets.names_hint(rule.language))
    if rule.requires_jccs:
        try:
            if not check_constraint(rule.requires_jccs, PROGRAM_VERSION):
                result.note(f"this JCCS ({PROGRAM_VERSION}) does not match requires_jccs = {rule.requires_jccs}: jccs check skips the rule with a warning")
        except ValueError as error:
            result.problem(f"invalid requires_jccs '{rule.requires_jccs}': {error}", "Write a constraint such as >=3.0.0.")


def _check_binding(result: RuleValidation, rule: RuleDefinition, catalog: RuleCatalog) -> None:
    """
        Bind every check with the default argument values, as `jccs check` does: a parameter combination a
        primitive refuses is found even when the rule has no example.

        Parameters
        ----------
        result : RuleValidation
            The validation.
        rule : RuleDefinition
            The rule.
        catalog : RuleCatalog
            Every known rule, for the rulesets.

        Returns
        ----------
        None
            Nothing.
    """
    try:
        build_plan(RuleCatalog([rule], catalog.rulesets, custom_prefix="", addons=catalog.addons), ProjectConfig(), only=(rule.id,))
    except JccsError as error:
        result.problem(f"the rule cannot run: {_bare(error)}", error.hint)


def _check_contents(result: RuleValidation, rule: RuleDefinition) -> None:
    """
        Notes on what is legal but probably a mistake: unused arguments, no example, a preview rule.

        Parameters
        ----------
        result : RuleValidation
            The validation.
        rule : RuleDefinition
            The rule.

        Returns
        ----------
        None
            Nothing.
    """
    used: set[str] = {value.reference for check in rule.checks for value in check.parameters.values() if value.reference}
    messages: str = " ".join(check.message for check in rule.checks)
    for argument in rule.arguments:
        if argument not in used and "{" + argument + "}" not in messages:
            result.note(f"the argument '{argument}' is used by no check", f"Reference it as @{argument} in a check, or remove [argument:{argument}].")
    if not rule.examples:
        result.note("the rule has no example: nothing shows that it finds what it should", "Add a good and a bad [example:<id>] (required before status = stable).")
    if not rule.summary:
        result.note("the rule has no summary: jccs rule --list and jccs explain show nothing about it", "Describe what the rule checks in [rule] summary.")
    if not rule.rationale:
        result.note("the rule has no rationale: jccs explain cannot say why it exists", "Write why the rule exists in [rule] rationale.")


def _check_project(result: RuleValidation, rule: RuleDefinition, catalog: RuleCatalog, origin: _Origin) -> None:
    """
        For a custom rule of a project: its `[rule:<id>]` settings must fit it, and a note says when `jccs check`
        does not run it in the project, and why.

        Parameters
        ----------
        result : RuleValidation
            The validation.
        rule : RuleDefinition
            The rule.
        catalog : RuleCatalog
            Every known rule of the project, the rule included.
        origin : _Origin
            Where it belongs.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.configs.rule_settings import configured_values, validate_setting

    if origin.config is None or origin.rules_directory is None:
        return
    for key, value in configured_values(origin.config, rule).items():
        try:
            validate_setting(rule, key, value)
        except JccsError as error:
            result.problem(f"the project configuration sets an invalid value for this rule: {_bare(error)}", error.hint or "Fix the [rule:<id>] section of .JCCS/.jccs.ini.")
    try:
        plan: ActivePlan = build_plan(catalog, origin.config)
    except JccsError as error:
        result.problem(f"with this rule, jccs check refuses the project: {_bare(error)}", error.hint)
        return
    if rule.id in {bound.rule.id for bound in plan.rules}:
        return
    if plan.rulesets is not None and not rule_in_scope(rule, plan.rulesets):
        result.note(f"jccs check does not run this rule in the project: it runs only with the rulesets {', '.join(rule.rulesets)}, and the project uses {plan.rulesets.text()}",
                    "Change [rulesets] of .JCCS/.jccs.ini, or the rulesets key of the rule.")
    elif rule.status is RuleStatus.PREVIEW:
        result.note("jccs check does not run this rule in the project: it is in preview", f"Turn it on with: jccs rule --enable {rule.id}")
    else:
        result.note("jccs check does not run this rule in the project: the configuration turns it off", f"Turn it on with: jccs rule --enable {rule.id}")


def _validate(result: RuleValidation, read: Any, examples: bool) -> RuleValidation:
    """
        Every check of `rule --validate`: location, syntax and schema, then the context of the rule (code prefix,
        clashes with every other rule, references, rulesets), then, when no problem was found, the binding of the
        checks, the project settings and activity, and the examples. A rule that does not load stops after the load
        error.

        Parameters
        ----------
        result : RuleValidation
            The validation (its path is the file).
        read : Any
            Callable returning (text, category, name).
        examples : bool
            Whether the examples run.

        Returns
        ----------
        RuleValidation
            The result.
    """
    path: Path = result.path
    origin: _Origin = _origin(path, result)
    try:
        text, category, name = read()
        _check_location(result, path, category, name, origin)
        result.rule = _load(text, category, name, path, origin)
    except (RuleDefinitionError, IniSyntaxError) as error:
        result.problems.append(_problem(error))
        return result
    rule: RuleDefinition = result.rule
    catalog: RuleCatalog | None = _catalog(result, rule, path, origin)
    if catalog is not None:
        _check_references(result, rule, catalog)
    if catalog is not None and not result.problems:
        _check_binding(result, rule, catalog)
    if catalog is not None and not result.problems:
        _check_project(result, rule, catalog, origin)
    _check_contents(result, rule)
    if examples and not result.problems:
        _run_examples(result)
    elif examples:
        result.note("the examples did not run and the project was not checked: fix the problems above first, then validate again")
    return result


def validate_rule_file(path: Path) -> RuleValidation:
    """
        `rule --validate <path>`: every check a rule file can get (`_validate`), examples included.

        Parameters
        ----------
        path : Path
            The rule file.

        Returns
        ----------
        RuleValidation
            The result.

        Raises
        ----------
        ProjectEnvironmentError
            The file cannot be read.
    """
    return _validate(RuleValidation(path), lambda: read_rule_file(path), True)


def validate_rule_text(text: str, path: Path, *, examples: bool = True) -> RuleValidation:
    """
        `rule --validate` on an unsaved text that will be written at `path` (live validation of the UI): the same
        checks as `validate_rule_file`, the examples only when asked.

        Parameters
        ----------
        text : str
            Content of the rule file.
        path : Path
            Where the file is (or will be) written.
        examples : bool
            Whether the examples run once the rule loads.

        Returns
        ----------
        RuleValidation
            The result.
    """
    return _validate(RuleValidation(path), lambda: (text, *rule_id_of(text, str(path))), examples)


def run_validation_examples(result: RuleValidation) -> RuleValidation:
    """
        Run the examples of a validation whose rule loaded (second step of the live validation).

        Parameters
        ----------
        result : RuleValidation
            A result of `validate_rule_text(..., examples=False)`.

        Returns
        ----------
        RuleValidation
            The same result, with the example problems.
    """
    if result.rule is not None and not result.examples_run:
        _run_examples(result)
    return result
