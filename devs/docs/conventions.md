# Conventions

Code:    sources/
Plans:   devs/plans/01-core-architecture.md
Checked: 2026-12-07

The code conventions every module of `sources/` follows. New code MUST follow them; review rejects code that does not.

## 1. Language

- Python 3.12 (`pyproject.toml`, `requires-python = ">=3.12"`); `uv` manages the environment.
- Identifiers, comments, docstrings, messages, commit messages: English.
- No AI attribution anywhere: no `Co-Authored-By`, no "generated with", no tool names in code, docs or commits.
- Runtime dependencies are only the pinned `jarbin-toolkit-*` packages (`sources/constants.py:RUNTIME_DEPENDENCIES`);
  everything else is the standard library.

## 2. Types

- Every function, method and parameter has type hints, including `-> None`.
- Every assigned local and module variable is annotated: `paths: list[str] = []`, `code: int = 0`.
- Built-in generics and `|` unions: `dict[str, int]`, `Path | None`. Abstract types come from `collections.abc`.
- Class-level constants of a base class are `ClassVar` (`sources/subcommands/base.py:Command.spec`,
  `sources/rules/primitives/base.py:Primitive.kind`).
- `from __future__ import annotations` is used only where forward references need it (`sources/cli/arguments.py`).

## 3. Docstrings

Every module-level function, class and method has a docstring. The text is indented 4 spaces past the opening quotes,
and section underlines are always 10 dashes, `Returns` included.

Function:

```python
def discover_files(root: Path, *, exclude: tuple[str, ...] = (), use_gitignore: bool = True) -> list[str]:
    """
        List the files of a project.

        Parameters
        ----------
        root : Path
            Project root.
        exclude : tuple[str, ...]
            Globs of files removed from the project.
        use_gitignore : bool
            In a git work tree, list only files git does not ignore.

        Returns
        ----------
        list[str]
            Relative POSIX paths, sorted.
    """
```

Rules:

- Order: description, `Parameters`, `Returns`, `Raises`. `Parameters` is left out when there is none.
- `Returns` is always present; a function without a result documents `None` / `Nothing.`.
- `Raises` lists every `JccsError` subclass the function raises on purpose.
- Each entry is `name : type` then the description on the next line, indented 4 more spaces.
- Varargs are written `*args : Any`, `**kwargs : Any`.

Class:

```python
@dataclass(frozen=True, slots=True)
class LoadedFiles:
    """
        Content of the project files read from disk.
        (dataclass)

        Attributes
        ----------
        contents : dict[str, bytes]
            Content of every loaded file, by relative POSIX path.
        skipped : dict[str, str]
            Files listed without content, with the reason.
    """
```

- The line after the description names the kind or the inheritance chain in parentheses: `(dataclass)`,
  `(StrEnum)`, `(ABC -> Primitive)`, `(JException -> JErrorValue)`, `(Fixer)`.
- `Attributes` lists every field or public attribute; it is left out when there is none.
- Docstrings cite the plan section that motivates a behaviour: `(plan 07, section 6)`.

## 4. Constants and enums

- Every module-level constant has a comment on the line above it, saying what it is (not its value):

  ```python
  # Longest time given to git to list the files of a repository, in seconds.
  GIT_TIMEOUT: float = 30.0
  ```

- Constants are `UPPER_SNAKE_CASE`, typed, and defined after the imports, before the first class or function.
- A constant used by more than one file lives in `sources/constants.py`, in the section of its domain; a constant
  used by one file only stays in that file. Registries built from classes or handlers (`PRIMITIVES`, `FIXERS`,
  `COMMANDS`) stay in their packages to avoid import cycles.
- Mappings exposed as constants are read-only: `MappingProxyType`, `frozenset`, tuples.
- Every enum lives in `sources/enums.py`; each member has a comment above it, and the class docstring lists every
  member. `StrEnum` for values that appear in files or on the command line, `IntEnum` for exit codes and layers.
- CLI flags are data in `sources/constants.py`, one `FlagSpec` per flag with a comment above it.

## 5. Data classes

- Value objects are `@dataclass(frozen=True, slots=True)`.
- Mutable state during an algorithm uses `@dataclass(slots=True)` and stays private to its module
  (`sources/cli/parser.py:_FlagState`, `sources/fixers/engine.py:_FileState`).
- Collections inside frozen dataclasses are tuples or `MappingProxyType`, so the object is really immutable.
- Copies with a change use `dataclasses.replace`.

## 6. Errors

- Every error the user can meet is a subclass of `sources/errors/base.py:JccsError`, with a class-level
  `exit_code` from `sources/enums.py:ExitCode`.
- A new error class goes in the `sources/errors/` file of its kind (`internal.py`, `usage.py`, `config.py`,
  `environment.py`); exceptions used for control flow and never shown go in `control.py`
  (`devs/docs/sources/errors.md` §2).
- Constructor: `JccsError(message, hint)`. The message states what is wrong, ends with a period, and quotes values
  with single quotes; the hint says what to do.
- Library code raises; only `sources/application.py:main` prints and turns errors into exit codes. Handlers return
  an `ExitCode` or raise.
- Broad `except Exception` is allowed only where the failure itself is the result (crash isolation, self-test), with
  a `# noqa: BLE001 - <reason>` comment.

## 7. Names and layout

- Modules and functions in `snake_case`, classes in `PascalCase`, module-private names start with `_`.
- Imports: standard library, third-party, then `sources.*`, each group separated by a blank line, one import per line
  for `import x`, sorted names for `from x import a, b`.
- Two blank lines before every top-level definition and before the constants block.
- Paths inside the program are POSIX strings relative to the project root (`src/main.c`); `Path` objects are for the
  filesystem only.
- Processes never read `sys.*`, `os.environ` or `Path.cwd()` outside `sources/services.py:Services.from_process` and
  `sources/application.py`; they receive a `Services`.

## 8. Comments

- Comments explain why, not what. Plans are cited by number and section.
- Section banners (`# ====` or `# ----`) separate the blocks of long data modules (`sources/constants.py`) and the
  `Run` section of test modules.

## 9. Invariants and limits

INVARIANT: every flag description is a sentence ending with a period (`tests/JT/JT_JCCS_Constants.py`).
INVARIANT: exit code values are pinned by `tests/JT/JT_JCCS_Enums.py`.
LIMIT:     line length is not enforced: 439 lines of `sources/` are longer than 120 characters (longest: 241).
LIMIT:     there is no linter or type checker in `make tests`; the conventions are checked in review.
LIMIT:     `sources/outputs/terminal/style.py` sets `JARBIN_CONSOLE_NO_BANNER` before its import
(`# noqa: E402`), the only import that is not at the top of a module for a side effect.
