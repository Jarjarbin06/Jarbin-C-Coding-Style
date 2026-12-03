from collections.abc import Iterator

from sources.analysis.tokens import Token
from sources.enums import ArgumentType, FileKind, Layer
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive


class SymbolLinkage(Primitive):
    """
        Report non-`static` functions and file-scope variables defined in a `.c` file and used by no other file
        of the project (they could be `static`). Uses the project context (cross-file references).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "symbol_linkage".
    """

    kind = "symbol_linkage"
    layer = Layer.PROJECT
    parameters = (
        ArgumentSpec("symbol_kinds", ArgumentType.LIST, default=("function", "variable"), item_type=ArgumentType.ENUM, choices=("function", "variable"), description="Kinds of symbols checked."),
        ArgumentSpec("exempt", ArgumentType.LIST, default=(), description="Names that never need to be static."),
    )
    where_keys = frozenset({"name"})
    default_message = "{code}: '{name}' is not used outside {path}; make it static"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        kinds: tuple[str, ...] = run.parameters["symbol_kinds"]
        exempt: frozenset[str] = frozenset(run.parameters["exempt"])
        for unit in run.units():
            if unit.source.kind is not FileKind.C:
                continue
            candidates: list[tuple[str, Token | None]] = []
            if "function" in kinds:
                candidates.extend((function.name, function.declarator.fields.get("name_token")) for function in unit.functions if not function.is_static)
            if "variable" in kinds:
                candidates.extend(
                    (variable.name, variable.node.fields.get("name_token") or variable.node.fields["declarator"].fields.get("name_token"))
                    for variable in unit.variables
                    if not variable.local and variable.is_definition and "static" not in variable.storage
                )
            for name, token in candidates:
                if name in exempt or token is None or not run.selection.name_matches(name):
                    continue
                if not run.project.is_used_outside(name, unit.path):
                    yield Finding(unit.path, token.line, token.column, token.end_line, token.end_column, name=name, value=name)
