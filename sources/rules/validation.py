from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sources.configs.custom_rules import read_rule_file, rule_id_of
from sources.engine.examples import ExampleResult, run_rule_examples
from sources.errors.config import IniSyntaxError, RuleDefinitionError
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_text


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
        return {"schema_version": 1, "path": str(self.path), "valid": self.valid, "problems": list(self.problems)}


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
    examples: list[ExampleResult] = run_rule_examples(result.rule)
    result.examples_run = True
    result.examples_total = len(examples)
    result.examples_passed = sum(1 for example in examples if example.passed)
    for example in examples:
        for problem in example.problems:
            result.problems.append({"line": None, "message": f"example '{example.example_id}': {problem}", "hint": None})


def validate_rule_file(path: Path) -> RuleValidation:
    """
        `rule --validate <path>`: read the file, check that its name matches its ID, load it and run its examples.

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
    result: RuleValidation = RuleValidation(path)
    try:
        text, category, name = read_rule_file(path)
        if path.stem != name:
            result.problems.append({"line": None, "message": f"the file must be named {name}.ini to match id {category}/{name}", "hint": None})
        result.rule = load_rule_text(text, category, name, base_directory=path.parent.parent)
        _run_examples(result)
    except (RuleDefinitionError, IniSyntaxError) as error:
        result.problems.append(_problem(error))
    return result


def validate_rule_text(text: str, path: Path, *, examples: bool = True) -> RuleValidation:
    """
        `rule --validate` on an unsaved text that will be written at `path` (live validation of the UI): the ID must
        match the file name, the text must load (fixtures are read relative to `path`), then the examples run.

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
    result: RuleValidation = RuleValidation(path)
    try:
        category, name = rule_id_of(text, str(path))
        if path.stem != name:
            result.problems.append({"line": None, "message": f"the file must be named {name}.ini to match id {category}/{name}", "hint": None})
        result.rule = load_rule_text(text, category, name, base_directory=path.parent.parent)
        if examples:
            _run_examples(result)
    except (RuleDefinitionError, IniSyntaxError) as error:
        result.problems.append(_problem(error))
    return result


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
