# Plans

Code:    -
Plans:   -
Checked: 2026-12-22
Status:  -
Version: -
Prefix:  -

Index of the plans under `devs/plans/`: one line per plan, the reading order, and how to add a plan.

## 1. Purpose

A plan records intent: the options, the decisions taken and their state. What the code does today is in `devs/docs/`
(`devs/docs/STYLE.md` section 1). Every plan follows `devs/docs/STYLE.md` section 10.4. A plan not listed here does
not exist.

## 2. Plans

The `Status` and `Version` columns copy the header of each plan; when they differ, the header of the plan is right
and this table is a bug.

| File                                  | Prefix      | Status      | Version               | Content                                                                          |
|---------------------------------------|-------------|-------------|-----------------------|----------------------------------------------------------------------------------|
| `01-core-architecture.md`             | `ARCH-`     | partial     | 2.0.0                 | Layers, run pipeline, packages, exit codes                                       |
| `02-cli-specification.md`             | `CLI-`      | partial     | 2.0.0                 | Every command, flag, type, default, conflict and exit code, 2.2.0 included       |
| `03-rule-system.md`                   | `RULE-`     | partial     | 2.0.0                 | Rule files, primitives, rationale and documentation keys used by `explain`       |
| `04-c-source-analysis.md`             | `SRC-`      | implemented | 2.0.0                 | Lexing and parsing of C sources, project context                                 |
| `05-configuration-system.md`          | `CFG-`      | partial     | 2.0.0                 | Project config, global config `~/.JCCS-global/config.ini`, new keys, `[limits]`  |
| `06-diagnostic-system.md`             | `DIAG-`     | partial     | 2.0.0                 | Diagnostics, severities, fingerprints reused by `--since-last` and history       |
| `07-automatic-fixing.md`              | `FIX-`      | partial     | 2.0.0                 | Safe fixes, journal, rollback, `--interactive`                                   |
| `08-output-and-reporting.md`          | `OUT-`      | partial     | 2.2.0                 | Report formats, `--group-by`, `--top`, `--explain`, `--since-last`               |
| `09-performance.md`                   | `PERF-`     | partial     | 2.1.0                 | Result cache, process pool, time budget (`--timeout`), cache reuse by `watch`    |
| `10-integrations.md`                  | `INT-`      | partial     | 2.2.0                 | CI, hooks, editors, notifications, shell prompt                                  |
| `11-testing-and-quality-assurance.md` | `QA-`       | partial     | 2.2.0                 | JarTest groups, tests of the 2.2.0 features                                      |
| `12-distribution-and-maintenance.md`  | `DIST-`     | partial     | 2.2.0                 | Packaging, update, optional extra `[ui]`, global directory lifecycle             |
| `13-insights.md`                      | `INS-`      | partial     | 2.2.0                 | Global store, run recording, `history`, `stats`, `score`, `--since-last`         |
| `14-watch-and-shell.md`               | `WATCH-`    | partial     | 2.2.0                 | `watch` with `--group-by` and `--top`, `--notify`, `prompt`                      |
| `15-explanations.md`                  | `EXP-`      | partial     | 2.2.0                 | `explain`, `check --explain`, rationale and advice of the built-in rules         |
| `16-project-setup.md`                 | `SETUP-`    | implemented | 2.2.0                 | `init`, presets `epitech` (default), `linux`, `gnu`; `doctor`                    |
| `17-terminal-ui.md`                   | `UI-`       | partial     | 2.2.0                 | `jccs ui` (Textual, mouse, live mode)                                            |
| `ui/` (folder, `ui/README.md`)        | `UI?-`      | partial     | 2.2.0                 | Every command in `jccs ui`: shell, jobs, design, screens, common cases, tests    |
| `18-addon-system.md`                  | `ADD-`      | partial     | 3.0.0                 | Addons `jccs-<name>`: packaging, activation, `jccs addons`, errors, tests        |
| `19-public-api.md`                    | `API-`      | partial     | 3.0.0                 | `jccs_api`, the only package addons import: surface, stability, test kit         |
| `20-language-frontends.md`            | `LANG-`     | partial     | 3.0.0                 | Language frontends, file kinds, generic analysis model, C and Make frontends     |
| `21-extension-registries.md`          | `REG-`      | partial     | 3.0.0                 | Qualified registries of primitives, fixers, rules, presets; rule schema 4        |
| `22-rulesets.md`                      | `SET-`      | partial     | 3.0.0                 | Rulesets per language (`epitech`, `linux`, `gnu`), qualified rule IDs, migration |
| `23-python-addon.md`                  | `PYTHON-`   | implemented | jccs-python 1.3.0     | Addon `jccs-python`: rulesets `pep8`, `google`, `pep257` on `tokenize` and `ast` |
| `24-cpp-addon.md`                     | `CPP-`      | partial     | jccs-cpp 1.2.0        | Addon `jccs-cpp`: rulesets `core` (C++ Core Guidelines) and `google`             |
| `25-inline-suppression.md`            | `SUP-`      | partial     | 3.5.0                 | `jccs: ignore[...]` directives for every language, tool forms, policy, hygiene   |
| `26-check-speed.md`                   | `SPEED-`    | implemented | 3.3.0                 | Per-file memoisation, cheaper selection, process pool, cache keys of large runs  |
| `27-typescript-addon.md`              | `TS-`       | partial     | jccs-typescript 1.1.0 | Addon `jccs-typescript`: rulesets `google` (default) and `core` (TS team)        |
| `28-fix-coverage.md`                  | `FIXES-`    | partial     | 3.4.0                 | New safe and unsafe fixes for every scope, fix infrastructure, fixer defects     |
| `29-doctor-coverage.md`               | `DOCTOR-`   | implemented | 3.6.0                 | What `doctor` detects and repairs (three levels), fault catalogue and its tests  |
| `30-fix-speed.md`                     | `FIXSPEED-` | done        | 3.7.0                 | Fix optimization: multi-file fixes together, lazy proofs, pool, passes           |
| `31-fix-quality.md`                   | `FIXQ-`     | done        | 3.7.0                 | Fix benchmarks and fuzzer, unsafe fixes in `jccs ui`, Python parameter callers   |
| `32-team-adoption.md`                 | `TEAM-`     | accepted    | 3.8.0                 | Baseline, changed lines, GitLab and Checkstyle formats, CI cache, editorconfig   |
| `33-portable-archive.md`              | `ARCH-`     | done        | 3.8.0                 | Linux archive with an embedded CPython, beside PyPI and the checkout             |
| `34-format-and-lsp.md`                | `EDIT-`     | draft       | 3.10.0                | `jccs format` (layout fixes to a fixpoint), `jccs-lsp` server, editor clients    |
| `35-update-notice.md`                 | `NOTICE-`   | done        | 3.8.0                 | Daily background update check; notice in new terminals, output, prompt, UI       |
| `36-speed-and-review.md`              | `POLISH-`   | implemented | 3.9.0                 | Cache misses, cold finishing, UI baseline, editorconfig, review, HTML history    |
| `37-hardening.md`                     | `HARDEN-`   | accepted    | 3.9.1                 | Every finding of the 3.9.0 field tests: fix safety, crashes, speed, memory goal  |
| `38-memory.md`                        | `MEM-`      | accepted    | 3.9.2                 | Memory budget: facts-only context, streaming reports, `[jccs] max_memory`        |
| `39-incremental-fix.md`               | `FIXINC-`   | accepted    | 3.12.0                | Incremental fix verification: re-analyse only the changed region of a candidate  |
| `flags.md`                            | -           | partial     | 2.0.0                 | Inventory of every command and flag, one table per command                       |
| `flags-status.xit`                    | -           | -           | -                     | Implementation checklist of every flag (xit format, owned by the user)           |
| `tree.md`                             | -           | implemented | 2.2.0                 | Source tree of the repository, packages and test groups                          |

`04-c-source-analysis.md` keeps its existing prefix `SRC-`. `flags-status.xit` keeps its own format and is edited
only on request of its owner.

## 3. Reading order

1. `01-core-architecture.md`: layers and the run pipeline, the frame of every other plan.
2. `02-cli-specification.md` with `flags.md`: the surface users see.
3. `05-configuration-system.md`, `03-rule-system.md`, `04-c-source-analysis.md`: what a run loads.
4. `06-diagnostic-system.md`, `07-automatic-fixing.md`, `08-output-and-reporting.md`: what a run produces.
5. `09-performance.md`, `10-integrations.md`, `11-testing-and-quality-assurance.md`,
   `12-distribution-and-maintenance.md`: how it runs, connects, is tested and shipped.
6. 2.2.0: `13-insights.md`, then `14-watch-and-shell.md`, `15-explanations.md`, `16-project-setup.md`,
   `17-terminal-ui.md`, then the folder `ui/` in the order of `ui/README.md`.
7. 3.0.0: `18-addon-system.md` first (the model and every command), then `19-public-api.md`,
   `20-language-frontends.md`, `21-extension-registries.md`, `22-rulesets.md` (a breaking change: rule IDs).
8. `25-inline-suppression.md` (core, every language), then the official language addons, released apart from JCCS:
   `23-python-addon.md`, `24-cpp-addon.md`, `27-typescript-addon.md`.
9. `28-fix-coverage.md`: new fixes for vanilla JCCS and the official addons, after plan 07 and the addon plans.
10. `29-doctor-coverage.md`: what `jccs doctor` detects and repairs, after `16-project-setup.md` section 4.
11. `30-fix-speed.md`: the speed of `--fix`, after plans 07, 26 and 28.
12. `31-fix-quality.md`: guards and reach of the fixes, after plan 30.
13. `32-team-adoption.md`: adoption in teams and CI (3.8.0); plan 34 (format, LSP) follows it.
14. `33-portable-archive.md`: the third install method, after plan 12 (it supersedes DIST-05).
15. `35-update-notice.md`: telling users an update exists, after plans 12, 14, 16 and 29.
16. `36-speed-and-review.md`: 3.9.0, after plans 26, 32 and 35; plan 34 (format, LSP) comes after it.
17. `37-hardening.md`: 3.9.1, the findings of the 3.9.0 field tests, before plan 34.
18. `38-memory.md`: 3.9.2, the memory budget of plan 37 HARDEN-48, after plan 37.
19. `34-format-and-lsp.md`: 3.10.0 (format) and 3.11.0 (language server, editor clients), after plans 30, 31, 19
    and 36.
20. `39-incremental-fix.md`: 3.12.0, the open speed targets of plan 37 HARDEN-44, after plans 37, 38 and 34.
21. `tree.md` last, to map the decisions onto packages.

## 4. Adding a plan

1. Take the next free number (`23-<name>.md`); numbers are never reused, even for a rejected plan.
2. Start from the template of `devs/docs/STYLE.md` section 10.4, with every header key.
3. Choose a decision prefix not used by any plan in section 2; decision IDs are never reused, even when a decision is
   superseded or rejected.
4. Add a row to the table of section 2 and a step to the reading order in the same change.
5. Name the new plan in the `Plans:` key of the plans it depends on or feeds.
