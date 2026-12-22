import os
import subprocess
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.configs.project import ensure_project_directory, find_project_root, load_project_config
from sources.constants import CONFIG_FILE_NAME, PROJECT_DIRECTORY_NAME, PROJECT_CONFIG_VERSION
from sources.engine.api import CheckOptions, check_project
from sources.engine.scanner import PROJECT_FILE_MAX_SIZE, discover_files, load_files, read_project_files
from sources.enums import ExitCode, SeverityLevel
from sources.errors.base import error_message
from sources.errors.config import ProjectConfigError, UnknownSelectorError
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UsageError
from sources.rules.catalog import RuleCatalog
from sources.utils.globs import match_glob
from tests.JT.helpers import expect_error, program_command, require, suite_exit_code


# Environment of the git commands of the tests: the global and system git configs of the machine (core.excludesFile,
# init.* settings) are ignored.
GIT_ISOLATION: dict[str, str] = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def _write(root: Path, files: dict[str, str]) -> None:
    """
        Create files under a directory.

        Parameters
        ----------
        root : Path
            Base directory.
        files : dict[str, str]
            Content by relative path.

        Returns
        ----------
        None
            Nothing.
    """
    for path, content in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(content, encoding="utf-8")


def _append_config(root: Path, text: str) -> None:
    """
        Append text to the project config.

        Parameters
        ----------
        root : Path
            Project root.
        text : str
            INI text.

        Returns
        ----------
        None
            Nothing.
    """
    path: Path = root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
    path.write_text(path.read_text(encoding="utf-8") + "\n" + text, encoding="utf-8")


# ---------------------------------------------------------------------------
# Globs and discovery
# ---------------------------------------------------------------------------

def JT_globs() -> None:
    """
        Globs follow the documented semantics.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(match_glob("tests/unit/a.c", "tests/**"), "** does not cross directories")
    Assertion(match_glob("src/a.c", "*.c"), "slash-less glob not matched on the name")
    Assertion(not match_glob("src/a.c", "src/*.h"), "invalid extension match")
    Assertion(match_glob("lib/vendor/x.c", "vendor/"), "directory glob")
    Assertion(not match_glob("src/sub/a.c", "src/*.c"), "* crosses directories")
    Assertion(match_glob("a/b/c.c", "a/**/c.c") and match_glob("a/c.c", "a/**/c.c"), "**/ matches zero or more directories")


def JT_discover_and_load() -> None:
    """
        Discovery skips .git and .JCCS and excluded files; oversized files are listed without content.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        _write(root, {"a.c": "x", "build/b.c": "x", ".JCCS/rules/x.ini": "x", ".git/HEAD": "x", "big.c": "x" * 50})
        paths = discover_files(root, exclude=("build/**",), use_gitignore=False)
        Assertion.eq(paths, ["a.c", "big.c"], "invalid discovery")
        loaded = load_files(root, paths, max_file_size=10)
        Assertion.eq((list(loaded.contents), list(loaded.skipped)), (["a.c"], ["big.c"]), "size cap ignored")


def JT_read_project_files() -> None:
    """
        `read_project_files` reads the declared project files from the root, once each, sorted, and leaves out a file
        the project does not have; a directory, a file above PROJECT_FILE_MAX_SIZE or a file that is not UTF-8 is a
        configuration error naming its path.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        _write(root, {"pyproject.toml": "[project]\nrequires-python = \">=3.12\"\n", "conf/demo.toml": "keyword = def\n"})
        texts = read_project_files(root, ["pyproject.toml", "missing.toml", "conf/demo.toml", "pyproject.toml"])
        Assertion.eq(dict(texts), {"conf/demo.toml": "keyword = def\n", "pyproject.toml": "[project]\nrequires-python = \">=3.12\"\n"}, "texts")
        Assertion.eq(list(texts), ["conf/demo.toml", "pyproject.toml"], "order")
        Assertion.eq(dict(read_project_files(root, [])), {}, "nothing declared")
        (root / "big.toml").write_text("x" * (PROJECT_FILE_MAX_SIZE + 1), encoding="utf-8")
        (root / "latin.toml").write_bytes(b"name = \xe9\n")
        (root / "folder.toml").mkdir()
        for name, reason in (("big.toml", f"it is larger than {PROJECT_FILE_MAX_SIZE} bytes"), ("latin.toml", "it is not valid UTF-8"), ("folder.toml", "it is not a regular file")):
            error = expect_error(ProjectConfigError, read_project_files, root, [name], message=f"{name} accepted")
            if error is not None:
                Assertion.eq((error.path, error_message(error), int(error.exit_code)), (name, f"{name}: Unreadable project file: {reason}.", 3), name)


def JT_discover_ignored_root() -> None:
    """
        A project inside a git-ignored folder of another repository is listed from the filesystem, while
        ignored files of a normal repository stay hidden.

        Returns
        ----------
        None
            Nothing.
    """
    saved: dict[str, str | None] = {name: os.environ.get(name) for name in GIT_ISOLATION}
    try:
        os.environ.update(GIT_ISOLATION)
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            subprocess.run(["git", "init", "-q", str(repository)], capture_output=True, check=True)
            _write(repository, {".gitignore": "perso/\nbuild/\n", "a.c": "x", "build/b.c": "x", "perso/c.c": "x"})
            Assertion.eq(discover_files(repository, use_gitignore=True), [".gitignore", "a.c"], "ignored files listed in a repository")
            Assertion.eq(discover_files(repository / "perso", use_gitignore=True), ["c.c"], "ignored project root hid every file")
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


# ---------------------------------------------------------------------------
# .JCCS directory and config
# ---------------------------------------------------------------------------

def JT_project_directory_creation() -> None:
    """
        `.JCCS` is created with a full config file, a rules directory and a .gitignore; an existing one is kept.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        created = ensure_project_directory(root, RuleCatalog.load().rules.values())
        Assertion.eq(created, root / PROJECT_DIRECTORY_NAME, "invalid directory")
        Assertion((created / "rules").is_dir() and (created / ".gitignore").is_file(), "missing parts")
        text = (created / CONFIG_FILE_NAME).read_text(encoding="utf-8")
        for key in ("fail_on = minor", "max_errors = 0", "rules_dir = rules", f"version = {PROJECT_CONFIG_VERSION}", "custom_prefix = PRJ-", "\n[rulesets]\n",
                    "# [rule:jccs:epitech/functions/number_of_lines]", "# [rule:jccs:linux/functions/line_length]", "# max_lines = 20"):
            Assertion(key in text, f"'{key}' missing from the template")
        (created / CONFIG_FILE_NAME).write_text("[jccs]\nmax_errors = 3\n", encoding="utf-8")
        ensure_project_directory(root)
        Assertion.eq(load_project_config(created).max_errors, 3, "existing config overwritten")
        Assertion("fix-journal/" in (created / ".gitignore").read_text(encoding="utf-8"), "fix journal not ignored")
        old: str = "# Generated by JCCS: local state, never committed.\ncache/\nlogs/\n"
        (created / ".gitignore").write_text(old, encoding="utf-8")
        ensure_project_directory(root)
        Assertion.eq((created / ".gitignore").read_text(encoding="utf-8"), old + "fix-journal/\nstatus\n", "old .gitignore not upgraded")
        (created / ".gitignore").write_text("mine\n", encoding="utf-8")
        ensure_project_directory(root)
        Assertion.eq((created / ".gitignore").read_text(encoding="utf-8"), "mine\n", "user .gitignore changed")


def JT_project_root_discovery() -> None:
    """
        The root is the nearest directory with `.JCCS` or `.git`: a `.JCCS` above the git root is never used
        (plan 05, section 5); without either, the start directory.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        (root / "repo" / ".git").mkdir(parents=True)
        (root / "repo" / "src" / "deep").mkdir(parents=True)
        Assertion.eq(find_project_root(root / "repo" / "src" / "deep"), root / "repo", "git root not found")
        (root / "repo" / "src" / PROJECT_DIRECTORY_NAME).mkdir()
        Assertion.eq(find_project_root(root / "repo" / "src" / "deep"), root / "repo" / "src", ".JCCS not preferred")
        (root / "plain" / "sub").mkdir(parents=True)
        marked: bool = any((parent / PROJECT_DIRECTORY_NAME).is_dir() or (parent / ".git").exists() for parent in root.parents)
        Assertion(marked or find_project_root(root / "plain" / "sub") == root / "plain" / "sub", "start directory not used without .JCCS or .git")
        (root / PROJECT_DIRECTORY_NAME).mkdir()
        Assertion.eq(find_project_root(root / "repo"), root / "repo", ".JCCS above the git root used")
        Assertion.eq(find_project_root(root / "plain"), root, "nearest .JCCS outside git not found")


def JT_project_config_values() -> None:
    """
        The default template loads to the defaults; edited values, rule sections and overrides are read.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        created = ensure_project_directory(Path(directory), RuleCatalog.load().rules.values())
        default = load_project_config(created)
        Assertion.eq((default.fail_on, default.max_errors, default.exclude, default.rules_dir), (SeverityLevel.MINOR, 0, (), "rules"), "invalid defaults")
        _append_config(Path(directory), "[rule:C-F4]\nmax_lines = 25\ncheck.body_lines.severity = minor\nexclude =\n    tests/**\n    gen/*.c\n[override:tests/**]\ndisable = C-G7, C-C3\n")
        config = load_project_config(created)
        settings = config.rules["C-F4"]
        Assertion.eq((dict(settings.arguments), settings.exclude), ({"max_lines": "25"}, ("tests/**", "gen/*.c")), "invalid rule section")
        Assertion.eq(dict(settings.check_severity), {"body_lines": SeverityLevel.MINOR}, "invalid check setting")
        Assertion.eq(config.overrides[0].disable, ("C-G7", "C-C3"), "invalid override")


def JT_project_config_errors() -> None:
    """
        Unknown sections/keys (with suggestions), invalid values, too-recent requirements and a 2.x schema (1 or 2)
        are config errors.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, str] = {
        "[jccs]\nfail_onn = minor\n": "fail_on",
        "[jccs]\nfail_on = never\n": "fail_on",
        "[jccs]\nmax_errors = -1\n": "max_errors",
        "[jccs]\nmin_jccs_version = 99.0\n": "99.0",
        "[stuff]\n": "Unknown section",
        "[rule:C-F4]\ncheck.body_lines = 1\n": "check.body_lines",
        "[jccs]\n[jccs]\n": "INI",
        "[jccs]\nversion = 1\n[limits]\nmajor = 4\n": "configuration schema 1 is from JCCS 2.x; JCCS 3.0.0 and later read schema 3 or later.",
        "[jccs]\nversion = 2\n": "configuration schema 2 is from JCCS 2.x; JCCS 3.0.0 and later read schema 3 or later.",
        f"[jccs]\nversion = {PROJECT_CONFIG_VERSION + 1}\n": "version",
        "[limits]\nmajor = -1\n": "major",
        "[limits]\nmaximum = 4\n": "Unknown key 'maximum'",
    }
    for text, needle in cases.items():
        with tempfile.TemporaryDirectory() as directory:
            created = Path(directory) / PROJECT_DIRECTORY_NAME
            created.mkdir()
            (created / CONFIG_FILE_NAME).write_text(text, encoding="utf-8")
            error = expect_error(ProjectConfigError, load_project_config, created, message=f"{text!r} accepted")
            if error is not None:
                Assertion(needle in error.message, f"'{needle}' not in '{error.message}'")


def JT_project_config_limits() -> None:
    """
        `[limits]` (schema 2 and later) gives the tolerated findings of each limited severity and its name; an empty value is
        no limit; without the section there is no limit at all.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        created = ensure_project_directory(Path(directory), RuleCatalog.load().rules.values())
        Assertion(not load_project_config(created).limits.active, "no limit by default")
        text: str = (created / CONFIG_FILE_NAME).read_text(encoding="utf-8")
        Assertion(f"version = {PROJECT_CONFIG_VERSION}" in text and "\n[limits]\n" in text, "template at the current schema with [limits]")
        (created / CONFIG_FILE_NAME).write_text(text.replace("\nmajor =\n", "\nmajor = 4\n").replace("\nfatal =\n", "\nfatal = 0\n").replace("[limits]\n# Name", "[limits]\nname = Epitech TA\n# Name", 1).replace("\nname =\n", "\n"), encoding="utf-8")
        limits = load_project_config(created).limits
        Assertion.eq((limits.name, dict(limits.maxima)), ("Epitech TA", {SeverityLevel.FATAL: 0, SeverityLevel.MAJOR: 4}), "limits read")


# ---------------------------------------------------------------------------
# End to end
# ---------------------------------------------------------------------------

def JT_check_project_end_to_end() -> None:
    """
        check_project creates .JCCS, loads the whole project, honours the config and computes the exit code.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        _write(root, {
            "src/a.c": "int helper(void)\n{\n    goto x;\nx:\n    return 1;\n}\n",
            "src/main.c": "int main(void)\n{\n    return helper();   \n}\n",
            "tests/t.c": "int t(void)\n{\n    goto y;\ny:\n    return 0;\n}\n",
        })
        (root / ".git").mkdir()
        report = check_project(root / "src")
        Assertion((root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).is_file(), ".JCCS not created")
        Assertion.eq(report.root, root.resolve(), "invalid root")
        Assertion(report.exit_code is ExitCode.FINDINGS, "violations did not fail the run")
        watched: set[str] = {"C-C3", "C-G7"}
        failing = {(item.location.path, item.code) for item in report.result.diagnostics if not item.review and item.code in watched}
        Assertion.eq(failing, {("src/a.c", "C-C3"), ("src/main.c", "C-G7"), ("tests/t.c", "C-C3")}, "invalid findings")
        Assertion(not any(item.code == "C-A4" and item.location.path == "src/a.c" for item in report.result.diagnostics), "cross-file call ignored")
        _append_config(root, "[override:tests/**]\ndisable = C-C3\n[rule:C-G7]\nenabled = false\n[rule:C-C3]\nseverity = info\n")
        relaxed = check_project(root)
        Assertion.eq({(item.location.path, item.code, item.severity) for item in relaxed.result.diagnostics if not item.review and item.code in watched},
                     {("src/a.c", "C-C3", SeverityLevel.INFO)}, "invalid relaxed findings")
        only_watched = check_project(root, CheckOptions(only=("C-C3",)))
        Assertion(only_watched.exit_code is ExitCode.OK, "info findings failed the run")
        targeted = check_project(root, CheckOptions(targets=(root / "tests",)))
        Assertion(all(item.location.path.startswith("tests/") for item in targeted.result.diagnostics), "targets ignored")
        Assertion("src/a.c" in targeted.project.files, "context lost non-target files")


def JT_check_project_limits() -> None:
    """
        A severity over its `[limits]` fails the run (exit 84) whatever `fail_on` and `max_errors`, and the outcome
        carries the verdict; every limited severity within its limit leaves the verdict to `fail_on`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        _write(root, {"src/a.c": "int helper(void)\n{\n    goto x;\nx:\n    return 1;\n}\n", "src/b.c": "int other(void)\n{\n    goto y;\ny:\n    return 0;\n}\n"})
        (root / ".git").mkdir()
        (root / PROJECT_DIRECTORY_NAME).mkdir()
        config_path: Path = root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
        text: str = "[jccs]\nfail_on = fatal\nmax_errors = 100\n\n[limits]\nname = TA\nmajor = 1\n"
        config_path.write_text(text, encoding="utf-8")
        report = check_project(root)
        limits = report.outcome.limits
        Assertion(limits is not None and limits.name == "TA" and limits.counts[SeverityLevel.MAJOR] >= 2, f"verdict: {limits}")
        Assertion(report.exit_code is ExitCode.FINDINGS and "TA limits exceeded" in report.outcome.reason, f"exceeded: {report.outcome.reason}")
        config_path.write_text(text.replace("major = 1", "major = 50"), encoding="utf-8")
        relaxed = check_project(root)
        Assertion(relaxed.exit_code is ExitCode.OK and relaxed.outcome.limits is not None and relaxed.outcome.limits.passed, f"within: {relaxed.outcome.reason}")


def JT_check_project_custom_rules() -> None:
    """
        Custom rules of .JCCS/rules run like built-in ones under project:<category>/<name>; an unknown selector or a
        bare 2.x ID in the config is an error.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        _write(root, {"a.c": "int main(void)\n{\n    return 0; // TODO\n}\n"})
        ensure_project_directory(root)
        _write(root, {".JCCS/rules/team/no_todo.ini": "[rule]\nschema = 2\nid = team/no_todo\nseverity = major\n[check:todo]\nkind = token_forbid\nkinds = comment\nwhere.name = TODO\n"})
        report = check_project(root, CheckOptions(only=("project:team/no_todo",)))
        Assertion.eq([(item.code, item.location.line) for item in report.result.diagnostics], [("project:team/no_todo", 3)], "custom rule did not run")
        expect_error(UsageError, check_project, root, CheckOptions(only=("team/no_todo",)), message="bare custom rule ID accepted by only")
        expect_error(ProjectEnvironmentError, check_project, root, CheckOptions(targets=(Path("/"),)))
        _append_config(root, "[rule:project:team/no_tdo]\nenabled = true\n")
        expect_error(UnknownSelectorError, check_project, root)
        config_path: Path = root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
        config_path.write_text(config_path.read_text(encoding="utf-8").replace("[rule:project:team/no_tdo]", "[rule:team/no_todo]"), encoding="utf-8")
        error: ProjectConfigError | None = expect_error(ProjectConfigError, check_project, root, message="bare custom rule ID accepted in the config")
        Assertion("write [rule:project:team/no_todo]" in str(error), f"no qualified section suggested: {error}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/configs/project.py, sources/engine/scanner.py and sources/engine/api.py.
JTT_JCCS_ENGINE_Project: JarTest = JarTest()
JTT_JCCS_ENGINE_Project.fetch()
require(JTT_JCCS_ENGINE_Project, "JT_discover_ignored_root", program_command("git"))

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Project.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Project))
