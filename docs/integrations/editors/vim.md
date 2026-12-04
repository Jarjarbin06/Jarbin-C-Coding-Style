# Show findings in Vim and Neovim

[Documentation](../../README.md) › Integrations › [Editors](README.md) › Vim and Neovim

Run `jccs check` with `:make` in **Vim** or **Neovim** and move between its findings with the quickfix list, for the
whole project or for the current file.

## Contents

- [Before you start](#before-you-start)
- [Set up Vim](#set-up-vim)
- [Run a check](#run-a-check)
- [Move between findings](#move-between-findings)
- [Variants](#variants)
- [Set up Neovim](#set-up-neovim)
- [Check the result](#check-the-result)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## Before you start

- `jccs` works in a terminal: `jccs info` prints the version. See [Installation](../../getting-started/installation.md).
- **Vim** 8.2 or later, or **Neovim**.
- **Vim** runs from the **project root**: the folder that holds `.git` or `.JCCS/`. Start it there, or run `:cd` to
  it. `:pwd` prints the current folder. The reported paths are relative to the project root.

## Set up Vim

A compiler file tells `:make` which command to run (`makeprg`) and how to read its output (`errorformat`).

1. Create the folder of your compiler files:

   ```bash
   mkdir -p ~/.vim/compiler
   ```

2. Create `~/.vim/compiler/jccs.vim` with this content:

   ```text
   " Vim compiler file for jccs
   if exists("current_compiler")
     finish
   endif
   let current_compiler = "jccs"

   CompilerSet makeprg=jccs\ check\ --ci\ --no-log
   CompilerSet errorformat=%f:%l:%c:\ %m,%-G%.%#
   ```

3. Select the compiler for C files: add these lines to `~/.vimrc`.

   ```text
   filetype plugin on
   autocmd FileType c,cpp compiler jccs
   ```

4. Restart **Vim**, open a C file, and check the setting:

   ```text
   :set makeprg?
   ```

   **Vim** prints `makeprg=jccs check --ci --no-log`.

What each part does:

- **`makeprg`:** the command `:make` runs. A backslash escapes each space.
- **`%f:%l:%c:\ %m`:** reads the path, line, column and the rest of the line, severity and rule code included.
- **`%-G%.%#`:** drops every other line, so the summary does not fill the list.
- **`c,cpp`:** depending on its version and settings, **Vim** gives `.h` files the type `c` or `cpp`.

To use the compiler in one session only, skip step 3 and run `:compiler jccs`.

## Run a check

| Command    | Checks                                                  |
|------------|---------------------------------------------------------|
| `:make`    | The whole project, then jumps to the first finding      |
| `:make %`  | The current file (`%`), then jumps to the first finding |
| `:make! %` | The current file, without jumping                       |

Arguments after `:make` are added to `makeprg`. `:make` checks the files on disk: save with `:w` first, or use
[Check unsaved changes](#check-unsaved-changes).

## Move between findings

| Command      | Effect                                       |
|--------------|----------------------------------------------|
| `:copen`     | Opens the quickfix window with every finding |
| `:cwindow`   | Opens it only when there are findings        |
| `:cnext`     | Goes to the next finding                     |
| `:cprevious` | Goes to the previous finding                 |
| `:cc <n>`    | Goes to finding number `<n>`                 |
| `:cclose`    | Closes the quickfix window                   |

In the quickfix window, move to a line and press <kbd>Enter</kbd> to open the file at the line and column of the
finding. The window looks like this:

```text
src/add.c|12 col 16| minor [C-L3:binary_operator] operator '+' must have one space on both sides
src/add.c|13 col 20| minor [C-L3:binary_operator] operator '*' must have one space on both sides
src/add.c|14 col 5| minor [C-L6:after_declarations] 0 blank line(s) after the declarations (expected 1)
src/add.c|14 col 18| minor [C-G7] trailing space(s)
```

## Variants

### Show review items

Pass the flag to `:make`:

```text
:make --min-severity info %
```

To list them on every run, add `\ --min-severity\ info` at the end of the `makeprg` line of the compiler file.

### Reuse the cache

`--ci` turns the result cache off. On a large project, add the cache of your terminal runs to the `makeprg` line:

```text
CompilerSet makeprg=jccs\ check\ --ci\ --no-log\ --cache\ .JCCS/cache
```

The directory is relative to the current folder: keep **Vim** at the project root.

### Check unsaved changes

This command sends the buffer to `jccs check --stdin` and fills the quickfix list, without saving. Add it to
`~/.vimrc`:

```text
function! JccsBuffer() abort
  let l:command = 'jccs check --ci --no-log --stdin --stdin-filename ' . shellescape(expand('%'))
  call setqflist([], ' ', {'title': l:command, 'efm': '%f:%l:%c: %m,%-G%.%#',
        \ 'lines': systemlist(l:command, getline(1, '$'))})
  cwindow
endfunction
command! JccsBuffer call JccsBuffer()
```

Run `:JccsBuffer` in a C file. The `efm` value has no backslash before the space: it is a string, not a `:set`
argument.

### Check on save

Add this line to `~/.vimrc` to check each C file when you write it:

```text
autocmd BufWritePost *.c,*.h let s:window = win_getid() | silent make! % | redraw! | cwindow | call win_gotoid(s:window)
```

The quickfix window opens when the file has findings, and the cursor stays in your file.

### Bind a key

Add this line to `~/.vimrc` to check the current file with <kbd>F5</kbd>:

```text
nnoremap <silent> <F5> :make! %<CR>:cwindow<CR>
```

### Set it per project

To use the settings in one project only, without the compiler file:

1. Add this line to `~/.vimrc`. `secure` stops a project file from running shell commands:

   ```text
   set exrc secure
   ```

2. Create `.exrc` at the project root:

   ```text
   set makeprg=jccs\ check\ --ci\ --no-log
   set errorformat=%f:%l:%c:\ %m,%-G%.%#
   ```

3. Start **Vim** from the project root. It reads `.exrc` from the current folder at startup.

An `.exrc` in the repository is a review item of rule `C-O1`. To keep it local, list it in `.git/info/exclude`.

## Set up Neovim

**Neovim** reads the same compiler file and the same commands.

1. Create `~/.config/nvim/compiler/jccs.vim` with the content of [Set up Vim](#set-up-vim), step 2.
2. Select it for C files. In `~/.config/nvim/init.vim`, add the line of step 3. In `~/.config/nvim/init.lua`, add:

   ```text
   vim.api.nvim_create_autocmd("FileType", {
     pattern = { "c", "cpp" },
     command = "compiler jccs",
   })
   ```

3. Run `:make`, `:copen` and `:cnext` as in **Vim**.

Without a compiler file, set the options directly in `init.lua`. In **Lua**, the value is a string: no backslash
before the spaces.

```text
vim.opt.makeprg = "jccs check --ci --no-log"
vim.opt.errorformat = "%f:%l:%c: %m,%-G%.%#"
```

For a project setting, **Neovim** reads `.exrc` or `.nvim.lua` at the project root when `exrc` is on
(`vim.o.exrc = true`). It asks you to trust the file the first time.

## Check the result

1. Open `src/add.c` from the project root.
2. Run `:make %`, then `:copen`.
3. The quickfix window lists the findings of the file, one per line, as in
   [Move between findings](#move-between-findings).
4. Press <kbd>Enter</kbd> on a line: the cursor moves to the line and column of the finding.

## Troubleshooting

### make reports no makefile

```text
make: *** No targets specified and no makefile found.  Stop.
```

**Cause:** the compiler is not selected for the buffer, so `makeprg` is still `make`.

**Fix:** run `:compiler jccs`, then check that `~/.vimrc` has `filetype plugin on` and the `autocmd FileType` line.

### jccs is not found

```text
/bin/bash: line 1: jccs: command not found
```

**Cause:** **gVim** or **Neovim** started from the desktop menu does not read your shell startup file, so its
`PATH` can lack `~/.local/bin`.

**Fix:** use the absolute path that `command -v jccs` prints in `makeprg`:

```text
CompilerSet makeprg=/home/user/.local/bin/jccs\ check\ --ci\ --no-log
```

### The swap file is a finding

```text
src/.add.c.swp:1:1: major [C-O1:temporary] temporary file 'src/.add.c.swp' in the repository
```

**Cause:** **Vim** writes its swap file next to the file you edit, inside the repository, and **JCCS** checks it.

**Fix:** list swap files in `.git/info/exclude` (or in `.gitignore`), so **JCCS** skips them:

```bash
echo '*.swp' >> .git/info/exclude
```

### The quickfix list is empty

**Cause:** the file has no finding, or its diagnostics are below `minor` and hidden. Run `:!jccs check --ci --no-log %`
to see the summary: `Findings: 0`, or `Hidden: <n> below minor`.

**Fix:** to list the review items too, run `:make --min-severity info %`.

### A finding opens an empty buffer

**Cause:** the current folder of **Vim** is not the project root. The reported paths are relative to the root, so
**Vim** looks for `src/add.c` in the wrong folder.

**Fix:** move to the project root, then run `:make` again:

```text
:cd /home/user/project
```

## See also

- [Editors](README.md): the line format, flags and common problems of every editor setup
- [Caching](../../guides/caching.md): what `--cache` reuses
- [Reviewing](../../guides/reviewing.md): what to do with the review items
- [`jccs check` reference](../../reference/cli/check.md): every flag of the command
