import re
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.configs.legacy import rename_legacy_config, take_renamed_configs
from sources.constants import CONFIG_FILE_NAME, LEGACY_CONFIG_FILE_NAME, MIGRATION_GUIDE, PROJECT_DIRECTORY_NAME
from sources.enums import ExitCode
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# A source file with findings of the default set.
SOURCE: str = "int f(int a,int b){return a+b ;}\n"

# Hint of every refusal of a 2.x configuration or rule ID (plan 22, SET-11).
MIGRATION_HINT: str = f"hint: Rule IDs are qualified since 3.0.0. See the migration guide: {MIGRATION_GUIDE}"

# Error of the 2.x ID of C-F4, with its suggestion.
BARE_C_F4: str = "'functions/number_of_lines' is not a rule ID in JCCS 3.0.0; did you mean jccs:epitech/functions/number_of_lines (C-F4)?"


def _project(directory: Path, config: str) -> Path:
    """
        A project with one source file and a given `jccs.ini`.

        Parameters
        ----------
        directory : Path
            Project root (created).
        config : str
            Content of `.JCCS/jccs.ini`.

        Returns
        ----------
        Path
            The root.
    """
    (directory / ".git").mkdir(parents=True)
    (directory / "main.c").write_text(SOURCE, encoding="utf-8")
    (directory / PROJECT_DIRECTORY_NAME).mkdir()
    (directory / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).write_text(config, encoding="utf-8")
    return directory


def JT_migration_config_schemas() -> None:
    """
        A `jccs.ini` of schema 1 or 2 (JCCS 2.x) is refused with exit 3 and the migration message, by `check`,
        `rule --list` and `doctor`; it is never rewritten; schema 3 is accepted.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        for version in (1, 2):
            text: str = f"[jccs]\nversion = {version}\nfail_on = major\n"
            root: Path = _project(Path(directory) / f"v{version}", text)
            config: Path = root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
            expected: str = f"jccs: error: {config}: configuration schema {version} is from JCCS 2.x; JCCS 3.0.0 and later read schema 3 or later.\n{MIGRATION_HINT}\n"
            code, _, err = run_main(["check", "--no-log"], root)
            Assertion.eq((code, err), (int(ExitCode.CONFIG), expected), f"check with schema {version}")
            code, _, err = run_main(["rule", "--list"], root)
            Assertion(code == int(ExitCode.CONFIG) and f"configuration schema {version} is from JCCS 2.x" in err, f"rule --list with schema {version}: {err!r}")
            Assertion.eq(config.read_text(encoding="utf-8"), text, f"schema {version} file rewritten")
            code, out, _ = run_main(["doctor", "--json"], root)
            Assertion(f"configuration schema {version} is from JCCS 2.x" in out, f"doctor with schema {version}: {out[:300]!r}")
        current: Path = _project(Path(directory) / "v3", "[jccs]\nversion = 3\n")
        Assertion.eq(run_main(["check", "--no-log", "-s"], current)[0], int(ExitCode.FINDINGS), "schema 3 refused")


def JT_migration_bare_ids_in_config() -> None:
    """
        A 2.x rule ID in a 3.0.0 configuration (`[rules] disable`, `[rules] enable`, `[override:<glob>]`, a
        `[rule:<category>/<name>]` section, a bare category) is refused with exit 3, the qualified suggestion and the
        migration guide; `doctor` reports it under project.config.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, tuple[str, str]] = {
        "disable": ("[rules]\ndisable = functions/number_of_lines\n", BARE_C_F4),
        "enable": ("[rules]\nenable = control_structures/goto\n", "did you mean jccs:epitech/control_structures/goto (C-C3)?"),
        "override": ("[override:tests/**]\ndisable = functions/number_of_lines\n", BARE_C_F4),
        "section": ("[rule:functions/number_of_lines]\nmax_lines = 30\n", "[rule:functions/number_of_lines] names a rule by its 2.x ID; write [rule:jccs:epitech/functions/number_of_lines]."),
        "category": ("[rules]\ndisable = functions\n", "'functions' is not a rule ID in JCCS 3.0.0; did you mean jccs:epitech/functions/*?"),
        "wildcard": ("[rules]\ndisable = functions/*\n", "'functions/*' is not a rule ID in JCCS 3.0.0; did you mean jccs:epitech/functions/*?"),
        "check": ("[rules]\ndisable = layout_inside_a_function_scope/spaces:comma\n", "did you mean jccs:epitech/layout_inside_a_function_scope/spaces:comma (C-L3)?"),
    }
    with tempfile.TemporaryDirectory() as directory:
        for name, (section, expected) in cases.items():
            root: Path = _project(Path(directory) / name, "[jccs]\nversion = 3\n\n" + section)
            code, _, err = run_main(["check", "--no-log"], root)
            Assertion(code == int(ExitCode.CONFIG) and expected in err and MIGRATION_HINT in err, f"{name}: {code} {err!r}")
            Assertion(str(root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME) in err, f"{name}: file not named: {err!r}")
        code, out, _ = run_main(["doctor"], Path(directory) / "disable")
        Assertion(re.search(r"error +config +.*" + re.escape(BARE_C_F4), out) is not None, f"doctor project.config: {out!r}")
        fixed: Path = _project(Path(directory) / "fixed", "[jccs]\nversion = 3\n\n[rules]\ndisable = jccs:epitech/functions/number_of_lines\n    C-C3\n\n[rule:C-F5]\nmax_parameters = 5\n")
        Assertion.eq(run_main(["check", "--no-log", "-s"], fixed)[0], int(ExitCode.FINDINGS), "qualified IDs and codes refused")


def JT_migration_bare_ids_in_flags() -> None:
    """
        A 2.x rule ID given to a flag is a usage error (exit 2) with the suggestion: `check --only`, `check
        --override`, every `rule` action, `explain`; a `<category> <rule>` pair is refused by the parser.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "demo", "[jccs]\nversion = 3\n")
        cases: list[tuple[list[str], str]] = [
            (["check", "--no-log", "--only", "functions/number_of_lines"], f"--only: {BARE_C_F4}"),
            (["check", "--no-log", "-S", "functions/number_of_lines", "max_lines", "30"], f"--override: {BARE_C_F4}"),
            (["rule", "--show", "functions/number_of_lines"], BARE_C_F4),
            (["rule", "--disable", "functions/number_of_lines"], BARE_C_F4),
            (["rule", "--set", "functions/number_of_lines", "max_lines", "30"], BARE_C_F4),
            (["explain", "functions/number_of_lines"], BARE_C_F4),
            (["rule", "--show", "functions", "number_of_lines"], "number_of_lines"),
            (["check", "--no-log", "-R", "functions", "number_of_lines"], "--only: 'functions' is not a rule ID in JCCS 3.0.0; did you mean jccs:epitech/functions/*?"),
        ]
        before: str = (root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).read_text(encoding="utf-8")
        for argv, expected in cases:
            code, _, err = run_main(argv, root)
            Assertion(code == int(ExitCode.USAGE) and expected in err, f"{argv}: {code} {err!r}")
        Assertion.eq((root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).read_text(encoding="utf-8"), before, "a refused flag wrote the config")


def JT_migration_presets() -> None:
    """
        A preset of the 2.x format (`[preset] schema = 1`) or with a 2.x configuration schema is refused by `init`
        with exit 3 and the migration message, and nothing is written; a preset of schema 2 is accepted.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        presets: Path = Path(directory) / "presets"
        presets.mkdir()
        old: Path = presets / "old.ini"
        old.write_text("[preset]\nname = old\ndescription = Old.\nschema = 1\n\n[jccs]\nfail_on = major\n", encoding="utf-8")
        config: Path = presets / "config.ini"
        config.write_text("[preset]\nname = config\ndescription = Config.\n\n[jccs]\nversion = 2\n", encoding="utf-8")
        bare: Path = presets / "bare.ini"
        bare.write_text("[preset]\nname = bare\ndescription = Bare.\nschema = 2\n\n[rules]\ndisable = functions/number_of_lines\n", encoding="utf-8")
        cases: list[tuple[Path, str]] = [
            (old, f"jccs: error: {old}:4: preset schema 1 is from JCCS 2.x; JCCS 3.0.0 and later need preset schema 2.\n{MIGRATION_HINT}\n"),
            (config, f"jccs: error: {config}: configuration schema 2 is from JCCS 2.x; JCCS 3.0.0 and later read schema 3 or later.\n{MIGRATION_HINT}\n"),
            (bare, f"jccs: error: {bare}: {BARE_C_F4}\n{MIGRATION_HINT}\n"),
        ]
        for preset, expected in cases:
            root: Path = Path(directory) / f"project_{preset.stem}"
            (root / ".git").mkdir(parents=True)
            code, _, err = run_main(["init", "-y", "--preset", str(preset), "--no-gitignore"], root)
            Assertion.eq((code, err), (int(ExitCode.CONFIG), expected), f"preset {preset.name}")
            Assertion(not (root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).exists(), f"preset {preset.name}: config written")
        good: Path = presets / "good.ini"
        good.write_text("[preset]\nname = good\ndescription = Good.\nschema = 2\n\n[rulesets]\nc = linux\n", encoding="utf-8")
        root = Path(directory) / "project_good"
        (root / ".git").mkdir(parents=True)
        code, _, err = run_main(["init", "-y", "--preset", str(good), "--no-gitignore"], root)
        written: str = (root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).read_text(encoding="utf-8") if code == int(ExitCode.OK) else ""
        Assertion(re.search(r"^\[rulesets\]\n(#.*\n)*c = linux$", written, re.MULTILINE) is not None, f"schema 2 preset: {err!r}")


def _legacy_project(directory: Path, config: str) -> Path:
    """
        A project of JCCS 3.1.0: its config file is `.JCCS/.jccs.ini`.

        Parameters
        ----------
        directory : Path
            Project root (created).
        config : str
            Content of `.JCCS/.jccs.ini`.

        Returns
        ----------
        Path
            The legacy config file.
    """
    root: Path = _project(directory, config)
    legacy: Path = root / PROJECT_DIRECTORY_NAME / LEGACY_CONFIG_FILE_NAME
    (root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).rename(legacy)
    legacy.chmod(0o640)
    return legacy


def JT_migration_legacy_config_renamed() -> None:
    """
        Every command renames `.JCCS/.jccs.ini` to `.JCCS/jccs.ini` before it loads the configuration, with a notice on
        stderr (once): same bytes, same mode, no schema upgrade (a schema 2 file is renamed, then refused).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "[jccs]\nversion = 3\nfail_on = major\n"
    with tempfile.TemporaryDirectory() as directory:
        for command in (["check", "--no-log"], ["rule", "--list"], ["doctor", "--json"], ["explain", "C-F4"], ["init"]):
            legacy: Path = _legacy_project(Path(directory) / command[0], text)
            current: Path = legacy.with_name(CONFIG_FILE_NAME)
            _, _, err = run_main(command, legacy.parent.parent)
            Assertion.eq((legacy.exists(), current.is_file()), (False, True), f"{command[0]}: not renamed")
            Assertion.eq((current.read_text(encoding="utf-8"), current.stat().st_mode & 0o777), (text, 0o640), f"{command[0]}: content or mode")
            Assertion(f"jccs: notice: renamed {legacy} to {CONFIG_FILE_NAME} (JCCS 3.2.0); commit the rename." in err, f"{command[0]}: notice {err!r}")
        root: Path = Path(directory) / "check"
        Assertion.eq((run_main(["check", "--no-log"], root)[0], "notice" in run_main(["check", "--no-log"], root)[2]), (int(ExitCode.OK), False), "second run (config applied)")
        old: str = "[jccs]\nversion = 2\n"
        legacy = _legacy_project(Path(directory) / "schema2", old)
        code, _, err = run_main(["check", "--no-log"], legacy.parent.parent)
        Assertion.eq((code, legacy.with_name(CONFIG_FILE_NAME).read_text(encoding="utf-8")), (int(ExitCode.CONFIG), old), "schema 2: renamed, not upgraded")
        Assertion("configuration schema 2 is from JCCS 2.x" in err, f"schema 2: {err!r}")


def JT_migration_legacy_config_conflicts() -> None:
    """
        `--config .JCCS/.jccs.ini` reads the renamed file; with both names present every command stops with exit 3
        and leaves both files; a directory without `.jccs.ini` is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        legacy: Path = _legacy_project(Path(directory) / "config", "[jccs]\nversion = 3\nfail_on = major\n")
        root: Path = legacy.parent.parent
        Assertion.eq(run_main(["check", "--no-log", "-s", "--config", str(legacy)], root)[0], int(ExitCode.OK), "--config renamed now")
        Assertion.eq(run_main(["check", "--no-log", "-s", "--config", f"{PROJECT_DIRECTORY_NAME}/{LEGACY_CONFIG_FILE_NAME}"], root)[0], int(ExitCode.OK), "--config renamed before")
        both: Path = _legacy_project(Path(directory) / "both", "[jccs]\nversion = 3\n")
        both.with_name(CONFIG_FILE_NAME).write_text("[jccs]\nversion = 3\n# new\n", encoding="utf-8")
        for command in (["check", "--no-log"], ["rule", "--list"]):
            code, _, err = run_main(command, both.parent.parent)
            Assertion.eq(code, int(ExitCode.CONFIG), f"{command[0]}: both names")
            Assertion(f"Both {LEGACY_CONFIG_FILE_NAME} and {CONFIG_FILE_NAME} exist" in err and f"delete {LEGACY_CONFIG_FILE_NAME}" in err, f"{command[0]}: {err!r}")
        Assertion.eq((both.is_file(), both.with_name(CONFIG_FILE_NAME).read_text(encoding="utf-8").endswith("# new\n")), (True, True), "both files kept")
        take_renamed_configs()
        Assertion.eq((rename_legacy_config(None), rename_legacy_config(root), rename_legacy_config(Path(directory) / "missing")), (None, None, None), "nothing to rename")
        Assertion.eq(take_renamed_configs(), [], "nothing recorded")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the refusals of JCCS 2.x configurations, presets and rule IDs (plan 22, section 8).
JTT_JCCS_APPLICATION_Migration: JarTest = JarTest()
JTT_JCCS_APPLICATION_Migration.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Migration.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Migration))
