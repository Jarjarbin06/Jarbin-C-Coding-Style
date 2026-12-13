"""
    Rule reference pages of the TypeScript addon (plan 27, section 14): `docs/rules/google/` and `docs/rules/core/`,
    one `README.md` per ruleset (its rule table) and one page per category, generated from the rule files by
    `jccs_api.docs.generate_rule_pages`, in the format of the JCCS rule reference. Unchanged pages are not rewritten.
    Each code cell of the "All rules" table of a set page gets an `id` anchor named after the code: the target of the
    manifest `docs_url` (`<set>/README.md#<code>`).

    Usage, from the folder of the addon, in the environment of JCCS:

        PYTHONPATH=. uv run --project ../.. python scripts/generate_docs.py [--check]

    With `--check`, nothing is written: the script lists the pages that are missing, out of date or no longer
    generated, and exits with 1 when there is one.
"""
import re
import sys
import tempfile
from pathlib import Path


# Folder of the addon.
ADDON_DIRECTORY: Path = Path(__file__).resolve().parent.parent

# Folder of the generated rule pages.
RULES_DOCS: Path = ADDON_DIRECTORY / "docs" / "rules"

# Row of the "All rules" table of a set page: its code cell receives an `id` anchor named after the rule code, the
# target of the manifest `docs_url` (`<set>/README.md#<code>`).
RULE_ROW_PATTERN: re.Pattern[str] = re.compile(r"^\| \[`([A-Z0-9]+-[A-Z0-9]+)`\]", re.MULTILINE)


def generate(output: Path) -> tuple[Path, ...]:
    """
        Write the rule pages of every ruleset of the addon.

        Parameters
        ----------
        output : Path
            Folder that receives one folder per ruleset.

        Returns
        ----------
        tuple[Path, ...]
            Every page, sorted.
    """
    from jccs_api.docs import generate_rule_pages
    from jccs_typescript.addon import ADDON

    pages: tuple[Path, ...] = generate_rule_pages(ADDON, output)
    for page in pages:
        if page.name == "README.md":
            text: str = page.read_text(encoding="utf-8")
            anchored: str = RULE_ROW_PATTERN.sub(lambda match: f'| <a id="{match.group(1)}"></a>[`{match.group(1)}`]', text)
            if anchored != text:
                page.write_text(anchored, encoding="utf-8")
    return pages


def stale_pages(output: Path = RULES_DOCS) -> list[str]:
    """
        Pages of a folder that differ from a fresh generation: missing, different, or left over.

        Parameters
        ----------
        output : Path
            Folder of the committed pages.

        Returns
        ----------
        list[str]
            Relative paths with their problem (`google/README.md: out of date`), sorted; empty when up to date.
    """
    with tempfile.TemporaryDirectory(prefix="jccs-typescript-docs-") as directory:
        fresh: Path = Path(directory)
        expected: dict[str, bytes] = {str(page.relative_to(fresh)): page.read_bytes() for page in generate(fresh)}
    present: dict[str, bytes] = {str(page.relative_to(output)): page.read_bytes() for page in output.rglob("*.md")} if output.is_dir() else {}
    problems: list[str] = []
    for name, content in expected.items():
        if name not in present:
            problems.append(f"{name}: missing")
        elif present[name] != content:
            problems.append(f"{name}: out of date")
    problems.extend(f"{name}: no longer generated" for name in present if name not in expected)
    return sorted(problems)


def main(arguments: list[str]) -> int:
    """
        Generate the pages, or check them with `--check`.

        Parameters
        ----------
        arguments : list[str]
            Command-line arguments.

        Returns
        ----------
        int
            0 on success, 1 when `--check` finds a stale page, 2 on a bad argument.
    """
    if arguments not in ([], ["--check"]):
        print("usage: generate_docs.py [--check]", file=sys.stderr)
        return 2
    if arguments:
        problems: list[str] = stale_pages()
        for problem in problems:
            print(f"docs/rules/{problem}")
        if problems:
            print("Run: PYTHONPATH=. uv run --project ../.. python scripts/generate_docs.py", file=sys.stderr)
        return 1 if problems else 0
    for page in generate(RULES_DOCS):
        print(page.relative_to(ADDON_DIRECTORY))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
