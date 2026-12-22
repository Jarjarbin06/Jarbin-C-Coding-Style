import io
import os
import stat
import subprocess
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.application import main
from sources.cli.completion import generate_completion
from sources.constants import ROOT_COMMAND
from sources.enums import ExitCode, Shell
from sources.services import Services
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.APPLICATION.addon_fixtures import fake_with_presets, run_with_addons
from tests.JT.helpers import suite_exit_code


# A global preset used by the tests.
TEAM_PRESET: str = "[preset]\nname = team\ndescription = Team rules.\n\n[jccs]\n# Majors fail.\nfail_on = major\n\n[rule:C-F4]\nseverity = minor\n"


class TerminalStream(io.StringIO):
    """
        In-memory stream that claims to be a terminal (wizard).
        (io.StringIO -> TerminalStream)
    """

    def isatty(self) -> bool:
        """
            Always a terminal.

            Returns
            ----------
            bool
                True.
        """
        return True


def _git_env(home: Path) -> dict[str, str]:
    """
        Environment of the git commands of a test: the process environment without any GIT_* variable, a temporary
        HOME and no global or system configuration, so that no setting, template or hook of the machine applies.

        Parameters
        ----------
        home : Path
            Temporary HOME.

        Returns
        ----------
        dict[str, str]
            The environment.
    """
    env: dict[str, str] = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update({"HOME": str(home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
    return env


def _sandbox(directory: Path, git: bool = True) -> tuple[Path, dict[str, str]]:
    """
        A temporary HOME, a zsh login shell, a global directory with the team preset, and a project (a git work
        tree unless `git` is False).

        Parameters
        ----------
        directory : Path
            Temporary directory.
        git : bool
            Whether the project is a git work tree.

        Returns
        ----------
        tuple[Path, dict[str, str]]
            The project root and the environment of the runs.
    """
    home: Path = directory / "home"
    home.mkdir()
    root: Path = directory / "project"
    root.mkdir()
    if git:
        subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True, env=_git_env(home))
    presets: Path = directory / "global" / "presets"
    presets.mkdir(parents=True)
    (presets / "team.ini").write_text(TEAM_PRESET, encoding="utf-8")
    env: dict[str, str] = {"HOME": str(home), "SHELL": "/bin/zsh", "JCCS_GLOBAL_DIR": str(directory / "global"), "PATH": os.environ.get("PATH", "")}
    return root.resolve(), env


def _run(argv: list[str], cwd: Path, env: dict[str, str], answers: str | None = None) -> tuple[int, str, str]:
    """
        Run the entry point with an environment and in-memory streams.

        Parameters
        ----------
        argv : list[str]
            Command-line arguments.
        cwd : Path
            Working directory.
        env : dict[str, str]
            Environment variables.
        answers : str | None
            Lines typed on a terminal (stdin and stdout are then terminals), or None for no terminal.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    stdin: io.StringIO = io.StringIO() if answers is None else TerminalStream(answers)
    out: io.StringIO = io.StringIO() if answers is None else TerminalStream()
    err: io.StringIO = io.StringIO()
    code: int = main(argv, Services(stdin, out, err, env, cwd, addon_candidates=()))
    return code, out.getvalue(), err.getvalue()


def _tree(*folders: Path) -> list[tuple[str, bytes]]:
    """
        Every file and directory under some folders with its content, for the no-write checks.

        Parameters
        ----------
        *folders : Path
            The folders.

        Returns
        ----------
        list[tuple[str, bytes]]
            (path, content) pairs, sorted (b"" for directories).
    """
    return sorted((str(path), path.read_bytes() if path.is_file() else b"") for folder in folders if folder.exists() for path in folder.rglob("*"))


def JT_init_creates_and_is_idempotent() -> None:
    """
        `init -y` creates `.JCCS/` (configuration of the built-in defaults, rules folder, `.gitignore`) and the root
        `.gitignore` lines, prints each step and the next steps; a second run keeps everything; `--dry-run` prints
        the same steps and writes nothing, inside or outside the project.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _sandbox(Path(directory))
        before = _tree(Path(directory))
        code, out, _ = _run(["init", "--hooks", "git", "--install-completion", "--install-prompt", "--dry-run"], root, env)
        Assertion.eq(code, 0, "dry run exit")
        Assertion(out.startswith("jccs init: dry run, nothing is written.\ncreate    .JCCS/\n"), out)
        for line in ("create    .JCCS/jccs.ini                   preset epitech", "create    .git/hooks/pre-commit", "create    ~/.zfunc/_jccs", "print     ~/.zshrc"):
            Assertion(line in out, f"dry run line {line!r}: {out}")
        Assertion.eq(_tree(Path(directory)), before, "dry run writes nothing (project, HOME, global)")
        code, out, _ = _run(["init", "-y"], root, env)
        Assertion.eq(code, 0, "init exit")
        Assertion("created   .JCCS/jccs.ini" in out and "created   .gitignore" in out and "Next steps:\n  Check the project: jccs check" in out, out)
        Assertion((root / ".JCCS" / "rules").is_dir() and (root / ".JCCS" / ".gitignore").is_file(), ".JCCS content")
        Assertion.eq((root / ".gitignore").read_text(encoding="utf-8"), "# JCCS local state (jccs init)\n.JCCS/cache/\n.JCCS/logs/\n.JCCS/status\n", "root .gitignore")
        Assertion(not (root / ".git" / "hooks" / "pre-commit").exists(), "no hook by default")
        snapshot = _tree(root)
        code, out, _ = _run(["init", "-y"], root, env)
        Assertion(code == 0 and "kept      .JCCS/jccs.ini" in out and "kept      .gitignore" in out, f"second run: {out}")
        Assertion.eq(_tree(root), snapshot, "second run changes nothing")


def JT_init_presets_and_existing_config() -> None:
    """
        `--preset` renders a preset into `jccs.ini`; an untouched generated file is replaced without `--force`
        (SETUP-29); an edited file is kept without `--preset` and refused with it (I1, exit 2); `--force` backs it
        up (`.bak`, then `.bak.1`) and replaces it (I5 in dry run); `--preset none` gives the built-in defaults; an
        unknown preset is exit 2 and an invalid one exit 3 (I8); `--list-presets` lists them.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _sandbox(Path(directory))
        _run(["check", "-s", "--no-history"], root, env)
        config: Path = root / ".JCCS" / "jccs.ini"
        code, out, _ = _run(["init", "-y", "--preset", "team"], root, env)
        Assertion("created   .gitignore                       .JCCS/cache/, .JCCS/logs/, .JCCS/status" in out, f"root lines on a project made by check: {out}")
        Assertion(code == 0 and "replaced  .JCCS/jccs.ini                   preset team (the generated file was never edited)" in out, f"untouched: {out}")
        text: str = config.read_text(encoding="utf-8")
        Assertion("# Preset: team (jccs init --preset team)." in text and "# Majors fail.\nfail_on = major" in text and "[rule:C-F4]\nseverity = minor" in text, "rendered preset")
        Assertion(not list((root / ".JCCS").glob("*.bak*")), "no backup of an untouched file")
        code, out, _ = _run(["init", "-y"], root, env)
        Assertion(code == 0 and "kept      .JCCS/jccs.ini                   preset team" in out, f"untouched preset file keeps its preset: {out}")
        text += "# edited\n"
        config.write_text(text, encoding="utf-8")
        code, out, _ = _run(["init", "-y"], root, env)
        Assertion(code == 0 and "kept      .JCCS/jccs.ini                   already set up" in out, f"edited kept: {out}")
        code, _, err = _run(["init", "-y", "--preset", "none"], root, env)
        Assertion(code == int(ExitCode.USAGE) and "already set up" in err and "--force" in err, f"I1: {err}")
        code, out, _ = _run(["init", "-y", "--preset", "none", "--force", "--dry-run"], root, env)
        Assertion(code == 0 and "backup    .JCCS/jccs.ini                   -> .JCCS/jccs.ini.bak" in out and config.read_text(encoding="utf-8") == text, f"I5: {out}")
        code, out, _ = _run(["init", "-y", "--preset", "none", "--force"], root, env)
        Assertion(code == 0 and "backed up .JCCS/jccs.ini" in out and "replaced  .JCCS/jccs.ini                   built-in defaults" in out, out)
        Assertion.eq((root / ".JCCS" / "jccs.ini.bak").read_text(encoding="utf-8"), text, "backup content")
        Assertion("# Preset:" not in config.read_text(encoding="utf-8"), "defaults written")
        code, out, _ = _run(["init", "-y", "--preset", "team"], root, env)
        Assertion("replaced  .JCCS/jccs.ini                   preset team (the generated file was never edited)" in out, f"untouched defaults replaced: {out}")
        config.write_text(config.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8")
        _run(["init", "-y", "--preset", "team", "--force"], root, env)
        Assertion((root / ".JCCS" / "jccs.ini.bak.1").is_file(), "second backup numbered")
        code, _, err = _run(["init", "-y", "--preset", "tem"], root, env)
        Assertion(code == int(ExitCode.USAGE) and "Unknown preset 'tem'" in err and "'team'" in err, f"unknown preset before the edited refusal: {err}")
        (Path(directory) / "global" / "presets" / "bad.ini").write_text("[preset]\nname = bad\ndescription = Bad.\n\n[rules]\ndisable = C-ZZ9\n", encoding="utf-8")
        snapshot = _tree(root)
        code, _, err = _run(["init", "-y", "--preset", "bad", "--force"], root, env)
        Assertion(code == int(ExitCode.CONFIG) and f"{Path(directory) / 'global' / 'presets' / 'bad.ini'}: Unknown rule selector 'C-ZZ9'." in err, f"invalid preset: {err}")
        Assertion.eq(_tree(root), snapshot, "invalid preset writes nothing")
        code, out, _ = _run(["init", "--list-presets"], root, env)
        Assertion(code == 0 and "  epitech  built-in  " in out and "  team     global    Team rules." in out and "none: the built-in defaults." in out, out)
        groups: list[str] = [line for line in out.splitlines() if line and not line.startswith(" ") and ":" in line and not line.startswith(("Presets", "none", "Write"))]
        Assertion.eq(groups, ["c=epitech: Epitech C Coding Style", "c=gnu: GNU Coding Standards", "c=linux: Linux kernel coding style"], f"presets grouped by ruleset: {out}")
        Assertion(out.index("c=linux: Linux kernel coding style\n  linux    built-in  ") > 0 and "\nDefault rulesets\n" in out and "\nInvalid\n  bad " not in out, f"groups: {out}")
        Assertion("  strict " not in out and "  relaxed " not in out, f"removed presets listed: {out}")
        Assertion.eq(_run(["init", "--list-presets", "-y"], root, env)[0], int(ExitCode.USAGE), "list-presets is alone")
        Assertion.eq(_run(["init", "--hooks", "svn"], root, env)[0], int(ExitCode.USAGE), "I8 hooks")


def JT_init_git_hook() -> None:
    """
        `--hooks git` writes an executable hook at the path git gives, with a `cd` into the JCCS root when it is a
        subdirectory; a JCCS hook is kept or replaced; a foreign hook is refused without `--force` (I3, exit 4,
        nothing written) and backed up with it; outside a work tree it is exit 4 (I2).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _sandbox(Path(directory))
        hook: Path = root / ".git" / "hooks" / "pre-commit"
        code, out, _ = _run(["init", "-y", "--hooks", "git"], root, env)
        Assertion(code == 0 and "created   .git/hooks/pre-commit" in out, out)
        Assertion(stat.S_IMODE(hook.stat().st_mode) & 0o111 and "# jccs-hook: 1" in hook.read_text(encoding="utf-8"), "executable hook")
        Assertion("kept      .git/hooks/pre-commit" in _run(["init", "-y", "--hooks", "git"], root, env)[1], "hook kept")
        hook.write_text("#!/bin/sh\nnpx lint-staged\n", encoding="utf-8")
        snapshot = _tree(root)
        code, _, err = _run(["init", "-y", "--hooks", "git"], root, env)
        Assertion(code == int(ExitCode.ENVIRONMENT) and "did not write" in err, f"I3: {err}")
        Assertion.eq(_tree(root), snapshot, "I3 writes nothing")
        code, out, _ = _run(["init", "-y", "--hooks", "git", "--force"], root, env)
        Assertion(code == 0 and "backed up .git/hooks/pre-commit" in out and (hook.parent / "pre-commit.bak").read_text(encoding="utf-8") == "#!/bin/sh\nnpx lint-staged\n", out)
        firmware: Path = root / "firmware"
        firmware.mkdir()
        code, out, err = _run(["init", "-y", "--hooks", "git", "--force"], firmware, env)
        Assertion(code == 0 and "cd -- firmware || exit 1" not in hook.read_text(encoding="utf-8") and "cd -- 'firmware' || exit 1" in hook.read_text(encoding="utf-8"), f"subdirectory: {out}{err}")
        Assertion("../.git/hooks/pre-commit" in out, f"hook path relative to the root: {out}")
        Assertion("jccs: warning: a parent directory is already a JCCS project" in err, f"I15: {err}")
    with tempfile.TemporaryDirectory() as directory:
        root, env = _sandbox(Path(directory), git=False)
        code, _, err = _run(["init", "-y", "--hooks", "git"], root, env)
        Assertion(code == int(ExitCode.ENVIRONMENT) and "needs a git work tree" in err and not (root / ".JCCS").exists(), f"I2: {err}")
        code, out, err = _run(["init", "-y", "--hooks", "pre-commit"], root, env)
        Assertion(code == 0 and "jccs: warning:" in err and "created   .pre-commit-config.yaml" in out, f"I14: {out}{err}")
        Assertion("kept      .gitignore                       not a git work tree" in out, "root .gitignore outside a work tree")


def JT_init_pre_commit() -> None:
    """
        `--hooks pre-commit` creates or edits `.pre-commit-config.yaml`, prints `pre-commit install` as a next step,
        keeps an existing entry, and refuses a layout it cannot edit (exit 4, the block in the hint).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _sandbox(Path(directory))
        (root / ".pre-commit-config.yaml").write_text("repos:\n- repo: local\n  hooks:\n  - id: lint\n", encoding="utf-8")
        code, out, _ = _run(["init", "-y", "--hooks", "pre-commit"], root, env)
        Assertion(code == 0 and "inserted  .pre-commit-config.yaml" in out and "Run pre-commit install" in out, out)
        Assertion("- id: jccs-check" in (root / ".pre-commit-config.yaml").read_text(encoding="utf-8"), "entry added")
        Assertion("kept      .pre-commit-config.yaml" in _run(["init", "-y", "--hooks", "pre-commit"], root, env)[1], "entry kept")
        (root / ".pre-commit-config.yaml").write_text("repos: []\n", encoding="utf-8")
        code, _, err = _run(["init", "-y", "--hooks", "pre-commit"], root, env)
        Assertion(code == int(ExitCode.ENVIRONMENT) and "flow style" in err and "id: jccs-check" in err, f"refusal: {err}")


def JT_init_completion_and_prompt() -> None:
    """
        `--install-completion` writes the script of `$SHELL` at its user path and prints the rc line; it keeps a current
        file, replaces a JCCS file, refuses a foreign one without `--force`, does nothing when the rc file loads the
        completion at start-up, and is exit 4 for an unsupported shell (I9); `--install-prompt` prints instructions, or the
        list of shells for an unsupported one (I10).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _sandbox(Path(directory))
        target: Path = Path(env["HOME"]) / ".zfunc" / "_jccs"
        code, out, _ = _run(["init", "-y", "--install-completion"], root, env)
        Assertion(code == 0 and "created   ~/.zfunc/_jccs" in out and "~/.zshrc: add fpath=(~/.zfunc $fpath) before compinit" in out, out)
        Assertion.eq(target.read_text(encoding="utf-8"), generate_completion(ROOT_COMMAND, Shell.ZSH), "script")
        Assertion("kept      ~/.zfunc/_jccs" in _run(["init", "-y", "--install-completion"], root, env)[1], "current file kept")
        target.write_text(generate_completion(ROOT_COMMAND, Shell.ZSH).replace("init", "xnit"), encoding="utf-8")
        Assertion("replaced  ~/.zfunc/_jccs" in _run(["init", "-y", "--install-completion"], root, env)[1], "stale JCCS file replaced")
        target.write_text("#compdef jccs\n# hand-written\n", encoding="utf-8")
        code, _, err = _run(["init", "-y", "--install-completion"], root, env)
        Assertion(code == int(ExitCode.ENVIRONMENT) and "not generated by jccs" in err, f"foreign: {err}")
        Assertion("backed up ~/.zfunc/_jccs" in _run(["init", "-y", "--install-completion", "--force"], root, env)[1], "foreign replaced with --force")
        (Path(env["HOME"]) / ".zshrc").write_text("fpath=(~/.zfunc $fpath)\nsource <(jccs --completion zsh)\nsource ~/.jccs-prompt.zsh\n", encoding="utf-8")
        code, out, _ = _run(["init", "-y", "--install-completion", "--install-prompt"], root, env)
        Assertion("kept      ~/.zshrc                         loads jccs --completion zsh at start-up" in out and "already loads the JCCS prompt segment" in out, out)
        Assertion("after a JCCS update, refresh it with jccs prompt --shell zsh > ~/.jccs-prompt.zsh (the file ~/.zshrc sources)" in out, f"refresh hint: {out}")
        code, _, err = _run(["init", "--dry-run", "--hooks", "none"], root, env, "\n\n")
        Assertion(code == 0 and "prompt?" not in err and "completion" not in err, f"no question for what the rc file already loads: {err}")
        code, out, _ = _run(["init", "-y", "--install-prompt"], root, {**env, "HOME": str(Path(directory) / "other"), "SHELL": "/bin/bash"})
        Assertion(code == 0 and "jccs prompt --shell bash > ~/.jccs-prompt.bash" in out, f"bash prompt: {out}")
        code, _, err = _run(["init", "-y", "--install-completion"], root, {**env, "SHELL": "/bin/tcsh"})
        Assertion(code == int(ExitCode.ENVIRONMENT) and "SHELL=/bin/tcsh" in err, f"I9: {err}")
        code, out, _ = _run(["init", "-y", "--install-prompt"], root, {**env, "SHELL": "/bin/tcsh"})
        Assertion(code == 0 and "<bash|zsh|fish|p10k>" in out, f"I10: {out}")


def JT_init_wizard() -> None:
    """
        With terminals and without `-y` the wizard asks the preset, the hook, the completion and the prompt on
        stderr (I6), accepts prefixes and defaults, skips the questions answered by flags (I12), stops after three
        invalid answers (exit 2) or at the end of input (I13, exit 130), writing nothing; without a terminal it acts
        as `-y` (I7); `--gitignore` with `--no-gitignore` is exit 2 (I4).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _sandbox(Path(directory))
        code, out, err = _run(["init", "--dry-run"], root, env, "t\ng\n\ny\n\n")
        Assertion.eq(code, 0, f"wizard exit: {err}")
        for question in ("Preset (none, epitech, gnu, linux, team) [epitech]: ", "Git hook (none, git, pre-commit) [none]: ", "Install the zsh completion in ~/.zfunc/_jccs? [y/N]: ", "Show how to add JCCS to the zsh prompt? [y/N]: "):
            Assertion(question in err, f"question {question!r}: {err}")
        Assertion("Presets:\nc=epitech: Epitech C Coding Style\n  epitech: " in err and "\nc=linux: Linux kernel coding style\n  linux: " in err and "\nDefault rulesets\n  team: Team rules.\n" in err, f"wizard groups: {err}")
        Assertion("preset team" in out and "create    .git/hooks/pre-commit" in out and "~/.zfunc/_jccs" not in out and "jccs prompt --shell zsh" in out, f"answers: {out}")
        code, _, err = _run(["init", "--dry-run", "--preset", "none", "--hooks", "none", "--install-completion", "--install-prompt", "--install-update-notice"],
                            root, env, "")
        Assertion(code == 0 and "?" not in err, f"I12 no question: {err}")
        snapshot = _tree(Path(directory))
        code, _, err = _run(["init"], root, env, "x\ny\nz\n")
        Assertion(code == int(ExitCode.USAGE) and err.count("Please answer one of") == 3, f"three invalid answers: {err}")
        code, _, err = _run(["init"], root, env, "team\n")
        Assertion(code == int(ExitCode.INTERRUPTED) and "interrupted" in err, f"I13: {err}")
        Assertion.eq(_tree(Path(directory)), snapshot, "stopped wizard writes nothing")
        code, out, err = _run(["init", "--dry-run"], root, env)
        Assertion(code == 0 and err == "" and "preset epitech" in out, f"I7: {err}")
        Assertion.eq(_run(["init", "--gitignore", "--no-gitignore"], root, env)[0], int(ExitCode.USAGE), "I4")
        Assertion.eq(_run(["init", "-r", "missing"], root, env)[0], int(ExitCode.USAGE), "-r not a directory")
        code, out, _ = _run(["init", "-y", "--no-gitignore"], root, env)
        Assertion(code == 0 and ".gitignore  " not in out.replace(".JCCS/.gitignore", "") and not (root / ".gitignore").exists(), f"--no-gitignore: {out}")


def JT_init_addon_presets() -> None:
    """
        Presets of the installed addons are listed after the vanilla ones (`--list-presets` with the source
        `addon:<name>`, the wizard choices), named `<addon>:<preset>` (plan 18, section 11.7); writing one adds its
        addon and the addons it requires to `[addons] enable`, its `[addon:<name>]` section, a commented block for
        the other addons, and is kept as untouched by a second run; `--no-addons` hides them.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory, addon_sandbox() as sandbox:
        root, env = _sandbox(Path(directory))
        candidates = sandbox.candidates(fake_with_presets(sandbox, "demo"), sandbox.minimal("base"))
        code, out, _ = run_with_addons(["init", "--list-presets"], root, env, candidates)
        Assertion.eq(code, 0, "list exit code")
        lines: list[str] = out.splitlines()
        start: int = lines.index("Addon demo")
        Assertion.eq(lines[start + 1:start + 5], [
            "  demo:relaxed  addon:demo  The demo rules with the default settings.",
            "                            built on: epitech",
            "  demo:strict   addon:demo  Every demo rule, no tolerance.",
            "none: the built-in defaults.",
        ], "addon group last")
        Assertion("  team          global      Team rules." in lines, f"vanilla rows widened: {lines}")
        code, out, err = run_with_addons(["init", "--preset", "demo:strict", "-y", "--no-gitignore"], root, env, candidates)
        Assertion.eq(code, 0, f"init: {err}")
        text: str = (root / ".JCCS" / "jccs.ini").read_text(encoding="utf-8")
        Assertion("# Preset: demo:strict (jccs init --preset demo:strict).\n" in text and "\n[addons]\n" in text and "\nenable = demo\n" in text, "enable")
        Assertion(text.endswith("\n[addon:demo]\n# Short lines.\nwidth = 60\n"), f"addon section: {text[-200:]!r}")
        code, out, _ = run_with_addons(["init", "-y", "--no-gitignore", "--dry-run"], root, env, candidates)
        Assertion("keep      .JCCS/jccs.ini                   preset demo:strict" in out, f"untouched: {out}")
        Assertion.eq(run_with_addons(["check", "--format", "json"], root, env, candidates)[0], 0, "the written configuration checks")
        code, _, err = run_with_addons(["--no-addons", "init", "--preset", "demo:strict", "-y", "--force"], root, env, candidates)
        Assertion(code == int(ExitCode.USAGE) and "Unknown preset 'demo:strict'" in err, f"--no-addons: {err}")
    with tempfile.TemporaryDirectory() as directory, addon_sandbox() as sandbox:
        root, env = _sandbox(Path(directory))
        relaxed: Path = fake_with_presets(sandbox, "demo", presets={"relaxed": "[preset]\nname = relaxed\ndescription = Demo.\nschema = 2\n"})
        candidates = sandbox.candidates(relaxed, sandbox.minimal("base"))
        manifest: Path = next(relaxed.glob("*/addon.py"))
        manifest.write_text(manifest.read_text(encoding="utf-8").replace("    rulesets=", "    requires=(\"base\",),\n    rulesets=", 1), encoding="utf-8")
        code, _, err = run_with_addons(["init", "--preset", "demo:relaxed", "-y", "--no-gitignore"], root, env, candidates)
        Assertion.eq(code, 0, f"requires: {err}")
        text = (root / ".JCCS" / "jccs.ini").read_text(encoding="utf-8")
        Assertion("\nenable = demo, base\n" in text, "requires chain enabled")
        Assertion(text.endswith("\n# [addon:demo]\n# Longest line.\n# width = 80\n\n# [addon:base]\n# (no settings)\n"), f"commented blocks: {text[-200:]!r}")


def JT_init_update_notice() -> None:
    """
        `--install-update-notice` alone writes the block of the login shell and stores `notice = shell`, with nothing
        else set up; `--dry-run` writes nothing; `--remove-update-notice` removes it and stores `notice = output`; the
        two flags are refused together (exit 2); the wizard asks the question, with the current choice as default.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _sandbox(Path(directory))
        zshrc: Path = Path(env["HOME"]) / ".zshrc"
        code, out, _ = _run(["init", "--install-update-notice", "--dry-run"], root, env)
        Assertion(code == 0 and "would change" in out and not zshrc.exists(), f"dry run: {out}")
        code, out, _ = _run(["init", "--install-update-notice"], root, env)
        Assertion(code == 0 and f"update notice added to {zshrc}" in out and "# >>> jccs update notice >>>" in zshrc.read_text(encoding="utf-8"), out)
        Assertion(not (root / ".JCCS").exists(), "the flag alone set up the project")
        config: Path = Path(env["JCCS_GLOBAL_DIR"]) / "config.ini"
        Assertion("notice = shell" in config.read_text(encoding="utf-8"), "choice stored")
        code, out, _ = _run(["init", "--remove-update-notice"], root, env)
        Assertion(code == 0 and "update notice removed from" in out and "jccs update notice" not in zshrc.read_text(encoding="utf-8"), out)
        Assertion("notice = output" in config.read_text(encoding="utf-8"), "removal stored")
        Assertion.eq(_run(["init", "--install-update-notice", "--remove-update-notice"], root, env)[0], int(ExitCode.USAGE), "both flags")
        code, _, err = _run(["init", "--dry-run", "--hooks", "none", "--preset", "none"], root, env, "\n\n\n")
        Assertion(code == 0 and "Show update notices in new terminals? [y/N]" in err, f"wizard question, default of the current choice: {err}")


def JT_init_addon_presets_wizard() -> None:
    """
        The wizard offers the addon presets after the vanilla ones, in their own group.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory, addon_sandbox() as sandbox:
        root, env = _sandbox(Path(directory))
        candidates = sandbox.candidates(fake_with_presets(sandbox, "demo"))
        out: io.StringIO = TerminalStream()
        err: io.StringIO = io.StringIO()
        code: int = main(["init", "--dry-run"], Services(TerminalStream("demo:strict\n\nn\nn\nn\n"), out, err, env, root, addon_candidates=candidates))
        Assertion.eq(code, 0, f"wizard: {err.getvalue()}")
        Assertion("Preset (none, epitech, gnu, linux, team, demo:relaxed, demo:strict) [epitech]: " in err.getvalue(), f"choices: {err.getvalue()}")
        Assertion("\nDefault rulesets\n  team: Team rules.\nAddon demo\n  demo:relaxed: " in err.getvalue(), "groups")
        Assertion("preset demo:strict" in out.getvalue(), f"answer: {out.getvalue()}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `jccs init` (sources/subcommands/init/, sources/setup/).
JTT_JCCS_APPLICATION_Init: JarTest = JarTest()
JTT_JCCS_APPLICATION_Init.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Init.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Init))
