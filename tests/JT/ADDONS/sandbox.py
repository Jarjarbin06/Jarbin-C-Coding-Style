import importlib
import itertools
import sys
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path

from sources.addons.discovery import AddonCandidate, path_candidates
from sources.addons.testing import OFFICIAL_ADDONS_DIRECTORY
from tests.JT.API.fake_addon import FAKE_FILES


# Package of the fake addon of the API group, renamed in every copy (a module stays cached in `sys.modules`, so every
# variant gets its own package name).
FAKE_PACKAGE: str = "jt_api_fake"

# Word of the fake addon renamed to the addon name in every copy (addon, language, kinds, primitive and fixer).
FAKE_WORD: str = "fake"

# Source directory of the official sample addon, copied by `AddonSandbox.sample_copy`.
SAMPLE_DIRECTORY: Path = OFFICIAL_ADDONS_DIRECTORY / "jccs-sample"

# Import package of the sample addon, renamed in every copy.
SAMPLE_PACKAGE: str = "jccs_sample"

# Counter of the package names of this process.
PACKAGE_COUNTER: Iterator[int] = itertools.count(1)

# Ruleset `fakelang` of the addon's own language, added by `AddonSandbox.fake_with_rules`: one preview rule
# `lines/marker` (FL-L1) with a check on the addon primitive (`<name>:<name>_lines`, one finding at line 1 of every
# file of the language) and a `line_metric` check (lines longer than 10 columns). Paths are relative to the package.
FAKELANG_FILES: Mapping[str, str] = {
    "rulesets/fakelang/ruleset.ini": (
        "[ruleset]\nname = fakelang\nlanguage = fake\ntitle = Fake language rules\nsummary = Rules of fake files.\n"
        "code_prefix = FL-\ndefault = true\nsilent =\n\n[standard]\nname = Fake guide\nversion = 1\nurl =\n"
    ),
    "rulesets/fakelang/lines/marker.ini": (
        "[rule]\nschema = 4\nid = lines/marker\ncode = FL-L1\ntitle = Marker\nsummary = Every fake file is marked.\n"
        "applies_to = fake\nseverity = minor\ndetection = automatic\nstatus = preview\n\n"
        "[check:marker]\nkind = fake:fake_lines\nmessage = {code}: marker\n\n"
        "[check:width]\nkind = line_metric\nmeasure = visual_columns\ntab_width = 4\nmax = 10\n"
        "message = {code}: line is {value} columns long (max {limit})\n"
    ),
}


def _package() -> str:
    """
        A package name never used before in this process.

        Returns
        ----------
        str
            `jt_addons_<n>`.
    """
    return f"jt_addons_{next(PACKAGE_COUNTER)}"


def _pyproject(name: str, version: str, package: str) -> str:
    """
        `pyproject.toml` of a path addon with one `jccs.addons` entry point.

        Parameters
        ----------
        name : str
            Addon name.
        version : str
            Distribution version.
        package : str
            Package holding `addon.py`.

        Returns
        ----------
        str
            The file.
    """
    return (f"[project]\nname = \"jccs-{name}\"\nversion = \"{version}\"\n\n"
            f"[project.entry-points.\"jccs.addons\"]\n{name} = \"{package}.addon:ADDON\"\n")


class AddonSandbox:
    """
        A temporary directory holding path addons (JCCS_ADDON_PATH style), cleaned with every module and `sys.path`
        entry the imports added.

        Attributes
        ----------
        root : Path
            The directory.
        packages : list[str]
            Packages written so far.
    """

    def __init__(self, root: Path) -> None:
        """
            Keep the directory.

            Parameters
            ----------
            root : Path
                The directory.

            Returns
            ----------
            None
                Nothing.
        """
        self.root: Path = root
        self.packages: list[str] = []

    def _write(self, name: str, version: str, files: Mapping[str, str]) -> Path:
        """
            Write one addon source directory.

            Parameters
            ----------
            name : str
                Addon name.
            version : str
                Distribution version.
            files : Mapping[str, str]
                Files by path, the first segment being the package.

            Returns
            ----------
            Path
                The source directory.
        """
        package: str = next(iter(files)).split("/")[0]
        directory: Path = self.root / f"{name}-{package}"
        for path, text in files.items():
            target: Path = directory / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        (directory / "pyproject.toml").write_text(_pyproject(name, version, package), encoding="utf-8")
        self.packages.append(package)
        return directory

    def fake(self, name: str = FAKE_WORD, version: str = "1.2.0", replace: Mapping[str, str] | None = None) -> Path:
        """
            A copy of the fake addon of the API group, renamed: the addon, its language, kinds, file patterns
            (`*.<name>`, `<Name>file`), primitive and fixer all take the addon name.

            Parameters
            ----------
            name : str
                Addon name (also a valid language name: no `-`).
            version : str
                Distribution version.
            replace : Mapping[str, str] | None
                Text replacements applied to `addon.py` after the renaming; every old text must be found.

            Returns
            ----------
            Path
                The source directory.
        """
        package: str = _package()
        files: dict[str, str] = {}
        for path, text in FAKE_FILES.items():
            text = text.replace(FAKE_PACKAGE, package).replace("Fakefile", f"{name.title()}file").replace(FAKE_WORD, name)
            if path.endswith("/addon.py"):
                for old, new in (replace or {}).items():
                    if old not in text:
                        raise ValueError(f"{old!r} not found in {path}")
                    text = text.replace(old, new)
            files[path.replace(FAKE_PACKAGE, package).replace(FAKE_WORD, name)] = text
        return self._write(name, version, files)

    def fake_with_rules(self, name: str = FAKE_WORD, version: str = "1.2.0") -> Path:
        """
            A copy of the fake addon (`fake`) with the ruleset `fakelang` of its own language (FAKELANG_FILES).

            Parameters
            ----------
            name : str
                Addon name (also its language name).
            version : str
                Distribution version.

            Returns
            ----------
            Path
                The source directory.
        """
        directory: Path = self.fake(name, version)
        package: str = self.packages[-1]
        for path, text in FAKELANG_FILES.items():
            target: Path = directory / package / path.replace(FAKE_WORD, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text.replace(FAKE_WORD, name), encoding="utf-8")
        return directory

    def sample_copy(self, edits: Mapping[str, Sequence[tuple[str, str]]] | None = None) -> Path:
        """
            A copy of the official sample addon (`addons/jccs-sample`) under a new package name, with text edits, so that
            a broken variant never clashes with the imported `jccs_sample`.

            Parameters
            ----------
            edits : Mapping[str, Sequence[tuple[str, str]]] | None
                (old, new) replacements by path relative to the package (`selftest.py`,
                `rulesets/sample/style/keyword_case.ini`); every old text must be found.

            Returns
            ----------
            Path
                The source directory (distribution jccs-sample, addon `sample`).
        """
        package: str = _package()
        source: Path = SAMPLE_DIRECTORY / SAMPLE_PACKAGE
        files: dict[str, str] = {}
        for path in sorted(source.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                relative: str = path.relative_to(source).as_posix()
                text: str = path.read_text(encoding="utf-8").replace(SAMPLE_PACKAGE, package)
                for old, new in (edits or {}).get(relative, ()):
                    if old not in text:
                        raise ValueError(f"{old!r} not found in {relative}")
                    text = text.replace(old, new)
                files[f"{package}/{relative}"] = text
        directory: Path = self.root / f"sample-{package}"
        for path, text in files.items():
            target: Path = directory / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        pyproject: str = (SAMPLE_DIRECTORY / "pyproject.toml").read_text(encoding="utf-8").replace(SAMPLE_PACKAGE, package)
        (directory / "pyproject.toml").write_text(pyproject, encoding="utf-8")
        self.packages.append(package)
        return directory

    def minimal(self, name: str, version: str = "1.0.0", *, api: str = "1", requires: Sequence[str] = (), extra: str = "") -> Path:
        """
            An addon with no language, reference or data: name, API, title, summary and `requires` only.

            Parameters
            ----------
            name : str
                Addon name.
            version : str
                Distribution version.
            api : str
                `api` field as Python source (`1`, `(1, 5)`).
            requires : Sequence[str]
                `requires` entries.
            extra : str
                More manifest fields as Python source (`homepage="..."`).

            Returns
            ----------
            Path
                The source directory.
        """
        package: str = _package()
        manifest: str = (
            "from jccs_api import Addon\n\n"
            f"ADDON = Addon(name={name!r}, api={api}, title={name.title()!r}, summary=\"Minimal addon {name}.\", "
            f"requires={tuple(requires)!r}{', ' + extra if extra else ''})\n"
        )
        return self._write(name, version, {f"{package}/__init__.py": "", f"{package}/addon.py": manifest})

    def candidates(self, *directories: Path) -> tuple[AddonCandidate, ...]:
        """
            Candidates of some source directories, as JCCS_ADDON_PATH gives them.

            Parameters
            ----------
            *directories : Path
                The directories.

            Returns
            ----------
            tuple[AddonCandidate, ...]
                The candidates, sorted by name.
        """
        found: list[AddonCandidate] = path_candidates(":".join(str(directory) for directory in directories), self.root)
        return tuple(sorted(found, key=lambda candidate: candidate.name))

    def cleanup(self) -> None:
        """
            Forget the imported packages and their `sys.path` entries.

            Returns
            ----------
            None
                Nothing.
        """
        prefix: str = str(self.root)
        sys.path[:] = [entry for entry in sys.path if not entry.startswith(prefix)]
        for name in [name for name in sys.modules if name.split(".")[0] in self.packages]:
            del sys.modules[name]
        importlib.invalidate_caches()


@contextmanager
def addon_sandbox() -> Iterator[AddonSandbox]:
    """
        A temporary addon sandbox, cleaned on exit.

        Returns
        ----------
        Iterator[AddonSandbox]
            The sandbox.
    """
    with tempfile.TemporaryDirectory(prefix="jt-addons-") as directory:
        sandbox: AddonSandbox = AddonSandbox(Path(directory).resolve())
        try:
            yield sandbox
        finally:
            sandbox.cleanup()
