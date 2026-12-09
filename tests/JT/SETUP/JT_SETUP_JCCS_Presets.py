import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

import sources.configs.preset as preset_module
from sources.configs.preset import available_presets, find_preset, load_preset, parse_preset_text
from sources.configs.project import load_config_text, render_config_template
from sources.constants import FIXED_SECTIONS
from sources.enums import PresetSource, SeverityLevel
from sources.errors.base import JccsError
from sources.errors.config import PresetError
from sources.errors.usage import UnknownPresetError
from sources.rules.catalog import RuleCatalog
from tests.JT.helpers import suite_exit_code


# Built-in rules, listed as commented examples in the rendered configurations.
RULES: list = list(RuleCatalog.load().rules.values())

# A preset that sets a value in every kind of section `.jccs.ini` accepts.
FULL_PRESET: str = """[preset]
name = full
description = Sets every kind of key.

# The run settings.
[jccs]
# Majors fail.
fail_on = major
max_errors = 4
strict_heuristics = true
cache = false
cache_dir = build/jccs-cache
history = false
explain = true
include =
    src/**
exclude = vendor/**
use_gitignore = false
max_file_size = 2048
min_jccs_version = 2.0.0
group_by = rule

[paths]
rules_dir = custom

[rules]
enable = *
disable =
    C-A1
    C-A2

[history]
limit = 50

[rule:C-F4]
severity = minor
exclude = tests/**
check.function_too_long.enabled = true

[override:tests/**]
disable = functions

[limits]
name = TA
fatal = 0
major = 5
minor = 10
info = 100

[watch]
interval = 1
debounce = 0.5
clear = false
notify = true
notify_on = new
"""


def _write(folder: Path, name: str, text: str) -> Path:
    """
        Write a preset file.

        Parameters
        ----------
        folder : Path
            Its folder (created).
        name : str
            File name without `.ini`.
        text : str
            Content.

        Returns
        ----------
        Path
            The file.
    """
    folder.mkdir(parents=True, exist_ok=True)
    path: Path = folder / f"{name}.ini"
    path.write_text(text, encoding="utf-8")
    return path


def _error(callable_: object) -> JccsError | None:
    """
        Error raised by a call, if any.

        Parameters
        ----------
        callable_ : object
            A function without arguments.

        Returns
        ----------
        JccsError | None
            The error, or None.
    """
    try:
        callable_()  # type: ignore[operator]
    except JccsError as error:
        return error
    return None


def JT_preset_parse_keeps_layout() -> None:
    """
        The preset reader keeps the comments above sections and keys, the continuation lines of a value and the
        line numbers, and lower-cases the keys as `.jccs.ini` does.

        Returns
        ----------
        None
            Nothing.
    """
    sections = parse_preset_text(FULL_PRESET, "full.ini")
    Assertion.eq(list(sections)[:3], ["preset", "jccs", "paths"], "section order")
    Assertion.eq(sections["jccs"].comments, ("# The run settings.",), "section comments")
    Assertion.eq(sections["jccs"].entries["fail_on"].comments, ("# Majors fail.",), "key comments")
    Assertion.eq(sections["rules"].entries["disable"].values, ("", "C-A1", "C-A2"), "continuation lines")
    Assertion.eq(sections["jccs"].entries["fail_on"].line, 8, "key line")
    upper = parse_preset_text("[jccs]\nFail_On = major\n", "x.ini")
    Assertion("fail_on" in upper["jccs"].entries, "keys are lower-cased")
    for text, reason in (("fail_on = major\n", "key outside a section"), ("[a]\nx = 1\n[a]\n", "duplicate section"),
                         ("[a]\nx = 1\nx = 2\n", "duplicate key"), ("[a]\nnot a key\n", "invalid line"), ("[a]\n  orphan\n", "indented line")):
        Assertion(isinstance(_error(lambda text=text: parse_preset_text(text, "x.ini")), PresetError), reason)


def JT_preset_sets_any_key() -> None:
    """
        A preset can set every key of every `.jccs.ini` section, `[rule:<id>]` (universal, check and argument keys)
        and `[override:<glob>]` sections: the rendered configuration loads and gives exactly the preset values.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        path: Path = _write(Path(directory), "full", FULL_PRESET)
        preset = load_preset(str(path), None, Path(directory))
        Assertion.eq(preset.source, PresetSource.FILE, "path source")
        set_keys: set[str] = {key for name in FIXED_SECTIONS for key in preset.sections[name].entries}
        Assertion.eq(set_keys, {spec.name for specs in FIXED_SECTIONS.values() for spec in specs} - {"version"}, "every fixed key except version")
        text: str = render_config_template(RULES, preset)
        config = load_config_text(text, "rendered", Path(directory))
        Assertion.eq(config.fail_on, SeverityLevel.MAJOR, "fail_on")
        Assertion.eq((config.max_errors, config.strict_heuristics, config.cache, config.history, config.explain), (4, True, False, False, True), "booleans and ints")
        Assertion.eq((str(config.cache_dir), config.include, config.exclude, config.use_gitignore, config.max_file_size), ("build/jccs-cache", ("src/**",), ("vendor/**",), False, 2048), "paths")
        Assertion.eq(config.group_by, "rule", "group_by")
        Assertion.eq((config.rules_dir, config.enable, config.disable, config.history_limit), ("custom", ("*",), ("C-A1", "C-A2"), 50), "other sections")
        Assertion.eq(config.rules["C-F4"].severity, SeverityLevel.MINOR, "rule section")
        Assertion.eq(dict(config.rules["C-F4"].check_enabled), {"function_too_long": True}, "check key")
        Assertion.eq(config.overrides[0].glob, "tests/**", "override section")
        Assertion.eq((config.limits.name, dict(config.limits.maxima)), ("TA", {SeverityLevel.FATAL: 0, SeverityLevel.MAJOR: 5, SeverityLevel.MINOR: 10, SeverityLevel.INFO: 100}), "limits section")
        Assertion.eq((config.watch.interval, config.watch.debounce, config.watch.clear, config.watch.notify, config.watch.notify_on), (1.0, 0.5, False, True, "new"), "watch section")
        Assertion("# Majors fail.\nfail_on = major" in text, "key comment kept above the key")
        Assertion("# Preset: full (jccs init --preset full).\n# Sets every kind of key." in text, "header")
        Assertion("[rule:C-F4]\nseverity = minor" in text and "# [rule:C-F4]" not in text, "active rule block replaces the commented one")


def JT_preset_default_rendering_unchanged() -> None:
    """
        Without a preset the rendered configuration is the one `check` creates, and its values are the defaults
        of an empty file.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        text: str = render_config_template(RULES)
        Assertion("# Preset:" not in text, "no preset header")
        Assertion.eq(load_config_text(text, "same", Path(directory)), load_config_text("", "same", Path(directory)), "same values as an empty file")


def JT_preset_extends() -> None:
    """
        `extends` applies the base first: per key the preset wins, base keys it does not set stay, base comments are
        kept when the preset has none, and the chain is recorded; a loop, an unknown base and a too long chain are
        refused.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        gdir: Path = Path(directory) / "global"
        folder: Path = gdir / "presets"
        _write(folder, "base", "[preset]\nname = base\ndescription = Base.\n\n[jccs]\n# Base comment.\nfail_on = fatal\nmax_errors = 2\n")
        _write(folder, "team", "[preset]\nname = team\ndescription = Team.\nextends = base\n\n[jccs]\nfail_on = major\n\n[rule:C-F4]\nseverity = minor\n")
        preset = load_preset("team", gdir, Path(directory))
        Assertion.eq((preset.chain, preset.source), (("base", "team"), PresetSource.GLOBAL), "chain")
        Assertion.eq(preset.sections["jccs"].entries["fail_on"].values, ("major",), "preset wins")
        Assertion.eq(preset.sections["jccs"].entries["max_errors"].values, ("2",), "base key kept")
        Assertion.eq(preset.sections["jccs"].entries["fail_on"].comments, ("# Base comment.",), "base comment kept")
        Assertion("# Built on: base." in render_config_template(RULES, preset), "chain in the header")
        _write(folder, "loop_a", "[preset]\nname = loop_a\ndescription = A.\nextends = loop_b\n")
        _write(folder, "loop_b", "[preset]\nname = loop_b\ndescription = B.\nextends = loop_a\n")
        Assertion("loops back" in str(_error(lambda: load_preset("loop_a", gdir, Path(directory)))), "loop refused")
        _write(folder, "orphan", "[preset]\nname = orphan\ndescription = O.\nextends = nowhere\n")
        error = _error(lambda: load_preset("orphan", gdir, Path(directory)))
        Assertion(isinstance(error, PresetError) and "Unknown preset 'nowhere'" in str(error) and ":4:" in str(error), f"unknown base: {error}")
        for index in range(10):
            _write(folder, f"chain{index}", f"[preset]\nname = chain{index}\ndescription = C.\n" + (f"extends = chain{index + 1}\n" if index < 9 else ""))
        Assertion("longer than" in str(_error(lambda: load_preset("chain0", gdir, Path(directory)))), "long chain refused")
        relative: Path = _write(Path(directory) / "files", "child", "[preset]\nname = child\ndescription = C.\nextends = ../global/presets/base.ini\n")
        Assertion.eq(load_preset(str(relative), gdir, Path(directory)).chain, ("base", "child"), "extends by relative path")


def JT_preset_refusals() -> None:
    """
        Every malformed preset is refused with a located PresetError (exit 3): no `[preset]`, unknown key, missing
        name or description, reserved or invalid name, name and file name that differ, newer format, newer JCCS,
        and content `.jccs.ini` rejects; an unknown name or path is an UnknownPresetError (exit 2).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        gdir: Path = Path(directory) / "global"
        folder: Path = gdir / "presets"
        cases: dict[str, tuple[str, str]] = {
            "nometa": ("[jccs]\nfail_on = major\n", "No [preset] section"),
            "unknown": ("[preset]\nname = unknown\ndescription = U.\nauthor = me\n", "Unknown key 'author'"),
            "noname": ("[preset]\ndescription = N.\n", "has no name"),
            "nodesc": ("[preset]\nname = nodesc\n", "has no description"),
            "renamed": ("[preset]\nname = other\ndescription = R.\n", "its file is 'renamed.ini'"),
            "future": ("[preset]\nname = future\ndescription = F.\nschema = 99\n", "preset format 99"),
            "newer": ("[preset]\nname = newer\ndescription = N.\nmin_jccs_version = 99.0.0\n", "needs JCCS 99.0.0"),
            "badvalue": ("[preset]\nname = badvalue\ndescription = B.\n\n[jccs]\nfail_on = sometimes\n", "Invalid value 'sometimes'"),
            "badkey": ("[preset]\nname = badkey\ndescription = B.\n\n[jccs]\nfail_onn = major\n", "Unknown key 'fail_onn'"),
            "badsection": ("[preset]\nname = badsection\ndescription = B.\n\n[colors]\nx = 1\n", "Unknown section [colors]"),
        }
        for name, (text, expected) in cases.items():
            _write(folder, name, text)
            error = _error(lambda name=name: load_preset(name, gdir, Path(directory)))
            Assertion(isinstance(error, PresetError) and expected in str(error) and str(folder / f"{name}.ini") in str(error), f"{name}: {error}")
            Assertion.eq(int(error.exit_code), 3, f"{name} exit code")  # type: ignore[union-attr]
        badvalue = _error(lambda: load_preset("badvalue", gdir, Path(directory)))
        Assertion(f"badvalue.ini:6:" in str(badvalue), f"value error located: {badvalue}")
        reserved: Path = _write(Path(directory) / "files", "reserved", "[preset]\nname = none\ndescription = R.\n")
        Assertion("reserved" in str(_error(lambda: load_preset(str(reserved), gdir, Path(directory)))), "none is reserved")
        for value in ("missing", "./missing.ini"):
            error = _error(lambda value=value: load_preset(value, gdir, Path(directory)))
            Assertion(isinstance(error, UnknownPresetError) and int(error.exit_code) == 2, f"{value}: {error}")
        Assertion("Did you mean" in str(_error(lambda: load_preset("unknwn", gdir, Path(directory))).hint), "suggestion")  # type: ignore[union-attr]


def JT_preset_listing_and_lookup() -> None:
    """
        `available_presets` lists the built-in presets then the global ones, loaded, with the invalid ones and
        their error; a built-in preset wins over a global preset of the same name, which is listed as invalid.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        builtin: Path = Path(directory) / "builtin"
        gdir: Path = Path(directory) / "global"
        _write(builtin, "school", "[preset]\nname = school\ndescription = Built-in school preset.\n")
        _write(gdir / "presets", "school", "[preset]\nname = school\ndescription = Shadowed.\n")
        _write(gdir / "presets", "team", "[preset]\nname = team\ndescription = Team preset.\n")
        _write(gdir / "presets", "broken", "[preset]\nname = broken\n")
        saved: Path = preset_module.BUILTIN_PRESETS_DIRECTORY
        preset_module.BUILTIN_PRESETS_DIRECTORY = builtin
        try:
            listings = available_presets(gdir)
            Assertion.eq([(item.name, item.source) for item in listings],
                         [("school", PresetSource.BUILTIN), ("broken", PresetSource.GLOBAL), ("school", PresetSource.GLOBAL), ("team", PresetSource.GLOBAL)], "order")
            Assertion(listings[0].preset is not None and listings[0].preset.summary == "Built-in school preset.", "built-in loaded")
            Assertion("no description" in listings[1].error and listings[1].preset is None, "invalid listed")
            Assertion("built-in preset" in listings[2].error, "shadowed global listed as invalid")
            Assertion.eq(find_preset("school", gdir, Path(directory)), (builtin / "school.ini", PresetSource.BUILTIN), "built-in wins")
        finally:
            preset_module.BUILTIN_PRESETS_DIRECTORY = saved
        Assertion.eq(available_presets(None), [item for item in available_presets(None) if item.source is PresetSource.BUILTIN], "no global directory")
        Assertion(find_preset("Bad Name", gdir, Path(directory)) is None, "invalid name finds nothing")


def JT_builtin_presets_load() -> None:
    """
        Every preset shipped in `sources/configs/presets/` loads and renders into a configuration that loads
        (none is shipped yet: the test guards the ones to come).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        for listing in available_presets(None):
            Assertion(listing.preset is not None, f"built-in preset {listing.name}: {listing.error}")
            if listing.preset is not None:
                load_config_text(render_config_template(RULES, listing.preset), listing.name, Path(directory))


def JT_epitech_preset() -> None:
    """
        The built-in `epitech` preset is strict (minor and above fail, nothing tolerated, heuristic checks count,
        every stable rule) and limits the findings as the Epitech automated tests do: 0 fatal, 0 major, 3 minor,
        info unlimited.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        preset = load_preset("epitech", None, Path(directory))
        Assertion.eq(preset.source, PresetSource.BUILTIN, "built-in")
        config = load_config_text(render_config_template(RULES, preset), "epitech", Path(directory))
        Assertion.eq((config.fail_on, config.max_errors, config.strict_heuristics, config.enable, config.disable), (SeverityLevel.MINOR, 0, True, (), ()), "strict settings")
        Assertion.eq((config.limits.name, dict(config.limits.maxima)), ("Epitech TA", {SeverityLevel.FATAL: 0, SeverityLevel.MAJOR: 0, SeverityLevel.MINOR: 3}), "Epitech limits")


def JT_strict_preset() -> None:
    """
        The built-in `strict` preset extends `epitech`: every severity fails, preview rules are on, nothing is
        tolerated, heuristic checks count, and the Epitech TA limits stay.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        preset = load_preset("strict", None, Path(directory))
        Assertion.eq(preset.chain, ("epitech", "strict"), "built on epitech")
        config = load_config_text(render_config_template(RULES, preset), "strict", Path(directory))
        Assertion.eq((config.fail_on, config.max_errors, config.strict_heuristics, config.enable, config.disable), (SeverityLevel.INFO, 0, True, ("*",), ()), "strict settings")
        Assertion.eq((config.limits.name, dict(config.limits.maxima)), ("Epitech TA", {SeverityLevel.FATAL: 0, SeverityLevel.MAJOR: 0, SeverityLevel.MINOR: 3}), "Epitech limits inherited")


def JT_relaxed_preset() -> None:
    """
        The built-in `relaxed` preset fails on major and fatal findings only, tolerates 10, never counts heuristic
        checks, has no limits, and disables exactly the built-in rules whose severity is info.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        preset = load_preset("relaxed", None, Path(directory))
        config = load_config_text(render_config_template(RULES, preset), "relaxed", Path(directory))
        Assertion.eq((config.fail_on, config.max_errors, config.strict_heuristics, config.enable), (SeverityLevel.MAJOR, 10, False, ()), "relaxed settings")
        Assertion(not config.limits.active, "no limits")
        info_rules: set[str] = {rule.code for rule in RULES if rule.severity == SeverityLevel.INFO}
        Assertion.eq(set(config.disable), info_rules, "disables exactly the info-severity rules")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the presets (sources/configs/preset.py, render_config_template).
JTT_JCCS_SETUP_Presets: JarTest = JarTest()
JTT_JCCS_SETUP_Presets.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_SETUP_Presets.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_SETUP_Presets))
