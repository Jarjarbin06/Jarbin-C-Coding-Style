# 19: Public API for addons

Code:    jccs_api/, sources/addons/, pyproject.toml
Plans:   01-core-architecture.md, 12-distribution-and-maintenance.md, 18-addon-system.md, 20-language-frontends.md,
         21-extension-registries.md
Checked: 2026-12-10
Status:  accepted
Version: 3.0.0
Prefix:  API-

What `jccs_api` is: the second top-level package of the `jarbin-c-coding-style` distribution, the only module an
addon imports, with a small, documented and versioned surface over the internals of `sources`.

## 1. Purpose and scope

`sources` is the implementation and stays private: renaming it `jccs` would let addons (and users) import any
internal module and freeze the whole code base as an API. Instead, `jccs_api` exposes exactly what an addon needs
and nothing else (API-01).

In scope: the package layout, every exported name, the stability rules, errors, the test kit, how the package is
built and shipped, and how JCCS checks that the surface does not drift.

Out of scope: the semantics of frontends (plan 20) and of primitives, rules, fixers and presets (plan 21); this plan
only fixes their public shape.

## 2. Package and distribution

### 2.1 Layout

```text
jccs_api/
├── __init__.py          API_VERSION, API_REVISION, require, the common names (Addon, Language, ref, ExitCode, ...)
├── addon.py             Addon, Language, ConfigKey, ref, LazyRef
├── analysis.py          SourceFile, Line, Token, Node, Unit, Facts, Position, CommonNodeKind, CommonTokenKind
├── frontend.py          LanguageFrontend, FileKindSpec, ProjectHints, LanguageIndex, Vocabulary, Verifier, Health
├── primitives.py        Primitive, CheckRun, ProjectView, Finding, node_finding, token_finding, Layer, ArgumentSpec,
│                        ArgumentType
├── fixers.py            Fixer, FixContext, Edit, FixApplicability
├── errors.py            JccsError, ConfigError, UsageError, ProjectEnvironmentError, AddonError, ExitCode
├── testing.py           test kit (section 8)
├── docs.py              generate_rule_pages (plan 18, section 13)
└── py.typed             type information for addon authors
```

- `jccs_api` is shipped in the same wheel and sdist as `sources` (`[tool.hatch.build.targets.wheel] packages =
  ["sources", "jccs_api"]`); there is no separate `jccs-api` distribution (API-02). An addon depends on
  `jarbin-c-coding-style>=3.0,<4`.
- `bin/jccs` already puts the repository root on `sys.path`, so a git checkout imports `jccs_api` like `sources`.
- `tool.uv.package` is `false` up to 2.2.0: a checkout imports `sources` and `jccs_api` through the `sys.path` of
  `bin/jccs`. An addon's own test suite depends on JCCS from PyPI or from a path
  (`uv add --editable ../Jarbin-C-Coding-Style`), which needs `package = true` for editable installs, so 3.0.0
  switches `tool.uv.package` to `true` (API-08, plan 12 DIST decisions).

### 2.2 Relation with `sources`

- `jccs_api` modules import from `sources` and re-export, wrap or adapt. `sources` never imports `jccs_api`, except
  `sources/addons/` (which validates objects built with it) (API-03).
- A re-exported class is the same class (`jccs_api.errors.ConfigError is sources.errors.config.ConfigError`), so
  `isinstance` and the application's error handling work unchanged.
- Where an internal type is too wide (for example `ProjectContext`, which holds the C indexes), `jccs_api` exposes a
  narrow protocol or a read-only view instead (`ProjectView`, section 5.3).

## 3. Stability rules

| Rule     | Content                                                                                                                                     |
|----------|---------------------------------------------------------------------------------------------------------------------------------------------|
| `API-S1` | Every name in `__all__` of a `jccs_api` module is public; nothing else is                                                                   |
| `API-S2` | Within an API major version, a public name is never removed or renamed, a parameter never removed, a return type never narrowed for callers |
| `API-S3` | Additions (new names, new optional parameters, new fields with defaults) increment `API_REVISION`                                           |
| `API-S4` | A deprecated name keeps working for the whole major version and emits `DeprecationWarning` once                                             |
| `API-S5` | Abstract methods are never added to a public base class within a major version (new hooks get a default)                                    |
| `API-S6` | Dataclasses handed to addons are frozen; addons never mutate JCCS objects                                                                   |
| `API-S7` | Enums used by addons are open where languages extend them (token and node kinds are strings, section 5.1)                                   |

A JarTest (`JT_API_JCCS_Surface`) compares the public surface (names, signatures, base classes, dataclass fields)
with `tests/JT/API/surface.json`; a difference fails until the snapshot is updated together with `API_REVISION`
or, for a removal, `API_VERSION` (API-04).

## 4. Addon declaration (`jccs_api.addon`)

| Name                                                                                          | Kind      | Content                                                          |
|-----------------------------------------------------------------------------------------------|-----------|------------------------------------------------------------------|
| `Addon(...)`                                                                                  | dataclass | The manifest (plan 18, section 4.1), `rulesets` field (plan 22)  |
| `Language(name, kinds, frontend, shebangs=(), vocabulary=None, comment_syntax=None)`          | dataclass | A language (plan 20, section 3)                                  |
| `ConfigKey(name, type, default=None, minimum=None, maximum=None, choices=(), description="")` | dataclass | One key of `[addon:<name>]`                                      |
| `ref("module:attribute") -> LazyRef`                                                          | function  | Lazy reference resolved on first use                             |
| `LazyRef.resolve() -> object`                                                                 | method    | Imports and caches; raises `AddonLoadError` naming the reference |

`Addon` validates its own static fields at construction (names, patterns, types) so that the addon's test suite
catches mistakes with a plain `import`.

## 5. Analysis and frontends (`jccs_api.analysis`, `jccs_api.frontend`)

### 5.1 Analysis model

The generic analysis model of plan 20 (section 5) is public:

| Name                                | Shape                                                                                                                |
|-------------------------------------|----------------------------------------------------------------------------------------------------------------------|
| `SourceFile`                        | path, raw bytes, text, lines, language, kind (`<language>:<kind>`), decode state; `position(offset)`, `line(n)`      |
| `Line`                              | number, start, text, eol, `end`, `is_blank`                                                                          |
| `Token`                             | kind (`str`), text, index, offset, line, column, end positions, `trivia: bool`, `flags: frozenset[str]`              |
| `Node`                              | kind (`str`), first and last token, children, fields; `walk`, `descendants`, `nearest`, positions                    |
| `Unit`                              | protocol: `source`, `tokens`, `tree`, `errors`, `comments`, `nodes(*kinds)`, `contexts(offset)`, `tokens_on_line(n)` |
| `Facts`                             | protocol: `to_dict()`, `from_dict()`, `names_defined()`, `names_used()`                                              |
| `CommonNodeKind`, `CommonTokenKind` | string constants of the common vocabulary (plan 20, section 5.3)                                                     |

Token and node kinds are plain strings (`"identifier"`, `"function_definition"`), not enums, so that every language
brings its own; the C enums `TokenKind` and `NodeKind` stay internal and are `StrEnum`s whose values are those
strings (API-05).

### 5.2 Frontend interface

`LanguageFrontend` (plan 20, section 4) with its data types `FileKindSpec`, `ProjectHints`, `LanguageIndex`,
`Vocabulary`, `Verifier` and `Health`. An addon subclasses `LanguageFrontend`; the base class implements the optional hooks with neutral
defaults (API-S5).

### 5.3 Read-only project view

Primitives receive a `CheckRun` whose `project` is a `ProjectView`:

| Member                           | Content                                           |
|----------------------------------|---------------------------------------------------|
| `root`                           | Project root (`Path`)                             |
| `files(language=None, kinds=())` | Source files, optionally of one language or kinds |
| `unit(path)`                     | Analysed `Unit` of a file (lazy), or None         |
| `index(language)`                | Cross-file `LanguageIndex` of a language, or None |
| `settings(addon) -> Mapping`     | Typed `[addon:<name>]` values                     |

The vanilla `ProjectContext` implements `ProjectView`; its C fields are reached by vanilla primitives directly and
are not part of the API (C stays vanilla, addons have their own index).

## 6. Errors (`jccs_api.errors`)

| Name                       | Re-export of / new                          | Exit code               |
|----------------------------|---------------------------------------------|-------------------------|
| `JccsError`                | `sources.errors.base.JccsError`             | 1 (class default)       |
| `ConfigError`              | `sources.errors.config.ConfigError`         | 3, with `path`/`line`   |
| `UsageError`               | `sources.errors.usage.UsageError`           | 2                       |
| `ProjectEnvironmentError`  | `sources.errors.environment.ProjectEnvironmentError` | 4              |
| `AddonError`               | new, `sources/errors/addons.py`             | 4 (class default)       |
| `ExitCode`                 | `sources.enums.ExitCode`                    | -                       |
| `suggestion_hint`          | `sources.errors.base.suggestion_hint`       | -                       |

- Subclasses defined by addons gain the class attributes `code: str | None`, `advice: str | None` and are
  registered by name when their module is loaded (`Addon.errors`), for `jccs explain <code>` (plan 18, section 9).
- `JccsError.__init_subclass__` refuses `exit_code` in `{OK, FINDINGS, UPDATE_AVAILABLE, INTERRUPTED}` for classes
  outside `sources` (API-06).
- Raising a plain exception from a primitive is allowed (it becomes an internal-error diagnostic); raising a
  `JccsError` from a primitive is a programming error and is treated the same way.

## 7. Versioning

- `API_VERSION = 1` for the whole 3.x series (ADD-08); `API_REVISION` starts at `0` in 3.0.0.
- A deprecated name works, with its warning, until the last 3.x release and is removed by 4.0.0 (API 2) (API-10).
- `jccs_api.require(revision)` lets an addon fail early with a clear message when it needs newer additions.
- The surface snapshot (section 3) is the source of truth; `CHANGELOG.md` gets a `### API` subsection whenever
  `API_REVISION` changes.
- `docs/reference/api/` is generated from the docstrings of the public names (`scripts/generate_docs.py`), so the
  documentation cannot drift from the code (API-07).

## 8. Test kit (`jccs_api.testing`)

| Name                                                        | Use                                                                                |
|-------------------------------------------------------------|------------------------------------------------------------------------------------|
| `check_manifest(addon)`                                     | Validation, references, no `sources` import (walks the addon modules)              |
| `check_rules(addon)`                                        | Every rule file loads with the addon registered; examples pass                     |
| `check_primitives(addon)`, `check_fixers(addon)`            | Contracts: qualified kinds, parameters, determinism on examples, fixer idempotence |
| `check_frontend(language, samples)`                         | Lossless tokens, positions, error tolerance, facts round trip                      |
| `run_check(files, config="", addons=(...), languages=None)` | In-memory check; returns `CheckResult(diagnostics, outcome, report)`               |
| `run_fix(files, ...)`                                       | In-memory fix; returns the fixed texts and the applied fixes                       |
| `SelfTestCase(id, description, run)`                        | Self-test case of the manifest `selftest` function (plan 18, section 12.3)         |
| `addon_contract_suite(addon) -> JarTest`                    | A JarTest group of every `check_*` above, for the addon's own suite                |

- The kit uses JarTest only (`jarbin_toolkit_jartest`), never pytest (QA rules of plan 11); `jarbin-toolkit-jartest`
  becomes an optional dependency `jarbin-c-coding-style[addon-dev]` (API-09).
- Every helper builds an isolated `AddonSet` (plan 18, ADD-15) and a temporary project; none reads the user's
  global directory or entry points.

## 9. Tests of the API itself

| Test                    | Checks                                                                                 |
|-------------------------|----------------------------------------------------------------------------------------|
| `JT_API_JCCS_Surface`   | Snapshot of the public surface (section 3)                                             |
| `JT_API_JCCS_Isolation` | Importing `jccs_api` does not import the engine, parser or primitives (startup)        |
| `JT_API_JCCS_Errors`    | Re-exports are the same classes; forbidden exit codes refused; addon prefix in reports |
| `JT_API_JCCS_Testing`   | The test kit on the sample addon (plan 18, ADD-12)                                     |
| `JT_API_JCCS_Docs`      | `docs/reference/api/` is up to date (part of `make docs --check`)                      |

## 10. Decisions

| ID       | Topic                | Decision                                                                                          | Status   |
|----------|----------------------|---------------------------------------------------------------------------------------------------|----------|
| `API-01` | Public package       | `jccs_api`, a second top-level package; `sources` stays private and is never renamed              | accepted |
| `API-02` | Distribution         | Shipped in the `jarbin-c-coding-style` wheel and sdist; no separate distribution                  | accepted |
| `API-03` | Direction of imports | `jccs_api` imports `sources`; `sources` imports `jccs_api` only in `sources/addons/`              | accepted |
| `API-04` | Surface guard        | JarTest snapshot of names, signatures and fields; changes go with `API_REVISION` or `API_VERSION` | accepted |
| `API-05` | Kinds                | Token and node kinds are strings in the API; C enums stay internal with the same values           | accepted |
| `API-06` | Exit codes of addons | Outcome exit codes are refused for error classes outside `sources`                                | accepted |
| `API-07` | API documentation    | Generated from docstrings into `docs/reference/api/`, checked by `make docs --check`              | accepted |
| `API-08` | Editable installs    | `tool.uv.package = true` so addon authors can depend on a checkout                                | accepted |
| `API-09` | Test kit dependency  | `jarbin-c-coding-style[addon-dev]` pulls `jarbin-toolkit-jartest`; the kit uses JarTest only      | accepted |
| `API-10` | Deprecation          | Deprecated names live until the end of the major version (3.x) and are removed by the next (4.0.0) | accepted |
| `API-11` | No stub distribution | `jccs_api` is never published alone; addons depend on `jarbin-c-coding-style`                      | accepted |

## 11. Invariants and limits

INVARIANT: an addon that imports only `jccs_api` keeps working across every JCCS 3.x release with API 1
           (`JT_API_JCCS_Surface`).
INVARIANT: `import jccs_api` loads no analysis or engine module (`JT_API_JCCS_Isolation`).
INVARIANT: errors raised by addons are instances of `sources.errors` classes and are reported by
           `sources/application.py` without special cases beyond the `[<addon>]` prefix.
LIMIT:     Python cannot forbid an addon from importing `sources`; `check_manifest` detects it in the addon's tests and
           `jccs addons --check` reports it as a warning.

## 12. Open questions

None: a stub distribution was declined (API-11) and the deprecation policy decided (API-10) on 2026-12-10.
