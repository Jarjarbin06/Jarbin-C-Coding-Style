import dataclasses
import json
import os
import stat
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import FIX_REJECTED_CODE, JOURNAL_RETENTION, NO_NEWLINE_MARKER
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.outcome import counts_toward_failure
from sources.enums import FixApplicability, SeverityLevel
from sources.fixers.diff import file_lines, unified_diff
from sources.fixers.journal import JournalFile, create_journal, list_journals
from sources.fixers.writer import replace_file
from sources.subcommands.check.fixing import _unexplained
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import HEADER, _project
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# A file with fixable findings only (C-L3 spacing, C-G7 trailing space, C-A3 final newline).
FIXABLE_SOURCE: str = HEADER + "int main(void)\n{\n    int a = 1+2;\n\n    return a; \n}"

# The same file once fixed.
FIXED_SOURCE: str = HEADER + "int main(void)\n{\n    int a = 1 + 2;\n\n    return a;\n}\n"


def JT_fix_diff() -> None:
    """
        `--fix --diff` prints a unified diff, writes nothing, creates no journal and exits as before fixing.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": FIXABLE_SOURCE})
        code, out, err = run_main(["check", "--no-log", "--fix", "--diff"], root)
        Assertion(code == 84 and out.startswith("--- a/src/main.c\n+++ b/src/main.c\n"), "diff not printed")
        Assertion("-    int a = 1+2;\n+    int a = 1 + 2;\n" in out and NO_NEWLINE_MARKER in out, "diff content wrong")
        Assertion("1 file(s) would change" in err, "diff summary missing")
        Assertion((root / "src/main.c").read_text(encoding="utf-8") == FIXABLE_SOURCE, "--diff wrote the file")
        Assertion(not (root / ".JCCS/fix-journal").exists(), "--diff created a journal")
        code, _, _ = run_main(["check", "--no-log", "--fix", "--diff", "-o", "changes.diff", "--report", "json:report.json"], root)
        Assertion(code == 84 and (root / "changes.diff").read_text(encoding="utf-8").startswith("--- a/"), "--output ignored by --diff")
        Assertion(json.loads((root / "report.json").read_text(encoding="utf-8"))["summary"]["fixed"] == 0, "--report not written with --diff")


def JT_fix_write() -> None:
    """
        `--fix` rewrites files atomically (mode kept), saves a journal, and reports the state after fixing.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": FIXABLE_SOURCE})
        target: Path = root / "src/main.c"
        os.chmod(target, 0o640)
        code, out, _ = run_main(["check", "--no-log", "--fix"], root)
        Assertion(code == 0 and "Fixed: 3 fix(es) in 1 file(s)" in out and "Result: PASSED" in out, "fix report wrong")
        Assertion(target.read_text(encoding="utf-8") == FIXED_SOURCE, "file not fixed")
        Assertion(stat.S_IMODE(target.stat().st_mode) == 0o640, "file mode lost")
        journals: list[str] = list_journals(root / ".JCCS")
        Assertion(len(journals) == 1, "no journal")
        manifest = json.loads((root / ".JCCS/fix-journal" / journals[0] / "manifest.json").read_text(encoding="utf-8"))
        Assertion(manifest["files"][0]["path"] == "src/main.c" and len(manifest["files"][0]["rules"]) == 3, "manifest wrong")
        Assertion((root / ".JCCS/fix-journal" / journals[0] / "originals/src/main.c").read_text(encoding="utf-8") == FIXABLE_SOURCE, "original not saved")
        target.write_text(FIXABLE_SOURCE, encoding="utf-8")
        code, out, _ = run_main(["check", "--no-log", "--fix", "--no-backup", "-f", "json"], root)
        document = json.loads(out)
        Assertion(code == 0 and document["summary"]["fixed"] == 3 and len(document["fixes"]) == 3, "json fixes missing")
        Assertion({item["kind"] for item in document["fixes"]} == {"fix_spacing", "strip_trailing_whitespace", "ensure_final_newline"}, "json fix kinds wrong")
        Assertion(len(list_journals(root / ".JCCS")) == 1, "--no-backup wrote a journal")


def JT_fix_rollback() -> None:
    """
        `--rollback` restores what the fix wrote, keeps files edited since, and refuses unknown journals.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": FIXABLE_SOURCE, "src/other.c": FIXABLE_SOURCE})
        code, _, err = run_main(["check", "--no-log", "--rollback", "latest"], root)
        Assertion(code == 4 and "No fix journal" in err, "rollback without journal")
        run_main(["check", "--no-log", "--fix"], root)
        (root / "src/other.c").write_text(FIXED_SOURCE + "/* edited */\n", encoding="utf-8")
        code, out, _ = run_main(["check", "--no-log", "--rollback", "latest"], root)
        Assertion(code == 4 and "restored src/main.c" in out and "kept src/other.c (modified since the fix)" in out, "rollback report wrong")
        Assertion((root / "src/main.c").read_text(encoding="utf-8") == FIXABLE_SOURCE, "file not restored")
        Assertion((root / "src/other.c").read_text(encoding="utf-8").endswith("/* edited */\n"), "edited file overwritten")
        code, out, _ = run_main(["check", "--no-log", "--rollback", "latest"], root)
        Assertion("1 already original" in out, "second rollback not idempotent")
        code, _, err = run_main(["check", "--no-log", "--rollback", "20000101T000000Z-abcdef"], root)
        Assertion(code == 4 and "Available journals" in err, "unknown journal accepted")


def JT_fix_rollback_multi_file() -> None:
    """
        A rename of a header name across files (plan 28, V-54) is one multi-file fix: `--fix --unsafe-fixes` renames
        it in every file and the summary counts every file it changed, the journal records the files as one group
        (manifest version 2), and `--rollback` restores them all or none: one file edited since keeps the others (exit
        4).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "include/tools.h": HEADER + "#ifndef TOOLS_H_\n    #define TOOLS_H_\n\nint getValue(void);\n\n#endif /* !TOOLS_H_ */\n",
        "src/tools.c": HEADER + "#include \"../include/tools.h\"\n\nint getValue(void)\n{\n    return 1;\n}\n",
        "src/main.c": HEADER + "#include \"../include/tools.h\"\n\nint main(void)\n{\n    return getValue();\n}\n",
    }
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, files)
        code, out, _ = run_main(["check", "--no-log", "--fix", "--unsafe-fixes"], root)
        renamed: dict[str, str] = {path: (root / path).read_text(encoding="utf-8") for path in files}
        Assertion(code == 0 and renamed == {path: text.replace("getValue", "get_value") for path, text in files.items()}, f"rename not applied in every file: {out}")
        Assertion("in 3 file(s)" in out, f"files of the multi-file fix not counted: {out}")
        journal: str = list_journals(root / ".JCCS")[-1]
        manifest = json.loads((root / ".JCCS/fix-journal" / journal / "manifest.json").read_text(encoding="utf-8"))
        Assertion.eq((manifest["schema_version"], manifest["groups"]), (2, [sorted(files)]), "manifest groups")
        (root / "src/main.c").write_text(renamed["src/main.c"] + "/* edited */\n", encoding="utf-8")
        code, out, _ = run_main(["check", "--no-log", "--rollback", "latest"], root)
        Assertion(code == 4 and "kept src/main.c (modified since the fix)" in out and "kept src/tools.c (kept with src/main.c, edited by the same fix)" in out, f"group not kept: {out}")
        Assertion((root / "include/tools.h").read_text(encoding="utf-8") == renamed["include/tools.h"], "header restored without the edited file")
        (root / "src/main.c").write_text(renamed["src/main.c"], encoding="utf-8")
        code, out, _ = run_main(["check", "--no-log", "--rollback", "latest"], root)
        Assertion(code == 0 and "3 restored" in out, f"group not restored: {out}")
        Assertion({path: (root / path).read_text(encoding="utf-8") for path in files} == files, "original contents not back")


def JT_fix_usage() -> None:
    """
        Flag combinations refused with exit 2 (K7 and the fixing flags).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": FIXABLE_SOURCE})
        for argv in (
            ["check", "--diff"],
            ["check", "--no-backup"],
            ["check", "--unsafe-fixes"],
            ["check", "--fix", "--diff", "-f", "json"],
            ["check", "--fix", "--diff", "--no-backup"],
            ["check", "--fix", "--rollback", "latest"],
        ):
            Assertion.eq(run_main(["--no-color", *argv, "--no-log"], root)[0], 2, f"{argv} accepted")
        Assertion((root / "src/main.c").read_text(encoding="utf-8") == FIXABLE_SOURCE, "a refused run wrote the file")


def JT_fix_unexplained_rejections() -> None:
    """
        Plan 37 HARDEN-04: a finding left after `--fix` that claims a fix of an applied level, with no rejected fix to
        explain it, gets a `jccs/fix-rejected` item saying no edit could be proved (kilo.c:297, C-L4 `closing`); a
        finding of a level not applied, of a file not written, out of reach (`--changed-lines`) or already explained
        gets none. HARDEN-05: `jccs/fix-rejected` items are hidden by the default `--min-severity`, so the
        `Findings:` line of a `--fix` run is the one of a plain check of the result.

        Returns
        ----------
        None
            Nothing.
    """
    def finding(line: int, fix: FixApplicability) -> Diagnostic:
        return Diagnostic("jccs:epitech/x/y", "closing", "C-L4", SeverityLevel.MINOR, "m", Location("a.c", line, 1), fix=fix)
    explained: Diagnostic = finding(4, FixApplicability.SAFE)
    outcome = SimpleNamespace(
        result=SimpleNamespace(diagnostics=(finding(1, FixApplicability.SAFE), finding(2, FixApplicability.UNSAFE), finding(3, FixApplicability.SAFE), explained,
                                            dataclasses.replace(finding(5, FixApplicability.SAFE), location=Location("b.c", 5, 1)))),
        files=(SimpleNamespace(rejected=(SimpleNamespace(fix=SimpleNamespace(diagnostic=explained)),)),),
    )
    found = _unexplained(outcome, {"b.c"}, frozenset({FixApplicability.SAFE}), lambda item: item.location.line != 3)
    Assertion.eq([(item.location.line, item.message) for item in found], [(1, "fix for C-L4:closing not applied: no safe edit could be proved here")], "unexplained findings")
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"src/main.c": FIXABLE_SOURCE})
        _, fixed_out, _ = run_main(["check", "--no-color", "--no-log", "--no-history", "--fix"], root)
        _, plain, _ = run_main(["check", "--no-color", "--no-log", "--no-history"], root)
        totals = [[line for line in out.splitlines() if line.startswith("Files analysed")] for out in (fixed_out, plain)]
        Assertion("jccs/fix-rejected" not in fixed_out and totals[0] == totals[1], f"counts after --fix: {totals}")


def JT_fix_building_blocks() -> None:
    """
        Diff format (lines split at ends of line only, not at form feeds), concurrent-modification guard, journal retention, fix-rejected never counted.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(unified_diff("a.c", b"x\n", b"x\n"), "", "diff of equal contents")
    Assertion(unified_diff("a.c", b"x", b"x\n").endswith("-x\n" + NO_NEWLINE_MARKER + "+x\n"), "missing final newline not marked")
    feed: str = unified_diff("a.c", b"/* a */\n\f int x;\nint y;\n", b"/* a */\n\f\nint x;\nint y;\n")
    Assertion(NO_NEWLINE_MARKER not in feed and "-\f int x;\n" in feed and "+\f\n" in feed, f"form feed split a diff line: {feed!r}")
    Assertion.eq(file_lines("a\fb\r\nc\rd\ne"), ["a\fb\r\n", "c\r", "d\n", "e"], "lines split only at ends of line")
    with tempfile.TemporaryDirectory() as directory:
        path: Path = Path(directory) / "a.c"
        path.write_bytes(b"new on disk\n")
        Assertion.eq(replace_file(path, b"fixed\n", expected=b"read before\n"), "modified since it was read", "concurrent change overwritten")
        link: Path = Path(directory) / "link.c"
        link.symlink_to(path)
        Assertion.eq(replace_file(link, b"fixed\n"), "is a symbolic link", "wrote through a symbolic link")
        Assertion(path.read_bytes() == b"new on disk\n", "file changed")
        start: datetime = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for index in range(JOURNAL_RETENTION + 2):
            create_journal(Path(directory), [JournalFile("a.c", b"a", b"b", ("x/y",))], now=start + timedelta(seconds=index))
        journals: list[str] = list_journals(Path(directory))
        Assertion(len(journals) == JOURNAL_RETENTION and journals[0].startswith("20260101T000002Z"), "retention not applied")
    rejected: Diagnostic = Diagnostic(FIX_REJECTED_CODE, None, FIX_REJECTED_CODE, SeverityLevel.INFO, "m", Location("a.c", 1, 1))
    Assertion(not counts_toward_failure(rejected, SeverityLevel.INFO, True), "fix-rejected counted")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `check --fix`, `--diff`, `--no-backup` and `--rollback`.
JTT_JCCS_APPLICATION_Fix: JarTest = JarTest()
JTT_JCCS_APPLICATION_Fix.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Fix.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Fix))
