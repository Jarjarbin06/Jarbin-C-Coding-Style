import errno
import io
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.source import build_source_file
from sources.analysis.unit import build_unit
from sources.application import main
from sources.diagnostics.fingerprint import assign_fingerprints
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.pool import _check_batch
from sources.enums import CodeContext, ExitCode, ReportFormat, SeverityLevel
from sources.outputs.registry import ReportTarget, parse_report_target
from sources.services import Services
import sources.insights.baseline as baseline_module
import sources.subcommands.check.handler as handler_module
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import HEADER, _project
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# Flags of a quiet check run that records no history.
QUIET: tuple[str, ...] = ("check", "--no-color", "--no-log", "--no-history")


def _run(argv: list[str], cwd: Path, stdin: Any = "", env: dict[str, str] | None = None, stdout: Any = None, stderr: Any = None) -> tuple[int, str, str]:
    """
        Run the entry point with chosen streams (text for stdin, or a stream object; None for an in-memory one).

        Parameters
        ----------
        argv : list[str]
            Command-line arguments.
        cwd : Path
            Working directory.
        stdin : Any
            Text read on stdin, or a stream (None for a closed stdin).
        env : dict[str, str] | None
            Environment.
        stdout : Any
            Stream of stdout (None: in memory).
        stderr : Any
            Stream of stderr (None: in memory).

        Returns
        ----------
        tuple[int, str, str]
            Exit code, and what the in-memory stdout and stderr received ("" for the others).
    """
    out: Any = io.StringIO() if stdout is None else stdout
    err: Any = io.StringIO() if stderr is None else stderr
    source: Any = io.StringIO(stdin) if isinstance(stdin, str) else stdin
    code: int = main(argv, Services(source, out, err, env or {}, cwd, addon_candidates=()))
    return code, out.getvalue() if isinstance(out, io.StringIO) else "", err.getvalue() if isinstance(err, io.StringIO) else ""


def JT_hardening_include_without_facts() -> None:
    """
        Plan 37 HARDEN-06: a C file that includes a file no language checks (`commands.def` of redis) is checked with
        the result cache on, twice (cold, then warm), without `KeyError`; a change of the included file invalidates
        the file that includes it.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": HEADER + "#include \"x.def\"\n\nint a;\n", "x.def": "X(1)\n"})
        results = [run_main([*QUIET, "-s"], root) for _ in range(2)]
        Assertion(all(code == int(ExitCode.FINDINGS) and "internal error" not in err for code, _, err in results), f"runs: {results}")
        (root / "x.def").write_text("X(1)\nY(2)\n", encoding="utf-8")
        code, _, err = run_main([*QUIET, "-s"], root)
        Assertion(code == int(ExitCode.FINDINGS) and "internal error" not in err, f"after an include change: {err}")


def JT_hardening_deep_nesting() -> None:
    """
        Plan 37 HARDEN-07: 200 nested parentheses or 500 nested braces become one `jccs/syntax-error` region of their
        file (`PARSE_DEPTH_LIMIT`), the other files are checked and the reports written; `--stdin` too.

        Returns
        ----------
        None
            Nothing.
    """
    parentheses: str = "int x = " + "(" * 200 + "1" + ")" * 200 + ";\n"
    braces: str = "void f(void)\n" + "{" * 500 + "}" * 500 + "\n"
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": parentheses, "b.c": braces, "c.c": "int y;\n"})
        code, out, err = run_main([*QUIET, "--min-severity", "info", "--report", f"json:{root / 'r.json'}"], root)
        Assertion(code == int(ExitCode.FINDINGS) and "internal error" not in err, f"run: {code} {err}")
        Assertion("a.c:1:1: info [jccs/syntax-error]" in out and "b.c:" in out and "c.c:1:1:" in out, f"findings: {out[:400]}")
        Assertion((root / "r.json").is_file(), "report not written")
        code, out, err = _run([*QUIET, "--stdin", "--stdin-filename", "d.c", "--min-severity", "info"], root, stdin=parentheses)
        Assertion("internal error" not in err and "jccs/syntax-error" in out, f"stdin: {code} {err}")


class FullStream(io.StringIO):
    """
        Text stream whose writes fail like a full device (`/dev/full`).
    """

    def write(self, text: str) -> int:
        """
            Fail.

            Parameters
            ----------
            text : str
                Ignored.

            Returns
            ----------
            int
                Never returns.
        """
        raise OSError(errno.ENOSPC, "No space left on device")


def JT_hardening_configuration_files() -> None:
    """
        Plan 37 HARDEN-08 and HARDEN-12: a `jccs.ini` that is not UTF-8, cannot be read, or is a directory is a
        configuration error (exit 3) with the path, never `internal error` nor the defaults.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": "int x;\n"})
        config: Path = root / ".JCCS" / "jccs.ini"
        config.parent.mkdir()
        config.write_bytes(b"\xff\xfe\x00garbage")
        code, _, err = run_main([*QUIET, "-s"], root)
        Assertion(code == int(ExitCode.CONFIG) and "is not UTF-8 text (byte 0xff at offset 0)" in err, f"binary: {code} {err}")
        config.unlink()
        config.mkdir()
        code, _, err = run_main([*QUIET, "-s"], root)
        Assertion(code == int(ExitCode.CONFIG) and "not a regular file" in err, f"directory: {code} {err}")
        config.rmdir()
        config.write_text("[jccs]\nmax_errors = 99\n", encoding="utf-8")
        config.chmod(0)
        try:
            if not os.access(config, os.R_OK):
                code, _, err = run_main([*QUIET, "-s"], root)
                Assertion(code == int(ExitCode.CONFIG) and "Cannot read the file" in err, f"unreadable: {code} {err}")
        finally:
            config.chmod(0o644)


def JT_hardening_standard_input() -> None:
    """
        Plan 37 HARDEN-09 and HARDEN-47: `--stdin-filelist` input with NUL bytes needs `--null` (exit 2); with it,
        undecodable paths are missing files (exit 4); a closed standard input is a usage error; inputs larger than
        their limit (`--stdin`, a baseline file) are refused without reading further.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": "int x;\n"})
        code, _, err = _run([*QUIET, "--stdin-filelist"], root, stdin="a.c\0b.c\0")
        Assertion(code == int(ExitCode.USAGE) and "Add --null" in err, f"NUL without --null: {code} {err}")
        code, _, err = _run([*QUIET, "--stdin-filelist", "--null"], root, stdin="\udcff\udcfe.c\0")
        Assertion(code == int(ExitCode.ENVIRONMENT) and "does not exist" in err and "internal error" not in err, f"undecodable: {code} {err}")
        code, _, err = _run([*QUIET, "--stdin", "--stdin-filename", "a.c"], root, stdin=None)
        Assertion(code == int(ExitCode.USAGE) and "which is closed" in err, f"closed stdin: {code} {err}")
        (root / "big.json").write_text("x" * 64, encoding="utf-8")
        saved_baseline: int = baseline_module.BASELINE_MAX_BYTES
        try:
            baseline_module.BASELINE_MAX_BYTES = 16
            code, _, err = run_main([*QUIET, "--baseline", "big.json"], root)
            Assertion(code == int(ExitCode.CONFIG) and "larger than 16 bytes" in err, f"large baseline: {code} {err}")
        finally:
            baseline_module.BASELINE_MAX_BYTES = saved_baseline
        saved: int = handler_module.STDIN_MAX_BYTES
        try:
            handler_module.STDIN_MAX_BYTES = 16
            code, _, err = _run([*QUIET, "--stdin", "--stdin-filename", "a.c"], root, stdin="x" * 100)
            Assertion(code == int(ExitCode.USAGE) and "more than 16 bytes" in err, f"large stdin: {code} {err}")
        finally:
            handler_module.STDIN_MAX_BYTES = saved


def JT_hardening_output_streams() -> None:
    """
        Plan 37 HARDEN-10: a closed standard output or a full output device ends with a clean `jccs: error:` (exit 4);
        a closed standard error does not change the exit code.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": "int x;\n"})
        err: io.StringIO = io.StringIO()
        code: int = main([*QUIET, "-s"], Services(io.StringIO(), None, err, {}, root, addon_candidates=()))
        Assertion(code == int(ExitCode.ENVIRONMENT) and "standard output is closed" in err.getvalue(), f"closed stdout: {code}")
        for argv in ([*QUIET, "-f", "json"], [*QUIET]):
            code, _, message = _run(argv, root, stdout=FullStream())
            Assertion(code == int(ExitCode.ENVIRONMENT) and "cannot write the output: No space left on device" in message, f"{argv}: {code} {message}")
        code = main([*QUIET, "--super-silent"], Services(io.StringIO(), io.StringIO(), None, {}, root, addon_candidates=()))
        Assertion.eq(code, int(ExitCode.FINDINGS), "closed stderr")


def JT_hardening_unreadable_sources() -> None:
    """
        Plan 37 HARDEN-12: a source file with NUL bytes gets a minor `jccs/file-skipped`, a UTF-16 one a
        `jccs/encoding`, both shown by default; a binary file of no language gets nothing; a file named on the command
        line that cannot be read, or that is a pipe, is exit 4.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {})
        (root / "nul.c").write_bytes(b"int a;\0\n")
        (root / "wide.c").write_bytes("int b;\n".encode("utf-16"))
        (root / "image.png").write_bytes(b"\x89PNG\0\0")
        _, out, _ = run_main([*QUIET], root)
        Assertion("nul.c:1:1: minor [jccs/file-skipped] file not analysed: binary content (NUL bytes) in a source file" in out, f"binary source: {out}")
        Assertion("wide.c:1:1: minor [jccs/encoding] file is UTF-16 text, not UTF-8; it is not checked" in out, f"UTF-16 source: {out}")
        Assertion("image.png" not in out, "binary file of no language reported")
        (root / "locked.c").write_text("int x;\n", encoding="utf-8")
        (root / "locked.c").chmod(0)
        try:
            if not os.access(root / "locked.c", os.R_OK):
                code, _, err = run_main([*QUIET, "locked.c"], root)
                Assertion(code == int(ExitCode.ENVIRONMENT) and "cannot be read" in err, f"unreadable target: {code} {err}")
        finally:
            (root / "locked.c").chmod(0o644)
        os.mkfifo(root / "pipe.c")
        code, _, err = run_main([*QUIET, "pipe.c"], root)
        Assertion(code == int(ExitCode.ENVIRONMENT) and "is not a regular file" in err, f"pipe target: {code} {err}")


def JT_hardening_report_prefix() -> None:
    """
        Plan 37 HARDEN-13: a `--report` prefix that looks like a format but names none is a usage error (exit 2) that
        writes nothing; `./<prefix>:<path>` is still a path.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": "int x;\n"})
        code, _, err = run_main([*QUIET, "--report", "bogus:out.txt"], root)
        Assertion(code == int(ExitCode.USAGE) and "Unknown report format 'bogus'" in err and "give its format first: --report <format>:bogus:out.txt" in err and not (root / "bogus:out.txt").exists(), f"unknown prefix: {code} {err}")
        Assertion.eq(parse_report_target("./bogus:out.txt"), ReportTarget(ReportFormat.TEXT, "./bogus:out.txt"), "explicit path")
        run_main([*QUIET, "--report", "text:bogus:out.txt"], root)
        Assertion((root / "bogus:out.txt").is_file(), "the format first does not write a file with a colon")


def JT_hardening_disabled_addon_languages() -> None:
    """
        Plan 37 HARDEN-15: with `--no-addons`, the language of an official addon the project enables is a skipped
        language: `run.languages.skipped` names it, the text report prints `Not checked:` and the warning counts its
        files.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {".JCCS/jccs.ini": "[addons]\nenable = typescript\n", "a.ts": "export const a = 1;\n", "b.c": "int x;\n"})
        _, out, err = run_main([*QUIET, "--no-addons"], root)
        Assertion("Not checked: typescript (addons are disabled: --no-addons)" in out, f"text: {out}")
        Assertion("typescript files are not checked (1 file)" in err, f"warning: {err}")
        _, out, _ = run_main([*QUIET, "--no-addons", "-f", "json"], root)
        Assertion.eq(json.loads(out)["run"]["languages"]["skipped"], ["typescript"], "JSON")


def JT_hardening_directive_comments() -> None:
    """
        Plan 37 HARDEN-16: a JCCS directive inside a function is no comment for C-F8 (Epitech), the Linux comment
        rules, nor the GNU sentence and character rules; a plain comment there still is.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "int main(void)\n{\n    int x=1; /* jccs: ignore[C-L3] -- legacy spacing */\n\n    return x;\n}\n"
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": HEADER + body})
        _, out, _ = run_main([*QUIET, "--min-severity", "info"], root)
        Assertion("C-F8" not in out and "C-L3" not in out, f"directive reported: {out}")
        (root / "a.c").write_text(HEADER + body.replace("jccs: ignore[C-L3] -- legacy spacing", "legacy spacing"), encoding="utf-8")
        _, out, _ = run_main([*QUIET], root)
        Assertion("C-F8" in out, f"plain comment not reported: {out}")
        for ruleset in ("linux", "gnu"):
            (root / "a.c").write_text(body, encoding="utf-8")
            _, out, _ = run_main([*QUIET, "--ruleset", f"c={ruleset}", "--min-severity", "info", "-f", "json"], root)
            lines = sorted({item["line"] for item in json.loads(out)["diagnostics"] if "comment" in item["rule"] or "character_set" in item["rule"]})
            Assertion(3 not in lines, f"{ruleset}: directive line reported by a comment rule: {lines}")


def JT_hardening_file_level_fingerprints() -> None:
    """
        Plan 37 HARDEN-19: a file-level diagnostic (1:1, no span) keeps its fingerprint when line 1 changes, so a
        baseline still knows it after a comment is added at the top; a finding on line 1 with a span still depends on
        the text of its line.

        Returns
        ----------
        None
            Nothing.
    """
    def fingerprint(item: Diagnostic, first_line: str) -> str:
        return assign_fingerprints([item], lambda path, number: first_line)[0].fingerprint
    whole: Diagnostic = Diagnostic("jccs:epitech/files_organization/file_coherence", None, "C-O3", SeverityLevel.MINOR, "m", Location("a.c", 1, 1))
    spanned: Diagnostic = Diagnostic("jccs:epitech/global_scope/trailing_spaces", None, "C-G7", SeverityLevel.MINOR, "m", Location("a.c", 1, 1, 1, 4))
    Assertion.eq(fingerprint(whole, "int a;"), fingerprint(whole, "/* added */"), "file-level fingerprint")
    Assertion(fingerprint(spanned, "int a;") != fingerprint(spanned, "/* added */"), "spanned finding ignores its line")
    with tempfile.TemporaryDirectory() as directory:
        source: str = "".join(f"int f{index}(void)\n{{\n    return {index};\n}}\n\n" for index in range(7))
        root: Path = _project(directory, {"a.c": source})
        run_main([*QUIET, "--baseline-write", "base.json"], root)
        (root / "a.c").write_text("int added(void);\n\n" + source, encoding="utf-8")
        _, out, _ = run_main([*QUIET, "--baseline", "base.json", "-f", "json"], root)
        Assertion.eq([item["code"] for item in json.loads(out)["diagnostics"] if item["line"] == 1 and item["column"] == 1 and item["end_line"] is None], [],
                     "file-level findings new after a line added at the top")


def JT_hardening_other_file_language() -> None:
    """
        Plan 37 HARDEN-20: a diagnostic on a file that no checked language claims (`notes.md`, the `.ts` file of a
        disabled addon) has an empty `language`, never `c`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {".JCCS/jccs.ini": "[addons]\nenable = typescript\n", "a.ts": "export const a = 1;\n", "b.c": "int x;\n", "notes.md": "x\n"})
        _, out, _ = run_main([*QUIET, "--no-addons", "--min-severity", "info", "-f", "json"], root)
        Assertion.eq(sorted({(item["path"], item["language"]) for item in json.loads(out)["diagnostics"]}), [("a.ts", ""), ("b.c", "c"), ("notes.md", "")], "languages")


def JT_hardening_timeout_bounds_workers() -> None:
    """
        Plan 37 HARDEN-42: a worker batch stops at the deadline of `--timeout` and returns the files it left
        (`BatchResult.left`), and a run cut by the budget skips the checks that span the file set.

        Returns
        ----------
        None
            Nothing.
    """
    loop = SimpleNamespace(deadline=0.0, project=SimpleNamespace(files={}), file_diagnostics=False, directives=False)
    result = _check_batch(loop, ("a.c", "b.c"), {})
    Assertion.eq((result.left, result.files), (("a.c", "b.c"), ()), "batch past its deadline")
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {f"f{index}.c": "int x;\n" for index in range(6)})
        code, out, _ = run_main([*QUIET, "--timeout", "0.000001", "-p", "2", "--no-cache"], root)
        Assertion(code == int(ExitCode.TIMEOUT) and "time budget" in out, f"timeout run: {code} {out[-300:]}")


def JT_hardening_context_lookup() -> None:
    """
        Plan 37 HARDEN-46: the contexts of an offset come from merged, sorted spans (O(log n)) and give the same
        answers as the linear walk over nested and overlapping spans, error regions included.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "int g = 1;\nint f(int a)\n{\n    for (int i = 0; i < a; i++) {\n        if (a > (i + 1)) {\n            a--;\n        }\n    }\n    return a;\n}\n@@ bad @@\n"
    unit = build_unit(build_source_file("a.c", source.encode("utf-8")))
    linear = {
        CodeContext.FUNCTION_BODY: unit._body_spans, CodeContext.CONTROL_HEADER: unit._control_spans,
        CodeContext.FOR_HEADER: unit._for_spans, CodeContext.CONDITION: unit._condition_spans,
    }
    for offset in range(len(source)):
        contexts = unit.offset_contexts(offset)
        for context, spans in linear.items():
            Assertion.eq(context in contexts, any(start <= offset < end for start, end in spans), f"{context} at {offset}")
        Assertion.eq(unit.in_error(offset), any(error.contains_offset(offset) for error in unit.errors), f"error at {offset}")


def JT_hardening_override_errors() -> None:
    """
        Plan 37 HARDEN-27: a bad `-S` value is a usage error (exit 2) that names `--override`, never the config file.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": HEADER + "int x;\n"})
        code, _, err = _run([*QUIET, "-S", "C-F4", "max_lines", "abc"], root)
        Assertion(code == int(ExitCode.USAGE) and "'max_lines'" in err and "in --override" in err and "jccs.ini" not in err, f"bad value: {code} {err}")
        code, _, err = _run([*QUIET, "-S", "C-F4", "nope", "3"], root)
        Assertion(code == int(ExitCode.USAGE) and "Unknown argument 'nope'" in err and "Arguments of this rule: max_lines." in err, f"bad argument: {code} {err}")


def JT_hardening_limits_ruleset() -> None:
    """
        Plan 37 HARDEN-28: `[limits]` judge only the rulesets of the config file; under another `--ruleset` they are
        ignored with one warning, and the exit code no longer depends on them.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": HEADER + "int x;\n", ".JCCS/jccs.ini": "[limits]\nname = Epitech TA\nmajor = 0\nminor = 3\n"})
        _, out, err = _run([*QUIET], root)
        Assertion("Limits (Epitech TA)" in out and "ignored" not in err, f"limits of the config: {out} {err}")
        _, out, err = _run([*QUIET, "--ruleset", "c=gnu"], root)
        Assertion("Limits (" not in out and "Epitech TA limits" not in out, f"limits under c=gnu: {out}")
        Assertion.eq(err.count("[limits] (Epitech TA) ignored: they were written for c=epitech"), 1, f"one warning: {err}")
        _, out, err = _run([*QUIET, "--ruleset", "c=epitech"], root)
        Assertion("Limits (Epitech TA)" in out and "ignored" not in err, f"same ruleset: {out} {err}")


def JT_hardening_written_files() -> None:
    """
        Plan 37 HARDEN-29, 30, 33 and 34: `-j` writes a `.jsonl` log; `-o` writes a normal file (`0666 & ~umask`) and
        keeps the mode of a file it replaces; a full device reports its own cause; a log that cannot be created
        suggests `--no-log`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": HEADER + "int x;\n"})
        run_main(["check", "--no-history", "-j", "-s"], root)
        Assertion.eq([path.suffix for path in (root / ".JCCS/logs").iterdir()], [".jsonl"], "JSON log name")
        mask: int = os.umask(0o022)
        try:
            run_main([*QUIET, "-s", "-o", "r.json"], root)
            Assertion.eq((root / "r.json").stat().st_mode & 0o777, 0o644, "mode of a new report")
            os.chmod(root / "r.json", 0o600)
            run_main([*QUIET, "-s", "-o", "r.json"], root)
            Assertion.eq((root / "r.json").stat().st_mode & 0o777, 0o600, "mode of a replaced report")
        finally:
            os.umask(mask)
        if Path("/dev/full").exists():
            code, _, err = _run([*QUIET, "-s", "-o", "/dev/full"], root)
            Assertion(code == int(ExitCode.ENVIRONMENT) and "Cannot write '/dev/full': No space left on device." in err, f"full device: {code} {err}")
        for item in (root / ".JCCS/logs").iterdir():
            item.unlink()
        (root / ".JCCS/logs").rmdir()
        (root / ".JCCS/logs").write_text("", encoding="utf-8")
        code, _, err = _run(["check", "--no-color", "--no-history", "-s"], root)
        Assertion(code == int(ExitCode.ENVIRONMENT) and "Cannot create the log in" in err and "Use --no-log, or make" in err, f"log: {code} {err}")


def JT_hardening_summary_and_root() -> None:
    """
        Plan 37 HARDEN-31 and 32: `Files analysed` counts the files a language checks, the others apart; `-r` given a
        file is a usage error that says what to do.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": HEADER + "int x;\n", "b.c": HEADER + "int y;\n", "notes.txt": "notes\n"})
        _, out, _ = _run([*QUIET], root)
        Assertion("Files analysed: 2 (1 other file in the context)  |" in out, f"summary: {out}")
        _, out, _ = _run([*QUIET, "a.c"], root)
        Assertion("Files analysed: 1  |" in out, f"one file: {out}")
        code, _, err = _run([*QUIET, "-r", "a.c"], root)
        Assertion(code == int(ExitCode.USAGE) and "is a file, not a directory: give its folder with -r, or the file as a path." in err, f"-r file: {code} {err}")
        code, _, err = _run([*QUIET, "-r", "missing"], root)
        Assertion(code == int(ExitCode.ENVIRONMENT) and "does not exist" in err, f"-r missing: {code} {err}")


def JT_hardening_config_messages() -> None:
    """
        Plan 37 HARDEN-35: an invalid `min_jccs_version` is quoted as written.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": HEADER + "int x;\n", ".JCCS/jccs.ini": "[jccs]\nmin_jccs_version = banana\n"})
        code, _, err = _run([*QUIET], root)
        Assertion(code == int(ExitCode.CONFIG) and "Invalid min_jccs_version 'banana': expected a version such as 3.9 or 3.9.1." in err, f"{code} {err}")


def JT_hardening_history_messages() -> None:
    """
        Plan 37 HARDEN-36 and 37: without HOME nor JCCS_GLOBAL_DIR, `check` warns that the run is not recorded and
        `history` exits 4 with the reason; a corrupt store tells how to recover.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": HEADER + "int x;\n"})
        code, _, err = _run(["check", "--no-color", "--no-log", "-s"], root, env={})
        Assertion(code == int(ExitCode.FINDINGS) and err.count("history not recorded: neither JCCS_GLOBAL_DIR nor HOME is set") == 1, f"check: {err}")
        code, _, err = _run(["history"], root, env={})
        Assertion(code == int(ExitCode.ENVIRONMENT) and "No history: neither JCCS_GLOBAL_DIR nor HOME is set" in err and "Set JCCS_GLOBAL_DIR" in err, f"history: {code} {err}")
        global_dir: Path = Path(directory) / "global"
        global_dir.mkdir()
        (global_dir / "history-3.sqlite").write_bytes(b"not a database" * 512)
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(global_dir)}
        code, _, err = _run(["check", "--no-color", "--no-log", "-s"], root, env=env)
        Assertion(code == int(ExitCode.FINDINGS) and "aside, or run jccs doctor --fix." in err, f"check with a corrupt store: {err}")
        code, _, err = _run(["history"], root, env=env)
        Assertion(code == int(ExitCode.ENVIRONMENT) and "aside, or run jccs doctor --fix." in err, f"history with a corrupt store: {code} {err}")


def JT_hardening_silent_levels() -> None:
    """
        Plan 37 HARDEN-38: the documented output of each silent level: `-s` the summary and the result, `--super-silent`
        only the result line (a timeout result included), `--extreme-silent` nothing.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": HEADER + "int x;\n"})
        _, out, err = _run([*QUIET, "-s"], root)
        Assertion("Findings by rule:" in out and out.rstrip().splitlines()[-1].startswith("Result: FAILED") and "a.c:" not in out, f"-s: {out}")
        _, out, err = _run([*QUIET, "--super-silent"], root)
        Assertion.eq((out + err).strip().splitlines(), [out.strip()], f"--super-silent: {out} {err}")
        Assertion(out.startswith("Result: FAILED"), f"--super-silent result: {out}")
        _, out, err = _run([*QUIET, "--extreme-silent"], root)
        Assertion.eq((out, err), ("", ""), "--extreme-silent")


def JT_hardening_rule_listing() -> None:
    """
        Plan 37 HARDEN-39: read-only `rule` actions outside a project create no `.JCCS`; the columns of
        `--list-rulesets` stay aligned for the longest prefix.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        for argv in (["rule", "--list-rulesets"], ["rule", "--list"], ["rule", "--show", "C-F4"], ["rule", "--search", "line"]):
            code, out, err = _run([*argv, "--no-color"], root)
            Assertion(code == int(ExitCode.OK) and not (root / ".JCCS").exists(), f"{argv}: {code} {err}")
        _, out, _ = _run(["rule", "--list-rulesets", "--no-color"], root)
        rows: list[str] = [line for line in out.splitlines() if line and not line.startswith(" ")]
        columns: set[int] = {rows[0].index(" RULES ") + len(" RULES")} | {match.end() for line in rows[1:] if (match := re.search(r" \d+(?=  )", line)) is not None}
        Assertion.eq(len(columns), 1, f"RULES column not aligned: {rows}")
        code, _, _ = _run(["rule", "--disable", "C-F4", "--no-color"], root)
        Assertion(code == int(ExitCode.OK) and (root / ".JCCS/jccs.ini").is_file(), "a writing action creates the project")


def JT_hardening_preset_languages() -> None:
    """
        Plan 37 HARDEN-40: a preset that restricts `[jccs] languages` writes only the commented rule blocks of those
        languages.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.configs.preset import load_preset
    from sources.configs.project import render_config_template
    from sources.rules.catalog import RuleCatalog

    rules: list[Any] = list(RuleCatalog.load().rules.values())
    with tempfile.TemporaryDirectory() as directory:
        path: Path = Path(directory) / "make-only.ini"
        path.write_text("[preset]\nname = make-only\ndescription = Makefiles only.\nschema = 3\n\n[jccs]\nlanguages = make\n", encoding="utf-8")
        text: str = render_config_template(rules, load_preset(str(path), None, Path(directory)))
        blocks: list[str] = [line for line in text.splitlines() if line.startswith("# [rule:")]
        expected: list[str] = [f"# [rule:{rule.id}]" for rule in rules if rule.language == "make"]
        Assertion(expected and blocks == expected, f"blocks: {blocks}")
        Assertion(any(rule.language == "c" for rule in rules) and "# [rule:jccs:epitech/functions" in render_config_template(rules), "the default template lists every rule")


def JT_hardening_c_public_renames() -> None:
    """
        Plan 37 HARDEN-02 for C: in a library (no `main`), `--unsafe-fixes` keeps a public function that a header
        declares and another file calls; with `[jccs] rename_public = true` it renames it in the header, its
        definition and every call, and the files still say the same thing.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "lib.h": HEADER + "#ifndef LIB_H_\n    #define LIB_H_\n\nint computeSum(int a, int b);\n\n#endif /* LIB_H_ */\n",
        "lib.c": HEADER + "#include \"lib.h\"\n\nint computeSum(int a, int b)\n{\n    return a + b;\n}\n",
        "other.c": HEADER + "#include \"lib.h\"\n\nint twice(int a)\n{\n    return computeSum(a, a);\n}\n",
    }
    for public, expected in ((None, "computeSum"), ("true", "compute_sum")):
        with tempfile.TemporaryDirectory() as directory:
            project: dict[str, str] = dict(files)
            if public is not None:
                project[".JCCS/jccs.ini"] = f"[jccs]\nrename_public = {public}\n"
            root: Path = _project(directory, project)
            run_main(["check", "--no-color", "--no-log", "--no-history", "-s", "--fix", "--unsafe-fixes"], root)
            texts: list[str] = [(root / name).read_text(encoding="utf-8") for name in files]
            Assertion(all(expected + "(" in text for text in texts) and (expected == "computeSum" or not any("computeSum" in text for text in texts)),
                      f"rename_public={public}: {texts}")


def _action_install(version: str, addons: str) -> list[str]:
    """
        Run the install step of the GitHub Action with `pipx` and `jccs` replaced by shell functions that print their
        arguments.

        Parameters
        ----------
        version : str
            Input `version`.
        addons : str
            Input `addons`.

        Returns
        ----------
        list[str]
            The calls, one per line (`pipx ...`, `jccs ...`).
    """
    lines: list[str] = (Path(__file__).resolve().parents[3] / "action.yml").read_text(encoding="utf-8").splitlines()
    step: int = next(index for index, line in enumerate(lines) if line.strip() == "- name: Install jccs")
    start: int = next(index for index in range(step, len(lines)) if lines[index].strip() == "run: |") + 1
    indent: str = lines[start][:len(lines[start]) - len(lines[start].lstrip())]
    body: list[str] = []
    for line in lines[start:]:
        if line.strip() and not line.startswith(indent):
            break
        body.append(line[len(indent):])
    # Shell functions stand for the commands: no executable file to write and run at once (`Text file busy`).
    fakes: str = 'pipx() { echo pipx "$@"; }\njccs() { echo jccs "$@"; }\n'
    env: dict[str, str] = {"PATH": os.environ.get("PATH", ""), "JCCS_VERSION": version, "JCCS_ADDONS": addons}
    result: subprocess.CompletedProcess[str] = subprocess.run(["bash", "-c", fakes + "\n".join(body)], env=env, capture_output=True, text=True, check=False)
    return result.stdout.splitlines()


def JT_hardening_action_addons() -> None:
    """
        GitHub Action input `addons` (3.9.1): the packages it names are injected next to jccs with `pipx inject`, then
        listed by `jccs addons`; without it, nothing is injected.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_action_install("3.9.1", ""), ["pipx install jarbin-c-coding-style==3.9.1", "jccs info --check-env"], "no addon")
    Assertion.eq(_action_install("", "jccs-python==1.5.1 jccs-cpp"), [
        "pipx install jarbin-c-coding-style", "pipx inject jarbin-c-coding-style jccs-python==1.5.1 jccs-cpp", "jccs addons", "jccs info --check-env",
    ], "two addons")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the regressions of the 3.9.0 field tests (plan 37).
JTT_JCCS_APPLICATION_Hardening: JarTest = JarTest()
JTT_JCCS_APPLICATION_Hardening.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Hardening.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Hardening))
