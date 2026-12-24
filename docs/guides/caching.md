# Speed up checks with the cache

[Documentation](../README.md) › Guides › Caching

Since 2.1.0, `jccs check` keeps the results of each file and reuses them while nothing that affects the file changes.
This page shows how the cache works on your machine, how to control it, and how to use it in CI.

## Contents

- [Before you start](#before-you-start)
- [What the cache stores](#what-the-cache-stores)
- [See the cache at work](#see-the-cache-at-work)
- [Turn the cache off](#turn-the-cache-off)
- [Move the cache](#move-the-cache)
- [Use the cache in CI](#use-the-cache-in-ci)
- [Key the CI cache](#key-the-ci-cache)
- [What makes a file analysed again](#what-makes-a-file-analysed-again)
- [Read-only or damaged cache](#read-only-or-damaged-cache)
- [How much time it saves](#how-much-time-it-saves)
- [Run on several cores](#run-on-several-cores)
- [See also](#see-also)

## Before you start

- **JCCS** 2.1.0 or later runs in your project: `jccs info` prints the version.
- Nothing to set up: on your machine, the cache is on by default.

## What the cache stores

The cache is one **SQLite** file, `.JCCS/cache/cache.sqlite`, at the project root. For each analysed file, it keeps
the diagnostics of the file, its inline suppression directives, and the facts other files need from it (functions,
prototypes, typedefs, calls, includes). It stores no copy of your sources.

| Run                             | Reads the cache | Writes the cache       |
|---------------------------------|-----------------|------------------------|
| `jccs check`                    | Yes             | Yes                    |
| `jccs check --ci`               | No              | No                     |
| `jccs check --ci --cache <dir>` | Yes             | Yes                    |
| `jccs check --no-cache`         | No              | No                     |
| `jccs check --stdin`            | Yes             | No                     |
| `jccs check --fix`              | Yes             | Yes, after fixing      |
| `jccs check --fix --diff`       | Yes             | No                     |
| `jccs format`                   | Yes             | Yes, before formatting |
| `jccs format --check`, `--diff` | Yes             | Yes                    |
| `jccs format --stdin`           | Yes             | No                     |

- **Same results:** a run served from the cache gives the same diagnostics, fingerprints and exit code as a run
  without it. Only the time changes.
- **Local state:** `.JCCS/.gitignore` lists `cache/`, so the cache is never committed. The cache directory is never
  analysed.
- **Bounded size:** the oldest entries are removed when the cache grows, so it never needs cleaning. The entries of
  the last run are always kept: since 3.9.0, a project with many findings no longer loses half of its cache on each
  run.
- **After a fix:** `--fix` checks its own work without the cache on disk, then stores the final result. The next
  `jccs check` is served from the cache. The fix journal is not affected. Since 3.7.0, the passes of a fix keep a
  cache of their own in memory, so each pass analyses again only the files it changed and the files that depend on
  them.
- **Format:** since 3.10.0, `jccs format` runs the check of `jccs check`, with the same cache, then formats. The
  cache keeps the files as they were before the format, so the next check analyses the formatted files again. On a
  formatted project, `jccs format` costs one check served from the cache.

## See the cache at work

Run the check twice with `-V` (`--verbose`):

```bash
jccs check -V
jccs check -V
```

The first run analyses every file and fills the cache. The second one reads every file from it. The trace on standard
error shows the difference:

```text
jccs: info: cache: 0/3 file(s) from cache (/home/user/project/.JCCS/cache)
...
jccs: info: cache: 3/3 file(s) from cache (/home/user/project/.JCCS/cache)
```

`3/3` means three of the three analysed files came from the cache. Change one file and run again: the line becomes
`2/3`.

## Turn the cache off

For one run, add `--no-cache`. **JCCS** analyses every file, and neither reads nor writes the cache:

```bash
jccs check --no-cache
```

For the whole project, set `cache = false` in the `[jccs]` section of `.JCCS/jccs.ini`:

```ini
[jccs]
cache = false
```

The trace then says `jccs: info: cache: off`. `--cache <dir>` still turns the cache on for one run. `--cache` and
`--no-cache` together stop with exit code `2`.

## Move the cache

Set `cache_dir` in `[jccs]`. A relative path starts from the project root; an absolute path is accepted:

```ini
[jccs]
cache_dir = build/jccs-cache
```

For one run, `--cache <dir>` names the directory instead. Unlike `cache_dir`, its relative path starts from the
current directory:

```bash
jccs check --cache "$HOME/.cache/jccs/project"
```

`jccs --paths` and `jccs info --config-path` print the directory in use on their `cache:` line, or
`cache: disabled` when `cache = false`:

```text
...
fix_journal: /home/user/project/.JCCS/fix-journal
cache: /home/user/project/build/jccs-cache
```

> [!NOTE]
> `.JCCS/.gitignore` covers `.JCCS/cache/` only. Add a `cache_dir` outside `.JCCS/` to your own `.gitignore`.

## Use the cache in CI

Under `--ci`, the cache is off: every pipeline analyses every file. To use one, name its directory with `--cache`,
which is the only way to turn the cache on under `--ci`:

```bash
jccs check --ci --cache .JCCS/cache --report json:jccs.json
```

Then let the CI service keep that directory between pipelines. The integration pages give the job configuration:
[GitHub Actions](../integrations/ci-github.md#cache-results-between-runs),
[GitLab CI](../integrations/ci-gitlab.md#cache-results-between-pipelines) and
[Other CI](../integrations/ci-other.md#cache-results-between-jobs).

With `--ci --cache`, the `json` and `html` reports of a cold run and a warm run are not byte-identical:
`summary.files.cache_hits` counts the files read from the cache. Every other field, and the exit code, stay the same.

> [!WARNING]
> A cache from an untrusted source can hide findings. Save it only from protected branches, and never restore one
> written by a pull request from a fork. See [CI trust model](../integrations/ci-trust.md#restore-the-cache-from-trusted-runs).

## Key the CI cache

Since 3.8.0, `jccs info --cache-key` prints the key to store the cache under: 32 hexadecimal characters.

```bash
jccs info --cache-key
```

The output looks like this:

```text
9a6b827eee9926c316c599cc3fd2b154
```

The key is a hash of the **JCCS** version, the engine, the name and version of each enabled addon, and the project
configuration: `.JCCS/jccs.ini` and the custom rules folder. The same inputs give the same key on every machine and in
every folder. When one of them changes, the key changes, and the CI service starts from an empty cache instead of one
**JCCS** would clear anyway.

`--json` gives the key in a JSON object, and `--plain` gives one `cache_key=<key>` line:

```bash
jccs info --cache-key --json
```

```json
{
  "schema_version": 3,
  "cache_key": "9a6b827eee9926c316c599cc3fd2b154"
}
```

The cache does not depend on the path of the project: a project copied or checked out to another directory is
served from its cache. Run the check twice in one folder, copy the folder, and the copy reads every file from the cache:

```bash
jccs check -V src
cp -r . ../project-copy
cd ../project-copy
jccs check -V src
```

The trace of the copy says:

```text
jccs: info: cache: 3/3 file(s) from cache (/home/user/project-copy/.JCCS/cache)
```

## What makes a file analysed again

A file is analysed again, instead of read from the cache, when one of these changes:

- **The file:** its content, or its path inside the project (a renamed file). Since 3.8.0, the path of the project
  itself does not count.
- **What it relies on in other files:** a prototype or definition of a name it uses, a header it includes (directly
  or through another header), or which files use the functions and variables it defines.
- **Type names:** a `typedef` name added to or removed from any file. Every file is analysed again, since type names
  change how all files are read.
- **The settings:** the active rules, their arguments and severities, `[override:<glob>]` sections, the content of
  custom rule files, and `max_file_size`.
- **JCCS itself:** a new version or any change to the installed **JCCS**. The whole cache is then cleared.
- **The language of the file:** the language **JCCS** reads it as (C or Make), or a new version of the analysis of
  that language.

The first run after an update to 3.0.0 analyses every file once: the cache format changed and the old cache is
cleared. The runs after it use the cache again.

Other settings, such as `fail_on`, `max_errors` or `--min-severity`, apply after the analysis: they reuse the cache.
The directory checks of rule `C-O4` are never cached; they are fast and run every time.

The cache keeps one result per file. Switching between two rule selections, such as a run with `--only` and a full
run, analyses the files again each time.

To see which files were analysed again, and why, set
[`JCCS_DEBUG_CACHE=1`](../reference/environment-variables.md#debugging):

```bash
JCCS_DEBUG_CACHE=1 jccs check
```

```text
jccs: cache: miss src/extra.c: no entry
jccs: cache: miss src/main.c: entry of another key
jccs: cache: 1 of 3 files served, 2 missed
jccs: cache: 0 rows pruned on save
```

## Read-only or damaged cache

The cache never stops a run, and never adds a warning or an error. When it cannot be used, **JCCS** analyses the files
and the `-V` trace says why:

| Situation                                | Trace                                                                                                         |
|------------------------------------------|---------------------------------------------------------------------------------------------------------------|
| Directory not writable                   | `cache: 2/3 file(s) from cache (<dir>; read only; the cache is not writable: results are read but not saved)` |
| Damaged file                             | `cache: 0/3 file(s) from cache (<dir>; the corrupted cache was recreated (file is not a database))`           |
| Locked by another run for more than 1 s  | `cache: unusable (cannot open the cache: database is locked), every file analysed`                            |
| The path is a file, not a directory      | `cache: unusable (cannot create the cache directory: file exists), every file analysed`                       |
| `--no-cache`, `cache = false`, or `--ci` | `cache: off`                                                                                                  |

To start from an empty cache, delete the directory. The next run fills it again:

```bash
rm -rf .JCCS/cache
```

## How much time it saves

The gain grows with the number of files that do not change between two runs. As an indication, one measurement on a
project of 300 small `.c` files and one header, with the default rules:

| Run                           | Time   |
|-------------------------------|-------:|
| `--no-cache`                  | 0.60 s |
| Cold cache (first run)        | 0.69 s |
| Warm cache, nothing changed   | 0.34 s |
| Warm cache, one file changed  | 0.36 s |
| Warm cache, a `typedef` added | 0.73 s |

A cold run costs a little more than `--no-cache`, because it writes the cache. Adding or removing a `typedef` name
makes every file analysed again. To measure your own project, compare `jccs check --super-verbose` with and without
`--no-cache`: the trace adds the time of each phase (`jccs: debug: phase analyze: 71.4 ms`).

Before a check that may last 10 seconds or more, `jccs check` prints an estimate on stderr; files in the cache count as
fast in it. See [Check may take a while](../troubleshooting.md#check-may-take-a-while).

## Run on several cores

Since 3.3.0, `jccs check` and `jccs watch` check the files in several worker processes. The
[`--parallel`](../reference/cli/check.md#--parallel) flag (`-p`) sets how many:

| Value                 | Workers                                                     |
|-----------------------|-------------------------------------------------------------|
| No flag, or `auto`    | One per CPU the process may use; one process for small runs |
| `1`                   | One process: the files are checked one after the other      |
| `<n>`                 | `<n>` workers, even for a small run or above the CPU count  |

- **Small runs:** with `auto`, a run forecast under 2 seconds, or with fewer than 50 files of a checked language, runs
  in one process. Starting the workers would cost more than it saves.
- **Same results:** the diagnostics, their order, the fingerprints, the reports and the exit code do not depend on the
  number of workers. Only the time changes.
- **With the cache:** only the files that are not in the cache go to the workers.
- **`--stdin`:** the buffer is always checked in one process.
- **Memory:** since 3.9.2, each worker counts against the memory budget (`[jccs] max_memory`, `--max-memory`), and
  **JCCS** starts fewer workers than asked when the budget cannot hold them. Without a budget, it keeps the workers
  under about 1 GB. See [Limit the memory of a check](configuration.md#limit-the-memory-of-a-check).
- **`--fix`:** since 3.7.0, the files of each fix pass are fixed in the same workers, with the same rule for small
  runs. `jccs ui` fixes in one process. See [Apply the fixes](fixing.md#apply-the-fixes).

The `-V` trace and the run log in `.JCCS/logs/` give the number of workers used:

```bash
jccs check -V -p 4
```

```text
...
jccs: info: cache: 0/6 file(s) from cache (/home/user/project/.JCCS/cache)
jccs: info: workers: 4
jccs: info: outcome: 0 finding(s) >= minor within max_errors 0
```

Without `-p`, the same six files give `workers: 1`: the run is small.

To compare timings between runs or machines, check in one process:

```bash
jccs check -p 1
```

`--parallel 0` or a value that is not a number stops with exit code `2`:

```text
jccs: error: Invalid value '0' for <n> of '--parallel': expected a number >= 1 or auto
```

## See also

- [Configuration file](../reference/configuration-file.md#jccs): the `cache` and `cache_dir` keys
- [`jccs check`](../reference/cli/check.md#--cache): exact syntax of `--cache` and `--no-cache`
- [CI trust model](../integrations/ci-trust.md): why a cache from an untrusted run is a risk
- [Troubleshooting](../troubleshooting.md#results-look-out-of-date): when results look out of date
- [Cleaning](cleaning.md): remove the cache with `jccs --clean`
