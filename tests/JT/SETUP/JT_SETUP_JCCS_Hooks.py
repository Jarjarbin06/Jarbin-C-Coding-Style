import os
import stat
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import HOOK_FOREIGN, HOOK_MARKER, HOOK_OWNED, HOOK_SAME
from sources.enums import InitAction
from sources.setup.actions import Action, next_backup, target_width, write_atomic
from sources.setup.gitignore import ROOT_GITIGNORE_COMMENT, appended_text, missing_lines, root_gitignore_lines
from sources.setup.hooks import HOOK_ABSENT, hook_state, render_git_hook, shell_word
from sources.setup.wizard import match_answer
from tests.JT.helpers import suite_exit_code


def JT_git_hook_script() -> None:
    """
        The git hook starts with `#!/bin/sh` and the versioned marker, fails closed without `jccs`, checks the
        staged files with the cache directory, and changes to a quoted subdirectory first when the JCCS root is
        not the top of the work tree.

        Returns
        ----------
        None
            Nothing.
    """
    script: str = render_git_hook(None, ".JCCS/cache")
    lines: list[str] = script.splitlines()
    Assertion.eq(lines[0], "#!/bin/sh", "shebang")
    Assertion(lines[1].startswith(f"{HOOK_MARKER} 1 "), "marker and version")
    Assertion("exit 1" in script and "command -v jccs" in script, "fails closed")
    Assertion.eq(lines[-1], "exec jccs check --changed-only :staged --ci --cache .JCCS/cache", "command")
    Assertion("cd --" not in script, "no cd at the top")
    nested: str = render_git_hook("fw/it's", "my cache")
    Assertion("cd -- 'fw/it'\\''s' || exit 1" in nested, "quoted subdirectory")
    Assertion(nested.rstrip().endswith("--cache 'my cache'"), "quoted cache directory")
    Assertion.eq(shell_word(".JCCS/cache"), ".JCCS/cache", "plain word unquoted")


def JT_hook_state_table() -> None:
    """
        An existing hook is absent, identical, owned by JCCS (marker, other content) or foreign.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        hook: Path = Path(directory) / "pre-commit"
        wanted: str = render_git_hook(None, ".JCCS/cache")
        Assertion.eq(hook_state(hook, wanted), HOOK_ABSENT, "absent")
        hook.write_text(wanted, encoding="utf-8")
        Assertion.eq(hook_state(hook, wanted), HOOK_SAME, "same")
        hook.write_text(wanted.replace("1 (installed", "0 (installed"), encoding="utf-8")
        Assertion.eq(hook_state(hook, wanted), HOOK_OWNED, "owned")
        hook.write_text("#!/bin/sh\nnpx lint-staged\n", encoding="utf-8")
        Assertion.eq(hook_state(hook, wanted), HOOK_FOREIGN, "foreign")


def JT_backups_and_atomic_writes() -> None:
    """
        Backups are `.bak`, then `.bak.1`, `.bak.2` (never overwritten); atomic writes create the parents, give
        the requested mode, keep the mode of a replaced file and leave no temporary file.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        target: Path = Path(directory) / "a" / ".jccs.ini"
        write_atomic(target, "one\n", 0o755)
        Assertion.eq(target.read_text(encoding="utf-8"), "one\n", "content")
        Assertion.eq(stat.S_IMODE(target.stat().st_mode), 0o755, "mode")
        write_atomic(target, "two\n")
        Assertion.eq(stat.S_IMODE(target.stat().st_mode), 0o755, "mode kept")
        Assertion.eq(sorted(os.listdir(target.parent)), [".jccs.ini"], "no temporary file")
        Assertion.eq(next_backup(target).name, ".jccs.ini.bak", "first backup")
        next_backup(target).write_text("x", encoding="utf-8")
        Assertion.eq(next_backup(target).name, ".jccs.ini.bak.1", "second backup")
        next_backup(target).write_text("x", encoding="utf-8")
        Assertion.eq(next_backup(target).name, ".jccs.ini.bak.2", "third backup")


def JT_action_lines() -> None:
    """
        A step prints its kind (dry run) or its past form (real run), the target and the detail.

        Returns
        ----------
        None
            Nothing.
    """
    action: Action = Action(InitAction.BACKUP, ".JCCS/.jccs.ini", "-> .JCCS/.jccs.ini.bak")
    Assertion(action.line(False).startswith("backup    .JCCS/.jccs.ini "), action.line(False))
    Assertion(action.line(True).startswith("backed up .JCCS/.jccs.ini "), action.line(True))
    Assertion.eq(Action(InitAction.KEEP, "x").line(True), "kept      x", "no trailing blanks")
    long: Action = Action(InitAction.CREATE, "~/.local/share/bash-completion/completions/jccs", "jccs --completion bash")
    width: int = target_width([action, long])
    Assertion(long.line(False, width).endswith("/jccs jccs --completion bash") and action.line(False, width).index("->") == long.line(False, width).index("jccs --"), "column widened")


def JT_root_gitignore_lines() -> None:
    """
        The root `.gitignore` gets the cache, logs and status of `.JCCS`, plus a cache directory placed elsewhere;
        lines already written or already ignored by git are skipped; the JCCS comment is written once.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(root_gitignore_lines(".JCCS/cache"), [".JCCS/cache/", ".JCCS/logs/", ".JCCS/status"], "default")
    Assertion.eq(root_gitignore_lines("./build/cache/")[-1], "build/cache/", "cache elsewhere")
    Assertion.eq(len(root_gitignore_lines("/abs/cache")), 3, "absolute cache not added")
    probes: list[str] = []
    missing: list[str] = missing_lines("*.o\n.JCCS/logs/\n", root_gitignore_lines(".JCCS/cache"), lambda path: probes.append(path) or path == ".JCCS/status")
    Assertion.eq(missing, [".JCCS/cache/"], "present and ignored lines skipped")
    Assertion(".JCCS/cache/x" in probes, "directories probed with a file inside")
    text: str = appended_text("*.o", missing)
    Assertion.eq(text, f"*.o\n\n{ROOT_GITIGNORE_COMMENT}\n.JCCS/cache/\n", "appended under the comment")
    Assertion.eq(appended_text(text, [".JCCS/status"]).count(ROOT_GITIGNORE_COMMENT), 1, "comment once")
    Assertion.eq(appended_text("", [".JCCS/status"]), f"{ROOT_GITIGNORE_COMMENT}\n.JCCS/status\n", "new file")


def JT_wizard_answers() -> None:
    """
        A wizard answer is an exact answer or a unique prefix.

        Returns
        ----------
        None
            Nothing.
    """
    answers: list[str] = ["none", "git", "pre-commit"]
    Assertion.eq(match_answer("git", answers), "git", "exact")
    Assertion.eq(match_answer("p", answers), "pre-commit", "prefix")
    Assertion.eq(match_answer("x", answers), None, "no match")
    Assertion.eq(match_answer("", answers), None, "empty is not a prefix")
    Assertion.eq(match_answer("t", ["team", "tests"]), None, "ambiguous prefix")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the git hook, the backups, the action lines, the root .gitignore and the wizard of `jccs init`.
JTT_JCCS_SETUP_Hooks: JarTest = JarTest()
JTT_JCCS_SETUP_Hooks.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_SETUP_Hooks.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_SETUP_Hooks))
