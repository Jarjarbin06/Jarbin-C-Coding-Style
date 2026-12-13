"""
    Check primitives (plan 19, section 2.1; plan 21, section 4). An addon subclasses `Primitive`, declares its `kind`,
    `layer`, `languages` and `parameters`, and yields `Finding`s from `run`. Addon primitives read the project through
    the read-only `ProjectView` (`project_view(run)`), never through the internal project context.
"""
from typing import Any

from sources.analysis.project import ProjectContext
from sources.enums import ArgumentType, Layer
from sources.languages.view import ContextView, ProjectView
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive, node_finding, token_finding


__all__ = [
    "ArgumentSpec",
    "ArgumentType",
    "CheckRun",
    "Finding",
    "Layer",
    "Primitive",
    "ProjectView",
    "node_finding",
    "project_view",
    "token_finding",
]


def project_view(run: CheckRun) -> ProjectView:
    """
        Read-only view of the project of a check run (plan 19, section 5.3). The concrete types are tested first: the
        `isinstance` check against the runtime-checkable `ProjectView` protocol is slow and only runs for another
        project object.

        Parameters
        ----------
        run : CheckRun
            The run a primitive received.

        Returns
        ----------
        ProjectView
            The view: `root`, `files`, `unit`, `index`, `settings`.
    """
    project: Any = run.project
    kind: type = type(project)
    if kind is ContextView:
        return project
    if kind is ProjectContext or not isinstance(project, ProjectView):
        return ContextView(project)
    return project
