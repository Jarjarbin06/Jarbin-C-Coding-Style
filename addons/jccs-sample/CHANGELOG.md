# Changelog

All notable changes to `jccs-sample` are documented in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the addon uses [semantic versioning](https://semver.org/),
independently of JCCS.

## [0.1.0] - 2026-12-10

### Added

- Language `sample` for `*.smp` files, with a lossless tokenizer and a fix verifier.
- Primitives `sample:keyword_case` and `sample:statement_count`; fixer `sample:lowercase_keyword`.
- Ruleset `sample` (default: `SMP-S1` keyword case, `SMP-L1` line length) and ruleset `strict` (`SMS-L1` statements
  per file).
- Presets `sample:relaxed` and `sample:strict`.
- Configuration key `max_statements` of `[addon:sample]`, and the error `sample:E0001`.
- Self-test cases `tokens-lossless` and `settings-error`, run by `jccs addons --test sample`.
- Its own JarTest suite (`tests/`), built on `jccs_api.testing`.
