# Add a subcommand

Code:    sources/constants.py, sources/subcommands/, tests/JT/APPLICATION/
Plans:   devs/plans/01-core-architecture.md, devs/plans/02-cli-specification.md
Checked: 2026-12-24

Recipe for a new `jccs <name>` command. The CLI tree is data; the implementation is loaded only when the command runs.

## 1. Steps

1. Declare the command in `sources/constants.py`, in its own banner block before the `ROOT_COMMAND` block:
   `<NAME>_FLAGS` (see `add-flag.md`), `<NAME>_EXCLUSIVE_GROUPS` when needed, and the spec:

   ```python
   # The `update` subcommand.
   UPDATE_COMMAND: CommandSpec = CommandSpec(
       name="update",
       description="Update JCCS itself.",
       flags=UPDATE_FLAGS,
       exclusive_groups=UPDATE_EXCLUSIVE_GROUPS,
   )
   ```

   Positional arguments use `operands=<ValueSpec>`.
2. Add the spec to `subcommands=(...)` of `sources/constants.py:ROOT_COMMAND`.
3. Create the package `sources/subcommands/<name>/` with an empty `__init__.py` and:
   - `command.py`: a subclass of `sources/subcommands/base.py:Command` with `spec = <NAME>_COMMAND` and a `run` that
     imports its handler inside the method (lazy import) and returns its result;
   - `handler.py`: `run_<name>(arguments: ParsedArguments, services: Services) -> ExitCode`. It reads flags from
     `arguments.command`, writes the payload on `services.stdout` and chatter on `services.stderr`, returns an
     `ExitCode` or raises a `JccsError` with a hint.
4. Register it in `sources/subcommands/registry.py:COMMANDS`: `"<name>": "sources.subcommands.<name>.command:<Class>"`.
   Until then, `jccs <name>` answers "not available yet" (`FeatureUnavailableError`, exit `2`).
5. Keep the dependency rules (`architecture.md` §2): no import of another subcommand package, network and
   subprocesses only through `sources/integrations/`.
6. Give the command and each of its flags a `sources/ui/controls.py:Control` row (a tab of `jccs ui`, or
   `CONSOLE_ONLY`); the console runs it with no change. When it writes files, add its case to
   `sources/ui/console/runner.py:classify` so that it runs in the `write` lock group (`devs/docs/sources/ui.md` §7).
7. Run `make docs`: `scripts/generate_docs.py` refuses a command without an `EXIT_CODES` entry (meanings of its own
   in `EXIT_MEANING_OVERRIDES`) and a flag value without a sample (`SAMPLE_VALUES`, `EXAMPLE_OVERRIDES`); its guide
   goes in `COMMAND_GUIDES` (`devs/docs/scripts.md` §4.4). Add the row of the generated page to `docs/README.md` and
   the command to `docs/reference/exit-codes.md`.
8. For shell completion, a command that copies flags of `check` gets an entry in
   `sources/cli/completion.py:SHARED_FLAG_GROUPS`, and its flags with a candidate source one in `VALUE_SOURCES`
   (`devs/docs/sources/cli.md`).
9. Report the new flags and their status to the maintainer (`devs/plans/flags-status.xit` is maintained by hand), and
   update `devs/plans/02-cli-specification.md`.

Help, usage and shell completion come from the spec (`sources/cli/help.py`, `sources/cli/completion.py`); dispatch
is done by `sources/subcommands/runner.py:dispatch`.

A new error class goes in the `sources/errors/` file of its kind (`devs/docs/sources/errors.md` §2). A module-level
constant used by more than one file goes in `sources/constants.py`, in the section of its domain; a constant used by
one file stays in that file.

## 2. Files touched

| File                                                 | Change                                          |
|------------------------------------------------------|-------------------------------------------------|
| `sources/constants.py`                               | Flags, groups, `CommandSpec`, `ROOT_COMMAND`    |
| `sources/subcommands/<name>/__init__.py`             | Empty                                           |
| `sources/subcommands/<name>/command.py`              | `Command` subclass                              |
| `sources/subcommands/<name>/handler.py`              | `run_<name>`                                    |
| `sources/subcommands/registry.py`                    | `COMMANDS` entry                                |
| `tests/JT/APPLICATION/JT_APPLICATION_JCCS_<Name>.py` | New test group                                  |
| `tests/JT/JT_APPLICATION.py`                         | Import of the group                             |
| `sources/ui/tabs/<tab>/controls.py`                  | `Control` rows of the command and its flags     |
| `sources/ui/console/runner.py`                       | `classify` case, only for a command that writes |

## 3. Tests

- New group `tests/JT/APPLICATION/JT_APPLICATION_JCCS_<Name>.py` (template in `../tests.md` §8.2), run through
  `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Entry.py:run_main`, imported in `tests/JT/JT_APPLICATION.py`.
- `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Entry.py` checks that every subcommand of `ROOT_COMMAND` is registered.
- `tests/JT/JT_JCCS_Constants.py` and `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Completion.py` cover the new spec.
- `tests/JT/UI/JT_UI_JCCS_Coverage.py` fails until the command and its flags have UI controls.

```bash
uv run python -m tests.JT.APPLICATION.JT_APPLICATION_JCCS_<Name>
make tests
```

## 4. Done when

- `make tests` passes.
- `bin/jccs <name> --help` prints the generated help and `bin/jccs --completion bash` offers the command.
- A `--json` output has a `schema_version` constant and a table in `devs/docs/schemas.md`; a later change of its
  format bumps it once per release, compared with the last published release.
