from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sources.engine.api import CheckReport, check_project
from sources.fixers import engine, interactive
from sources.fixers.engine import FixOptions, RejectedFix
from sources.fixers.model import Fix
from tests.JT.UI.helpers import HEADER


# A file with three safe fixes: C-L3 (comma), C-L3 (operator) and C-G7 (trailing space).
FIX_SOURCE: str = HEADER + "int add(int a , int b)\n{\n    return a+b; \n}\n"

# The same file with every fix applied (`jccs check --fix`).
FIXED_SOURCE: str = HEADER + "int add(int a, int b)\n{\n    return a + b;\n}\n"

# A second file with one safe fix (C-G7).
OTHER_SOURCE: str = HEADER + "int sub(int a, int b)\n{\n    return a - b; \n}\n"

# A file with one safe fix (C-G7) and unsafe fixes (C-A4 static, C-A1 const), for "Include unsafe fixes" (plan 31).
UNSAFE_SOURCE: str = HEADER + "int sum(int *data)\n{\n    return data[0]; \n}\n"

# Reason given by the fake verification.
FAKE_REASON: str = "verification: function count changed"


def report_of(root: Path) -> CheckReport:
    """
        Analysed report of a project, as the UI keeps it.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        CheckReport
            The report.
    """
    return check_project(root)


def notice_texts(app: Any) -> list[str]:
    """
        Texts of the toasts of the session.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        list[str]
            The texts, oldest first.
    """
    return [notice.text for notice in app.notifications.notices]


@contextmanager
def refusing(predicate: Callable[[Fix], bool], *, conflict: bool = False) -> Iterator[None]:
    """
        Make the verification of `check --fix` and `check -i` refuse some fixes (or leave them out as a conflict), to test the
        rejected and conflicting items (ui/10 E57, E59).

        Parameters
        ----------
        predicate : Callable[[Fix], bool]
            Fixes to refuse.
        conflict : bool
            Leave them out silently (a conflict) instead of rejecting them, when applied with other fixes.

        Returns
        ----------
        Iterator[None]
            Nothing; the patch is undone on exit.
    """
    original: Callable[..., Any] = interactive.fix_file

    def fake(plan: Any, project: Any, path: str, fixes: list[Fix], options: FixOptions = FixOptions()) -> tuple[bytes, tuple[Fix, ...], tuple[RejectedFix, ...]]:
        """
            `fix_file` that refuses the fixes of the predicate.

            Parameters
            ----------
            plan : Any
                The plan.
            project : Any
                The project.
            path : str
                The file.
            fixes : list[Fix]
                Fixes of the file.
            options : FixOptions
                Applicability levels of the run, passed on to the real `fix_file`.

            Returns
            ----------
            tuple[bytes, tuple[Fix, ...], tuple[RejectedFix, ...]]
                New content, applied fixes, rejected fixes.
        """
        if conflict:
            if len(fixes) > 1:
                kept: list[Fix] = [fix for fix in fixes if not predicate(fix)]
                content, applied, rejected = original(plan, project, path, kept, options)
                return content, applied, rejected
            return original(plan, project, path, fixes, options)
        refused: list[Fix] = [fix for fix in fixes if predicate(fix)]
        content, applied, rejected = original(plan, project, path, [fix for fix in fixes if not predicate(fix)], options) if len(refused) < len(fixes) else (project.files[path].raw, (), ())
        return content, applied, rejected + tuple(RejectedFix(fix, FAKE_REASON) for fix in refused)
    interactive.fix_file = fake  # type: ignore[assignment]
    engine.fix_file = fake  # type: ignore[assignment]
    try:
        yield
    finally:
        interactive.fix_file = original  # type: ignore[assignment]
        engine.fix_file = original  # type: ignore[assignment]
