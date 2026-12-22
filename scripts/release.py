"""
    Prepare or check the version of a JCCS release (plan 36, POLISH-15): rows J1 and J3 of the release procedure
    (`devs/RELEASING.md`). Nothing is committed, tagged, built nor published.

        python scripts/release.py prepare 3.9.0 [--date 2026-12-23]   # version in three places, CHANGELOG heading
        python scripts/release.py check [3.9.0]                       # the three places agree (with the version)

    Exit codes: 0 done or consistent, 1 inconsistent or refused, 2 usage error.
"""
import argparse
import re
import sys
from datetime import date
from pathlib import Path

# Repository root (the default of --root).
ROOT: Path = Path(__file__).resolve().parents[1]

# A release version: x.y.z, optionally followed by a pre-release (b1, rc2).
VERSION_PATTERN: re.Pattern[str] = re.compile(r"(\d+)\.(\d+)\.(\d+)((?:a|b|rc)\d+)?")

# Version line of pyproject.toml.
PYPROJECT_PATTERN: re.Pattern[str] = re.compile(r'^version = "([^"]+)"$', re.MULTILINE)

# Version line of sources/constants.py.
CONSTANT_PATTERN: re.Pattern[str] = re.compile(r'^PROGRAM_VERSION: str = "([^"]+)"$', re.MULTILINE)

# Revision line of jccs_api/__init__.py.
API_PATTERN: re.Pattern[str] = re.compile(r"^API_REVISION: int = (\d+)$", re.MULTILINE)

# Heading of the section of the next release in CHANGELOG.md.
UNRELEASED: str = "## [Unreleased]"


def version_key(version: str) -> tuple[int, int, int, int, str]:
    """
        Order of two versions (a pre-release comes before its release).

        Parameters
        ----------
        version : str
            A version matching VERSION_PATTERN.

        Returns
        ----------
        tuple[int, int, int, int, str]
            Major, minor, patch, 0 for a pre-release (1 for a release), the pre-release.
    """
    match: re.Match[str] | None = VERSION_PATTERN.fullmatch(version)
    assert match is not None
    return int(match.group(1)), int(match.group(2)), int(match.group(3)), 0 if match.group(4) else 1, match.group(4) or ""


def read_versions(root: Path) -> dict[str, str]:
    """
        The version written in each of the three places.

        Parameters
        ----------
        root : Path
            Repository root.

        Returns
        ----------
        dict[str, str]
            Version by file (relative path), "" when the file or its line is missing.
    """
    found: dict[str, str] = {}
    for name, pattern in (("pyproject.toml", PYPROJECT_PATTERN), ("sources/constants.py", CONSTANT_PATTERN)):
        path: Path = root / name
        match: re.Match[str] | None = pattern.search(path.read_text(encoding="utf-8")) if path.is_file() else None
        found[name] = match.group(1) if match is not None else ""
    version_file: Path = root / "VERSION"
    found["VERSION"] = version_file.read_text(encoding="utf-8").strip().removeprefix("v") if version_file.is_file() else ""
    return found


def check(root: Path, expected: str | None) -> list[str]:
    """
        Problems of the version of a checkout: the three places disagree, or differ from the expected version.

        Parameters
        ----------
        root : Path
            Repository root.
        expected : str | None
            Version they must hold, or None.

        Returns
        ----------
        list[str]
            The problems (empty when consistent).
    """
    versions: dict[str, str] = read_versions(root)
    problems: list[str] = [f"{name}: no version found" for name, value in versions.items() if not value]
    if len(set(versions.values())) > 1:
        problems.append("versions differ: " + ", ".join(f"{name} {value or '-'}" for name, value in versions.items()))
    if expected is not None and any(value != expected for value in versions.values()):
        problems.append(f"expected {expected} everywhere")
    return problems


def prepare(root: Path, version: str, day: str) -> list[str]:
    """
        Write the version in the three places and turn `## [Unreleased]` of CHANGELOG.md into the release heading
        followed by the addon API line (`Addon API: 1.<API_REVISION>`). Nothing is written when a check fails.

        Parameters
        ----------
        root : Path
            Repository root.
        version : str
            The new version.
        day : str
            Release date (YYYY-MM-DD).

        Returns
        ----------
        list[str]
            The problems (empty when written).
    """
    if VERSION_PATTERN.fullmatch(version) is None:
        return [f"'{version}' is not a version (x.y.z, or x.y.z followed by a1, b1 or rc1)"]
    current: dict[str, str] = read_versions(root)
    problems: list[str] = check(root, None)
    if problems:
        return problems
    previous: str = current["VERSION"]
    if VERSION_PATTERN.fullmatch(previous) is None or version_key(version) <= version_key(previous):
        return [f"{version} is not newer than {previous}"]
    changelog_path: Path = root / "CHANGELOG.md"
    changelog: str = changelog_path.read_text(encoding="utf-8") if changelog_path.is_file() else ""
    start: int = changelog.find(UNRELEASED + "\n")
    if start == -1:
        return [f"CHANGELOG.md has no '{UNRELEASED}' section"]
    following: int = changelog.find("\n## [", start + len(UNRELEASED))
    body: str = changelog[start + len(UNRELEASED):following if following != -1 else len(changelog)]
    if not body.strip():
        return [f"the '{UNRELEASED}' section of CHANGELOG.md is empty"]
    if f"## [{version}]" in changelog:
        return [f"CHANGELOG.md already has a section for {version}"]
    api: re.Match[str] | None = API_PATTERN.search((root / "jccs_api" / "__init__.py").read_text(encoding="utf-8"))
    if api is None:
        return ["jccs_api/__init__.py has no API_REVISION"]
    heading: str = f"## [{version}] - {day}\n\nAddon API: 1.{api.group(1)}\n"
    changelog_path.write_text(changelog[:start] + heading + changelog[start + len(UNRELEASED) + 1:], encoding="utf-8")
    for name, pattern, line in (("pyproject.toml", PYPROJECT_PATTERN, f'version = "{version}"'),
                                ("sources/constants.py", CONSTANT_PATTERN, f'PROGRAM_VERSION: str = "{version}"')):
        path: Path = root / name
        path.write_text(pattern.sub(line, path.read_text(encoding="utf-8"), count=1), encoding="utf-8")
    (root / "VERSION").write_text(f"v{version}\n", encoding="utf-8")
    return []


def main(argv: list[str] | None = None) -> int:
    """
        Parse the arguments and run `prepare` or `check`.

        Parameters
        ----------
        argv : list[str] | None
            Arguments (default: the command line).

        Returns
        ----------
        int
            Exit code.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description="Prepare or check the version of a JCCS release.")
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root (default: this checkout)")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser: argparse.ArgumentParser = commands.add_parser("prepare", help="write the version and the CHANGELOG heading")
    prepare_parser.add_argument("version")
    prepare_parser.add_argument("--date", default=date.today().isoformat(), help="release date, YYYY-MM-DD (default: today)")
    check_parser: argparse.ArgumentParser = commands.add_parser("check", help="check that the three places agree")
    check_parser.add_argument("version", nargs="?")
    arguments: argparse.Namespace = parser.parse_args(argv)
    root: Path = arguments.root.resolve()
    if arguments.command == "prepare":
        problems: list[str] = prepare(root, arguments.version, arguments.date)
        done: str = f"version {arguments.version} written (pyproject.toml, sources/constants.py, VERSION, CHANGELOG.md)"
    else:
        problems = check(root, arguments.version)
        done = f"version {read_versions(root)['VERSION']} in pyproject.toml, sources/constants.py and VERSION"
    for problem in problems:
        print(f"release: {problem}", file=sys.stderr)
    if not problems:
        print(done)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
