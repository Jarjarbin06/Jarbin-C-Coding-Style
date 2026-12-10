from pathlib import Path
from typing import TYPE_CHECKING, Any

from sources.ui.backend.project import OPEN_ERROR, OPEN_NESTED, OPEN_NOT_SET_UP, RECENT_KEY, RECENT_LIMIT, OpenDecision
from sources.ui.modals.dialogs import ChoiceModal
from sources.ui.session import EVENT_CONFIG
from sources.ui.text import home_relative

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# Key of `ProjectSession.extra` set while the open project has no `.JCCS/` (ui/08 section 2.5, UIP-02): Overview
# shows the `Not set up` banner and no check runs until asked.
NOT_SET_UP_KEY: str = "not_set_up"

# Key of `ProjectSession.extra` with the root the Init wizard opens on (set by Projects `n` and `i`).
INIT_ROOT_KEY: str = "init_root"


def push_recent(app: "JccsApp", root: Path) -> None:
    """
        Put a root at the top of the recent list of `state.json` (ui/08 UIP-01), at most RECENT_LIMIT entries.

        Parameters
        ----------
        app : JccsApp
            The app.
        root : Path
            Project root.

        Returns
        ----------
        None
            Nothing.
    """
    current: Any = app.state.data.get(RECENT_KEY)
    entries: list[dict[str, Any]] = [entry for entry in current if isinstance(entry, dict) and entry.get("root") != str(root)] if isinstance(current, list) else []
    entries.insert(0, {"root": str(root), "opened": app.wall_clock()})
    app.state.data[RECENT_KEY] = entries[:RECENT_LIMIT]
    app.state.save()


def remove_recent(app: "JccsApp", root: Path) -> dict[str, Any] | None:
    """
        Remove a root from the recent list.

        Parameters
        ----------
        app : JccsApp
            The app.
        root : Path
            Project root.

        Returns
        ----------
        dict[str, Any] | None
            The removed entry (for Undo), None when absent.
    """
    current: Any = app.state.data.get(RECENT_KEY)
    if not isinstance(current, list):
        return None
    removed: dict[str, Any] | None = next((entry for entry in current if isinstance(entry, dict) and entry.get("root") == str(root)), None)
    app.state.data[RECENT_KEY] = [entry for entry in current if entry is not removed]
    app.state.save()
    return removed


def recent_entries(app: "JccsApp") -> list[tuple[str, float]]:
    """
        (root, opening time) of the recent list, newest first.

        Parameters
        ----------
        app : JccsApp
            The app.

        Returns
        ----------
        list[tuple[str, float]]
            The entries.
    """
    current: Any = app.state.data.get(RECENT_KEY)
    if not isinstance(current, list):
        return []
    result: list[tuple[str, float]] = []
    for entry in current:
        if isinstance(entry, dict) and isinstance(entry.get("root"), str):
            opened: Any = entry.get("opened")
            result.append((entry["root"], float(opened) if isinstance(opened, (int, float)) else 0.0))
    return result


def open_not_set_up(app: "JccsApp", root: Path) -> None:
    """
        Open a directory without `.JCCS/` (UIP-02): no check runs, Overview shows the `Not set up` banner.

        Parameters
        ----------
        app : JccsApp
            The app.
        root : Path
            Directory.

        Returns
        ----------
        None
            Nothing.
    """
    app.open_project(root, None, tab="overview", check=False)
    app.session.extra[NOT_SET_UP_KEY] = True
    app.broadcast(EVENT_CONFIG)


def open_init(app: "JccsApp", root: Path | None) -> None:
    """
        Show the Init wizard on a directory (Projects `n` and `i`, ui/08 section 2.6).

        Parameters
        ----------
        app : JccsApp
            The app.
        root : Path | None
            Directory, None to ask in step 1.

        Returns
        ----------
        None
            Nothing.
    """
    pane: Any = app.pane("project")
    if root is not None and hasattr(pane, "start_init"):
        pane.start_init(root)
    app.show_tab("project", "init")


def open_directory(app: "JccsApp", directory: Path) -> None:
    """
        Open a directory with the decision table of ui/08 section 2.5 (UIP-02).

        Parameters
        ----------
        app : JccsApp
            The app.
        directory : Path
            The directory.

        Returns
        ----------
        None
            Nothing.
    """
    decision: OpenDecision = app.backend.project.decide_open(directory)
    if decision.kind == OPEN_ERROR:
        app.show_error("Cannot open the directory", decision.message, "Choose an existing directory you can read.")
        return
    if decision.kind == OPEN_NOT_SET_UP:
        open_not_set_up(app, decision.root)
        return
    if decision.kind == OPEN_NESTED:
        parent: Path = decision.parent or decision.root
        shown: str = home_relative(parent, app.services.env)

        def answer(choice: str | None) -> None:
            if choice == "parent":
                open_directory(app, parent)
            elif choice == "nested":
                open_init(app, decision.root)
        app.push_screen(ChoiceModal(f"{home_relative(decision.root, app.services.env)} is inside a project",
                                    [("parent", f"Open the project at {shown}"), ("nested", "Set up a nested project here")], "parent"), answer)
        return
    app.open_project(decision.root, None)
    parent_project: Path = app.backend.core.discover(decision.root.parent)[0] if decision.root.parent != decision.root else decision.root
    if (parent_project / ".JCCS").is_dir() and parent_project != decision.root:
        app.toast(f"Opened {home_relative(decision.root, app.services.env)}, which is inside another jccs project ({home_relative(parent_project, app.services.env)}). Switch with 0.")

