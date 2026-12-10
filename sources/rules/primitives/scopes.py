from collections.abc import Iterator

from sources.analysis.project import ProjectContext
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.enums import Layer, NodeKind
from sources.rules.primitives.base import CheckRun, Finding, Primitive


def _global_names(unit: CUnit, project: ProjectContext) -> frozenset[str]:
    """
        Global identifiers visible in a file: its own file-scope variables and functions (static or not), and the
        non-static functions and file-scope variables of the whole project.

        Parameters
        ----------
        unit : CUnit
            The file.
        project : ProjectContext
            The project.

        Returns
        ----------
        frozenset[str]
            The names.
    """
    names: set[str] = {function.name for function in unit.functions + unit.prototypes}
    names.update(variable.name for variable in unit.variables if not variable.local)
    for index in (project.function_definitions, project.function_prototypes):
        names.update(name for name, located in index.items() if any("static" not in item.item.storage for item in located))
    names.update(name for name, located in project.variables.items() if any(not item.item.local and "static" not in item.item.storage for item in located))
    return frozenset(names)


def _local_names(function: Node) -> Iterator[Token]:
    """
        Name tokens of the parameters and local variables of a function definition (local prototypes and `extern`
        declarations excluded).

        Parameters
        ----------
        function : Node
            The FUNCTION_DEFINITION.

        Returns
        ----------
        Iterator[Token]
            The name tokens.
    """
    parameters: Node | None = function.fields["declarator"].fields.get("own_parameters")
    if parameters is not None:
        for parameter in parameters.children:
            token: Token | None = parameter.fields.get("name_token")
            if parameter.kind is NodeKind.PARAMETER and token is not None:
                yield token
    for declaration in function.fields["body"].walk():
        if declaration.kind is not NodeKind.DECLARATION or "extern" in declaration.fields.get("storage", frozenset()):
            continue
        for item in declaration.fields.get("declarators", ()):
            declarator: Node = item.fields["declarator"] if item.kind is NodeKind.INIT_DECLARATOR else item
            token = declarator.fields.get("name_token")
            if token is not None and not declarator.fields.get("declares_function"):
                yield token


class Shadowing(Primitive):
    """
        Parameters and local variables of function definitions that have the name of a global identifier: a
        file-scope variable or a function of the same file, or a non-static function or file-scope variable of the
        project. Declarations of system headers are not known.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "shadowing".
    """

    kind = "shadowing"
    layer = Layer.PROJECT
    where_keys = frozenset({"name"})
    default_message = "{code}: '{name}' shadows a global identifier"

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
        for unit in run.units():
            globals_: frozenset[str] = _global_names(unit, run.project)
            found: list[Finding] = []
            for function in unit.nodes(NodeKind.FUNCTION_DEFINITION):
                for token in _local_names(function):
                    if token.text in globals_ and run.selection.name_matches(token.text):
                        found.append(Finding(unit.path, token.line, token.column, token.end_line, token.end_column, name=token.text, value=token.text, node_key=token.index))
            yield from sorted(found, key=lambda finding: (finding.line, finding.column))


# Nodes that lead from an lvalue to the variable it writes (`v[i]`, `v.x`, `(v)`).
LVALUE_KINDS: frozenset[NodeKind] = frozenset({NodeKind.SUBSCRIPT_EXPRESSION, NodeKind.MEMBER_EXPRESSION, NodeKind.PARENTHESIZED_EXPRESSION})


def _written_name(node: Node) -> str | None:
    """
        Variable written by an lvalue: the name under subscripts, `.` members and parentheses.

        Parameters
        ----------
        node : Node
            The lvalue.

        Returns
        ----------
        str | None
            The name, or None when the lvalue goes through a pointer (`->`, `*`).
    """
    while node.kind in LVALUE_KINDS:
        if node.kind is NodeKind.MEMBER_EXPRESSION and node.fields.get("operator") == "->":
            return None
        inner: Node | None = node.fields.get("value") if node.kind is not NodeKind.PARENTHESIZED_EXPRESSION else (node.children[0] if node.children else None)
        if inner is None:
            return None
        node = inner
    return node.name if node.kind is NodeKind.IDENTIFIER else None


class StaticWritten(Primitive):
    """
        File-scope and `static` local variables that have an initialiser in their declaration and are written in the
        same file (assignment, `++` or `--` on the variable, an element or a member of it). Writes through pointers
        and writes from other files are not seen.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "static_written".
    """

    kind = "static_written"
    layer = Layer.SYNTAX
    where_keys = frozenset({"name"})
    default_message = "{code}: '{name}' is initialised in its declaration and written at run time"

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
        for unit in run.units():
            written: set[str] = set()
            for node in unit.nodes(NodeKind.ASSIGNMENT_EXPRESSION, NodeKind.UPDATE_EXPRESSION):
                target: Node | None = node.fields.get("left") if node.kind is NodeKind.ASSIGNMENT_EXPRESSION else node.fields.get("operand")
                name: str | None = _written_name(target) if target is not None else None
                if name is not None:
                    written.add(name)
            for variable in unit.variables:
                if variable.node.kind is not NodeKind.INIT_DECLARATOR or variable.name not in written or not run.selection.name_matches(variable.name):
                    continue
                token: Token | None = variable.node.fields["declarator"].fields.get("name_token")
                if token is not None:
                    yield Finding(unit.path, token.line, token.column, token.end_line, token.end_column, name=variable.name, value=variable.name, node_key=token.index)
