from dataclasses import dataclass
from typing import Any, ClassVar

from textual import events
from textual.binding import Binding, BindingType
from textual.message import Message
from textual.widgets import Tree
from textual.widgets.tree import TreeNode


# Width of the tri-state box at the start of a label (`[x]`).
BOX_WIDTH: int = 3


@dataclass(frozen=True, slots=True)
class NodeRef:
    """
        What a node of the rule tree stands for (ui/06 section 4.1).
        (dataclass)

        Attributes
        ----------
        kind : str
            `category`, `rule` or `check`.
        category : str
            Category.
        rule_id : str
            Rule ID ("" for a category).
        check_id : str
            Check ID ("" unless a check).
    """

    kind: str
    category: str
    rule_id: str = ""
    check_id: str = ""


class RuleTree(Tree[NodeRef]):
    """
        Tree table of the Catalogue (ui/06 section 4.1): category > rule > check with a tri-state box on each line.
        `Space` or a click on the box toggles, `Enter` opens the rule (expands a category), `Right` and `Left`
        expand and collapse, the list keys move.
        (Tree -> RuleTree)
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("space", "toggle_state", "Toggle", show=False),
        Binding("enter", "open_node", "Open", show=False),
        Binding("right", "expand_node", "Expand", show=False),
        Binding("left", "collapse_node", "Collapse", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("g,home", "scroll_home", "First", show=False),
        Binding("G,end", "scroll_end", "Last", show=False),
        Binding("full_stop,shift+f10,menu", "context_menu", "Menu", show=False),
    ]

    class Toggled(Message):
        """
            The box of a node was toggled (Space or a click).
            (Message -> Toggled)

            Attributes
            ----------
            ref : NodeRef
                The node.
        """

        def __init__(self, ref: NodeRef) -> None:
            """
                Create the message.

                Parameters
                ----------
                ref : NodeRef
                    The node.

                Returns
                ----------
                None
                    Nothing.
            """
            super().__init__()
            self.ref: NodeRef = ref

    class Opened(Message):
        """
            A rule or check node was opened (Enter or a double click).
            (Message -> Opened)

            Attributes
            ----------
            ref : NodeRef
                The node.
        """

        def __init__(self, ref: NodeRef) -> None:
            """
                Create the message.

                Parameters
                ----------
                ref : NodeRef
                    The node.

                Returns
                ----------
                None
                    Nothing.
            """
            super().__init__()
            self.ref: NodeRef = ref

    class MenuRequested(Message):
        """
            The context menu of a node was asked (`.`, `Shift+F10`, `Menu`, right click).
            (Message -> MenuRequested)

            Attributes
            ----------
            ref : NodeRef
                The node.
            at : tuple[int, int] | None
                Screen offset of a right click.
        """

        def __init__(self, ref: NodeRef, at: tuple[int, int] | None = None) -> None:
            """
                Create the message.

                Parameters
                ----------
                ref : NodeRef
                    The node.
                at : tuple[int, int] | None
                    Screen offset.

                Returns
                ----------
                None
                    Nothing.
            """
            super().__init__()
            self.ref: NodeRef = ref
            self.at: tuple[int, int] | None = at

    def __init__(self, **kwargs: Any) -> None:
        """
            Create the tree (root hidden).

            Parameters
            ----------
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__("rules", **kwargs)
        self.show_root = False
        self.guide_depth = 2

    def on_mount(self) -> None:
        """
            Use the arrows of the symbol set.

            Returns
            ----------
            None
                Nothing.
        """
        symbols: Any = getattr(self.app, "symbols", None)
        if symbols is not None:
            self.ICON_NODE = f"{symbols['expand']} "
            self.ICON_NODE_EXPANDED = f"{symbols['collapse']} "

    @property
    def cursor_ref(self) -> NodeRef | None:
        """
            Node under the cursor.

            Returns
            ----------
            NodeRef | None
                Its reference.
        """
        node: TreeNode[NodeRef] | None = self.cursor_node
        return node.data if node is not None else None

    def action_toggle_state(self) -> None:
        """
            `Space`: toggle the box of the cursor node.

            Returns
            ----------
            None
                Nothing.
        """
        ref: NodeRef | None = self.cursor_ref
        if ref is not None:
            self.post_message(self.Toggled(ref))

    def action_open_node(self) -> None:
        """
            `Enter`: a category expands or collapses, a rule or check opens.

            Returns
            ----------
            None
                Nothing.
        """
        node: TreeNode[NodeRef] | None = self.cursor_node
        if node is None or node.data is None:
            return
        if node.data.kind == "category":
            node.toggle()
        else:
            self.post_message(self.Opened(node.data))

    def action_context_menu(self) -> None:
        """
            `.`, `Shift+F10`, `Menu`: context menu of the cursor node.

            Returns
            ----------
            None
                Nothing.
        """
        ref: NodeRef | None = self.cursor_ref
        if ref is not None:
            self.post_message(self.MenuRequested(ref))

    def action_expand_node(self) -> None:
        """
            `Right`: expand the cursor node.

            Returns
            ----------
            None
                Nothing.
        """
        node: TreeNode[NodeRef] | None = self.cursor_node
        if node is not None and node.allow_expand:
            node.expand()

    def action_collapse_node(self) -> None:
        """
            `Left`: collapse the cursor node, or go to its parent.

            Returns
            ----------
            None
                Nothing.
        """
        node: TreeNode[NodeRef] | None = self.cursor_node
        if node is None:
            return
        if node.allow_expand and node.is_expanded:
            node.collapse()
        elif node.parent is not None and node.parent is not self.root:
            self.move_cursor(node.parent)

    def find(self, ref: NodeRef) -> TreeNode[NodeRef] | None:
        """
            Node of a reference.

            Parameters
            ----------
            ref : NodeRef
                The reference.

            Returns
            ----------
            TreeNode[NodeRef] | None
                The node, None when not shown.
        """
        stack: list[TreeNode[NodeRef]] = list(self.root.children)
        while stack:
            node: TreeNode[NodeRef] = stack.pop()
            if node.data == ref:
                return node
            stack.extend(node.children)
        return None

    def select_ref(self, ref: NodeRef) -> bool:
        """
            Move the cursor to a node, expanding its ancestors first (the line of a node is known after a refresh).

            Parameters
            ----------
            ref : NodeRef
                The node.

            Returns
            ----------
            bool
                Whether the node exists.
        """
        node: TreeNode[NodeRef] | None = self.find(ref)
        if node is None:
            return False
        parent: TreeNode[NodeRef] | None = node.parent
        while parent is not None and parent is not self.root:
            parent.expand()
            parent = parent.parent
        self.call_after_refresh(self.move_cursor, node)
        return True

    async def _on_click(self, event: events.Click) -> None:
        """
            A click on a box toggles it; a double click on a rule opens it; other clicks move the cursor.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        meta: dict[str, Any] = event.style.meta
        line: Any = meta.get("line")
        if line is None or meta.get("toggle", False):
            await super()._on_click(event)
            return
        node: TreeNode[NodeRef] | None = self.get_node_at_line(line)
        self.cursor_line = line
        if node is None or node.data is None:
            return
        if getattr(event, "button", 1) == 3:
            self.post_message(self.MenuRequested(node.data, (event.screen_x, event.screen_y)))
            return
        tree_line: Any = self._tree_lines[line]
        start: int = tree_line._get_guide_width(self.guide_depth, self.show_root) + (len(self.ICON_NODE) if node.allow_expand else 0)
        x: int = event.x + int(self.scroll_offset.x)
        if start <= x < start + BOX_WIDTH:
            self.post_message(self.Toggled(node.data))
        elif getattr(event, "chain", 1) >= 2:
            if node.data.kind == "category":
                node.toggle()
            else:
                self.post_message(self.Opened(node.data))
