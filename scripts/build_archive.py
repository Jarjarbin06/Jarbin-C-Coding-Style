"""
    Portable archive of JCCS (plan 33): `jccs-<version>-linux-x86_64.tar.gz`, a folder that runs without any Python on
    the machine. It holds a relocatable CPython (python-build-standalone, installed by `uv python install`), the wheel
    of this version with the `[ui]` extra installed in it, the bytecode of every module, the launcher `bin/jccs` and
    `install.sh`.

        python scripts/build_archive.py [--python 3.15] [--wheel dist/<wheel>] [--out dist] [--test] [--full]
        (without --wheel, the wheel is built from this checkout)
        make archive

    `--test` runs the tests 2 to 4 of plan 33 section 4 on the unpacked archive: the self-test and `doctor --offline`,
    the feature matrix (`tests/JT/ARCHIVE`), and the digests of a check and a fix against the same runs from this
    checkout. `--full` adds test 1: the JarTest suite run by the embedded interpreter. The exit code is 1 when a test
    failed (the archive is kept, for a look).
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Sequence
from datetime import date
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sources.constants import ARCHIVE_LAUNCHER, ARCHIVE_PYTHON_DIRECTORY, BUILD_INFO_FILE, DISTRIBUTION_NAME, PROGRAM_VERSION  # noqa: E402
from sources.integrations.update.installers import archive_asset_name  # noqa: E402


# Default CPython of the archive: the newest release the JarTest suite passes on (plan 33, ARCH-01).
DEFAULT_PYTHON: str = "3.15"

# Parts of the standard library that JCCS never imports, left out of the archive (folders under lib/pythonX.Y and
# files or folders under lib/).
UNUSED_STDLIB: tuple[str, ...] = ("test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "pydoc_data", "turtle.py")
UNUSED_LIB_PREFIXES: tuple[str, ...] = ("libtcl", "libtk", "tcl", "tk", "itcl", "thread")

# Packages of the interpreter that the archive does not need (JCCS installs nothing at run time; plan 33 ARCH-07).
UNUSED_PACKAGES: tuple[str, ...] = ("pip", "setuptools")

# Launcher of the archive (POSIX sh): the embedded CPython in isolated mode, from wherever the folder or a link to the
# launcher lives.
LAUNCHER: str = """#!/bin/sh
# Launcher of the JCCS portable archive (plan 33): runs the embedded CPython in isolated mode (-I), so PYTHONPATH,
# the user site-packages and the current directory never reach JCCS.
set -eu
here=$(dirname -- "$(readlink -f -- "$0")")
exec "$here/../python/bin/python3" -I -c "from sources.application import run; run()" "$@"
"""

# Installer of the archive (POSIX sh): a link to the launcher in the user's bin directory, never with root.
INSTALLER: str = """#!/bin/sh
# Link bin/jccs of this archive into ${XDG_BIN_HOME:-$HOME/.local/bin} (no root). --force replaces an existing jccs.
set -eu
here=$(dirname -- "$(readlink -f -- "$0")")
target="${XDG_BIN_HOME:-$HOME/.local/bin}"
mkdir -p "$target"
if [ -e "$target/jccs" ] || [ -L "$target/jccs" ]; then
    if [ "${1:-}" != "--force" ]; then
        printf 'jccs: %s/jccs already exists; run ./install.sh --force to replace it\\n' "$target" >&2
        exit 1
    fi
    rm -f "$target/jccs"
fi
ln -s "$here/bin/jccs" "$target/jccs"
printf 'jccs: linked %s/jccs -> %s/bin/jccs\\n' "$target" "$here"
case ":$PATH:" in
    *":$target:"*) ;;
    *) printf 'jccs: add %s to your PATH, for example in ~/.profile: export PATH="%s:$PATH"\\n' "$target" "$target" ;;
esac
"""

# Files of the repository copied at the top of the archive folder.
TOP_FILES: tuple[str, ...] = ("LICENSE", "README.md", "CHANGELOG.md", "VERSION")


def run(command: Sequence[str], **options: object) -> subprocess.CompletedProcess[str]:
    """
        Run a command, failing loudly.

        Parameters
        ----------
        command : Sequence[str]
            The command.
        **options : object
            Options of `subprocess.run`.

        Returns
        ----------
        subprocess.CompletedProcess[str]
            The finished process.
    """
    return subprocess.run(list(command), check=True, text=True, **options)  # type: ignore[call-overload]


def install_python(version: str, work: Path) -> Path:
    """
        Install a python-build-standalone CPython with uv into a private folder.

        Parameters
        ----------
        version : str
            Python version ("3.15").
        work : Path
            Work folder.

        Returns
        ----------
        Path
            The installed interpreter folder (with `bin/python3`).
    """
    folder: Path = work / "pythons"
    run(["uv", "python", "install", version, "--install-dir", str(folder), "--no-bin"], env={**os.environ, "UV_PYTHON_INSTALL_DIR": str(folder)})
    found: list[Path] = sorted(path for path in folder.iterdir() if path.is_dir() and path.name.startswith(f"cpython-{version}") and (path / "bin" / "python3").exists())
    if not found:
        raise SystemExit(f"build_archive: no CPython {version} in {folder}")
    return found[-1]


def strip_python(python: Path) -> None:
    """
        Remove the parts of the interpreter JCCS never uses.

        Parameters
        ----------
        python : Path
            The interpreter folder of the archive.

        Returns
        ----------
        None
            Nothing.
    """
    lib: Path = python / "lib"
    stdlib: Path = next(path for path in lib.iterdir() if path.name.startswith("python3"))
    for name in UNUSED_STDLIB:
        target: Path = stdlib / name
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
    for path in (stdlib / "lib-dynload").glob("_tkinter*"):
        path.unlink()
    for path in lib.iterdir():
        if path.name.startswith(UNUSED_LIB_PREFIXES):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    site: Path = stdlib / "site-packages"
    for path in list(site.iterdir()):
        name: str = path.name.lower()
        if any(name == package or name.startswith(f"{package}-") for package in UNUSED_PACKAGES):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    for cache in list(python.rglob("__pycache__")):
        shutil.rmtree(cache, ignore_errors=True)


def site_packages(python: Path) -> Path:
    """
        `site-packages` of the interpreter folder.

        Parameters
        ----------
        python : Path
            The interpreter folder.

        Returns
        ----------
        Path
            The folder.
    """
    return next((python / "lib").glob("python3*/site-packages"))


def commit_of_head() -> str:
    """
        Commit of HEAD of this checkout ("unknown" outside git).

        Returns
        ----------
        str
            The commit.
    """
    result: subprocess.CompletedProcess[str] = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD^{commit}"], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def build(version: str, python_version: str, wheel: Path, out: Path, work: Path) -> Path:
    """
        Build the archive folder and pack it.

        Parameters
        ----------
        version : str
            JCCS version.
        python_version : str
            CPython version to embed.
        wheel : Path
            The wheel of this version.
        out : Path
            Output folder.
        work : Path
            Work folder.

        Returns
        ----------
        Path
            The `.tar.gz` file (its `.sha256` is next to it).
    """
    name: str | None = archive_asset_name(version)
    if name is None:
        raise SystemExit("build_archive: the archive is built on Linux x86_64 only")
    folder_name: str = name.removesuffix(".tar.gz")
    folder: Path = work / folder_name
    python: Path = folder / ARCHIVE_PYTHON_DIRECTORY
    shutil.copytree(install_python(python_version, work), python, symlinks=True)
    interpreter: Path = python / "bin" / "python3"
    run(["uv", "pip", "install", "--quiet", "--no-cache", "--python", str(interpreter), "--break-system-packages", "--no-compile", f"{wheel}[ui]"])
    strip_python(python)
    info: Path = site_packages(python) / "sources" / BUILD_INFO_FILE.name
    info.write_text(json.dumps({"source": "archive", "version": version, "date": date.today().isoformat(), "commit": commit_of_head()}, indent=2) + "\n",
                    encoding="utf-8")
    env: dict[str, str] = {key: value for key, value in os.environ.items() if key != "PYTHONDONTWRITEBYTECODE"}
    run([str(interpreter), "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash", str(python)], env=env, stdout=subprocess.DEVNULL)
    launcher: Path = folder / ARCHIVE_LAUNCHER
    launcher.parent.mkdir(parents=True)
    launcher.write_text(LAUNCHER, encoding="utf-8")
    launcher.chmod(0o755)
    (folder / "install.sh").write_text(INSTALLER, encoding="utf-8")
    (folder / "install.sh").chmod(0o755)
    for file in TOP_FILES:
        if (ROOT / file).is_file():
            shutil.copy2(ROOT / file, folder / file)
    out.mkdir(parents=True, exist_ok=True)
    archive: Path = out / name
    with tarfile.open(archive, "w:gz") as stream:
        stream.add(folder, arcname=folder_name, filter=lambda item: _owned_by_root(item))
    (out / f"{name}.sha256").write_text(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {name}\n", encoding="utf-8")
    return archive


def _owned_by_root(item: tarfile.TarInfo) -> tarfile.TarInfo:
    """
        A tar entry owned by root, without the builder's names.

        Parameters
        ----------
        item : tarfile.TarInfo
            The entry.

        Returns
        ----------
        tarfile.TarInfo
            The same entry.
    """
    item.uid = item.gid = 0
    item.uname = item.gname = "root"
    return item


def clean_environment(home: Path) -> dict[str, str]:
    """
        Environment of the archive tests: a fresh HOME and XDG folders, PATH with the system tools only, no Python
        variable.

        Parameters
        ----------
        home : Path
            The fresh HOME.

        Returns
        ----------
        dict[str, str]
            The environment.
    """
    return {"HOME": str(home), "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "TERM": "xterm-256color",
            "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".local" / "state"), "XDG_CACHE_HOME": str(home / ".cache")}


def digest_of_check(command: list[str], project: Path, env: dict[str, str]) -> str:
    """
        Digest of the diagnostics of a cold JSON check of a project.

        Parameters
        ----------
        command : list[str]
            Command that runs jccs.
        project : Path
            The project.
        env : dict[str, str]
            Environment.

        Returns
        ----------
        str
            The digest.
    """
    result: subprocess.CompletedProcess[str] = subprocess.run([*command, "check", "-f", "json", "--no-cache", "--no-history", "--no-log", "-p", "4"],
                                                              cwd=project, env=env, capture_output=True, text=True)
    report: dict[str, object] = json.loads(result.stdout)
    items: object = report.get("diagnostics") or report.get("findings") or []
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def digest_of_fix(command: list[str], source: Path, work: Path, env: dict[str, str]) -> str:
    """
        Digest of the files of a copy of a project after `check --fix --unsafe-fixes`.

        Parameters
        ----------
        command : list[str]
            Command that runs jccs.
        source : Path
            The project.
        work : Path
            Where the copy goes.
        env : dict[str, str]
            Environment.

        Returns
        ----------
        str
            The digest.
    """
    copy: Path = work / f"fix-{abs(hash(tuple(command)))}"
    shutil.rmtree(copy, ignore_errors=True)
    shutil.copytree(source, copy)
    subprocess.run([*command, "check", "--fix", "--unsafe-fixes", "--no-backup", "--no-cache", "--no-history", "--no-log"], cwd=copy, env=env, capture_output=True)
    digest = hashlib.sha256()
    for path in sorted(item for item in copy.rglob("*") if item.is_file() and ".git" not in item.parts and ".JCCS" not in item.parts):
        digest.update(path.relative_to(copy).as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()[:16]


def test_archive(archive: Path, version: str, work: Path, full: bool) -> list[str]:
    """
        Tests of plan 33 section 4 on the unpacked archive: 2 (self-test, doctor), 3 (feature matrix), 4 (digests),
        and 1 (the JarTest suite with the embedded interpreter) with `full`.

        Parameters
        ----------
        archive : Path
            The `.tar.gz`.
        version : str
            JCCS version.
        work : Path
            Work folder.
        full : bool
            Whether test 1 runs too.

        Returns
        ----------
        list[str]
            Failures (empty when every test passed).
    """
    unpacked: Path = work / "unpacked"
    shutil.rmtree(unpacked, ignore_errors=True)
    unpacked.mkdir()
    with tarfile.open(archive, "r:gz") as stream:
        stream.extractall(unpacked, filter="data")
    folder: Path = next(unpacked.iterdir())
    jccs: list[str] = [str(folder / ARCHIVE_LAUNCHER)]
    home: Path = work / "home"
    home.mkdir(exist_ok=True)
    env: dict[str, str] = clean_environment(home)
    failures: list[str] = []

    def step(label: str, command: list[str], expect: str = "", cwd: Path = home, accept: tuple[int, ...] = (0,), environment: dict[str, str] | None = None) -> None:
        result: subprocess.CompletedProcess[str] = subprocess.run(command, cwd=cwd, env=environment or env, capture_output=True, text=True)
        output: str = result.stdout + result.stderr
        ok: bool = result.returncode in accept and expect in output
        print(f"{'PASS' if ok else 'FAIL'} {label}", flush=True)
        if not ok:
            failures.append(f"{label}: exit {result.returncode}\n{output[-2000:]}")

    step("version", [*jccs, "--version"], f"jccs {version}")
    step("info --build", [*jccs, "info", "--build"], "source: archive")
    step("self-test", [*jccs, "test", "--filter", "selftest/*"], " 0 failed")
    step("doctor --offline", [*jccs, "doctor", "--offline"], accept=(0,))
    matrix_env: dict[str, str] = {**os.environ, "JCCS_TEST_COMMAND": jccs[0], "JCCS_TEST_HOME": str(home)}
    step("feature matrix (tests/JT/ARCHIVE)", [sys.executable, "-m", "tests.JT.ARCHIVE.JT_ARCHIVE_JCCS_Matrix"], "-- end --", cwd=ROOT, environment=matrix_env)
    project: Path = work / "project"
    shutil.rmtree(project, ignore_errors=True)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "bench_fix.py"), "--generate", "60", str(project)], check=True, capture_output=True)
    checkout: list[str] = [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); from sources.application import run; run()"]
    for label, function in (("check digest", lambda command: digest_of_check(command, project, env)),
                            ("fix digest", lambda command: digest_of_fix(command, project, work, env))):
        mine, theirs = function(jccs), function(checkout)
        print(f"{'PASS' if mine == theirs else 'FAIL'} {label}: archive {mine}, checkout {theirs}", flush=True)
        if mine != theirs:
            failures.append(f"{label}: archive {mine} != checkout {theirs}")
    if full:
        failures.extend(_suite(folder, work))
    return failures


def _suite(folder: Path, work: Path) -> list[str]:
    """
        Test 1: the JarTest suite of this checkout run by a copy of the embedded interpreter (with JarTest and the
        official addons but jccs-sample installed in the copy only, as `make install` does), the UI visual group left
        out.

        Parameters
        ----------
        folder : Path
            The unpacked archive folder.
        work : Path
            Work folder.

        Returns
        ----------
        list[str]
            Failures.
    """
    copy: Path = work / "suite-python"
    shutil.rmtree(copy, ignore_errors=True)
    shutil.copytree(folder / ARCHIVE_PYTHON_DIRECTORY, copy, symlinks=True)
    interpreter: Path = copy / "bin" / "python3"
    requirement: str = next(line.strip().strip('",') for line in (ROOT / "pyproject.toml").read_text(encoding="utf-8").splitlines() if "jarbin-toolkit-jartest" in line)
    addons: list[str] = [str(path.parent) for path in sorted(ROOT.glob("addons/jccs-*/pyproject.toml")) if path.parent.name != "jccs-sample"]
    run(["uv", "pip", "install", "--quiet", "--python", str(interpreter), "--break-system-packages", requirement, *addons])
    env: dict[str, str] = {**os.environ, "JCCS_TESTS_SKIP_UI_GROUPS": "JT_UI_JCCS_Visual"}
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    result: subprocess.CompletedProcess[str] = subprocess.run([str(interpreter), "-m", "tests"], cwd=ROOT, env=env, capture_output=True, text=True)
    output: str = result.stdout + result.stderr
    bad: list[str] = [line for line in output.splitlines() if "✘" in line or "☢" in line]
    ok: bool = result.returncode == 0 and not bad
    print(f"{'PASS' if ok else 'FAIL'} JarTest suite with the embedded CPython", flush=True)
    return [] if ok else ["JarTest suite: exit " + str(result.returncode) + "\n" + "\n".join(bad[:40])]


def main(argv: Sequence[str] | None = None) -> int:
    """
        Parse the arguments, build the archive, test it.

        Parameters
        ----------
        argv : Sequence[str] | None
            Arguments (default: the command line).

        Returns
        ----------
        int
            0 on success, 1 when a test failed.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description="Build the portable archive of JCCS (plan 33).")
    parser.add_argument("--python", default=DEFAULT_PYTHON, help="CPython version to embed")
    parser.add_argument("--wheel", type=Path, default=None, help="wheel of this version (default: built from this checkout; the release gives dist/)")
    parser.add_argument("--out", type=Path, default=ROOT / "dist", help="output folder")
    parser.add_argument("--test", action="store_true", help="run the tests 2 to 4 of plan 33 on the archive")
    parser.add_argument("--full", action="store_true", help="also run the JarTest suite with the embedded CPython (test 1)")
    arguments: argparse.Namespace = parser.parse_args(argv)
    version: str = PROGRAM_VERSION
    work: Path = Path(tempfile.mkdtemp(prefix="jccs-archive-"))
    try:
        wheel: Path | None = arguments.wheel
        if wheel is None:
            run(["uv", "build", "--wheel", "--quiet", "--out-dir", str(work / "wheel"), str(ROOT)])
            wheel = next((work / "wheel").glob(f"{DISTRIBUTION_NAME.replace('-', '_')}-{version}-*.whl"))
        archive: Path = build(version, arguments.python, wheel.resolve(), arguments.out.resolve(), work)
        size: float = archive.stat().st_size / 1_000_000
        print(f"build_archive: {archive} ({size:.1f} MB), {archive.name}.sha256", flush=True)
        if arguments.test or arguments.full:
            failures: list[str] = test_archive(archive, version, work, arguments.full)
            if failures:
                print("\n".join(f"build_archive: FAIL {failure}" for failure in failures), file=sys.stderr)
                return 1
            print("build_archive: every test passed", flush=True)
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
