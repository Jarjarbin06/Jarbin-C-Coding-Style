"""
    Rule reference of the Python addon (plan 23, section 10.5): writes `docs/rules/<set>/README.md` and
    `docs/rules/<set>/<category>.md` with `jccs_api.docs.generate_rule_pages`, and the index `docs/rules/README.md`. Each
    code cell of a set page gets an `id` anchor named after the code: the target of the manifest `docs_url`.
    With `--check`, writes nothing and exits with 1 when a page is missing or out of date.
"""
import re
import sys
import tempfile
from pathlib import Path

from jccs_api.docs import generate_rule_pages
from jccs_python.addon import ADDON


# Folder of the addon (parent of `scripts/`).
ADDON_DIRECTORY: Path = Path(__file__).resolve().parent.parent

# Folder of the generated rule reference.
RULES_DIRECTORY: Path = ADDON_DIRECTORY / "docs" / "rules"

# Index of the rule reference: one line per ruleset, written after the generated pages.
INDEX_TEXT: str = """# Rules of jccs-python

Rule reference of the **jccs-python** addon, generated from its rule files by `scripts/generate_docs.py`. Do not
edit these pages by hand.

| Set                          | Guide                              | Default | Prefix      |
|------------------------------|------------------------------------|---------|-------------|
| [`pep8`](pep8/README.md)     | PEP 8, Style Guide for Python Code | yes     | `PYPEP8-`   |
| [`google`](google/README.md) | Google Python Style Guide          | no      | `PYGOOGLE-` |
| [`pep257`](pep257/README.md) | PEP 257, Docstring Conventions     | no      | `PYPEP257-` |

## See also

- [jccs-python](../../README.md): install, presets, settings and combining rulesets
"""

# Exit code when the pages are up to date (or were written).
EXIT_SUCCESS: int = 0

# Exit code of `--check` when a page is missing, extra or out of date.
EXIT_OUTDATED: int = 1

# Row of the "All rules" table of a set page: its code cell receives an `id` anchor named after the rule code, the
# target of the manifest `docs_url` (`<set>/README.md#<code>`).
RULE_ROW_PATTERN: re.Pattern[str] = re.compile(r"^\| \[`([A-Z0-9]+-[A-Z0-9]+)`\]", re.MULTILINE)


def generate(output: Path) -> dict[str, bytes]:
    """
        Write the rule reference into a folder.

        Parameters
        ----------
        output : Path
            Folder that receives the pages.

        Returns
        ----------
        dict[str, bytes]
            Content of every page, by path relative to the folder.
    """
    output.mkdir(parents=True, exist_ok=True)
    (output / "README.md").write_text(INDEX_TEXT, encoding="utf-8")
    pages: list[Path] = [*generate_rule_pages(ADDON, output), output / "README.md"]
    for page in pages:
        if page.name == "README.md" and page.parent != output:
            text: str = page.read_text(encoding="utf-8")
            page.write_text(RULE_ROW_PATTERN.sub(lambda match: f'| <a id="{match.group(1)}"></a>[`{match.group(1)}`]', text), encoding="utf-8")
    return {page.relative_to(output).as_posix(): page.read_bytes() for page in pages}


def outdated(output: Path = RULES_DIRECTORY) -> list[str]:
    """
        Pages of a folder that differ from a fresh generation (missing, extra or changed).

        Parameters
        ----------
        output : Path
            Folder of the committed pages.

        Returns
        ----------
        list[str]
            Relative paths of the pages to regenerate, sorted.
    """
    with tempfile.TemporaryDirectory() as scratch:
        expected: dict[str, bytes] = generate(Path(scratch))
    current: dict[str, bytes] = {path.relative_to(output).as_posix(): path.read_bytes() for path in output.rglob("*.md")} if output.is_dir() else {}
    return sorted(path for path in expected.keys() | current.keys() if expected.get(path) != current.get(path))


def main(arguments: list[str]) -> int:
    """
        Write the rule reference, or check it with `--check`.

        Parameters
        ----------
        arguments : list[str]
            Command-line arguments.

        Returns
        ----------
        int
            EXIT_SUCCESS, or EXIT_OUTDATED when `--check` finds a page to regenerate.
    """
    if "--check" in arguments:
        stale: list[str] = outdated()
        for path in stale:
            print(f"out of date: docs/rules/{path}")
        return EXIT_OUTDATED if stale else EXIT_SUCCESS
    for path in sorted(RULES_DIRECTORY.rglob("*.md")) if RULES_DIRECTORY.is_dir() else ():
        path.unlink()
    pages: dict[str, bytes] = generate(RULES_DIRECTORY)
    print(f"{len(pages)} pages in docs/rules/")
    return EXIT_SUCCESS


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
