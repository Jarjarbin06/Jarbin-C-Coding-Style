"""
    Support of the primitive and fixer tests: run one `typescript:` primitive with chosen parameters on files held in
    memory (the project comes from a real `jccs check` run, read through the project view), and apply a fixer at a
    position. Not a test module: it defines no `JT_` function.
"""
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

from jccs_api.testing import CheckResult, run_check
from jccs_typescript.addon import ADDON
from jccs_typescript.unit import TypeScriptUnit, analyse_source

from ..helpers import source


__all__ = ["apply_fix", "findings", "positions", "unit_of"]


# A cheap rule selected by the runs that only build the project context of the files.
CONTEXT_RULE: str = "TSGOOGLE-S19"


def findings(files: Mapping[str, str], primitive: Any, config: str = "", **parameters: Any) -> list[tuple[str, int, int, str]]:
    """
        Findings of a primitive on files: the defaults of its parameters, overridden by `parameters`.

        Parameters
        ----------
        files : Mapping[str, str]
            Content by relative path (project files such as `tsconfig.json` included).
        primitive : Any
            The primitive instance.
        config : str
            Content of `.JCCS/jccs.ini` (`[addon:typescript]` settings).
        **parameters : Any
            Parameter values.

        Returns
        ----------
        list[tuple[str, int, int, str]]
            (path, line, column, name) of each finding, in the order of the primitive.
    """
    result: CheckResult = run_check(dict(files), config, addons=(ADDON,), only=(CONTEXT_RULE,))
    project: Any = result.report.project
    values: dict[str, Any] = {spec.name: spec.default for spec in primitive.parameters}
    values.update(parameters)
    sources: tuple[Any, ...] = tuple(project.files[path] for path in sorted(files) if path in project.files
                                     and str(project.files[path].language) == "typescript")
    run: Any = SimpleNamespace(project=project, files=sources, parameters=values)
    return [(item.path, item.line, item.column, str(item.name)) for item in primitive.run(run)]


def positions(files: Mapping[str, str], primitive: Any, config: str = "", **parameters: Any) -> list[tuple[int, int]]:
    """
        (line, column) of the findings of a primitive on one or several files.

        Parameters
        ----------
        files : Mapping[str, str]
            Content by relative path.
        primitive : Any
            The primitive.
        config : str
            Content of `.JCCS/jccs.ini`.
        **parameters : Any
            Parameter values.

        Returns
        ----------
        list[tuple[int, int]]
            The positions.
    """
    return [(line, column) for _, line, column, _ in findings(files, primitive, config, **parameters)]


def apply_fix(fixer: Any, text: str, line: int, column: int, path: str = "sample.ts") -> str:
    """
        Text after the edits a fixer proposes for a diagnostic at a position (unchanged when it proposes none).

        Parameters
        ----------
        fixer : Any
            The fixer.
        text : str
            The file content.
        line : int
            1-based line of the diagnostic.
        column : int
            1-based column of the diagnostic.
        path : str
            Relative path (its name gives the kind).

        Returns
        ----------
        str
            The fixed text.
    """
    context: Any = SimpleNamespace(source=source(text, path), unit=None, parameters={}, eol="\n",
                                   diagnostic=SimpleNamespace(location=SimpleNamespace(line=line, column=column)))
    result: str = text
    for edit in sorted(fixer.propose(context), key=lambda item: item.start, reverse=True):
        result = result[:edit.start] + edit.replacement + result[edit.end:]
    return result


def unit_of(text: str, path: str = "sample.ts") -> TypeScriptUnit:
    """
        Unit of a text (for the verifier).

        Parameters
        ----------
        text : str
            The content.
        path : str
            Relative path.

        Returns
        ----------
        TypeScriptUnit
            The unit.
    """
    return analyse_source(source(text, path))
