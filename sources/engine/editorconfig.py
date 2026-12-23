"""
    Rule arguments taken from `.editorconfig` (plan 36, POLISH-04): for each bound rule whose `[argument:<name>]`
    declares a property (rule schema 6), the value the `.editorconfig` files give to the files of the rule's language,
    when `[rule:<id>]` and `--override` leave the argument alone, every such file agrees and the value lies within the
    bounds the ruleset allows. Anything else keeps the ruleset value and gives one notice.
"""
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from sources.configs.editorconfig import EditorconfigReader
from sources.constants import EDITORCONFIG_FILE_NAME, EDITORCONFIG_OFF
from sources.rules.definition import EditorconfigBinding


def _number(value: float) -> str:
    """
        A bound as written in a message (`99`, not `99.0`).

        Parameters
        ----------
        value : float
            The bound.

        Returns
        ----------
        str
            Its text.
    """
    return str(int(value)) if float(value).is_integer() else str(value)


def _accepted(binding: EditorconfigBinding, kind: str, choices: tuple[str, ...], value: str) -> str | None:
    """
        Why a property value cannot set an argument, or None when it can.

        Parameters
        ----------
        binding : EditorconfigBinding
            The binding of the argument.
        kind : str
            Argument type (`int`, `bool`, `enum`).
        choices : tuple[str, ...]
            Choices of an enum argument.
        value : str
            The property value (lower case).

        Returns
        ----------
        str | None
            The reason, or None.
    """
    if kind == "int":
        if not value.isdigit():
            return "not a number"
        number: int = int(value)
        if (binding.minimum is not None and number < binding.minimum) or (binding.maximum is not None and number > binding.maximum):
            low: str = _number(binding.minimum) if binding.minimum is not None else "-"
            high: str = _number(binding.maximum) if binding.maximum is not None else "-"
            return f"outside {low}..{high}"
        return None
    if kind == "bool":
        return None if value in ("true", "false") else "not true or false"
    return None if value in choices else f"not one of {', '.join(choices)}"


def editorconfig_arguments(plan: Any, root: Path, paths: Iterable[str], language_of: Any, fixed: Mapping[str, frozenset[str]],
                           suffix_of: Any = None) -> tuple[dict[str, dict[str, str]], list[str]]:
    """
        Raw argument values `.editorconfig` gives to the rules of a plan, and the notices of the values it cannot
        give (see the module description).

        Parameters
        ----------
        plan : ActivePlan
            The plan built without `.editorconfig` (its active and dormant rules are read).
        root : Path
            Project root.
        paths : Iterable[str]
            Files of the run.
        language_of : Callable[[str], str]
            Language of a file ("" for a file of no checked language).
        fixed : Mapping[str, frozenset[str]]
            Arguments set by `[rule:<id>]` or `--override`, by rule ID (`plan.fixed_arguments`): never changed.
        suffix_of : Callable[[str], str] | None
            Usual suffix of a language (`.py`): a file of that language without extension (a script recognised by its
            shebang) reads the sections of `<path><suffix>` (plan 37, HARDEN-21). None: the path as it is.

        Returns
        ----------
        tuple[dict[str, dict[str, str]], list[str]]
            Raw values by rule ID and argument, and the notices (one per argument).
    """
    files: list[str] = list(paths)
    bound: list[Any] = [rule for rule in (*plan.rules, *plan.dormant) if rule.rule.editorconfig]
    if not bound or not any(path == EDITORCONFIG_FILE_NAME or path.endswith("/" + EDITORCONFIG_FILE_NAME) for path in files) \
            and not (root / EDITORCONFIG_FILE_NAME).is_file():
        return {}, []
    reader: EditorconfigReader = EditorconfigReader(root)
    languages: dict[str, list[str]] = {}
    for path in files:
        language: str = language_of(path)
        if language:
            languages.setdefault(language, []).append(path)
    properties: dict[str, dict[str, str]] = {}
    values: dict[str, dict[str, str]] = {}
    notices: list[str] = []
    for rule in bound:
        definition: Any = rule.rule
        for argument, binding in definition.editorconfig.items():
            if argument in fixed.get(definition.id, frozenset()):
                continue
            found: dict[str, list[str]] = {}
            for path in languages.get(definition.language, ()):
                if path not in properties:
                    looked: str = path
                    if suffix_of is not None and "." not in path.rsplit("/", 1)[-1]:
                        looked = path + suffix_of(definition.language)
                    properties[path] = reader.properties(looked)
                value: str | None = properties[path].get(binding.property)
                if value is not None and value != EDITORCONFIG_OFF:
                    found.setdefault(value, []).append(path)
            if not found:
                continue
            label: str = f"{EDITORCONFIG_FILE_NAME} sets {binding.property}"
            if len(found) > 1:
                shown: str = ", ".join(f"{value} ({len(found[value])} file(s))" for value in sorted(found))
                notices.append(f"{label} differently for the {definition.language} files: {shown}; {definition.id} keeps {argument} = "
                               f"{rule.arguments.get(argument)!s}")
                continue
            value = next(iter(found))
            spec: Any = definition.arguments[argument]
            reason: str | None = _accepted(binding, spec.type.value, tuple(spec.choices), value)
            if reason is not None:
                notices.append(f"{label} = {value} ({reason}); the {definition.ruleset or definition.package} ruleset keeps {argument} = "
                               f"{rule.arguments.get(argument)!s} for {definition.id}")
                continue
            values.setdefault(definition.id, {})[argument] = value
    return values, notices

