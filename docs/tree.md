```
Jarbin-C-Coding-Style/
│
├── sources/
│   │
│   ├── __init__.py
│   ├── __main__.py
│   ├── application.py
│   ├── constants.py
│   │
│   ├── cli/
│   │   ├── __init__.py
│   │   ├── parser.py
│   │   ├── arguments.py
│   │   ├── dispatcher.py
│   │   └── help.py
│   │
│   ├── subcommands/
│   │   ├── __init__.py
│   │   │
│   │   ├── check/
│   │   │   ├── __init__.py
│   │   │   ├── command.py
│   │   │   ├── arguments.py
│   │   │   └── handler.py
│   │   │
│   │   ├── rule/
│   │   │   ├── __init__.py
│   │   │   ├── command.py
│   │   │   ├── arguments.py
│   │   │   └── handler.py
│   │   │
│   │   ├── info/
│   │   ├── update/
│   │   └── test/
│   │
│   ├── engine/
│   │   ├── __init__.py
│   │   ├── scanner.py
│   │   ├── analyzer.py
│   │   ├── parser.py
│   │   ├── pipeline.py
│   │   ├── cache.py
│   │   ├── parallel.py
│   │   └── context.py
│   │
│   ├── rules/
│   │   ├── __init__.py
│   │   ├── registry.py
│   │   ├── loader.py
│   │   ├── base.py
│   │   ├── categories/
│   │   │   ├── __init__.py
│   │   │   ├── formatting/
│   │   │   ├── naming/
│   │   │   ├── functions/
│   │   │   ├── variables/
│   │   │   ├── headers/
│   │   │   ├── pointers/
│   │   │   ├── memory/
│   │   │   └── project/
│   │   └── ...
│   │
│   ├── diagnostics/
│   │   ├── __init__.py
│   │   ├── diagnostic.py
│   │   ├── location.py
│   │   ├── severity.py
│   │   ├── reporter.py
│   │   └── suppression.py
│   │
│   ├── configs/
│   │   ├── __init__.py
│   │   ├── loader.py
│   │   ├── validator.py
│   │   ├── resolver.py
│   │   ├── defaults.py
│   │   └── schema/
│   │       └── ...
│   │
│   ├── fixers/
│   │   ├── __init__.py
│   │   ├── engine.py
│   │   ├── edits.py
│   │   ├── conflict.py
│   │   └── diff.py
│   │
│   ├── integrations/
│   │   ├── __init__.py
│   │   ├── git/
│   │   ├── ci/
│   │   └── editors/
│   │
│   ├── outputs/
│   │   ├── __init__.py
│   │   ├── terminal/
│   │   ├── json/
│   │   ├── sarif/
│   │   └── ...
│   │
│   ├── utils/
│   │   ├── __init__.py
│   │   ├── filesystem.py
│   │   ├── paths.py
│   │   └── ...
│   │
│   └── errors/
│       ├── __init__.py
│       ├── exceptions.py
│       └── ...
│
├── resources/
│   ├── flags.md
│   ├── rules.md
│   ├── ...
│
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── end_to_end/
│   ├── fixtures/
│   └── ...
│
├── docs/
│   ├── architecture/
│   ├── user/
│   ├── developer/
│   └── ...
│
├── scripts/
│   └── ...
│
├── pyproject.toml
├── README.md
├── LICENSE
├── CHANGELOG.md
└── .gitignore
``1