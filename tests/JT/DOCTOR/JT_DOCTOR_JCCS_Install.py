import atexit
import json
import os
import pty
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.constants import DISTRIBUTION_NAME, INSTALL_ROOT, PIPX_METADATA_FILE, PROJECT_CONFIG_VERSION, UV_TOOL_RECEIPT_FILE
from tests.JT.helpers import suite_exit_code


# Opt-in group (not imported by tests/JT/JT_DOCTOR.py): it installs the checkout by each install method, offline. It
# needs `uv`, a `pipx` with `--backend uv`, `make`, `git`, the dependencies of JCCS and the build backend (hatchling) in
# the uv cache, and a cache it can write. Run it with `make tests-doctor-install`, which first fills that cache online.

# Seconds allowed to each install command and each `jccs doctor` run.
COMMAND_TIMEOUT: float = 300.0

# Addon the test project enables and nobody installs: `addons.project` shows the installer of each method.
GHOST_ADDON: str = "ghost"

# Line `--fix --no-install` writes for a repair that runs an installer (`handler.py:_repair`).
NOT_OFFERED: str = "not offered (--no-install): run "

# Git identity of the commit of the checkout copy.
GIT_IDENTITY: tuple[str, ...] = ("-c", "user.name=JarTest", "-c", "user.email=jartest@localhost")


@dataclass(frozen=True, slots=True)
class Matrix:
    """
        What every install method shares: a copy of the checkout (committed, with its `uv.lock`), its wheel built as a
        PyPI release, a project enabling an addon nobody installs, and the tools.
        (dataclass)

        Attributes
        ----------
        root : Path
            Temporary root of the whole group.
        copy : Path
            Copy of the checkout, a git repository with one commit.
        wheel : Path
            Wheel of the copy, with a `build_info.json` of source `pypi`.
        project : Path
            Git project whose `.JCCS/jccs.ini` enables `GHOST_ADDON`.
        python : str
            Python outside any virtual environment, used by every method.
        tools : Path
            Folder of links to `uv` and `pipx`, put on `PATH` without the user's own `jccs`.
        cache : str
            Cache folder of uv, kept when `HOME` changes (the installers `doctor` runs are offline).
    """

    root: Path
    copy: Path
    wheel: Path
    project: Path
    python: str
    tools: Path
    cache: str


def _command(argv: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """
        Run a command with a timeout and capture its output (the caller asserts its exit code).

        Parameters
        ----------
        argv : list[str]
            The command.
        env : dict[str, str] | None
            Environment (default: the process one).
        cwd : Path | None
            Working directory.

        Returns
        ----------
        subprocess.CompletedProcess[str]
            The finished process.
    """
    return subprocess.run(argv, env=env, cwd=cwd, capture_output=True, text=True, timeout=COMMAND_TIMEOUT, check=False)


def _installer_env() -> dict[str, str]:
    """
        Environment of the install commands: the process one, offline, without the JCCS variables.

        Returns
        ----------
        dict[str, str]
            The environment.
    """
    env: dict[str, str] = {key: value for key, value in os.environ.items() if not key.startswith(("JCCS_", "PIPX_", "UV_TOOL_", "VIRTUAL_ENV"))}
    env["UV_OFFLINE"] = "1"
    return env


@cache
def _matrix() -> Matrix:
    """
        Build the shared state once: copy the files git knows (tracked and untracked, not ignored) with `uv.lock`,
        commit them, and build the wheel of the copy as a PyPI release.

        Returns
        ----------
        Matrix
            The shared state.
    """
    root: Path = Path(tempfile.mkdtemp(prefix="jt-doctor-install-"))
    atexit.register(shutil.rmtree, root, True)
    copy: Path = root / "checkout"
    listed: subprocess.CompletedProcess[str] = _command(["git", "-C", str(INSTALL_ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"])
    for name in [item for item in listed.stdout.split("\0") if item]:
        source: Path = INSTALL_ROOT / name
        if source.is_file():
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, copy / name)
    shutil.copy2(INSTALL_ROOT / "uv.lock", copy / "uv.lock")
    for argv in (["git", "init", "-q"], ["git", "add", "-A"], ["git", *GIT_IDENTITY, "commit", "-q", "-m", "snapshot"]):
        _command(argv, cwd=copy)
    env: dict[str, str] = _installer_env()
    python: str = getattr(sys, "_base_executable", sys.executable)
    info: Path = copy / "sources" / "build_info.json"
    written: subprocess.CompletedProcess[str] = _command([sys.executable, "scripts/write_build_info.py", "--source", "pypi", "--output", str(info)], env=env, cwd=copy)
    if written.returncode != 0:
        raise RuntimeError(f"write_build_info.py: {written.stderr}")
    built: subprocess.CompletedProcess[str] = _command([shutil.which("uv") or "uv", "build", "--wheel", "--out-dir", str(root / "wheels"), str(copy)], env=env)
    info.unlink(missing_ok=True)
    wheels: list[Path] = sorted((root / "wheels").glob("jarbin_c_coding_style-*.whl"))
    if built.returncode != 0 or len(wheels) != 1:
        raise RuntimeError(f"uv build: {built.stderr}")
    project: Path = root / "project"
    (project / ".JCCS").mkdir(parents=True)
    _command(["git", "init", "-q"], cwd=project)
    (project / ".JCCS" / "jccs.ini").write_text(f"[jccs]\nversion = {PROJECT_CONFIG_VERSION}\n\n[addons]\nenable = {GHOST_ADDON}\n", encoding="utf-8")
    tools: Path = root / "tools"
    tools.mkdir()
    for name in ("uv", "pipx"):
        found: str | None = shutil.which(name)
        if found is not None:
            (tools / name).symlink_to(found)
    cache: str = _command(["uv", "cache", "dir"], env=env).stdout.strip()
    return Matrix(root, copy, wheels[0], project, python, tools, cache)


def _env(matrix: Matrix, name: str, bin_directory: Path, **extra: str) -> dict[str, str]:
    """
        Environment of a `jccs` of one method: its own home and global folder, a `PATH` of its command folder, the
        tools and the system folders only, offline installers.

        Parameters
        ----------
        matrix : Matrix
            Shared state.
        name : str
            Method name (folder names).
        bin_directory : Path
            Folder of its `jccs`.
        **extra : str
            More variables (`PIPX_HOME`, `PYTHONUSERBASE`).

        Returns
        ----------
        dict[str, str]
            The environment.
    """
    home: Path = matrix.root / f"home-{name}"
    home.mkdir(exist_ok=True)
    return {"HOME": str(home), "PATH": os.pathsep.join([str(bin_directory), str(matrix.tools), "/usr/bin", "/bin"]),
            "JCCS_GLOBAL_DIR": str(home / ".JCCS-global"), "LANG": "C.UTF-8", "JARBIN_CONSOLE_NO_BANNER": "1", "UV_OFFLINE": "1",
            "UV_CACHE_DIR": matrix.cache, **extra}


def _doctor(matrix: Matrix, jccs: str, env: dict[str, str], *flags: str) -> dict[str, Any]:
    """
        Checks of `jccs doctor --offline --json` run by one installed `jccs` in the test project.

        Parameters
        ----------
        matrix : Matrix
            Shared state.
        jccs : str
            The command (a name found on `PATH`, or a path).
        env : dict[str, str]
            Its environment.
        *flags : str
            More flags.

        Returns
        ----------
        dict[str, Any]
            Check ID -> check.
    """
    finished: subprocess.CompletedProcess[str] = _command([jccs, "doctor", "--offline", "--json", *flags], env=env, cwd=matrix.project)
    try:
        return {check["id"]: check for check in json.loads(finished.stdout)["checks"]}
    except (ValueError, KeyError):
        Assertion(False, f"doctor --json failed ({finished.returncode}): {finished.stderr}")
        return {}


def _offered(matrix: Matrix, jccs: str, env: dict[str, str]) -> list[str]:
    """
        Commands `doctor --fix --no-install` would have offered for the addons, without running any.

        Parameters
        ----------
        matrix : Matrix
            Shared state.
        jccs : str
            The command.
        env : dict[str, str]
            Its environment.

        Returns
        ----------
        list[str]
            The commands, after `run `.
    """
    finished: subprocess.CompletedProcess[str] = _command([jccs, "doctor", "--offline", "--only", "addons", "--fix", "--no-install"], env=env, cwd=matrix.project)
    return [line.removeprefix(NOT_OFFERED) for line in finished.stderr.splitlines() if line.startswith(NOT_OFFERED)]


def _answering(argv: list[str], env: dict[str, str], cwd: Path, answers: str) -> subprocess.CompletedProcess[str]:
    """
        Run a command whose standard input is a terminal that has already typed `answers`.

        Parameters
        ----------
        argv : list[str]
            The command.
        env : dict[str, str]
            Its environment.
        cwd : Path
            Working directory.
        answers : str
            Lines typed (`y\\n`).

        Returns
        ----------
        subprocess.CompletedProcess[str]
            The finished process.
    """
    leader, follower = pty.openpty()
    try:
        process: subprocess.Popen[str] = subprocess.Popen(argv, env=env, cwd=cwd, stdin=follower, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        os.close(follower)
        os.write(leader, answers.encode("utf-8"))
        out, err = process.communicate(timeout=COMMAND_TIMEOUT)
    finally:
        os.close(leader)
    return subprocess.CompletedProcess(argv, process.returncode, out, err)


def _common(checks: dict[str, Any], method: str) -> None:
    """
        What every method MUST give: its install method, one `jccs` on `PATH` with its own Python, pinned
        dependencies, and the ghost addon reported as missing.

        Parameters
        ----------
        checks : dict[str, Any]
            Checks by ID.
        method : str
            Expected message of `install.method`.

        Returns
        ----------
        None
            Nothing.
    """
    statuses: dict[str, str] = {check_id: checks[check_id]["status"] for check_id in ("install.dependencies", "install.path", "install.launchers", "install.interpreters") if check_id in checks}
    Assertion.eq(checks.get("install.method", {}).get("message"), method, "install.method")
    Assertion.eq(statuses, dict.fromkeys(("install.dependencies", "install.path", "install.launchers", "install.interpreters"), "ok"), f"{method}: install checks")
    Assertion.eq((checks.get("addons.project", {}).get("status"), checks.get("addons.project", {}).get("message")), ("error", f"{GHOST_ADDON}: not installed"), f"{method}: addons.project")


def JT_install_checkout() -> None:
    """
        `make install` in a checkout: `git`, one launcher with a usable checkout, the addon installed into the
        checkout's `.venv`; a missing dependency stops `jccs` with the reinstall hint, and `uv sync` repairs it.

        Returns
        ----------
        None
            Nothing.
    """
    matrix: Matrix = _matrix()
    bin_directory: Path = matrix.root / "checkout-bin"
    made: subprocess.CompletedProcess[str] = _command(["make", "install", f"PREFIX={bin_directory}"], env=_installer_env(), cwd=matrix.copy)
    Assertion.eq(made.returncode, 0, f"make install: {made.stderr}")
    env: dict[str, str] = _env(matrix, "checkout", bin_directory)
    checks: dict[str, Any] = _doctor(matrix, "jccs", env)
    _common(checks, "git")
    Assertion.eq(checks.get("install.checkout", {}).get("message"), "1 checkout launcher with a usable checkout", "install.checkout")
    Assertion.eq(_offered(matrix, "jccs", env), [f"uv pip install --python {matrix.copy / '.venv' / 'bin' / 'python'} jccs-{GHOST_ADDON}"], "addon installer")
    python: str = str(matrix.copy / ".venv" / "bin" / "python")
    _command(["uv", "pip", "uninstall", "--python", python, "jarbin-toolkit-time"], env=_installer_env())
    broken: subprocess.CompletedProcess[str] = _command(["jccs", "--no-color", "doctor", "--offline"], env=env, cwd=matrix.project)
    Assertion(broken.returncode == 4 and "the Python module 'jarbin_toolkit_time' is missing" in broken.stderr and "uv sync" in broken.stderr,
              f"missing dependency: {broken.stderr}")
    synced: subprocess.CompletedProcess[str] = _command(["uv", "sync"], env=_installer_env(), cwd=matrix.copy)
    Assertion.eq(synced.returncode, 0, f"uv sync: {synced.stderr}")
    Assertion.eq(_doctor(matrix, "jccs", env).get("install.dependencies", {}).get("status"), "ok", "repaired by uv sync")


def JT_install_pipx() -> None:
    """
        `pipx install` with a moved `PIPX_HOME` (its folder is not named `pipx`): `pypi (pipx)` from the metadata file
        of pipx, the link in place, `pipx inject` for the addon; a removed link is repaired by `doctor --fix` after a
        `y`, with the real `pipx reinstall`.

        Returns
        ----------
        None
            Nothing.
    """
    matrix: Matrix = _matrix()
    pipx_home: Path = matrix.root / "apps-home"
    bin_directory: Path = matrix.root / "apps-bin"
    variables: dict[str, str] = {"PIPX_HOME": str(pipx_home), "PIPX_BIN_DIR": str(bin_directory), "PIPX_MAN_DIR": str(matrix.root / "apps-man"),
                                 "PIPX_LOG_DIR": str(matrix.root / "apps-logs"),
                                 "PIPX_DEFAULT_PYTHON": matrix.python}
    installed: subprocess.CompletedProcess[str] = _command(["pipx", "install", "--backend", "uv", "--python", matrix.python, str(matrix.wheel)],
                                                           env={**_installer_env(), **variables})
    Assertion.eq(installed.returncode, 0, f"pipx install: {installed.stderr}")
    venv: Path = pipx_home / "venvs" / DISTRIBUTION_NAME
    Assertion((venv / PIPX_METADATA_FILE).is_file(), "no pipx metadata file")
    env: dict[str, str] = _env(matrix, "pipx", bin_directory, **variables)
    checks: dict[str, Any] = _doctor(matrix, "jccs", env)
    _common(checks, "pypi (pipx)")
    Assertion.eq((checks.get("install.pipx", {}).get("status"), checks.get("install.pipx_path", {}).get("status")), ("ok", "ok"), "pipx link and PATH")
    Assertion.eq(_offered(matrix, "jccs", env), [f"pipx inject --force {DISTRIBUTION_NAME} jccs-{GHOST_ADDON}"], "addon installer")
    (bin_directory / "jccs").unlink()
    jccs: str = str(venv / "bin" / "jccs")
    Assertion.eq(_doctor(matrix, jccs, env).get("install.pipx", {}).get("level"), "confirm", "missing link")
    repaired: subprocess.CompletedProcess[str] = _answering([jccs, "--no-color", "doctor", "--offline", "--only", "install", "--fix"], env, matrix.project, "y\n")
    Assertion(f"Run pipx reinstall {DISTRIBUTION_NAME}? [y/N]" in repaired.stderr, f"question: {repaired.stderr}")
    Assertion((bin_directory / "jccs").exists(), f"link not restored: {repaired.stderr}")
    Assertion.eq(_doctor(matrix, "jccs", env).get("install.pipx", {}).get("status"), "ok", "repaired by pipx reinstall")


def JT_install_uv_tool() -> None:
    """
        `uv tool install` with a moved `UV_TOOL_DIR` (its folder is not under `uv/tools`): `pypi (uv)` from the receipt
        of uv, and `uv tool install --with` for the addon.

        Returns
        ----------
        None
            Nothing.
    """
    matrix: Matrix = _matrix()
    bin_directory: Path = matrix.root / "tool-bin"
    variables: dict[str, str] = {"UV_TOOL_DIR": str(matrix.root / "tool-envs"), "UV_TOOL_BIN_DIR": str(bin_directory)}
    installed: subprocess.CompletedProcess[str] = _command(["uv", "tool", "install", "--python", matrix.python, str(matrix.wheel)], env={**_installer_env(), **variables})
    Assertion.eq(installed.returncode, 0, f"uv tool install: {installed.stderr}")
    Assertion((matrix.root / "tool-envs" / DISTRIBUTION_NAME / UV_TOOL_RECEIPT_FILE).is_file(), "no uv receipt")
    env: dict[str, str] = _env(matrix, "uv", bin_directory, **variables)
    _common(_doctor(matrix, "jccs", env), "pypi (uv)")
    Assertion.eq(_offered(matrix, "jccs", env), [f"uv tool install --force --with jccs-{GHOST_ADDON} {DISTRIBUTION_NAME}"], "addon installer")


def JT_install_pip_venv() -> None:
    """
        A virtual environment made by `python -m venv` (so it has pip): `pypi (pip)`, and its own pip for the addon.

        Returns
        ----------
        None
            Nothing.
    """
    matrix: Matrix = _matrix()
    venv: Path = matrix.root / "venv"
    created: subprocess.CompletedProcess[str] = _command([matrix.python, "-m", "venv", str(venv)])
    installed: subprocess.CompletedProcess[str] = _command(["uv", "pip", "install", "--python", str(venv / "bin" / "python"), str(matrix.wheel)], env=_installer_env())
    Assertion.eq((created.returncode, installed.returncode), (0, 0), f"venv: {created.stderr} {installed.stderr}")
    env: dict[str, str] = _env(matrix, "venv", venv / "bin")
    _common(_doctor(matrix, "jccs", env), "pypi (pip)")
    offered: list[str] = _offered(matrix, "jccs", env)
    Assertion(len(offered) == 1 and offered[0].startswith(str(venv / "bin" / "python")) and offered[0].endswith(f" -m pip install jccs-{GHOST_ADDON}"),
              f"addon installer: {offered}")


def JT_install_pip_user() -> None:
    """
        A `pip install --user` layout (`PYTHONUSERBASE`, the Python outside any virtual environment): `pypi` with no
        known installer, so the addon gets a hint and no repair is offered.

        Returns
        ----------
        None
            Nothing.
    """
    matrix: Matrix = _matrix()
    base: Path = matrix.root / "user-base"
    site: str = _command([matrix.python, "-c", "import site; print(site.getusersitepackages())"], env={**_installer_env(), "PYTHONUSERBASE": str(base)}).stdout.strip()
    installed: subprocess.CompletedProcess[str] = _command(["uv", "pip", "install", "--target", site, str(matrix.wheel)], env=_installer_env())
    Assertion.eq(installed.returncode, 0, f"uv pip install --target: {installed.stderr}")
    launcher: Path = base / "bin" / "jccs"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(f"#!{matrix.python}\nimport sys\nfrom sources.application import run\nsys.exit(run())\n", encoding="utf-8")
    launcher.chmod(0o755)
    env: dict[str, str] = _env(matrix, "user", base / "bin", PYTHONUSERBASE=str(base))
    checks: dict[str, Any] = _doctor(matrix, "jccs", env)
    _common(checks, "pypi")
    Assertion.eq(checks.get("addons.project", {}).get("level"), "hint", "no installer, no repair")
    Assertion.eq(_offered(matrix, "jccs", env), [], "nothing offered")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Opt-in test group of the install-method matrix of `jccs doctor` (plan 29, section 6.3).
JTT_JCCS_DOCTOR_Install: JarTest = JarTest()
JTT_JCCS_DOCTOR_Install.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_DOCTOR_Install.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_DOCTOR_Install))
