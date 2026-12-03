# 01 — Core Architecture

|                     |                                  |
|---------------------|----------------------------------|
| **Status**          | Draft v0.1 — proposal for review |
| **Date**            | 2026-11-30                       |
| **Depends on**      | — (start here)                   |
| **Feeds**           | every other plan                 |
| **Decision prefix** | `ARCH-`                          |

> **Implementation note (2026-12-03).** The code follows this plan with these differences, recorded in
> `devs/docs/architecture.md`: the dispatcher lives in `sources/subcommands/runner.py` (not `cli`); `rules` imports
> `configs/ini.py` (shared INI reader) and `fixers/kinds.py` (fix kind names); `outputs` imports `engine/api.py`
> (`CheckReport`) and `rules/definition.py` (SARIF rule metadata); `engine/examples.py` and `fixers/engine.py` import
> each other's package; `utils` and `errors` use `sources/constants.py`, `sources/enums.py` and the jarbin toolkit.
> Every git call goes through `sources/utils/git.py:git_run`. No import-linter contract exists yet.

## 1. Purpose and scope

Roadmap definition: *define modules, responsibilities, dependencies, public APIs and execution lifecycle.*

**In scope**

- The package/module map (based on `tree.md`) and what each module owns.
- Allowed dependency directions between modules, and how they are enforced.
- The public API surface (what is a contract, what is internal).
- The end-to-end execution lifecycle of a process and of a `check` run.
- Cross-cutting rules: error handling, exit-code mapping, logging, I/O seams, startup cost.

**Out of scope** (owned by other plans): flag semantics (02), rule semantics (03), parsing strategy (04), config file format (05), diagnostic model details (06), fixing (07), output formats (08), performance targets (09), integrations (10), test strategy (11), packaging (12).

## 2. Inputs reviewed

- `tree.md` — proposed repository layout (`sources/` with `cli`, `subcommands`, `engine`, `rules`, `diagnostics`, `configs`, `fixers`, `integrations`, `outputs`, `utils`, `errors`).
- `flags.md` — a global surface plus five subcommands (`check`, `rule`, `info`, `update`, `test`). Adding or changing a subcommand must be a *local* change.
- Legacy sources (flag system + helper) — mined for lessons in section 9.
- Product constraints: two audiences (developer, CI/CD); rules and config live in `.ini` files; no backward compatibility.

## 3. Architectural principles

| #  | Principle                      | Consequence                                                                                                                                               |
|----|--------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| P1 | One responsibility per package | Subcommand handlers are thin; logic lives in domain packages.                                                                                             |
| P2 | Pure core, impure edges        | `analysis`, `rules`, `diagnostics` and fix *planning* are pure functions of their inputs. I/O lives in `utils`, `integrations`, `outputs`, `application`. |
| P3 | Explicit data flow             | Immutable values passed explicitly. No module-level mutable state. No import-time side effects.                                                           |
| P4 | Declarative first              | Flags, rules, config schema and formats are *data* from which help, docs, completion and validation are generated.                                        |
| P5 | Deterministic by construction  | Same inputs produce a byte-identical report (stable ordering; no wall-clock data in `--ci`).                                                              |
| P6 | Fail loud, fail typed          | Errors are exceptions from `errors/`; they become exit codes only at the process edge.                                                                    |
| P7 | Extension by registration      | Commands, rules, output formats, CI providers register through registries of the same shape.                                                              |
| P8 | Cheap startup                  | Commands that do not scan (`--help`, `--version`, `info`) never import the engine, rules or parser.                                                       |
| P9 | Testable seams                 | Filesystem, git, clock, environment and console are injected through a `Services` object.                                                                 |

## 4. Layered module map

```
                     __main__  ->  application
                                       |
                                      cli  (spec, parse, dispatch, help, completion)
                                       |
                                  subcommands/*   (check | rule | info | update | test)
                                       |
        +-------------+----------+-----+------+-----------+--------------+
        |             |          |            |           |              |
      engine        configs   fixers      outputs    integrations     (rules catalog)
        |             |          |            |           |
   analysis + rules   |      analysis      diagnostics     |
        |             |          |            |           |
        +-------------+----------+-----+------+-----------+
                                       |
                              diagnostics (model)   utils   errors
```

| Module                    | Responsibility                                                                                       | May depend on                                          | Must NOT depend on                    | Public surface                                                  |
|---------------------------|------------------------------------------------------------------------------------------------------|--------------------------------------------------------|---------------------------------------|-----------------------------------------------------------------|
| `__main__`, `application` | Process entry; build `Services`; map exceptions to exit codes. **Only place that calls `sys.exit`.** | `cli`, `errors`, `utils`                               | domain packages directly              | `main(argv) -> int`                                             |
| `cli`                     | Declarative flag/command specs, parsing, validation, dispatch, help and shell-completion generation  | `subcommands` (registry only), `errors`, `constants`   | `engine`, `rules`, `analysis`         | `parse(argv) -> Invocation`, `dispatch(Invocation) -> ExitCode` |
| `subcommands/<name>`      | `arguments.py` declares flags; `command.py` registers; `handler.py` runs                             | all domain packages                                    | other subcommands                     | `Command` protocol                                              |
| `engine`                  | Orchestrates a scan: discover, plan, analyze, collect, evaluate outcome                              | `analysis`, `rules`, `configs`, `diagnostics`, `utils` | `cli`, `subcommands`, `outputs`       | `Pipeline.run(ctx) -> RunResult`                                |
| `analysis` *(new)*        | Read, tokenize, parse and model C sources (plan 04)                                                  | `utils`, `errors`                                      | `rules`, `engine`, `configs`          | `load_unit(file, opts) -> AnalysisUnit`                         |
| `rules`                   | Base types, loader, registry, built-in categories                                                    | `analysis` (types), `diagnostics`                      | `engine`, `outputs`, `cli`, `configs` | `Rule` protocol, `RuleCatalog`, `Registry`                      |
| `configs`                 | Discover, parse, merge, validate, preset                                                             | `rules.catalog` (metadata only), `utils`, `errors`     | `engine`, rule implementations        | `resolve(...) -> ResolvedConfig`                                |
| `diagnostics`             | `Diagnostic`, `Location`, `Severity`, collection, suppression, baseline                              | `utils`, `errors`                                      | everything else                       | model types                                                     |
| `fixers`                  | Collect fixes, resolve conflicts, verify, apply, journal                                             | `analysis`, `diagnostics`, `utils`                     | `outputs`, `cli`                      | `FixEngine`                                                     |
| `outputs`                 | Render a `RunResult` into formats                                                                    | `diagnostics`, `utils`                                 | `engine`, `rules`                     | `Renderer` registry                                             |
| `integrations`            | Git, CI environment detection, editor glue                                                           | `utils`, `errors`                                      | `engine`                              | `GitRepo`, `CIEnvironment`                                      |
| `utils`, `errors`         | Filesystem/paths/text helpers; exception hierarchy and `ExitCode`                                    | stdlib only                                            | everything above                      | —                                                               |

**Boundary rules worth stating explicitly**

- `outputs` is *pure serialization* (data in, text/bytes out). `integrations/ci` is *environment interaction* (detect GitHub Actions, write `$GITHUB_STEP_SUMMARY`). A `--format github` renderer lives in `outputs`; deciding to *write a step summary* lives in `integrations/ci`.
- `configs` needs rule metadata (argument names and types) to validate config. `rules` must not import `configs`. Resolve the cycle with a metadata-only `rules/catalog.py`: `rules.loader` builds a `RuleCatalog` (no config), `configs.resolver` consumes it, and `engine` binds `ResolvedConfig` + `RuleCatalog` into the active rule instances.
- Logging (execution trace) and reporting (findings) are separate concerns. Logs go through a logger adapter; findings only through `RunResult` -> `outputs`.

## 5. Dependency enforcement

- Encode the table above as `import-linter` contracts (layers + forbidden imports) and run them in CI (plan 11).
- Third-party dependency policy: stdlib first. Every new runtime dependency requires a short ADR (what, why, size, licence, platform wheels). Candidates already on the table: `jarbin_toolkit_console`, `jarbin_toolkit_log`, `tree-sitter` + `tree-sitter-c` (plan 04), possibly a gitignore-matching library (plan 09).
- Wrap in-house libraries behind adapters (`outputs/terminal`, `utils/logging`) so they can be replaced without touching callers.

## 6. Public APIs

**Tiers**

| Tier                     | What                                                                                                                            | Stability promise                                            |
|--------------------------|---------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------|
| 1 — contract             | CLI (commands, flags, exit codes), report schemas (`json`, SARIF subset), config and rule file formats, rule IDs, `info --json` | SemVer-governed (plan 12)                                    |
| 2 — documented, unstable | Python types needed by plugin/rule authors (`jccs.rules.base`, `jccs.diagnostics`)                                              | May change in minor releases until 1.0, with changelog notes |
| 3 — internal             | everything else                                                                                                                 | No promise                                                   |

**Key protocols (sketch, not final signatures)**

```python
# errors/exit_codes.py  (values are defined in plan 02)
class ExitCode(IntEnum):
    OK = 0; INTERNAL = 1; USAGE = 2; CONFIG = 3; ENVIRONMENT = 4
    TIMEOUT = 5; FINDINGS = 84; INTERRUPTED = 130

# cli
@dataclass(frozen=True, slots=True)
class FlagSpec:      # names, value type, default, env var, repeatable, conflicts, requires, help, group
    ...
@dataclass(frozen=True, slots=True)
class CommandSpec:   # name, help, flags: tuple[FlagSpec, ...], positionals
    ...
class Command(Protocol):
    spec: CommandSpec
    def run(self, args: Mapping[str, Any], services: "Services") -> ExitCode: ...

# rules (details in plan 03)
class Rule(Protocol):
    meta: "RuleMeta"
    def check(self, view: "ScopeView", args: "RuleArgs") -> Iterable["Diagnostic"]: ...

# engine
class Pipeline:
    def run(self, ctx: "RunContext") -> "RunResult": ...

# outputs
class Renderer(Protocol):
    format: str
    def render(self, result: "RunResult", opts: "RenderOptions") -> Iterator[str | bytes]: ...

# services.py — injected seams
@dataclass(frozen=True, slots=True)
class Services:
    fs: FileSystem; git: GitRepo | None; clock: Clock
    env: Mapping[str, str]; console: Console; logger: Logger
```

## 7. Execution lifecycle

### 7.1 Process lifecycle (all commands)

1. `__main__` calls `application.main(argv)`.
2. `application` builds `Services` (real implementations) and calls `cli.parse`.
3. `cli.dispatch` resolves the subcommand and calls `Command.run`.
4. `Command.run` returns an `ExitCode`, or raises a `JccsError` subclass.
5. `application` converts the result into an integer, flushes log and output sinks, then calls `sys.exit` exactly once. `KeyboardInterrupt` becomes `ExitCode.INTERRUPTED` after flushing partial results.

### 7.2 `check` pipeline

| #  | Phase                                                                                          | Owner                  | Produces                                        | Failure -> exit                                              |
|----|------------------------------------------------------------------------------------------------|------------------------|-------------------------------------------------|--------------------------------------------------------------|
| 1  | Bootstrap                                                                                      | `application`          | `Services`, `Invocation`                        | 1                                                            |
| 2  | Parse and validate CLI                                                                         | `cli`                  | validated args                                  | 2                                                            |
| 3  | Resolve environment (root, state dirs, tty/colour/CI detection)                                | `application`, `utils` | `RunEnv`                                        | 4                                                            |
| 4  | Load rule catalog (metadata only)                                                              | `rules`                | `RuleCatalog`                                   | 3                                                            |
| 5  | Discover and load config (presets, `extends`)                                                  | `configs`              | `ResolvedConfig` (with provenance)              | 3                                                            |
| 6  | Bind: select active rules, apply `--only`/`--override`, validate arguments                     | `engine/plan.py`       | `ActivePlan` (rules + analysis layers required) | 2 / 3                                                        |
| 7  | Discover files (include/exclude, git-changed, stdin list)                                      | `engine/scanner.py`    | ordered `FileList`                              | 4                                                            |
| 8  | Per-file analysis: cache lookup, build unit (lazy layers), run rules, apply inline suppression | `engine` workers       | `FileResult[]`                                  | per-file faults become `jccs/*` diagnostics; unexpected -> 1 |
| 9  | Project-scope rules                                                                            | `engine`               | diagnostics                                     | 1                                                            |
| 10 | Post-process: baseline, ordering, de-duplication, caps                                         | `diagnostics`          | `RunResult`                                     | 3 (unreadable baseline)                                      |
| 11 | Optional fix pass (re-analyze touched files)                                                   | `fixers`               | `FixReport`                                     | 4 (write failure)                                            |
| 12 | Evaluate outcome: threshold, error budget, `--exit-zero`                                       | `engine/outcome.py`    | `ExitCode`                                      | —                                                            |
| 13 | Render and write outputs, flush log                                                            | `outputs`, `utils`     | stdout/files                                    | 4                                                            |
| 14 | Exit                                                                                           | `application`          | process exit                                    | —                                                            |

### 7.3 Other subcommands

- `rule`: catalog + config only; never touches the engine. Write actions go through `configs` writers (plan 05).
- `info`: reads constants and, for some flags, the catalog. Must not import the engine.
- `update`: `integrations`/`utils` only; network confined to this command.
- `test`: runs the packaged self-test suite (plan 11).

### 7.4 Error propagation

- `errors/exceptions.py` defines `JccsError` with subclasses `UsageError`, `ConfigError`, `EnvironmentError_` (name to avoid shadowing the builtin), `TimeoutError_`, `InternalError`. Each carries `exit_code`, a user message, an optional hint, and a machine-readable `code`.
- Library code raises; it never prints and never exits. `application` is the single translator (message to stderr, log entry, exit code).
- Per-file failures (unreadable file, encoding problem, rule crash) are *data*, not control flow: they become `jccs/*` diagnostics (plan 06) so a single bad file cannot hide results for the rest of the project.

## 8. Proposed amendments to `tree.md`

| #  | Amendment                                                                                                          | Reason                                                                                                                                       |
|----|--------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------|
| 1  | Add `sources/analysis/` (`reader.py`, `lexer.py`, `tokens.py`, `syntax.py`, `model.py`); remove `engine/parser.py` | Parsing is reused by rules and fixers and must not live in the orchestrator. Also avoids two files named `parser.py` (`cli/` and `engine/`). |
| 2  | Add `engine/plan.py` (select rules and required layers) and `engine/outcome.py` (threshold/budget/exit-zero)       | Exit-code logic becomes unit-testable.                                                                                                       |
| 3  | Add `errors/exit_codes.py`                                                                                         | One source of truth for codes (plan 02).                                                                                                     |
| 4  | Add `rules/catalog.py`                                                                                             | Breaks the `configs` <-> `rules` cycle.                                                                                                      |
| 5  | Add `configs/ini.py` and `configs/presets/*.ini`                                                                   | Strict INI reader/writer and shipped presets (plan 05).                                                                                      |
| 6  | Add `diagnostics/baseline.py`, `diagnostics/fingerprint.py`                                                        | Plan 06.                                                                                                                                     |
| 7  | Add `fixers/verify.py`, `fixers/journal.py`                                                                        | Plan 07.                                                                                                                                     |
| 8  | Expand `outputs/` to `terminal/`, `json/`, `junit/`, `sarif/`, `github/`, `html/`                                  | Plan 08.                                                                                                                                     |
| 9  | Add `sources/services.py`                                                                                          | Dependency-injection seam.                                                                                                                   |
| 10 | Add `sources/selftest/`                                                                                            | `tests/` is not part of the installed wheel, so `jccs test` needs a packaged suite (plan 11).                                                |
| 11 | Mark `resources/flags.md` and `resources/rules.md` as **generated** files                                          | They must not drift from the specs (flag specs, rule `.ini`).                                                                                |
| 12 | Add `benchmarks/`, `.github/workflows/`, `..`                                                  | Plans 09, 10, 12.                                                                                                                            |
| 13 | Add `sources/py.typed`                                                                                             | Typed package.                                                                                                                               |

## 9. Lessons from the legacy code

| Observation in legacy sources                                                                                                                                     | Problem                                                               | New approach                                                             |
|-------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------|--------------------------------------------------------------------------|
| `error()` and `log_exit()` call `exit()` deep inside flag handling                                                                                                | Untestable; skips cleanup; hides control flow                         | Typed exceptions, single exit point (ARCH-05)                            |
| `print = Console.Console.print` rebinding and `Console.init(...)` at import time                                                                                  | Import side effects; slower startup; surprising shadowing of `print`  | Console adapter created explicitly in `application` (ARCH-04, ARCH-10)   |
| Mutable `Context` modified by handlers; `ctx.rules = ctx.rules.select(pairs)`                                                                                     | Result depends on flag order (`-R` before or after `-S`)              | Parse to immutable args, resolve, then build context (ARCH-06)           |
| `handle_json` deletes and recreates the log while *parsing*                                                                                                       | Side effects during parsing; order-dependent                          | Logging configured after parsing                                         |
| `Flag.handler: str \| Callable`, with built-ins special-cased by string compare in the main loop                                                                  | Stringly-typed dispatch                                               | `CommandSpec` plus handlers; informational actions are ordinary commands |
| Help written twice (`print_help`, `print_usage`) and already inconsistent: help says `-R <rule1> [rule2 ...]` while the parser requires `<CATEGORY> <RULE>` pairs | Documentation drift                                                   | Help and usage generated from the spec (ARCH-08)                         |
| `-e` splits quoted values on spaces by hand                                                                                                                       | Re-implements shell behaviour; ambiguous with paths containing spaces | Plain repeatable values (plan 02)                                        |
| Rule arguments stored as `VAR_<name>` entries, sometimes `(value, description)` tuples                                                                            | Untyped, convention-based                                             | Typed `ArgumentSpec` (plan 03)                                           |

## 10. Decisions register

| ID      | Decision                           | Options                                                                 | Recommendation                                                                            | Status   |
|---------|------------------------------------|-------------------------------------------------------------------------|-------------------------------------------------------------------------------------------|----------|
| ARCH-01 | Import name vs directory name      | Keep `sources/` and import as `sources`; or map to `jccs` at build time | Keep the `sources/` directory, import as `jccs` via build config (plan 12)                | Proposed |
| ARCH-02 | Minimum Python                     | 3.10 / 3.11 / 3.12                                                      | 3.10 (legacy code already uses `X \| Y` annotations); revisit after the tree-sitter spike | Proposed |
| ARCH-03 | Python API as a public contract    | CLI-only contract / documented library API                              | Tier model (section 6): CLI + schemas are contract; Python API unstable until 1.0         | Proposed |
| ARCH-04 | In-house libs (`jarbin_toolkit_*`) | Use directly / behind adapters                                          | Behind adapters                                                                           | Proposed |
| ARCH-05 | Exit handling                      | `exit()` anywhere / single exit point                                   | Single exit point in `application`                                                        | Proposed |
| ARCH-06 | State management                   | Mutable context / immutable values + `Services`                         | Immutable values + `Services`                                                             | Proposed |
| ARCH-07 | Parsing location                   | `engine/parser.py` / new `analysis/`                                    | New `analysis/` package                                                                   | Proposed |
| ARCH-08 | Source of truth for flags          | `flags.md` hand-written / spec in code                                  | Spec in code; `flags.md`, help, completion and man page are generated                     | Proposed |
| ARCH-09 | Dependency policy                  | Free / ADR per dependency                                               | ADR per runtime dependency                                                                | Proposed |
| ARCH-10 | Startup budget                     | Eager imports / lazy imports                                            | Lazy imports; `--version`/`info` never load the engine                                    | Proposed |

## 11. Risks

| Risk                              | Impact                    | Mitigation                                                                                                                        |
|-----------------------------------|---------------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| Over-engineering for a small tool | Slow delivery             | Build a **walking skeleton** first: `check` with 3 rules, text + json output, end to end (milestone M0) before widening any layer |
| Registry/spec abstractions leak   | Hard to change later      | Keep protocols small; document only tier-1 contracts                                                                              |
| Dependency cycles reappear        | Painful refactors         | `import-linter` contracts from day one                                                                                            |
| Python startup/import cost        | Poor CLI feel, slow hooks | Lazy imports, import-time budget test (plan 09/11)                                                                                |

## 12. Planning tasks and exit criteria

- [ ] Review and freeze the module map (section 4) and update `tree.md` (section 8).
- [ ] Write ADRs for ARCH-01 to ARCH-10 under `..`.
- [ ] Draft the `import-linter` contract file.
- [ ] Define the `Services` interface and the fakes used in tests.
- [ ] Define milestone M0 (walking skeleton) acceptance test.

**Exit criteria:** ADRs accepted; `tree.md` updated; dependency contracts agreed; plans 02-05 can reference stable module names.

## 13. Open questions

1. Is Windows a supported platform for v1? (Affects process model, path handling, test matrix.)
2. Should rule/engine code be importable as a library by third parties at 1.0, or stay CLI-only?
3. Keep the `jarbin_toolkit_*` libraries as hard dependencies, or make terminal styling optional?
