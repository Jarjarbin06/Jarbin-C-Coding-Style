# Add a fixer

Code:    sources/fixers/, sources/fixers/names.py, sources/rules/sets/
Plans:   devs/plans/07-automatic-fixing.md, devs/plans/03-rule-system.md, devs/plans/21-extension-registries.md
Checked: 2026-12-12

Recipe for a new fix primitive: code that turns one diagnostic of a check into edits, used by `jccs check --fix`.

## 1. Steps

1. Subclass `sources/fixers/base.py:Fixer` in `sources/fixers/text.py` (line and file fixes) or
   `sources/fixers/layout.py` (token and tree fixes). Set `kind` (the `fix.kind` name) and `description`.
2. Implement `propose(self, context: FixContext) -> tuple[Edit, ...]`:
   - `context.diagnostic` is the finding to resolve (location, `data` with `value`/`limit`);
   - `context.source` and `context.unit` are the file (text and tokens/tree), `context.parameters` the check parameters;
   - `context.eol` is the dominant end of line, for inserted line breaks;
   - return `()` when the diagnostic cannot be fixed mechanically (a comment or a directive in the way).
   Helpers: `sources/fixers/base.py:set_gap_before`, `set_gap_after`, `delete_line`, `token_at`,
   `only_layout_between`.
3. Add the name to `sources/fixers/names.py:VANILLA_FIXER_NAMES` (with a comment naming the rule) and its languages to
   `sources/constants.py:VANILLA_FIXER_LANGUAGES` (`("*",)` for a fix on lines, `("c",)` when it reads the C tree), set
   the same `languages` on the class, and register an instance in `sources/fixers/registry.py:FIXERS`.
   `FIXER_NAME_REGISTRY` is built from `VANILLA_FIXER_NAMES` under the package `jccs`; keep `names.py` free of other
   imports, since the rule loader reads it (and refuses a `fix.kind` whose fixer does not accept the rule's language).
4. Declare it on the checks it fixes, in their `.ini`: `fix = safe` and `fix.kind = <name>` (or the qualified
   `jccs:<name>`). The loader refuses an unknown `fix.kind` with a suggestion, and `fix = safe` in a rule of a
   language whose frontend has no `Verifier` (`sources/rules/loader.py:RuleFileReader._read_checks`).
5. Make sure the bad examples of those rules contain the fixable case: running the examples also fixes them.
6. Add the row to the fixable checks table of `devs/plans/03-rule-system.md` (section 4.1).

A `safe` fixer MUST change only whitespace and line breaks: `sources/fixers/verify.py:whitespace_only` rejects any other
change, and the fix is reported as `jccs/fix-rejected`. `unsafe` fixes are modelled but not applied by `--fix`.

A new error class goes in the `sources/errors/` file of its kind (`devs/docs/sources/errors.md` §2). A module-level
constant used by more than one file goes in `sources/constants.py`, in the section of its domain; a constant used by
one file stays in that file.

## 2. Files touched

| File                                                   | Change                                                            |
|--------------------------------------------------------|-------------------------------------------------------------------|
| `sources/fixers/text.py` or `sources/fixers/layout.py` | The `Fixer` subclass, with its `languages`                        |
| `sources/fixers/names.py`                              | Name in `VANILLA_FIXER_NAMES`                                     |
| `sources/constants.py`                                 | Languages in `VANILLA_FIXER_LANGUAGES`                            |
| `sources/fixers/registry.py`                           | Import and entry in `FIXERS`                                      |
| `sources/rules/sets/<set>/<category>/<name>.ini`       | `fix` and `fix.kind` on the checks                                |
| `devs/plans/03-rule-system.md`                         | Row of section 4.1                 |

## 3. Tests

- `tests/JT/FIXERS/JT_FIXERS_JCCS_Fixers.py`: before/after text for the new fixer, the cases it must leave alone.
  `JT_fixers_registry` fails until `VANILLA_FIXER_NAMES`, `FIXERS` and the rules agree.
- `tests/JT/FIXERS/JT_FIXERS_JCCS_Registry.py`: `JT_fixer_names_registry` fails until the registry holds the new
  name, and `JT_fixer_languages_declared` until `VANILLA_FIXER_LANGUAGES` holds its languages.
- `tests/JT/ENGINE/JT_ENGINE_JCCS_Examples.py`: the rule examples reach a fixpoint with no rejected fix and fixing
  twice changes nothing.

```bash
uv run python -m tests.JT.FIXERS.JT_FIXERS_JCCS_Fixers
uv run python -m tests.JT.ENGINE.JT_ENGINE_JCCS_Examples
```

## 4. Done when

- `make tests` passes.
- `bin/jccs check --fix --diff` on a bad example shows only whitespace changes for the rule.
