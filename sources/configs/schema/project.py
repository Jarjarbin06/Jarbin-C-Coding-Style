from types import MappingProxyType

from sources.enums import ArgumentType, SeverityLevel
from sources.rules.arguments import ArgumentSpec


# Schema version of `.jccs.ini` understood by this JCCS.
PROJECT_CONFIG_VERSION: int = 1

# Default result cache directory, relative to the project root (plan 09, section 6).
DEFAULT_CACHE_DIRECTORY: str = ".JCCS/cache"

# Keys of the `[jccs]` section (run settings).
JCCS_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("version", ArgumentType.INT, default=PROJECT_CONFIG_VERSION, minimum=1, maximum=PROJECT_CONFIG_VERSION, description="Schema version of this file."),
    ArgumentSpec("min_jccs_version", ArgumentType.STR, default="", description="Oldest JCCS version able to check this project, e.g. 2.0.0."),
    ArgumentSpec("include", ArgumentType.LIST, default=(), item_type=ArgumentType.GLOB, description="Only analyse files matching these globs (every file stays in the project context)."),
    ArgumentSpec("exclude", ArgumentType.LIST, default=(), item_type=ArgumentType.GLOB, description="Files removed from the project entirely (vendored code, build output...)."),
    ArgumentSpec("max_file_size", ArgumentType.INT, default=1048576, minimum=1, description="Files larger than this many bytes are listed but not loaded."),
    ArgumentSpec("use_gitignore", ArgumentType.BOOL, default=True, description="In a git repository, only consider files git does not ignore."),
    ArgumentSpec("fail_on", ArgumentType.ENUM, default=SeverityLevel.MINOR.value, choices=tuple(level.value for level in SeverityLevel), description="Lowest severity that makes the run fail."),
    ArgumentSpec("max_errors", ArgumentType.INT, default=0, minimum=0, description="Number of failing findings tolerated before the run fails."),
    ArgumentSpec("strict_heuristics", ArgumentType.BOOL, default=False, description="Let heuristic checks fail the run (manual checks never do)."),
    ArgumentSpec("cache", ArgumentType.BOOL, default=True, description="Reuse the results of unchanged files between runs (always off under --ci unless --cache is given)."),
    ArgumentSpec("cache_dir", ArgumentType.STR, default=DEFAULT_CACHE_DIRECTORY, description="Directory of the result cache, relative to the project root."),
    ArgumentSpec("history", ArgumentType.BOOL, default=True, description="Record each check run in the history of ~/.JCCS-global (false in either the project or the global config turns it off)."),
)

# Runs kept per project in the history when no config sets `[history] limit` (plan 13, section 3.4).
DEFAULT_HISTORY_LIMIT: int = 500

# Keys of the `[history]` section (history store). The limit has no default in the file, so that an unset project
# value lets the global config decide.
HISTORY_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("limit", ArgumentType.INT, default=None, minimum=10, maximum=100000, description=f"Runs kept per project in the history, oldest removed first (not set: the global config, else {DEFAULT_HISTORY_LIMIT})."),
)

# Keys of the `[paths]` section (relative to the .JCCS directory).
PATHS_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("rules_dir", ArgumentType.STR, default="rules", description="Directory of custom rules (<category>/<name>.ini)."),
)

# Keys of the `[rules]` section (rule selection).
RULES_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("enable", ArgumentType.LIST, default=(), description="Selectors enabled on top of the stable rules (preview rules included)."),
    ArgumentSpec("disable", ArgumentType.LIST, default=(), description="Selectors disabled (a selector may name one check: C-L1:check_id)."),
)

# Universal keys of a `[rule:<id>]` section, besides the rule arguments and `check.<id>.*` keys.
RULE_SETTING_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("enabled", ArgumentType.BOOL, description="Force the rule on or off."),
    ArgumentSpec("severity", ArgumentType.ENUM, choices=tuple(level.value for level in SeverityLevel), description="Severity of the rule."),
    ArgumentSpec("include", ArgumentType.LIST, default=(), item_type=ArgumentType.GLOB, description="Only check files matching these globs."),
    ArgumentSpec("exclude", ArgumentType.LIST, default=(), item_type=ArgumentType.GLOB, description="Never check files matching these globs."),
)

# Keys of a `check.<check_id>.<key>` entry of a `[rule:<id>]` section.
CHECK_SETTING_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("enabled", ArgumentType.BOOL, description="Turn one check on or off."),
    ArgumentSpec("severity", ArgumentType.ENUM, choices=tuple(level.value for level in SeverityLevel), description="Severity of one check."),
)

# Keys of an `[override:<glob>]` section.
OVERRIDE_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("enable", ArgumentType.LIST, default=(), description="Selectors enabled for matching files."),
    ArgumentSpec("disable", ArgumentType.LIST, default=(), description="Selectors disabled for matching files."),
)

# Fixed sections and their keys.
FIXED_SECTIONS: MappingProxyType[str, tuple[ArgumentSpec, ...]] = MappingProxyType({
    "jccs": JCCS_KEYS,
    "paths": PATHS_KEYS,
    "rules": RULES_KEYS,
    "history": HISTORY_KEYS,
})

# Keys of the `[jccs]` section of the global config (personal keys only: verdict keys stay project-only, plan 05).
GLOBAL_JCCS_KEYS: tuple[ArgumentSpec, ...] = tuple(spec for spec in JCCS_KEYS if spec.name == "history")

# Sections and keys of the global config `~/.JCCS-global/config.ini` (plan 05, section 2).
GLOBAL_SECTIONS: MappingProxyType[str, tuple[ArgumentSpec, ...]] = MappingProxyType({
    "jccs": GLOBAL_JCCS_KEYS,
    "history": HISTORY_KEYS,
})

# Prefix of per-rule sections.
RULE_SECTION_PREFIX: str = "rule:"

# Prefix of path-scoped override sections.
OVERRIDE_SECTION_PREFIX: str = "override:"

# Prefix of per-check keys inside a `[rule:<id>]` section.
CHECK_KEY_PREFIX: str = "check."
