# Add a rule

Code:    sources/rules/sets/, sources/rules/rulesets.py, sources/rules/loader.py, sources/rules/catalog.py,
         sources/rules/template.py, sources/configs/presets/
Plans:   devs/plans/03-rule-system.md, devs/plans/15-explanations.md, devs/plans/20-language-frontends.md,
         devs/plans/21-extension-registries.md, devs/plans/22-rulesets.md
Checked: 2026-12-10

Recipe for a built-in rule of a ruleset, and for a new ruleset (section 5). A rule is data: one `.ini` file using
existing primitives. When no primitive fits, add one first (`add-primitive.md`).

## 1. Steps

1. Pick the ruleset folder `sources/rules/sets/<set>/` (`epitech`, `linux`, `gnu`), a category folder inside it (for
   `epitech`, one per Epitech section, plus `extensions`) and a snake_case name. The `id` key of the file is
   `<category>/<name>`; the qualified rule ID is `jccs:<set>/<category>/<name>`, given by the folder the file is
   loaded from. It never changes once released.
2. Start from the skeleton, which lists every field with its documentation (it is written for custom rules: remove
   the comments that name `custom_prefix`). For a set of another language than C, pass the language as third
   argument (`render_rule_skeleton('global_scope', 'my_rule', 'make')`): `language`, `applies_to` and the example
   files follow it.

   ```bash
   .venv/bin/python -c "from sources.rules.template import render_rule_skeleton; print(render_rule_skeleton('global_scope', 'my_rule'), end='')" > sources/rules/sets/linux/global_scope/my_rule.ini
   ```

3. Fill `[rule]` (`schema = 4`, `id`, `title`, `summary`, `applies_to`, `severity`, `detection`, `status`) and the
   identity of the rule in its guide. `applies_to` names kinds of the language of the set only, or `other`
   (`c, h` for C, `make` for Make); the loader refuses the kinds of another language. `language` MAY stay empty:
   the rule takes the language of its set, and a different value is refused. Leave `requires` empty: a built-in rule
   needs nothing but JCCS. Then:
   - `epitech`: `[epitech]` (`ref`, the official code such as `C-G7`, used as display code and alias, and
     `version`); no `code` key;
   - another set: `[rule] code`, which MUST start with the `code_prefix` of the set (`CLINUX-G1`) and be unique for the
     language, and `[standard] ref`, the section of the guide (`3.1) Spaces`).
   The loader refuses a code without the prefix of its set (`sources/rules/catalog.py`, SET-07).
4. Write `[rule] rationale` (why the rule exists) and `[rule] advice` (how to fix a finding by hand). `jccs explain`
   prints them under `Why` and `Fix`, and the first sentence of the rationale is the `why:` line of
   `check --explain`. A built-in rule MUST follow these rules (plan 15 §11, checked by `JT_RULES_JCCS_Rationales`):
   - rationale: 1 to 4 sentences, at most 600 characters; first sentence (the lead) at most 100 characters;
   - advice: 1 or 2 sentences, at most 250 characters;
   - plain text: no backtick, no `**` or `__`, no URL, no line starting with `-` or `#`;
   - explains why, does not restate the `summary`;
   - no "you", "your", "simply", "just", no `!`;
   - no number equal to the default of an argument ("the limit", not "20 lines"), so the text stays true when a
     project changes it;
   - the reason in JCCS's own words, never a quotation of the guide.

   Both values MAY span continuation lines but stay one paragraph: the strict INI reader drops blank lines.
5. Write one `[check:<id>]` per sentence of the guide: `kind` names a primitive of
   `sources/rules/primitives/registry.py:PRIMITIVES` (bare, or qualified `jccs:<kind>`), the other keys are its
   parameters. The primitive MUST accept the language of the set (`Primitive.accepts_language`): a Make rule can
   only use `path_pattern`, `content_sniff`, `text_regex` and `line_metric`. User-tunable values are
   `[argument:<name>]` sections referenced as `@name`. Heuristic and manual checks report at `info` (RULE-18).
6. Declare a fix only when a fixer exists: `fix = safe` and `fix.kind = <name>` from
   `sources/fixers/names.py:VANILLA_FIXER_NAMES`. `fix = safe` is refused in a rule of a language without a fix
   verifier (Make).
7. Add examples: at least one `kind = good` and one `kind = bad` with `expect = <line>:<column>:<check>` lines. Code
   lines start with `|` (plan 03 §5.1); byte-exact files use `fixture = <file>` next to the `.ini`.
8. Validate the file:

   ```bash
   bin/jccs rule --validate sources/rules/sets/linux/global_scope/my_rule.ini
   ```

9. For `epitech`, add the rule to the coverage matrix of `devs/plans/03-rule-system.md` (section 4, and 4.1 when it
   is fixable).

The catalog picks up every `<category>/<name>.ini` of every set folder (`sources/rules/catalog.py:RuleCatalog.load`);
there is no list to edit. Shell completion lists the codes and qualified IDs from the same folders
(`sources/cli/completion.py:builtin_rule_details`, `builtin_rule_groups`, `builtin_explain_codes`), and
`scripts/generate_docs.py` writes the rule into `docs/reference/rules/<set>/<category>.md`.

## 2. Files touched

| File                                                    | Change                           |
|---------------------------------------------------------|----------------------------------|
| `sources/rules/sets/<set>/<category>/<name>.ini`        | The rule                         |
| `sources/rules/sets/<set>/<category>/fixtures/<file>`   | Byte-exact example files, if any |
| `docs/reference/rules/<set>/`                           | `make docs`                      |
| `devs/plans/03-rule-system.md`                          | Coverage matrix row (`epitech`)  |

## 3. Tests

The examples are the tests: `tests/JT/ENGINE/JT_ENGINE_JCCS_Examples.py:JT_builtin_rule_examples` runs every example
of every built-in rule, and fixes them when the rule declares a fix (`sources/engine/examples.py:run_example`). The
`linux` and `gnu` sets have their own groups, `JT_RULES_JCCS_Linux` and `JT_RULES_JCCS_Gnu` (identity, examples and
a sample project); a rule of those sets that changes the findings of the sample project updates its expectations.

`tests/JT/RULES/JT_RULES_JCCS_Rationales.py` checks the rationale, the advice and the schema of every built-in rule.

```bash
uv run python -m tests.JT.ENGINE.JT_ENGINE_JCCS_Examples
uv run python -m tests.JT.RULES.JT_RULES_JCCS_Rationales
uv run python -m tests.JT.RULES.JT_RULES_JCCS_Linux
bin/jccs test --filter 'selftest/rules/jccs:<set>/<category>/<name>'
```

A regression on a real project belongs in the sample project used for manual checks, not in `tests/`.

## 4. Done when

- `bin/jccs rule --validate <file>` reports the file as valid.
- `make docs` regenerated `docs/reference/rules/`, and `make tests` passes.
- `bin/jccs rule --show <code>` shows the rule, and `bin/jccs check --only <code>` reports it on a bad example, also
  when its set is not selected.
- `bin/jccs explain <code>` shows the rationale under `Why` and the advice under `Fix`.

## 5. Add a ruleset

A ruleset is a folder of `sources/rules/sets/`: `sources/rules/rulesets.py:builtin_rulesets` loads every folder that
does not start with `_` or `.` (`load_ruleset`, package `jccs`), so there is no list to edit.

1. Create `sources/rules/sets/<set>/ruleset.ini` (`RULESET_KEYS`): `[ruleset]` with `name` (equal to the folder),
   `language` (one of `sources/constants.py:VANILLA_LANGUAGES`, `c` or `make`), `title`, `summary`, `code_prefix`
   (unique among the sets of the language, ending with `-`), `default` (`false`: a language has one default set,
   `epitech` for C, `make` for Make), `silent` (the categories the guide says nothing about) and, for a default set
   that only makes sense with one set of another language, `follows = <language>=<set>` (`jccs:make` has
   `follows = c=epitech`); then `[standard]` with `name`, `version` and `url` of the guide.

   ```ini
   [ruleset]
   name = linux
   language = c
   title = Linux kernel coding style
   summary = The coding style of the Linux kernel: tabs of 8, 80 columns, K&R braces, short functions, plain naming.
   code_prefix = CLINUX-
   default = false
   silent =

   [standard]
   name = Linux kernel coding style
   version = Documentation/process/coding-style.rst
   url = https://www.kernel.org/doc/html/latest/process/coding-style.html
   ```

2. Add its rules with section 1, codes starting with `code_prefix`.
3. Add its preset, `sources/configs/presets/<set>.ini` (`[preset] schema = 2`, `[rulesets] <language> = <set>`), so
   that `jccs init --preset <set>` selects it (plan 22, SET-10). `JT_SETUP_JCCS_Presets:JT_builtin_presets_load`
   loads it.
4. Add a test group `tests/JT/RULES/JT_RULES_JCCS_<Set>.py` modelled on `JT_RULES_JCCS_Linux.py` (identity, examples,
   sample project), import it in `tests/JT/JT_RULES.py` and list it in `devs/docs/tests.md` §5.3. Update the
   expected sets and prefixes of `JT_RULES_JCCS_Rulesets:JT_builtin_set_files`.
5. Run `make docs`: the generator writes `docs/reference/rules/<set>/README.md` and one page per category, and lists
   the set in `docs/reference/rules/README.md`.

The rest follows the folder: `--ruleset <set>` and `[rulesets] <language> = <set>` accept it
(`sources/rules/rulesets.py:parse_ruleset_values`), `jccs rule --list-rulesets` lists it, and the completion
functions `sources/cli/completion.py:builtin_ruleset_rows` (after `--ruleset`) and `builtin_rule_details` (rule
flags, `-R`, `-S`, `explain`) offer its name and its rules in the next generated script. A new language needs more:
a frontend and its file kinds in `sources/languages/` (`devs/docs/sources/languages.md` §6), and its name in
`VANILLA_LANGUAGES`, which also adds its key to `[rulesets]` (`RULESETS_KEYS`).

| File                                              | Change                                 |
|---------------------------------------------------|----------------------------------------|
| `sources/rules/sets/<set>/ruleset.ini`            | The ruleset                            |
| `sources/rules/sets/<set>/<category>/<name>.ini`  | Its rules                              |
| `sources/configs/presets/<set>.ini`               | Its preset                             |
| `tests/JT/RULES/JT_RULES_JCCS_<Set>.py`           | Its test group                         |
| `tests/JT/RULES/JT_RULES_JCCS_Rulesets.py`        | Expected sets and prefixes             |
| `docs/reference/rules/<set>/`                     | `make docs`                            |
| `docs/guides/selecting-rules.md`                  | The table of rulesets of the language  |
