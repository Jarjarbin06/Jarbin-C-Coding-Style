# Source tree

Code:    sources/, tests/, bin/, scripts/
Plans:   01-core-architecture.md, 11-testing-and-quality-assurance.md, 12-distribution-and-maintenance.md,
         13-insights.md, 14-watch-and-shell.md, 15-explanations.md, 16-project-setup.md, 17-terminal-ui.md, ui/,
         18-addon-system.md, 19-public-api.md, 20-language-frontends.md, 21-extension-registries.md
Checked: 2026-12-09
Status:  partial
Version: 2.2.0 (addon system: 2.3.0)
Prefix:  -

The target tree of the repository: what exists in 2.1.0 and the packages, modules and test areas that 2.2.0 and
2.3.0 add.

## 1. Purpose and scope

This page lists the folders and modules of the repository, so that a plan can name where its code goes. Entries
marked `(2.2.0)` or `(2.3.0)` are planned; every other entry exists. The responsibility of each existing package is
described in `devs/docs/sources/<package>.md`; this page does not repeat it.

Out of scope: files of `docs/` and `devs/docs/` (their own `STYLE.md` pages hold their trees), except the new
`docs/addons/` folder of 2.3.0 (section 6), `__pycache__/`, `__init__.py` files of packages, and local files that
git ignores (`.venv/`, `.JCCS/`, `dist/`).

## 2. Repository root

```text
Jarbin-C-Coding-Style/
  sources/                    the jccs package (section 3)
  jccs_api/                   public API for addons, second package of the wheel (2.3.0, section 5)
  tests/                      JarTest suite (section 4)
  bin/
    jccs                      checkout launcher (python -I, .venv)
    install-launcher.sh       install or remove the launcher in PREFIX
  scripts/
    generate_docs.py          make docs: docs/reference/
    write_build_info.py       sources/build_info.json for release builds
  docs/                       user documentation (docs/STYLE.md)
  devs/
    docs/                     developer documentation (devs/docs/STYLE.md)
    plans/                    plans, flags.md, flags-status.xit, this page
  resources/                  Epitech coding style PDF, logo
  .github/workflows/          codeql.yml
  action.yml                  composite GitHub Action
  .pre-commit-hooks.yaml      pre-commit hooks for other repositories
  pyproject.toml              metadata, pins, hatchling build; [ui] extra (2.2.0); packages sources and jccs_api,
                              [addon-dev] extra, tool.uv.package = true (2.3.0)
  Makefile                    install, update, uninstall, tests, docs, clean
  CHANGELOG.md
  VERSION
  README.md
  LICENSE
```

## 3. sources

```text
sources/
  __main__.py                 python -m sources
  application.py              main, run
  services.py                 Services: streams, environment, working directory
  constants.py                every constant shared by several files, CLI tree, config schema
  enums.py                    exit codes and enums
  build_info.json             written by scripts/write_build_info.py (release builds only)
  analysis/                   internals of the C frontend from 2.3.0 (plan 20 §9.1)
    source.py  lexer.py  tokens.py  directives.py  parser.py  syntax.py
    unit.py  facts.py  project.py
  addons/                     addon discovery and loading (2.3.0, plan 18)
    discovery.py              find_candidates: entry points of group jccs.addons, JCCS_ADDON_PATH
    loader.py                 load_addons, AddonSet, LoadedAddon
    manifest.py               validate_manifest
    testing.py                fixture_addons: AddonSet of the test fixtures
  languages/                  language frontends (2.3.0, plan 20)
    kinds.py                  FileKindRegistry, aliases c, h, make, other
    assign.py                 assign_language: [files], claims, conflicts
    model.py                  generic SourceFile, Line, Token, Node, Unit and Facts protocols (leaf module)
    c/
      frontend.py             CFrontend over sources/analysis/
    make/
      frontend.py             MakeFrontend, TEXT layer only
  registries/                 qualified registries (2.3.0, plan 21)
    registry.py               Registry: primitives, fixers, rules, presets, error codes
  cache/
    store.py  codec.py  fingerprint.py
  cli/
    parser.py  arguments.py  context.py  converters.py  help.py  completion.py
  configs/
    ini.py  project.py  editor.py  cleanup.py   project.py also reads ~/.JCCS-global/config.ini;
                                                cleanup.py: --clean, --clean-all backups, --restore
    preset.py                 preset format of jccs init: parse, validate, extends, lookup, listing
    presets/                  built-in presets, <name>.ini each: epitech.ini (default of init), strict.ini,
                              relaxed.ini
  diagnostics/
    model.py  fingerprint.py
  engine/
    api.py  scanner.py  plan.py  runner.py  outcome.py  incremental.py  examples.py
  errors/
    base.py  internal.py  usage.py  config.py  environment.py  control.py
    addons.py                 AddonError, AddonLoadError, AddonMissingError, AddonConflictError, AddonApiError
                              (2.3.0)
  fixers/
    base.py  registry.py  engine.py  conflicts.py  text.py  layout.py  model.py
    diff.py  verify.py  writer.py  journal.py
    interactive.py            check --fix --interactive session (2.2.0, plan 07 §12)
  integrations/
    ci/
      github.py
    editors/                  empty package
    git/
      repository.py
    update/
      releases.py  installers.py  state.py
    notify/                   notify-send and gdbus backends (2.2.0)
      notifier.py             select_backend, notification_command, should_notify, Notifier
    shell/
      snippets.py  status.py  symbols.py
  outputs/
    registry.py  report.py
    terminal/
      renderer.py  style.py  layout.py
    json/
      renderer.py  report.schema.json   explain.schema.json (2.2.0, plan 15)
    junit/  sarif/  github/  html/
      renderer.py
  rules/
    catalog.py  definition.py  loader.py  arguments.py  template.py
    categories/               built-in rule .ini files, one folder per Epitech category
      advanced/  control_structures/  extensions/  files_organization/  functions/  global_scope/
      header_files/  layout_inside_a_function_scope/  variables_and_types/
    data/
      verbs.txt
    primitives/
      base.py  registry.py  text.py  tokens.py  layout.py  spacing.py  indentation.py  braces.py
      directives.py  naming.py  structure.py  syntax.py  semantic.py  project.py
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
    history/
      command.py  handler.py
    prompt/
      command.py  handler.py
    explain/
      command.py  handler.py
    stats/
      command.py  handler.py  render.py
    score/
      command.py  handler.py
    doctor/
      command.py  handler.py
    init/
      command.py  handler.py
    watch/                    jccs watch (2.2.0, plan 14)
      command.py  handler.py
    ui/
                              command.py, handler.py (2.2.0)
    addons/                   jccs addons (2.3.0, plan 18 §6.2)
      command.py  handler.py  render.py
  utils/
    build_info.py  git.py  globs.py  logging.py  schema.py  versions.py
  insights/                   global store and derived views (plan 13)
    store.py                  ~/.JCCS-global location, history.sqlite schema, migrations
    recorder.py               history row of a check run, .JCCS/status
    snapshot.py               projects/<id>.json: last full run of a project, read by stats, score, --since-last
    since_last.py             check --since-last: new and fixed against the snapshot
    score.py                  score formula and grades
    stats.py                  jccs stats measures and sections, from the snapshot
    badge.py                  SVG badge and shields endpoint JSON of a score
  watch/                      jccs watch session (2.2.0, plan 14)
    poller.py                 Poller, changed_paths: what is polled and what changed
    loop.py                   Keyboard, watch_loop: idle, debounce, run
    session.py                WatchSession, RunOutcome: one run, frames, JSON lines, reports, notification, hook
    screen.py                 Screen: alternate screen through jarbin-toolkit-console
  explain/                    rule explanations (plan 15)
    model.py                  Explanation and its parts, ShortExplanation, InternalCode
    resolve.py                identifier resolution, suggestions
    build.py                  explanations from rules and the project plan; short explanations
    internal.py               INTERNAL_CODES
    links.py                  reference page links, shared with scripts/generate_docs.py
    render.py                 text, JSON and list outputs
  setup/                      doctor checks and repairs, init file operations (plan 16)
    doctor.py                 CheckResult, Repair, DoctorContext, checks by group, run_checks
    environment.py            Python, dependency and built-in rule status (doctor and info --check-env)
    repairs.py                move aside, regenerate completion, chmod 700
    shells.py                 login shell, completion candidate paths, rc files (read-only)
    actions.py  wizard.py  hooks.py  precommit.py  gitignore.py
                              init steps and atomic writes, wizard, git hook, pre-commit merge, root .gitignore
  ui/                         Textual app (2.2.0, plan 17 and folder ui/)
    app.py                    App, tab bar, header, overlays (ui/01)
    keymap.py  palette.py     key bindings and [ui] keys; command palette (ui/01)
    jobs.py  backend.py       job model, lock groups, in-process services (ui/02)
    childjob.py               child interpreter for test and update (ui/02 UIJ-02)
    console/runner.py         command console: any jccs line in process (ui/01, ui/02)
    run_settings.py           Run panel state and its argv (ui/04)
    config_draft.py           configuration editor drafts and diff (ui/08)
    live.py                   live mode on sources/watch (ui/05)
    themes.py  symbols.py  text.py  texts.py  controls.py
                              design tokens, symbol sets, text helpers, labels, form controls (ui/03)
    screens/                  projects, overview, findings, rules, insights, fixes, live, project, system,
                              run_panel (one module per tab or overlay, ui/04 to ui/09)
    widgets/                  log_view and the shared widgets (ui/03)
    styles/                   .tcss files
```

## 4. tests

```text
tests/
  __main__.py                 main suite JTT_JCCS
  JT/
    helpers.py                suite_exit_code, expect_error; global_dir (2.2.0)
    JT_JCCS_Constants.py  JT_JCCS_Enums.py  JT_JCCS_Errors.py
    JT_CLI.py           CLI/           Arguments, Context, Converters, Parser
    JT_ANALYSIS.py      ANALYSIS/      Source, Lexer, Parser, Project, Facts
    JT_RULES.py         RULES/         Ini, Arguments, Loader, Catalog, Primitives,
                                       Primitives_Extended, Rationales
    JT_ENGINE.py        ENGINE/        Plan, Runner, Examples, Project, Cache, Incremental,
                                       Insights (score, status, store, recorder);
                                       GlobalConfig (2.2.0)
    JT_FIXERS.py        FIXERS/        Fixers
    JT_APPLICATION.py   APPLICATION/   Entry, Check, Rule, Completion, Formats, Fix, Info, Test,
                                       Integrations, Update, Prompt, History, Explain, Stats, Score, Doctor,
                                       Init, Clean, Docs, Watch; Ui, Display, Interactive (2.2.0)
    JT_INSIGHTS.py      INSIGHTS/      Stats, Badge (2.2.0)
    JT_WATCH.py         WATCH/         Poller, Loop (2.2.0; today in APPLICATION/Watch)
    JT_INTEGRATIONS.py  INTEGRATIONS/  Notify, Shell (2.2.0; Notify today in APPLICATION/Watch)
    JT_SETUP.py         SETUP/         Presets, Hooks, PreCommit (the doctor tests are in APPLICATION)
    JT_UI.py            UI/            Screens (2.2.0)
    JT_API.py           API/           Surface, Isolation, Errors, Testing, Docs; surface.json (2.3.0)
    JT_ADDONS.py        ADDONS/        Discovery, Manifest, Activation (2.3.0)
    JT_LANG.py          LANG/          Kinds, Assign, Frontend, Mixed, Verifier (2.3.0)
  fixtures/
    addons/                   addons found through JCCS_ADDON_PATH by the tests (2.3.0)
      jccs-sample/            complete sample addon, template of real addons (ADD-12)
        pyproject.toml        distribution jccs-sample, entry point sample = jccs_sample.addon:ADDON
        jccs_sample/
          addon.py            ADDON manifest
          frontend.py         SampleFrontend for *.smp files
          primitives.py       two primitives
          fixers.py           one fixer
          errors.py           one addon error
          selftest.py         two self-test cases
          rules/              three rule files <category>/<name>.ini with examples
          presets/            only.ini, with-epitech.ini (presets sample:only, sample:with-epitech)
        tests/                JarTest suite of the addon (addon_contract_suite)
```

Group files follow `tests/JT/<AREA>/JT_<AREA>_JCCS_<Name>.py` (devs/docs/tests.md §9). The 2.2.0 groups are listed
with their content in plan 11 §10.1, the 2.3.0 groups in plan 11 §10.11.

## 5. jccs_api (2.3.0)

Plan 19 §2.1:

```text
jccs_api/
  __init__.py                 API_VERSION, API_REVISION, require, the common names
  addon.py                    Addon, Language, ConfigKey, ref, LazyRef
  analysis.py                 SourceFile, Line, Token, Node, Unit, Facts, Position, CommonNodeKind, CommonTokenKind
  frontend.py                 LanguageFrontend, FileKindSpec, ProjectHints, LanguageIndex, Vocabulary, Verifier, Health
  primitives.py               Primitive, CheckRun, ProjectView, Finding, node_finding, token_finding, Layer,
                              ArgumentSpec, ArgumentType
  fixers.py                   Fixer, FixContext, Edit, FixApplicability
  errors.py                   JccsError, ConfigError, UsageError, ProjectEnvironmentError, AddonError, ExitCode
  testing.py                  test kit: check_* helpers, run_check, run_fix, SelfTestCase, addon_contract_suite
  docs.py                     generate_rule_pages
  py.typed
```

## 6. docs/addons (2.3.0)

Plan 18 §13; the user pages follow `docs/STYLE.md`:

```text
docs/
  addons/                     pages for addon authors (2.3.0)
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
INVARIANT: `sources/` imports `jccs_api` only from `sources/addons/` (API-03).
LIMIT:     `sources/integrations/editors/` is an empty package; editor support lives in `docs/integrations/editors/`.
LIMIT:     the import package is `sources`, not `jccs` (plan 12 §3.1).
TODO:      the `(2.2.0)` entries, with their `devs/docs/sources/` pages (ui; `setup.md` and `watch.md` exist).
TODO:      the `(2.3.0)` entries, with `devs/docs/sources/addons.md`, `languages.md`, `registries.md` and
           `devs/docs/jccs_api.md`.

## 8. Open questions

1. Resolved: `setup/` holds the doctor checks and repairs; `subcommands/doctor/` holds the handler and rendering.
