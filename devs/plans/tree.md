# Source tree

Code:    sources/, tests/, bin/, scripts/
Plans:   01-core-architecture.md, 11-testing-and-quality-assurance.md, 12-distribution-and-maintenance.md,
         13-insights.md, 14-watch-and-shell.md, 15-explanations.md, 16-project-setup.md, 17-terminal-ui.md
Checked: 2026-12-08
Status:  partial
Version: 2.2.0
Prefix:  -

The target tree of the repository: what exists in 2.1.0 and the packages, modules and test areas that 2.2.0 adds.

## 1. Purpose and scope

This page lists the folders and modules of the repository, so that a plan can name where its code goes. Entries
marked `(2.2.0)` are planned; every other entry exists. The responsibility of each existing package is described in
`devs/docs/sources/<package>.md`; this page does not repeat it.

Out of scope: files of `docs/` and `devs/docs/` (their own `STYLE.md` pages hold their trees), `__pycache__/`,
`__init__.py` files of packages, and local files that git ignores (`.venv/`, `.JCCS/`, `dist/`).

## 2. Repository root

```text
Jarbin-C-Coding-Style/
  sources/                    the jccs package (section 3)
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
  pyproject.toml              metadata, pins, hatchling build; [ui] extra (2.2.0)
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
  analysis/
    source.py  lexer.py  tokens.py  directives.py  parser.py  syntax.py
    unit.py  facts.py  project.py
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
  fixers/
    base.py  registry.py  engine.py  conflicts.py  text.py  layout.py  model.py
    diff.py  verify.py  writer.py  journal.py
  integrations/
    ci/
      github.py
    editors/                  empty package
    git/
      repository.py
    update/
      releases.py  installers.py  state.py
    notify/                   notify-send and gdbus backends (2.2.0)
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
      command.py  handler.py  fixing.py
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
    watch/  ui/
                              command.py, handler.py each (2.2.0)
  utils/
    build_info.py  git.py  globs.py  logging.py  schema.py  versions.py
  insights/                   global store and derived views (plan 13)
    store.py                  ~/.JCCS-global location, history.sqlite schema, migrations
    recorder.py               history row of a check run, .JCCS/status
    snapshot.py               projects/<id>.json: last full run of a project, read by stats and score
    score.py                  score formula and grades
    stats.py                  jccs stats measures and sections, from the snapshot
    badge.py                  SVG badge and shields endpoint JSON of a score
  watch/                      change detection and the watch loop (2.2.0, plan 14)
    poller.py
    loop.py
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
  ui/                         Textual app, screens, widgets, .tcss styles (2.2.0, plan 17)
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
                                       Init, Clean, Docs; Watch, Ui, Display, Interactive (2.2.0)
    JT_INSIGHTS.py      INSIGHTS/      Stats, Badge (2.2.0)
    JT_WATCH.py         WATCH/         Poller, Loop (2.2.0)
    JT_INTEGRATIONS.py  INTEGRATIONS/  Notify, Shell (2.2.0)
    JT_SETUP.py         SETUP/         Presets, Hooks, PreCommit (the doctor tests are in APPLICATION)
    JT_UI.py            UI/            Screens (2.2.0)
```

Group files follow `tests/JT/<AREA>/JT_<AREA>_JCCS_<Name>.py` (devs/docs/tests.md §9). The 2.2.0 groups are listed
with their content in plan 11 §10.1.

## 5. Invariants and limits

INVARIANT: each package of `sources/` has one page `devs/docs/sources/<package>.md` (devs/docs/STYLE.md §2).
INVARIANT: `tests/` is never imported by `sources/`; `jccs test` loads it dynamically when present.
LIMIT:     `sources/integrations/editors/` is an empty package; editor support lives in `docs/integrations/editors/`.
LIMIT:     the import package is `sources`, not `jccs` (plan 12 §3.1).
TODO:      the `(2.2.0)` entries, with their `devs/docs/sources/` pages (watch, ui; `setup.md` exists for doctor).

## 6. Open questions

1. Resolved: `setup/` holds the doctor checks and repairs; `subcommands/doctor/` holds the handler and rendering.
