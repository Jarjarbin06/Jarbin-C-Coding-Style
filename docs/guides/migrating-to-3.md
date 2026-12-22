# Migrate to JCCS 3

[Documentation](../README.md) › Guides › Migrating to 3

Move a project, its scripts and its CI from **JCCS** 2.x to 3.0.0. Version 3.0.0 renames every rule ID, so it refuses
the configuration files and the rule IDs of 2.x until you update them. Rule codes such as `C-F4` do not change.

## Contents

- [Before you start](#before-you-start)
- [What changed](#what-changed)
- [Update the configuration](#update-the-configuration)
- [Update custom rules and presets](#update-custom-rules-and-presets)
- [Update scripts and CI](#update-scripts-and-ci)
- [Check the result](#check-the-result)
- [Old and new rule IDs](#old-and-new-rule-ids)
- [See also](#see-also)

## Before you start

- **JCCS** 3.0.0 is installed: `jccs info --version` prints the version.
- The project has a `.JCCS/jccs.ini` written by **JCCS** 2.x. A project without one needs nothing: `jccs check`
  writes a new file.
- Keep the old file at hand: **JCCS** never rewrites it for you.

## What changed

**JCCS** 3.0.0 adds rulesets: each language can be checked against several conventions. C has the
**Epitech C Coding Style** (`epitech`, the default), the **Linux** kernel coding style (`linux`) and the
**GNU Coding Standards** (`gnu`). The `linux` and `gnu` rulesets cover their whole guide, each rule citing the section
it checks. A rule now belongs to a ruleset, and its ID names it:

| Item                         | 2.x                                    | 3.0.0                                      |
|------------------------------|----------------------------------------|--------------------------------------------|
| Rule ID                      | `functions/number_of_lines`            | `jccs:epitech/functions/number_of_lines`   |
| Custom rule ID               | `team/no_todo`                         | `project:team/no_todo`                     |
| Group of rules               | `functions`, `functions/*`             | `jccs:epitech/functions/*`, or `C-F*`      |
| Rule code                    | `C-F4`                                 | `C-F4` (unchanged)                         |
| `jccs.ini` schema            | `version = 1` or `2`                   | `version = 3`                              |
| Ruleset of a language        | -                                      | `[rulesets] c = epitech` (or `--ruleset`)  |
| Rule on the command line     | two words: `functions number_of_lines` | one word: `C-F4` or the qualified ID       |
| JSON report `schema_version` | `1`                                    | `2` (qualified `rule`, new `run.rulesets`) |
| History                      | `history.sqlite`                       | starts again in a new file                 |
| Other languages              | -                                      | addons, in `[addons] enable`               |

3.0.0 also adds addons: installed packages that check other languages, enabled per project. A 2.x project needs none
and is checked as before; see [Use addons](addons.md).

A 2.x configuration stops the run with exit code `3` and points here:

```text
jccs: error: /home/me/project/.JCCS/jccs.ini: configuration schema 2 is from JCCS 2.x; JCCS 3.0.0 and later read schema 3 or later.
hint: Rule IDs are qualified since 3.0.0. See the migration guide: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/docs/guides/migrating-to-3.md
```

## Update the configuration

1. In `[jccs]` of `.JCCS/jccs.ini`, set the schema to 3:

   ```ini
   [jccs]
   version = 3
   ```

   Schema 3 still loads in later versions, which write a newer schema in new files (`version = 6` since 3.9.0).

2. Replace every 2.x rule ID: in `[rules] enable` and `disable`, in the `enable` and `disable` keys of the
   `[override:<glob>]` sections, and in the names of the `[rule:<id>]` sections. The code is the shortest form, and
   the [table below](#old-and-new-rule-ids) gives the qualified ID of every rule:

   ```diff
    [rules]
   -disable = functions/comments_inside_a_function
   +disable = C-F8

   -[rule:functions/number_of_lines]
   +[rule:C-F4]
    max_lines = 25

    [override:tests/**]
   -disable = functions
   +disable = C-F*
   ```

3. Run `jccs check`. A 2.x ID left in the file stops the run with exit code `3` and the qualified form to use:

   ```text
   jccs: error: /home/me/project/.JCCS/jccs.ini: 'functions/number_of_lines' is not a rule ID in JCCS 3.0.0; did you mean jccs:epitech/functions/number_of_lines (C-F4)?
   hint: Rule IDs are qualified since 3.0.0. See the migration guide: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/docs/guides/migrating-to-3.md
   ```

   A section named by a 2.x ID gives its own message:

   ```text
   jccs: error: /home/me/project/.JCCS/jccs.ini: [rule:functions/number_of_lines] names a rule by its 2.x ID; write [rule:jccs:epitech/functions/number_of_lines].
   hint: Rule IDs are qualified since 3.0.0. See the migration guide: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/docs/guides/migrating-to-3.md
   ```

   The code works there too: `[rule:C-F4]`.

Codes and `*` work as before. `*` now means every rule of the selected rulesets, plus the custom rules.

## Update custom rules and presets

- **Custom rules:** their files keep working and keep `id = <category>/<name>`. Their ID becomes
  `project:<category>/<name>`: update the selectors that name them by ID. A custom rule that sets `code` must use the
  prefix of `[rules] custom_prefix` (`PRJ-` by default): change its code, or set `custom_prefix` to the prefix your
  codes already use.
- **Custom rules on Makefiles:** a custom rule checks one language, the one its `applies_to` names. A rule with
  `applies_to = make` is a Make rule and keeps working; a rule with `applies_to = c, h, make` is refused when it loads:
  split it into a rule for C and a rule for Makefiles. The error names the line of `applies_to`:

  ```text
  jccs: error: /home/me/project/.JCCS/rules/team/no_todo.ini:25: applies_to names files of several languages (c, make).
  hint: A rule checks one language: split it into one rule per language.
  ```

- **Presets** of `~/.JCCS-global/presets/`: raise `schema` in `[preset]` to 2 and update their rule IDs, as in the
  configuration. A 2.x preset is refused with the same message.

## Update scripts and CI

Rule flags take one rule, by code or qualified ID, instead of a category and a name:

| 2.x command                                                      | 3.0.0 command                             |
|------------------------------------------------------------------|-------------------------------------------|
| `jccs check --only functions '*'`                                | `jccs check --only 'C-F*'`                |
| `jccs check --only functions number_of_lines`                    | `jccs check --only C-F4`                  |
| `jccs check --override functions number_of_lines max_lines 25`   | `jccs check --override C-F4 max_lines 25` |
| `jccs rule --show functions number_of_lines`                     | `jccs rule --show C-F4`                   |
| `jccs rule --set functions number_of_lines max_lines 25`         | `jccs rule --set C-F4 max_lines 25`       |
| `jccs rule --disable functions number_of_lines`                  | `jccs rule --disable C-F4`                |
| `jccs rule --duplicate functions number_of_lines long_functions` | `jccs rule --duplicate C-F4`              |

A 2.x form stops with exit code `2` and suggests the new selector:

```bash
jccs check --only functions number_of_lines
```

```text
jccs: error: --only: 'functions' is not a rule ID in JCCS 3.0.0; did you mean jccs:epitech/functions/*?
hint: Rule IDs are qualified since 3.0.0. See the migration guide: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/docs/guides/migrating-to-3.md
```

`jccs rule --duplicate` now copies the rule under the same name, as `project:<category>/<name>`, with the code
`PRJ-<code>`; the original code becomes an alias of the copy. A tool that reads the JSON report must accept the
qualified IDs of `diagnostics[].rule`, and `schema_version` 2, or 3 since 3.5.0: see
[Report formats](../reference/report-formats.md#json).

## Check the result

Run the check:

```bash
jccs check
```

The run no longer stops with exit code `3`. With the default `epitech` ruleset, it gives the same findings as 2.x: the
codes in the report are the same.

## Old and new rule IDs

| Code    | 2.x ID                                                 | 3.0.0 ID                                                            |
|---------|--------------------------------------------------------|---------------------------------------------------------------------|
| `C-A1`  | `advanced/constant_pointers`                           | `jccs:epitech/advanced/constant_pointers`                           |
| `C-A2`  | `advanced/typing`                                      | `jccs:epitech/advanced/typing`                                      |
| `C-A3`  | `advanced/line_break_at_end_of_file`                   | `jccs:epitech/advanced/line_break_at_end_of_file`                   |
| `C-A4`  | `advanced/static`                                      | `jccs:epitech/advanced/static`                                      |
| `C-C1`  | `control_structures/conditional_branching`             | `jccs:epitech/control_structures/conditional_branching`             |
| `C-C2`  | `control_structures/ternary_operators`                 | `jccs:epitech/control_structures/ternary_operators`                 |
| `C-C3`  | `control_structures/goto`                              | `jccs:epitech/control_structures/goto`                              |
| `C-F1`  | `functions/coherence_of_functions`                     | `jccs:epitech/functions/coherence_of_functions`                     |
| `C-F2`  | `functions/naming_functions`                           | `jccs:epitech/functions/naming_functions`                           |
| `C-F3`  | `functions/number_of_columns`                          | `jccs:epitech/functions/number_of_columns`                          |
| `C-F4`  | `functions/number_of_lines`                            | `jccs:epitech/functions/number_of_lines`                            |
| `C-F5`  | `functions/number_of_parameters`                       | `jccs:epitech/functions/number_of_parameters`                       |
| `C-F6`  | `functions/functions_without_parameters`               | `jccs:epitech/functions/functions_without_parameters`               |
| `C-F7`  | `functions/structures_as_parameters`                   | `jccs:epitech/functions/structures_as_parameters`                   |
| `C-F8`  | `functions/comments_inside_a_function`                 | `jccs:epitech/functions/comments_inside_a_function`                 |
| `C-G1`  | `global_scope/file_header`                             | `jccs:epitech/global_scope/file_header`                             |
| `C-G2`  | `global_scope/separation_of_functions`                 | `jccs:epitech/global_scope/separation_of_functions`                 |
| `C-G3`  | `global_scope/indentation_of_preprocessor`             | `jccs:epitech/global_scope/indentation_of_preprocessor`             |
| `C-G4`  | `global_scope/global_variables`                        | `jccs:epitech/global_scope/global_variables`                        |
| `C-G5`  | `global_scope/include`                                 | `jccs:epitech/global_scope/include`                                 |
| `C-G6`  | `global_scope/line_endings`                            | `jccs:epitech/global_scope/line_endings`                            |
| `C-G7`  | `global_scope/trailing_spaces`                         | `jccs:epitech/global_scope/trailing_spaces`                         |
| `C-G8`  | `global_scope/leading_trailing_lines`                  | `jccs:epitech/global_scope/leading_trailing_lines`                  |
| `C-G9`  | `global_scope/constant_values`                         | `jccs:epitech/global_scope/constant_values`                         |
| `C-G10` | `global_scope/inline_assembly`                         | `jccs:epitech/global_scope/inline_assembly`                         |
| `C-H1`  | `header_files/content`                                 | `jccs:epitech/header_files/content`                                 |
| `C-H2`  | `header_files/include_guard`                           | `jccs:epitech/header_files/include_guard`                           |
| `C-H3`  | `header_files/macros`                                  | `jccs:epitech/header_files/macros`                                  |
| `C-L1`  | `layout_inside_a_function_scope/code_line_content`     | `jccs:epitech/layout_inside_a_function_scope/code_line_content`     |
| `C-L2`  | `layout_inside_a_function_scope/indentation`           | `jccs:epitech/layout_inside_a_function_scope/indentation`           |
| `C-L3`  | `layout_inside_a_function_scope/spaces`                | `jccs:epitech/layout_inside_a_function_scope/spaces`                |
| `C-L4`  | `layout_inside_a_function_scope/curly_brackets`        | `jccs:epitech/layout_inside_a_function_scope/curly_brackets`        |
| `C-L5`  | `layout_inside_a_function_scope/variable_declarations` | `jccs:epitech/layout_inside_a_function_scope/variable_declarations` |
| `C-L6`  | `layout_inside_a_function_scope/blank_lines`           | `jccs:epitech/layout_inside_a_function_scope/blank_lines`           |
| `C-O1`  | `files_organization/contents_of_the_repository`        | `jccs:epitech/files_organization/contents_of_the_repository`        |
| `C-O2`  | `files_organization/file_extension`                    | `jccs:epitech/files_organization/file_extension`                    |
| `C-O3`  | `files_organization/file_coherence`                    | `jccs:epitech/files_organization/file_coherence`                    |
| `C-O4`  | `files_organization/naming_files_and_folders`          | `jccs:epitech/files_organization/naming_files_and_folders`          |
| `C-V1`  | `variables_and_types/naming_identifiers`               | `jccs:epitech/variables_and_types/naming_identifiers`               |
| `C-V2`  | `variables_and_types/structures`                       | `jccs:epitech/variables_and_types/structures`                       |
| `C-V3`  | `variables_and_types/pointers`                         | `jccs:epitech/variables_and_types/pointers`                         |
| -       | `extensions/language_extensions`                       | `jccs:epitech/extensions/language_extensions`                       |

The last rule has no code: name it by its qualified ID.

Makefiles have their own language and ruleset since 3.0.0, `make` (see
[Select rules](selecting-rules.md#makefiles)). Their findings keep the codes `C-G1` and `C-F3`, but name other rules:

| Code    | 2.x ID of a Makefile finding  | 3.0.0 ID                                 |
|---------|-------------------------------|------------------------------------------|
| `C-F3`  | `functions/number_of_columns` | `jccs:make/functions/number_of_columns`  |
| `C-G1`  | `global_scope/file_header`    | `jccs:make/global_scope/file_header`     |

Since 3.4.0, the `make` ruleset also has `C-G6`, `jccs:make/global_scope/line_endings`, which has no 2.x equivalent. A
selector by code (`C-G1`) selects the rule of C and the rule of Make; a selector by qualified ID selects one of them. A
tool that reads the `json` or `sarif` report, or the history, finds the `jccs:make/` IDs on Makefile findings.

## See also

- [Select rules](selecting-rules.md): choose a ruleset, run only some rules, or turn rules off
- [Configuration file](../reference/configuration-file.md): every key of `.JCCS/jccs.ini`, schema 3 included
- [Rules](../reference/rules/README.md): every ruleset and its rules
- [Exit codes](../reference/exit-codes.md): what exit code `3` means
