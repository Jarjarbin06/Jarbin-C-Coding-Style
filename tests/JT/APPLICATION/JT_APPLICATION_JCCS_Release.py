import subprocess
import sys
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from tests.JT.helpers import suite_exit_code


# Repository root.
REPOSITORY: Path = Path(__file__).resolve().parents[3]

# The release script (run as a program: tests never import scripts/).
SCRIPT: Path = REPOSITORY / "scripts" / "release.py"

# CHANGELOG.md of the scratch checkouts.
CHANGELOG: str = "# Changelog\n\n## [Unreleased]\n\n### Added\n\n- A thing.\n\n## [1.2.0] - 2026-01-01\n\nAddon API: 1.1\n"


def _checkout(directory: Path, version: str = "1.2.0", changelog: str = CHANGELOG) -> Path:
    """
        A scratch checkout with the files the release script reads.

        Parameters
        ----------
        directory : Path
            Empty directory.
        version : str
            Version written in the three places.
        changelog : str
            Text of CHANGELOG.md.

        Returns
        ----------
        Path
            The checkout.
    """
    (directory / "sources").mkdir()
    (directory / "jccs_api").mkdir()
    (directory / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{version}"\n', encoding="utf-8")
    (directory / "sources" / "constants.py").write_text(f'# Version.\nPROGRAM_VERSION: str = "{version}"\n', encoding="utf-8")
    (directory / "jccs_api" / "__init__.py").write_text("API_REVISION: int = 3\n", encoding="utf-8")
    (directory / "VERSION").write_text(f"v{version}\n", encoding="utf-8")
    (directory / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    return directory


def _release(root: Path, *arguments: str) -> tuple[int, str, str]:
    """
        Run the release script on a checkout.

        Parameters
        ----------
        root : Path
            The checkout.
        *arguments : str
            Its arguments.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout, stderr.
    """
    completed = subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), *arguments], capture_output=True, text=True, check=False)
    return completed.returncode, completed.stdout, completed.stderr


def JT_release_prepare() -> None:
    """
        `release.py prepare` (plan 36, POLISH-15) writes the version in pyproject.toml, sources/constants.py and
        VERSION, turns `## [Unreleased]` into `## [<version>] - <date>` with the addon API line, and leaves the rest
        of the files as they were; `check` then agrees with the version.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _checkout(Path(directory))
        code, out, err = _release(root, "prepare", "1.3.0", "--date", "2026-12-23")
        Assertion(code == 0 and "version 1.3.0 written" in out, f"prepare: {code} {err}")
        Assertion.eq((root / "pyproject.toml").read_text(encoding="utf-8"), '[project]\nname = "x"\nversion = "1.3.0"\n', "pyproject.toml")
        Assertion.eq((root / "sources" / "constants.py").read_text(encoding="utf-8"), '# Version.\nPROGRAM_VERSION: str = "1.3.0"\n', "constants.py")
        Assertion.eq((root / "VERSION").read_text(encoding="utf-8"), "v1.3.0\n", "VERSION")
        Assertion.eq((root / "CHANGELOG.md").read_text(encoding="utf-8"), CHANGELOG.replace("## [Unreleased]\n", "## [1.3.0] - 2026-12-23\n\nAddon API: 1.3\n"), "CHANGELOG.md")
        Assertion.eq(_release(root, "check", "1.3.0")[:2], (0, "version 1.3.0 in pyproject.toml, sources/constants.py and VERSION\n"), "check after prepare")
        Assertion.eq(_release(root, "prepare", "1.4.0b1", "--date", "2027-01-01")[0], 1, "no [Unreleased] section left")


def JT_release_refusals() -> None:
    """
        `prepare` refuses, writing nothing (exit 1): a malformed version, a version not newer, a missing or empty
        `[Unreleased]` section, files that disagree; `check` reports files that disagree or differ from the given
        version (exit 1); the checkout of this repository agrees with itself.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, str, str, str], ...] = (
        ("1.3", "1.2.0", CHANGELOG, "is not a version"),
        ("1.2.0", "1.2.0", CHANGELOG, "is not newer than 1.2.0"),
        ("1.2.0rc1", "1.2.0", CHANGELOG, "is not newer than 1.2.0"),
        ("1.3.0", "1.2.0", "# Changelog\n", "has no '## [Unreleased]' section"),
        ("1.3.0", "1.2.0", "# Changelog\n\n## [Unreleased]\n\n## [1.2.0] - 2026-01-01\n", "section of CHANGELOG.md is empty"),
    )
    for version, current, changelog, message in cases:
        with tempfile.TemporaryDirectory() as directory:
            root: Path = _checkout(Path(directory), current, changelog)
            code, _, err = _release(root, "prepare", version)
            Assertion(code == 1 and message in err, f"{version}: {code} {err!r}")
            Assertion.eq(((root / "VERSION").read_text(encoding="utf-8"), (root / "CHANGELOG.md").read_text(encoding="utf-8")), (f"v{current}\n", changelog), f"{version}: files written")
    with tempfile.TemporaryDirectory() as directory:
        root = _checkout(Path(directory))
        (root / "VERSION").write_text("v1.1.0\n", encoding="utf-8")
        code, _, err = _release(root, "check")
        Assertion(code == 1 and "versions differ: pyproject.toml 1.2.0, sources/constants.py 1.2.0, VERSION 1.1.0" in err, f"check: {err!r}")
        Assertion(_release(root, "prepare", "1.3.0")[0] == 1 and (root / "VERSION").read_text(encoding="utf-8") == "v1.1.0\n", "prepare over files that disagree")
    Assertion.eq(_release(REPOSITORY, "check")[0], 0, "this checkout")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of scripts/release.py (plan 36, POLISH-15).
JTT_JCCS_APPLICATION_Release: JarTest = JarTest()
JTT_JCCS_APPLICATION_Release.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Release.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Release))
