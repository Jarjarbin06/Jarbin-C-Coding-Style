# How JCCS works

[Documentation](../README.md) › Concepts › How it works

What happens between `jccs check` and its exit code: how **JCCS** finds the project, reads it, runs the rules and
decides whether the run fails. Read it to understand why a file is or is not checked, and why a result is what it is.

## Contents

- [The run at a glance](#the-run-at-a-glance)
- [The project and its root](#the-project-and-its-root)
- [File discovery](#file-discovery)
- [The whole project in memory](#the-whole-project-in-memory)
- [The result cache](#the-result-cache)
- [Languages and file kinds](#languages-and-file-kinds)
- [Analysis without a compiler](#analysis-without-a-compiler)
- [Rules and checks](#rules-and-checks)
- [Findings and the exit code](#findings-and-the-exit-code)
- [See also](#see-also)

## The run at a glance

```mermaid
flowchart TD
    A[Find the project root] --> B[Load .JCCS/jccs.ini and the rules]
    B --> C[Select the active rules]
    C --> D[Discover and read every file]
    D --> K{Valid result in the cache for a file?}
    K -- Yes --> L[Reuse the stored result]
    K -- No --> E[Analyse the whole project]
    E --> F[Run the checks on the analysed files]
    F --> M[Store the results in the cache]
    M --> G{Counted findings above max_errors?}
    L --> G
    G -- No --> H[Exit code 0]
    G -- Yes --> I[Exit code 84]
    F -. a check crashed .-> J[Exit code 1]
    classDef step fill:#1f6feb,color:#ffffff,stroke:#1f6feb
    classDef ok fill:#1a7f37,color:#ffffff,stroke:#1a7f37
    classDef fail fill:#cf222e,color:#ffffff,stroke:#cf222e
    class A,B,C,D,E,F,G,K,L,M step
    class H ok
    class I,J fail
```

Every `jccs check` runs these phases in one process, in this order. Since 2.1.0, the cache lets a file skip the
analysis and the checks when its stored result is still valid. `--fix`, the report formats and the CI outputs come
after the last phase and work on its result.

## The project and its root

**JCCS** checks a project, not a list of files. It walks up from the current directory (or `--root`) and stops at the
first directory that holds a `.JCCS/` directory or a `.git` entry. Without either, the start directory is the root.

On the first run, **JCCS** creates `.JCCS/` at the root, with the project configuration `.JCCS/jccs.ini`, a `rules/`
directory for custom rules and a `.gitignore` for its local state (logs, fix journals, result cache, the `status`
file of the last run). Commands that only read, such as `jccs explain` and, since 3.9.1, `jccs rule --list`,
`--show`, `--search`, `--export` and `--list-rulesets`, never create it. Every path in a report is relative to that
root, and a path outside it is refused with exit code `4`:

```text
jccs: error: '/etc' is outside the project root '/home/user/my-project'.
```

`jccs --clean` resets the local state; see [Cleaning](../guides/cleaning.md).

## File discovery

**JCCS** lists the files of the project in one of two ways:

- **In a git work tree:** the files git knows or does not ignore, as `git ls-files --cached --others --exclude-standard`
  prints them. A file listed in `.gitignore` is not part of the project.
- **Elsewhere, or with `use_gitignore = false`:** a walk of the directory tree that never follows symbolic links.

`.git/`, `.JCCS/` and the cache directory are always skipped, and the `exclude` globs of the configuration (or
`--exclude`) remove files last. When git is missing or fails, **JCCS** falls back to the walk.

Files larger than `max_file_size` bytes, or that cannot be read, are not loaded: each one gets a `jccs/file-skipped`
item instead of being silently ignored.

## The whole project in memory

Every discovered file is read and analysed, even when you name only some files on the command line. A rule such as
`C-A4` needs to know whether other files use a function, so the rules always see the whole project.

What you select narrows the **analysed files**, the only files that receive findings:

| Selection                         | Effect on the analysed files                      |
|-----------------------------------|---------------------------------------------------|
| Positional paths                  | Only files under these paths                      |
| `include` globs, `--include`      | Only files matching a glob                        |
| `--changed-only <git-ref>`        | Only files changed since the ref                  |
| `--changed-lines <git-ref>`       | The same files; only changed lines get findings   |
| `--stdin` with `--stdin-filename` | Only the buffer, read in place of the file        |

A file that is excluded (`exclude`, `.gitignore`) is gone from the project. A file that is not analysed stays in the
project and still informs the other files.

## The result cache

Since 2.1.0, **JCCS** stores the result of each analysed file in `.JCCS/cache/`: its diagnostics, and the facts other
files need from it. The next run reuses a stored result when nothing that could change it has changed: the file
itself, the facts of the other files it relies on, the type names of the project, the rule settings and **JCCS**
itself. Any doubt means the file is analysed again.

Because a rule can depend on other files, a stored result is tied to more than the file's own content. A file that
calls `add` is analysed again when the prototype of `add` changes in a header. A new `typedef` name changes how every
file is parsed, so every file is analysed again.

A result from the cache is the same as a fresh one, so the cache changes the time of a run, never its findings or
exit code. Under `--ci` it is off unless `--cache` names a directory, so a pipeline does not depend on what an earlier
job left behind. [Speed up checks with the cache](../guides/caching.md) covers the settings.

## Languages and file kinds

Since 3.0.0, **JCCS** checks languages. Each language has a **frontend**, the part that turns its files into what the
rules read, and one or more [rulesets](#rules-and-checks). Every file gets one language and one **file kind** from its
name, when it is read:

| Language | File kind                | Files                                         | Read as                      |
|----------|--------------------------|-----------------------------------------------|------------------------------|
| `c`      | `c` (`c:source`)         | `*.c`                                         | Text, tokens, tree, facts    |
| `c`      | `h` (`c:header`)         | `*.h`                                         | Text, tokens, tree, facts    |
| `make`   | `make` (`make:makefile`) | `Makefile`, `makefile`, `GNUmakefile`, `*.mk` | Text only                    |
| -        | `other`                  | Every other file                              | Text only, for project rules |

A rule checks the files of its own language: the Makefile rules are in the `make` ruleset, apart from the C rules,
even when they share a code such as `C-G1`. A file of a language whose ruleset is not selected gets no rule of that
language; [Select rules](../guides/selecting-rules.md#makefiles) shows it for Makefiles.

The frontend also decides whether `--fix` may apply a safe fix to a file: it checks that the fixed file means the same
thing. The Make frontend reads logical lines, recipes and comments, so a fix of a Makefile may change its line endings
or blank lines, never a line that make reads; see [Safe fixes](safe-fixes.md).

Other languages come from **addons**: installed packages that bring frontends, rulesets, rules and fixers. An addon
runs only in the projects that enable it in `[addons] enable`, so installing one never changes the result of another
project. **JCCS** reads the configuration in two steps: first `[jccs]` and `[addons]`, to load the enabled addons,
then the whole file, now that it knows their languages, rulesets and `[addon:<name>]` settings. `[jccs] languages`
keeps only some languages, and `[files]` gives a language to files whose name does not tell it. See
[Use addons](../guides/addons.md).

## Analysis without a compiler

**JCCS** reads C as written: it does not run the preprocessor, does not expand macros, does not read included system
headers and parses both branches of an `#if`. Each `.c` and `.h` file becomes four models, each built from the
previous one:

- **Decoded text:** UTF-8, with lines and their ends. An invalid file is still analysed and gets a `jccs/encoding`
  finding; a finding that quotes its text shows each invalid byte as `\xe9`.
- **Tokens:** a lossless stream, comments and whitespace included.
- **Syntax tree:** error-tolerant. A region the parser cannot read becomes an error region, reported once per file as
  `jccs/syntax-error`; checks that need the tree skip that region.
- **Facts:** functions, prototypes, variables, typedefs, calls and includes, indexed across the project.

Typedef names are collected from every file before any file is parsed, so a type declared in one header is known in
every source file. A type from a header outside the project is known only if its name ends in `_t` or is a standard
name. Makefiles and other files are read as text only.

## Rules and checks

A **rule** matches one item of a published guide, such as rule `C-L3` of the **Epitech C Coding Style**, or an
extension. Rules are grouped in **rulesets**, one per guide: `epitech` (the default), `linux` and `gnu` for C. Each
run uses one ruleset per language, chosen by `[rulesets]` or `--ruleset`. Each rule is an `.ini` file made of one or
more **checks**; a check names a built-in detection routine and its parameters, so
`C-L3:binary_operator` is one check of rule `C-L3`.

The active rules are the stable rules of the selected rulesets, plus what `[rules] enable` adds, minus what
`[rules] disable` removes. `--only`
replaces this selection for one run. Custom rules from `.JCCS/rules/` are loaded with the built-in ones and follow the
same format. `jccs rule --list` prints the rules of your version, grouped by ruleset and category, and whether each is
active (`on`):

```text
jccs:epitech / advanced (c)
  C-A1    constant_pointers              info   stable     on   Constant pointers
  C-A3    line_break_at_end_of_file      info   stable     on   Line break at the end of file
...
```

Each check runs on the analysed files of the kinds it targets, one file after the other. A check that crashes
produces one `jccs/internal-error` item on the file it crashed on and stops for the rest of the run; the other checks
still run. A file whose language frontend crashes gets one `jccs/analysis-error` item and no
check; the other files are still checked. Results are sorted by path, line, column and rule, and duplicates are
removed, so two runs on the same input give the same report.

## Findings and the exit code

Each result carries a severity (`info`, `minor`, `major`, `fatal`) and a detection kind. A result from an automatic
check is a **finding**; a result that needs a human decision is a **review item** and never fails the run by default.

**JCCS** counts the findings at or above the `fail_on` threshold, then picks the exit code:

| Exit code | When                                                   |
|----------:|--------------------------------------------------------|
| `1`       | A check crashed, whatever the findings                 |
| `5`       | The run reached its `--timeout` budget (since 3.6.0)   |
| `84`      | More counted findings than `max_errors`                |
| `0`       | Counted findings within `max_errors`                   |

The last line of the text output gives the reason, for example `3 finding(s) >= minor exceeded max_errors 0`.

Since 2.1.0, once the exit code is decided, the results below `--min-severity` (default `minor`) are left out of the
output and the reports, and only counted in the summary. A result that counts toward failure is never left out, so
hiding never changes the exit code.

## See also

- [Findings and review items](findings-and-review-items.md): severities, detection kinds and what counts
- [Safe fixes](safe-fixes.md): what `--fix` changes and how it checks its own work
- [Selecting rules](../guides/selecting-rules.md): enable, disable and restrict rules
- [Caching](../guides/caching.md): when results are reused and how to turn the cache off
- [Use addons](../guides/addons.md): check other languages with addons
- [`jccs check`](../reference/cli/check.md): every flag of the command
