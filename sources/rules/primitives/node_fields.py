from sources.analysis.syntax import Node
from sources.enums import NodeKind


# Branch names returned by `if_branch` for an `if` statement nested directly in another one.
THEN_BRANCH: str = "then"

# Branch name of an `if` statement that is the `else` branch of another one.
ELSE_BRANCH: str = "else"


def if_branch(node: Node) -> str:
    """
        Branch of its parent `if` statement that a node is (without braces in between).

        Parameters
        ----------
        node : Node
            A node.

        Returns
        ----------
        str
            "then", "else", or "" when the parent is not an `if` statement.
    """
    parent: Node | None = node.parent
    if parent is None or parent.kind is not NodeKind.IF_STATEMENT:
        return ""
    if parent.fields.get("consequence") is node:
        return THEN_BRANCH
    if parent.fields.get("alternative") is node:
        return ELSE_BRANCH
    return ""


def split_else_if(node: Node) -> bool:
    """
        Whether an `if` statement is the `else` branch of another `if` and does not start on the line of the
        `else` keyword (`else` and `if` on two lines without braces).

        Parameters
        ----------
        node : Node
            A node.

        Returns
        ----------
        bool
            True for a split `else if`.
    """
    if node.kind is not NodeKind.IF_STATEMENT or if_branch(node) != ELSE_BRANCH:
        return False
    else_token = node.parent.fields.get("else_token")  # type: ignore[union-attr]
    return else_token is not None and node.line != else_token.line


def condition_of(node: Node) -> str:
    """
        Kind of the statement whose controlling expression contains a node (nearest CONDITION ancestor).

        Parameters
        ----------
        node : Node
            A node.

        Returns
        ----------
        str
            The kind (`if_statement`, `while_statement`...), or "" outside any condition.
    """
    for ancestor in node.ancestors():
        if ancestor.kind is NodeKind.CONDITION:
            return ancestor.parent.kind.value if ancestor.parent is not None else ""
        if ancestor.kind in (NodeKind.COMPOUND_STATEMENT, NodeKind.FUNCTION_DEFINITION):
            return ""
    return ""


def line_count(node: Node) -> int:
    """
        Number of lines a node spans.

        Parameters
        ----------
        node : Node
            A node.

        Returns
        ----------
        int
            The count (1 for a node on one line).
    """
    return node.end_line - node.line + 1


def defines_struct_tag(node: Node) -> bool:
    """
        Whether a declaration or typedef defines a structure tag (`struct name { ... }`) in its type.

        Parameters
        ----------
        node : Node
            A DECLARATION or TYPE_DEFINITION node.

        Returns
        ----------
        bool
            True when the type is a named structure with a body.
    """
    record: Node | None = node.fields.get("type_node")
    return record is not None and record.kind is NodeKind.STRUCT_SPECIFIER and bool(record.fields.get("has_body")) and record.fields.get("name") is not None


def declares_function(node: Node) -> bool:
    """
        Whether one of the declarators of a declaration declares a function (a prototype).

        Parameters
        ----------
        node : Node
            A DECLARATION node.

        Returns
        ----------
        bool
            True for a function declaration.
    """
    for item in node.fields.get("declarators", ()):
        declarator: Node = item.fields["declarator"] if item.kind is NodeKind.INIT_DECLARATOR else item
        if declarator.fields.get("declares_function"):
            return True
    return False


def after_function_definition(node: Node) -> bool:
    """
        Whether a file-scope item comes after a function definition of the same file.

        Parameters
        ----------
        node : Node
            A node.

        Returns
        ----------
        bool
            True when a function definition precedes it at file scope.
    """
    parent: Node | None = node.parent
    if parent is None or parent.kind is not NodeKind.TRANSLATION_UNIT:
        return False
    for sibling in parent.children:
        if sibling is node:
            return False
        if sibling.kind is NodeKind.FUNCTION_DEFINITION:
            return True
    return False


def has_type(node: Node) -> bool:
    """
        Whether the specifiers of a declaration or a function definition name a type (no implicit `int`).

        Parameters
        ----------
        node : Node
            A node.

        Returns
        ----------
        bool
            False when the node has specifiers without a type; True otherwise.
    """
    specifiers = node.fields.get("specifiers")
    return specifiers is None or bool(specifiers.has_type)
