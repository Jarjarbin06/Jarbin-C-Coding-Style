# CI trust model

CI often checks **untrusted pull requests**. What JCCS guarantees, and what the pipeline must do.

## What JCCS does

- Executes no code from the repository (no build, no scripts, no plugins from the analysed tree).
- Makes no network call during `check`.
- Never follows symbolic links, never reads or writes outside the project root, skips files above the size limit.
- Runs git with an argument list, a timeout and a cleaned environment (no `GIT_DIR` redirection); a ref given to
  `--changed-only` cannot be taken as a git option.
- Never prints environment variables.

## What the pipeline must do

- **Protect the configuration.** A pull request can edit `.JCCS/.jccs.ini` or add custom rules to weaken the gate.
  When authors must not be able to do that, pass a config from the base branch or from an organisation repository:
  `jccs check --ci --config path/to/protected.ini`.
- **Use `pull_request`, not `pull_request_target`,** for workflows that check out the pull request code.
- **Pin the version** of JCCS (and of the action) and prefer hash-verified installs.
- **Restore caches only from protected branches.**
- **Run full scans** on the default branch periodically; `--changed-only` is for speed on pull requests.
- **Treat results as advisory** for grading: JCCS is an unofficial tool and does not claim equivalence with the
  official Epitech checker.
