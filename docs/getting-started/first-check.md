# First check

[Documentation](../README.md) › [Getting started](README.md) › First check

Create a small C project with a few deliberate mistakes, check it with `jccs check`, and read the report line by
line. You need a working `jccs` command: see [Installation](installation.md).

## Contents

- [Create a sample project](#create-a-sample-project)
- [Run the check](#run-the-check)
- [Read the findings](#read-the-findings)
- [Read the review items](#read-the-review-items)
- [Read the summary](#read-the-summary)
- [Understand the exit code](#understand-the-exit-code)
- [Find the project state](#find-the-project-state)
- [See also](#see-also)

## Create a sample project

1. Create the project directories and move into the project:

   ```bash
   mkdir -p my-project/src my-project/include
   cd my-project
   ```

2. Create `include/my.h`:

   ```c
   /*
   ** EPITECH PROJECT, 2026
   ** my-project
   ** File description:
   ** Shared declarations
   */

   #ifndef MY_H_
       #define MY_H_

   int add(int a, int b);

   #endif /* MY_H_ */
   ```

3. Create `src/add.c`. The line `return a+b;` breaks rule `C-L3`: a binary operator needs one space on each side.

   ```c
   /*
   ** EPITECH PROJECT, 2026
   ** my-project
   ** File description:
   ** Addition
   */

   #include "my.h"

   int add(int a, int b)
   {
       return a+b;
   }
   ```

4. Create `src/main.c`. It breaks rule `C-L4` (the opening brace of a function goes on its own line) and rule `C-V1`
   (`myResult` is not in snake_case).

   ```c
   /*
   ** EPITECH PROJECT, 2026
   ** my-project
   ** File description:
   ** Entry point
   */

   #include <stdio.h>
   #include "my.h"

   int main(void) {
       int myResult = add(2, 3);

       printf("%d\n", myResult);
       return 0;
   }
   ```

## Run the check

From the root of the project, run:

```bash
jccs check
```

Without a path, `jccs check` checks the whole project from the current directory. In a terminal, the output looks
like this:

```text
src/add.c
  12:13    minor  C-L3:binary_operator  operator '+' must have one space on both sides
            return a+b;
                    ^

src/main.c
  11:16    minor  C-L4:opening  the opening bracket of a function must be alone on its line
        int main(void) {
                       ^
  12:9     minor  C-V1:snake_case  variable name 'myResult' is not in snake_case
            int myResult = add(2, 3);
                ^^^^^^^^

Findings by rule:
  C-L3     1  Spaces
  C-L4     1  Curly brackets
  C-V1     1  Naming identifiers

Files analysed: 3  |  Findings: 3 (0 fatal, 0 major, 3 minor, 0 info)  |  To review: 0  |  Hidden: 12 below minor
Result: FAILED (3 finding(s) >= minor exceeded max_errors 0)
```

The report has two parts: the findings, grouped by file, and the summary. The review items are hidden by default.

While the check runs, a terminal shows its progress on one line of stderr, rewritten in place, erased when its step
is done and before anything else is printed. Every step that can take a while has its count:

| Step                     | Counts                                                     |
|--------------------------|------------------------------------------------------------|
| `Configuring`            | Configuration and addons, rules, plan (3 steps)            |
| `Loading`                | Files read from disk                                       |
| `Indexing`               | Files hashed and looked up in the result cache             |
| `Building context`       | Files decoded and sorted by language for the project       |
| `Reading`, `Parsing`     | C files read then parsed, the ones the cache does not know |
| `Reading cache`          | Files whose results are looked up in the cache             |
| `Checking`               | Files of the checked languages (see below)                 |
| `Collecting results`     | Files whose results come back from the worker processes    |
| `Saving cache`           | Files whose new results are written to the cache           |
| `Checking project rules` | Checks that look at several files at once                  |
| `Finishing`              | Files whose suppression comments are read, then findings   |
| `Writing report`         | The report, then the `--report` files                      |
| `Recording history`      | The run, written to the history                            |

`Checking` counts the same files as the [long-check warning](../troubleshooting.md#check-may-take-a-while); other
files, such as Markdown, are checked too, without counting. A step that has nothing to do is not shown.

In a terminal with colours, the line is a bar as wide as the terminal, after the step and the files done: its done
part goes from red to green, and the percentage sits in its middle, drawn in the opposite colour of the bar under it.
Without colours (`--no-color`, `NO_COLOR`), or in a terminal too narrow for the bar, the line is the text alone:

```text
Checking 80/150 files (53%)
```

The line is not shown when stderr is not a terminal (a pipe, a file, CI logs), with `-s` and quieter levels, with
`--ci`, and with `--stdin`. With `--fix`, it also shows the fix passes: see
[Apply the fixes](../guides/fixing.md#apply-the-fixes).

A large project is checked on every CPU core, with the same report as a run in one process: see
[Run on several cores](../guides/caching.md#run-on-several-cores).

## Read the findings

The report lists three findings: results **JCCS** decided from the source. Take the first one:

```text
src/add.c
  12:13    minor  C-L3:binary_operator  operator '+' must have one space on both sides
            return a+b;
                    ^
```

| Part                              | Meaning                                                           |
|-----------------------------------|-------------------------------------------------------------------|
| `src/add.c`                       | File, relative to the project root                                |
| `12:13`                           | Line and column: the `+` of `return a+b;`                         |
| `minor`                           | Severity: `info`, `minor`, `major` or `fatal`                     |
| `C-L3`                            | Rule code, as in the **Epitech C Coding Style** (the default)     |
| `binary_operator`                 | Check of the rule that found the problem                          |
| `operator '+' must have one ...`  | Message: what is wrong                                            |
| `return a+b;` and `^`             | The source line, with a caret under the column                    |

When the output is not a terminal (a pipe, a file, CI logs), or with `--ci`, each finding takes one stable line with
the same parts, which scripts and editors can read:

```bash
jccs check | head -n 1
```

The output is:

```text
src/add.c:12:13: minor [C-L3:binary_operator] operator '+' must have one space on both sides
```

To read the full description of a rule, look it up in the [rules reference](../reference/rules/README.md), for
example [`C-L3`](../reference/rules/epitech/layout.md#c-l3-spaces).

## Read the review items

Review items are results **JCCS** cannot decide from the source: questions for you, or heuristic guesses. Most of
them have the severity `info`. Since 2.1.0, `jccs check` hides diagnostics below `minor` by default. Show them with
`--min-severity`:

```bash
jccs check --min-severity info
```

The review items now follow the findings, under a `To review` heading:

```text
src/add.c
  12:13    minor  C-L3:binary_operator  operator '+' must have one space on both sides
...
To review (12):
include/my.h
  1:1      info   C-O3:logical_entity  Does include/my.h match a single logical entity, grouping only related functions?
...
src/main.c
  1:1      info   C-O3:logical_entity  Does src/main.c match a single logical entity, grouping only related functions?
  1:1      info   C-O4:meaning  Is the name of src/main.c (and of its folders) English, clear, precise, explicit and unambiguous?
  11:1     info   C-F1  Does 'main' do only one thing, at one level of abstraction, with a single reason to change?
  11:1     info   C-F2:meaning  Does the name 'main' define the task the function executes, in English?
  12:27    info   C-G9  '3' should be defined as a global constant or a macro

Findings by rule:
  C-L3     1  Spaces
  C-L4     1  Curly brackets
  C-V1     1  Naming identifiers

Files analysed: 3  |  Findings: 3 (0 fatal, 0 major, 3 minor, 0 info)  |  To review: 12
Result: FAILED (3 finding(s) >= minor exceeded max_errors 0)
```

In the one-line layout of a pipe or `--ci`, each review item line ends with `(to review)` instead:

```text
src/main.c:12:27: info [C-G9] '3' should be defined as a global constant or a macro (to review)
```

Read each review item and decide yourself. Review items never fail the run by default.

## Read the summary

The last lines summarise the run:

```text
Findings by rule:
  C-L3     1  Spaces
  C-L4     1  Curly brackets
  C-V1     1  Naming identifiers

Files analysed: 3  |  Findings: 3 (0 fatal, 0 major, 3 minor, 0 info)  |  To review: 0  |  Hidden: 12 below minor
Result: FAILED (3 finding(s) >= minor exceeded max_errors 0)
```

- **Findings by rule:** the number of findings per rule, with the rule name.
- **Files analysed:** the files a language checks, the findings by severity, the review items shown, and the
  diagnostics hidden below the minimum severity (`Hidden: 12 below minor`). In a project with other files, such as a
  `README.md`, they are counted apart: `Files analysed: 3 (1 other file in the context)`.
- **Result:** `PASSED` or `FAILED`, and why.

The `Result` line names the two settings that decide failure: the run fails when the number of findings at or above
the `fail_on` severity (here `minor`) exceeds `max_errors` (here `0`). Review items are not counted. Both settings
live in the [configuration file](../reference/configuration-file.md). Hidden diagnostics never change the result.

## Understand the exit code

Print the exit code of the last command:

```bash
echo $?
```

The output is:

```text
84
```

| Exit code | Meaning                            |
|----------:|------------------------------------|
| `0`       | No failing finding                 |
| `84`      | Findings at or above the threshold |

Scripts and CI jobs read this exit code to pass or fail. Other exit codes report a problem with the command line,
the configuration or the environment: see [Exit codes](../reference/exit-codes.md).

## Find the project state

The first `jccs check` creates a `.JCCS/` directory at the root of the project:

```text
.JCCS/
├── .gitignore
├── jccs.ini
├── cache/
├── logs/
├── rules/
└── status
```

| Path                | Content                                       | Commit it |
|---------------------|-----------------------------------------------|-----------|
| `.JCCS/jccs.ini`    | Project configuration, commented              | Yes       |
| `.JCCS/rules/`      | Custom rules of the project, empty by default | Yes       |
| `.JCCS/cache/`      | Results reused by the next run                | No        |
| `.JCCS/logs/`       | One log file per run                          | No        |
| `.JCCS/status`      | Result of the last run, for the shell prompt  | No        |
| `.JCCS/.gitignore`  | Keeps the local state out of git              | Yes       |

`.JCCS/.gitignore` already ignores `logs/`, `status` and the other local state, so you can commit `.JCCS/` as it is.

On your own projects, since 2.2.0, you can create `.JCCS/` before the first check with `jccs init`. It starts the
configuration from the built-in `epitech` preset, which also says whether the **Epitech** automated tests would reject
the project, and installs a git hook and the shell completion when you ask for them. See
[Set up a project](../guides/init.md).

The project has three findings. Continue with [First fix](first-fix.md) to correct them.

## See also

- [First fix](first-fix.md): correct the findings of this tutorial
- [Findings and review items](../concepts/findings-and-review-items.md): what is counted and why
- [`jccs check`](../reference/cli/check.md): every flag of the command
- [Configuration file](../reference/configuration-file.md): every key of `.JCCS/jccs.ini`
- [Set up a project](../guides/init.md): create `.JCCS/` with `jccs init`, from a preset
