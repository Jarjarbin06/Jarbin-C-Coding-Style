import tempfile
from pathlib import Path
from types import SimpleNamespace

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.engine.editorconfig import editorconfig_arguments
from sources.enums import ArgumentType
from sources.rules.definition import EditorconfigBinding
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import _project
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# Flags of every run of this group: no colour, no log, no history, only the Linux line length rule.
FLAGS: tuple[str, ...] = ("--no-color", "--no-log", "--no-history", "--only", "CLINUX-F1")

# Configuration of the projects: the Linux ruleset for C.
LINUX_CONFIG: str = "[jccs]\nversion = 6\n\n[rulesets]\nc = linux\n"

# A C file with one line of 97 columns (a tab of 8 columns, then 89 characters).
WIDE_SOURCE: str = "int f(void)\n{\n\treturn " + "1 + " * 20 + "1;\n}\n"


def _run(files: dict[str, str], *extra: str) -> tuple[int, str, str]:
    """
        Check a Linux project with only CLINUX-F1.

        Parameters
        ----------
        files : dict[str, str]
            Content by relative path (`.JCCS/jccs.ini` defaults to `LINUX_CONFIG`).
        *extra : str
            Extra flags.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {".JCCS/jccs.ini": LINUX_CONFIG, **files})
        return run_main(["check", *FLAGS, *extra], root)


def JT_editorconfig_sets_line_length() -> None:
    """
        `max_line_length = 100` in `.editorconfig` raises the Linux line length to 100 (within 80..100): the 97-column
        line passes; without `.editorconfig` it fails at 80.

        Returns
        ----------
        None
            Nothing.
    """
    code, out, _ = _run({"a.c": WIDE_SOURCE})
    Assertion(code == 84 and "(max 80)" in out, f"without .editorconfig: {code} {out}")
    code, out, err = _run({"a.c": WIDE_SOURCE, ".editorconfig": "root = true\n\n[*.{c,h}]\nmax_line_length = 100\n"})
    Assertion.eq(code, 0, f"with max_line_length = 100: {out} {err}")
    Assertion(".editorconfig" not in err, f"notice for an accepted value: {err}")


def JT_editorconfig_out_of_range() -> None:
    """
        A value outside the bounds of the ruleset keeps the ruleset value and gives one warning that names the
        property, the bounds and the rule.

        Returns
        ----------
        None
            Nothing.
    """
    code, out, err = _run({"a.c": WIDE_SOURCE, ".editorconfig": "[*]\nmax_line_length = 120\n"})
    Assertion(code == 84 and "(max 80)" in out, f"out-of-range value applied: {out}")
    Assertion.eq(err.count(".editorconfig sets max_line_length = 120 (outside 80..100)"), 1, f"warning: {err}")


def JT_editorconfig_disagreeing_files() -> None:
    """
        Files of one language with different values keep the ruleset value, with one warning that lists them.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.c": WIDE_SOURCE, "lib/b.c": WIDE_SOURCE, ".editorconfig": "root = true\n[*.c]\nmax_line_length = 100\n",
                             "lib/.editorconfig": "[*.c]\nmax_line_length = 90\n"}
    code, out, err = _run(files)
    Assertion(code == 84 and "(max 80)" in out, f"disagreeing values applied: {out}")
    Assertion("differently for the c files: 100 (1 file(s)), 90 (1 file(s))" in err, f"warning: {err}")


def JT_editorconfig_off_and_shebang_files() -> None:
    """
        Plan 37 HARDEN-21: `max_line_length = off` unsets the property (the ruleset value, no notice), and a file
        without extension of a language reads the sections of the usual suffix of its language (`[*.py]` for a Python
        script known by its shebang), so it does not disagree with the other files.

        Returns
        ----------
        None
            Nothing.
    """
    code, out, err = _run({"a.c": WIDE_SOURCE, ".editorconfig": "root = true\n[*.c]\nmax_line_length = off\n"})
    Assertion(code == 84 and "(max 80)" in out and ".editorconfig" not in err, f"off: {out} {err}")
    binding = EditorconfigBinding("max_line_length", 79, 99)
    definition = SimpleNamespace(id="python:pep8/x/y", language="python", ruleset="pep8", package="python", editorconfig={"max_line_length": binding},
                                 arguments={"max_line_length": SimpleNamespace(type=ArgumentType.INT, choices=())})
    plan = SimpleNamespace(rules=(SimpleNamespace(rule=definition, arguments={"max_line_length": 79}),), dormant=())
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        (root / ".editorconfig").write_text("root = true\n[*]\nmax_line_length = 120\n[*.py]\nmax_line_length = 99\n", encoding="utf-8")
        values, notices = editorconfig_arguments(plan, root, (".editorconfig", "a.py", "tool"), lambda path: "python" if path in ("a.py", "tool") else "", {},
                                                 lambda language: ".py")
        Assertion.eq((values, notices), ({"python:pep8/x/y": {"max_line_length": "99"}}, []), "shebang file reads [*.py]")


def JT_editorconfig_project_wins() -> None:
    """
        `[rule:<id>]` in `jccs.ini` and `--override` win over `.editorconfig`, silently; `[jccs] editorconfig = false`
        turns the reading off.

        Returns
        ----------
        None
            Nothing.
    """
    editorconfig: str = "[*.c]\nmax_line_length = 100\n"
    code, out, err = _run({"a.c": WIDE_SOURCE, ".editorconfig": editorconfig, ".JCCS/jccs.ini": LINUX_CONFIG + "\n[rule:CLINUX-F1]\nmax_columns = 90\n"})
    Assertion(code == 84 and "(max 90)" in out and ".editorconfig" not in err, f"[rule:<id>] did not win: {out} {err}")
    code, out, _ = _run({"a.c": WIDE_SOURCE, ".editorconfig": editorconfig}, "--override", "CLINUX-F1", "max_columns", "85")
    Assertion(code == 84 and "(max 85)" in out, f"--override did not win: {out}")
    code, out, _ = _run({"a.c": WIDE_SOURCE, ".editorconfig": editorconfig, ".JCCS/jccs.ini": LINUX_CONFIG.replace("version = 6\n", "version = 6\neditorconfig = false\n")})
    Assertion(code == 84 and "(max 80)" in out, f"editorconfig = false still reads .editorconfig: {out}")


def JT_editorconfig_cache_follows_value() -> None:
    """
        The value from `.editorconfig` is part of the cache key: changing it gives the result of the new value on the
        next cached run.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {".JCCS/jccs.ini": LINUX_CONFIG, "a.c": WIDE_SOURCE, ".editorconfig": "[*.c]\nmax_line_length = 100\n"})
        flags: list[str] = ["check", "--no-color", "--no-log", "--no-history", "--only", "CLINUX-F1"]
        Assertion.eq(run_main(flags, root)[0], 0, "first run")
        (root / ".editorconfig").write_text("[*.c]\nmax_line_length = 90\n", encoding="utf-8")
        code, out, _ = run_main(flags, root)
        Assertion(code == 84 and "(max 90)" in out, f"stale cached result: {out}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `.editorconfig` in `jccs check` (plan 36, POLISH-04).
JTT_JCCS_APPLICATION_Editorconfig: JarTest = JarTest()
JTT_JCCS_APPLICATION_Editorconfig.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Editorconfig.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Editorconfig))
