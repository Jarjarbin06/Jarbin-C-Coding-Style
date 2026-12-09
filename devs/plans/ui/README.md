# UI plans

Code:    sources/ui/, sources/subcommands/ui/
Plans:   17-terminal-ui.md
Checked: 2026-12-09
Status:  -
Version: -
Prefix:  -

Index of the plans of `jccs ui`: one file per area of the terminal application, from the shell and the job model to
every screen, the visual design, the common cases and the tests.

## 1. Purpose

`17-terminal-ui.md` decides the foundation of `jccs ui` (Textual, threading, the first seven screens, writes,
packaging). The audit of section 2 of `00-coverage.md` shows that it covers only part of the command line. The plans
of this folder extend it so that every command, flag and common case of JCCS is reachable from the UI, with a fixed
visual language. Plan 17 stays the reference for what it already decides; where a plan of this folder changes it,
the change is a decision of this folder that supersedes the plan 17 decision it names.

Every plan of this folder follows `devs/docs/STYLE.md` section 10.4.

## 2. Plans

| File                             | Prefix  | Status   | Version | Content                                                                          |
|----------------------------------|---------|----------|---------|----------------------------------------------------------------------------------|
| `00-coverage.md`                 | `UIC-`  | accepted | 2.2.0   | Audit of plan 17, command and flag coverage matrix, screen map of the whole UI    |
| `01-shell-and-navigation.md`     | `UIN-`  | accepted | 2.2.0   | Application shell, tabs, keymap, mouse, palette, command console, modals, focus  |
| `02-jobs-and-backend.md`         | `UIJ-`  | accepted | 2.2.0   | Job model: every command as a job, progress, cancellation, locks, CLI parity      |
| `03-visual-design.md`            | `UIV-`  | accepted | 2.2.0   | Design tokens, layout grid, widgets catalogue, states, symbols, motion            |
| `04-check-findings-fixes.md`     | `UIK-`  | accepted | 2.2.0   | Run panel (every check flag), Overview, Findings, File, fixes, reports, rollback  |
| `05-live-mode.md`                | `UIL-`  | accepted | 2.2.0   | Live mode (every watch flag), notifications, hook, live updates                   |
| `06-rules-and-explain.md`        | `UIR-`  | accepted | 2.2.0   | Rules catalogue and editor (every `rule` action), Explain browser                 |
| `07-insights.md`                 | `UII-`  | accepted | 2.2.0   | History, Stats and Score screens (every flag), badges and exports                 |
| `08-project-and-setup.md`        | `UIP-`  | accepted | 2.2.0   | Projects, init wizard, configuration editor, presets, clean, backups, paths       |
| `09-system.md`                   | `UIS-`  | accepted | 2.2.0   | Doctor, update, self-test, info, prompt, completion, logs                         |
| `10-common-cases.md`             | `UIE-`  | accepted | 2.2.0   | Catalogue of common and edge cases with the expected behaviour                    |
| `11-testing.md`                  | `UIQ-`  | accepted | 2.2.0   | Test strategy, coverage gates, parity tests, snapshots, performance               |

## 3. Reading order

1. `00-coverage.md`: what is missing from plan 17 and the target screen map.
2. `01-shell-and-navigation.md` and `02-jobs-and-backend.md`: the frame every screen uses.
3. `03-visual-design.md`: the look of every screen.
4. `04` to `09`: one area each.
5. `10-common-cases.md`, then `11-testing.md`.

## 4. Adding a plan here

Use the next number, a new `UI?-` prefix, add a row to section 2 and to the matrix of `00-coverage.md` section 4 for
every command or flag it covers.
