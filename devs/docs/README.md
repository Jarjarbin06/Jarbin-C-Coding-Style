# Developer documentation

Code:    -
Plans:   -
Checked: 2026-12-21

Index of `devs/docs/`. Pages follow `STYLE.md`. Plans (intent and decisions) are in `devs/plans/`.

A schema whose format changes is bumped once per release, compared with the last published release; record it in
`schemas.md` in the same change.

## 1. General

| Page              | Covers                                                                           |
|-------------------|----------------------------------------------------------------------------------|
| `STYLE.md`        | How developer documentation is written                                           |
| `architecture.md` | Layers, dependency rules and deviations, data flow of `jccs check`, side effects |
| `conventions.md`  | Code conventions: types, docstrings, constants, enums, errors, dataclasses       |
| `glossary.md`     | One line per internal term                                                       |
| `schemas.md`      | Schema registry: every versioned format, its constant, its version per release   |

## 2. Repository folders

| Page            | Covers                                                                                                                                              |
|-----------------|-----------------------------------------------------------------------------------------------------------------------------------------------------|
| `bin.md`        | `bin/jccs` launcher, `bin/install-launcher.sh`, Makefile install targets                                                                            |
| `scripts.md`    | Maintenance scripts: `write_build_info.py`, `generate_docs.py`, `bench_check.py`, `bench_fix.py`, `bench.py`, `fuzz_fixers.py`                      |
| `tests.md`      | JarTest suite: layout, groups, collection, `jccs test` bridge, adding tests                                                                         |
| `repository.md` | Root files: pyproject, Makefile, VERSION, CHANGELOG, .gitignore, pre-commit hooks, action                                                           |
| `jccs_api.md`   | Public API for addons: modules, manifest, test kit, rule pages, stability rule, surface snapshot                                                    |

## 3. sources

| Page                      | Covers                                                                                                                                        |
|---------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------|
| `sources/README.md`       | Top-level modules (`__main__`, `application`, `services`, `constants`, `enums`), map                                                          |
| `sources/addons.md`       | Addon discovery, versions, manifests, loader, `AddonSet` registries, project loading, `jccs addons`                                           |
| `sources/analysis.md`     | Source files, lossless lexer, directives, parser, units, facts, project context, dependency digest                                            |
| `sources/cache.md`        | Result cache storage: SQLite store, engine fingerprint, diagnostic codec                                                                      |
| `sources/cli.md`          | Flag and command specs, converters, parser, parsed arguments, help, completion                                                                |
| `sources/configs.md`      | Strict INI reader, comment-preserving editor, project configuration, schema 4, limits, `[suppressions]`, global config, presets               |
| `sources/diagnostics.md`  | Diagnostic model, internal codes, fingerprints, inline suppression directives                                                                 |
| `sources/docs.md`         | Markdown helpers and rule page builders shared by `scripts/generate_docs.py` and `jccs_api.docs`                                              |
| `sources/engine.md`       | `check_project` phases, plan, runner, process pool, time budget, scanner, incremental run with the cache, outcome, suppression, rule examples |
| `sources/explain.md`      | Identifier resolution, explanation model, text, JSON and list outputs, documentation links                                                    |
| `sources/errors.md`       | Exception hierarchy, messages and hints, exit codes, reporting                                                                                |
| `sources/fixers.md`       | Fix model, fixers, conflicts, verification, passes, diff, writer, journal                                                                     |
| `sources/languages.md`    | Languages and file kinds, kind assignment, frontend interface, C and Make frontends, verifiers, registry                                      |
| `sources/insights.md`     | Score of a run, `.JCCS/status` file, history store, recording, check snapshot, stats, score badge, data flow                                  |
| `sources/integrations.md` | git, GitHub Actions files, self-update releases, state and installers, shell prompt snippets, notifications                                   |
| `sources/registries.md`   | Generic registry of qualified names, primitive and fixer-name registries                                                                      |
| `sources/outputs.md`      | Report view, renderer registry, text, JSON and schema, JUnit, SARIF, GitHub, HTML, terminal layout                                            |
| `sources/rules.md`        | Rule definitions, `.ini` loader, catalog, primitives catalogue, categories                                                                    |
| `sources/selftest.md`     | Self-test shipped with the program                                                                                                            |
| `sources/setup.md`        | `jccs doctor` checks and repairs, shared environment checks, shell file lookup, `jccs init` file operations                                   |
| `sources/subcommands.md`  | Command registry, global actions, every subcommand from `check` to `prompt` (`watch`, `doctor`, `init`, `ui` included)                        |
| `sources/utils.md`        | Globs, version constraints, run log, build information, JSON schema validation                                                                |
| `sources/watch.md`        | `jccs watch` session: poller, loop and debounce, runs, frames, JSON lines, hook, alternate screen                                             |
| `sources/ui.md`           | `jccs ui`: shell, tabs, jobs and lock groups, backend seams, console, keymap and controls registries                                          |

## 4. How-to

| Page                         | Covers                  |
|------------------------------|-------------------------|
| `howto/add-flag.md`          | Add a flag to a command |
| `howto/add-rule.md`          | Add a built-in rule     |
| `howto/add-primitive.md`     | Add a check primitive   |
| `howto/add-fixer.md`         | Add a fix primitive     |
| `howto/add-output-format.md` | Add a report format     |
| `howto/add-subcommand.md`    | Add a subcommand        |
