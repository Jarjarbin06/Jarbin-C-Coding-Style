# Safe fixes

[Documentation](../README.md) › Concepts › Safe fixes

Why `jccs check --fix` changes only whitespace and layout, how it proves each change before writing it, and how the
fix journal lets you undo a run. Read it to know what `--fix` can and cannot do to your code.

## Contents

- [Only whitespace and layout](#only-whitespace-and-layout)
- [Layout fixes and jccs format](#layout-fixes-and-jccs-format)
- [How a fix is verified](#how-a-fix-is-verified)
- [Passes and conflicts](#passes-and-conflicts)
- [Writing the files](#writing-the-files)
- [The fix journal](#the-fix-journal)
- [Rollback](#rollback)
- [See also](#see-also)

## Only whitespace and layout

The guiding rule of `--fix` is that a fix which might change what the program does, or surprise its author, is not
applied. `--fix` applies only **safe** fixes: they move or remove whitespace and line breaks, and nothing else. Typical
safe fixes:

- trailing spaces and blank lines at the start or end of a file;
- a missing final line break, `CRLF` line endings, tabs in indentation (or spaces, for `linux`), the indentation level
  of a line;
- spaces around operators, after commas and keywords, inside parentheses;
- the position of curly brackets, one statement per line, blank lines between functions and after declarations;
- a line ended by a backslash joined to the next one, `else` and `if` joined on one line, an operator moved to the
  start of the next line;
- a form feed put alone on its line, or removed from a function body (`gnu`).

Makefiles get safe fixes too: **JCCS** reads their logical lines, recipes and comments, so a fix may change the line
endings or blank lines of a Makefile, never a line that make reads.

A fix that adds or moves a line indents it as the ruleset does: 4 spaces per level for `epitech`, a tab for `linux`,
2 spaces with braces one level in for `gnu`.

Renaming an identifier, splitting a function or adding an include guard changes tokens, and some of them change
other files. These are never safe fixes: a rename and an include guard are unsafe fixes (below), and
the rest stay findings for you to fix. Manual review items are never fixed; a
heuristic review item is fixed only when its check declares a fix, like a finding: the indentation level of a line
(`C-L2`, `CGNU-L2`, `CLINUX-L1`) is one.
`jccs rule --show <rule>` prints `fix: <fixer>` next to each check that has a fix, safe or unsafe, and
`jccs rule --show <rule> --json` gives `"fix": "safe"`, `"unsafe"` or `"none"` for each check:

```bash
jccs rule --show C-F2
```

The output ends with these lines; `(unsafe)` marks an unsafe fix:

```text
Checks:
  snake_case  naming  minor  automatic  fix: rename_identifier (unsafe)
  verb  naming  info  heuristic
  meaning  manual_review  info  manual
```

Some checks have an **unsafe** fix (`fix = unsafe`): it changes tokens, like splitting `import os, sys` in two, or
inserts a documentation template for you to finish, like the function comment of `CGNU-F3`. `--fix` never applies it;
`jccs check --fix --unsafe-fixes` does. An unsafe fix skips the same-tokens check below but keeps the parse-error,
effect and new-finding checks, the journal and the rollback. A check with a safe fix may also have an unsafe fallback
for the cases the safe fix cannot handle: `--fix` leaves those cases alone, `--unsafe-fixes` applies the fallback, and
the JSON report lists it as unsafe. The safe fixes applied in the same run still pass the same-tokens check: a safe fix
that fails it is rejected, and the unsafe fixes of the file go on. A documentation template is checked more strictly by
its fixer: it is refused when anything but comments and layout would change. The code changes of the C rulesets prove
their own edit the same way before they are proposed: `f(void)` may only add `void`, a split declaration must declare
the same names with the same types and values, added or removed braces must leave the same syntax tree (an `else` that
would move to another `if` fails), a removed `extern` or cast may only remove those tokens, an include guard may only
add its three directives (and remove `#pragma once`), and a rename must change every use of the old name in each file it
edits and nothing else, to a name the file did not hold. Added `static` or `const` may only add those tokens, `true` and
`false` may only replace `1` and `0`, a moved export, declaration or comment may only move its own tokens, a hoisted
declaration must declare the same name with the same type and leave its initializer as an assignment, an `if` written
for a ternary, a logical operator or a chain of assignments must keep the tokens of every operand, a structure declared
apart from its variables must keep its words, tag and declarators, and a macro is read again after its fix:
the same name and parameters, its body only wrapped in parentheses or in `do { ... } while (0)`. A name that other files
of the project use is renamed in all of them at once, and only in a program: a name a library exports, or that a file
**JCCS** does not read may use, is never renamed ([Apply unsafe fixes](../guides/fixing.md#apply-unsafe-fixes)).

## Layout fixes and jccs format

Among the safe fixes, the **layout fixes** change nothing but whitespace and line breaks: their result has exactly the
same tokens, comments included. The only proof they may name is the one that re-indents the lines of a block comment.
Joining a line ended by a backslash is safe, but it removes a token under its own proof, so it is not a layout fix.

Since 3.10.0, [`jccs format`](../guides/formatting.md) applies the layout fixes only. It runs the check of the
project, keeps the findings of the checks that a layout fix clears, and fixes them in passes until a pass changes
nothing, the **fixpoint**. A second run then changes nothing. A run that still changes a file after 10 passes means
that two fixes undo each other: it is a bug of **JCCS**, reported with exit code `1`.

`jccs format` is not a pretty-printer. It changes only what a rule of the active ruleset reports, so two layouts that
no rule tells apart both stay as they are.

The layout fixes declared for every language also run on the files of addon languages: trailing spaces, the final
line break, line endings, leading and trailing blank lines, tabs in indentation and its rounding. In 3.10.0, no other
fixer of an addon is a layout fixer: the verifier of an addon language accepts token changes, such as other quotes or
a removed semicolon, that `jccs format` must never make.

## How a fix is verified

A fixer proposes edits; it never writes. Before anything reaches the disk, **JCCS** applies the edits of a file in
memory and checks the result:

```mermaid
flowchart TD
    A[Apply the fixes of a file in memory] --> B{Same tokens, whitespace aside?}
    B -- Yes --> C{No new parse errors, same functions?}
    C -- Yes --> D{Fewer findings for each fixed rule, no new finding that no fix clears?}
    D -- Yes --> E[Keep the new text]
    B -- No --> F[Retry the fixes by groups, down to one fix]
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
  A fix that names a proof may change a little more, and only that: re-indenting the lines of a block comment changes
  its text but not the program, so the `C-L2` fix of a tab inside a comment is checked with that proof. Joining a
  line ended by a backslash (`C-G6`, `C-H3`) removes the backslash token, and its proof checks that nothing else
  changed: a joined `#define F\` then `(x)` stays the function-like `#define F(x)`.
  Writing the GNU escape `\e` of a string as `\x1B` (`language_extensions`) changes the spelling of the string, so its
  proof decodes every string and character constant: each must hold the same values (`"\eA"` becomes `"\033A"`,
  since `"\x1BA"` would be another character).
  An unsafe fix proves its own edit the same way before it is proposed: joining the pieces of a string
  (`CLINUX-F1`) or writing an assembly template one instruction per string (`CLINUX-G5`) must keep the concatenated
  value of the pieces, so `"\x1" "F"` is never joined into `"\x1F"`.
- **Syntax health:** the parser finds no more unreadable regions than before, and the number of functions is the same.
- **Effect:** each rule that received a fix reports fewer findings in that file (its review items with a fix count too).
- **No new finding:** every rule of the ruleset runs on the fixed file, and no rule may get a finding that no fix can
  clear. A blank line that would push a function past the 20 lines of `C-F4` is refused; a new finding that another
  fix of the run clears is fine, and the next pass fixes it.

The check is done, not trusted: a fixer with a bug cannot change the meaning of your code, because its output is
refused. A refused fix becomes a `jccs/fix-rejected` item with the reason; it never counts toward failure.

## Passes and conflicts

One fix can make another possible, or reveal a finding that the first state hid. **JCCS** re-runs
the analysis after each pass and fixes again, until nothing changes or a fixed pass limit is reached. Since 3.7.0, a
pass analyses again only the files that changed and the files that depend on them, as a
[cached run](../guides/caching.md#what-makes-a-file-analysed-again) does; the result is the same as a full analysis.

Two fixes can touch the same characters, or insert text at the same place. **JCCS** keeps one in a fixed priority
order and drops the other whole, never half of it. If its finding is still there, the dropped fix comes back in the
next pass. The order is fixed, so two runs on the same files give the same result.

`--diff` runs the same passes and verification, then prints the unified diff of the result instead of writing it.

Since 2.2.0, `--fix --interactive` asks before each fix, one file at a time. Only a fix that passes the verification
alone is asked. The accepted fixes of a file are applied and verified together, then the file is analysed again, and
the new fixes are asked; a fix you refused is never asked again. The new-finding check runs with the fixes of the
run: with `--unsafe-fixes`, a new finding that an unsafe fix clears is accepted. See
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

| Path            | Content                                                                                                               |
|-----------------|-----------------------------------------------------------------------------------------------------------------------|
| `originals/`    | A copy of each file before the fix, at its project path                                                               |
| `manifest.json` | Per file: path, SHA-256 before and after, rules applied; the files of each fix of several files; the **JCCS** version |

The manifest of the fix of [First fix](../getting-started/first-fix.md) starts like this:

```json
{
  "schema_version": 2,
  "generated_by": "jccs 3.10.0",
  "created": "2026-12-22T08:35:00.494386Z",
  "files": [
    {
      "path": "src/add.c",
      "sha256_before": "ff895842a4b4cc28852a1eab6e4b7848f2932dd44cad7a72d8645314632c3750",
      "sha256_after": "2dc191a4e0599e766f3bac7595e6cbbc81608dd4724dc80c3765a222ef94e97b",
      "rules": [
        "jccs:epitech/layout_inside_a_function_scope/spaces"
      ]
    },
...
```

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

The files of a fix that edited several files, such as a rename of a name of a header, are restored all or none: when
one of them is kept, the others are kept too, so a rollback never leaves a half-renamed project:

```text
kept include/tools.h (kept with src/main.c, edited by the same fix)
kept src/main.c (modified since the fix)
kept src/tools.c (kept with src/main.c, edited by the same fix)
jccs: rollback of 20261213T212710Z-0d9fdc: 0 restored, 0 already original, 3 kept
```

The run exits with code `4` when a file is kept, and `0` when every file is restored or already original. Running
the same rollback twice is harmless: the second run reports the files as already original.

## See also

- [Fixing](../guides/fixing.md): fix a project step by step
- [Formatting](../guides/formatting.md): apply the layout fixes only, with `jccs format`
- [`--fix`](../reference/cli/check.md#--fix): the flag and its companions `--diff`, `--no-backup`, `--rollback`
- [Findings and review items](findings-and-review-items.md): what review items are, and which ones can be fixed
- [How JCCS works](how-jccs-works.md): the analysis that every pass repeats
