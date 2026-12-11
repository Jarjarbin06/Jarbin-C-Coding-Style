# Primitives and fixers

[Documentation](../README.md) › [Addon authors](README.md) › Primitives and fixers

Write the code behind the rules of an addon: primitives, which find problems and are named by `kind =` in rule
files, and fixers, which turn a finding into edits and are named by `fix.kind =`. The examples come from
`jccs_sample/primitives.py` and `jccs_sample/fixers.py` of the sample addon.

## Contents

- [How rules use them](#how-rules-use-them)
- [Built-in primitives on an addon language](#built-in-primitives-on-an-addon-language)
- [Write a primitive](#write-a-primitive)
- [Read the project](#read-the-project)
- [Return findings](#return-findings)
- [Take parameters](#take-parameters)
- [Write a fixer](#write-a-fixer)
- [Qualified names](#qualified-names)
- [When a primitive or fixer fails](#when-a-primitive-or-fixer-fails)
- [See also](#see-also)

## How rules use them

A rule file of the addon names the primitive and the fixer of each check with the addon prefix:

```ini
[check:case]
kind = sample:keyword_case
message = {code}: keyword '{name}' must be written '{expected}'
fix = safe
fix.kind = sample:lowercase_keyword
```

For each check, **JCCS** binds the parameters, gives the primitive the files the rule applies to, turns each finding
into a diagnostic with the `message` of the check, and, under `jccs check --fix`, asks the fixer for edits. The
manifest lists the instances:

```python
# Every primitive of the addon (the manifest `primitives` reference).
PRIMITIVES: tuple[Primitive, ...] = (KeywordCase(), StatementCount())

# Every fixer of the addon (the manifest `fixers` reference).
FIXERS: tuple[Fixer, ...] = (LowercaseKeyword(),)
```

## Built-in primitives on an addon language

Write a primitive only when no built-in one fits. The text and repository primitives of **JCCS** work on every
language, and five more work on every language whose frontend provides the layer they need. The rules of the addon
name them without a prefix, and their kinds through the [vocabulary](frontend.md#vocabulary) of the language:

| Primitive       | Needs                                           | On an addon language                                                                               |
|-----------------|-------------------------------------------------|----------------------------------------------------------------------------------------------------|
| `text_regex`    | `TEXT`                                          | Unchanged: patterns on bytes, text or lines                                                        |
| `line_metric`   | `TEXT`                                          | Unchanged                                                                                          |
| `path_pattern`  | `REPOSITORY`                                    | Unchanged                                                                                          |
| `manual_review` | `TEXT` on `target = file`, else `SYNTAX`        | `target` is `file` or a node kind of the vocabulary (`function_definition`, `class_definition`...) |
| `token_forbid`  | `TOKENS`                                        | `kinds` are token kinds of the vocabulary; comments and strings skipped unless `kinds` names them  |
| `naming`        | `REPOSITORY` on `path_component`, else `SYNTAX` | `identifier` checks the classes `function` and `parameter`, from the common node kinds             |
| `node_metric`   | `SYNTAX`                                        | `target` is a node kind or `file`; `measure` is `lines`, `count:<node kind>`, `body_lines`...      |
| `node_forbid`   | `SYNTAX`                                        | `node` and `pattern.*` name node kinds; `pattern.fields` reads the `fields` of the nodes           |

The sample addon uses three of them. `SMP-S2` forbids semicolons with the common token kind `punctuator`, which the
sample vocabulary maps to its `symbol` tokens, and `SMP-N1` checks file names and asks a reviewer about them:

```ini
[check:semicolon]
kind = token_forbid
kinds = punctuator
values = ;
message = {code}: remove the semicolon; a statement ends at the end of its line
```

```ini
[check:snake_case]
kind = naming
target = path_component
case.file = [a-z0-9_]+
case.directory = [a-z0-9_]+
message = {code}: {class} name '{name}' is not in lower snake_case

[check:meaning]
kind = manual_review
target = file
detection = manual
severity = info
question = Does the name of {name} say what the file holds?
```

```text
Mixed.smp:1:1: minor [SMP-N1:snake_case] file name 'Mixed' is not in lower snake_case
Mixed.smp:2:12: minor [SMP-S2] remove the semicolon; a statement ends at the end of its line
Mixed.smp:3:8: minor [SMP-S2] remove the semicolon; a statement ends at the end of its line
Mixed.smp:1:1: info [SMP-N1:meaning] Does the name of Mixed.smp say what the file holds? (to review)
```

- A `detection = manual` check always uses `manual_review`, whatever the language.
- A check whose primitive needs a layer the frontend does not provide is refused when the rule loads. The sample has
  no syntax tree:

  ```text
  jccs: error: /home/user/project/.JCCS/rules/style/keywords.ini:11: Language sample provides TOKENS only; jccs:node_metric needs SYNTAX.
  ```

- With a syntax tree, a node gives its name through a `name` attribute, or a `name` or `name_token` field (a string
  or a token). `where.context` on a node matches the kinds of its ancestors that the vocabulary lists in `contexts`.
- The other built-in primitives (`spacing`, `indentation`, `brace_placement`...) read C only.

## Write a primitive

Subclass `jccs_api.primitives.Primitive`, declare it with class attributes, and yield findings from `run`:

```python
class KeywordCase(Primitive):
    kind = "keyword_case"
    layer = Layer.TOKENS
    languages = ("sample",)
    data_keys = frozenset({"expected"})
    default_message = "{code}: keyword '{name}' is written '{expected}'"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        view: Any = project_view(run)
        for source in run.files:
            unit: Any = view.unit(source.path)
            if not isinstance(unit, SampleUnit):
                continue
            for token in unit.tokens:
                if token.kind == KEYWORD_KIND and token.text != token.text.lower():
                    yield token_finding(source.path, token, value=token.text, data={"expected": token.text.lower()})
```

| Attribute         | Default                     | Meaning                                                         |
|-------------------|-----------------------------|-----------------------------------------------------------------|
| `kind`            | required                    | Bare snake_case name; rule files write `<addon>:<kind>`         |
| `layer`           | required                    | Highest [layer](frontend.md#layers) the primitive reads         |
| `languages`       | `()`                        | Languages whose rules may use it; `("*",)` for every language   |
| `parameters`      | `()`                        | `ArgumentSpec`s of the check keys it accepts                    |
| `targets`         | `()`                        | Accepted `target` values, the first is the default; empty: none |
| `where_keys`      | empty                       | Accepted `where.*` keys, without the `where.` prefix            |
| `data_keys`       | empty                       | Keys of `Finding.data` usable as message placeholders           |
| `default_message` | `"{code}: style violation"` | Message when the check sets none                                |

- **`languages`:** empty means every language for a `REPOSITORY` or `TEXT` primitive, and `c` only above. Always
  set it in an addon. A rule of another language that names the primitive is refused when it loads.
- **`validate(parameters, check)`:** override it to refuse a combination of parameters; raise `ValueError` with a
  message for the rule author.
- **Stateless:** one instance serves every check of its kind. `run` has no I/O, no global state, and changes nothing
  in the project.

## Read the project

`run` receives a `CheckRun`:

| Attribute    | Meaning                                                                          |
|--------------|----------------------------------------------------------------------------------|
| `files`      | Files to check, already filtered by `applies_to`, include, exclude and overrides |
| `parameters` | Bound values of the check keys, `@argument` references resolved                  |
| `selection`  | `target` and `where.*` of the check                                              |
| `check`      | The check definition                                                             |
| `rule`       | The rule definition                                                              |
| `project`    | The project, read through `project_view(run)` only                               |

`project_view(run)` returns a read-only `ProjectView`:

| Member                   | Returns                                                                        |
|--------------------------|--------------------------------------------------------------------------------|
| `root`                   | The project root                                                               |
| `files(language, kinds)` | Files of the project, optionally of one language or of some qualified kinds    |
| `unit(path)`             | The unit of a file from the frontend of its language, or `None`                |
| `index(language)`        | The cross-file index of a language (`link` of its frontend), or `None`         |
| `settings(addon)`        | Typed values of the `[addon:<name>]` section; empty when the section is absent |

The `StatementCount` primitive of the sample reads a setting of the project:

```python
def run(self, run: CheckRun) -> Iterator[Finding]:
    view: Any = project_view(run)
    limit: int = statement_limit(view.settings(ADDON.name))
    for source in run.files:
        unit: Any = view.unit(source.path)
        if not isinstance(unit, SampleUnit):
            continue
        lines: tuple[int, ...] = statements(unit.tokens)
        if len(lines) > limit:
            yield Finding(source.path, lines[limit], 1, value=len(lines), limit=limit)
```

> [!IMPORTANT]
> Read the project through `project_view(run)`, never through `run.project`, `run.units()` or `run.token_selected()`:
> those are the internal C context of **JCCS** and are not part of the API.

## Return findings

A `Finding` locates a problem; **JCCS** turns it into a diagnostic with the code, severity and message of the rule.

| Field                    | Meaning                                                                 |
|--------------------------|-------------------------------------------------------------------------|
| `path`, `line`, `column` | Where the problem is: relative path, 1-based line and column            |
| `end_line`, `end_column` | End of the span, optional                                               |
| `name`                   | Name of the item, for `{name}`                                          |
| `value`                  | Measured or found value, for `{value}`                                  |
| `limit`                  | Limit that was exceeded, for `{limit}`                                  |
| `data`                   | Extra values, usable as placeholders when their keys are in `data_keys` |
| `node_key`               | Identity of the node, for checks that report once per node              |
| `review`                 | Whether a human must review the finding                                 |
| `message`                | A message already rendered, which replaces the one of the check         |

Two helpers fill the position from a token or a node: `token_finding(path, token, **values)` and
`node_finding(path, node, **values)`. Both set `name` to the text of the token or the name of the node, unless you
give one. The message of the check can use `{code}`, `{check}`, `{path}`, `{line}`, `{column}`, `{name}`, `{value}`,
`{limit}`, the `data_keys` and the arguments of the rule.

## Take parameters

Each key of a `[check:<id>]` section that is not one of the keys of
[`[check:<id>]`](../reference/rule-file-format.md#checkid) (`kind`, `message`, `fix`, `target`, `where.*`, ...) is a
parameter of the primitive. Declare the accepted keys in `parameters`, with `jccs_api.primitives.ArgumentSpec`:

| Field         | Meaning                                                       |
|---------------|---------------------------------------------------------------|
| `name`        | Key of the check                                              |
| `type`        | An `ArgumentType`: `int`, `float`, `bool`, `str`, `enum`, ... |
| `default`     | Value when the check does not set the key                     |
| `minimum`     | Smallest accepted number                                      |
| `maximum`     | Largest accepted number                                       |
| `choices`     | Accepted values of an `enum`                                  |
| `item_type`   | Type of the items of a `list`                                 |
| `description` | One line for the rule author                                  |
| `required`    | Whether the check must set the key                            |

**JCCS** checks the values when the rule loads, with the same messages as for the built-in primitives, and hands
them to `run` in `run.parameters`. A value written `@<argument>` takes the effective value of an argument of the rule,
so that users can tune it in `[rule:<id>]`. The sample primitives take no parameter; `line_metric` in
[Rule file format](../reference/rule-file-format.md#primitives) shows typical ones.

## Write a fixer

Subclass `jccs_api.fixers.Fixer`, and return edits from `propose`:

```python
class LowercaseKeyword(Fixer):
    kind = "lowercase_keyword"
    description = "Write the keyword in lower case."
    languages = ("sample",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        location = context.diagnostic.location
        for token in tokenize(context.source.text):
            if token.line == location.line and token.column == location.column and token.kind == KEYWORD_KIND:
                return (Edit(token.offset, token.offset + len(token.text), token.text.lower()),) if token.text != token.text.lower() else ()
        return ()
```

| Member        | Meaning                                                                                   |
|---------------|-------------------------------------------------------------------------------------------|
| `kind`        | Bare snake_case name; rule files write `fix.kind = <addon>:<kind>`                        |
| `description` | What the fix does, shown in reports and diffs                                             |
| `languages`   | Languages it fixes (`("*",)`: every language); empty: the languages of the addon          |
| `propose`     | Returns the edits that resolve `context.diagnostic`; an empty tuple when it cannot fix it |

The `FixContext` holds the `source` file, the `diagnostic` (its `location` gives `line` and `column`), and the
`parameters` of the check. Its `unit` is the C unit, `None` for the files of an addon language: analyse
`context.source.text` again, as the sample does with `tokenize`.

An `Edit(start, end, replacement)` replaces the characters from `start` to `end` of the decoded text; `start == end`
inserts. A fixer never writes a file:

- `jccs check --fix` applies the edits of the safe fixes, then runs the [verifier](frontend.md#verify-the-fixes) of
  the frontend on the result. A fix the verifier refuses is not written.
- The fixes are applied in passes until nothing changes. A fix must be idempotent: once applied, the next pass
  proposes nothing for the same place.
- The rule declares whether its fix is `safe` or `unsafe`; the fixer does not.
- A check whose `fix.kind` names a fixer that does not fix the language of the rule is refused when the rule loads:

  ```text
  jccs: error: /home/user/project/.JCCS/rules/style/keywords.ini:14: Fixer sample:lowercase_keyword does not support language c.
  hint: Languages it supports: sample.
  ```

- The text fixers of **JCCS** (`strip_trailing_whitespace`, `ensure_final_newline`...) fix every language; the layout
  fixers (`fix_spacing`, `place_braces`...) fix C only. A safe fix of an addon language is written only when the
  frontend has a [verifier](frontend.md#verify-the-fixes).

## Qualified names

**JCCS** registers the primitives and fixers of an addon under the name of the addon: the primitive `keyword_case` of
the addon `sample` is `sample:keyword_case`. Rule files always write the qualified name, in the addon and in the
custom rules of a project:

```ini
[check:case]
kind = sample:keyword_case
```

A custom rule of a project can use the primitives and fixers of an addon the project enables. A bare name is refused,
with the qualified name in the hint:

```text
jccs: error: /home/user/project/.JCCS/rules/style/no_print.ini:13: Unknown primitive 'keyword_case'.
hint: Did you mean 'sample:keyword_case'?
```

A rule of another language than the ones in `languages` is refused too:

```text
jccs: error: /home/user/project/.JCCS/rules/style/no_print.ini:13: Primitive sample:keyword_case does not support language c.
hint: Languages it supports: sample.
```

## When a primitive or fixer fails

- **At load:** `primitives` or `fixers` that does not name a sequence of instances with snake_case kinds, or a kind
  declared twice, makes the addon fail to load. `jccs addons --check <name>` reports it.
- **During the analysis:** an exception in the frontend gives `jccs/analysis-error` on the file instead: see
  [When a frontend raises](frontend.md#when-a-frontend-raises).
- **During a check:** an exception in `run` is isolated. The run continues, the check gets a `fatal`
  `jccs/internal-error` diagnostic on the file that names the addon, its version and the `issues` URL of the
  manifest, and `jccs check` exits with `1`:

  ```text
  a.smp:1:1: fatal [jccs/internal-error] check 'sample:sample/style/keyword_case:case' (addon jccs-sample 0.1.0) crashed: RuntimeError: boom; report it at https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues
  ```

- **For a configuration value:** check it in the `validate_settings` function of the manifest and raise an
  [addon error](writing-an-addon.md#define-errors) with a code, such as `SampleSettingsError` for an invalid
  `max_statements`. The run then stops when the configuration loads, before any primitive runs.

`jccs_api.testing.check_primitives` and `check_fixers` check the declarations, the determinism and the idempotence:
see [Test an addon](testing.md#check-the-contract).

## See also

- [Frontend](frontend.md): the units the primitives read and the verifier of the fixes
- [Rule file format](../reference/rule-file-format.md): the checks, messages and fixes of a rule file
- [Test an addon](testing.md): check the primitives and fixers on the rule examples
- [`jccs_api.primitives`](../reference/api/primitives.md): the generated reference of the primitive interface
- [`jccs_api.fixers`](../reference/api/fixers.md): the generated reference of the fixer interface
