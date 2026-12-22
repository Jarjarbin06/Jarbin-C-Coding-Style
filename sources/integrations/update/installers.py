import hashlib
import importlib.util
import os
import platform as platform_module
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from sources.constants import (
    ARCHIVE_LAUNCHER,
    ARCHIVE_MACHINES,
    ARCHIVE_PYTHON_DIRECTORY,
    BACKUP_DIRECTORY_NAME,
    DISTRIBUTION_NAME,
    GIT_TIMEOUT,
    INSTALLER_PIP,
    INSTALLER_PIPX,
    INSTALLER_UV,
    METHOD_ARCHIVE,
    METHOD_GIT,
    METHOD_RELEASE,
    PIPX_METADATA_FILE,
    UI_EXTRA_MODULE,
    UV_TOOL_RECEIPT_FILE,
)
from sources.errors.environment import ProjectEnvironmentError
from sources.integrations.git.repository import run_git
from sources.integrations.update.addons import AddonDistribution
from sources.integrations.update.releases import Fetcher, Release, git_tag_releases, github_releases, pypi_releases
from sources.integrations.update.state import PreviousInstall


METHOD_PYPI: str = "pypi"
METHOD_UNKNOWN: str = "unknown"

# Optional extra of `jccs ui`, and the module that tells whether it is installed (plan 12 section 3.4, DIST-09).
UI_EXTRA: str = "ui"

# Longest time given to an installer, in seconds.
INSTALL_TIMEOUT: float = 900.0

# Name of the platform in the GitHub release assets (`jccs-<version>-<os>[.exe]`).
PLATFORM_NAMES: tuple[tuple[str, str], ...] = (("linux", "linux"), ("darwin", "macos"), ("win", "windows"))

# Runs a command (argument list, working directory) and returns (exit code, output); injectable for tests.
CommandRunner = Callable[[list[str], Path | None], tuple[int, str]]


@dataclass(frozen=True, slots=True)
class InstallTarget:
    """
        How the running JCCS is installed.
        (dataclass)

        Attributes
        ----------
        method : str
            "git", "pypi", "github-release", "archive" or "unknown".
        installer : str | None
            "pipx", "uv" or "pip" for a PyPI install.
        location : Path
            Repository root (git), Python prefix (pypi), executable (github-release) or the folder of the archive
            (archive: the parent of `bin/jccs` and `python/`).
        problem : str | None
            Why this installation cannot be updated by JCCS (None when it can).
    """

    method: str
    installer: str | None
    location: Path
    problem: str | None = None


def run_command(arguments: list[str], directory: Path | None) -> tuple[int, str]:
    """
        Run a command with an argument list (no shell) and a timeout.

        Parameters
        ----------
        arguments : list[str]
            Command and arguments.
        directory : Path | None
            Working directory.

        Returns
        ----------
        tuple[int, str]
            Exit code and combined output.
    """
    try:
        completed: subprocess.CompletedProcess[bytes] = subprocess.run(arguments, cwd=directory, capture_output=True, timeout=INSTALL_TIMEOUT, check=False)
    except FileNotFoundError:
        return 127, f"{arguments[0]}: command not found"
    except subprocess.TimeoutExpired:
        return 124, f"{arguments[0]} timed out after {INSTALL_TIMEOUT:g} s"
    return completed.returncode, (completed.stdout + completed.stderr).decode("utf-8", "replace")


def ui_extra_installed() -> bool:
    """
        Whether the `[ui]` extra is installed (Textual importable), so that `update` keeps it (plan 12 section 3.4).

        Returns
        ----------
        bool
            True when Textual can be imported.
    """
    try:
        return importlib.util.find_spec(UI_EXTRA_MODULE) is not None
    except (ImportError, ValueError):
        return False


def requirement(version: str, ui_extra: bool) -> str:
    """
        PyPI requirement of a version, with the `[ui]` extra when it is kept.

        Parameters
        ----------
        version : str
            Version.
        ui_extra : bool
            Whether the `[ui]` extra is installed.

        Returns
        ----------
        str
            e.g. `jarbin-c-coding-style[ui]==3.0.0`.
    """
    return f"{DISTRIBUTION_NAME}[{UI_EXTRA}]=={version}" if ui_extra else f"{DISTRIBUTION_NAME}=={version}"


def platform_name(platform: str = sys.platform) -> str | None:
    """
        Platform name used in release asset names.

        Parameters
        ----------
        platform : str
            sys.platform value.

        Returns
        ----------
        str | None
            "linux", "macos", "windows", or None for another platform.
    """
    return next((name for prefix, name in PLATFORM_NAMES if platform.startswith(prefix)), None)


def asset_name(version: str, platform: str = sys.platform) -> str | None:
    """
        Name of the release binary of a version for a platform (plan 12: `jccs-<version>-<os>[.exe]`).

        Parameters
        ----------
        version : str
            Version.
        platform : str
            sys.platform value.

        Returns
        ----------
        str | None
            The asset name, or None for an unsupported platform.
    """
    name: str | None = platform_name(platform)
    if name is None:
        return None
    return f"jccs-{version}-{name}" + (".exe" if name == "windows" else "")


def archive_asset_name(version: str, platform: str = sys.platform, machine: str | None = None) -> str | None:
    """
        Name of the portable archive of a version for a platform (plan 33: `jccs-<version>-linux-x86_64.tar.gz`).

        Parameters
        ----------
        version : str
            Version.
        platform : str
            sys.platform value.
        machine : str | None
            `platform.machine()` value (None: this machine).

        Returns
        ----------
        str | None
            The asset name, or None for a platform without archive (anything but Linux x86_64).
    """
    name: str | None = ARCHIVE_MACHINES.get((machine if machine is not None else platform_module.machine()).lower())
    if platform_name(platform) != "linux" or name is None:
        return None
    return f"jccs-{version}-linux-{name}.tar.gz"


def archive_root(prefix: str = sys.prefix) -> Path | None:
    """
        Folder of the portable archive that holds the running JCCS: the parent of the embedded CPython (`sys.prefix`),
        when it also holds the launcher `bin/jccs`.

        Parameters
        ----------
        prefix : str
            sys.prefix.

        Returns
        ----------
        Path | None
            The folder, or None when JCCS does not run from an archive.
    """
    python: Path = Path(prefix)
    root: Path = python.parent
    if python.name != ARCHIVE_PYTHON_DIRECTORY or not (root / ARCHIVE_LAUNCHER).is_file():
        return None
    return root


def detect_install(
        source: str,
        root: Path,
        *,
        prefix: str = sys.prefix,
        base_prefix: str = sys.base_prefix,
        frozen: bool = bool(getattr(sys, "frozen", False)),
        executable: str = sys.executable,
) -> InstallTarget:
    """
        Install method of the running JCCS (build_info source, plan 12) and, for PyPI, the installer that owns
        it (pipx venv, uv tool, or a virtual environment for pip). pipx and uv are known by the file they write in their
        environment (`PIPX_METADATA_FILE`, `UV_TOOL_RECEIPT_FILE`), else by their default folder names, so that a moved
        `PIPX_HOME` or `UV_TOOL_DIR` is still recognised.

        Parameters
        ----------
        source : str
            build_info source ("git", "pypi", "github-release", "unknown").
        root : Path
            JCCS installation root.
        prefix : str
            sys.prefix.
        base_prefix : str
            sys.base_prefix.
        frozen : bool
            Whether JCCS runs as a standalone binary.
        executable : str
            sys.executable.

        Returns
        ----------
        InstallTarget
            The target.
    """
    if source == METHOD_GIT:
        return InstallTarget(METHOD_GIT, None, root)
    if source == METHOD_PYPI:
        parts: tuple[str, ...] = Path(prefix).parts
        if (Path(prefix) / PIPX_METADATA_FILE).is_file() or any(parts[index:index + 2] == ("pipx", "venvs") for index in range(len(parts))):
            return InstallTarget(METHOD_PYPI, INSTALLER_PIPX, Path(prefix))
        if (Path(prefix) / UV_TOOL_RECEIPT_FILE).is_file() or any(parts[index:index + 2] == ("uv", "tools") for index in range(len(parts))):
            return InstallTarget(METHOD_PYPI, INSTALLER_UV, Path(prefix))
        if prefix != base_prefix:
            return InstallTarget(METHOD_PYPI, INSTALLER_PIP, Path(prefix))
        return InstallTarget(METHOD_PYPI, None, Path(prefix), "JCCS is installed in the system Python; jccs does not modify it (no sudo)")
    if source == METHOD_ARCHIVE:
        root: Path | None = archive_root(prefix)
        if root is None:
            return InstallTarget(METHOD_ARCHIVE, None, Path(prefix), "this archive install has no bin/jccs next to its python folder")
        return InstallTarget(METHOD_ARCHIVE, None, root)
    if source == METHOD_RELEASE:
        if not frozen:
            return InstallTarget(METHOD_RELEASE, None, Path(executable), "this GitHub release is not a standalone binary")
        return InstallTarget(METHOD_RELEASE, None, Path(executable))
    return InstallTarget(METHOD_UNKNOWN, None, root, "the install method is unknown (no git checkout, no release information)")


def manual_command(target: InstallTarget, version: str, ui_extra: bool | None = None) -> str:
    """
        Command a user can run to install a version by hand.

        Parameters
        ----------
        target : InstallTarget
            The installation.
        version : str
            Version.
        ui_extra : bool | None
            Whether the `[ui]` extra is kept (default: whether it is installed).

        Returns
        ----------
        str
            The command.
    """
    if target.method == METHOD_GIT:
        return f"git -C {target.location} fetch --tags origin && git -C {target.location} checkout v{version}"
    if target.method == METHOD_ARCHIVE:
        return f"download {archive_asset_name(version) or 'the archive'} from https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/releases/tag/v{version}"
    if target.method == METHOD_RELEASE:
        return f"download {asset_name(version) or 'the binary'} from https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/releases/tag/v{version}"
    keep: bool = ui_extra_installed() if ui_extra is None else ui_extra
    return f"pipx install --force '{requirement(version, True)}'" if keep else f"pipx install --force {requirement(version, False)}"


def available_releases(target: InstallTarget, fetch: Fetcher, environment: Mapping[str, str], git_timeout: float = GIT_TIMEOUT) -> list[Release]:
    """
        Releases this installation can move to: tags of the git remote, PyPI releases, or GitHub releases.

        Parameters
        ----------
        target : InstallTarget
            The installation.
        fetch : Fetcher
            HTTP fetcher.
        environment : Mapping[str, str]
            Process environment.
        git_timeout : float
            Seconds before `git ls-remote` of a git checkout is stopped (`doctor` uses DOCTOR_HTTP_TIMEOUT).

        Returns
        ----------
        list[Release]
            The releases.

        Raises
        ----------
        ProjectEnvironmentError
            Network or git failure.
    """
    if target.method == METHOD_GIT:
        output: str = run_git(target.location, "ls-remote", "--tags", "--refs", "origin", environment=environment, timeout=git_timeout).decode("utf-8", "replace")
        tags: list[str] = [line.split("refs/tags/", 1)[1] for line in output.splitlines() if "refs/tags/" in line]
        return git_tag_releases(tags)
    if target.method in (METHOD_RELEASE, METHOD_ARCHIVE):
        return github_releases(fetch, environment)
    return pypi_releases(fetch, environment)


def _install_git(target: InstallTarget, release: Release, environment: Mapping[str, str], runner: CommandRunner, keep_extra: bool = False) -> str:
    """
        Move a git checkout to a release tag (refused when the working tree has changes), then sync the
        dependencies with uv.

        Parameters
        ----------
        target : InstallTarget
            The installation.
        release : Release
            Target release.
        environment : Mapping[str, str]
            Process environment.
        runner : CommandRunner
            Command runner (uv).
        keep_extra : bool
            Whether packages outside the lock file (installed addons) are kept by `uv sync --inexact`.

        Returns
        ----------
        str
            Commit checked out before the change.

        Raises
        ----------
        ProjectEnvironmentError
            Local changes, unknown tag, or git failure.
    """
    root: Path = target.location
    if run_git(root, "status", "--porcelain", "--untracked-files=no", environment=environment).strip():
        raise ProjectEnvironmentError(f"The JCCS checkout '{root}' has local changes.", "Commit or stash them, then run jccs update again.")
    previous: str = run_git(root, "rev-parse", "HEAD", environment=environment).decode().strip()
    run_git(root, "fetch", "--tags", "--quiet", "origin", environment=environment)
    run_git(root, "checkout", "--quiet", "--end-of-options", f"refs/tags/{release.tag}", environment=environment)
    _sync_dependencies(root, runner, keep_extra=keep_extra)
    return previous


def _sync_dependencies(root: Path, runner: CommandRunner, ui_extra: bool | None = None, keep_extra: bool = False) -> None:
    """
        Sync the virtual environment of a git checkout (`uv sync`, with `--extra ui` when the extra is installed,
        and `--inexact` when addons are installed in it so that they stay, plan 18 section 11.8), when uv is
        available.

        Parameters
        ----------
        root : Path
            Repository root.
        runner : CommandRunner
            Command runner.
        ui_extra : bool | None
            Whether the `[ui]` extra is kept (default: whether it is installed).
        keep_extra : bool
            Whether packages outside the lock file (installed addons) are kept (`--inexact`).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectEnvironmentError
            uv failed.
    """
    if shutil.which("uv") is None:
        return
    extra: list[str] = ["--extra", UI_EXTRA] if (ui_extra_installed() if ui_extra is None else ui_extra) else []
    inexact: list[str] = ["--inexact"] if keep_extra else []
    code, output = runner(["uv", "sync", *extra, *inexact], root)
    if code != 0:
        raise ProjectEnvironmentError(f"uv sync failed in '{root}': {output.strip().splitlines()[-1] if output.strip() else code}.", "Run make update in the checkout.")


def addon_requirement(addon: AddonDistribution, version: str) -> str:
    """
        Requirement an addon is installed again with after an update (plan 18, section 11.8): the same version when it
        accepts the new JCCS, else the distribution alone (the installer picks the newest compatible one).

        Parameters
        ----------
        addon : AddonDistribution
            The addon.
        version : str
            New JCCS version.

        Returns
        ----------
        str
            `jccs-python==1.0.0` or `jccs-python`.
    """
    return addon.pinned if addon.accepts(version) else addon.distribution


def reinject_command(addon: AddonDistribution, version: str) -> list[str]:
    """
        `pipx inject` command that puts an addon back into the pipx venv of JCCS after `pipx install --force`.

        Parameters
        ----------
        addon : AddonDistribution
            The addon.
        version : str
            New JCCS version.

        Returns
        ----------
        list[str]
            The command.
    """
    return ["pipx", "inject", DISTRIBUTION_NAME, addon_requirement(addon, version)]


def _reinject(addons: Sequence[AddonDistribution], version: str, runner: CommandRunner) -> tuple[str, ...]:
    """
        Inject every addon again into the pipx venv (ADD-22): a failure is collected, never raised, so the update
        itself is never undone.

        Parameters
        ----------
        addons : Sequence[AddonDistribution]
            Addons injected before the update.
        version : str
            New JCCS version.
        runner : CommandRunner
            Command runner.

        Returns
        ----------
        tuple[str, ...]
            The exact commands that failed, to run by hand.
    """
    failed: list[str] = []
    for addon in addons:
        command: list[str] = reinject_command(addon, version)
        code, _ = runner(command, None)
        if code != 0:
            failed.append(" ".join(command))
    return tuple(failed)


def _install_pypi(target: InstallTarget, version: str, runner: CommandRunner, ui_extra: bool | None = None,
                  addons: Sequence[AddonDistribution] = ()) -> tuple[str, ...]:
    """
        Install a PyPI version with the installer that owns this installation, keeping the `[ui]` extra when it is
        installed (plan 12 section 3.4: `pipx install --force` drops injected packages otherwise) and the addons
        (plan 18 section 11.8): uv reinstalls with one `--with` per addon, pipx injects them again afterwards.

        Parameters
        ----------
        target : InstallTarget
            The installation.
        version : str
            Version.
        runner : CommandRunner
            Command runner.
        ui_extra : bool | None
            Whether the `[ui]` extra is kept (default: whether it is installed).
        addons : Sequence[AddonDistribution]
            Addons installed next to JCCS (pip keeps them in the environment).

        Returns
        ----------
        tuple[str, ...]
            `pipx inject` commands that failed (the update is kept; they are reported).

        Raises
        ----------
        ProjectEnvironmentError
            The installer is missing or failed.
    """
    wanted: str = requirement(version, ui_extra_installed() if ui_extra is None else ui_extra)
    with_addons: list[str] = [argument for addon in addons for argument in ("--with", addon_requirement(addon, version))]
    commands: dict[str, list[str]] = {
        INSTALLER_PIPX: ["pipx", "install", "--force", wanted],
        INSTALLER_UV: ["uv", "tool", "install", "--force", *with_addons, wanted],
        INSTALLER_PIP: [str(target.location / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")), "-m", "pip", "install", wanted],
    }
    command: list[str] = commands[target.installer or INSTALLER_PIP]
    if command[0] in ("pipx", "uv") and shutil.which(command[0]) is None:
        raise ProjectEnvironmentError(f"{command[0]} is not on the PATH.", f"Install it, or run: {' '.join(command)}")
    code, output = runner(command, None)
    if code != 0:
        tail: str = output.strip().splitlines()[-1] if output.strip() else f"exit {code}"
        raise ProjectEnvironmentError(f"{command[0]} failed: {tail}", f"Run it by hand: {' '.join(command)}")
    if target.installer == INSTALLER_PIPX:
        return _reinject(addons, version, runner)
    return ()


def _sha256_of(text: str) -> str | None:
    """
        Hash of a `.sha256` file (`<hex>` or `<hex>  <name>`).

        Parameters
        ----------
        text : str
            File content.

        Returns
        ----------
        str | None
            The lowercase hash, or None when the file is not a SHA-256 file.
    """
    token: str = text.strip().split()[0].lower() if text.strip() else ""
    return token if len(token) == 64 and all(character in "0123456789abcdef" for character in token) else None


def _replace_binary(executable: Path, content: bytes) -> None:
    """
        Replace the running executable atomically (on Windows the running file is renamed first).

        Parameters
        ----------
        executable : Path
            The executable.
        content : bytes
            New binary.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectEnvironmentError
            No write permission.
    """
    directory: Path = executable.parent
    if not os.access(directory, os.W_OK):
        raise ProjectEnvironmentError(f"No write permission on '{directory}'.", "Reinstall JCCS where you can write, or replace the binary yourself (jccs never uses sudo).")
    descriptor, temporary = tempfile.mkstemp(dir=directory, prefix=".jccs-update-")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, stat.S_IMODE(executable.stat().st_mode) | stat.S_IXUSR)
        if os.name == "nt":
            os.replace(executable, executable.with_name(executable.name + ".old"))
        os.replace(temporary, executable)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _install_release(target: InstallTarget, release: Release, current_version: str, fetch: Fetcher, state_directory: Path) -> str:
    """
        Replace a standalone binary by the release asset of this platform, after checking its SHA-256 against
        the `.sha256` file of the release; the current binary is kept for --rollback.

        Parameters
        ----------
        target : InstallTarget
            The installation.
        release : Release
            Target release.
        current_version : str
            Running version.
        fetch : Fetcher
            HTTP fetcher.
        state_directory : Path
            Update state directory.

        Returns
        ----------
        str
            Path of the kept binary.

        Raises
        ----------
        ProjectEnvironmentError
            Missing asset or checksum, checksum mismatch, or no write permission.
    """
    name: str | None = asset_name(release.version.text)
    if name is None:
        raise ProjectEnvironmentError(f"No release binary for this platform ({sys.platform}).")
    if name not in release.assets or f"{name}.sha256" not in release.assets:
        raise ProjectEnvironmentError(f"Release {release.tag} has no {name} with its {name}.sha256.")
    expected: str | None = _sha256_of(fetch(release.assets[f"{name}.sha256"]).decode("utf-8", "replace"))
    if expected is None:
        raise ProjectEnvironmentError(f"{name}.sha256 of release {release.tag} is not a SHA-256 checksum.")
    binary: bytes = fetch(release.assets[name])
    if hashlib.sha256(binary).hexdigest() != expected:
        raise ProjectEnvironmentError(f"Checksum mismatch for {name}: the download is corrupted or tampered with.", "Nothing was replaced.")
    backups: Path = state_directory / BACKUP_DIRECTORY_NAME
    backups.mkdir(parents=True, exist_ok=True)
    kept: Path = backups / (asset_name(current_version) or f"jccs-{current_version}")
    shutil.copy2(target.location, kept)
    _replace_binary(target.location, binary)
    return str(kept)


def _extract_archive(content: bytes, destination: Path) -> Path:
    """
        Unpack an archive asset into an empty folder (tar `data` filter: no absolute path, no link out of the folder)
        and return its single top folder, which must hold the launcher and the embedded CPython.

        Parameters
        ----------
        content : bytes
            The `.tar.gz` asset.
        destination : Path
            An empty folder.

        Returns
        ----------
        Path
            The unpacked archive folder.

        Raises
        ----------
        ProjectEnvironmentError
            Not an archive of JCCS.
    """
    with tempfile.TemporaryFile() as stream:
        stream.write(content)
        stream.seek(0)
        try:
            with tarfile.open(fileobj=stream, mode="r:gz") as archive:
                archive.extractall(destination, filter="data")
        except (tarfile.TarError, OSError, ValueError) as error:
            raise ProjectEnvironmentError(f"The archive cannot be unpacked: {error}.", "Nothing was replaced.") from error
    folders: list[Path] = [path for path in destination.iterdir() if path.is_dir()]
    if len(folders) != 1 or not (folders[0] / ARCHIVE_LAUNCHER).is_file() or not (folders[0] / ARCHIVE_PYTHON_DIRECTORY).is_dir():
        raise ProjectEnvironmentError(f"The archive does not hold one folder with {ARCHIVE_LAUNCHER} and {ARCHIVE_PYTHON_DIRECTORY}/.", "Nothing was replaced.")
    return folders[0]


def _swap_folder(root: Path, replacement: Path, kept: Path) -> None:
    """
        Put a folder in the place of the archive folder: the current folder is renamed next to it, the replacement takes
        its name (two renames on the same file system), then the old folder moves to `kept` (copied when `kept` is on
        another file system). The running process keeps its open files.

        Parameters
        ----------
        root : Path
            The archive folder.
        replacement : Path
            The new folder, on the same file system as `root`.
        kept : Path
            Where the current folder is kept (replaced when it exists).

        Returns
        ----------
        None
            Nothing.
    """
    aside: Path = root.with_name(f".{root.name}.old")
    shutil.rmtree(aside, ignore_errors=True)
    os.rename(root, aside)
    try:
        os.rename(replacement, root)
    except OSError:
        os.rename(aside, root)
        raise
    shutil.rmtree(kept, ignore_errors=True)
    kept.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(aside), str(kept))


def _install_archive(target: InstallTarget, release: Release, current_version: str, fetch: Fetcher, state_directory: Path) -> str:
    """
        Replace the folder of a portable archive by the archive of a release (plan 33, ARCH-06), after checking its
        SHA-256 against the `.sha256` file of the release; the current folder is kept for --rollback.

        Parameters
        ----------
        target : InstallTarget
            The installation (`location`: the archive folder).
        release : Release
            Target release.
        current_version : str
            Running version.
        fetch : Fetcher
            HTTP fetcher.
        state_directory : Path
            Update state directory.

        Returns
        ----------
        str
            Path of the kept folder.

        Raises
        ----------
        ProjectEnvironmentError
            Missing asset or checksum, checksum mismatch, a bad archive, or no write permission.
    """
    name: str | None = archive_asset_name(release.version.text)
    if name is None:
        raise ProjectEnvironmentError(f"No release archive for this platform ({sys.platform}, {platform_module.machine()}).")
    if name not in release.assets or f"{name}.sha256" not in release.assets:
        raise ProjectEnvironmentError(f"Release {release.tag} has no {name} with its {name}.sha256.")
    expected: str | None = _sha256_of(fetch(release.assets[f"{name}.sha256"]).decode("utf-8", "replace"))
    if expected is None:
        raise ProjectEnvironmentError(f"{name}.sha256 of release {release.tag} is not a SHA-256 checksum.")
    content: bytes = fetch(release.assets[name])
    if hashlib.sha256(content).hexdigest() != expected:
        raise ProjectEnvironmentError(f"Checksum mismatch for {name}: the download is corrupted or tampered with.", "Nothing was replaced.")
    root: Path = target.location
    if not os.access(root.parent, os.W_OK):
        raise ProjectEnvironmentError(f"No write permission on '{root.parent}'.", "Unpack the new archive yourself (jccs never uses sudo).")
    staging: Path = Path(tempfile.mkdtemp(dir=root.parent, prefix=".jccs-update-"))
    try:
        unpacked: Path = _extract_archive(content, staging)
        kept: Path = state_directory / BACKUP_DIRECTORY_NAME / f"jccs-{current_version}-archive"
        _swap_folder(root, unpacked, kept)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return str(kept)


def install(
        target: InstallTarget,
        release: Release,
        current_version: str,
        *,
        fetch: Fetcher,
        runner: CommandRunner,
        environment: Mapping[str, str],
        state_directory: Path,
        addons: Sequence[AddonDistribution] = (),
) -> tuple[PreviousInstall, tuple[str, ...]]:
    """
        Install a release with the method of this installation, keeping the addons of a pipx or uv install (plan 18,
        section 11.8).

        Parameters
        ----------
        target : InstallTarget
            The installation.
        release : Release
            Target release.
        current_version : str
            Running version.
        fetch : Fetcher
            HTTP fetcher.
        runner : CommandRunner
            Command runner.
        environment : Mapping[str, str]
            Process environment.
        state_directory : Path
            Update state directory.
        addons : Sequence[AddonDistribution]
            Addons installed next to JCCS.

        Returns
        ----------
        tuple[PreviousInstall, tuple[str, ...]]
            What --rollback needs to come back, and the `pipx inject` commands that failed.

        Raises
        ----------
        ProjectEnvironmentError
            The installation cannot be updated, or the update failed.
    """
    if target.problem is not None:
        raise ProjectEnvironmentError(f"Cannot update: {target.problem}.", f"Install it yourself: {manual_command(target, release.version.text)}")
    if target.method == METHOD_GIT:
        return PreviousInstall(current_version, METHOD_GIT, _install_git(target, release, environment, runner, bool(addons))), ()
    if target.method == METHOD_RELEASE:
        return PreviousInstall(current_version, METHOD_RELEASE, _install_release(target, release, current_version, fetch, state_directory)), ()
    if target.method == METHOD_ARCHIVE:
        return PreviousInstall(current_version, METHOD_ARCHIVE, _install_archive(target, release, current_version, fetch, state_directory)), ()
    failed: tuple[str, ...] = _install_pypi(target, release.version.text, runner, addons=addons)
    return PreviousInstall(current_version, METHOD_PYPI), failed


def restore(target: InstallTarget, previous: PreviousInstall, *, runner: CommandRunner, environment: Mapping[str, str],
            addons: Sequence[AddonDistribution] = ()) -> tuple[str, ...]:
    """
        Go back to the installation recorded before the last update (`--rollback`), keeping the addons of a pipx or
        uv install.

        Parameters
        ----------
        target : InstallTarget
            The installation.
        previous : PreviousInstall
            What was installed before.
        runner : CommandRunner
            Command runner.
        environment : Mapping[str, str]
            Process environment.
        addons : Sequence[AddonDistribution]
            Addons installed next to JCCS.

        Returns
        ----------
        tuple[str, ...]
            `pipx inject` commands that failed.

        Raises
        ----------
        ProjectEnvironmentError
            The method changed since, the kept binary is missing, or the reinstall failed.
    """
    if target.problem is not None:
        raise ProjectEnvironmentError(f"Cannot roll back: {target.problem}.")
    if previous.method != target.method:
        raise ProjectEnvironmentError(f"The previous version was installed with {previous.method}, this one with {target.method}.", "Reinstall it by hand.")
    if target.method == METHOD_GIT:
        if run_git(target.location, "status", "--porcelain", "--untracked-files=no", environment=environment).strip():
            raise ProjectEnvironmentError(f"The JCCS checkout '{target.location}' has local changes.", "Commit or stash them first.")
        run_git(target.location, "checkout", "--quiet", "--end-of-options", previous.reference, environment=environment)
        _sync_dependencies(target.location, runner, keep_extra=bool(addons))
    elif target.method == METHOD_RELEASE:
        kept: Path = Path(previous.reference)
        if not kept.is_file():
            raise ProjectEnvironmentError(f"The kept binary '{kept}' is missing.")
        _replace_binary(target.location, kept.read_bytes())
    elif target.method == METHOD_ARCHIVE:
        folder: Path = Path(previous.reference)
        if not (folder / ARCHIVE_LAUNCHER).is_file():
            raise ProjectEnvironmentError(f"The kept archive folder '{folder}' is missing.")
        staging: Path = Path(tempfile.mkdtemp(dir=target.location.parent, prefix=".jccs-rollback-"))
        try:
            copy: Path = staging / target.location.name
            shutil.copytree(folder, copy, symlinks=True)
            _swap_folder(target.location, copy, folder)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    else:
        return _install_pypi(target, previous.version, runner, addons=addons)
    return ()
