from sources.constants import CONSOLE_ONLY
from sources.ui.controls import Control


# Commands and flags reached from the fixes tab (rows of ui/00 section 4, ui/04 section 11).
CONTROLS: tuple[Control, ...] = (
    Control("check", "fix", "fixes.session.apply", "Fixes > Session: Apply; Overview f (Fix all safe); File f"),
    Control("check", "diff", "fixes.session.diff_all", "Fixes > Session: D, the diff of jccs check --fix --diff"),
    Control("check", "no_backup", "fixes.session.journal", "Fixes > Session: Keep a journal check box (off: --no-backup)"),
    Control("check", "interactive", "fixes.session", "Fixes > Session: accept or skip each fix (y n a A), Ctrl+S applies"),
    Control("check", "unsafe_fixes", CONSOLE_ONLY, "Unsafe fixes change tokens: the UI applies safe fixes only"),
    Control("check", "rollback", "fixes.journals.rollback", "Fixes > Journals: Roll back (u)"),
)
