# Add a flag

Code:    sources/constants.py, sources/cli/, sources/subcommands/<name>/handler.py
Plans:   devs/plans/02-cli-specification.md
Checked: 2026-12-10

Recipe for a new global or subcommand flag. Parsing, help and shell completion are generated from the flag spec.

## 1. Steps

1. Declare the flag in `sources/constants.py`, in the flag tuple of its command (`GLOBAL_FLAGS`, `CHECK_FLAGS`,
   `RULE_FLAGS`, `INFO_FLAGS`, `UPDATE_FLAGS`, `TEST_FLAGS`), with a comment line above it:

   ```python
   # GitHub annotation cap.
   FlagSpec(
       name="max_annotations",
       long="--max-annotations",
       description="With the github format, emit at most N annotations (most severe first).",
       values=(ValueSpec("n", non_negative_int),),
   ),
   ```

   - `name`: snake_case key used by handlers (`flags["max_annotations"]`).
   - `description`: one sentence ending with a period (checked by tests).
   - `values`: `ValueSpec(label, converter)`; converters live in `sources/cli/converters.py`, enum values use the enum
     class from `sources/enums.py` as converter.
   - Relations: `requires=(...)`, `conflicts=(...)`, `repeat=RepeatPolicy.ACCUMULATE`, `variadic=True`, `default=...`,
     `inherited=True` for global flags valid after the subcommand.
   - `since="<version>"`: the release that ships the flag (`"2.1.0"` for `--min-severity`), for every flag added
     after `2.0.0`. Left empty, the generated reference shows `2.0.0` in its "Since" column.
   - Mutually exclusive actions go in the command's `*_EXCLUSIVE_GROUPS`.
2. Read it in the handler of the command: `flags["<name>"].is_called` for a switch, `flags["<name>"].value` for a
   value. `check` reads flags in `sources/subcommands/check/handler.py:read_settings` (output and console) or
   `sources/subcommands/check/handler.py:read_options` (engine options).
3. While the behaviour does not exist, add the name to `sources/constants.py:UNAVAILABLE_FLAGS` (or
   the equivalent refusal of the command): the flag is then accepted by the parser and refused with
   "not available yet" (exit `2`).
4. Validate combinations the spec cannot express in the handler, raising `UsageError` or `ConflictingFlagsError`
   with a hint.
5. Regenerate the reference with `make docs`. A remark the spec cannot hold (interaction with another flag, effect
   on the exit code) goes in `scripts/generate_docs.py:FLAG_NOTES`, keyed by `(command, name)`.
6. Give the flag a place in `jccs ui`: a `sources/ui/controls.py:Control` row in the `controls.py` of the tab that
   offers it (`sources/ui/tabs/<tab>/controls.py`, `shell/controls.py` for global flags,
   `overlays/run_panel_controls.py` for the Run panel), or a row with `control=CONSOLE_ONLY` when only the console
   runs it (`devs/docs/sources/ui.md` §8).
7. Report the new flag and its status to the maintainer: `devs/plans/flags-status.xit` is maintained by hand and is
   not edited by contributors.

A new error class goes in the `sources/errors/` file of its kind (`devs/docs/sources/errors.md` §2). A module-level
constant used by more than one file goes in `sources/constants.py`, in the section of its domain; a constant used by
one file stays in that file.

## 2. Files touched

| File                                       | Change                                           |
|--------------------------------------------|--------------------------------------------------|
| `sources/constants.py`                     | `FlagSpec` in the command's flag tuple           |
| `sources/cli/converters.py`                | New converter, only for a new value type         |
| `sources/enums.py`                         | New enum, only for a new set of choices          |
| `sources/subcommands/<command>/handler.py` | Read and apply the flag                          |
| `scripts/generate_docs.py`                 | `FLAG_NOTES` entry, only for a remark            |
| `devs/plans/02-cli-specification.md`       | Flag table row, when the flag is new to the spec |
| `sources/ui/tabs/<tab>/controls.py`        | `Control` row (or `CONSOLE_ONLY`)                |

Help (`sources/cli/help.py:render_help`) and completion scripts (`sources/cli/completion.py:generate_completion`) need
no change: they read the spec. Users get the new completion after regenerating it (`jccs --completion <shell>`).

## 3. Tests

- `tests/JT/JT_JCCS_Constants.py`: the tree still parses and the description ends with a period (automatic).
- `tests/JT/APPLICATION/JT_APPLICATION_JCCS_<Command>.py`: behaviour and refused combinations (exit `2`).
- `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Completion.py`: generated scripts stay valid (automatic).
- `tests/JT/UI/JT_UI_JCCS_Coverage.py`: every flag has a UI control or a console-only row (automatic).

```bash
uv run python -m tests.JT.JT_JCCS_Constants
uv run python -m tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check
```

## 4. Done when

- `make tests` passes.
- `bin/jccs <command> --help` lists the flag and `bin/jccs --completion bash | grep -- --<flag>` finds it.
- The maintainer has the status change for `devs/plans/flags-status.xit`.
