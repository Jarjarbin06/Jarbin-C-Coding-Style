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
- [Read the project from a fixer](#read-the-project-from-a-fixer)
- [Edit several files](#edit-several-files)
- [Convert the case of a name](#convert-the-case-of-a-name)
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

On a file `Mixed.smp` with semicolons, the review item shows with `--min-severity info`:

```bash
jccs check --min-severity info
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
  or a token). A `manual_review` question shows an unnamed node by its source text, such as `{a, b}` for
  `const {a, b} = x`, cut at 40 characters.
- `where.context` on a node matches the kinds of its ancestors that the vocabulary lists in `contexts`, and the
  contexts the unit gives (see [Positional contexts](frontend.md#positional-contexts)).
- Since 3.4.0, `manual_review`, `node_forbid` and `node_metric` also select nodes by a field
  (`where.field.<name>`) and by size (`where.min_lines`): see [`where.*` keys](../reference/rule-file-format.md#checkid).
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

A primitive that reports long words takes a limit and a list of words to ignore, and refuses a useless limit:

```python
class LongWord(Primitive):
    kind = "long_word"
    layer = Layer.TOKENS
    languages = ("sample",)
    parameters = (
        ArgumentSpec("max_length", ArgumentType.INT, default=12, minimum=1, description="Longest word allowed"),
        ArgumentSpec("ignore", ArgumentType.LIST, default=(), item_type=ArgumentType.STR, description="Words never reported"),
    )
    default_message = "{code}: word '{name}' is {value} characters long (max {limit})"

    def validate(self, parameters: Mapping[str, Any], check: Any) -> None:
        if parameters["max_length"] > 80:
            raise ValueError("max_length above 80 is never reached: a sample line holds 80 columns")

    def run(self, run: CheckRun) -> Iterator[Finding]:
        view: Any = project_view(run)
        limit: int = run.parameters["max_length"]
        for source in run.files:
            unit: Any = view.unit(source.path)
            if not isinstance(unit, SampleUnit):
                continue
            for token in unit.tokens:
                if token.kind == "word" and len(token.text) > limit and token.text not in run.parameters["ignore"]:
                    yield token_finding(source.path, token, value=len(token.text), limit=limit)
```

A rule sets the parameters as keys of its check:

```ini
[check:length]
kind = sample:long_word
max_length = 10
ignore = verylongwordhere
```

`max_length = 0` is refused by the `minimum`, and `max_length = 99` by `validate`:

```text
jccs: error: /home/user/project/.JCCS/rules/style/words.ini:13: Invalid value '0' for 'max_length': must be >= 1.
jccs: error: /home/user/project/.JCCS/rules/style/words.ini:11: Invalid check 'length': max_length above 80 is never reached: a sample line holds 80 columns.
```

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

| Member           | Meaning                                                                                    |
|------------------|--------------------------------------------------------------------------------------------|
| `kind`           | Bare snake_case name; rule files write `fix.kind = <addon>:<kind>`                         |
| `description`    | What the fix does, shown in reports and diffs                                              |
| `languages`      | Languages it fixes (`("*",)`: every language); empty: the languages of the addon           |
| `propose`        | Returns the edits that resolve `context.diagnostic`; an empty tuple when it cannot fix it  |
| `proofs`         | Names of the proofs its edits pass; with `proof`, each fix is checked alone first          |
| `proof`          | `proof(context, after)`: whether the text `after` one fix passes the fixer's own proof     |
| `fallback`       | Unsafe edits for a `fix = safe` check when `propose` finds no safe edit (`--unsafe-fixes`) |
| `fallback_proof` | `fallback_proof(context, after)`: the proof of a fallback; `False` by default              |

A fixer that declares a proof checks each fix alone before **JCCS** proposes it. The lowercase fixer can prove that
its edit changes the case of letters only:

```python
class LowercaseKeyword(Fixer):
    kind = "lowercase_keyword"
    description = "Write the keyword in lower case."
    languages = ("sample",)
    proofs = ("case_only",)

    def proof(self, context: FixContext, after: str) -> bool:
        return after.lower() == context.source.text.lower()
```

When `proof` returns `False`, the fix is not proposed and the finding stays.

The `FixContext` holds the `source` file, the `diagnostic` (its `location` gives `line` and `column`), and the
`parameters` of the check. Its `unit` is the C unit, `None` for the files of an addon language: get the unit with
`context.project.unit()`, or analyse `context.source.text` again, as the sample does with `tokenize`. `context.indent`
gives the indentation of the ruleset (`IndentStyle`: `step` is one level, `indentation(level, base)` the whitespace of a
line), and `context.insert_line(number, text, level)` returns the `Edit` that inserts a line at a level, with the end
of line of the file. They come from the indentation rule of the vanilla C rulesets; for an addon language they hold
the default of 4 spaces. On `let x = 1\nprint x\n`:

```python
context.insert_line(2, "end", 1)  # Edit(start=10, end=10, replacement='    end\n', path='')
```

An `Edit(start, end, replacement)` replaces the characters from `start` to `end` of the decoded text; `start == end`
inserts. A fixer never writes a file:

- `jccs check --fix` applies the edits of the safe fixes, then runs the [verifier](frontend.md#verify-the-fixes) of
  the frontend on the result. A fix the verifier refuses is not written.
- The fixes are applied in passes until nothing changes. A fix must be idempotent: once applied, the next pass
  proposes nothing for the same place.
- The rule declares whether its fix is `safe` or `unsafe`; the fixer does not, except for its `fallback`, which is
  always unsafe and applied only with `--unsafe-fixes`.
- A fix that declares a proof is proposed only when the proof holds; an unsafe fix whose proof fails is never shown.
- A fix must not give any rule of the ruleset a new finding that no fix of the run can clear; such a fix is reported
  as `jccs/fix-rejected`.
- A check whose `fix.kind` names a fixer that does not fix the language of the rule is refused when the rule loads:

  ```text
  jccs: error: /home/user/project/.JCCS/rules/style/keywords.ini:14: Fixer sample:lowercase_keyword does not support language c.
  hint: Languages it supports: sample.
  ```

- The text fixers of **JCCS** (`strip_trailing_whitespace`, `ensure_final_newline`...) fix every language; the layout
  fixers (`fix_spacing`, `place_braces`...) fix C only. A safe fix of an addon language is written only when the
  frontend has a [verifier](frontend.md#verify-the-fixes).

## Read the project from a fixer

`context.project` is a read-only `FixProject` bound to the file being fixed. It gives the fixer the same project, the
same settings and the same frontend hints as the check that reported the diagnostic:

| Member                        | Returns                                                                                     |
|-------------------------------|---------------------------------------------------------------------------------------------|
| `path`                        | The file being fixed                                                                        |
| `files(language, kinds)`      | Files of the project, as `ProjectView.files`                                                |
| `unit(path)`                  | The unit of a file as the check analysed it; without `path`, the file being fixed           |
| `index(language)`             | The cross-file index of a language; without `language`, that of the file                    |
| `settings(addon)`             | Typed values of `[addon:<name>]`; without `addon`, the section of the addon of the language |
| `hints(language)`             | What the `hints` pre-pass of the frontend returned for the run                              |
| `analyse(source)`             | A new unit of a `SourceFile`, by the frontend of its language with those settings and hints |
| `is_used_outside(name)`       | Whether another C file uses the name                                                        |
| `uses(name)`, `callers(name)` | Each C use or call of the name, as `NameUse(path, line, column, offset, function)`          |
| `definitions(name)`           | Each C function or file-scope variable definition of the name, as `NameUse`                 |
| `resolve_include(target)`     | The project file a quoted `#include` refers to, or `None` (`from_path=`: from that file)    |
| `macro_names()`               | Names of the macros of the C files                                                          |
| `available`                   | Whether a project backs the view: `False` in a `FixContext` you build yourself              |

A fixer that re-analyses a candidate text analyses it like the check did:

```python
def propose(self, context: FixContext) -> tuple[Edit, ...]:
    unit: Any = context.project.analyse(context.source)
    if unit is None:
        unit = SampleFrontend().analyse(context.source, {})
    limit: int = statement_limit(context.project.settings())
    ...
```

Every answer is computed once per run and shared by the fixes. The C members read the C files only: for an addon
language, read `index()` and the units.

> [!NOTE]
> A `FixContext` you build yourself in a unit test has an empty project: `unit`, `index` and `analyse` return `None`,
> the other members return empty values. Fall back on your own frontend, as above.

## Edit several files

A fix may edit other files of the project, for example to rename a name in every file that uses it. Give each edit
of another file its `path`, the project path of that file, with offsets in the text of that file:

```python
def propose(self, context: FixContext) -> tuple[Edit, ...]:
    edits: list[Edit] = [Edit(start, end, new_name)]
    for source in context.project.files(context.source.language):
        if source.path != context.source.path:
            edits.extend(Edit(offset, offset + len(old_name), new_name, source.path) for offset in uses_in(source, old_name))
    return tuple(edits)
```

- An edit without `path` (or with the path of the file being fixed) edits the file of the diagnostic. A fix needs at
  least one such edit, and every other path must be a text file of the project; otherwise the fix is dropped.
- `proof` is called once per file, with a `FixContext` of that file and the text of that file after the edits. The
  fix is proposed only when every file passes.
- **JCCS** verifies each file like a fixed file: the [verifier](frontend.md#verify-the-fixes) of its language, and no
  new finding of the ruleset, counted on the project with every edited file replaced. One failing file rejects the
  whole fix.
- The fix is one unit everywhere: one question in `jccs check --fix -i`, one hunk per file in `--diff`, one fix
  journal restored by `jccs check --rollback`.

## Convert the case of a name

`jccs_api.naming` converts a name between naming styles, the same way for every language. `convert_case(name, style)`
returns the name in the style, or `None` when it cannot convert it without guessing:

| Style         | `loadHTTPURL` gives |
|---------------|---------------------|
| `snake_case`  | `load_http_url`     |
| `upper_snake` | `LOAD_HTTP_URL`     |
| `upper_camel` | `LoadHttpUrl`       |
| `lower_camel` | `loadHttpUrl`       |
| `k_camel`     | `kLoadHttpUrl`      |
| `capitalized` | `LoadHTTPURL`       |
| `cap_words`   | `LoadHTTPURL`       |

- **Words:** `split_name` and `split_words` cut a name at `_`, `$` and case changes. Digits stay with the word before
  them (`utf8Decoder` gives `utf8`, `Decoder`), and a run of known acronyms is cut (`KNOWN_ACRONYMS`, or your own set
  with `acronyms=`).
- **Affixes:** leading and trailing `_` and `$` are kept (`_private_thing` gives `_privateThing` in `lower_camel`);
  `keep_affixes=False` drops them. `prefix=` and `suffix=` add a required part once (`suffix="_t"`, `suffix="Error"`).
- **Refusals:** `None` for a name that is not an ASCII identifier, a result that would not split back into the same
  words (`x86_64` in `lower_camel`), and a result of a reserved form (`_Foo`, `__foo`) unless you pass
  `allow_reserved=True`, as Python private names need.

```python
from jccs_api.naming import convert_case

convert_case("loadHTTPURL", "lower_camel")                # 'loadHttpUrl'
convert_case("my_type", "snake_case", suffix="_t")        # 'my_type_t'
convert_case("x86_64", "lower_camel")                     # None
convert_case("_foo", "upper_camel")                       # None: '_Foo' is reserved
convert_case("_foo", "upper_camel", allow_reserved=True)  # '_Foo'
```

`convert_case` does not know the keywords of your language nor the names already in use: check both before you
propose the rename.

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
  a.smp:1:1: fatal [jccs/internal-error] check 'sample:sample/style/keyword_case:case' (addon sample 0.1.0) crashed: RuntimeError: boom; report it at https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues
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
