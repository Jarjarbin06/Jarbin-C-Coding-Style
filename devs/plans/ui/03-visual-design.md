# 03: Visual design

Code:    sources/ui/themes.py, sources/ui/symbols.py, sources/ui/text.py, sources/ui/widgets/, sources/ui/styles/,
         sources/ui/shell/bars.py
Plans:   17-terminal-ui.md, 00-coverage.md, 01-shell-and-navigation.md, 02-jobs-and-backend.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  UIV-

The visual design system of `jccs ui`: principles, colour, spacing, border, type and symbol tokens with their values
for every theme and fallback, the layout grid, the catalogue of named components with their states, motion,
copywriting, accessibility targets and theming, so that the screen plans 04 to 09 cite components and tokens by name.

## 1. Purpose and scope

In scope: every visual rule that more than one screen uses. A screen plan (04 to 09) MUST use the components and
tokens of this plan by name (`DataTable`, `StatusPill`, `$jccs-major`), and MUST NOT define a colour, a border, a
symbol or a widget state of its own; a need not covered here is added here first (UIV-01).

Out of scope: the content and the keys of each screen (plans 04 to 09), the shell structure and the keymap (plan 01),
jobs (plan 02). Values here refine plan 17 section 8; where they change a plan 17 or plan 01 rule, the decision of
section 11 names the superseded ID.

## 2. Design principles

1. Dense but readable. One finding is one line; panes use 1-cell padding; vertical space is never spent on
   decoration. Readability wins over density when they conflict: no text below the contrast targets of section 8, no
   column narrower than its content type allows (section 4.7).
2. Keyboard first. Every element that reacts to the mouse has a key (plan 17 UI-12); focus is always visible
   (section 5.1); the footer always shows the keys of the focused element.
3. No colour-only signal. Every state that a colour shows is also shown by a word, a letter, a symbol or a text
   attribute (plan 17 section 8.3). The monochrome rendering (section 3.6) is the reference: a screen that reads
   correctly in monochrome is correct.
4. Same words as the command line. Severity names (`FATAL`, `MAJOR`, `MINOR`, `INFO`), verdicts (`PASSED`, `FAILED`,
   `ERROR`), limits (`ACCEPTED`, `REJECTED`), `To review`, codes and messages are the strings of the text output
   (`sources/outputs/terminal/renderer.py`); hues follow `sources/outputs/terminal/style.py:Style.severity` (fatal
   magenta, major red, minor yellow) with the one change of UIV-04.
5. Calm by default. Colour marks what needs attention (severities, verdict, focus); everything else is neutral text on
   neutral layers. At most one accent colour per screen region.
6. Stable layout. Data updates never move the focused row, never resize columns while the user reads, and never
   shift the shell (header, tab bar, footer keep their height).
7. Terminal native. Only what a terminal renders reliably carries meaning: 16 or more colours, bold, reverse,
   underline, single-cell glyphs. Italic, dim, blink and strike never carry meaning (section 3.9).

## 3. Design tokens

### 3.1 Colour roles

Every colour of the application is one of these roles. A role is a Textual CSS variable defined by the theme
(`sources/ui/themes.py`); `.tcss` files use the variables only and never a literal colour (UIV-02).

| Role              | Variable                | Use                                                                 |
|-------------------|-------------------------|---------------------------------------------------------------------|
| `background`      | `$background`           | Screen background, behind every pane                                |
| `surface`         | `$surface`              | Pane and card content, tables, source view                          |
| `panel`           | `$panel`                | Header, tab bar, footer, drawers, modals, tooltips, filter bars     |
| `boost`           | `$boost`                | Hover of rows, tabs, buttons; field background                      |
| `border`          | `$jccs-border`          | Pane, card, field and table rules                                   |
| `text`            | `$foreground`           | Primary text                                                        |
| `text-secondary`  | `$jccs-text-secondary`  | Labels, column headers, secondary values                            |
| `text-muted`      | `$jccs-text-muted`      | Hints, units, counts in parentheses, zero values                    |
| `text-disabled`   | `$jccs-text-disabled`   | Disabled controls and their labels                                  |
| `accent`          | `$jccs-accent`          | Product name, active tab, primary button, key letters of hints      |
| `focus`           | `$jccs-focus`           | Focus ring of panes and fields, text cursor                         |
| `selection`       | `$jccs-selection`       | Background of the cursor row, selected text, selected node          |
| `selection-text`  | `$jccs-selection-text`  | Text of the cursor row and of selected text                         |
| `fatal`           | `$jccs-fatal`           | `FATAL` words, pills, `F` gutter letters, fatal tile                |
| `major`           | `$jccs-major`           | `MAJOR`, `M`                                                        |
| `minor`           | `$jccs-minor`           | `MINOR`, `m`                                                        |
| `info`            | `$jccs-info`            | `INFO`, `i`                                                         |
| `review`          | `$jccs-review`          | `REVIEW`, `To review`, `?` gutter letters, `live` mark              |
| `new`             | `$jccs-new`             | `new` tag, new-row highlight, `NEW` tile                            |
| `fixed`           | `$jccs-fixed`           | `fixed` tag, `FIXED` tile, applied hunks                            |
| `pass`            | `$jccs-pass`            | `PASSED`, passing tests and doctor checks, grades A and B           |
| `fail`            | `$jccs-fail`            | `FAILED`, failed tests and checks, grades E and F, invalid fields   |
| `error`           | `$jccs-error`           | `ERROR` verdict, failed jobs (exit 1 to 5), error panels            |
| `limits-accepted` | `$jccs-limits-accepted` | `ACCEPTED` of `[limits]`                                            |
| `limits-rejected` | `$jccs-limits-rejected` | `REJECTED` of `[limits]`                                            |
| `diff-add`        | `$jccs-diff-add`        | Text of added lines                                                 |
| `diff-add-bg`     | `$jccs-diff-add-bg`     | Background of added lines                                           |
| `diff-remove`     | `$jccs-diff-remove`     | Text of removed lines                                               |
| `diff-remove-bg`  | `$jccs-diff-remove-bg`  | Background of removed lines                                         |
| `warning`         | `$jccs-warning`         | Warning toasts, stale data bars, grades C and D, `update available` |
| `success`         | `$jccs-success`         | Success toasts, done steps, `done` jobs                             |
| `link`            | `$jccs-link`            | Paths and codes that open something on click, URLs                  |

### 3.2 Values per theme

| Role              | `jccs-dark` | `jccs-light` | `jccs-high-contrast` |
|-------------------|-------------|--------------|----------------------|
| `background`      | `#11151c`   | `#f6f8fa`    | `#000000`            |
| `surface`         | `#171c24`   | `#ffffff`    | `#000000`            |
| `panel`           | `#1e2530`   | `#eef1f5`    | `#0d0d0d`            |
| `boost`           | `#2b3442`   | `#e3e8ee`    | `#1a1a1a`            |
| `border`          | `#5d6b82`   | `#75818f`    | `#ffffff`            |
| `text`            | `#e6e9ef`   | `#1f2328`    | `#ffffff`            |
| `text-secondary`  | `#b4bccb`   | `#424a53`    | `#ffffff`            |
| `text-muted`      | `#8f99ab`   | `#5a636e`    | `#d9d9d9`            |
| `text-disabled`   | `#6b778a`   | `#75818f`    | `#a6a6a6`            |
| `accent`          | `#4fb3ff`   | `#0a5fc2`    | `#ffff00`            |
| `focus`           | `#4fb3ff`   | `#0a5fc2`    | `#ffff00`            |
| `selection`       | `#1b3350`   | `#dbeafe`    | `#ffff00`            |
| `selection-text`  | `#e6e9ef`   | `#1f2328`    | `#000000`            |
| `fatal`           | `#ff6ad5`   | `#a3168e`    | `#ff8cff`            |
| `major`           | `#ff6e64`   | `#c4271e`    | `#ff8080`            |
| `minor`           | `#f5c542`   | `#7d5800`    | `#ffd75f`            |
| `info`            | `#8fb0d6`   | `#3e5a7a`    | `#9cd3ff`            |
| `review`          | `#2ec4b6`   | `#0b6e66`    | `#00ffff`            |
| `new`             | `#c3a6ff`   | `#6f3bc6`    | `#d7afff`            |
| `fixed`           | `#56d364`   | `#116329`    | `#5fff87`            |
| `pass`            | `#56d364`   | `#116329`    | `#5fff87`            |
| `fail`            | `#ff6e64`   | `#c4271e`    | `#ff8080`            |
| `error`           | `#ff9e64`   | `#b04700`    | `#ffaf5f`            |
| `limits-accepted` | `#56d364`   | `#116329`    | `#5fff87`            |
| `limits-rejected` | `#ff6e64`   | `#c4271e`    | `#ff8080`            |
| `diff-add`        | `#7ee787`   | `#116329`    | `#5fff87`            |
| `diff-add-bg`     | `#12301c`   | `#dafbe1`    | `#002a00`            |
| `diff-remove`     | `#ff8b82`   | `#a40e26`    | `#ff8c8c`            |
| `diff-remove-bg`  | `#3b1618`   | `#ffebe9`    | `#3a0000`            |
| `warning`         | `#f5c542`   | `#7d5800`    | `#ffd75f`            |
| `success`         | `#56d364`   | `#116329`    | `#5fff87`            |
| `link`            | `#6cc4ff`   | `#0550ae`    | `#9cd3ff`            |

- In `jccs-high-contrast` the selection is reverse video: the cursor row is drawn in `selection-text` `#000000` on
  `#ffff00`, and every coloured word of the row takes `#000000` too. In the other themes `selection-text` equals
  `text` and coloured words keep their colour.
- Roles that share a value (`fail` and `major`, `pass` and `fixed`) stay separate variables, so a custom theme may
  split them.

### 3.3 Mapping to Textual theme fields

`sources/ui/themes.py` builds each theme as a `textual.theme.Theme`; the JCCS roles are its `variables`.

| `Theme` field or variable                          | Role                             |
|----------------------------------------------------|----------------------------------|
| `primary`                                          | `accent`                         |
| `secondary`                                        | `review`                         |
| `accent`                                           | `accent`                         |
| `warning`                                          | `warning`                        |
| `error`                                            | `fail`                           |
| `success`                                          | `pass`                           |
| `foreground`                                       | `text`                           |
| `background`, `surface`, `panel`, `boost`          | same names                       |
| `dark`                                             | `true`, `false`, `true`          |
| `text-muted`                                       | `text-muted`                     |
| `text-disabled`                                    | `text-disabled`                  |
| `border`, `border-blurred`                         | `focus`, `border`                |
| `block-cursor-background`                          | `selection`                      |
| `block-cursor-foreground`                          | `selection-text`                 |
| `block-cursor-text-style`                          | `bold`                           |
| `block-cursor-blurred-background`                  | `boost`                          |
| `block-hover-background`                           | `boost`                          |
| `input-selection-background`                       | `selection`                      |
| `footer-key-foreground`                            | `accent`                         |
| `scrollbar`, `scrollbar-hover`, `scrollbar-active` | `border`, `text-muted`, `accent` |
| `link-color`, `link-style`                         | `link`, `underline`              |
| `jccs-*`                                           | every role of section 3.1        |

### 3.4 Built-in Textual themes

Any Textual theme is accepted (plan 17 UI-11). JCCS adds the `jccs-*` variables to it at registration, derived from
the theme's own fields, so every `.tcss` rule works with any theme (UIV-05, supersedes the mapping sentence of plan 17
section 8.1, which listed six targets for eight variables):

| Variable                                                              | Derived from                                           |
|-----------------------------------------------------------------------|--------------------------------------------------------|
| `$jccs-fatal`                                                         | `$error`, and fatal pills add `bold`                   |
| `$jccs-major`, `$jccs-fail`, `$jccs-limits-rejected`                  | `$error`                                               |
| `$jccs-minor`, `$jccs-warning`                                        | `$warning`                                             |
| `$jccs-info`                                                          | `$primary`                                             |
| `$jccs-review`                                                        | `$secondary`                                           |
| `$jccs-new`                                                           | `$accent`                                              |
| `$jccs-fixed`, `$jccs-pass`, `$jccs-success`, `$jccs-limits-accepted` | `$success`                                             |
| `$jccs-error`                                                         | `$error`                                               |
| `$jccs-diff-add`, `$jccs-diff-add-bg`                                 | `$success`, `$success-muted`                           |
| `$jccs-diff-remove`, `$jccs-diff-remove-bg`                           | `$error`, `$error-muted`                               |
| `$jccs-accent`, `$jccs-focus`, `$jccs-link`                           | `$accent`, `$accent`, `$accent`                        |
| `$jccs-selection`, `$jccs-selection-text`                             | `$block-cursor-background`, `$block-cursor-foreground` |
| `$jccs-border`                                                        | `$border-blurred`                                      |
| `$jccs-text-secondary`, `$jccs-text-muted`, `$jccs-text-disabled`     | `$foreground`, `$text-muted`, `$text-disabled`         |

Fatal and major share a colour in a Textual theme; they stay distinct by their word, their letter and the bold fatal
pill. JCCS does not check the contrast of Textual themes (LIMIT, section 12).

### 3.5 256-colour and 16-colour fallbacks

The colour system is detected by Textual (Rich) from `COLORTERM` and `TERM`:

- Truecolor: the hex values of section 3.2.
- 256 colours: Rich downgrades each value to the nearest palette index. The table gives the expected index per role
  (nearest by RGB distance on the xterm palette); `JT_UI_JCCS_Theme` downgrades every pair with
  `rich.color.Color.downgrade` and asserts that the contrast targets of section 8.1 still hold within 0.5.
- 16 colours: JCCS switches to the derived theme `jccs-ansi`, which uses ANSI colour names, so the user's terminal
  palette decides the shades (UIV-06). `jccs-ansi` is also selectable by name.

| Role                                          | 256 dark | 256 light | 256 high-contrast | `jccs-ansi` (16 colours)    |
|-----------------------------------------------|----------|-----------|-------------------|-----------------------------|
| `background`, `surface`                       | 233, 234 | 231, 231  | 16, 16            | terminal default background |
| `panel`                                       | 235      | 255       | 232               | terminal default background |
| `boost`                                       | 237      | 254       | 234               | none (hover not shown)      |
| `border`                                      | 60       | 244       | 231               | bright black                |
| `text`, `text-secondary`                      | 255, 250 | 235, 239  | 231, 231          | terminal default foreground |
| `text-muted`                                  | 103      | 241       | 253               | bright black                |
| `text-disabled`                               | 66       | 244       | 248               | bright black and `dim`      |
| `accent`, `focus`                             | 75       | 25        | 226               | bright blue                 |
| `selection`                                   | 236      | 189       | 226               | `reverse`                   |
| `fatal`                                       | 206      | 126       | 213               | bright magenta              |
| `major`                                       | 203      | 160       | 210               | bright red                  |
| `minor`, `warning`                            | 221      | 94        | 221               | yellow                      |
| `info`                                        | 110      | 60        | 153               | blue                        |
| `review`                                      | 43       | 23        | 51                | cyan                        |
| `new`                                         | 147      | 62        | 183               | magenta                     |
| `fixed`, `pass`, `success`, `limits-accepted` | 77       | 22        | 84                | green                       |
| `fail`, `limits-rejected`                     | 203      | 160       | 210               | red                         |
| `error`                                       | 215      | 130       | 215               | bright red                  |
| `diff-add`, `diff-add-bg`                     | 114, 234 | 22, 194   | 84, 233           | green, none                 |
| `diff-remove`, `diff-remove-bg`               | 210, 235 | 124, 255  | 210, 52           | red, none                   |
| `link`                                        | 81       | 25        | 153               | bright blue and `underline` |

In `jccs-ansi` pills are drawn with `reverse` instead of a fill colour, and the diff relies on its `+` and `-`
prefixes (no background).

### 3.6 Monochrome

`--no-color`, `NO_COLOR` (plan 17 section 8.3) or the `Monochrome` toggle (section 9.3) give the monochrome
rendering: colours are removed and the attributes below carry every signal. The app sets the CSS class `-mono` on the
screen; each `.tcss` file holds the `-mono` rules next to the colour rules (UIV-06).

| Role or state                             | Monochrome attribute                                             |
|-------------------------------------------|------------------------------------------------------------------|
| `text`, `text-secondary`, `text-muted`    | plain                                                            |
| `text-disabled`                           | `dim`, and the disabled reason in words (section 5.14)           |
| `accent` (product name, active tab)       | `bold`; the active tab also `underline` and a heavy rule segment |
| `focus`                                   | heavy border (section 3.8) and `bold` pane title                 |
| `selection` (cursor row, node)            | `reverse`, plus the cursor marker `▶` / `>`                      |
| hover                                     | none (hover never carries information)                           |
| `FATAL` word                              | `bold underline`; pill `reverse bold`                            |
| `MAJOR` word                              | `bold`; pill `reverse`                                           |
| `MINOR`, `INFO`, `REVIEW` words           | plain; pill `reverse`                                            |
| Verdict and limits pills                  | `reverse`, plus the symbol `✔` / `✘` / `!`                       |
| Soft pills (`new`, `safe`, `custom`, ...) | plain word                                                       |
| New-row highlight                         | `bold` for the highlight time (section 6.2)                      |
| Codes (`C-F4`)                            | `bold` (as `sources/outputs/terminal/renderer.py`)               |
| Diff lines                                | `+` and `-` prefixes; hunk header `bold`; skipped hunk `dim`     |
| Search match, current match               | `reverse`, `reverse bold`                                        |
| Links                                     | `underline`                                                      |
| Key letters of hints                      | `bold`                                                           |
| Invalid field                             | `✘` / `x` before the message under the field                     |

### 3.7 Spacing scale

Spacing is counted in cells (columns) horizontally and lines vertically. Only these values are used; `.tcss` files
use the variables (UIV-07).

| Variable   | Value   | Use                                                                        |
|------------|---------|----------------------------------------------------------------------------|
| `$space-0` | 0       | Between a table and its pane border; between stacked bars                  |
| `$space-1` | 1 cell  | Pane horizontal padding, table cell padding, between a label and its value |
| `$space-2` | 2 cells | Between key hints, between buttons, between filter groups, modal padding   |
| `$space-4` | 4 cells | Indent of a tree level is 2; label column gap in forms; tile gap           |
| `$gap-0`   | 0 lines | Between fields of one form section, between table rows                     |
| `$gap-1`   | 1 line  | Between form sections, between cards, modal top and bottom padding         |

- Pane padding: `0 $space-1`. Modal padding: `$gap-1 $space-2`. Drawer padding: `0 $space-1`.
- Form label column: 24 cells (18 below 100 columns), labels right-aligned; values start after `$space-1`.
- Nothing has a vertical padding inside a pane: the first line of content is the line under the pane title.

### 3.8 Borders

| Element                                | Border (Textual type)                     | Colour                | Focused                        |
|----------------------------------------|-------------------------------------------|-----------------------|--------------------------------|
| Pane, card, tile                       | `round`                                   | `$jccs-border`        | `heavy`, `$jccs-focus`         |
| Data table, tree, list (inside a pane) | none (the pane border)                    | -                     | the pane's                     |
| Field in a form (3 lines)              | `round`                                   | `$jccs-border`        | `heavy`, `$jccs-focus`         |
| Field in a bar (1 line)                | none, `$boost` background, `[ ]` brackets | -                     | brackets `bold`, `$jccs-focus` |
| Invalid field                          | as above                                  | `$jccs-fail`          | `heavy`, `$jccs-fail`          |
| Modal                                  | `double`                                  | `$jccs-accent`        | -                              |
| Destructive modal                      | `double`                                  | `$jccs-fail`          | -                              |
| Right drawer                           | `border-left: solid`                      | `$jccs-border`        | `heavy` left edge              |
| Bottom drawer                          | `border-top: solid`                       | `$jccs-border`        | `heavy` top edge               |
| Header, tab bar, footer                | none; the tab bar has a bottom rule `─`   | `$jccs-border`        | -                              |
| Toast                                  | `border-left: thick`                      | severity of the toast | -                              |
| Tooltip                                | none, `$panel` background                 | -                     | -                              |
| Context menu, select dropdown          | `round`                                   | `$jccs-border`        | always focused: `heavy`        |
| Error panel                            | `round`                                   | `$jccs-error`         | `heavy`                        |
| Splitter                               | one cell `│`                              | `$jccs-border`        | `┃`, `$jccs-focus`             |

- Focus never changes a size: `round` and `heavy` occupy the same cells.
- With the ASCII symbol set (section 3.10) every border type becomes Textual `ascii` (`+`, `-`, `|`) and focused
  borders use `=` and `#` (UIV-08).
- A pane title sits in the top border, left: `╭─ Findings ─ 12 of 15 shown ──╮`; actions or counts of the pane may
  sit in the top border, right.

### 3.9 Typography

| Attribute         | Used for                                                                                                                                | Never used for                  |
|-------------------|-----------------------------------------------------------------------------------------------------------------------------------------|---------------------------------|
| `bold`            | Pane titles, active tab, verdict and severity words, codes, key letters, primary button, tile numbers, column header of the sort column | Whole paragraphs                |
| `underline`       | Active tab and sub-tab, links, the current search match                                                                                 | Emphasis in prose               |
| `reverse`         | Pills, selection in monochrome and `jccs-high-contrast`, search matches                                                                 | Large areas (more than one row) |
| `dim`             | Disabled controls in monochrome and `jccs-ansi` only                                                                                    | Anything the user must read     |
| `italic`          | Placeholder text of empty fields                                                                                                        | Meaning (terminals may drop it) |
| `strike`, `blink` | Nothing                                                                                                                                 | -                               |

- Uppercase is reserved for the CLI words: severities, verdicts, limits, tile titles (`MAJOR`, `NEW`, `FIXED`).
  Everything else is sentence case (section 7).
- Numbers in tables are right-aligned; text is left-aligned; symbols and letters are centred in their column.

### 3.10 Symbols

`sources/ui/symbols.py` holds two symbol sets, `UNICODE` and `ASCII`, with the same keys (UIV-10). The set is chosen
by `[ui] symbols` (`auto`, `unicode`, `ascii`; default `auto`). `auto` picks `ASCII` when the output is not UTF-8
(`sources/outputs/terminal/layout.py:ascii_only`) or `TERM` is `linux` (the Linux console has no braille glyphs),
`UNICODE` otherwise. Every glyph is one cell wide. Where the command line already has a glyph, the UI uses the same
constant.

| Key                        | Unicode             | ASCII               | Source or use                                                               |
|----------------------------|---------------------|---------------------|-----------------------------------------------------------------------------|
| severity letters           | `F` `M` `m` `i` `?` | same                | Gutter and compact columns (plan 17 section 5.4)                            |
| pass, fail, error, stale   | `✔` `✘` `!` `~`     | `+` `x` `!` `~`     | `sources/constants.py:SYMBOL_SETS` (prompt sets)                            |
| info, warning              | `i` `!`             | same                | Toasts, error panels                                                        |
| cursor row                 | `▶`                 | `>`                 | First column of tables and lists                                            |
| marked row                 | `●`                 | `*`                 | Mark column (multi-select)                                                  |
| badge dot                  | `•`                 | `*`                 | Tab attention badge (plan 01 section 2)                                     |
| live                       | `●`                 | `*`                 | Header `live` mark                                                          |
| sort ascending, descending | `▲` `▼`             | `^` `v`             | Column header of the sort column                                            |
| trend up, down, flat       | `↑` `↓` `→`         | `^` `v` `-`         | Deltas (`↑ 4`)                                                              |
| arrow, link out            | `→`                 | `->`                | `C-F4 → C-F5`, `Open file →`                                                |
| expand, collapse           | `▸` `▾`             | `>` `v`             | Tree nodes, collapsed panes, dropdowns use `▾` / `v`                        |
| tree guides                | `│` `├─` `└─`       | `\|` `\|-` `` `- `` | Tree (section 5.8)                                                          |
| checkbox                   | `[x]` `[ ]` `[-]`   | same                | Booleans and tri-state nodes                                                |
| radio                      | `(•)` `( )`         | `(*)` `( )`         | Enum choices shown inline                                                   |
| spinner frames             | `⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏`        | `\|/-\`             | Section 6.1                                                                 |
| sparkline levels           | `▁▂▃▄▅▆▇█`          | `_.-:=+*#`          | `sources/subcommands/history/handler.py:CHART_LEVELS`, `ASCII_CHART_LEVELS` |
| bar fill, rest             | `█` `░`             | `#` `.`             | `sources/constants.py:STATS_BAR_CHARS`, `ASCII_STATS_BAR_CHARS`             |
| bar eighths                | `▏▎▍▌▋▊▉`           | none (whole cells)  | Bar ends, gauges                                                            |
| threshold marker           | `┃`                 | `\|`                | Gauge threshold (section 5.17)                                              |
| ellipsis                   | `…`                 | `...`               | Truncation (section 4.7)                                                    |
| separator                  | `│`                 | `\|`                | Header parts, status lines                                                  |
| close                      | `✕`                 | `x`                 | Drawer and toast close buttons                                              |
| step pending, skipped      | `○` `–`             | `-` `-`             | Step list (section 5.15)                                                    |
| stderr gutter              | `!`                 | `!`                 | Output view (section 5.22)                                                  |

Nerd Font glyphs (the `nerd` set of `prompt`) are not used by the UI: their cell width depends on the font, which
breaks column alignment (UIV-10, open question 1).

## 4. Layout grid

### 4.1 Breakpoints

The app declares Textual breakpoints, which set one width class and one height class on the screen; `.tcss` rules
select on them (UIV-11):

```python
HORIZONTAL_BREAKPOINTS = [(0, "-narrow"), (100, "-medium"), (120, "-wide"), (160, "-xwide")]
VERTICAL_BREAKPOINTS = [(0, "-short"), (30, "-tall")]
```

| Class     | Size              | Summary                                                                    |
|-----------|-------------------|----------------------------------------------------------------------------|
| too small | below 80x24       | `Terminal too small: 72x20, need 80x24.` replaces the screen (plan 17 6.1) |
| `-narrow` | 80 to 99 columns  | One pane at a time; compact tab bar; drawers and large modals full width   |
| `-medium` | 100 to 119        | Full tab bar; split panes stacked (plan 17 UI-13)                          |
| `-wide`   | 120 to 159        | Two panes side by side                                                     |
| `-xwide`  | 160 and more      | Up to three panes side by side (plan 17 6.1)                               |
| `-short`  | below 30 lines    | Notification line folded into the footer; charts and stacked panes shrink  |
| `-tall`   | 30 lines and more | Every part shown                                                           |

### 4.2 Shell parts

| Part                    | `-narrow`                                                                                                                           | `-medium`                     | `-wide`, `-xwide` |
|-------------------------|-------------------------------------------------------------------------------------------------------------------------------------|-------------------------------|-------------------|
| Header (1 line)         | Parts dropped from the right (plan 01 UIN-01); project path middle-truncated to 24 cells                                            | Same, path to 40 cells        | Every part        |
| Tab bar (1 line + rule) | Digit only for inactive tabs, digit and label for the active one: `0  1  2 Findings  3  4 •` (UIV-12)                               | Digit and label for every tab | Same              |
| Sub-tab bar (1 line)    | Labels; scrolls horizontally with `‹` / `›` (`<` / `>`) when they overflow                                                          | Labels                        | Labels            |
| Notification line       | Shown when `-tall`; with `-short` its text joins the right end of the footer when it fits, else only the unread count in the header | Same                          | Same              |
| Footer (1 line)         | Hints by priority (section 5.4), `? help` always last                                                                               | Same                          | Same              |

At 80x24 (`-short`) the shell takes 4 lines (header, tab bar, its rule, footer; the notification line is folded),
leaving 20 lines of content, 19 with a sub-tab bar. At 120x40 it takes 5 lines.

### 4.3 Panes and splits

A screen with a secondary pane (detail, explanation, files of a journal) declares a primary and a secondary pane and
their default ratio; the layout follows the width class:

| Class                | Layout                                                                                                                                                                                           |
|----------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `-xwide`             | Side by side; a third pane (File: explanation) shown when the screen has one                                                                                                                     |
| `-wide`              | Side by side, default ratio (File 50%, Rules 40%, Findings 62% for the table), `Splitter` between                                                                                                |
| `-medium`            | Stacked: primary on top (60% of the height), secondary below, horizontal `Splitter`                                                                                                              |
| `-narrow`            | Primary only; the secondary pane is a collapsed bar `▸ Detail: <summary>` of one line under it; `Enter` on the bar or a click shows the secondary pane in place of the primary, `Escape` returns |
| `-short` (any width) | A stacked secondary pane becomes the collapsed bar, as in `-narrow`                                                                                                                              |

- Splitter limits stay 20% to 80% (plan 17 UI-10); a pane never gets fewer than 30 columns or 5 lines: below that
  the layout falls back to the next smaller class.
- Pane sizes chosen with the splitter are kept per screen and per class (plan 01 UIN-08 persists widths).

### 4.4 Drawers

| Drawer               | Size (plan 01 section 6) | `-medium` and wider                  | `-narrow` or `-short` |
|----------------------|--------------------------|--------------------------------------|-----------------------|
| Run panel            | right, 60 columns        | `min(60, width - 40)`                | full width            |
| Notifications drawer | right, 60 columns        | `min(60, width - 40)`                | full width            |
| Jobs panel           | bottom, 16 lines         | `min(16, 50% of height)`             | full content height   |
| Command console      | bottom, half height      | 50% of the height, at least 10 lines | full content height   |

- A drawer covers the content; it never pushes it. The covered content stays visible and scrolls behind it.
- A drawer has a title row with its name, its key and a close button: `Run options  R  ✕`.

### 4.5 Modals

| Modal (plan 01 section 11) | Width                 | Height                             | `-narrow`   |
|----------------------------|-----------------------|------------------------------------|-------------|
| `ConfirmModal`             | 60                    | content, at most 16                | `width - 4` |
| `TypedConfirmModal`        | 64                    | content, at most 18                | `width - 4` |
| `InputModal`               | 64                    | content                            | `width - 4` |
| `ChoiceModal`              | 48                    | content, list scrolls past 12 rows | `width - 4` |
| `ErrorModal`               | 80                    | content, at most 70%               | `width - 4` |
| `ProgressModal`            | 70                    | 14                                 | `width - 4` |
| `FilePickerModal`          | 80%, at least 76      | 80%, at least 20                   | full screen |
| `DiffPreviewModal`         | 90%                   | 90%                                | full screen |
| Explain viewer             | 80% (plan 01)         | 80%                                | full screen |
| Help                       | full screen (plan 01) | full screen                        | full screen |

- A modal is centred, over a `$background 60%` backdrop. Its title is in the top border; its buttons are on its last
  content line, right-aligned, primary last (rightmost), `$space-2` apart.

### 4.6 Scrolling

- Scrollbars are one cell wide and appear only when the content overflows (`scrollbar-size: 1 1`).
- Only these scroll horizontally: data tables (when the columns of priority 1 do not fit), source view, diff view,
  output view. Prose (explanations, help, error panels) wraps and never scrolls horizontally.
- Tables keep the header row visible and fix the first data column (`fixed_columns = 1`) when they scroll
  horizontally.
- The cursor keeps 2 rows of context above and below it when it moves (scroll-off); `PgDn` keeps 1 row of overlap.
- The wheel scrolls 3 lines; `Shift` with the wheel scrolls horizontally (plan 01 section 4).
- A view that follows new content (output view, job log) stops following when the user scrolls up and resumes with
  `End` (section 5.22).

### 4.7 Truncation

| Content                                             | Rule                                                              |
|-----------------------------------------------------|-------------------------------------------------------------------|
| Messages, titles, descriptions                      | Cut at the end with `…` / `...`                                   |
| Paths                                               | Cut in the middle, keeping the file name: `src/…/parse.c`         |
| Codes (`C-L3:comma`), numbers, severities, verdicts | Never cut: the column grows, or the column is dropped by priority |
| Locations (`src/parse.c:12:1`)                      | The path part is cut in the middle; `:line:col` never             |
| Tags and pills                                      | Never cut; extra tags collapse into `+2`                          |

- Every cut text has its full value in the tooltip (plan 01 section 4) and in a non-tooltip place (detail pane,
  detail line or collapsed bar), so nothing is only in a tooltip (plan 17 section 8.3).
- Minimum widths: message 20 cells, path 16, code 4, severity 6 (`REVIEW`).

## 5. Components

### 5.1 Common states

Every component renders the states below the same way; the sections that follow list only what differs.

| State    | Colour themes                                                               | Monochrome                   | Signal besides colour                                   |
|----------|-----------------------------------------------------------------------------|------------------------------|---------------------------------------------------------|
| default  | `text` on `surface` (or `panel` for shell parts)                            | plain                        | -                                                       |
| hover    | background `boost`                                                          | none                         | tooltip after 500 ms (plan 01)                          |
| focus    | border `heavy` in `focus`; in lists the cursor row is `bold`                | heavy border, `bold` title   | border shape                                            |
| selected | background `selection`, text `selection-text`                               | `reverse`                    | `▶` / `>` cursor marker                                 |
| marked   | mark column `●` in `accent`                                                 | `●` / `*`                    | the mark                                                |
| disabled | `text-disabled`, not focusable                                              | `dim`                        | reason in words (tooltip and status line, section 5.14) |
| loading  | spinner (section 5.15) and `Loading…`; previous data stays, in `text-muted` | spinner, previous data plain | the word `Loading…`                                     |
| error    | error panel (section 5.27) in place of the content                          | same, `✘` / `x` title        | message text                                            |
| empty    | empty-state block (section 5.26)                                            | same                         | sentence                                                |

- Muted text inside a selected or hovered row is drawn in `text-secondary` (contrast on `selection` and `boost`,
  section 8.1).
- Loading never clears data already shown: the old data stays until the new data replaces it in one refresh.

### 5.2 Catalogue

| Component         | Class                                                                                                   | Code (`-`: not built)                                                                          | Used in (plan)                                                        |
|-------------------|---------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------|
| Header            | `ShellHeader`                                                                                           | `sources/ui/shell/bars.py:HeaderBar`                                                           | shell (01)                                                            |
| Tab bar           | `TabBar`                                                                                                | `sources/ui/shell/bars.py:TabBar`                                                              | shell (01)                                                            |
| Sub-tab bar       | `SubTabBar`                                                                                             | `sources/ui/shell/bars.py:SubTabBar`                                                           | Rules, Insights, Fixes, Project, System                               |
| Footer key hints  | `KeyHints`, `KeyChip`                                                                                   | `sources/ui/shell/bars.py:JccsFooter`                                                          | shell, drawers, modals                                                |
| Notification line | `NotificationLine`                                                                                      | `sources/ui/shell/bars.py:NotificationLine`                                                    | shell (01)                                                            |
| Toast             | Textual `Toast`, styled                                                                                 | Textual `Toast`, not styled yet                                                                | every screen                                                          |
| Status pill       | `StatusPill`, `SeverityBadge`                                                                           | -                                                                                              | header, tables, detail panes (04 to 09)                               |
| Badge counter     | `Counter`                                                                                               | -                                                                                              | header, tabs, drawers                                                 |
| Data table        | `JccsTable`                                                                                             | - (Textual `DataTable` in each tab)                                                            | Projects, Findings, History, Stats, Jobs, Journals, Doctor, Self-test |
| Tree              | `CheckTree`                                                                                             | `sources/ui/widgets/rule_tree.py:RuleTree`                                                     | Rules, Run panel rule selector, Init wizard                           |
| List with detail  | `ListDetail`                                                                                            | -                                                                                              | Findings, Rules, Explain browser, Journals, Backups                   |
| Form fields       | `TextField`, `NumberField`, `EnumSelect`, `CheckField`, `GlobListEditor`, `PathField`, `MultilineField` | - (Textual `Input`, `Select`, `Checkbox`)                                                      | Run panel, rule editor, Configuration, Init, Live                     |
| Buttons           | `ActionButton`                                                                                          | - (Textual `Button`)                                                                           | modals, forms, detail panes                                           |
| Progress          | `ProgressBar`, `Spinner`, `StepList`, `StepCounter`                                                     | -                                                                                              | header, jobs, Self-test, Update, Doctor                               |
| Charts            | `Sparkline`, `BarChart`, `RunChart`                                                                     | `sources/ui/widgets/run_chart.py:RunChart`, `sources/ui/tabs/insights/score.py:ScoreSparkline` | Overview, Projects, History, Stats, Score                             |
| Gauge             | `ScoreGauge`                                                                                            | `sources/ui/widgets/score_gauge.py:ScoreGauge`                                                 | Overview, Score                                                       |
| Tile              | `Tile`                                                                                                  | `sources/ui/widgets/check_tile.py:CheckTile`                                                   | Overview, Live, Doctor summary                                        |
| Card              | `Card`                                                                                                  | -                                                                                              | Overview, Info, Update, Init                                          |
| Source view       | `SourceView`                                                                                            | `sources/ui/widgets/file_source.py:FileSource`                                                 | File, Findings detail, Explain examples                               |
| Diff view         | `DiffView`                                                                                              | `sources/ui/tabs/fixes/diff_view.py:DiffScreen`, `sources/ui/modals/tools.py:DiffPreviewModal` | `DiffPreviewModal`, Fixes session, configuration saves                |
| Output view       | `OutputView`                                                                                            | `sources/ui/widgets/output_view.py:OutputView`                                                 | console, jobs panel, Self-test, Live hook, Logs                       |
| Context menu      | `ContextMenu`                                                                                           | `sources/ui/modals/tools.py:ContextMenu`                                                       | every list, tree, tile (plan 01 section 7)                            |
| Tooltip           | Textual tooltip, styled                                                                                 | Textual tooltip, not styled yet                                                                | everywhere                                                            |
| Splitter          | `Splitter`                                                                                              | -                                                                                              | split screens (plan 17 UI-10)                                         |
| Empty state       | `EmptyState`                                                                                            | `sources/ui/tabs/insights/parts.py:EmptyBlock` (Insights only)                                 | every list and pane                                                   |
| Error panel       | `ErrorPanel`                                                                                            | - (`sources/ui/shell/bars.py:Banner` for lasting conditions)                                   | every pane, `ErrorModal` body                                         |

`SeverityBadge` (plan 17 section 3.1) is the severity variant of `StatusPill`; `KeyHints`, `SourceView`, `Splitter`,
`DiffView`, `RunChart` and `FilterBar` keep their plan 17 names. `FilterBar` is a horizontal row of bar fields
(section 5.10) and checkboxes, and has no rule of its own. The Class column holds the design names the screen plans
cite; the Code column names the class that implements each one today, under another name for most.

### 5.3 Header

One line on `panel` (plan 01 section 2). Parts separated by `│`, dropped from the right when narrow (UIN-01).

```text
 jccs 2.2.0 | ~/epitech/my_ls | run #3 10:12:04 0.42 s | x FAILED 12 | limits REJECTED | * live | 1 job | (2) | ?
 ^accent       ^text            ^text-muted              ^solid pill    ^solid pill       ^review  ^spinner ^count ^key
```

- Verdict: solid pill with its symbol (`✔ PASSED`, `✘ FAILED 12`, `! ERROR`); `…` with a spinner while the first
  check runs; `stale` soft pill after the configuration changed and before the next run.
- States: each part is clickable (plan 01 section 4); hover `boost`; the header is never focusable (no key needs it).
- Used in: shell.

### 5.4 Tab bar, sub-tab bar, key hints

```text
 0 Projects   1 Overview   2 Findings   3 Rules   4 Insights *   5 Fixes   6 Live   7 Project   8 System
-------------------------==========-----------------------------------------------------------------------
 History | Stats | Score
 ^bold underline (active)
 Enter open  m mark  / search  x clear | r run  R options  : console  ? help  q back
 ^key bold accent, label text-secondary; "|" separates screen hints from global hints
```

- Tab: digit in `text-muted`, label in `text-secondary`; active: label `bold underline` in `accent` and a heavy rule
  segment (`━` / `=`) under it, so the active tab reads in monochrome. Attention badge `•` in `warning` after the
  label. Disabled tab (no project): `text-disabled`, not clickable, tooltip and Projects empty state say why.
- Sub-tabs: same rules without digits; `[` and `]` switch (plan 01).
- Footer `KeyHints`: chips `key label`, `$space-2` apart; screen hints first, then `│`, then global hints. Each hint
  has a priority (1 to 3, in `sources/ui/keymap.py`); when the line is too narrow, priority 3 hints are dropped
  first, then priority 2; `? help` is always shown last.
- `KeyChip` states: hover `boost`; click runs the action; a hint whose action is unavailable is not shown (rather than
  disabled), except in the Help screen, where it is listed with its reason.
- Used in: shell, and inside drawers and modals (their own one-line hint row).

### 5.5 Notification line and toast

```text
 10:12:05  ! 3 new findings: C-L3 x2, C-L2                                      N all (2 unread)
 ^muted    ^icon + text, colour of the toast severity                           ^link
+-------------------------------------------+
| ! 3 new findings: C-L3 x2, C-L2         x |   <- toast: left edge thick in the severity colour
|   Show new findings                       |   <- action link
+-------------------------------------------+
```

- Toast severities and icons: `information` `i`, `success` `✔`, `warning` `!`, `error` `✘`; the icon is always
  present, so the severity reads without colour. Toasts sit bottom right, above the footer, 44 columns wide
  (`width - 4` when `-narrow`), at most 3 (plan 17 section 7.2); timing in section 6.3.
- Hover pauses the toast timeout; click runs its action (plan 17); `x` closes it.
- The notification line shows the last toast for 10 s, then the oldest unread one (plan 01 section 9).

### 5.6 Status pill and badge counter

Two variants (UIV-16):

- solid: ` WORD ` in `background` (white in `jccs-light`) on the role colour, `bold`. For verdicts (`PASSED`,
  `FAILED`, `ERROR`), limits (`ACCEPTED`, `REJECTED`), severities in detail panes and headers, the job state `failed`
  and the exit-code badge of a failed command.
- soft: `word` in the role colour on `boost`, no fill. For tags (`new`, `fixed`, `safe`, `custom`, `preview`,
  `addon:<name>`, `language off`, `stale`, `live`), the job states `queued`, `running`, `done`, `cancelled`, and the
  exit codes `0`, `10`, `84`.

| Pill            | Role              | Text       | Pill           | Role         | Text             |
|-----------------|-------------------|------------|----------------|--------------|------------------|
| fatal           | `fatal`           | `FATAL`    | `new`          | `new`        | `new`            |
| major           | `major`           | `MAJOR`    | `fixed`        | `fixed`      | `fixed`          |
| minor           | `minor`           | `MINOR`    | `safe`         | `pass`       | `safe`           |
| info            | `info`            | `INFO`     | `custom`       | `accent`     | `custom`         |
| review          | `review`          | `REVIEW`   | `preview`      | `warning`    | `preview`        |
| passed          | `pass`            | `✔ PASSED` | `addon:<name>` | `info`       | `addon:norm`     |
| failed          | `fail`            | `✘ FAILED` | `language off` | `text-muted` | `language off`   |
| error           | `error`           | `! ERROR`  | job running    | `accent`     | `running`        |
| limits accepted | `limits-accepted` | `ACCEPTED` | job failed     | `error`      | `failed` (solid) |
| limits rejected | `limits-rejected` | `REJECTED` | exit code      | by code      | `84`             |

- In table cells severities are the coloured word without fill (less noise in long lists); detail panes and headers
  use the solid pill.
- Exit-code badges: `0` in `pass`, `10` in `warning`, `84` in `fail`, other codes in `error` (solid).
- Badge counter `Counter`: `(3)` in `text-muted`, `bold` and `accent` when it counts unread or new items. A zero
  counter is hidden, except in tiles.
- Pills and counters are not focusable; their tooltips explain them (`safe: a safe fix exists, f previews it`).

### 5.7 Data table

`JccsTable` subclasses Textual `DataTable` (cursor type `row`, virtual rendering, plan 17 section 11).

```text
+- Findings - 12 of 15 shown (3 filtered) -------------------------------+
|  Sev v  Code        Location           Message                Fix New |   header: text-secondary, sort column bold
|> MAJOR  C-F4        src/parse.c:12:1   the body of 'parse'...          |   cursor row: selection
|* MINOR  C-L3:comma  src/parse.c:40:9   no space before a ...  safe new |   marked row: mark column
|  2 marked | sort: severity v | group: none                             |   status row: text-muted
+-------------------------------------------------------------------------+
```

- Columns: a 2-cell marker column (cursor `▶`, mark `●`) then the data columns. Each column declares a priority
  (1: never dropped; 2 and 3: dropped in this order when the width is short, plan 17 section 6.1), a minimum width
  and an alignment (section 3.9).
- Sorting: the sort column header is `bold` with `▲` / `▼`; `s` cycles, `S` reverses, a header click sorts and a
  second click reverses (plans 17 and 01).
- Multi-select: `m` or `Space` toggles the mark of the row; `Ctrl+A` marks every shown row; the status row says
  `N marked`; actions of the context menu apply to marked rows when there are some.
- Group rows (Findings `--group-by`): one line `▾ src/parse.c (6)` in `bold`, collapsible with `Enter` or a click.
- Zero values are drawn in `text-muted`; deltas carry their sign and arrow (`↑ 4`, `↓ 2`).
- States: focus (pane border heavy, cursor row bold), loading (old rows stay, status row `Loading…` with spinner),
  empty (`EmptyState` in place of the rows, header kept), error (`ErrorPanel` in place of the rows).
- Mouse: click selects, double-click opens, right-click opens the context menu, header click sorts, wheel scrolls.

### 5.8 Tree

`CheckTree` subclasses Textual `Tree` with a checkbox per node.

```text
v [-] functions                      tri-state: [x] all, [ ] none, [-] some children enabled
|  |- [x] C-F1  Coherence of functions   manual
|  |- [x] C-F4  Number of lines
|  `- [ ] C-F8  Comments inside a function
> [x] global_scope                   collapsed node
```

- Guides use the tree symbols of section 3.10, in `border`; a level indents by 2 cells plus the guide.
- `Space` or a click on the checkbox toggles; toggling a parent sets every child; a parent shows `[-]` when its
  children differ. `Enter`, `Right` expand; `Left` collapses or moves to the parent; double-click toggles expansion.
- A node with a pending change shows `•` in `warning` after its label until saved (Rules, plan 06); a read-only node
  (built-in rule file) is never disabled, only its edit actions are.
- Search (`/`) filters to matching nodes and their ancestors, matches `reverse`.

### 5.9 List with detail split

`ListDetail` is a primary list (a `JccsTable` or a `CheckTree`) with a detail pane, laid out by section 4.3; the
detail follows the cursor after 100 ms without a move (no flicker while scrolling).

```text
+- Findings --------------------------++- Detail ------------------+
| > row                                || MAJOR  C-F4  Number of... |
|   row                                || src/parse.c:12:1          |
+--------------------------------------++---------------------------+
```

- `Tab` moves focus between list and detail; the detail never takes focus on its own.
- `-narrow`: collapsed bar `▸ Detail: <summary of the cursor row>`, opened with `Enter` on the bar.

### 5.10 Form fields

Two densities (UIV-17): bar fields, one line, in filter bars and toolbars; form fields, a label column and a 3-line
`round` box, in the Run panel, editors and wizards. With `-short`, form fields become one line too.

```text
 rule [C-L3      ]                                bar field, focused brackets bold in focus colour
              Name  +-------------------------+   form field
                    | my_rule                 |
                    +-------------------------+
                    x must start with a letter     invalid: fail colour, symbol, message under the field
```

| Field            | Anatomy                                            | Keys and behaviour                                                                                                                                                                |
|------------------|----------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `TextField`      | value, placeholder in `italic` `text-muted`        | Suggestions from a list (codes, categories) shown inline in `text-muted`, `Right` accepts                                                                                         |
| `NumberField`    | `[ 25 ]  1..200  default 20`                       | Digits only; `Up`/`Down` change by 1, `PgUp`/`PgDn` by 10; out of range is invalid with the range in the message                                                                  |
| `EnumSelect`     | `[ json        v]`                                 | `Enter`/`Space`/click opens a dropdown (`round`, at most 10 rows), arrows move, typing jumps, `Enter` picks, `Escape` closes; inline radios `(•) a ( ) b` when 3 choices or fewer |
| `CheckField`     | `[x] Record in history`                            | `Space` or a click toggles; the only boolean control (no switch widget)                                                                                                           |
| `GlobListEditor` | one row per glob, `+ Add glob` row, match count    | `Enter` edits a row, `a` adds, `Delete` removes, `Ctrl+Up`/`Ctrl+Down` reorder; each glob validated; `matches 12 files` under the list, updated after 300 ms                      |
| `PathField`      | `[ ~/epitech/my_ls          ] [...]`               | `Tab` completes directories; `[...]` or `Ctrl+O` opens `FilePickerModal`; shows `~`-relative paths; a missing path is invalid or a `warning` per field                            |
| `MultilineField` | Textual `TextArea`, line numbers, at least 6 lines | Syntax colouring (`toml`, `ini`); `Tab` inserts spaces; `Ctrl+S` saves through the owner screen                                                                                   |

- Common states: focus (border heavy or bold brackets, text cursor `reverse`), invalid (border `fail`, message line
  `✘ <message>` under the field, the field keeps the bad value), disabled (section 5.1, the reason on the field's
  message line), changed (pending) `•` after the label, default value shown as `default 20` in `text-muted`.
- Validation runs on each change after 150 ms (plan 17 debounce) and on submit; a form's primary button is disabled
  while a field is invalid.

### 5.11 Buttons

`ActionButton` is one line, `[ Label ]` with 1-cell padding inside the brackets (Textual `Button` with `height: 1`,
`border: none`).

| Variant     | Colours                                   | Use                                                      |
|-------------|-------------------------------------------|----------------------------------------------------------|
| primary     | `background` on `accent`, `bold`          | The main action of a modal or form; at most one per view |
| secondary   | `text` on `boost`                         | Other actions, `Cancel`                                  |
| destructive | `background` on `fail`, `bold`            | Delete, forget, clean, roll back, discard                |
| disabled    | `text-disabled` on `panel`, not focusable | An action not possible now                               |

- Focus: `reverse` on top of the variant colours, and in monochrome `reverse bold`, so the focused button is visible
  in every mode. Hover: `boost` for secondary, a lighter fill otherwise. `Enter` and `Space` press; a press shows
  `bold` for 100 ms when animations are on.
- A disabled button states its reason in words next to the button group (`Save is off: 1 invalid field`) and in its
  tooltip (UIV-18).
- A button that runs a job shows a spinner in place of its label padding while the job runs, and is disabled until
  the job ends.

### 5.12 Filter bar

`FilterBar` is one line on `panel` made of bar fields, `CheckField`s and severity toggles, groups separated by `│`.
Severity toggles are checkboxes with their letter and count: `[x]F 0 [x]M 4 [x]m 8 [ ]i 3 [x]? 2`; the letter takes
its severity colour. With `-narrow` the bar keeps the toggles and the search field; other filters move to a `Filters`
dropdown (`EnumSelect` style list of fields).

### 5.13 Context menu and tooltip

```text
+------------------------------+
| Open file              Enter |
| Explain                    E |
| Copy location              y |
|------------------------------|
| Fix this                   f |
| Disable this rule            |    <- disabled: text-disabled, reason on hover and on the menu's last line
+------------------------------+
```

- `ContextMenu` opens at the pointer or under the selected row (plan 01 section 7), clamped to the screen, `round`
  border, `panel` background, keys right-aligned in `text-muted`. Arrows move, `Enter` runs, `Escape` closes; first
  letters jump. At most 12 entries visible, then it scrolls.
- Tooltip: `panel` background, `text`, padding `0 1`, at most 60 columns, wraps; appears after 500 ms (plan 01) and
  stays while the pointer is on the element.

### 5.14 Disabled reasons

A disabled control MUST give its reason outside the tooltip too: on the field's message line, next to a button group,
or on the last line of a menu (`Disable this rule: built-in rules are toggled in Rules`). The reason is a sentence
that names the missing condition (UIV-18).

### 5.15 Progress

```text
[##########################..............]  312/549  57%  0:21     ProgressBar (determinate)
/ Checking  analyze  120/300 files                                   Spinner with phase and count
+ download   1.2 s                                                   StepList: done
/ install                                                            current
- verify                                                             pending
[312/549]                                                            StepCounter, as jccs test prints it
```

- `ProgressBar`: fill `accent`, rest `border`, eighths at the fill end with the Unicode set; then `done/total`,
  percent, elapsed `m:ss`. Indeterminate jobs use `Spinner` instead.
- `Spinner`: frames of section 3.10, in `accent`, followed by the job title and its phase (plan 02 section 6).
- `StepList`: `✔` done in `success`, spinner current in `accent`, `○` pending in `text-muted`, `✘` failed in `fail`,
  `–` skipped in `text-muted`; the duration of each finished step on the right.
- `StepCounter`: `[n/N]`, the format of `jccs test` streaming output.
- The header shows a spinner and `N jobs` while jobs run (plan 01); the jobs panel shows each job's widget.

### 5.16 Charts

| Chart       | Anatomy                                                                                                                                                                                        | Characters                                  |
|-------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------|
| `Sparkline` | One line of levels, oldest left, `min`/`max`/`last` labels on the right                                                                                                                        | `CHART_LEVELS`, `ASCII_CHART_LEVELS`        |
| `BarChart`  | One row per item: label, bar, value; bars scaled to the largest, 40 cells max (`STATS_BAR_WIDTH`)                                                                                              | `STATS_BAR_CHARS` and eighths               |
| `RunChart`  | Block chart of `history --graph` data with a height: each column stacks full blocks and one partial block (eighth levels); y labels `max` and `min` on the left, first and last dates under it | `█` and `▁` to `▇`; ASCII `#` and `_.-:=+*` |

```text
 12 |        #
    |     #  ##   #
    |  #####_####_##
  0 |#################
     2026-11-02   2026-12-04
```

- `RunChart` height: 8 lines (`-tall`), 4 lines (`-short`); width follows the pane, newest runs that fit, as
  `history --graph`. The metric switch (plan 17 section 5.6) is a row of radios above it.
- Colours: counted series in `accent`; `severity` metric draws four series in their severity colours, each in its own
  band with its letter as label (`F`, `M`, `m`, `i`), never superimposed, so the series read without colour.
- Hover a column: the column turns `reverse` and the tooltip gives date, value and commit (plan 17); a click selects
  the run in the table below. Keyboard: `Left` and `Right` move a column cursor when the chart has focus.
- Empty: `EmptyState` (`No history yet...`); one run: a single column and the sentence `1 run: the trend starts with
  the next run.`

### 5.17 Gauge

```text
 Score  87 / 100  B   [##################################......|..]  fail-under 90
                       ^fill in the grade colour              ^threshold marker
```

- `ScoreGauge`: value, `/ 100`, grade letter `bold` (A to F, `sources/insights/score.py:GRADE_THRESHOLDS`), a 40-cell
  bar (`width - 40` when narrower), the threshold marker `┃` / `|` at `--fail-under` or `[score] fail_under` when set,
  and its label.
- Colour of the fill and the grade: A and B `pass`, C and D `warning`, E and F `fail`. Below the threshold the label
  reads `below fail-under 90`, so the state reads without colour.
- Not focusable; click opens Insights > Score.

### 5.18 Tile

```text
+- MAJOR ----+
|  4         |      count: bold, role colour; 0 in text-muted
|  +1 new    |      delta line: text-muted, new count in new colour
+------------+
```

- Overview severity tiles (plan 17 section 5.2): `FATAL`, `MAJOR`, `MINOR`, `INFO`, `REVIEW`, `HIDDEN`, `NEW`,
  `FIXED`; 14 columns wide, `$space-2` apart, one row when they fit, two rows otherwise. With `-short` the tile is
  one line: `MAJOR 4 (+1)`.
- Focusable and clickable (filters Findings, plan 17); focus `heavy`; loading shows a spinner in place of the count;
  no previous run shows `-` with the tooltip and delta line `no previous full run` (plan 17).

### 5.19 Card

`Card` is a titled `round` container on `surface` with an optional action row (`[ Open ]`) and an optional status
pill in the top border, right. Cards stack with `$gap-1` and never nest. Used for Overview blocks, Info sections,
Update channels, Init summary.

### 5.20 Source view

```text
  10 |   | }
  12 |M+ | int parse(char const *line)       <- current line: boost background, line number bold
  40 |m+ |     add(a , b);
                     ^^^                       <- column marker of the selected diagnostic, severity colour
```

- Gutter (plan 17 section 5.4): line number right-aligned in `text-muted`, one severity letter in its colour (the
  highest of the line), `+` in `pass` when a safe fix exists, then `│`. Syntax colours come from the theme's Rich
  syntax theme (`monokai` for dark themes, `default` for light ones; plain in monochrome).
- Current line: `boost` background and `bold` line number; selection: `selection` background. The selected
  diagnostic's span is underlined with `^` under the line in its severity colour, as the CLI excerpt does
  (`sources/outputs/terminal/renderer.py`).
- Stale file: a `warning` bar `File changed since the last check (r to re-run)` and markers in `text-muted`
  (plan 17).

### 5.21 Diff view

```text
@@ src/parse.c -40,1 +40,1 @@  C-L3:comma  [y] accepted       hunk header: bold; state word and mark
-    add(a , b);                                                 diff-remove on diff-remove-bg
+    add(a, b);                                                  diff-add on diff-add-bg
@@ src/main.c -3,1 +3,1 @@  C-G7  [ ] pending
@@ src/main.c -9,1 +9,1 @@  C-G7  [n] skipped                  skipped: whole hunk text-muted
```

- Unified format, one hunk per fix group (plan 17 section 5.4). Hunk states: `[ ] pending`, `[y] accepted` in
  `fixed`, `[n] skipped` in `text-muted`; the word is always shown.
- The current hunk has a `▶` / `>` marker in its header and a `heavy` left edge; `y`, `n`, `a` act on it (plan 01).
- Long lines scroll horizontally; whitespace changes show `·` for spaces and `→` for tabs in the changed span only
  (Unicode set; `.` and `>` in ASCII).

### 5.22 Output view

`OutputView` shows captured output (console, job logs, hook output) with its ANSI colours converted to Rich text.

```text
  [311/549] PASS  jartest/APPLICATION/Watch/...
! jccs: error: unknown flag --foo                                  stderr: gutter "!" in warning colour
  hint: run jccs check --help                                       match: reverse
                                                  following  End    <- follow pill, bottom right
```

- Stream tags (plan 02): stderr lines get the gutter `!`; stdout lines a blank gutter.
- Search (`/`): matches `reverse`, the current match `reverse bold`; `n`/`N` move; the match count is shown in the
  view's status row.
- Follow tail: on by default for running jobs; scrolling up pauses it and shows the soft pill `paused  End follows`;
  `End` resumes. At most 5 000 lines kept (plan 01); older lines drop with a first line `… 1 204 earlier lines`.
- In monochrome the ANSI colours are dropped, bold and underline kept.

### 5.23 Splitter

One cell: `│` vertical, `─` horizontal, in `border`; hover and drag `┃` / `━` in `focus` (`#` and `=` in ASCII);
behaviour of plan 17 section 6.2.

### 5.24 Drawer and modal frames

Drawers: `panel` background, inner edge `solid`, title row `Name  key  ✕` with the name `bold`. Modals: `double`
border in `accent` (in `fail` for destructive confirmations), title in the border, `panel` background, buttons on the
last line (section 4.5). Focus is trapped inside (plan 01 UIN-04).

### 5.25 Key-hint chip

`KeyChip`: key in `accent` `bold`, label in `text-secondary`, as one clickable unit; key names are written as in the
keymap (`Ctrl+S`, `Enter`, `?`). Chips appear in the footer, drawer and modal hint rows, empty states and the help
screen.

### 5.26 Empty-state block

```text
                No finding matches the filters.
                x clears them.                       [ Clear filters ]
```

- `EmptyState`: a first line in `bold`, a second line with the next action and its key, and an optional button;
  centred in its pane; never an illustration. Wording in section 7.5.

### 5.27 Error panel

```text
+- x Cannot read the history store --------------------------------+
| ~/.local/share/jccs/history.sqlite is locked by another process. |
| hint: close the other jccs command, then retry.                  |
| [ Retry ]  [ Run doctor ]  [ Copy ]                              |
+------------------------------------------------------------------+
```

- `ErrorPanel`: `round` border in `error`, title `✘ <what happened>`, body why, `hint:` line (the CLI `hint:` prefix),
  buttons: retry when it makes sense, `Run doctor` when doctor has a check for it, `Copy` (message and hint as text),
  `Show log` when a job log exists. It replaces the content of the pane that failed; the rest of the screen stays
  usable. `ErrorModal` (plan 01) uses the same body.

## 6. Motion and feedback

### 6.1 Spinners and progress

- A spinner appears only when a job has run for 200 ms, so fast jobs never flicker. Frames change every 100 ms
  (Unicode) or 125 ms (ASCII).
- Progress bars refresh at most 10 times per second; elapsed clocks once per second.

### 6.2 Highlights

- Rows that appear in a live update (plan 17 section 7.1) get a `new` tint (`$jccs-new 25%` blended over the row
  background) for 5 s: full for 3 s, then fading in 4 steps of 500 ms. In monochrome the row is `bold` for 5 s. The
  `new` tag stays until the next run.
- A tile or counter whose value changes is `bold` for 2 s.
- A row that disappears is removed at once; the cursor moves to the next row (plan 17 keeps the selection by
  fingerprint when the row survives).

### 6.3 Toast timing

| Severity      | Shown for | Notes                                                |
|---------------|-----------|------------------------------------------------------|
| `information` | 4 s       | plan 17 section 7.2                                  |
| `success`     | 4 s       |                                                      |
| `warning`     | 6 s       |                                                      |
| `error`       | 10 s      | also opens `ErrorModal` for write failures (plan 17) |

Hover pauses the countdown. Every toast stays in the notifications drawer (plan 01). These times supersede the single
4 s of plan 17 section 7.2 for warnings and errors (UIV-20).

### 6.4 Reduced motion

Animations are off when any of these holds: `[ui] animations = false` (global configuration, default `true`),
`--no-color` or `NO_COLOR`, `TEXTUAL_ANIMATIONS=none`. The app then sets `App.animation_level = "none"` and (UIV-21):

- spinners become a static `…` / `...` followed by the elapsed time, updated once per second (`Checking… 3 s`);
- the new-row tint is shown for 5 s without fade, then removed in one step;
- drawers, modals and scrolls move in one step (no slide, no smooth scroll);
- the button press flash is off.

With animations on, drawers slide in over 150 ms and scroll commands animate over 100 ms; nothing else moves.

### 6.5 Redraw budget

- Key press to repaint within 50 ms (plan 17 section 11); no handler waits on JCCS code.
- Captured output is appended in batches every 50 ms (plan 02 section 5); tables update in one batch per report.
- Only the widgets whose data changed refresh; the header refreshes on job and run events and once per second while a
  job runs.
- Idle (no job, no hover): no timer runs; CPU use stays below 1%.

## 7. Copywriting

### 7.1 General

- English, sentence case everywhere except the CLI uppercase words (section 3.9): `Run options`, not `Run Options`.
- Buttons and menu entries start with a verb and name their object when it is not obvious: `Apply 3 fixes`,
  `Delete 2 backups`, `Save`, `Cancel`. Never `OK` or `Yes`.
- No exclamation marks, no `please`, no `successfully`; past tense for results (`3 fixes written`).
- Counts agree in number: `1 finding`, `2 findings`, `0 findings`; the word `findings` counts counted diagnostics,
  `To review` counts review items, as in the CLI summary.

### 7.2 Numbers, dates and durations

| Value          | Format                                                                                                          | Example                                               |
|----------------|-----------------------------------------------------------------------------------------------------------------|-------------------------------------------------------|
| Integers       | Digits, no thousands separator (copies back to the CLI)                                                         | `10432`                                               |
| Percentages    | Integer and `%`                                                                                                 | `57%`                                                 |
| Density        | One decimal and the unit                                                                                        | `1.5 per kLOC`                                        |
| Sizes          | Base 1024, one decimal above 1 KiB                                                                              | `812 B`, `12.4 KiB`, `3.1 MiB`                        |
| Dates          | Local time `YYYY-MM-DD HH:MM`                                                                                   | `2026-12-04 10:12`                                    |
| Times today    | `HH:MM:SS` in the header and the jobs panel only                                                                | `10:12:04`                                            |
| Durations      | below 10 s two significant digits; below 60 s integer seconds; then minutes and seconds; then hours and minutes | `0.42 s`, `3.1 s`, `42 s`, `2 min 05 s`, `1 h 02 min` |
| Running clocks | `m:ss`, `h:mm:ss` from one hour                                                                                 | `0:21` (plan 02 jobs panel)                           |
| Deltas         | Sign and arrow                                                                                                  | `↑ 4`, `↓ 2`, `→ 0`                                   |

Relative dates (`2 min ago`) appear only in tooltips, next to the absolute date. `sources/ui/text.py` holds one
function per row of this table; screens never format values themselves (UIV-22).

### 7.3 Paths

- Inside the open project, paths are relative to the project root (`src/parse.c`), as in the CLI output.
- Outside it, paths under the home directory start with `~/`; others are absolute.
- Copy actions (`y`, `Copy path`) copy the absolute path; the shown path never contains a trailing `/` except for
  the root `/`.

### 7.4 Errors

An error has three parts, in this order (UIV-22):

1. What happened, as the title: `Cannot write .JCCS/.jccs.ini`.
2. Why, one sentence with the system message: `Permission denied.`
3. What to do, as a `hint:` line: `hint: check the permissions of .JCCS/, or run jccs doctor.`

Errors from a command keep the CLI text (`jccs: error: ...`, `hint: ...`) verbatim in the body, so the UI and the
terminal say the same thing.

### 7.5 Empty states

Pattern: `No <things> yet.` or `No <thing> matches <the filters>.` then the next action with its key.

| Case               | Text                                                                                |
|--------------------|-------------------------------------------------------------------------------------|
| Nothing exists yet | `No project yet. Press a to add one, or run jccs check inside a project.` (plan 17) |
| Filters hide all   | `No finding matches the filters. x clears them.` (plan 17)                          |
| Success            | `No finding. The project passes.` (plan 17)                                         |
| Not available      | `No history yet. Each jccs check run is recorded here.` (plan 17)                   |

### 7.6 Confirmations

- Title: a question with the verb and the count: `Delete 3 backups?`.
- Body: the items affected (at most 10 names, then `and 4 more`), what is kept, and `This cannot be undone.` when no
  journal or backup keeps the old state; when one does, how to undo it: `A journal is kept (jccs check --rollback).`
  (plan 17).
- Buttons: `Cancel` and the verb of the title (`Delete 3 backups`); default button per plan 01 UIN-07.

## 8. Accessibility

### 8.1 Contrast targets

Contrast ratios use the WCAG 2.x relative luminance formula on the hex values of section 3.2. `JT_UI_JCCS_Theme`
computes them from `sources/ui/themes.py` and fails below a target (UIV-03).

| Target | Pair                                                                                                                          | Minimum                    | dark        | light       | high-contrast |
|--------|-------------------------------------------------------------------------------------------------------------------------------|----------------------------|-------------|-------------|---------------|
| T1     | `text` on `background`, `surface`, `panel`, `boost`, `selection`                                                              | 7.0                        | 10.32       | 12.82       | 17.40         |
| T2     | `text-secondary`, `accent`, severities, `review`, `new`, `fixed`, `fail`, `error`, `link` on `background`, `surface`, `panel` | 4.5 (7.0 in high-contrast) | 5.63        | 4.95        | 8.01          |
| T3     | The same colours on `boost` and on `selection` (high-contrast: `boost` only, selected words are black)                        | 4.5 (7.0 in high-contrast) | 4.58        | 4.55        | 7.17          |
| T4     | `text-muted` on `background`, `surface`, `panel`                                                                              | 4.5                        | 5.37        | 5.38        | 13.77         |
| T5     | `text-disabled` on `background`, `surface`                                                                                    | 3.0                        | 3.77        | 3.73        | 8.63          |
| T6     | `border` on `background`, `surface`; `focus` on every layer                                                                   | 3.0; 4.5                   | 3.17; 5.52  | 3.73; 4.97  | 21.00; 16.21  |
| T7     | Solid pill text on its fill                                                                                                   | 4.5                        | 6.68        | 5.60        | 8.65          |
| T8     | `diff-add`, `diff-remove` on their backgrounds; `text` on them                                                                | 4.5; 7.0                   | 7.05; 11.78 | 6.64; 13.78 | 7.95; 15.78   |

Values are the measured minimum of each row; the high-contrast theme reaches 7.0 on every text pair.

### 8.2 Focus, keyboard and colour

- Focus is visible in every theme and in monochrome by a shape change (heavy border, brackets, `reverse` button),
  never by colour alone (UIV-15).
- Every component of section 5 is reachable with `Tab` or its screen's keys; non-focusable components (pills, gauges,
  charts without a cursor, tooltips) only repeat information available in a focusable one.
- No colour-only signal (plan 17 UI-12): severities carry a word or letter, verdicts a word and a symbol, tags a
  word, diffs `+` and `-`, focus a shape, selection a marker. Monochrome snapshots enforce it (section 12).

### 8.3 Screen readers and large terminals

- Terminal screen readers read the screen buffer; Textual exposes no accessibility tree. The UI keeps text linear
  where it can (labels before values, one item per line) and the command line stays the accessible path: every UI
  action has its `jccs` command (plan 00 UIC-01), shown in the jobs panel and copyable.
- `[ui] animations = false` removes the redraws that make screen readers repeat lines.
- Large terminals and zoom: the layout depends only on cells; a zoomed terminal is a smaller grid and follows the
  breakpoints of section 4.1. Above 200 columns, tables give the extra width to the message column and prose keeps at
  most 100 columns per line in detail panes for readability.

## 9. Theming

### 9.1 Choosing a theme

Order (plan 17 section 2): `--theme`, then `[ui] theme` of the global configuration, then `jccs-dark`. The names
accepted: `jccs-dark`, `jccs-light`, `jccs-high-contrast`, `jccs-ansi` (section 3.5), every Textual built-in theme,
and user themes (section 9.2). On a 16-colour terminal a JCCS theme becomes `jccs-ansi` automatically; a Textual theme
stays as chosen.

### 9.2 User themes

User themes are TOML files in `<global>/ui/themes/<name>.toml`, read with `tomllib` at start (UIV-23):

```toml
[theme]
name = "my-dark"          # MUST equal the file stem
base = "jccs-dark"        # roles not given come from this theme (a JCCS theme)
dark = true

[colors]
background = "#101010"
accent = "#ff9900"
major = "#ff5555"
```

- Keys of `[colors]` are the role names of section 3.1; values are `#rrggbb`.
- An unknown key or an invalid value is a warning at start naming the file and the key; the theme still loads with
  the other values. A file without `[theme] name`, with a name that differs from the stem, or with the name of a
  built-in theme is refused with a warning.
- User themes are not checked against the contrast targets; System > Info lists the targets they miss as warnings.
- `.tcss` theme files are rejected: CSS can change layout and sizes, which the snapshots and the breakpoints rely on;
  TOML can change colours only.

### 9.3 Live switch

- The palette entries `Theme: <name>` (plan 01 section 10) apply a theme at once (`App.theme`); no restart, no
  reload of data. The choice is kept as the theme override of `state.json` (ui/01 UIN-08,
  `sources/ui/app.py:JccsApp.choose_theme`) and wins over `[ui] theme` at the next start.
- `Save theme as default` writes `[ui] theme` (plan 17 section 9.3).
- `Monochrome: on` and `Monochrome: off` toggle the `-mono` class and the derived theme `jccs-mono` (every role set
  to the terminal default colours) for the session; `--no-color` and `NO_COLOR` start with it on and it cannot be
  turned off then (UIV-24). This is the `Monochrome` toggle that plan 00 maps to `--no-color`.
- `Symbols: unicode` and `Symbols: ascii` switch the symbol set for the session; borders follow.

## 10. Visual examples

### 10.1 Findings at 120x40, jccs-dark, Unicode

Each line is one row of the screen (trailing blanks trimmed). The Findings pane has focus (heavy border); a live run
just added 3 findings.

```text
 jccs 2.2.0 │ ~/epitech/my_ls │ run #3 10:12:04 0.42 s │ ✘ FAILED 12 │ limits REJECTED │ ● live │ ⠹ 1 job │ (2) │ ?
 0 Projects   1 Overview   2 Findings   3 Rules   4 Insights •   5 Fixes   6 Live   7 Project   8 System
───────────────────────────━━━━━━━━━━───────────────────────────────────────────────────────────────────────────────────
 Severity [x]F 0 [x]M 4 [x]m 8 [ ]i 3 [x]? 2 │ rule [C-        ] │ path [src/*      ] │ search [         ] │ [ ] new
┏━ Findings ─ 9 of 15 shown (6 filtered) ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓╭─ Detail ──────────────────────────────────╮
┃  Sev ▼  Code        Location           Message                 Fix  New ┃│ MAJOR  C-F4  Number of lines              │
┃▶ MAJOR  C-F4        src/parse.c:12:1   the body of 'parse' is…          ┃│ src/parse.c:12:1                          │
┃  MAJOR  C-F4        src/main.c:30:1    the body of 'main' is …          ┃│                                           │
┃  MAJOR  C-O3        src/parse.c:1:1    6 functions in this fi…          ┃│ the body of 'parse' is 27 lines long      │
┃● MAJOR  C-G1        include/my.h:1:1   missing or wrong Epite… safe     ┃│ (max 20)                                  │
┃  MINOR  C-L3:comma  src/parse.c:40:9   no space before a comm… safe new ┃│                                           │
┃● MINOR  C-L3:comma  src/parse.c:52:14  no space before a comm… safe new ┃│ Why                                       │
┃  MINOR  C-G7        src/main.c:3:18    trailing space(s)       safe     ┃│ A short function does one thing and       │
┃  MINOR  C-L2        src/list.c:8:1     indentation is 3 space… safe new ┃│ can be read without scrolling.            │
┃  REVIEW C-F1        src/parse.c:12:1   'parse' may do more th…          ┃│                                           │
┃                                                                         ┃│ Fix                                       │
┃                                                                         ┃│ No safe fix. Move steps into helpers.     │
┃                                                                         ┃│                                           │
┃                                                                         ┃│ Source                                    │
┃                                                                         ┃│  11 │   │ }                               │
┃                                                                         ┃│  12 │M  │ int parse(char const *line)     │
┃                                                                         ┃│  13 │   │ {                               │
┃                                                                         ┃│                                           │
┃                                                                         ┃│ [ Open file ]  [ Explain ]                │
┃                                                                         ┃│                                           │
┃                                                                         ┃│ Enter open  E explain  y copy             │
┃                                                                         ┃│                                           │
┃                                                                         ┃│                                           │
┃                                                                         ┃│                                           │
┃                                                                         ┃│                                           │
┃                                                                         ┃│                                           │
┃                                                                         ┃│                                           │
┃                                                                         ┃│                                           │
┃                                                                         ┃│                                           │
┃                                                                         ┃│                                           │
┃                                                                         ┃│                                           │
┃  2 marked │ sort: severity ▼ │ group: none                              ┃│                                           │
┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛╰───────────────────────────────────────────╯
 10:12:05  ! 3 new findings: C-L3 x2, C-L2                                                             N all (2 unread)
 ↑↓ move  Enter open  m mark  s sort  / search  x clear  . menu │ r run  R options  : console  ? help  q back
```

- Header line: `panel`; `jccs 2.2.0` in `accent` `bold`; path `text`; run part `text-muted`; `✘ FAILED 12` solid
  `fail` pill; `limits REJECTED` solid `limits-rejected` pill; `● live` in `review`; `⠹ 1 job` spinner in `accent`;
  `(2)` counter in `accent`.
- Tab bar: `panel`; digits `text-muted`; labels `text-secondary`; `2 Findings` in `accent` `bold underline` with `━`
  under it; `•` in `warning`.
- Filter bar: `panel`; severity letters in their colours; fields on `boost`.
- Findings pane: `surface`; `heavy` border in `focus`; header row `text-secondary`, `Sev ▼` `bold`; cursor row on
  `selection`; severity words in their colours; codes `bold`; `safe` soft `pass` pill; `new` soft `new` pill, and the
  three new rows tinted `new` for 5 s; status row `text-muted`.
- Detail pane: `surface`; `round` border in `border`; `MAJOR` solid pill; section titles `bold`; gutter
  `text-muted`, `M` in `major`; secondary buttons.
- Notification line: `panel`; time `text-muted`; `!` and text in `warning`; `N all (2 unread)` in `link`.
- Footer: `panel`; keys `accent` `bold`; labels `text-secondary`.

### 10.2 Findings at 80x24, ASCII symbol set

`-narrow` and `-short`: compact tab bar, no detail pane (collapsed bar), notification line folded, fewer hints.

```text
 jccs 2.2.0 | ~/epitech/my_ls | #3 | x FAILED 12 | limits REJECTED | (2) | ?
 0  1  2 Findings  3  4 *  5  6  7  8
-------==========---------------------------------------------------------------
 [x]F 0 [x]M 4 [x]m 8 [ ]i 3 [x]? 2 | search [          ] | [ ] new | x clear
+= Findings - 9 of 15 (6 filtered) ============================================+
#  Sev v  Code        Location           Message                               #
#> MAJOR  C-F4        src/parse.c:12:1   the body of 'parse' is 27 lines...    #
#  MAJOR  C-F4        src/main.c:30:1    the body of 'main' is 24 lines ...    #
#  MAJOR  C-O3        src/parse.c:1:1    6 functions in this file (max 5)      #
#* MAJOR  C-G1        include/my.h:1:1   missing or wrong Epitech header       #
#  MINOR  C-L3:comma  src/parse.c:40:9   no space before a comma and one...    #
#* MINOR  C-L3:comma  src/parse.c:52:14  no space before a comma and one...    #
#  MINOR  C-G7        src/main.c:3:18    trailing space(s)                     #
#  MINOR  C-L2        src/list.c:8:1     indentation is 3 spaces (expect...    #
#  REVIEW C-F1        src/parse.c:12:1   'parse' may do more than one thing    #
#                                                                              #
#                                                                              #
#                                                                              #
#                                                                              #
#                                                                              #
#                                                                              #
+==============================================================================+
 > Detail: MAJOR C-F4 Number of lines, src/parse.c:12:1          click or Enter
 Enter open  m mark  / search  x clear  r run  : console  ? help  q back
```

### 10.3 Findings at 80x24, monochrome

The same screen with `--no-color` and the Unicode set, followed by its attribute map, one character per cell: `B`
bold, `R` reverse, `U` bold and underline, `.` plain. The text is what `screen_text` snapshots (plan 17 section 14);
the map is what the monochrome attribute snapshots of UIV-25 record.

```text
 jccs 2.2.0 │ ~/epitech/my_ls │ #3 │ ✘ FAILED 12 │ limits REJECTED │ (2) │ ?
 0  1  2 Findings  3  4 •  5  6  7  8
───────━━━━━━━━━━───────────────────────────────────────────────────────────────
 [x]F 0 [x]M 4 [x]m 8 [ ]i 3 [x]? 2 │ search [          ] │ [ ] new │ x clear
┏━ Findings ─ 9 of 15 (6 filtered) ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃  Sev ▼  Code        Location           Message                               ┃
┃▶ MAJOR  C-F4        src/parse.c:12:1   the body of 'parse' is 27 lines l…    ┃
┃  MAJOR  C-F4        src/main.c:30:1    the body of 'main' is 24 lines lo…    ┃
┃  MAJOR  C-O3        src/parse.c:1:1    6 functions in this file (max 5)      ┃
┃● MAJOR  C-G1        include/my.h:1:1   missing or wrong Epitech header       ┃
┃  MINOR  C-L3:comma  src/parse.c:40:9   no space before a comma and one s…    ┃
┃● MINOR  C-L3:comma  src/parse.c:52:14  no space before a comma and one s…    ┃
┃  MINOR  C-G7        src/main.c:3:18    trailing space(s)                     ┃
┃  MINOR  C-L2        src/list.c:8:1     indentation is 3 spaces (expected…    ┃
┃  REVIEW C-F1        src/parse.c:12:1   'parse' may do more than one thing    ┃
┃                                                                              ┃
┃                                                                              ┃
┃                                                                              ┃
┃                                                                              ┃
┃                                                                              ┃
┃                                                                              ┃
┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛
 ▸ Detail: MAJOR C-F4 Number of lines, src/parse.c:12:1          click or Enter
 Enter open  m mark  / search  x clear  r run  : console  ? help  q back
```

```text
.BBBBBBBBBB.........................RRRRRRRRRRRRR.RRRRRRRRRRRRRRRRR.............
.......UUUUUUUUUU...............................................................
.......BBBBBBBBBB...............................................................
.BBBBBB.BBBBBB.BBBBBB........BBBBBB.............................................
BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB.............................................
...BBBBB........................................................................
.RRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRR.
...BBBBB..BBBB..................................................................
...BBBBB..BBBB..................................................................
...BBBBB..BBBB..................................................................
..........BBBBBBBBBB............................................................
..........BBBBBBBBBB............................................................
..........BBBB..................................................................
..........BBBB..................................................................
..........BBBB..................................................................
................................................................................
................................................................................
................................................................................
................................................................................
................................................................................
................................................................................
................................................................................
.BBBBBBBBB......................................................................
.BBBBB.......B.......B.........B........B......B..........B.......B.............
```

## 11. Decisions

| ID       | Topic              | Decision                                                                                                                         | Status      |
|----------|--------------------|----------------------------------------------------------------------------------------------------------------------------------|-------------|
| `UIV-01` | Single source      | Screen plans use the components and tokens of this plan by name and define none of their own                                     | partial     |
| `UIV-02` | Colour roles       | 32 roles as Textual variables `$jccs-*` built in `sources/ui/themes.py`; no literal colour in `.tcss` files                      | implemented |
| `UIV-03` | Theme values       | Hex values of section 3.2 for the three JCCS themes; contrast targets T1 to T8 tested                                            | partial     |
| `UIV-04` | Severity hues      | CLI hues (fatal magenta, major red, minor yellow); info is slate blue instead of the CLI green, so it never reads as a pass      | implemented |
| `UIV-05` | Textual themes     | `jccs-*` variables derived from any Textual theme (section 3.4); supersedes the mapping sentence of `UI-11`                      | implemented |
| `UIV-06` | Fallbacks          | Truecolor values, Rich downgrade for 256 colours, derived `jccs-ansi` for 16 colours, `-mono` attribute rules for monochrome     | partial     |
| `UIV-07` | Spacing            | Cells and lines only: 0, 1, 2, 4 columns; 0, 1 lines; no vertical padding inside panes                                           | partial     |
| `UIV-08` | Borders            | `round` panes, `heavy` focus, `double` modals, `solid` drawer edges, Textual `ascii` with the ASCII set                          | partial     |
| `UIV-09` | Typography         | `bold`, `underline`, `reverse` carry meaning; `dim` and `italic` never do; uppercase for CLI words only                          | partial     |
| `UIV-10` | Symbols            | Unicode and ASCII sets with the same keys, `[ui] symbols = auto, unicode, ascii`, CLI constants reused, no Nerd Font glyphs      | partial     |
| `UIV-11` | Breakpoints        | Textual breakpoints: `-narrow` < 100, `-medium` < 120, `-wide` < 160, `-xwide`; `-short` < 30 lines; refines `UI-13`             | accepted    |
| `UIV-12` | Narrow tab bar     | Below 100 columns inactive tabs show their digit only                                                                            | accepted    |
| `UIV-13` | Drawers and modals | Sizes of sections 4.4 and 4.5; drawers cover the content; full width or full screen when narrow                                  | partial     |
| `UIV-14` | Truncation         | End ellipsis for text, middle for paths, never for codes, numbers and severities; full text in a tooltip and a non-tooltip place | partial     |
| `UIV-15` | States             | One state model (section 5.1) for every component; focus and selection always shown by a shape or a marker                       | partial     |
| `UIV-16` | Pills              | Solid pills for verdicts, limits and severities in details; soft pills for tags and job states; the word is always present       | partial     |
| `UIV-17` | Fields             | One-line bar fields and 3-line form fields; checkboxes are the only boolean control                                              | implemented |
| `UIV-18` | Disabled controls  | Disabled controls give their reason in words outside the tooltip                                                                 | partial     |
| `UIV-19` | Charts             | `Sparkline`, `BarChart`, `RunChart` reuse the CLI chart characters; severity series in separate bands                            | implemented |
| `UIV-20` | Motion and toasts  | Spinner after 200 ms, 5 s new-row tint, toasts 4, 6, 10 s by severity; supersedes the single 4 s of plan 17 section 7.2          | partial     |
| `UIV-21` | Reduced motion     | `[ui] animations`, `--no-color`, `NO_COLOR`, `TEXTUAL_ANIMATIONS=none` turn animations off; spinners become text                 | partial     |
| `UIV-22` | Copywriting        | Formats of section 7 in `sources/ui/text.py`; errors in three parts with the CLI `hint:` line                                    | implemented |
| `UIV-23` | User themes        | TOML files in `<global>/ui/themes/`, colours only, based on a JCCS theme; `.tcss` theme files rejected                           | accepted    |
| `UIV-24` | Live switch        | Palette switches theme, monochrome and symbols for the session; `Save theme as default` writes `[ui] theme`                      | partial     |
| `UIV-25` | Visual tests       | Every component has a monochrome text-and-attribute snapshot and a `jccs-dark` snapshot; themes pass the contrast test           | partial     |

## 12. Invariants and limits

INVARIANT: every component of section 5 has a monochrome rendering whose text and attributes alone carry every state
           (no test yet: TODO below).
INVARIANT: the three JCCS themes meet the contrast targets of section 8.1 (values of `sources/ui/themes.py`; no test
           yet: TODO below).
INVARIANT: no `.tcss` file under `sources/ui/styles/` contains a literal colour (no test yet: TODO below).
INVARIANT: both symbol sets define the same keys, the ASCII set is 7-bit, and every glyph is one cell wide
           (`sources/ui/symbols.py`; no test yet: TODO below).
INVARIANT: a focus or selection change never changes the size of a widget (`round` and `heavy` share cells).
INVARIANT: every text cut by truncation is available in full outside its tooltip (no test yet).
LIMIT:     contrast is computed on hex values; the terminal's own palette, transparency and font rendering change what
           the user sees, and `jccs-ansi` takes the terminal palette as it is.
LIMIT:     the 256-colour indexes of section 3.5 are what Rich's downgrade is expected to give; the test checks the
           contrast after downgrade, not the indexes.
LIMIT:     Textual built-in themes and user themes are not held to the contrast targets.
LIMIT:     italic and dim are unsupported or unreadable in some terminals; they never carry meaning here.
LIMIT:     Textual exposes no accessibility tree; screen reader users are served by the command line (section 8.3).
LIMIT:     the 120-column mockups of section 10 exceed the 100-character diagram width of `devs/docs/STYLE.md`
           section 8: they are screens at real size, not diagrams.
TODO:      the groups `JT_UI_JCCS_Theme` (contrast targets, also after the 256-colour downgrade; no literal colour in
           `.tcss`), `JT_UI_JCCS_Components` (monochrome snapshots per state) and `JT_UI_JCCS_Symbols`, listed in
           `11-testing.md` (UIV-03, UIV-25): none exists, so the invariants above have no test.
TODO:      the components of section 5.2 whose Code is `-` (UIV-01): screens build them from Textual widgets.
TODO:      `$space-*` and `$gap-*` variables in the `.tcss` files (UIV-07): they use literal cells.
TODO:      `round` pane borders with a `heavy` focused border and Textual `ascii` borders with the ASCII set (UIV-08):
           panes are split by `solid` rules, drawer edges are `heavy`, no border follows the symbol set.
TODO:      a word or symbol for a suppressed row of Findings (UIV-09): its severity cell is only `dim strike`
           (`sources/ui/tabs/findings/pane.py:Pane._fill_table`).
TODO:      reuse the CLI chart and bar constants (`CHART_LEVELS`, `STATS_BAR_CHARS`) in `sources/ui/symbols.py`, which
           copies their glyphs (UIV-10).
TODO:      Textual breakpoints (UIV-11): widgets test the width themselves (run panel and Explain viewer below 100
           columns, tab bar and rule editor below 120).
TODO:      inactive tabs reduced to their digit below 100 columns (UIV-12): the tab bar only shortens its labels
           below 120 (`sources/ui/shell/bars.py:TabBar`).
TODO:      modal sizes of section 4.5 and the `min(..., width - 40)` drawer widths (UIV-13): modals use the `dialog`
           widths of `sources/ui/styles/app.tcss` (72 or 110 columns, or 95%), drawers a fixed size.
TODO:      middle truncation of paths (UIV-14): `sources/ui/text.py:truncate` cuts at the end only.
TODO:      the cursor marker column (`▶` / `>`) of tables and the shared loading, empty and error blocks of section
           5.1 (UIV-15).
TODO:      solid and soft `StatusPill` variants and the `Counter` (UIV-16): verdicts and severities are bold words.
TODO:      disabled reasons outside the tooltip for every control (UIV-18): the Project > Addons buttons give theirs
           in the tooltip only (`config_refusal`).
TODO:      toast times by severity, the 200 ms spinner delay and the 5 s new-row tint (UIV-20): every toast shows for
           4 s (`sources/ui/app.py:JccsApp.toast`).
TODO:      static spinners when animations are off (UIV-21): the live spinner still turns with `animation_level`
           `none`.
TODO:      automatic switch to `jccs-ansi` on a 16-colour terminal (UIV-06): it is only selectable by name.
TODO:      user themes of section 9.2 (UIV-23).
TODO:      palette entries `Save theme as default`, `Monochrome: on` / `off` with the `jccs-mono` theme, and
           `Symbols: unicode` / `ascii` (UIV-24).
TODO:      monochrome attribute snapshots and `jccs-dark` snapshots of every component (UIV-25): `JT_UI_JCCS_Visual`
           compares the text of each tab only.

## 13. Open questions

1. Should the UI offer a `nerd` symbol set like `prompt --symbols nerd`, with a width check at start? Proposed: no in
   2.2.0 (UIV-10).
2. Should the CLI text output move info from green to the slate blue of UIV-04 (plan 08), so both read the same?
   Proposed: yes, in a separate change of `sources/outputs/terminal/style.py:Style.severity`.
3. Should `jccs ui` pick `jccs-light` automatically from the terminal background (OSC 11 query) when no theme is set?
   Proposed: deferred; detection is unreliable inside `tmux`.
4. Should user themes be allowed per project (`.JCCS/ui/themes/`)? Proposed: no; `[ui]` is global-only (CFG-17).
