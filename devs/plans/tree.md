# Source tree

Code:    sources/, jccs_api/, addons/, tests/, bin/, scripts/, .github/workflows/
Plans:   01-core-architecture.md, 11-testing-and-quality-assurance.md, 12-distribution-and-maintenance.md,
         13-insights.md, 14-watch-and-shell.md, 15-explanations.md, 16-project-setup.md, 17-terminal-ui.md, ui/,
         18-addon-system.md, 19-public-api.md, 20-language-frontends.md, 21-extension-registries.md
Checked: 2026-12-17
Status:  implemented
Version: 2.2.0 (addon system: 3.0.0)
Prefix:  -

The tree of the repository: the packages, modules and test areas that exist in 3.6.0.

## 1. Purpose and scope

This page lists the folders and modules of the repository, so that a plan can name where its code goes. Every entry
exists. The responsibility of each package is described in `devs/docs/sources/<package>.md` (and
`devs/docs/jccs_api.md`); this page does not repeat it.

Out of scope: files of `docs/` and `devs/docs/` (their own `STYLE.md` pages hold their trees), except the
`docs/addons/` folder of 3.0.0 (section 6), `__pycache__/`, `__init__.py` files of packages, the files of each addon
beyond its package layout, and local files that git ignores (`.venv/`, `.JCCS/`, `dist/`, `uv.lock`).

## 2. Repository root

```text
Jarbin-C-Coding-Style/
  sources/                    the jccs package (section 3)
  jccs_api/                   public API for addons, second package of the wheel (section 5)
  addons/                     official addons, each its own distribution (plan 18 section 3.4)
    jccs-sample/              sample addon: fixture of the tests and template (ADD-12), never published
    jccs-cpp/                 C++ addon (plan 24)
    jccs-python/              Python addon (plan 23)
    jccs-typescript/          TypeScript addon (plan 27)
                              each: pyproject.toml, README.md, CHANGELOG.md, jccs_<name>/ (addon.py, frontend.py,
                              primitives, fixers, rulesets/, presets/, selftest.py, settings.py), tests/; the
                              published ones also docs/rules/, scripts/generate_docs.py
  tests/                      JarTest suite (section 4)
  bin/
    jccs                      checkout launcher (python -I, .venv)
    install-launcher.sh       install or remove the launcher in PREFIX
  scripts/
    generate_docs.py          make docs: docs/reference/
    write_build_info.py       sources/build_info.json for release builds
    bench_check.py            timing and report digest of a check_project run (plan 26)
  docs/                       user documentation (docs/STYLE.md)
  devs/
    docs/                     developer documentation (devs/docs/STYLE.md)
    plans/                    plans, ui/ (plans of jccs ui), flags.md, flags-status.xit, this page
  resources/                  Epitech coding style PDF, logo
  .github/workflows/          codeql.yml, tests.yml, tests-addons.yml, tests-doctor-install.yml, quality.yml, notify-profile.yml
  action.yml                  composite GitHub Action
  .pre-commit-hooks.yaml      pre-commit hooks for other repositories
  pyproject.toml              metadata, pins, hatchling build of the packages sources and jccs_api; [ui] extra;
                              dev dependency group; tool.uv.package = true
  Makefile                    install, update, uninstall, reinstall, install-addons, install-bin, uninstall-bin,
                              tests, tests-addons, tests-doctor-install, docs, clean
  CHANGELOG.md
  VERSION
  README.md
  LICENSE
  BADGES  DEPENDS  STATUS     profile metadata: badges, dependencies, status badge
  .python-version             3.12
```

## 3. sources

```text
sources/
  __main__.py                 python -m sources
  application.py              main, run, report_error
  services.py                 Services: streams, environment, working directory, addon candidates
  constants.py                every constant shared by several files, CLI tree, config schema
  enums.py                    exit codes and enums
  build_info.json             written by scripts/write_build_info.py (release builds only)
  addons/                     addon discovery, loading and inspection (plan 18)
    discovery.py              AddonCandidate, find_candidates: entry points of group jccs.addons, JCCS_ADDON_PATH
    loader.py                 load_addons, addon_statuses, parse_requirements
    addon_set.py              AddonSet, LoadedAddon
    manifest.py               validate_manifest, check_api
    project.py                load_project, checked_languages, machine_disabled: the addons of a project
    inspection.py             peek_manifest, check_candidate: jccs addons --show and --check
    selftest.py               addon_test_cases: jccs addons --test
    examples.py               rule examples of an addon
    install.py                install_command
    versions.py               Version, Requirement, parse_requirement
    testing.py                fixture_addons, fixture_addon_set: AddonSet of the test fixtures
  analysis/                   internals of the C frontend (plan 20 §9.1)
    source.py  lexer.py  tokens.py  directives.py  parser.py  syntax.py
    unit.py  facts.py  project.py
  languages/                  language frontends (plan 20)
    kinds.py                  KindRegistry, KindSpec, assign_kind: file kinds, [files], claims, conflicts
    registry.py               LanguageRegistry, vanilla_languages
    frontend.py               LanguageFrontend, Unit, Verifier, LanguageIndex, Vocabulary, Health
    model.py                  generic Position, Token, Node and Facts protocols (leaf module)
    view.py                   ProjectView, ContextView
    c/
      frontend.py             CFrontend, CVerifier over sources/analysis/
    make/
      frontend.py             MakeFrontend, MakeVerifier, TEXT layer only
  registries/                 qualified registries (plan 21)
    registry.py               Registry: primitives, fixers, rules, presets, error codes
  cache/
    store.py  codec.py  fingerprint.py
  cli/
    parser.py  arguments.py  context.py  converters.py  help.py  completion.py
  configs/
    ini.py  project.py  editor.py  cleanup.py   project.py also reads ~/.JCCS-global/config.ini;
                                                cleanup.py: --clean, --clean-all backups, --restore
    legacy.py                 .JCCS/.jccs.ini renamed to .JCCS/jccs.ini before any load (3.2.0)
    rule_settings.py          rule settings of the project config: set, toggle, reset, overrides (rule, ui)
    custom_rules.py           custom rule files: create, duplicate, delete, reset, export, import
    preset.py                 preset format of jccs init: parse, validate, extends, lookup, listing
    presets/                  built-in presets, <name>.ini each: epitech.ini (default of init), gnu.ini, linux.ini
  diagnostics/
    model.py  fingerprint.py
    directives.py             inline jccs: directives and native comments of a file (plan 25)
    suppression.py            apply_suppressions (plan 25)
  docs/                       Markdown helpers and rule reference pages (make docs, jccs_api.docs)
    markdown.py  rules.py
  engine/
    api.py  scanner.py  plan.py  runner.py  outcome.py  incremental.py  examples.py
    pool.py                   worker processes of check -p (plan 26)
    budget.py                 RunBudget: check --timeout
    forecast.py               run estimate and long-run warning
    progress.py               CheckProgress
  errors/
    base.py  internal.py  usage.py  config.py  environment.py  control.py
    addons.py                 AddonError, AddonLoadError, AddonApiError, AddonConflictError, AddonMissingError
    ui.py                     JobRefused, ConsoleRefused
  fixers/
    base.py  registry.py  names.py  engine.py  conflicts.py  model.py  session.py  diff.py  verify.py
    writer.py  journal.py  project.py  scope.py
    text.py  layout.py  tokens.py  statements.py  comments.py  case.py  rename.py  suppression.py
    interactive.py            check --fix --interactive session (plan 07 §12)
  integrations/
    ci/
      github.py
    editors/                  empty package
    git/
      repository.py
    update/
      releases.py  installers.py  state.py
      addons.py               installed addon distributions and their API range for jccs update
    notify/                   notify-send and gdbus backends
      notifier.py             select_backend, notification_command, should_notify, Notifier
    shell/
      snippets.py  status.py  symbols.py
  outputs/
    registry.py  report.py
    terminal/
      renderer.py  style.py  layout.py  progress.py
    json/
      renderer.py  report.schema.json
    junit/  sarif/  github/  html/
      renderer.py
  rules/
    catalog.py  definition.py  loader.py  arguments.py  template.py
    rulesets.py               RulesetRegistry, RulesetSelection, parse_ruleset_values (plan 22)
    payload.py                RuleState and the JSON of rule --list and --show
    suppressible.py           which rules an inline directive may suppress (plan 25)
    validation.py             validate_rule_file: rule --validate
    sets/                     built-in rulesets (plan 22)
      epitech/                ruleset.ini, then one folder per Epitech category (advanced/ ... variables_and_types/)
      linux/  gnu/            ruleset.ini and their categories
      make/                   implicit ruleset of Make (G1, F3)
    data/
      verbs.txt
    primitives/
      base.py  registry.py  results.py  generic.py  text.py  tokens.py  layout.py  spacing.py  tabs.py
      columns.py  indentation.py  braces.py  directives.py  preprocessor.py  comments.py  naming.py
      casts.py  constructs.py  node_fields.py  scopes.py  structure.py  syntax.py  semantic.py  project.py
      repository.py  review.py
  selftest/
    cases.py
  subcommands/
    base.py  registry.py  runner.py  clean.py
    check/
      command.py  handler.py  fixing.py  interactive.py
    rule/
      command.py  handler.py  render.py
    info/
      command.py  handler.py
    update/
      command.py  handler.py
    test/
      command.py  handler.py  render.py  runner.py
    watch/
      command.py  handler.py
    explain/
      command.py  handler.py
    stats/
      command.py  handler.py  render.py
    score/
      command.py  handler.py
    history/
      command.py  handler.py
    doctor/
      command.py  handler.py
    init/
      command.py  handler.py
    prompt/
      command.py  handler.py
    ui/
      command.py  handler.py
    addons/
      command.py  handler.py  render.py
  utils/
    build_info.py  git.py  globs.py  logging.py  schema.py  versions.py
  insights/                   global store and derived views (plan 13)
    store.py                  ~/.JCCS-global location, history-3.sqlite schema, migrations
    recorder.py               history row of a check run, .JCCS/status
    snapshot.py               projects-3/<id>.json: last full run of a project, read by stats, score, --since-last
    since_last.py             check --since-last: new and fixed against the snapshot
    score.py                  score formula and grades
    stats.py                  jccs stats measures and sections, from the snapshot
    history_view.py           jccs history: runs, --since, deltas, forget
    badge.py                  SVG badge and shields endpoint JSON of a score
  watch/                      jccs watch session (plan 14)
    poller.py                 Poller, changed_paths: what is polled and what changed
    loop.py                   Keyboard, watch_loop: idle, debounce, run
    session.py                WatchSession, RunOutcome: one run, frames, JSON lines, reports, notification, hook
    screen.py                 Screen: alternate screen through jarbin-toolkit-console
  explain/                    rule explanations (plan 15)
    model.py                  Explanation and its parts, ShortExplanation, InternalCode
    resolve.py                identifier resolution, suggestions
    build.py                  explanations from rules and the project plan; short explanations
    internal.py               INTERNAL_CODES
    addon_errors.py           explain_addon_error: error codes of the addons
    links.py                  reference page links, shared with scripts/generate_docs.py
    render.py                 text, JSON and list outputs
  setup/                      doctor checks and repairs, init file operations (plan 16)
    doctor.py                 CheckResult, Repair, DoctorContext, checks by group, run_checks
    environment.py            Python, dependency and built-in rule status (doctor and info --check-env)
    info.py                   jccs info values and environment checks
    addons.py                 addon statuses, presets, completion data and ruleset folders for doctor, init, completion
    repairs.py                move aside, regenerate completion, chmod 700, backups before a repair
    shells.py                 login shell, completion candidate paths, rc files (read-only)
    project_init.py           InitContext, InitChoices: what jccs init writes
    actions.py  wizard.py  hooks.py  precommit.py  gitignore.py
                              init steps and atomic writes, wizard, git hook, pre-commit merge, root .gitignore
  ui/                         Textual app (plan 17 and folder ui/)
    app.py                    JccsApp, command palette provider, tab bar, overlays (ui/01)
    options.py  state.py  session.py
                              UiOptions, UiState (ui/state.json), ProjectSession
    keymap.py                 key bindings and [ui] keys (ui/01)
    jobs.py                   job model, lock groups, JobManager (ui/02)
    children.py               child processes for test and update (ui/02)
    backend/                  in-process services per tab: check, fixes, rules, insights, live, project, system,
                              addons, core (ui/02)
    console/runner.py         command console: any jccs line in process (ui/01, ui/02)
    run_settings.py           Run panel state and its argv (ui/04)
    themes.py  symbols.py  text.py  controls.py  notices.py  clipboard.py
                              design tokens, symbol sets, text helpers, form controls, toasts, clipboard (ui/03)
    shell/                    tab shell: bars, tab base, shared controls
    tabs/                     projects, overview, findings, rules, insights, fixes, live, project, system
                              (one package per tab, ui/04 to ui/09)
    overlays/                 console, explain, jobs panel, Run panel
    modals/                   dialogs (ConfirmModal, ErrorModal, ProgressModal) and tools
    widgets/                  check tile, file source, ini editor, output view, rule tree, run chart, score gauge
    styles/                   .tcss files, one per tab or overlay
```

## 4. tests

```text
tests/
  __main__.py                 main suite JTT_JCCS
  JT/
    helpers.py                suite_exit_code, expect_error, require, program_command, module_command
    JT_JCCS_Constants.py  JT_JCCS_Enums.py  JT_JCCS_Errors.py
    JT_CLI.py           CLI/           Arguments, Context, Converters, Parser
    JT_ANALYSIS.py      ANALYSIS/      Directives, Facts, Lexer, Parser, Project, Source
    JT_RULES.py         RULES/         Arguments, Catalog, Gnu, Ini, Linux, Loader, PrimitiveLanguages, Primitives,
                                       Primitives_Extended, Primitives_Kernel, Rationales, Registry, Rulesets,
                                       Schema4, Selection, Selectors
    JT_ENGINE.py        ENGINE/        AddonPlan, Budget, Cache, Examples, Forecast, Incremental, Insights, Plan,
                                       Pool, Progress, Project, Runner, SuppressionInsights, Suppressions
    JT_FIXERS.py        FIXERS/        Case, Comments, Coverage, Fixers, Movers, MultiFile, Project, Registry,
                                       Rename, Rewrites, Scope, Statements, Suppressions, Tokens
    JT_LANG.py          LANG/          Assign, Frontend, Kinds, Make, Mixed, Verifier; demo_addon/
    JT_API.py           API/           Addon, Surface, Testing; fake_addon.py, surface.json
    JT_ADDONS.py        ADDONS/        AddonSet, Config, Discovery, Fixtures, Install, Loader, NativeSuppressions,
                                       Versions; sandbox.py
    JT_SETUP.py         SETUP/         Hooks, PreCommit, Presets
    JT_DOCTOR.py        DOCTOR/        Contract, Coverage, Faults; Install (make tests-doctor-install only);
                                       faults.py, sandbox.py
    JT_APPLICATION.py   APPLICATION/   AddonReports, AddonRuns, Addons, AddonTests, Check, Clean, Completion,
                                       Display, Docs, Doctor, Entry, Explain, Fix, Formats, History, Info, Init,
                                       Integrations, Migration, Prompt, Rule, Score, Stats, SuppressionInsights,
                                       Suppressions, Test, Ui, Update, Watch; addon_fixtures.py
    JT_UI.py            UI/            Accessibility, Addons, Cases, Check, Clipboard, ConsoleRunner, Coverage,
                                       EndToEnd, Explain, Findings, Fixes, Insights, JobsModel, Keymap, Live,
                                       Parity, Project, Rules, Shell, Suppressed, System, Visual, Writes;
                                       fakes_*.py, helpers.py, snapshots/
  (the sample addon used by the tests is `addons/jccs-sample/` at the repository root, plan 18 ADD-12; each official
  addon has its own suite in addons/<name>/tests/, run by make tests-addons)
```

Group files follow `tests/JT/<AREA>/JT_<AREA>_JCCS_<Name>.py` (devs/docs/tests.md §9). The 2.2.0 groups are listed
with their content in plan 11 §10.1, the 3.0.0 groups in plan 11 §10.11.

## 5. jccs_api

Plan 19 §2.1:

```text
jccs_api/
  __init__.py                 API_VERSION, API_REVISION, require, the common names
  addon.py                    Addon, Language, ConfigKey, ref, LazyRef, NativeSuppression and its parts
  analysis.py                 SourceFile, Line, Token, Node, Unit, Facts, Position, CommonNodeKind, CommonTokenKind
  frontend.py                 LanguageFrontend, FileKindSpec, ProjectHints, LanguageIndex, Vocabulary, Verifier, Health
  primitives.py               Primitive, CheckRun, ProjectView, Finding, node_finding, token_finding, Layer,
                              ArgumentSpec, ArgumentType
  fixers.py                   Fixer, FixContext, Edit, FixApplicability
  naming.py                   split_name, convert_case, CASE_STYLES: name-case conversion (plan 28)
  errors.py                   JccsError, ConfigError, UsageError, ProjectEnvironmentError, AddonError, ExitCode
  testing.py                  test kit: check_* helpers, run_check, run_fix, SelfTestCase, addon_contract_suite
  docs.py                     generate_rule_pages
  _rulesets.py                private helpers of testing.py and docs.py (not public)
  py.typed
```

## 6. docs/addons

Plan 18 §13; the user pages follow `docs/STYLE.md`:

```text
docs/
  addons/                     pages for addon authors (3.0.0)
    README.md                 index
    writing-an-addon.md       step by step from the sample addon
    manifest.md
    frontend.md
    primitives-and-fixers.md
    testing.md
  guides/addons.md            install, enable, list, presets, troubleshooting (users)
  reference/api/              generated from the jccs_api docstrings
  reference/cli/addons.md     generated
```

## 7. Invariants and limits

INVARIANT: each package of `sources/` has one page `devs/docs/sources/<package>.md` (devs/docs/STYLE.md §2).
INVARIANT: `tests/` is never imported by `sources/`; `jccs test` loads it dynamically when present.
INVARIANT: `sources/` imports `jccs_api` only from `sources/addons/` (API-03, `JT_sources_never_imports_jccs_api`).
LIMIT:     `sources/integrations/editors/` is an empty package; editor support lives in `docs/integrations/editors/`.
LIMIT:     the import package is `sources`, not `jccs` (plan 12 §3.1).
LIMIT:     there is no `benchmarks/` folder (plan 01 amendment 12); `scripts/bench_check.py` times `check`.

## 8. Open questions

1. Resolved: `setup/` holds the doctor checks and repairs; `subcommands/doctor/` holds the handler and rendering.
