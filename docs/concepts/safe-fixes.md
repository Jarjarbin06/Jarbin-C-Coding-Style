# Safe fixes

[Documentation](../README.md) › Concepts › Safe fixes

Why `jccs check --fix` changes only whitespace and layout, how it proves each change before writing it, and how the
fix journal lets you undo a run. Read it to know what `--fix` can and cannot do to your code.

## Contents

- [Only whitespace and layout](#only-whitespace-and-layout)
- [How a fix is verified](#how-a-fix-is-verified)
- [Passes and conflicts](#passes-and-conflicts)
- [Writing the files](#writing-the-files)
- [The fix journal](#the-fix-journal)
- [Rollback](#rollback)
- [See also](#see-also)

## Only whitespace and layout

The guiding rule of `--fix` is that a fix which might change what the program does, or surprise its author, is not
applied. Every fixer of **JCCS** is **safe**: it moves or removes whitespace and line breaks, and nothing else. Typical
safe fixes:

- trailing spaces and blank lines at the start or end of a file;
- a missing final line break, `CRLF` line endings, tabs in indentation;
- spaces around operators, after commas and keywords;
- the position of curly brackets, blank lines between functions and after declarations.

Renaming an identifier, splitting a function or adding an include guard changes tokens, and some of them change
other files. These need a person, so they stay findings for you to fix. Review items are never fixed.
`jccs rule --show <rule>` prints `fix: <kind>` next to each check that has a fix.

Some addon checks have an **unsafe** fix (`fix = unsafe`): it changes tokens, like splitting `import os, sys` in two.
`--fix` never applies it; `jccs check --fix --unsafe-fixes` does. An unsafe fix skips the same-tokens check below but
keeps the parse-error and effect checks, the journal and the rollback.

## How a fix is verified

A fixer proposes edits; it never writes. Before anything reaches the disk, **JCCS** applies the edits of a file in
memory and checks the result:

```mermaid
flowchart TD
    A[Apply the fixes of a file in memory] --> B{Same tokens, whitespace aside?}
    B -- Yes --> C{No new parse errors, same functions?}
    C -- Yes --> D{Fewer findings for each fixed rule?}
    D -- Yes --> E[Keep the new text]
    B -- No --> F[Retry fix by fix]
    C -- No --> F
    D -- No --> F
    F --> G[Keep the fixes that pass, report jccs/fix-rejected for the others]
    classDef step fill:#1f6feb,color:#ffffff,stroke:#1f6feb
    classDef ok fill:#1a7f37,color:#ffffff,stroke:#1a7f37
    classDef review fill:#9a6700,color:#ffffff,stroke:#9a6700
    class A,B,C,D,F step
    class E ok
    class G review
```

- **Same tokens:** the significant token stream before and after is identical. Comments count as tokens, and inside a
  directive the space between a macro name and its `(` counts too, since `#define F(x)` and `#define F (x)` differ.
- **Syntax health:** the parser finds no more unreadable regions than before, and the number of functions is the same.
- **Effect:** each rule that received a fix reports fewer findings in that file.

The check is done, not trusted: a fixer with a bug cannot change the meaning of your code, because its output is
refused. A refused fix becomes a `jccs/fix-rejected` item with the reason; it never counts toward failure.

## Passes and conflicts

One fix can make another possible, or reveal a finding that the first state hid. **JCCS** re-runs
the analysis of the whole project after each pass and fixes again, until nothing changes or a fixed pass limit is
reached.

Two fixes can touch the same characters. **JCCS** keeps one in a fixed priority order and drops the other whole,
never half of it. If its finding is still there, the dropped fix comes back in the next pass. The order is fixed, so
two runs on the same files give the same result.

`--diff` runs the same passes and verification, then prints the unified diff of the result instead of writing it.

Since 2.2.0, `--fix --interactive` asks before each fix, one file at a time. Only a fix that passes the verification
alone is asked. The accepted fixes of a file are applied and verified together, then the file is analysed again, and
the new fixes are asked; a fix you refused is never asked again. See
[Confirm each fix](../guides/fixing.md#confirm-each-fix).

## Writing the files

Files are written only after every pass is done, and only when their content changed. With `--interactive`, they
are written when the questions end; after <kbd>Ctrl</kbd>+<kbd>C</kbd>, the files finished before are written and the
file being asked is left as it was. Each file is written to a
temporary file in the same directory, flushed to disk, then renamed over the original, so a crash never leaves half
a file. The file mode is kept.

**JCCS** refuses to write through a symbolic link, outside the project root, or to a file whose content changed since
it was read, for example by your editor during the run.

## The fix journal

Before the first file is replaced, `--fix` saves a **fix journal** in `.JCCS/fix-journal/<id>/`, where `<id>` is a
UTC timestamp and a short random suffix such as `20261203T143203Z-039414`:

| Path            | Content                                                                       |
|-----------------|-------------------------------------------------------------------------------|
| `originals/`    | A copy of each file before the fix, at its project path                       |
| `manifest.json` | Per file: path, SHA-256 before and after, rules applied; the **JCCS** version |

If the journal cannot be written, no file is rewritten. Each `--fix` run removes the oldest journals so that only the
most recent ones remain. `.JCCS/.gitignore` keeps the journals out of git.

> [!WARNING]
> `--no-backup` writes no fix journal: `jccs check --rollback` cannot undo the run. Use it only when git or another
> copy holds the original files.

## Rollback

`jccs check --rollback latest`, or `--rollback <id>`, restores the files of a journal. A file is restored only when
its current SHA-256 equals the "after" hash of the manifest, which proves you have not edited it since the fix. A file
edited since is kept and reported, so a rollback never destroys your later work:

```text
kept src/main.c (modified since the fix)
jccs: rollback of 20261203T143203Z-039414: 0 restored, 0 already original, 1 kept
```

The run exits with code `4` when a file is kept, and `0` when every file is restored or already original. Running
the same rollback twice is harmless: the second run reports the files as already original.

## See also

- [Fixing](../guides/fixing.md): fix a project step by step
- [`--fix`](../reference/cli/check.md#--fix): the flag and its companions `--diff`, `--no-backup`, `--rollback`
- [Findings and review items](findings-and-review-items.md): why review items are never fixed
- [How JCCS works](how-jccs-works.md): the analysis that every pass repeats
