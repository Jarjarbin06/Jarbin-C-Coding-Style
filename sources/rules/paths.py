from pathlib import Path


# Directory of the built-in rule files. Kept in a module without imports so that cheap code paths (shell
# completion, `--paths`) can use it without loading the rule system.
BUILTIN_RULES_DIRECTORY: Path = Path(__file__).resolve().parent / "categories"
