# registries

Code:    sources/registries/, sources/rules/primitives/registry.py, sources/fixers/names.py
Plans:   devs/plans/21-extension-registries.md, devs/plans/18-addon-system.md
Checked: 2026-12-11

The generic registry of named items (primitives, fixer names) keyed by qualified names `<package>:<name>`.

## 1. Responsibility

`sources/registries/registry.py` holds `Registry[T]`: items of one sort, registered by a package under a bare name,
looked up by qualified name or resolved from a name as a rule file writes it (plan 21 §2, §3). A registry is filled
once, vanilla first, then frozen.

- It imports only the standard library (`difflib`, `dataclasses`). Any package MAY import it.
- It knows nothing about what it holds: the primitive registry and the fixer-name registry are built by their own
  packages (section 4).
- `sources/registries/__init__.py` is empty.

## 2. Files

| File          | Holds                                                                                   |
|---------------|-----------------------------------------------------------------------------------------|
| `registry.py` | `Registry`, `Entry`, `RegistryError`, `split_qualified`, `VANILLA_PACKAGE`, `QUALIFIER` |

## 3. Names and resolution

| Symbol                  | Value or role                                                                  |
|-------------------------|--------------------------------------------------------------------------------|
| `VANILLA_PACKAGE`       | `jccs`: the package of everything shipped with JCCS (REG-02)                   |
| `QUALIFIER`             | `:`, the separator of `<package>:<name>`                                       |
| `split_qualified(name)` | `(package, bare)` for `jccs:text_regex`, `(None, bare)` for `text_regex`       |
| `Entry`                 | Frozen: `package`, `name`, `item`, `origin`; `qualified` is `<package>:<name>` |
| `RegistryError`         | `ValueError` with `suggestions`, close qualified names for an unknown name     |

`Registry` members:

| Member                                   | Behaviour                                                                                 |
|------------------------------------------|-------------------------------------------------------------------------------------------|
| `register(package, name, item, origin=)` | Adds an entry; refused when frozen or when the qualified name exists (`RegistryError`)    |
| `freeze()`                               | Closes registration, returns the registry                                                 |
| `entry(qualified)`, `get(qualified)`     | Entry or item of a qualified name; unknown: `RegistryError` with suggestions              |
| `resolve(name, packages=)`               | A qualified name as is; a bare name in each package of `packages`, in order (REG-03)      |
| `items(package=None)`                    | Entries in registration order, optionally of one package                                  |
| `suggestions(name)`                      | Up to two qualified names whose bare part is close to the bare part of `name` (`difflib`) |
| `in`                                     | Whether a qualified name is registered                                                    |

`origin` is `builtin`, `addon:<name>` or `custom` (REG-07), the same values as `RuleDefinition.origin`
(`devs/docs/sources/rules.md` §4.4).

The rule loader resolves bare names in `RuleFileReader._search_packages`: `(jccs,)` for a vanilla or custom rule,
`(<addon>, jccs)` for a rule of an addon. A name resolved in `jccs` is stored bare in `CheckDefinition.kind` and
`fix_kind`; a name of another package is stored qualified.

## 4. Registries built on it

| Registry                                                  | Holds                 | Built by                                         |
|-----------------------------------------------------------|-----------------------|--------------------------------------------------|
| `sources/rules/primitives/registry.py:PRIMITIVE_REGISTRY` | `Primitive` instances | `vanilla_primitive_registry` from `PRIMITIVES`   |
| `sources/fixers/names.py:FIXER_NAME_REGISTRY`             | Fixer names (`str`)   | `vanilla_fixer_names` from `VANILLA_FIXER_NAMES` |

Both are frozen at import. `vanilla_primitive_registry` and `vanilla_fixer_names` return a new, open registry with the
vanilla entries, for a run that adds addon entries before freezing it. `RuleFileReader` takes the registries of the
run as `primitives=` and `fixers=` (default: the frozen vanilla ones), and the languages of each fixer as
`fixer_languages=` (default `sources/fixers/names.py:VANILLA_FIXER_LANGUAGES`; `AddonSet.fixer_languages` with addons).

## 5. Data flow

```text
sources/rules/primitives/registry.py:PRIMITIVES -> vanilla_primitive_registry -> PRIMITIVE_REGISTRY (frozen)
sources/fixers/names.py:VANILLA_FIXER_NAMES      -> vanilla_fixer_names        -> FIXER_NAME_REGISTRY (frozen)
                                                          |
                                                          v
sources/rules/loader.py:RuleFileReader._read_checks
  kind      -> primitives.resolve(kind, packages=_search_packages()) -> Entry -> Primitive
  fix.kind  -> fixers.resolve(fix_kind, packages=_search_packages()) -> Entry -> fixer_languages[name] accepts the language
```

## 6. Invariants and limits

INVARIANT: a qualified name is registered once; a second registration raises `RegistryError`
(`JT_RULES_JCCS_Registry:JT_registry_duplicate`).
INVARIANT: a frozen registry refuses every registration (`JT_RULES_JCCS_Registry:JT_registry_freeze`).
INVARIANT: a bare name resolves in the packages of `packages`, in order; a qualified name only in its package
(`JT_RULES_JCCS_Registry:JT_registry_resolution_order`).
INVARIANT: the vanilla primitive registry holds every key of `PRIMITIVES` under `jccs`, with origin `builtin`
(`JT_RULES_JCCS_Registry:JT_registry_vanilla_primitives`).
LIMIT:     a run without addons uses the frozen vanilla registries; a run with addons uses the copies built by
`sources/addons/addon_set.py:AddonSet.primitives` and `fixer_names` (`devs/docs/sources/addons.md` §3.3).
LIMIT:     `VANILLA_PACKAGE` and `sources/constants.py:BUILTIN_PACKAGE` are two constants with the value `jccs`.
TODO:      registries of rules, presets and error codes (REG-01).
