# 33: Portable archive

Code:    scripts/build_archive.py, sources/integrations/update/installers.py, sources/utils/build_info.py,
         sources/setup/doctor.py, sources/constants.py, sources/ui/children.py, sources/engine/pool.py,
         .claude/skills/release/SKILL.md, devs/RELEASING.md
Plans:   12-distribution-and-maintenance.md (DIST-05, section 6, section 8), 26-check-speed.md, 32-team-adoption.md
Checked: 2026-12-21
Status:  implemented
Version: 3.8.0
Prefix:  ARCH-

A third way to install JCCS beside PyPI and a checkout: `jccs-<version>-linux-x86_64.tar.gz` on each GitHub release,
a folder that runs without any Python on the machine, as fast as the fastest Python install. It replaces the
single-binary design of plan 12 (DIST-05, PyInstaller), never built.

## 1. Purpose and scope

In scope: the content of the archive, how it is built and tested, its place in the release procedure, `jccs update`,
`jccs doctor` and `info --build` for it, and the user documentation. Every feature of JCCS except the addons MUST work
from the archive as from a PyPI install: every subcommand (`check` with every flag, `--fix`, `-i`, `--rollback`,
`watch`, `rule`, `info`, `update`, `test` and its self-test, `history`, `explain`, `stats`, `score`, `doctor`, `init`,
`prompt`, `ui`, the shell completion), the result cache, the process pool and the global directory (ARCH-08). Linux x86_64 only (platform decision). Out of
scope: addons inside the archive (section 7), macOS and Windows, a single-file executable (section 2.3).

## 2. Measurements (2026-12-21) and choice

Workloads: a check of the generated C project of 400 files (`scripts/bench_fix.py --generate 400`) with `-p 1` and
`-p 4`, and `--fix --unsafe-fixes` on 100 files; median of 5 runs (3 for the fix); same digests of the diagnostics and
of the fixed files everywhere. Bytecode cached (`compileall`) for every interpreter.

| Build                                   | `--version` | check `-p 1` | check `-p 4` | fix    | Size          |
|-----------------------------------------|-------------|--------------|--------------|--------|---------------|
| CPython 3.12.16, interpreted            | 0.053 s     | 1.32 s       | 1.14 s       | 3.36 s | -             |
| CPython 3.13.17, interpreted            | 0.043 s     | 1.12 s       | 1.02 s       | 3.17 s | -             |
| CPython 3.14.9, interpreted             | 0.056 s     | 1.20 s       | 1.02 s       | 3.15 s | -             |
| CPython 3.15.1, interpreted             | 0.051 s     | 1.17 s       | 0.98 s       | 3.05 s | -             |
| Nuitka 4.4.4 standalone, CPython 3.15.1 | 0.060 s     | 1.52 s       | 1.24 s       | 4.14 s | 155 MB        |
| Nuitka 4.4.4 onefile, CPython 3.12.16   | 0.37 s      | 1.80 s       | 1.46 s       | 4.09 s | 42 MB, 1 file |

### 2.1 Choice: an embedded interpreter, not a compiler (ARCH-01)

- Compiled by Nuitka, JCCS is about 25 % slower than interpreted with cached bytecode, and the compile takes 12 to
  16 minutes per release. The first measurement that favoured Nuitka was wrong: the shell of the machine sets
  `PYTHONDONTWRITEBYTECODE`, so the interpreted runs parsed every module again at each start.
- The archive therefore holds a relocatable CPython (python-build-standalone, the interpreter `uv python install`
  uses), JCCS and its dependencies installed in it, and the bytecode of every module compiled at build time.
- CPython 3.15 is the fastest interpreter measured: about 12 % faster than 3.12 on the check, 9 % on the fix. The
  archive embeds the newest CPython release that the JarTest suite passes on; the PyPI package keeps
  `requires-python >= 3.12`.

### 2.2 Nuitka kept as a known path (ARCH-02)

The compiled build works (self-test 267/267, same results, `jccs ui` starts) once two code paths know they run
compiled: `sources/utils/build_info.py:compiled_binary` (the global `__compiled__`), used by
`sources/ui/children.py:child_command` (the binary takes jccs arguments, not `-I -c`) and
`sources/engine/pool.py:start_forkserver` (no forkserver: the checks of `jccs ui` run serial). These changes stay:
they cost nothing and keep the option open. The archive does not use Nuitka while it is slower.

### 2.3 No single file (ARCH-03)

A single executable that runs without extracting itself is not possible with today's tools for JCCS: the onefile
mode of Nuitka and PyInstaller extract a folder at each start (0.3 s), and a static `libpython` is not available in
python-build-standalone (Nuitka 2.7 release notes, python-build-standalone issue 73). A folder in an archive, like a
C program shipped with its libraries, is the form.

## 3. Content and layout

```text
jccs-3.8.0-linux-x86_64/
  bin/jccs                 launcher (POSIX sh): runs ../python/bin/python3 -I -m sources.application with "$@"
  python/                  python-build-standalone CPython (install_only build), bytecode compiled
    lib/python3.X/site-packages/   jarbin-c-coding-style[ui] and its dependencies, bytecode compiled
  LICENSE, README.md, CHANGELOG.md, VERSION
  install.sh               optional: links bin/jccs into ~/.local/bin (no root), prints how to add it to PATH
```

- The launcher resolves its own directory (`readlink -f "$0"`), so the folder can move and be linked from anywhere.
- `-I` keeps the user's `PYTHONPATH`, user site and current directory out, as `bin/jccs` of a checkout does.
- `sources/build_info.json` is written with source `archive`, the commit of the tag and the version.
- The `[ui]` extra is included (plan 12 open question 3 settled: `jccs ui` works from the archive).
- Expected size: the interpreter (about 100 MB unpacked) plus JCCS; to be measured, and stripped of `test/`,
  `idlelib`, `tkinter` and `ensurepip` of the standard library.

## 4. Build and test (ARCH-04)

- `scripts/build_archive.py --python 3.15 --out dist/` (run from the tag, clean tree):
  1. `uv python install` into a temporary directory, copy of the interpreter into the archive folder;
  2. `python -m pip install --no-compile <the built wheel of dist/>[ui]` with that interpreter (offline from the
     wheel and the pinned dependencies);
  3. removal of the unused standard library parts; `python -m compileall -q -j 0` over the whole folder;
  4. `build_info.json` with source `archive`; the launcher and `install.sh`;
  5. `tar --owner=0 --group=0 -czf jccs-<version>-linux-x86_64.tar.gz` and its `.sha256`.
- Tests of the built archive (ARCH-08), in a clean `HOME` and project directory, with `PATH` holding only the system
  tools and `PYTHONPATH` empty:
  1. the whole JarTest suite (`python -m tests`, every group but the addon suites and the UI visual group) run by the
     embedded interpreter on the installed package, so the archive's CPython passes what CI passes on 3.12;
  2. `bin/jccs test` (the self-test, every case) and `bin/jccs doctor --offline` with no failure;
  3. a feature matrix through `bin/jccs`, one line per subcommand of `ROOT_COMMAND` (`check`, `watch` (one run),
     `rule`, `info` (`--build` gives `source: archive`), `update --check` against a local fake release, `test`,
     `history`, `explain`, `stats`, `score`, `doctor`, `init` in a scratch project, `prompt`, `ui` started in a
     pseudo-terminal and quit with `q`, `--completion bash`), each checked for its exit code and a key line of its
     output; the matrix is a JarTest group (`tests/JT/ARCHIVE/`) that takes the command to run as a parameter, so the
     same group also runs against `bin/jccs` of a checkout;
  4. a check and a `--fix --diff` of a generated project with `-p 1` and `-p 4`, with the digests of the same runs
     from the wheel;
  5. `jccs update` and `--rollback` between two archives built from the same tree with two versions.
- `make archive` builds and runs tests 2 to 4; the release row J15c runs all five.

## 5. Release procedure (ARCH-05)

New rows of `.claude/skills/release/SKILL.md` and `devs/RELEASING.md`, after J15 (the wheel exists) and before J19
(the GitHub release):

| Row  | Command                                                                                     | Input | Description                                  |
|------|---------------------------------------------------------------------------------------------|-------|----------------------------------------------|
| J15b | `rm -rf dist/archive && uv run python scripts/build_archive.py --python 3.15 --out dist/`   | none  | Build the archive from the tag and the wheel |
| J15c | the five tests of section 4 on `dist/jccs-<version>-linux-x86_64.tar.gz`                    | none  | Everything but addons works, same results    |

J19 attaches `dist/jccs-<version>-linux-x86_64.tar.gz` and its `.sha256` to the GitHub release with the wheel and
the sdist. PyPI, the checkout, the GitHub Action and the pre-commit hooks are unchanged.

## 6. `jccs update`, `jccs doctor`, `info --build` (ARCH-06)

- `RELEASE_SOURCES` gains `archive`; `info --build` prints `source: archive`.
- `detect_install` returns `METHOD_ARCHIVE` with the archive folder as location (the parent of `bin/`).
- `jccs update` for an archive: the asset `jccs-<version>-linux-x86_64.tar.gz` of the release, verified against its
  `.sha256`, unpacked next to the current folder, then the folder is swapped atomically (rename), the old one kept in
  `$XDG_STATE_HOME/jccs/backups/` for `--rollback`. `asset_name` gains the archive name; the binary names of plan 12
  stay for older releases. Refused when the folder is not writable (exit 4 with the manual command).
- `jccs doctor`: `install.method` reports the archive; `install.launchers` accepts the launcher of the archive (it is
  a shell script, not a Python launcher) and warns when another `jccs` comes first on `PATH`.
- A test builds a fake archive layout and checks the detection, the update swap and the rollback.

## 7. Addons (ARCH-07, deferred)

The archive holds no addon in 3.8.0: `jccs addons` lists none, and `[addons] enable` stops with exit 4 (the error of a
missing addon) and a hint to install JCCS with pipx and inject the addon (`sources/addons/install.py:install_command`). Later, either the official addons are installed into the archive at build time (a second archive
`jccs-<version>-linux-x86_64-full.tar.gz`), or `jccs addons --install <name>` runs the embedded pip into the archive.
Decided with user feedback.

## 8. Documentation

- `docs/getting-started/installation.md`: a section "Install from the archive" (download, `tar -xzf`, `install.sh`
  or a link in `PATH`, check with `jccs info --build`), and a table of the three methods with who each one is for.
- `docs/guides/updating.md`: `jccs update` and `--rollback` for an archive.
- `docs/troubleshooting.md`: the launcher not on `PATH`, another `jccs` first on `PATH`, addons not available.
- `devs/docs/scripts.md` (`build_archive.py`), `devs/docs/repository.md` (`make archive`), `devs/docs/bin.md`
  (the launcher), plan 12 section 6 and DIST-05 marked superseded by this plan.
- `docs/getting-started/installation.md`: `uv tool install --compile-bytecode jarbin-c-coding-style`, since uv does
  not compile the bytecode of a tool by default; with `PYTHONDONTWRITEBYTECODE` set, every run then parses every
  module again (section 2.1).

## 9. Decisions

| ID        | Topic        | Decision                                                                                          | Status      |
|-----------|--------------|---------------------------------------------------------------------------------------------------|-------------|
| `ARCH-01` | Runtime      | Embedded python-build-standalone CPython, newest version the suite passes on; bytecode compiled   | implemented |
| `ARCH-02` | Nuitka       | Not used while slower; `compiled_binary` paths kept                                               | implemented |
| `ARCH-03` | Form         | A folder in `jccs-<version>-linux-x86_64.tar.gz` with `.sha256`; no single file                   | implemented |
| `ARCH-04` | Build        | `scripts/build_archive.py` from the tag and the wheel; `make archive` with tests 2 to 4           | implemented |
| `ARCH-05` | Release      | Rows J15b and J15c; J19 attaches the archive                                                      | implemented |
| `ARCH-06` | Update       | `archive` source and install method; asset verified by SHA-256, atomic folder swap, rollback      | implemented |
| `ARCH-07` | Addons       | None in 3.8.0; a full archive or an embedded installer later, after feedback                      | deferred    |
| `ARCH-08` | Parity       | Everything but addons works from the archive; suite, self-test and feature matrix gate the release | implemented |

## 10. Invariants and limits

INVARIANT: the archive gives the same diagnostics and fixed files as the wheel of the same version (section 4, test 4).
INVARIANT: the archive runs with an empty `PATH` entry for Python and an empty `PYTHONPATH` (`-I`, embedded runtime).
INVARIANT: every subcommand and flag works from the archive, addons aside: the JarTest suite, the self-test and the
           feature matrix pass on it before it is published (ARCH-08).
LIMIT:     Linux x86_64 with glibc only (python-build-standalone `gnu` build); musl (Alpine) needs another build.
LIMIT:     the archive is larger than the wheel by the size of the interpreter.
LIMIT:     no addon in the archive (ARCH-07).

## 11. Open questions

None. Settled: the archive build runs the whole JarTest suite with the embedded interpreter before packing (section 4,
ARCH-08), so embedding a newer CPython than CI tests is safe.
