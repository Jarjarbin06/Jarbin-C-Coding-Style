# docs

Code:    sources/docs/
Plans:   devs/plans/15-explanations.md, devs/plans/18-addon-system.md, devs/plans/19-public-api.md
Checked: 2026-12-12

The Markdown helpers and the rule page builders shared by `scripts/generate_docs.py` and `jccs_api.docs`.

## 1. Responsibility

`sources/docs/` builds the content of generated documentation pages in memory: Markdown helpers that follow
`docs/STYLE.md`, and the pages of the rulesets (`docs/reference/rules/`). It writes no file: the callers do.

- Callers: `scripts/generate_docs.py` (`make docs`, `devs/docs/scripts.md` §4) and `jccs_api/docs.py`
  (`generate_rule_pages`, `devs/docs/jccs_api.md` §3.5). No command of `jccs` imports it.
- `markdown.py` imports only `sources/constants.py` and `sources/explain/links.py:heading_anchor`; `rules.py` imports
  `constants`, `enums`, `explain/links.py`, `rules` (`RuleCatalog`, `RuleDefinition`, `Ruleset`, `ArgumentSpec`).
- `sources/docs/__init__.py` is empty.

## 2. Files

| File          | Holds                                                                                                                                                                                       |
|---------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `markdown.py` | `BOLD_NAMES`, `Page`, `code`, `names`, `wrap`, `cell`, `table`, `fenced`, `page`                                                                                                            |
| `rules.py`    | `FIRST_VERSION`, `DETECTION_TEXTS`, `MAX_LISTED_ITEMS`, `C_SUFFIXES`, `rule_section`, `rules_in`, `set_categories`, `category_page_content`, `legend_lines`, `ruleset_index`, `rules_index` |

## 3. Markdown helpers

| Symbol             | Role                                                                                              |
|--------------------|---------------------------------------------------------------------------------------------------|
| `GENERATED_MARKER` | First line of every page of `make docs`; how stale generated pages are recognised (constants)     |
| `Page`             | Frozen: `path` (relative to the documentation directory) and `content`                            |
| `GenerationError`  | `sources/errors/internal.py`: code that cannot be documented; `generate_docs.py` exits `1`        |
| `code`, `fenced`   | Inline code span (longer fence around a backtick), fenced block naming only its language          |
| `names`, `wrap`    | Bold `BOLD_NAMES` outside code spans; wrap a paragraph at `DOCS_LINE_WIDTH` (120)                 |
| `cell`, `table`    | One-line cell without final full stop; table with pipes aligned when it fits in `DOCS_LINE_WIDTH` |
| `page`             | Title, breadcrumb, summary, Contents (more than 5 sections), sections, See also                   |

## 4. Rule pages

| Function                                            | Page                                                                         |
|-----------------------------------------------------|------------------------------------------------------------------------------|
| `rules_index(catalog)`                              | `reference/rules/README.md`: every ruleset of the catalog, by language       |
| `ruleset_index(catalog, ruleset)`                   | `reference/rules/<set>/README.md`: the set, its guide and its rule table     |
| `category_page_content(catalog, ruleset, category)` | `reference/rules/<set>/<category>.md`: one section per rule (`rule_section`) |
| `set_categories(catalog, ruleset)`                  | Categories the set has rules in; a category without rule gets no page        |

The page layout (sections, example blocks, argument defaults, breadcrumb width) is described with the generator in
`devs/docs/scripts.md` §4.3.

## 5. Data flow

```text
sources/rules/catalog.py:RuleCatalog
  -> sources/docs/rules.py:rules_index, ruleset_index, category_page_content -> sources/docs/markdown.py:Page
       -> scripts/generate_docs.py:generate         pages of docs/reference/rules/ (make docs)
       -> jccs_api/docs.py:generate_rule_pages      rewrites links, writes <output>/<set>/ (addon authors)
```

## 6. Invariants and limits

INVARIANT: the pages of `make docs` and of `jccs_api.docs.generate_rule_pages` come from the same functions; only the
first line and the links out of the ruleset folder differ (`JT_API_JCCS_Addon:JT_addon_rule_pages`).
INVARIANT: `scripts/generate_docs.py --check` finds no difference on a clean checkout (`JT_APPLICATION_JCCS_Docs`).
LIMIT:     `FIRST_VERSION` lives in `rules.py` but is also the "Since" default of the flag pages of
`scripts/generate_docs.py`, which imports it.
