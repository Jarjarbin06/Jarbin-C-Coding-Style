from collections.abc import Callable
from typing import Any

from textual import on
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Input, Label, TextArea, Tree
from textual.widgets.tree import TreeNode

from sources.ui.modals.dialogs import JccsModal


class TextViewerModal(JccsModal):
    """
        Read-only text (a completion script, a license, a raw JSON document) with `Copy` and, when a save callback is
        given, `Save as` (ui/09 sections 6 and 7.2). Result: `save` when Save as was pressed, else None.
        (JccsModal -> TextViewerModal)
    """

    def __init__(self, title: str, text: str, *, language: str | None = None, save: bool = False) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title.
            text : str
                Text shown.
            language : str | None
                Highlighting language of the TextArea (`json`, `bash`), None for plain text.
            save : bool
                Whether `Save as` is offered.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(classes="system-viewer")
        self._title: str = title
        self._text: str = text
        self._language: str | None = language
        self._save: bool = save

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog system-viewer-dialog"):
            yield Label(self._title, classes="dialog-title")
            area: TextArea = TextArea(self._text, read_only=True, id="viewer-text", soft_wrap=False, show_line_numbers=True)
            if self._language:
                try:
                    area.language = self._language
                except Exception:
                    pass
            yield area
            with Horizontal(classes="dialog-buttons"):
                yield Button("Copy", id="viewer-copy")
                if self._save:
                    yield Button("Save as...", id="viewer-save")
                yield Button("Close", id="viewer-close")

    def on_mount(self) -> None:
        """
            Focus the text.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#viewer-text", TextArea).focus()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Copy, save or close.

            Parameters
            ----------
            event : Button.Pressed
                The press.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        if event.button.id == "viewer-copy":
            self.app.copy(self._text, self._title)  # type: ignore[attr-defined]
        elif event.button.id == "viewer-save":
            self.dismiss("save")
        else:
            self.dismiss(None)


class JsonViewerModal(JccsModal):
    """
        JSON viewer (ui/09 section 6, row schema): collapsible tree, raw view, search, `Copy`, `Save as`. Result:
        `save` when Save as was pressed, else None.
        (JccsModal -> JsonViewerModal)
    """

    def __init__(self, title: str, data: Any, text: str) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title.
            data : Any
                The decoded document.
            text : str
                Its text (raw view, copy).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(classes="system-viewer")
        self._title: str = title
        self._data: Any = data
        self._text: str = text

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog system-viewer-dialog"):
            yield Label(self._title, classes="dialog-title")
            with Horizontal(classes="system-toolbar"):
                yield Input(placeholder="search keys and values", id="json-search")
                yield Label("", id="json-matches")
            tree: Tree[Any] = Tree("document", id="json-tree")
            tree.show_root = False
            yield tree
            yield TextArea(self._text, read_only=True, id="json-raw", soft_wrap=False)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Raw", id="json-toggle")
                yield Button("Copy", id="json-copy")
                yield Button("Save as...", id="json-save")
                yield Button("Close", id="json-close")

    def on_mount(self) -> None:
        """
            Fill the tree.

            Returns
            ----------
            None
                Nothing.
        """
        tree: Tree[Any] = self.query_one("#json-tree", Tree)
        self._add(tree.root, self._data)
        tree.root.expand()
        for child in tree.root.children:
            child.expand()
        self.query_one("#json-raw", TextArea).display = False
        tree.focus()

    def _add(self, node: TreeNode[Any], value: Any, key: str | None = None) -> None:
        """
            Add a value under a node.

            Parameters
            ----------
            node : TreeNode[Any]
                Parent node.
            value : Any
                The value.
            key : str | None
                Its key or index.

            Returns
            ----------
            None
                Nothing.
        """
        prefix: str = f"{key}: " if key is not None else ""
        if isinstance(value, dict):
            branch: TreeNode[Any] = node.add(f"{prefix}{{{len(value)}}}", data=prefix)
            for item_key, item in value.items():
                self._add(branch, item, str(item_key))
        elif isinstance(value, list):
            branch = node.add(f"{prefix}[{len(value)}]", data=prefix)
            for index, item in enumerate(value):
                self._add(branch, item, str(index))
        else:
            node.add_leaf(f"{prefix}{value!r}" if isinstance(value, str) else f"{prefix}{value}", data=prefix)

    @on(Input.Changed, "#json-search")
    def _search(self, event: Input.Changed) -> None:
        """
            Expand and select the first node whose label holds the search text; show the match count.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        needle: str = event.value.strip().lower()
        tree: Tree[Any] = self.query_one("#json-tree", Tree)
        matches: list[TreeNode[Any]] = []

        def walk(node: TreeNode[Any]) -> None:
            for child in node.children:
                if needle and needle in str(child.label).lower():
                    matches.append(child)
                walk(child)
        walk(tree.root)
        self.query_one("#json-matches", Label).update(f"{len(matches)} match{'es' if len(matches) != 1 else ''}" if needle else "")
        if matches:
            parent: TreeNode[Any] | None = matches[0].parent
            while parent is not None:
                parent.expand()
                parent = parent.parent
            tree.move_cursor(matches[0])

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Toggle the raw view, copy, save or close.

            Parameters
            ----------
            event : Button.Pressed
                The press.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        if event.button.id == "json-toggle":
            raw: TextArea = self.query_one("#json-raw", TextArea)
            raw.display = not raw.display
            self.query_one("#json-tree", Tree).display = not raw.display
            event.button.label = "Tree" if raw.display else "Raw"
        elif event.button.id == "json-copy":
            self.app.copy(self._text, self._title)  # type: ignore[attr-defined]
        elif event.button.id == "json-save":
            self.dismiss("save")
        else:
            self.dismiss(None)


def ask_path(view: Any, title: str, default: str, then: Callable[[str], Any]) -> None:
    """
        Ask a destination path with an InputModal (empty refused).

        Parameters
        ----------
        view : Any
            Widget whose app shows the modal.
        title : str
            Title.
        default : str
            Initial path.
        then : Callable[[str], Any]
            Called with the path.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.modals.dialogs import InputModal

    def answer(value: str | None) -> None:
        if value:
            then(value)
    view.app.push_screen(InputModal(title, "Path", default, validate=lambda text: None if text.strip() else "Give a path.", confirm="Save"), answer)
