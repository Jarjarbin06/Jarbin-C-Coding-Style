import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.cli.parser import ArgumentParser
from sources.constants import (
    DEFAULT_GITHUB_API_URL,
    DEFAULT_GITHUB_RAW_URL,
    DEFAULT_PYPI_URL,
    DISTRIBUTION_NAME,
    GITHUB_REPOSITORY,
    PIPX_METADATA_FILE,
    ROOT_COMMAND,
    UV_TOOL_RECEIPT_FILE,
)
from jccs_api import API_REVISION, API_VERSION
from sources.enums import ExitCode
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UsageError
from sources.integrations.update.installers import (
    archive_asset_name,
    archive_root,
    InstallTarget,
    _install_pypi,
    _sync_dependencies,
    reinject_command,
    asset_name,
    detect_install,
    manual_command,
    requirement,
    ui_extra_installed,
)
from sources.integrations.update.releases import Release, changelog_section, parse_release_version, select_latest
from sources.integrations.update.addons import AddonDistribution, incompatible, installed_addons, jccs_constraint
from sources.integrations.update.state import load_state
from sources.services import Services
from sources.subcommands.update.handler import run_update
from sources.utils.build_info import BuildInfo
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# CHANGELOG.md published with the fake releases.
CHANGELOG: str = "# Changelog\n\n## [2.1.0] - 2026-12-20\n\n- New rules.\n\n## 2.0.0\n\n- First release.\n"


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


def _build(source: str, version: str = "2.0.0") -> BuildInfo:
    """
        Build information of a fake installation.

        Parameters
        ----------
        source : str
            Install method.
        version : str
            Installed version.

        Returns
        ----------
        BuildInfo
            The information.
    """
    return BuildInfo(source, version, "2026-12-01", "abc", None, "CPython", "3.12", "Linux x86_64")


def _fetcher(extra: dict[str, bytes] | None = None) -> Callable[[str], bytes]:
    """
        Fake network: PyPI has 2.0.0, 2.1.0, 2.2.0b1 and a yanked 3.0.0; the changelog is published at v2.1.0.

        Parameters
        ----------
        extra : dict[str, bytes] | None
            More URLs.

        Returns
        ----------
        Callable[[str], bytes]
            The fetcher.
    """
    files: dict[str, bytes] = {
        f"{DEFAULT_PYPI_URL}/{DISTRIBUTION_NAME}/json": json.dumps({"releases": {
            "2.0.0": [{"yanked": False}], "2.1.0": [{"yanked": False}], "2.2.0b1": [{"yanked": False}],
            "3.0.0": [{"yanked": True}], "not-a-version": [{"yanked": False}],
        }}).encode(),
        f"{DEFAULT_GITHUB_RAW_URL}/{GITHUB_REPOSITORY}/v2.1.0/CHANGELOG.md": CHANGELOG.encode(),
        **(extra or {}),
    }

    def fetch(url: str) -> bytes:
        if url not in files:
            raise ProjectEnvironmentError(f"Cannot download {url}: HTTP 404.")
        return files[url]

    return fetch


class _Runner:
    """
        Fake command runner recording the commands.

        Attributes
        ----------
        commands : list[list[str]]
            Commands run.
    """

    def __init__(self) -> None:
        """
            Create the runner.

            Returns
            ----------
            None
                Nothing.
        """
        self.commands: list[list[str]] = []

    def __call__(self, arguments: list[str], directory: Path | None) -> tuple[int, str]:
        """
            Record a command.

            Parameters
            ----------
            arguments : list[str]
                Command.
            directory : Path | None
                Working directory.

            Returns
            ----------
            tuple[int, str]
                Success.
        """
        self.commands.append(arguments)
        return 0, ""


def _update(argv: list[str], state_home: str, *, build: BuildInfo, target: InstallTarget, fetch: Callable[[str], bytes], runner: _Runner) -> tuple[ExitCode, str]:
    """
        Run `jccs update` with fakes.

        Parameters
        ----------
        argv : list[str]
            Arguments after `update`.
        state_home : str
            XDG_STATE_HOME.
        build : BuildInfo
            Installed build.
        target : InstallTarget
            Install method.
        fetch : Callable[[str], bytes]
            Fake network.
        runner : _Runner
            Fake runner.

        Returns
        ----------
        tuple[ExitCode, str]
            Exit code and stdout.
    """
    stdout: io.StringIO = io.StringIO()
    environment: dict[str, str] = {"XDG_STATE_HOME": state_home, "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": state_home}
    services: Services = Services(io.StringIO(), stdout, io.StringIO(), environment, Path(state_home))
    parsed = ArgumentParser(ROOT_COMMAND).parse(["update", *argv])
    code: ExitCode = run_update(parsed, services, fetch=fetch, runner=runner, build=build, target=target)
    return code, stdout.getvalue()


def JT_update_versions() -> None:
    """
        Release versions: semver and PEP 440 pre-releases ordered before the final release; channels; changelog.

        Returns
        ----------
        None
            Nothing.
    """
    ordered = [parse_release_version(text) for text in ("2.0.0", "v2.1.0-alpha.1", "2.1.0b1", "2.1.0-rc.2", "2.1.0", "v10.0.0")]
    Assertion(all(item is not None for item in ordered) and ordered == sorted(ordered), "version order wrong")  # type: ignore[type-var]
    Assertion(parse_release_version("2.1.0-beta.1").prerelease and not parse_release_version("2.1.0").prerelease, "pre-release flag")  # type: ignore[union-attr]
    Assertion(parse_release_version("latest") is None and parse_release_version("2.1") is None, "invalid version accepted")
    releases = [Release(parse_release_version(text), f"v{text}", parse_release_version(text).prerelease) for text in ("2.0.0", "2.1.0", "2.2.0rc1")]  # type: ignore[arg-type,union-attr]
    Assertion(select_latest(releases, beta=False).tag == "v2.1.0" and select_latest(releases, beta=True).tag == "v2.2.0rc1", "channels")  # type: ignore[union-attr]
    section = changelog_section(CHANGELOG, parse_release_version("2.1.0"))  # type: ignore[arg-type]
    Assertion(section is not None and section.startswith("## [2.1.0]") and "New rules" in section and "First release" not in section, "changelog section")


def JT_update_detect() -> None:
    """
        Install method and installer detection, by folder names and by the file pipx or uv writes in a moved
        environment (found by the install matrix of plan 29).

        Returns
        ----------
        None
            Nothing.
    """
    root: Path = Path("/opt/jccs")
    Assertion.eq(detect_install("pypi", root, prefix="/home/u/.local/pipx/venvs/jarbin-c-coding-style", base_prefix="/usr").installer, "pipx", "pipx")
    Assertion.eq(detect_install("pypi", root, prefix="/home/u/.local/share/uv/tools/jarbin-c-coding-style", base_prefix="/usr").installer, "uv", "uv")
    Assertion.eq(detect_install("pypi", root, prefix="/home/u/venv", base_prefix="/usr").installer, "pip", "venv")
    with tempfile.TemporaryDirectory() as directory:
        moved_pipx: Path = Path(directory) / "pipx-home" / "venvs" / "jarbin-c-coding-style"
        moved_uv: Path = Path(directory) / "tools" / "jarbin-c-coding-style"
        for prefix, marker in ((moved_pipx, PIPX_METADATA_FILE), (moved_uv, UV_TOOL_RECEIPT_FILE)):
            prefix.mkdir(parents=True)
            (prefix / marker).write_text("{}\n", encoding="utf-8")
        Assertion.eq([detect_install("pypi", root, prefix=str(prefix), base_prefix="/usr").installer for prefix in (moved_pipx, moved_uv)],
                     ["pipx", "uv"], "moved PIPX_HOME and UV_TOOL_DIR")
    Assertion("system Python" in (detect_install("pypi", root, prefix="/usr", base_prefix="/usr").problem or ""), "system install accepted")
    Assertion(detect_install("github-release", root, frozen=False).problem is not None, "non-binary release accepted")
    Assertion(detect_install("github-release", root, frozen=True, executable="/opt/jccs/jccs").problem is None, "binary release refused")
    Assertion(detect_install("unknown", root).problem is not None and detect_install("git", root).method == "git", "git/unknown")
    with tempfile.TemporaryDirectory() as directory:
        folder: Path = Path(directory) / "jccs-9.9.9-linux-x86_64"
        (folder / "bin").mkdir(parents=True)
        (folder / "bin" / "jccs").write_text("#!/bin/sh\n", encoding="utf-8")
        (folder / "python").mkdir()
        archive = detect_install("archive", root, prefix=str(folder / "python"))
        Assertion.eq((archive.method, archive.location, archive.problem), ("archive", folder, None), "archive")
        Assertion(detect_install("archive", root, prefix="/usr").problem is not None, "archive without its launcher accepted")
        Assertion(archive_root(str(folder / "python")) == folder and archive_root("/usr") is None, "archive root")


def JT_update_pypi() -> None:
    """
        PyPI: --check (exit 10), channel, confirmation, install command, pin, unpin, rollback, notes.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as state_home:
        venv: InstallTarget = InstallTarget("pypi", "pip", Path(state_home) / "venv")
        runner: _Runner = _Runner()
        options = {"build": _build("pypi"), "target": venv, "fetch": _fetcher(), "runner": runner}
        code, out = _update(["--check"], state_home, **options)
        Assertion(code == ExitCode.UPDATE_AVAILABLE and "update available: 2.1.0 (stable)" in out, "stable check")
        code, out = _update(["--check", "--channel", "beta", "--json"], state_home, **options)
        Assertion(json.loads(out)["latest"] == "2.2.0b1" and load_state(Path(state_home) / "jccs").channel == "stable", "beta check, or --check saved the channel")
        try:
            _update([], state_home, **options)
        except UsageError as error:
            Assertion("--yes" in str(error), "no hint")
        else:
            Assertion(False, "updated without a terminal and without --yes")
        code, out = _update(["--yes"], state_home, **options)
        Assertion(code == ExitCode.OK and "from 2.0.0 to 2.1.0" in out, "update result")
        Assertion(runner.commands[-1][1:] == ["-m", "pip", "install", requirement("2.1.0", ui_extra_installed())], f"install command {runner.commands[-1]}")
        state = load_state(Path(state_home) / "jccs")
        Assertion(state.previous is not None and state.previous.version == "2.0.0", "previous install not recorded")
        options["build"] = _build("pypi", "2.1.0")
        _update(["--pin", "2.1.0"], state_home, **options)
        Assertion(load_state(Path(state_home) / "jccs").pinned == "2.1.0" and len(runner.commands) == 1, "pin on the current version")
        code, out = _update(["--yes", "--channel", "beta"], state_home, **options)
        Assertion("pinned to 2.1.0" in out and len(runner.commands) == 1, "pinned install moved")
        Assertion.eq(_update(["--check", "--channel", "beta"], state_home, **options)[0], ExitCode.OK, "pinned --check not 0")
        code, out = _update(["--pin", "latest", "--channel", "beta", "--yes"], state_home, **options)
        state = load_state(Path(state_home) / "jccs")
        Assertion("to 2.2.0b1" in out and state.pinned is None and state.channel == "beta", "unpin")
        try:
            _update(["--pin", "9.9.9", "--yes"], state_home, **options)
        except UsageError as error:
            Assertion("2.2.0b1" in (error.hint or ""), "recent releases not listed")
        else:
            Assertion(False, "unknown pin accepted")
        options["build"] = _build("pypi", "2.2.0b1")
        code, out = _update(["--rollback", "--yes"], state_home, **options)
        Assertion("to 2.1.0" in out and runner.commands[-1][-1] == requirement("2.1.0", ui_extra_installed()), "rollback")
        code, out = _update(["--notes", "--channel", "stable"], state_home, **options)
        Assertion(out.startswith("## [2.1.0]") and "New rules" in out, "notes")
        try:
            _update(["--rollback", "--yes"], tempfile.mkdtemp(dir=state_home), **options)
        except ProjectEnvironmentError as error:
            Assertion("Nothing to roll back" in str(error), "empty rollback message")
        else:
            Assertion(False, "rollback without history accepted")


def _fake_which(*installed: str) -> Callable[..., str | None]:
    """
        A `shutil.which` that finds the given installers (pipx, uv) whether or not the machine has them, and asks the
        real one for every other name. The runners of these tests are fakes: nothing is ever started.

        Parameters
        ----------
        *installed : str
            Names found.

        Returns
        ----------
        Callable[..., str | None]
            The replacement of shutil.which.
    """
    real: Callable[..., str | None] = shutil.which

    def which(name: str, *args: object, **kwargs: object) -> str | None:
        return f"/usr/bin/{name}" if name in installed else real(name, *args, **kwargs)  # type: ignore[arg-type]

    return which


def JT_update_keeps_ui_extra() -> None:
    """
        The `[ui]` extra is kept by every installer when it is installed, and only then (plan 12 section 3.4).

        Returns
        ----------
        None
            Nothing.
    """
    original: Callable[..., str | None] = shutil.which
    shutil.which = _fake_which("pipx", "uv")  # type: ignore[assignment]
    try:
        with tempfile.TemporaryDirectory() as directory:
            for installer, head in (("pipx", ["pipx", "install", "--force"]), ("uv", ["uv", "tool", "install", "--force"])):
                runner: _Runner = _Runner()
                target: InstallTarget = InstallTarget("pypi", installer, Path(directory))
                for keep in (True, False):
                    _install_pypi(target, "2.1.0", runner, keep)
                    Assertion.eq(runner.commands[-1], [*head, requirement("2.1.0", keep)], f"{installer} command")
            runner = _Runner()
            _install_pypi(InstallTarget("pypi", "pip", Path(directory)), "2.1.0", runner, True)
            Assertion.eq(runner.commands[-1][-1], f"{DISTRIBUTION_NAME}[ui]==2.1.0", "pip keeps the extra")
            _install_pypi(InstallTarget("pypi", "pip", Path(directory)), "2.1.0", runner, False)
            Assertion.eq(runner.commands[-1][-1], f"{DISTRIBUTION_NAME}==2.1.0", "pip without the extra")
            _sync_dependencies(Path(directory), runner, True)
            Assertion.eq(runner.commands[-1], ["uv", "sync", "--extra", "ui"], "checkout keeps the extra")
            _sync_dependencies(Path(directory), runner, False)
            Assertion.eq(runner.commands[-1], ["uv", "sync"], "checkout without the extra")
            target = InstallTarget("pypi", "pipx", Path(directory))
            Assertion.eq(manual_command(target, "2.1.0", True), f"pipx install --force '{DISTRIBUTION_NAME}[ui]==2.1.0'", "manual command with the extra")
            Assertion.eq(manual_command(target, "2.1.0", False), f"pipx install --force {DISTRIBUTION_NAME}==2.1.0", "manual command")
    finally:
        shutil.which = original  # type: ignore[assignment]


def JT_update_release_binary() -> None:
    """
        GitHub release: the binary is replaced only when its SHA-256 matches, the old one is kept for --rollback.

        Returns
        ----------
        None
            Nothing.
    """
    name: str | None = asset_name("2.1.0")
    if name is None:
        Assertion(True, "release binary skipped: no release asset for this platform")
        return
    with tempfile.TemporaryDirectory() as state_home, tempfile.TemporaryDirectory() as install_dir:
        executable: Path = Path(install_dir) / "jccs"
        executable.write_bytes(b"old binary")
        executable.chmod(0o755)
        new: bytes = b"new binary"
        api: str = f"{DEFAULT_GITHUB_API_URL}/repos/{GITHUB_REPOSITORY}/releases?per_page=100"
        release = {"tag_name": "v2.1.0", "prerelease": False, "draft": False, "assets": [
            {"name": name, "browser_download_url": "https://dl.test/bin"},
            {"name": f"{name}.sha256", "browser_download_url": "https://dl.test/sum"},
        ]}
        good: dict[str, bytes] = {api: json.dumps([release]).encode(), "https://dl.test/bin": new, "https://dl.test/sum": f"{hashlib.sha256(new).hexdigest()}  {name}\n".encode()}
        target: InstallTarget = InstallTarget("github-release", None, executable)
        options = {"build": _build("github-release"), "target": target, "runner": _Runner()}
        bad: dict[str, bytes] = {**good, "https://dl.test/sum": ("0" * 64).encode()}
        try:
            _update(["--yes"], state_home, fetch=_fetcher(bad), **options)
        except ProjectEnvironmentError as error:
            Assertion("Checksum mismatch" in str(error) and executable.read_bytes() == b"old binary", "tampered binary installed")
        else:
            Assertion(False, "checksum mismatch accepted")
        code, _ = _update(["--yes"], state_home, fetch=_fetcher(good), **options)
        Assertion(code == ExitCode.OK and executable.read_bytes() == new and os.access(executable, os.X_OK), "binary not replaced")
        options["build"] = _build("github-release", "2.1.0")
        _update(["--rollback", "--yes"], state_home, fetch=_fetcher(good), **options)
        Assertion(executable.read_bytes() == b"old binary", "rollback did not restore the binary")


def _archive(version: str, marker: str) -> bytes:
    """
        A fake portable archive (plan 33): one folder with `bin/jccs`, `python/` and a marker file.

        Parameters
        ----------
        version : str
            Version in the folder name.
        marker : str
            Content of the marker file.

        Returns
        ----------
        bytes
            The `.tar.gz`.
    """
    import tarfile

    stream: io.BytesIO = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        for name, content in ((f"jccs-{version}-linux-x86_64/bin/jccs", b"#!/bin/sh\n"), (f"jccs-{version}-linux-x86_64/python/VERSION", marker.encode())):
            info: tarfile.TarInfo = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o755
            archive.addfile(info, io.BytesIO(content))
    return stream.getvalue()


def JT_update_archive() -> None:
    """
        Portable archive (plan 33, ARCH-06): the folder is replaced by the archive of the release only when its
        SHA-256 matches, the old folder is kept, and --rollback puts it back; an archive without the launcher is
        refused and nothing is replaced.

        Returns
        ----------
        None
            Nothing.
    """
    name: str | None = archive_asset_name("2.1.0", "linux", "x86_64")
    Assertion.eq((name, archive_asset_name("2.1.0", "darwin", "x86_64"), archive_asset_name("2.1.0", "linux", "aarch64")),
                 ("jccs-2.1.0-linux-x86_64.tar.gz", None, None), "asset names")
    if archive_asset_name("2.1.0") is None:
        Assertion(True, "archive update skipped: no archive for this machine")
        return
    with tempfile.TemporaryDirectory() as state_home, tempfile.TemporaryDirectory() as install_dir:
        folder: Path = Path(install_dir) / "jccs"
        (folder / "bin").mkdir(parents=True)
        (folder / "bin" / "jccs").write_text("#!/bin/sh\n", encoding="utf-8")
        (folder / "python").mkdir()
        (folder / "python" / "VERSION").write_text("old", encoding="utf-8")
        new: bytes = _archive("2.1.0", "new")
        api: str = f"{DEFAULT_GITHUB_API_URL}/repos/{GITHUB_REPOSITORY}/releases?per_page=100"
        release = {"tag_name": "v2.1.0", "prerelease": False, "draft": False, "assets": [
            {"name": name, "browser_download_url": "https://dl.test/archive"},
            {"name": f"{name}.sha256", "browser_download_url": "https://dl.test/sum"},
        ]}
        good: dict[str, bytes] = {api: json.dumps([release]).encode(), "https://dl.test/archive": new, "https://dl.test/sum": f"{hashlib.sha256(new).hexdigest()}  {name}\n".encode()}
        target: InstallTarget = InstallTarget("archive", None, folder)
        options = {"build": _build("archive"), "target": target, "runner": _Runner()}
        for label, files in (("checksum", {**good, "https://dl.test/sum": ("0" * 64).encode()}),
                             ("launcher", {**good, "https://dl.test/archive": b"not an archive", "https://dl.test/sum": hashlib.sha256(b"not an archive").hexdigest().encode()})):
            try:
                _update(["--yes"], state_home, fetch=_fetcher(files), **options)
            except ProjectEnvironmentError:
                Assertion((folder / "python" / "VERSION").read_text(encoding="utf-8") == "old", f"{label}: folder replaced")
            else:
                Assertion(False, f"{label}: bad archive accepted")
        code, _ = _update(["--yes"], state_home, fetch=_fetcher(good), **options)
        Assertion(code == ExitCode.OK and (folder / "python" / "VERSION").read_text(encoding="utf-8") == "new", "folder not replaced")
        Assertion(not any(path.name.startswith(".jccs-update-") or path.name.startswith(".jccs.old") for path in Path(install_dir).iterdir()), "leftovers")
        options["build"] = _build("archive", "2.1.0")
        _update(["--rollback", "--yes"], state_home, fetch=_fetcher(good), **options)
        Assertion((folder / "python" / "VERSION").read_text(encoding="utf-8") == "old", "rollback did not restore the folder")


def JT_update_git_checkout() -> None:
    """
        git checkout: moves to the release tag of the remote, refuses local changes, rolls back to the commit.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        base: Path = Path(directory)

        def git(cwd: Path, *arguments: str) -> str:
            return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *arguments], check=True, capture_output=True, text=True,
                                  env=_git_env(base)).stdout.strip()

        origin: Path = base / "origin"
        origin.mkdir()
        git(origin, "init", "-q", "-b", "main")
        (origin / "version.txt").write_text("2.0.0\n", encoding="utf-8")
        git(origin, "add", ".")
        git(origin, "commit", "-qm", "2.0.0")
        git(origin, "tag", "v2.0.0")
        subprocess.run(["git", "clone", "-q", str(origin), str(base / "jccs")], check=True, capture_output=True, env=_git_env(base))
        checkout: Path = base / "jccs"
        (origin / "version.txt").write_text("2.1.0\n", encoding="utf-8")
        git(origin, "commit", "-qam", "2.1.0")
        git(origin, "tag", "v2.1.0")
        state_home: str = str(base / "state")
        options = {"build": _build("git"), "target": InstallTarget("git", None, checkout), "fetch": _fetcher(), "runner": _Runner()}
        code, out = _update(["--check"], state_home, **options)
        Assertion(code == ExitCode.UPDATE_AVAILABLE and "2.1.0" in out, "git check")
        before: str = git(checkout, "rev-parse", "HEAD")
        (checkout / "version.txt").write_text("local change\n", encoding="utf-8")
        try:
            _update(["--yes"], state_home, **options)
        except ProjectEnvironmentError as error:
            Assertion("local changes" in str(error), "dirty message")
        else:
            Assertion(False, "dirty checkout updated")
        git(checkout, "checkout", "--", "version.txt")
        _update(["--yes"], state_home, **options)
        Assertion((checkout / "version.txt").read_text(encoding="utf-8") == "2.1.0\n" and git(checkout, "describe", "--tags") == "v2.1.0", "tag not checked out")
        options["build"] = _build("git", "2.1.0")
        _update(["--rollback", "--yes"], state_home, **options)
        Assertion(git(checkout, "rev-parse", "HEAD") == before, "rollback did not restore the commit")


def JT_update_usage() -> None:
    """
        Flag combinations refused with exit 2.

        Returns
        ----------
        None
            Nothing.
    """
    for argv in (["update", "--rollback", "--pin", "2.0.0"], ["update", "--check", "--notes"], ["update", "--rollback", "--channel", "beta"]):
        Assertion.eq(run_main(argv)[0], 2, f"{argv} accepted")


# Addons installed next to the fake installation: alpha accepts 2.1.0, beta does not.
ADDONS: tuple[AddonDistribution, ...] = (
    AddonDistribution("alpha", "jccs-alpha", "1.0.0", ">=2.0,<3"),
    AddonDistribution("beta", "jccs-beta", "0.5.0", "<2.1"),
)

# Addons installed next to a fake JCCS 3.0.0 (API 1): alpha accepts every 3.x, beta refuses 3.1.0, free sets no
# constraint on JCCS.
ADDONS_3: tuple[AddonDistribution, ...] = (
    AddonDistribution("alpha", "jccs-alpha", "1.0.0", ">=3.0,<4"),
    AddonDistribution("beta", "jccs-beta", "0.5.0", "<3.1"),
    AddonDistribution("free", "jccs-free", "2.0.0", ""),
)

# CHANGELOG.md published at v3.1.0: its section states the addon API of the release (plan 18, section 8).
# The addon API of this JCCS (`jccs_api` major.revision); the fake 3.1.0 release provides the same one.
CURRENT_API: str = f"{API_VERSION}.{API_REVISION}"
CHANGELOG_3: str = f"# Changelog\n\n## [3.1.0] - 2027-01-10\n\n- Addon API: {CURRENT_API}\n- New rules.\n\n## [3.0.0] - 2026-12-20\n\n- Addons.\n"


def _fetcher_3(changelog: str = CHANGELOG_3) -> Callable[[str], bytes]:
    """
        Fake network of the 3.x releases: PyPI has 3.0.0, 3.1.0 and 4.0.0b1; the changelog is published at v3.1.0
        only (the notes of 4.0.0b1 cannot be read, as offline).

        Parameters
        ----------
        changelog : str
            CHANGELOG.md published at v3.1.0.

        Returns
        ----------
        Callable[[str], bytes]
            The fetcher.
    """
    return _fetcher({
        f"{DEFAULT_PYPI_URL}/{DISTRIBUTION_NAME}/json": json.dumps({"releases": {
            "3.0.0": [{"yanked": False}], "3.1.0": [{"yanked": False}], "4.0.0b1": [{"yanked": False}],
        }}).encode(),
        f"{DEFAULT_GITHUB_RAW_URL}/{GITHUB_REPOSITORY}/v3.1.0/CHANGELOG.md": changelog.encode(),
    })


class _Point:
    """
        Fake entry point of a distribution.

        Attributes
        ----------
        name : str
            Entry point name.
        group : str
            Entry point group.
    """

    def __init__(self, name: str, group: str) -> None:
        """
            Create the entry point.

            Parameters
            ----------
            name : str
                Entry point name.
            group : str
                Entry point group.

            Returns
            ----------
            None
                Nothing.
        """
        self.name: str = name
        self.group: str = group


class _Distribution:
    """
        Fake installed distribution: metadata only.

        Attributes
        ----------
        metadata : dict[str, str]
            `Name` field.
        version : str
            Version.
        requires : list[str] | None
            `Requires-Dist` values.
        entry_points : list[_Point]
            Entry points.
    """

    def __init__(self, name: str, version: str, requires: list[str] | None, points: list[_Point]) -> None:
        """
            Create the distribution.

            Parameters
            ----------
            name : str
                Distribution name.
            version : str
                Version.
            requires : list[str] | None
                `Requires-Dist` values.
            points : list[_Point]
                Entry points.

            Returns
            ----------
            None
                Nothing.
        """
        self.metadata: dict[str, str] = {"Name": name}
        self.version: str = version
        self.requires: list[str] | None = requires
        self.entry_points: list[_Point] = points


class _FailingInject(_Runner):
    """
        Fake runner whose `pipx inject` of jccs-alpha fails.
    """

    def __call__(self, arguments: list[str], directory: Path | None) -> tuple[int, str]:
        """
            Record a command; fail the injection of jccs-alpha.

            Parameters
            ----------
            arguments : list[str]
                Command.
            directory : Path | None
                Working directory.

            Returns
            ----------
            tuple[int, str]
                Exit code and output.
        """
        self.commands.append(arguments)
        return (1, "no matching distribution") if arguments[:2] == ["pipx", "inject"] and "jccs-alpha" in arguments[-1] else (0, "")


def JT_update_addon_metadata() -> None:
    """
        Addons are read from distribution metadata only (a `jccs.addons` entry point), with their `Requires-Dist`
        constraint on JCCS (plan 18, section 8); a JCCS version outside it is a conflict, an unreadable constraint
        never is.

        Returns
        ----------
        None
            Nothing.
    """
    distributions = [
        _Distribution("jccs_alpha", "1.0.0", ["jarbin-c-coding-style>=2.0,<3", "pyyaml"], [_Point("alpha", "jccs.addons")]),
        _Distribution("jccs-beta", "0.5.0", ["Jarbin_C_Coding_Style (<2.1)", "jarbin-c-coding-style[ui]>=9; extra == \"ui\""], [_Point("beta", "jccs.addons")]),
        _Distribution("jccs-tool", "1.0.0", None, [_Point("tool", "console_scripts")]),
        _Distribution("jccs-free", "2.0.0", None, [_Point("free", "jccs.addons")]),
    ]
    found = installed_addons(distributions)
    Assertion.eq([(item.name, item.distribution, item.version, item.constraint) for item in found],
                 [("alpha", "jccs-alpha", "1.0.0", ">=2.0,<3"), ("beta", "jccs-beta", "0.5.0", "<2.1"), ("free", "jccs-free", "2.0.0", "")], "addons")
    Assertion.eq([item.name for item in incompatible(found, "2.1.0")], ["beta"], "conflicts")
    Assertion.eq(incompatible(found, "2.0.5"), (), "no conflict")
    Assertion.eq(jccs_constraint(["jarbin-c-coding-style"]), "", "no constraint")
    Assertion(AddonDistribution("odd", "jccs-odd", "1", "<<2").accepts("2.1.0"), "unreadable constraint refused")
    Assertion.eq(reinject_command(ADDONS[0], "2.1.0"), ["pipx", "inject", DISTRIBUTION_NAME, "jccs-alpha==1.0.0"], "same version")
    Assertion.eq(reinject_command(ADDONS[1], "2.1.0"), ["pipx", "inject", DISTRIBUTION_NAME, "jccs-beta"], "newest compatible")


def _update_with_addons(argv: list[str], state_home: str, target: InstallTarget, runner: _Runner, addons: tuple[AddonDistribution, ...],
                        fetch: Callable[[str], bytes] | None = None) -> tuple[ExitCode, str, str]:
    """
        Run `jccs update` with fakes and installed addons, from a fake JCCS 3.0.0 (API 1).

        Parameters
        ----------
        argv : list[str]
            Arguments after `update`.
        state_home : str
            XDG_STATE_HOME.
        target : InstallTarget
            Install method.
        runner : _Runner
            Fake runner.
        addons : tuple[AddonDistribution, ...]
            Installed addons.
        fetch : Callable[[str], bytes] | None
            Fake network (default: the 3.x releases).

        Returns
        ----------
        tuple[ExitCode, str, str]
            Exit code, stdout and stderr.
    """
    stdout: io.StringIO = io.StringIO()
    stderr: io.StringIO = io.StringIO()
    environment: dict[str, str] = {"XDG_STATE_HOME": state_home, "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": state_home}
    services: Services = Services(io.StringIO(), stdout, stderr, environment, Path(state_home))
    parsed = ArgumentParser(ROOT_COMMAND).parse(["update", *argv])
    code: ExitCode = run_update(parsed, services, fetch=fetch or _fetcher_3(), runner=runner, build=_build("pypi", "3.0.0"), target=target, addons=addons)
    return code, stdout.getvalue(), stderr.getvalue()


def JT_update_keeps_addons() -> None:
    """
        Addons survive an update (plan 18, section 11.8): a conflict with the target is warned before installing;
        pip keeps them in the environment; uv reinstalls with one `--with` each; pipx injects each again, at the
        same version when it accepts the new JCCS; a failed injection is reported with its exact command and does
        not undo the update (ADD-22); a git checkout syncs with `--inexact`. Without addon the output is unchanged.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as state_home:
        venv: InstallTarget = InstallTarget("pypi", "pip", Path(state_home) / "venv")
        code, out, err = _update_with_addons(["--yes"], state_home, venv, _Runner(), ADDONS_3[:2])
        Assertion.eq(code, ExitCode.OK, "exit code")
        Assertion.eq(err, "jccs: warning: the addon jccs-beta 0.5.0 requires jarbin-c-coding-style<3.1; JCCS 3.1.0 does not satisfy it, the addon "
                          "will be invalid until a compatible version is installed\n", "conflict")
        Assertion.eq(out.splitlines()[-1], "Addons kept in the environment: jccs-alpha 1.0.0, jccs-beta 0.5.0.", "pip")
        payload = json.loads(_update_with_addons(["--rollback", "--yes", "--json"], state_home, venv, _Runner(), ADDONS_3[:2])[1])
        Assertion.eq([(entry["name"], entry["result"], entry["compatible"]) for entry in payload["addons"]], [("alpha", "kept", True), ("beta", "kept", True)], "rollback json")
        Assertion("addons" not in json.loads(_update_with_addons(["--yes", "--json"], state_home, venv, _Runner(), ())[1]), "vanilla json gained addons")
        original: Callable[..., str | None] = shutil.which
        shutil.which = _fake_which("pipx", "uv")  # type: ignore[assignment]
        try:
            runner: _Runner = _Runner()
            Assertion.eq(_install_pypi(InstallTarget("pypi", "uv", Path(state_home)), "2.1.0", runner, False, ADDONS), (), "uv failures")
            Assertion.eq(runner.commands[-1], ["uv", "tool", "install", "--force", "--with", "jccs-alpha==1.0.0", "--with", "jccs-beta", f"{DISTRIBUTION_NAME}==2.1.0"], "uv --with")
            _sync_dependencies(Path(state_home), runner, False, keep_extra=True)
            Assertion.eq(runner.commands[-1], ["uv", "sync", "--inexact"], "checkout keeps addons")
            runner = _FailingInject()
            pipx: InstallTarget = InstallTarget("pypi", "pipx", Path(state_home) / "pipx")
            other: str = tempfile.mkdtemp(dir=state_home)
            code, out, err = _update_with_addons(["--yes", "--json"], other, pipx, runner, ADDONS_3[:2])
            Assertion.eq([command[:2] for command in runner.commands], [["pipx", "install"], ["pipx", "inject"], ["pipx", "inject"]], "pipx commands")
            Assertion.eq(code, ExitCode.OK, "failed inject undid the update")
            Assertion(f"was not injected again; run: pipx inject {DISTRIBUTION_NAME} jccs-alpha==1.0.0" in err, f"failed inject: {err!r}")
            entries = json.loads(out)["addons"]
            Assertion.eq([(entry["result"], entry["command"]) for entry in entries],
                         [("failed", f"pipx inject {DISTRIBUTION_NAME} jccs-alpha==1.0.0"), ("reinjected", None)], "pipx json")
            Assertion(load_state(Path(other) / "jccs").previous is not None, "update not recorded")
        finally:
            shutil.which = original  # type: ignore[assignment]


def JT_update_target_api() -> None:
    """
        `target_api` reads the addon API of a release from the `Addon API:` line of its notes, else from its major
        version (ADD-08: API 1 for JCCS 3.x, API 2 for 4.x, none for 2.x); `api_problem` and `revision_warning` say
        when installed addons would become invalid (plan 18, section 8).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.integrations.update.addons import api_problem, notes_api, revision_warning, target_api

    Assertion.eq(notes_api("## [3.1.0]\n\n- Addon API: 1.3\n- New rules.\n"), (1, 3), "notes with a revision")
    Assertion.eq(notes_api("jccs_api 2\n"), (2, 0), "notes with a major only")
    Assertion.eq(notes_api("- The addon API is stable.\n"), None, "prose is not an API line")
    Assertion.eq(notes_api(None), None, "no notes")
    Assertion.eq((target_api("3.1.0", "- Addon API: 1.3\n").text, target_api("3.1.0", "- Addon API: 1.3\n").source), ("1.3", "release notes"), "from notes")
    Assertion.eq([(item.major, item.revision, item.source) for item in (target_api("3.2.0"), target_api("v4.0.0b1"), target_api("2.1.0"))],
                 [(1, None, "version"), (2, None, "version"), (None, None, "version")], "from the version")
    Assertion.eq(api_problem(target_api("3.9.0"), (1, 0)), None, "same major")
    Assertion.eq(api_problem(target_api("4.0.0"), (1, 2)), "JCCS 4.0.0 provides jccs_api 2 and this JCCS jccs_api 1.2", "other major")
    Assertion.eq(api_problem(target_api("2.2.0"), (1, 0)), "JCCS 2.2.0 has no addon support (addons need JCCS 3.0.0 or newer)", "JCCS 2.x")
    Assertion.eq(revision_warning(target_api("3.0.0", "Addon API: 1.0"), (1, 2)),
                 "JCCS 3.0.0 provides jccs_api 1.0 (this JCCS: 1.2): an installed addon that needs a newer revision will be invalid; "
                 "run jccs addons --check after the update", "older revision")
    Assertion.eq([revision_warning(target_api("3.0.0"), (1, 2)), revision_warning(target_api("3.3.0", "Addon API: 1.3"), (1, 2))], [None, None],
                 "unknown or newer revision")


def JT_update_warns_api_change() -> None:
    """
        Before updating, `jccs update` warns about every installed addon the target would make invalid: a
        `Requires-Dist` that refuses the target, or another API major read from the notes of the target (`Addon
        API:`) or, when they cannot be read (offline), from its version (`<4` accepts 4.0.0b1, the API does not);
        one warning per addon; the update goes on and `--json` marks those addons not compatible. Without addon no
        notes are read.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as state_home:
        venv: InstallTarget = InstallTarget("pypi", "pip", Path(state_home) / "venv")
        code, out, err = _update_with_addons(["--channel", "beta", "--yes", "--json"], state_home, venv, _Runner(), ADDONS_3)
        Assertion.eq(code, ExitCode.OK, "exit code")
        Assertion.eq(err.splitlines(), [
            f"jccs: warning: the addon jccs-alpha 1.0.0 will be invalid: JCCS 4.0.0b1 provides jccs_api 2 and this JCCS jccs_api {CURRENT_API}; it stays "
            "unused until a version for that API is installed",
            "jccs: warning: the addon jccs-beta 0.5.0 requires jarbin-c-coding-style<3.1; JCCS 4.0.0b1 does not satisfy it, the addon will be "
            "invalid until a compatible version is installed",
            f"jccs: warning: the addon jccs-free 2.0.0 will be invalid: JCCS 4.0.0b1 provides jccs_api 2 and this JCCS jccs_api {CURRENT_API}; it stays "
            "unused until a version for that API is installed",
        ], "API 2 from the version (notes unreadable)")
        Assertion.eq([(entry["name"], entry["compatible"]) for entry in json.loads(out)["addons"]], [("alpha", False), ("beta", False), ("free", False)], "json")
        other: str = tempfile.mkdtemp(dir=state_home)
        stated: Callable[[str], bytes] = _fetcher_3(CHANGELOG_3.replace(f"Addon API: {CURRENT_API}", "Addon API: 2.0"))
        code, out, err = _update_with_addons(["--yes", "--json"], other, venv, _Runner(), ADDONS_3[2:], stated)
        Assertion.eq(err, f"jccs: warning: the addon jccs-free 2.0.0 will be invalid: JCCS 3.1.0 provides jccs_api 2.0 and this JCCS jccs_api {CURRENT_API}; "
                          "it stays unused until a version for that API is installed\n", "API read from the notes")
        third: str = tempfile.mkdtemp(dir=state_home)
        Assertion.eq(_update_with_addons(["--yes"], third, venv, _Runner(), ADDONS_3[2:])[2], "", "same API: no warning")
        urls: list[str] = []
        fetch: Callable[[str], bytes] = _fetcher_3()

        def recording(url: str) -> bytes:
            urls.append(url)
            return fetch(url)
        fourth: str = tempfile.mkdtemp(dir=state_home)
        _update_with_addons(["--yes"], fourth, venv, _Runner(), (), recording)
        Assertion(not any(url.endswith("CHANGELOG.md") for url in urls), f"notes read without addon: {urls}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `update` subcommand.
JTT_JCCS_APPLICATION_Update: JarTest = JarTest()
JTT_JCCS_APPLICATION_Update.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Update.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Update))
