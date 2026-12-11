import importlib.util
import re
from pathlib import Path
from types import ModuleType

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_cpp.addon import ADDON

from ..helpers import suite_exit_code


# Folder of the addon.
ADDON_DIRECTORY: Path = Path(__file__).resolve().parents[3]

# Hand-written pages of the addon whose relative links are checked.
PAGES: tuple[Path, ...] = (ADDON_DIRECTORY / "README.md", ADDON_DIRECTORY / "CHANGELOG.md")

# First `code` key of a rule file: the code of the rule.
RULE_CODE: re.Pattern[str] = re.compile(r"^code = (\S+)$", re.MULTILINE)

# A relative Markdown link target, without its anchor: `](docs/rules/core/README.md#x)` gives `docs/rules/core/README.md`.
RELATIVE_LINK: re.Pattern[str] = re.compile(r"\]\((?!https?:|mailto:|#)([^)#\s]+)(?:#[^)\s]*)?\)")


def _script() -> ModuleType:
    """
        The module `scripts/generate_docs.py` (the scripts folder is not a package).

        Returns
        ----------
        ModuleType
            The loaded module.
    """
    spec = importlib.util.spec_from_file_location("jccs_cpp_generate_docs", ADDON_DIRECTORY / "scripts" / "generate_docs.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
    for name, prefix in (("core", "CPPCORE-"), ("google", "CPPGOOGLE-")):
        index: str = (ADDON_DIRECTORY / "docs" / "rules" / name / "README.md").read_text(encoding="utf-8")
        listed: set[str] = set(re.findall(rf"`({re.escape(prefix)}[A-Z0-9]+)`", index))
        codes: set[str] = set()
        for path in sorted((ADDON_DIRECTORY / "jccs_cpp" / "rulesets" / name).glob("*/*.ini")):
            match: re.Match[str] | None = RULE_CODE.search(path.read_text(encoding="utf-8"))
            codes.add(match.group(1) if match else f"{path.name}: no code")
        Assertion(bool(codes) and all(code.startswith(prefix) for code in codes), f"{name}: rule codes")
        Assertion.eq(sorted(codes - listed), [], f"{name}: rule codes missing from the index")
        Assertion.eq(sorted(listed - codes), [], f"{name}: index codes without a rule")


def JT_readme_links() -> None:
    """
        Every relative link of the README and the CHANGELOG points to a file of the addon.

        Returns
        ----------
        None
            Nothing.
    """
    broken: list[str] = []
    for page in PAGES:
        for target in RELATIVE_LINK.findall(page.read_text(encoding="utf-8")):
            if not (page.parent / target).exists():
                broken.append(f"{page.name}: {target}")
    Assertion.eq(broken, [], "broken links")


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
    marker: str = "/addons/jccs-cpp/"
    Assertion(template.startswith("https://") and marker in template and "{code}" in template, f"docs_url: {template}")
    for name in ("core", "google"):
        for path in sorted((ADDON_DIRECTORY / "jccs_cpp" / "rulesets" / name).glob("*/*.ini")):
            match: re.Match[str] | None = RULE_CODE.search(path.read_text(encoding="utf-8"))
            Assertion(match is not None, f"{path.name}: rule code")
            code: str = match.group(1) if match else ""
            url: str = template.format(set=name, category=path.parent.name, name=path.stem, code=code, id=f"{path.parent.name}/{path.stem}")
            page, _, anchor = url.split(marker, 1)[1].partition("#")
            text: str = (ADDON_DIRECTORY / page).read_text(encoding="utf-8") if (ADDON_DIRECTORY / page).is_file() else ""
            Assertion(anchor == code and f'<a id="{anchor}"></a>' in text, f"{code}: anchor in {page}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Documentation of the addon: generated rule pages up to date, README links.
JTT_CPP_DOCS_Pages: JarTest = JarTest()
JTT_CPP_DOCS_Pages.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_DOCS_Pages.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_DOCS_Pages))
