import configparser
import importlib.util
import re
from pathlib import Path
from types import ModuleType

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.addon import ADDON

from ..helpers import suite_exit_code


# Folder of the addon.
ADDON_DIRECTORY: Path = Path(__file__).resolve().parents[3]

# Hand-written pages of the addon whose relative links are checked.
PAGES: tuple[Path, ...] = (ADDON_DIRECTORY / "README.md", ADDON_DIRECTORY / "CHANGELOG.md")

# A relative Markdown link target, without its anchor.
RELATIVE_LINK: re.Pattern[str] = re.compile(r"\]\((?!https?:|mailto:|#)([^)#\s]+)(?:#[^)\s]*)?\)")

# Code prefix and default of each ruleset (plan 27, sections 9.1 and 10.1).
RULESETS: dict[str, tuple[str, str]] = {"google": ("TSGOOGLE-", "true"), "core": ("TSCORE-", "false")}

# Folder of the rulesets of the addon.
RULESETS_DIRECTORY: Path = ADDON_DIRECTORY / "jccs_typescript" / "rulesets"

# First `code` key of a rule file: the code of the rule.
RULE_CODE: re.Pattern[str] = re.compile(r"^code = (\S+)$", re.MULTILINE)

# Path of the addon inside the repository, as the manifest `docs_url` names it.
DOCS_URL_MARKER: str = "/addons/jccs-typescript/"


def _script() -> ModuleType:
    """
        The module `scripts/generate_docs.py` (the scripts folder is not a package).

        Returns
        ----------
        ModuleType
            The loaded module.
    """
    spec = importlib.util.spec_from_file_location("jccs_typescript_generate_docs", ADDON_DIRECTORY / "scripts" / "generate_docs.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _rule_codes(name: str) -> dict[Path, str]:
    """
        Code of every rule file of a ruleset.

        Parameters
        ----------
        name : str
            Name of the ruleset (`google` or `core`).

        Returns
        ----------
        dict[Path, str]
            Code of each rule file, by path; a file without a code maps to its file name and `: no code`.
    """
    codes: dict[Path, str] = {}
    for path in sorted((RULESETS_DIRECTORY / name).glob("*/*.ini")):
        match: re.Match[str] | None = RULE_CODE.search(path.read_text(encoding="utf-8"))
        codes[path] = match.group(1) if match else f"{path.name}: no code"
    return codes


def JT_relative_links() -> None:
    """
        Every relative link of the hand-written pages of the addon points to an existing file.

        Returns
        ----------
        None
            Nothing.
    """
    for page in PAGES:
        Assertion(page.is_file(), f"{page.name} exists")
        targets: list[str] = RELATIVE_LINK.findall(page.read_text(encoding="utf-8"))
        Assertion.eq([target for target in targets if not (page.parent / target).exists()], [], f"{page.name}: links")


def JT_changelog_unreleased() -> None:
    """
        The CHANGELOG of the addon starts its entries with an `[Unreleased]` section, or, on a release, with the
        section of the version of `pyproject.toml`, dated.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (ADDON_DIRECTORY / "CHANGELOG.md").read_text(encoding="utf-8")
    first: list[str] = re.findall(r"^## \[([^\]]+)\](.*)$", text, re.MULTILINE)[:1]
    version: str = re.findall(r'^version = "([^"]+)"', (ADDON_DIRECTORY / "pyproject.toml").read_text(encoding="utf-8"), re.MULTILINE)[0]
    Assertion(bool(first), "the CHANGELOG has a section")
    name, rest = first[0]
    Assertion(name == "Unreleased" or (name == version and re.fullmatch(r" - \d{4}-\d{2}-\d{2}", rest) is not None),
              f"first section: [{name}]{rest} (expected [Unreleased] or [{version}] - <date>)")


def JT_rulesets_sources() -> None:
    """
        Each ruleset has its code prefix, its default flag, and a `[standard]` section naming its guide with a
        version and a URL.

        Returns
        ----------
        None
            Nothing.
    """
    folder: Path = ADDON_DIRECTORY / "jccs_typescript" / ADDON.rulesets
    for name, (prefix, default) in RULESETS.items():
        parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
        parser.read(folder / name / "ruleset.ini", encoding="utf-8")
        Assertion.eq((parser["ruleset"]["name"], parser["ruleset"]["code_prefix"], parser["ruleset"]["default"]), (name, prefix, default), f"{name}: identity")
        Assertion(all(parser["standard"].get(key, "").strip() for key in ("name", "version", "url")), f"{name}: [standard] name, version, url")


def JT_rule_pages_up_to_date() -> None:
    """
        The committed rule pages (`docs/rules/`) equal a fresh `jccs_api.docs.generate_rule_pages` of the rule files:
        none missing, out of date or left over. Fix: `python scripts/generate_docs.py`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_script().stale_pages(), [], "stale rule pages")


def JT_rule_pages_cover_both_sets() -> None:
    """
        Both rulesets have their index page; every rule code of the rule files of a set appears in its index, and the
        index lists no other code.

        Returns
        ----------
        None
            Nothing.
    """
    for name, (prefix, _) in RULESETS.items():
        index: Path = ADDON_DIRECTORY / "docs" / "rules" / name / "README.md"
        Assertion(index.is_file(), f"{name}: index page")
        listed: set[str] = set(re.findall(rf"`({re.escape(prefix)}[A-Z0-9]+)`", index.read_text(encoding="utf-8") if index.is_file() else ""))
        codes: set[str] = set(_rule_codes(name).values())
        Assertion(bool(codes) and all(code.startswith(prefix) for code in codes), f"{name}: rule codes")
        Assertion.eq(sorted(codes - listed), [], f"{name}: rule codes missing from the index")
        Assertion.eq(sorted(listed - codes), [], f"{name}: index codes without a rule")


def JT_docs_url_per_set() -> None:
    """
        The `docs_url` of the manifest, filled with the set and the code of each rule, names the rule page of its set
        in this repository and an anchor that the generated page holds.

        Returns
        ----------
        None
            Nothing.
    """
    template: str = ADDON.docs_url or ""
    Assertion(template.startswith("https://") and DOCS_URL_MARKER in template and "{code}" in template, f"docs_url: {template}")
    for name in RULESETS:
        for path, code in _rule_codes(name).items():
            url: str = template.format(set=name, category=path.parent.name, name=path.stem, code=code, id=f"{path.parent.name}/{path.stem}")
            page, _, anchor = url.split(DOCS_URL_MARKER, 1)[1].partition("#")
            text: str = (ADDON_DIRECTORY / page).read_text(encoding="utf-8") if (ADDON_DIRECTORY / page).is_file() else ""
            Assertion(anchor == code and f'<a id="{anchor}"></a>' in text, f"{code}: anchor in {page}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Documentation of the addon: hand-written pages, changelog, ruleset sources and generated rule pages.
JTT_TYPESCRIPT_DOCS_Pages: JarTest = JarTest()
JTT_TYPESCRIPT_DOCS_Pages.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_DOCS_Pages.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_DOCS_Pages))
