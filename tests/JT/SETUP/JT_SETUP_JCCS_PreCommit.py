from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import PROGRAM_URL
from sources.enums import InitAction
from sources.setup.precommit import CREATED_HEADER, merge_pre_commit
from tests.JT.helpers import suite_exit_code


# Version written in `rev` by the merges of these tests.
VERSION: str = "2.2.0"

# Cache directory given to the merges of these tests.
CACHE: str = ".JCCS/cache"


def JT_pre_commit_create_and_keep() -> None:
    """
        A missing file is created with the entry; a file that already lists `jccs-check` is kept, with a note when
        its `rev` is another version.

        Returns
        ----------
        None
            Nothing.
    """
    created = merge_pre_commit(None, VERSION, CACHE)
    Assertion.eq(created.kind, InitAction.CREATE, "created")
    Assertion(created.text is not None and created.text.startswith(f"{CREATED_HEADER}\nrepos:\n  - repo: {PROGRAM_URL}\n    rev: v2.2.0\n"), f"{created.text!r}")
    Assertion("      args: [--cache, .JCCS/cache]\n" in (created.text or ""), "cache argument")
    same = merge_pre_commit(created.text, VERSION, CACHE)
    Assertion.eq((same.kind, same.text, same.note), (InitAction.KEEP, None, "jccs-check already listed"), "kept")
    older = merge_pre_commit((created.text or "").replace("v2.2.0", "v2.1.0"), VERSION, CACHE)
    Assertion("v2.1.0" in older.note and older.kind is InitAction.KEEP, f"rev note: {older.note}")


def JT_pre_commit_insert() -> None:
    """
        The entry goes after the last item of the `repos` block, with the indentation of its first item (2 spaces
        in an empty block), before the next top-level key; comments and the rest of the file are kept.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "default_stages: [pre-commit]\nrepos:\n- repo: local\n  hooks:\n  - id: lint\n\n# CI settings\nci:\n  autofix: false\n"
    merged = merge_pre_commit(text, VERSION, CACHE)
    Assertion.eq(merged.kind, InitAction.INSERT, "inserted")
    lines: list[str] = (merged.text or "").splitlines()
    Assertion.eq(lines[5], f"- repo: {PROGRAM_URL}", "column of the first item")
    Assertion.eq(lines[4], "  - id: lint", "after the last item")
    Assertion(lines.index("# CI settings") > lines.index(f"- repo: {PROGRAM_URL}") and lines[-2:] == ["ci:", "  autofix: false"], "rest kept")
    empty = merge_pre_commit("repos:\n# none yet\nci:\n  x: 1\n", VERSION, CACHE)
    Assertion.eq((empty.text or "").splitlines()[1], f"  - repo: {PROGRAM_URL}", "empty block: 2 spaces right after repos")
    indented = merge_pre_commit("repos:\n    - repo: local\n      hooks: []\n", VERSION, CACHE)
    Assertion.eq((indented.text or "").splitlines()[3], f"    - repo: {PROGRAM_URL}", "4-space items")
    quoted = merge_pre_commit("repos:\n  - repo: local\n    hooks:\n      - id: x\n        args: ['*.c', \"&a\"]\n", VERSION, CACHE)
    Assertion.eq(quoted.kind, InitAction.INSERT, "quoted * and & are not anchors")


def JT_pre_commit_refusals() -> None:
    """
        Layouts JCCS does not edit are refused with a reason, whatever `--force`: no `repos:` key, flow style,
        tabs, anchors or aliases, several documents.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, str] = {
        "no top-level repos": "ci:\n  autofix: false\n",
        "flow style": "repos: []\n",
        "tabs": "repos:\n\t- repo: local\n",
        "anchors": "repos:\n  - repo: local\n    hooks: &h\n      - id: x\n  - repo: other\n    hooks: *h\n",
        "several YAML documents": "repos:\n  - repo: local\n---\nrepos: []\n",
    }
    for name, text in cases.items():
        merged = merge_pre_commit(text, VERSION, CACHE)
        Assertion(merged.refusal != "" and merged.text is None, f"{name}: {merged}")
    Assertion.eq(merge_pre_commit("---\nrepos:\n  - repo: local\n", VERSION, CACHE).kind, InitAction.INSERT, "leading document marker accepted")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the line-based merge of `.pre-commit-config.yaml` (sources/setup/precommit.py).
JTT_JCCS_SETUP_PreCommit: JarTest = JarTest()
JTT_JCCS_SETUP_PreCommit.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_SETUP_PreCommit.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_SETUP_PreCommit))
