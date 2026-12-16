import json
import os
import shutil
import sqlite3
import stat
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any

from sources.cli.completion import CompletionAddons, generate_completion
from sources.configs.project import ProjectConfig, ensure_project_directory, load_global_config, load_project_config
from sources.constants import (
    ADDONS_HEADER,
    CACHE_FILE_NAME,
    CACHE_WARNING_SIZE,
    COMPLETION_HEADER,
    COMPLETION_LOADER,
    CONFIG_FILE_NAME,
    DIRECTORY_PRIVATE_MODE,
    DISTRIBUTION_NAME,
    DOCTOR_HTTP_TIMEOUT,
    GLOBAL_CONFIG_FILE_NAME,
    HISTORY_FILE_NAME,
    HOOK_MARKER,
    INSTALL_ROOT,
    PIPX_BIN_DIR_VARIABLE,
    PIPX_DEFAULT_BIN_DIR,
    PIPX_DEFAULT_HOME,
    PIPX_HOME_VARIABLE,
    PROGRAM_NAME,
    PRE_COMMIT_ENTRY,
    PRE_COMMIT_FILE,
    PROGRAM_VERSION,
    PROJECT_DIRECTORY_NAME,
    PROJECT_GITIGNORE,
    PROMPT_LOADER,
    ROOT_COMMAND,
    SNAPSHOT_DIRECTORY_NAME,
)
from sources.enums import DoctorGroup, DoctorStatus, Shell
from sources.errors.base import JccsError, error_message
from sources.services import Services
from sources.setup.environment import builtin_rules_status, dependency_status, python_status
from sources.setup.repairs import make_private, move_aside, regenerate_completion
from sources.setup.shells import completion_candidates, login_shell, rc_mentions


# Line of the zsh completion scripts of JCCS 2.1.0 and earlier, which breaks file name completion.
OLD_ZSH_LINE: str = "emulate -L zsh"

# Exit code of `git check-ignore -q` for a path that is not ignored (0: ignored, other codes: git failed).
GIT_NOT_IGNORED: int = 1

# Seconds before a git probe of `doctor` (hook path, check-ignore) is stopped.
GIT_PROBE_TIMEOUT: float = 2.0

# Bytes in one mebibyte, for sizes shown to the user.
MEBIBYTE: int = 1024 * 1024

# Longest import time of an addon manifest before `addons.<name>.startup` warns, in seconds (plan 18, section 11.4).
ADDON_STARTUP_LIMIT: float = 0.050

# Milliseconds in one second, for the import times shown to the user.
MILLISECONDS: int = 1000


@dataclass(frozen=True, slots=True)
class Repair:
    """
        What `doctor --fix` does for one result (plan 16, section 4.7).
        (dataclass)

        Attributes
        ----------
        action : str
            Description shown before the confirmation (`regenerate ~/.zfunc/_jccs`).
        apply : Callable[[], None]
            Performs the repair; raises OSError or JccsError on failure.
    """

    action: str
    apply: Callable[[], None]


@dataclass(frozen=True, slots=True)
class CheckResult:
    """
        Result of one `jccs doctor` check (plan 16, section 4.2).
        (dataclass)

        Attributes
        ----------
        id : str
            Check ID (`shell.completion.zsh`).
        group : DoctorGroup
            Its group.
        status : DoctorStatus
            ok, warning, error or skipped.
        message : str
            One-line message.
        hint : str
            How to fix it, or "".
        details : dict[str, Any]
            Free details (paths, counts), for the JSON output.
        repair : Repair | None
            What `--fix` does, or None when it cannot repair it.
    """

    id: str
    group: DoctorGroup
    status: DoctorStatus
    message: str
    hint: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    repair: Repair | None = None

    @property
    def fixable(self) -> bool:
        """
            Whether `--fix` repairs this result: a repair exists and the result is a warning or an error.

            Returns
            ----------
            bool
                True when repairable.
        """
        return self.repair is not None and self.status in (DoctorStatus.WARNING, DoctorStatus.ERROR)


@dataclass(frozen=True, slots=True)
class DoctorContext:
    """
        What the checks look at.
        (dataclass)

        Attributes
        ----------
        services : Services
            Process seams (environment, working directory).
        root : Path | None
            Project root, or None outside a project.
        global_directory : Path | None
            Global directory, or None without HOME and JCCS_GLOBAL_DIR.
        offline : bool
            Whether the network check is skipped.
        git_work_tree : bool
            Whether the project is inside a git work tree.
    """

    services: Services
    root: Path | None
    global_directory: Path | None
    offline: bool
    git_work_tree: bool


def _result(check_id: str, status: DoctorStatus, message: str, hint: str = "", repair: Repair | None = None, **details: Any) -> CheckResult:
    """
        Build a result; the group is the first part of the ID.

        Parameters
        ----------
        check_id : str
            Check ID.
        status : DoctorStatus
            Status.
        message : str
            Message.
        hint : str
            Fix hint.
        repair : Repair | None
            Repair.
        **details : Any
            Details of the JSON output.

        Returns
        ----------
        CheckResult
            The result.
    """
    return CheckResult(check_id, DoctorGroup(check_id.split(".")[0]), status, message, hint, dict(details), repair)


def _home_text(path: Path, context: DoctorContext) -> str:
    """
        A path with the home directory written `~`.

        Parameters
        ----------
        path : Path
            The path.
        context : DoctorContext
            Context (HOME).

        Returns
        ----------
        str
            The path as shown.
    """
    home: str = context.services.env.get("HOME", "")
    text: str = str(path)
    return "~" + text[len(home):] if home and text.startswith(home.rstrip("/") + "/") else text


# ------------------------------------------------------------------ install


def _install_checks(context: DoctorContext) -> list[CheckResult]:
    """
        `install.*` checks: Python, dependencies, built-in rules, install method, PATH, update, optional UI.

        Parameters
        ----------
        context : DoctorContext
            Context.

        Returns
        ----------
        list[CheckResult]
            The results.
    """
    results: list[CheckResult] = []
    python_ok, python_text = python_status()
    results.append(_result("install.python", DoctorStatus.OK if python_ok else DoctorStatus.ERROR, python_text, "" if python_ok else "install Python 3.12 or newer"))
    dependencies = dependency_status()
    broken: list[str] = [f"{name}: {text}" for name, ok, text in dependencies if not ok]
    results.append(_result(
        "install.dependencies", DoctorStatus.ERROR if broken else DoctorStatus.OK,
        "; ".join(broken) if broken else f"{len(dependencies)} pinned packages", "reinstall JCCS with its installer" if broken else "",
    ))
    rules_ok, rules_text, _ = builtin_rules_status()
    results.append(_result("install.rules", DoctorStatus.OK if rules_ok else DoctorStatus.ERROR, rules_text, "" if rules_ok else "reinstall JCCS"))
    from sources.integrations.update.installers import detect_install
    from sources.utils.build_info import collect_build_info

    build = collect_build_info()
    target = detect_install(build.source, INSTALL_ROOT)
    method: str = target.method if target.installer is None else f"{target.method} ({target.installer})"
    results.append(_result(
        "install.method", DoctorStatus.WARNING if target.method == "unknown" else DoctorStatus.OK, method,
        "reinstall with pipx or from a git checkout" if target.method == "unknown" else "", method=target.method,
    ))
    results.append(_path_check(context))
    results.append(_launchers_check(context))
    pipx: CheckResult | None = _pipx_check(context)
    if pipx is not None:
        results.append(pipx)
    results.append(_update_check(context, target))
    try:
        textual: str = metadata.version("textual")
        results.append(_result("install.ui", DoctorStatus.OK, f"textual {textual} installed"))
    except metadata.PackageNotFoundError:
        results.append(_result("install.ui", DoctorStatus.OK, "not installed (optional, needed by jccs ui)"))
    return results


def _path_check(context: DoctorContext) -> CheckResult:
    """
        `install.path`: the `jccs` found first on PATH is the running one.

        Parameters
        ----------
        context : DoctorContext
            Context.

        Returns
        ----------
        CheckResult
            The result.
    """
    found: str | None = shutil.which(PROGRAM_NAME, path=context.services.env.get("PATH"))
    if found is None:
        return _result("install.path", DoctorStatus.WARNING, f"{PROGRAM_NAME} is not on PATH", "add the directory of the jccs command to PATH")
    running: Path = Path(sys.argv[0]).resolve()
    if running.name != PROGRAM_NAME or Path(found).resolve() == running:
        return _result("install.path", DoctorStatus.OK, found, path=found)
    return _result(
        "install.path", DoctorStatus.WARNING, f"another {PROGRAM_NAME} is first on PATH: {found}",
        f"put {running.parent} before {Path(found).parent} in PATH", path=found, running=str(running),
    )


def _launchers(context: DoctorContext) -> list[Path]:
    """
        Every `jccs` command on PATH, in PATH order, each file once (a directory listed twice, or two links to the
        same file, count once).

        Parameters
        ----------
        context : DoctorContext
            Context (PATH).

        Returns
        ----------
        list[Path]
            The commands, as found on PATH (not resolved).
    """
    found: list[Path] = []
    seen: set[Path] = set()
    for entry in context.services.env.get("PATH", "").split(os.pathsep):
        candidate: Path = Path(entry or ".") / PROGRAM_NAME
        if not candidate.is_file() or not os.access(candidate, os.X_OK):
            continue
        resolved: Path = candidate.resolve()
        if resolved not in seen:
            seen.add(resolved)
            found.append(candidate)
    return found


def _interpreter(command: Path) -> str | None:
    """
        Python interpreter a command script names on its `#!` line (`/usr/bin/python3`, `env python3`).

        Parameters
        ----------
        command : Path
            The script.

        Returns
        ----------
        str | None
            The interpreter as written, or None for a shell launcher, a binary or an unreadable file.
    """
    try:
        with command.open("rb") as stream:
            first: bytes = stream.readline(512)
    except OSError:
        return None
    if not first.startswith(b"#!"):
        return None
    words: list[str] = first[2:].decode("utf-8", "replace").split()
    if not words:
        return None
    if Path(words[0]).name == "env" and len(words) > 1:
        return " ".join(words[:2]) if "python" in words[1] else None
    return words[0] if "python" in Path(words[0]).name else None


def _launchers_check(context: DoctorContext) -> CheckResult:
    """
        `install.launchers` (IDEAS 8.3): only one `jccs` on PATH, and the first one runs the Python of this JCCS. A
        second copy (`pip install --user`, `make install-bin`) shadows the other or is shadowed by it, and each one
        has its own packages: `jccs ui` then finds no textual although it was installed for the other.

        Parameters
        ----------
        context : DoctorContext
            Context (PATH).

        Returns
        ----------
        CheckResult
            The result.
    """
    commands: list[Path] = _launchers(context)
    if not commands:
        return _result("install.launchers", DoctorStatus.SKIPPED, f"no {PROGRAM_NAME} on PATH")
    described: list[str] = [f"{_home_text(command, context)} ({_interpreter(command) or 'launcher'})" for command in commands]
    if len(commands) > 1:
        return _result(
            "install.launchers", DoctorStatus.WARNING, f"{len(commands)} {PROGRAM_NAME} on PATH: " + ", ".join(described),
            f"keep one: the first shadows the others. Remove the extra copy (pip uninstall --user {DISTRIBUTION_NAME}, or make uninstall-bin "
            f"in a checkout), then reinstall the one you keep (pipx reinstall {DISTRIBUTION_NAME})",
            commands=[str(command) for command in commands],
        )
    interpreter: str | None = _interpreter(commands[0])
    if interpreter is not None and not interpreter.startswith("env ") and os.path.normpath(interpreter) != os.path.normpath(sys.executable):
        return _result(
            "install.launchers", DoctorStatus.WARNING, f"{_home_text(commands[0], context)} runs {_home_text(Path(interpreter), context)}, not the Python of this JCCS "
            f"({_home_text(Path(sys.executable), context)})",
            f"packages installed for one are missing in the other: run {_home_text(commands[0], context)} doctor, or reinstall JCCS with one installer",
            commands=[str(commands[0])], interpreter=interpreter,
        )
    return _result("install.launchers", DoctorStatus.OK, described[0], commands=[str(commands[0])])


def _pipx_check(context: DoctorContext) -> CheckResult | None:
    """
        `install.pipx` (IDEAS 8.3): when JCCS has a pipx environment, its `jccs` link is in the pipx command
        directory. `pipx list` shows "symlink missing" when another file took its place.

        Parameters
        ----------
        context : DoctorContext
            Context (HOME, PIPX_HOME, PIPX_BIN_DIR).

        Returns
        ----------
        CheckResult | None
            The result, or None without a pipx environment of JCCS.
    """
    home: str = context.services.env.get("HOME", "")
    pipx_home: str = context.services.env.get(PIPX_HOME_VARIABLE, "") or (str(Path(home) / PIPX_DEFAULT_HOME) if home else "")
    bin_dir: str = context.services.env.get(PIPX_BIN_DIR_VARIABLE, "") or (str(Path(home) / PIPX_DEFAULT_BIN_DIR) if home else "")
    if not pipx_home or not bin_dir:
        return None
    target: Path = Path(pipx_home) / "venvs" / DISTRIBUTION_NAME / "bin" / PROGRAM_NAME
    if not target.is_file():
        return None
    link: Path = Path(bin_dir) / PROGRAM_NAME
    if link.is_file() and link.resolve() == target.resolve():
        return _result("install.pipx", DoctorStatus.OK, f"{_home_text(link, context)} -> pipx environment", link=str(link))
    taken: str = f"{_home_text(link, context)} is another file" if link.exists() else f"{_home_text(link, context)} is missing"
    return _result(
        "install.pipx", DoctorStatus.WARNING, f"the pipx environment of JCCS has no {PROGRAM_NAME} link: {taken} (pipx list: symlink missing)",
        f"remove the other {PROGRAM_NAME} in {_home_text(Path(bin_dir), context)} if any, then run pipx reinstall {DISTRIBUTION_NAME}", link=str(link),
    )


def _update_check(context: DoctorContext, target: Any) -> CheckResult:
    """
        `install.update`: a newer stable release exists (the only network check, short timeout, never an error).

        Parameters
        ----------
        context : DoctorContext
            Context.
        target : Any
            Install target (`detect_install`).

        Returns
        ----------
        CheckResult
            The result.
    """
    if context.offline:
        return _result("install.update", DoctorStatus.SKIPPED, "offline")
    from sources.integrations.update.installers import available_releases
    from sources.integrations.update.releases import http_fetcher, parse_release_version, select_latest

    try:
        releases = available_releases(target, http_fetcher(context.services.env, DOCTOR_HTTP_TIMEOUT), context.services.env, DOCTOR_HTTP_TIMEOUT)
    except JccsError as error:
        reason: str = str(error.args[0]).split("\n", 1)[0].rstrip(".")
        return _result("install.update", DoctorStatus.WARNING, f"could not check for updates: {reason}", "retry later, or use --offline")
    latest = select_latest(releases, beta=False)
    current = parse_release_version(PROGRAM_VERSION)
    if latest is None or current is None or latest.version <= current:
        return _result("install.update", DoctorStatus.OK, f"{PROGRAM_VERSION} is the latest release")
    return _result("install.update", DoctorStatus.WARNING, f"{latest.version.text} is available (running {PROGRAM_VERSION})", "jccs update", latest=latest.version.text)


# ------------------------------------------------------------------ shell


def _completion_check(context: DoctorContext, shell: Shell) -> CheckResult:
    """
        `shell.completion.<shell>`: the completion file of a shell is the one of the running version (plan 16, 4.4).

        Parameters
        ----------
        context : DoctorContext
            Context.
        shell : Shell
            The shell.

        Returns
        ----------
        CheckResult
            The result.
    """
    check_id: str = f"shell.completion.{shell.value}"
    env = context.services.env
    path: Path | None = next((candidate for candidate in completion_candidates(shell, env) if candidate.is_file()), None)
    if path is None:
        if rc_mentions(shell, env, COMPLETION_LOADER):
            return _result(check_id, DoctorStatus.OK, "loaded at start-up (always current)", shell=shell.value)
        if login_shell(env) is shell:
            return _result(check_id, DoctorStatus.WARNING, "not installed", f"see docs/guides/shell-completion.md, or jccs --completion {shell.value}", shell=shell.value)
        return _result(check_id, DoctorStatus.SKIPPED, "not installed", shell=shell.value)
    shown: str = _home_text(path, context)
    try:
        content: str = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        return _result(check_id, DoctorStatus.WARNING, f"{shown}: unreadable ({error.strerror})", shell=shell.value, path=str(path))
    from sources.setup.addons import completion_addons

    addons: CompletionAddons = completion_addons(context.services)
    if content == generate_completion(ROOT_COMMAND, shell, addons):
        return _result(check_id, DoctorStatus.OK, f"{shown}: current", shell=shell.value, path=str(path))
    command: str = f"jccs --completion {shell.value} > {shown}" + (" && rm -f ~/.zcompdump*" if shell is Shell.ZSH else "")
    repair: Repair | None = None
    if COMPLETION_HEADER in content and os.access(path, os.W_OK):
        repair = Repair(f"regenerate {shown}", lambda: regenerate_completion(path, shell, addons))
    if shell is Shell.ZSH and OLD_ZSH_LINE in content:
        return _result(check_id, DoctorStatus.ERROR, f"{shown}: old script, file name completion fails", command, repair, shell=shell.value, path=str(path))
    made_with: list[str] = [line for line in content.splitlines()[:6] if line.startswith(ADDONS_HEADER)]
    if COMPLETION_HEADER in content and made_with != addons.header:
        return _result(check_id, DoctorStatus.WARNING, f"{shown}: stale, generated with other addons", command, repair, shell=shell.value, path=str(path))
    if COMPLETION_HEADER in content:
        return _result(check_id, DoctorStatus.WARNING, f"{shown}: stale, generated by another version", command, repair, shell=shell.value, path=str(path))
    return _result(check_id, DoctorStatus.WARNING, f"{shown}: not generated by jccs (not repaired)", command, shell=shell.value, path=str(path))


def _shell_checks(context: DoctorContext) -> list[CheckResult]:
    """
        `shell.*` checks: completion of each shell, then the prompt snippet.

        Parameters
        ----------
        context : DoctorContext
            Context.

        Returns
        ----------
        list[CheckResult]
            The results.
    """
    results: list[CheckResult] = [_completion_check(context, shell) for shell in (Shell.BASH, Shell.ZSH, Shell.FISH)]
    shell: Shell | None = login_shell(context.services.env)
    if shell is None:
        results.append(_result("shell.prompt", DoctorStatus.SKIPPED, "unknown login shell"))
    elif rc_mentions(shell, context.services.env, PROMPT_LOADER):
        results.append(_result("shell.prompt", DoctorStatus.OK, f"installed in the {shell.value} start-up file"))
    else:
        results.append(_result("shell.prompt", DoctorStatus.OK, "not installed (optional)", f"jccs prompt --shell {shell.value}"))
    return results


# ------------------------------------------------------------------ project


def _sqlite_problem(path: Path) -> str | None:
    """
        Problem of an SQLite file opened read-only: unreadable or failing `PRAGMA quick_check`.

        Parameters
        ----------
        path : Path
            The database file.

        Returns
        ----------
        str | None
            The problem, or None when the file is healthy.
    """
    try:
        connection: sqlite3.Connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            row = connection.execute("PRAGMA quick_check").fetchone()
        finally:
            connection.close()
    except sqlite3.Error as error:
        return str(error)
    return None if row is not None and row[0] == "ok" else str(row[0] if row else "no answer")


def _project_checks(context: DoctorContext) -> list[CheckResult]:
    """
        `project.*` checks: directory, configuration, custom rules, cache, fix journals, hooks, ignored state.

        Parameters
        ----------
        context : DoctorContext
            Context.

        Returns
        ----------
        list[CheckResult]
            The results.
    """
    ids: tuple[str, ...] = ("project.directory", "project.config", "project.rules", "project.cache", "project.journal", "project.hooks", "project.gitignore")
    root: Path | None = context.root
    if root is None:
        return [_result(check_id, DoctorStatus.SKIPPED, "not inside a project") for check_id in ids]
    directory: Path = root / PROJECT_DIRECTORY_NAME
    if not directory.is_dir():
        from sources.rules.catalog import RuleCatalog

        repair = Repair(f"create {directory}", lambda: _ensure(root, RuleCatalog))
        missing: CheckResult = _result("project.directory", DoctorStatus.WARNING, f"{directory} does not exist",
                                       "jccs init (or jccs check, which creates it with the defaults)", repair, path=str(directory))
        return [missing, *(_result(check_id, DoctorStatus.SKIPPED, "no .JCCS directory") for check_id in ids[1:])]
    results: list[CheckResult] = [_result("project.directory", DoctorStatus.OK, str(directory), path=str(directory))]
    try:
        config = load_project_config(directory)
    except JccsError as error:
        lines: list[str] = str(error.args[0]).splitlines()
        results.append(_result("project.config", DoctorStatus.ERROR, lines[0], error.hint or "fix the key named in the message"))
        results.extend(_result(check_id, DoctorStatus.SKIPPED, "invalid configuration") for check_id in ids[2:4])
        config = None
    else:
        exists: bool = (directory / CONFIG_FILE_NAME).is_file()
        rules_result, selection_error = _custom_rules_check(config)
        if selection_error is not None:
            results.append(_result("project.config", DoctorStatus.ERROR, error_message(selection_error).splitlines()[0], selection_error.hint or "fix the selector named in the message"))
        else:
            results.append(_result("project.config", DoctorStatus.OK, f"{PROJECT_DIRECTORY_NAME}/{CONFIG_FILE_NAME} valid" if exists else "no jccs.ini (built-in defaults)"))
        results.append(rules_result)
        results.append(_cache_check(config.cache_directory(root) / CACHE_FILE_NAME, context))
    results.append(_journal_check(directory))
    results.append(_hooks_check(root, context))
    results.append(_gitignore_check(root, directory, context))
    return results


def _ensure(root: Path, catalog_class: Any) -> None:
    """
        Create the JCCS directory of a project (repair of `project.directory`).

        Parameters
        ----------
        root : Path
            Project root.
        catalog_class : Any
            RuleCatalog (the template lists the built-in rules).

        Returns
        ----------
        None
            Nothing.
    """
    ensure_project_directory(root, catalog_class.load().rules.values())


def _custom_rules_check(config: ProjectConfig) -> tuple[CheckResult, JccsError | None]:
    """
        `project.rules`: the custom rules of the project load. With them, the rule selectors and the rulesets of the
        configuration are resolved as `check` resolves them, so that a 2.x rule ID or an unknown set is reported
        (plan 22, SET-11).

        Parameters
        ----------
        config : ProjectConfig
            Project configuration.

        Returns
        ----------
        tuple[CheckResult, JccsError | None]
            The result, and the error of the selectors or rulesets of the configuration (None when they resolve, or
            when the custom rules do not load).
    """
    from sources.engine.plan import build_plan
    from sources.rules.catalog import RuleCatalog

    custom: Path | None = config.custom_rules_directory
    directories: list[Path] = [custom] if custom is not None and custom.is_dir() else []
    try:
        catalog: RuleCatalog = RuleCatalog.load(directories, custom_prefix=config.custom_prefix)
    except JccsError as error:
        return _result("project.rules", DoctorStatus.ERROR, str(error.args[0]).splitlines()[0], "jccs rule --validate <file>"), None
    selection_error: JccsError | None = None
    try:
        build_plan(catalog, config)
    except JccsError as error:
        selection_error = error
    count: int = sum(1 for rule in catalog.rules.values() if rule.custom)
    if not count:
        return _result("project.rules", DoctorStatus.OK, "no custom rules", **({} if not directories else {"count": 0})), selection_error
    return _result("project.rules", DoctorStatus.OK, f"{count} custom rule{'s' if count != 1 else ''} valid", count=count), selection_error


def _cache_check(database: Path, context: DoctorContext) -> CheckResult:
    """
        `project.cache`: the result cache opens, passes `quick_check` and is not oversized.

        Parameters
        ----------
        database : Path
            Cache database file.
        context : DoctorContext
            Context.

        Returns
        ----------
        CheckResult
            The result.
    """
    if not database.is_file():
        return _result("project.cache", DoctorStatus.OK, "no cache yet")
    size: int = database.stat().st_size
    problem: str | None = _sqlite_problem(database)
    shown: str = _home_text(database, context)
    if problem is not None:
        return _result("project.cache", DoctorStatus.WARNING, f"{shown}: corrupt ({problem})", "moved aside by jccs doctor --fix; the next check rebuilds it",
                       Repair(f"move {shown} aside", lambda: _move(database)), path=str(database))
    if size > CACHE_WARNING_SIZE:
        return _result("project.cache", DoctorStatus.WARNING, f"{size / MEBIBYTE:.1f} MiB, larger than {CACHE_WARNING_SIZE // MEBIBYTE} MiB",
                       "jccs --clean removes it", path=str(database), size=size)
    return _result("project.cache", DoctorStatus.OK, f"{size / MEBIBYTE:.1f} MiB, healthy", path=str(database), size=size)


def _move(path: Path) -> None:
    """
        Move a corrupt file aside (repair helper).

        Parameters
        ----------
        path : Path
            The file.

        Returns
        ----------
        None
            Nothing.
    """
    move_aside(path)


def _journal_check(directory: Path) -> CheckResult:
    """
        `project.journal`: every fix journal has a readable manifest.

        Parameters
        ----------
        directory : Path
            JCCS directory.

        Returns
        ----------
        CheckResult
            The result.
    """
    from sources.fixers.journal import journals_directory, list_journals

    journals: list[str] = list_journals(directory)
    broken: list[str] = []
    for journal in journals:
        try:
            json.loads((journals_directory(directory) / journal / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            broken.append(journal)
    if broken:
        return _result("project.journal", DoctorStatus.WARNING, f"unreadable manifest in {', '.join(broken)}", "delete the journal directories named", journals=broken)
    return _result("project.journal", DoctorStatus.OK, f"{len(journals)} fix journal{'s' if len(journals) != 1 else ''}", count=len(journals))


def _hooks_check(root: Path, context: DoctorContext) -> CheckResult:
    """
        `project.hooks`: a JCCS git hook or pre-commit entry, if any (optional).

        Parameters
        ----------
        root : Path
            Project root.
        context : DoctorContext
            Context.

        Returns
        ----------
        CheckResult
            The result.
    """
    precommit: Path = root / PRE_COMMIT_FILE
    if precommit.is_file() and PRE_COMMIT_ENTRY in precommit.read_text(encoding="utf-8", errors="replace"):
        return _result("project.hooks", DoctorStatus.OK, "pre-commit entry jccs-check")
    if not context.git_work_tree:
        return _result("project.hooks", DoctorStatus.SKIPPED, "not a git work tree")
    from sources.utils.git import git_run

    try:
        completed = git_run(root, "rev-parse", "--git-path", "hooks/pre-commit", timeout=GIT_PROBE_TIMEOUT)
        hook: Path = root / completed.stdout.decode("utf-8", "replace").strip()
    except Exception:  # noqa: BLE001 - a failing git only means no hook can be found
        return _result("project.hooks", DoctorStatus.OK, "none (optional)")
    if hook.is_file() and HOOK_MARKER in hook.read_text(encoding="utf-8", errors="replace"):
        return _result("project.hooks", DoctorStatus.OK, "git hook installed", path=str(hook))
    return _result("project.hooks", DoctorStatus.OK, "none (optional)")


def _gitignore_check(root: Path, directory: Path, context: DoctorContext) -> CheckResult:
    """
        `project.gitignore`: git ignores the local state of `.JCCS` (cache, logs, journals, status).

        Parameters
        ----------
        root : Path
            Project root.
        directory : Path
            JCCS directory.
        context : DoctorContext
            Context.

        Returns
        ----------
        CheckResult
            The result.
    """
    if not context.git_work_tree:
        return _result("project.gitignore", DoctorStatus.SKIPPED, "not a git work tree")
    from sources.utils.git import git_run

    probes: tuple[str, ...] = (f"{PROJECT_DIRECTORY_NAME}/status", f"{PROJECT_DIRECTORY_NAME}/cache/x", f"{PROJECT_DIRECTORY_NAME}/logs/x", f"{PROJECT_DIRECTORY_NAME}/fix-journal/x")
    missing: list[str] = []
    for probe in probes:
        try:
            code: int = git_run(root, "check-ignore", "-q", "--", probe, timeout=GIT_PROBE_TIMEOUT).returncode
        except Exception:  # noqa: BLE001 - a failing git cannot tell; the check is skipped
            return _result("project.gitignore", DoctorStatus.SKIPPED, "git check-ignore failed")
        if code == GIT_NOT_IGNORED:
            missing.append(probe.removesuffix("/x") + ("/" if probe.endswith("/x") else ""))
        elif code != 0:
            return _result("project.gitignore", DoctorStatus.SKIPPED, "git cannot read this work tree")
    if not missing:
        return _result("project.gitignore", DoctorStatus.OK, "cache, logs, fix journals and status are ignored")
    gitignore: Path = directory / ".gitignore"
    return _result("project.gitignore", DoctorStatus.WARNING, f"not ignored by git: {', '.join(missing)}",
                   f"add them to {PROJECT_DIRECTORY_NAME}/.gitignore", Repair(f"update {PROJECT_DIRECTORY_NAME}/.gitignore", lambda: _ignore_state(gitignore)), missing=missing)


def _ignore_state(gitignore: Path) -> None:
    """
        Add the local-state lines of PROJECT_GITIGNORE that `.JCCS/.gitignore` lacks (repair of `project.gitignore`).

        Parameters
        ----------
        gitignore : Path
            `.JCCS/.gitignore`.

        Returns
        ----------
        None
            Nothing.
    """
    current: str = gitignore.read_text(encoding="utf-8") if gitignore.is_file() else ""
    lines: list[str] = current.splitlines()
    wanted: list[str] = [line for line in PROJECT_GITIGNORE.splitlines() if line and not line.startswith("#") and line not in lines]
    if not current:
        gitignore.write_text(PROJECT_GITIGNORE, encoding="utf-8")
        return
    gitignore.write_text(current.rstrip("\n") + "\n" + "".join(f"{line}\n" for line in wanted), encoding="utf-8")


# ------------------------------------------------------------------ global


def _global_checks(context: DoctorContext) -> list[CheckResult]:
    """
        `global.*` checks: directory, global configuration, history, snapshots. Never creates the directory.

        Parameters
        ----------
        context : DoctorContext
            Context.

        Returns
        ----------
        list[CheckResult]
            The results.
    """
    ids: tuple[str, ...] = ("global.directory", "global.config", "global.history", "global.projects")
    directory: Path | None = context.global_directory
    if directory is None:
        return [_result(check_id, DoctorStatus.SKIPPED, "neither HOME nor JCCS_GLOBAL_DIR is set") for check_id in ids]
    shown: str = _home_text(directory, context)
    if not directory.exists():
        return [_result("global.directory", DoctorStatus.OK, f"{shown}: not created yet")] + [
            _result(check_id, DoctorStatus.SKIPPED, "no global directory yet") for check_id in ids[1:]
        ]
    results: list[CheckResult] = []
    mode: int = stat.S_IMODE(directory.stat().st_mode)
    if not os.access(directory, os.W_OK | os.X_OK):
        results.append(_result("global.directory", DoctorStatus.ERROR, f"{shown}: not writable", f"chmod 700 {shown}", path=str(directory)))
    elif mode != DIRECTORY_PRIVATE_MODE:
        results.append(_result("global.directory", DoctorStatus.WARNING, f"{shown}: mode {mode:o}, other users can read it", f"chmod 700 {shown}",
                               Repair(f"chmod 700 {shown}", lambda: make_private(directory)), path=str(directory)))
    else:
        results.append(_result("global.directory", DoctorStatus.OK, shown, path=str(directory)))
    config_file: Path = directory / GLOBAL_CONFIG_FILE_NAME
    if not config_file.is_file():
        results.append(_result("global.config", DoctorStatus.OK, f"no {GLOBAL_CONFIG_FILE_NAME} (built-in defaults)"))
    else:
        try:
            load_global_config(config_file)
            results.append(_result("global.config", DoctorStatus.OK, f"{GLOBAL_CONFIG_FILE_NAME} valid"))
        except JccsError as error:
            results.append(_result("global.config", DoctorStatus.ERROR, str(error.args[0]).splitlines()[0], error.hint or "fix the key named in the message"))
    results.append(_history_check(directory / HISTORY_FILE_NAME, context))
    results.append(_snapshots_check(directory / SNAPSHOT_DIRECTORY_NAME, context))
    return results


def _history_check(database: Path, context: DoctorContext) -> CheckResult:
    """
        `global.history`: the history store opens, passes `quick_check` and has a known schema.

        Parameters
        ----------
        database : Path
            `history-3.sqlite`.
        context : DoctorContext
            Context.

        Returns
        ----------
        CheckResult
            The result.
    """
    if not database.is_file():
        return _result("global.history", DoctorStatus.OK, "no history yet")
    shown: str = _home_text(database, context)
    repair = Repair(f"move {shown} aside", lambda: _move(database))
    problem: str | None = _sqlite_problem(database)
    if problem is not None:
        return _result("global.history", DoctorStatus.ERROR, f"{shown}: corrupt ({problem})", "jccs doctor --fix", repair, path=str(database))
    from sources.errors.environment import HistoryStoreError
    from sources.insights.store import HistoryStore

    try:
        store = HistoryStore.open_reader(database.parent)
        runs: int = sum(entry.runs for entry in store.projects()) if store is not None else 0
        if store is not None:
            store.close()
    except HistoryStoreError as error:
        return _result("global.history", DoctorStatus.ERROR, f"{shown}: {str(error.args[0]).splitlines()[0]}", "jccs doctor --fix", repair, path=str(database))
    return _result("global.history", DoctorStatus.OK, f"{runs} run{'s' if runs != 1 else ''}, healthy", runs=runs)


def _snapshots_check(folder: Path, context: DoctorContext) -> CheckResult:
    """
        `global.projects`: every snapshot `projects/<id>.json` is valid JSON.

        Parameters
        ----------
        folder : Path
            `projects/` of the global directory.
        context : DoctorContext
            Context.

        Returns
        ----------
        CheckResult
            The result.
    """
    files: list[Path] = sorted(folder.glob("*.json")) if folder.is_dir() else []
    broken: list[Path] = []
    for path in files:
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            broken.append(path)
    if broken:
        names: str = ", ".join(path.name for path in broken)

        def repair() -> None:
            for path in broken:
                move_aside(path)

        return _result("global.projects", DoctorStatus.WARNING, f"unreadable snapshot(s): {names}", "jccs doctor --fix",
                       Repair(f"move {len(broken)} snapshot(s) aside", repair), files=[str(path) for path in broken])
    return _result("global.projects", DoctorStatus.OK, f"{len(files)} project file{'s' if len(files) != 1 else ''}", count=len(files))


# ------------------------------------------------------------------ integrations


def _integration_checks(context: DoctorContext) -> list[CheckResult]:
    """
        `integrations.*` checks: git.

        Parameters
        ----------
        context : DoctorContext
            Context.

        Returns
        ----------
        list[CheckResult]
            The results.
    """
    git: str | None = shutil.which("git", path=context.services.env.get("PATH"))
    if git is None:
        return [_result("integrations.git", DoctorStatus.WARNING, "git not found (.gitignore support, --changed-only and hooks need it)", "install git")]
    return [_result("integrations.git", DoctorStatus.OK, git, path=git)]


# ------------------------------------------------------------------ addons


def _addon_checks(candidate: Any, disabled: str) -> list[CheckResult]:
    """
        `addons.<name>.manifest`, `.api` and `.startup` of one installed addon (plan 18, section 11.4): the manifest
        is imported once and timed, its API is compared with the running one, then it is validated.

        Parameters
        ----------
        candidate : AddonCandidate
            The addon.
        disabled : str
            Why addons are disabled for this addon (`JCCS_DISABLE_ADDONS`...), or "" when it may be imported.

        Returns
        ----------
        list[CheckResult]
            Three results.
    """
    from sources.addons.manifest import check_api, validate_manifest
    from sources.addons.inspection import api_text

    prefix: str = f"addons.{candidate.name}"
    where: dict[str, Any] = {"distribution": candidate.distribution, "version": candidate.version, "source": candidate.source.value}
    if disabled:
        return [_result(f"{prefix}.{name}", DoctorStatus.SKIPPED, f"disabled ({disabled})", **where) for name in ("manifest", "api", "startup")]
    if candidate.problem is not None:
        return [_result(f"{prefix}.manifest", DoctorStatus.ERROR, f"{candidate.label}: {candidate.problem}", "fix the packaging of the addon, or uninstall it", **where),
                _result(f"{prefix}.api", DoctorStatus.SKIPPED, "manifest not imported", **where),
                _result(f"{prefix}.startup", DoctorStatus.SKIPPED, "manifest not imported", **where)]
    start: float = time.perf_counter()
    try:
        value: Any = candidate.import_manifest()
    except Exception as error:  # noqa: BLE001 - addon code may raise anything while importing
        return [_result(f"{prefix}.manifest", DoctorStatus.ERROR, f"{candidate.label}: cannot import {candidate.value}: {type(error).__name__}: {error}",
                        "fix the addon, or uninstall it", **where),
                _result(f"{prefix}.api", DoctorStatus.SKIPPED, "manifest not imported", **where),
                _result(f"{prefix}.startup", DoctorStatus.SKIPPED, "manifest not imported", **where)]
    elapsed: float = time.perf_counter() - start
    results: list[CheckResult] = []
    version: Any = getattr(value, "api_version", None)
    has_api: bool = isinstance(version, tuple) and len(version) == 2
    try:
        validate_manifest(value, candidate, version if has_api else None)
        results.append(_result(f"{prefix}.manifest", DoctorStatus.OK, f"{candidate.label} ({candidate.source.value})", **where))
    except JccsError as error:
        results.append(_result(f"{prefix}.manifest", DoctorStatus.ERROR, error_message(error).splitlines()[0], error.hint or "fix the addon, or uninstall it", **where))
    if not has_api:
        results.append(_result(f"{prefix}.api", DoctorStatus.SKIPPED, "no API version (not an addon manifest)", **where))
    else:
        try:
            check_api(value, candidate)
            results.append(_result(f"{prefix}.api", DoctorStatus.OK, f"API {api_text(value)}", api=api_text(value), **where))
        except JccsError as error:
            results.append(_result(f"{prefix}.api", DoctorStatus.ERROR, error_message(error).splitlines()[0], error.hint or "", api=api_text(value), **where))
    shown: str = f"{elapsed * MILLISECONDS:.0f} ms"
    if elapsed > ADDON_STARTUP_LIMIT:
        results.append(_result(f"{prefix}.startup", DoctorStatus.WARNING, f"manifest imported in {shown} (over {ADDON_STARTUP_LIMIT * MILLISECONDS:.0f} ms)",
                               "import heavy modules lazily in the addon (ref(...) in the manifest)", seconds=round(elapsed, 4), **where))
    else:
        results.append(_result(f"{prefix}.startup", DoctorStatus.OK, f"manifest imported in {shown}", seconds=round(elapsed, 4), **where))
    return results


def _project_addons_check(context: DoctorContext, candidates: tuple[Any, ...], disabled: bool, off: tuple[str, ...]) -> CheckResult:
    """
        `addons.project`: every addon the project enables (and every addon they require) is installed and in the
        version range of `[addons] enable` (plan 18, section 11.4). `--fix` never installs an addon: the hint is the
        install command.

        Parameters
        ----------
        context : DoctorContext
            Context.
        candidates : tuple[AddonCandidate, ...]
            Installed addons.
        disabled : bool
            Whether addons are disabled for the run.
        off : tuple[str, ...]
            Addons the global `[addons] disable` turns off.

        Returns
        ----------
        CheckResult
            The result.
    """
    from sources.addons.install import install_command
    from sources.addons.loader import addon_statuses
    from sources.enums import AddonState
    from sources.setup.addons import project_requirements

    if context.root is None:
        return _result("addons.project", DoctorStatus.SKIPPED, "not inside a project")
    try:
        requirements = project_requirements(context.root)
    except JccsError as error:
        return _result("addons.project", DoctorStatus.SKIPPED, f"invalid configuration: {error_message(error).splitlines()[0]}")
    if not requirements:
        return _result("addons.project", DoctorStatus.OK, "the project enables no addon")
    by_name: dict[str, Any] = {candidate.name: candidate for candidate in candidates}
    problems: list[tuple[str, str]] = []
    for requirement in requirements:
        found: Any = by_name.get(requirement.name)
        if found is None:
            problems.append((requirement.name, "not installed"))
        elif not requirement.accepts(found.version):
            problems.append((requirement.name, f"{found.version} is installed, the project needs {requirement}"))
    if not disabled:
        for status in addon_statuses(requirements, candidates, machine_disabled=off):
            if status.required_by and status.state is AddonState.MISSING and all(name != status.name for name, _ in problems):
                problems.append((status.name, f"required by {', '.join(status.required_by)}: {'not installed' if status.candidate is None else status.problem}"))
    if problems:
        hint: str = " && ".join(install_command(name) for name, _ in problems)
        return _result("addons.project", DoctorStatus.ERROR, "; ".join(f"{name}: {problem}" for name, problem in problems), hint,
                       missing=[name for name, _ in problems])
    enabled: str = ", ".join(str(requirement) for requirement in requirements)
    return _result("addons.project", DoctorStatus.OK, f"enabled and installed: {enabled}", enabled=[requirement.name for requirement in requirements])


def _addons_group_checks(context: DoctorContext) -> list[CheckResult]:
    """
        `addons.*` checks (plan 18, section 11.4): manifest, API and import time of every installed addon, the addons
        of the project, and `JCCS_ADDON_PATH`. Without any addon installed or enabled and without JCCS_ADDON_PATH,
        one line says so.

        Parameters
        ----------
        context : DoctorContext
            Context.

        Returns
        ----------
        list[CheckResult]
            The results.
    """
    from sources.addons.loader import run_disabled
    from sources.addons.project import machine_disabled
    from sources.constants import ADDON_PATH_VARIABLE, DISABLE_ADDONS_VARIABLE

    env = context.services.env
    candidates: tuple[Any, ...] = tuple(context.services.candidates())
    path_value: str = env.get(ADDON_PATH_VARIABLE, "").strip()
    disabled: bool = run_disabled(env, False)
    off: tuple[str, ...] = machine_disabled(env)
    project: CheckResult = _project_addons_check(context, candidates, disabled, off)
    if not candidates and not path_value and project.status is not DoctorStatus.ERROR and "enabled" not in project.details:
        return [_result("addons.project", DoctorStatus.OK, "no addon installed or enabled")]
    results: list[CheckResult] = []
    for candidate in candidates:
        reason: str = DISABLE_ADDONS_VARIABLE if disabled else "[addons] disable of the global config" if candidate.name in off else ""
        results.extend(_addon_checks(candidate, reason))
    results.append(project)
    if path_value:
        results.append(_result("addons.path", DoctorStatus.WARNING, f"{ADDON_PATH_VARIABLE} is set: {path_value} (development setting)",
                               f"unset {ADDON_PATH_VARIABLE} outside addon development", value=path_value))
    else:
        results.append(_result("addons.path", DoctorStatus.OK, f"{ADDON_PATH_VARIABLE} unset"))
    return results


# Check functions of each group, in run order.
GROUP_CHECKS: dict[DoctorGroup, Callable[[DoctorContext], list[CheckResult]]] = {
    DoctorGroup.INSTALL: _install_checks,
    DoctorGroup.SHELL: _shell_checks,
    DoctorGroup.PROJECT: _project_checks,
    DoctorGroup.GLOBAL: _global_checks,
    DoctorGroup.INTEGRATIONS: _integration_checks,
    DoctorGroup.ADDONS: _addons_group_checks,
}


def run_checks(context: DoctorContext, groups: Iterable[DoctorGroup]) -> list[CheckResult]:
    """
        Run the checks of some groups, in catalogue order (plan 16, section 4.3). Read-only.

        Parameters
        ----------
        context : DoctorContext
            Context.
        groups : Iterable[DoctorGroup]
            Groups to run (any order).

        Returns
        ----------
        list[CheckResult]
            The results.
    """
    selected: set[DoctorGroup] = set(groups)
    results: list[CheckResult] = []
    for group, checks in GROUP_CHECKS.items():
        if group in selected:
            results.extend(checks(context))
    return results
