import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

import jccs_api
from jccs_api import Addon, ConfigKey, ExitCode, Language, LazyRef, ref, require
from jccs_api.addon import RESERVED_NAMES
from jccs_api.docs import API_MARKER, generate_rule_pages
from jccs_api.errors import AddonError, AddonLoadError, ConfigError, InvalidErrorDefinition, JccsError
from jccs_api.testing import check_manifest
from sources.constants import GLOB_STRENGTH, NAME_STRENGTH, SHEBANG_STRENGTH
from sources.enums import ArgumentType
from sources.errors.addons import AddonApiError
from sources.explain.links import reference_link
from sources.rules.arguments import ArgumentSpec
from tests.JT.API.fake_addon import FAKE_FILES, addon_package
from tests.JT.helpers import expect_error, suite_exit_code


# Fields of a minimal valid manifest; tests replace one at a time.
BASE: dict[str, Any] = {"name": "sample", "api": 1, "title": "Sample", "summary": "A sample addon."}

# A frontend reference that is never resolved by the static validation.
FRONTEND: LazyRef = ref("jt_api_fake.frontend:FakeFrontend")

# Text of the fake manifest, for variants.
FAKE_ADDON: str = FAKE_FILES["jt_api_fake/addon.py"]

# The fake manifest with a settings validator `jt_api_fake.settings:validate`.
VALIDATED_ADDON: str = FAKE_ADDON.replace("    errors=", "    validate_settings=ref(\"jt_api_fake.settings:validate\"),\n    errors=")

# A validator that refuses every value with a configuration error.
REFUSING_VALIDATOR: str = (
    "from jccs_api.errors import ConfigError\n\ndef validate(values):\n    raise ConfigError(f\"width {values['width']} is refused.\", key=\"width\")\n"
)


def _addon(**changes: Any) -> Addon:
    """
        Build a manifest from BASE with some fields replaced.

        Parameters
        ----------
        **changes : Any
            Fields to replace.

        Returns
        ----------
        Addon
            The manifest.
    """
    return Addon(**{**BASE, **changes})


def _refused(build: Callable[[], Any], label: str) -> None:
    """
        Assert that building a manifest object raises AddonLoadError.

        Parameters
        ----------
        build : Callable[[], Any]
            Builds the object.
        label : str
            What is refused, for the message.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(AddonLoadError, build, message=f"not refused: {label}")


# ---------------------------------------------------------------------------
# Addon
# ---------------------------------------------------------------------------

def JT_addon_valid_manifest() -> None:
    """
        A sound manifest imports and is normalised: tuples, read-only kinds, the module that created it, its package
        directory, its references by field, its API version and required names.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_package() as module:
        addon: Addon = module.ADDON
        Assertion.eq((addon.name, addon.api, addon.api_version), ("fake", 1, (1, 0)), "name and api")
        Assertion.eq(addon.module, "jt_api_fake.addon", "recorded module")
        Assertion(isinstance(addon.languages, tuple) and isinstance(addon.config, tuple), "tuples")
        language: Language = addon.languages[0]
        Assertion(isinstance(language.kinds, MappingProxyType), "kinds are read-only")
        Assertion.eq(dict(language.kinds), {"source": ("*.fake",), "build": ("Fakefile",)}, "kinds")
        Assertion.eq((language.shebangs, language.comment_syntax), (("fake",), ("#",)), "shebangs and comment syntax")
        Assertion.eq(language.kind_ids(), ("fake:source", "fake:build"), "kind ids")
        directory: Path | None = addon.package_directory()
        Assertion(directory is not None and (directory / "addon.py").is_file(), "package directory")
        Assertion.eq(addon.data_directory("rulesets"), directory / "rulesets" if directory else None, "data directory")
        Assertion.eq([label for label, _ in addon.references()],
                     ["languages.fake.frontend", "primitives", "fixers", "errors", "selftest"], "references")
        Assertion.eq((addon.validate_settings, language.project_files), (None, ()), "optional fields")
        Assertion(not any(reference.resolved for _, reference in addon.references()), "references resolved at import")
    validated: Addon = _addon(validate_settings=ref("json:dumps"))
    Assertion.eq([label for label, _ in validated.references()], ["validate_settings"], "validator reference")
    explicit: Addon = _addon(module="my_addon.manifest", api=(1, 0), requires=("cpp>=1.0, <2", "other-lang"))
    Assertion.eq((explicit.module, explicit.api, explicit.required_names), ("my_addon.manifest", (1, 0), ("cpp", "other-lang")), "explicit fields")
    Assertion.eq(_addon().module, __name__, "module of a manifest built here")


def JT_addon_name_rules() -> None:
    """
        Addon names are lower-case letters and digits joined by '-' (plan 18, section 2).

        Returns
        ----------
        None
            Nothing.
    """
    for name in ("python", "cpp", "my-lang2", "a1-b2-c3"):
        Assertion.eq(_addon(name=name).name, name, f"valid name {name}")
    for name in ("", "Python", "py_thon", "-x", "x-", "x--y", "9x", "my lang", "x:y", 3):
        _refused(lambda name=name: _addon(name=name), f"name {name!r}")


def JT_addon_reserved_names() -> None:
    """
        Reserved names (ADD-03: keywords, aliases, selector prefixes, vanilla languages, `project`) are refused for
        addons and languages.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion({"jccs", "project", "language", "none", "all", "any", "other", "c", "h", "make"} <= RESERVED_NAMES, "reserved names")
    for name in sorted(RESERVED_NAMES):
        _refused(lambda name=name: _addon(name=name), f"addon {name}")
        _refused(lambda name=name: Language(name, {"source": ("*.x",)}, FRONTEND), f"language {name}")
        _refused(lambda name=name: _addon(requires=(name,)), f"requirement {name}")


def JT_addon_field_refusals() -> None:
    """
        Every static field is validated at construction: api, title, summary, URLs, docs_url placeholders, reference
        fields, package-data paths, languages, config keys and requirements.

        Returns
        ----------
        None
            Nothing.
    """
    language: Language = Language("lang", {"source": ("*.l",)}, FRONTEND)
    cases: dict[str, dict[str, Any]] = {
        "api 0": {"api": 0},
        "api True": {"api": True},
        "api text": {"api": "1"},
        "api triple": {"api": (1, 0, 0)},
        "negative revision": {"api": (1, -1)},
        "empty title": {"title": " "},
        "title not text": {"title": None},
        "summary on two lines": {"summary": "one\ntwo"},
        "homepage not http": {"homepage": "ftp://example.org"},
        "issues not text": {"issues": 3},
        "docs_url placeholder": {"docs_url": "https://example.org/{rule}"},
        "docs_url broken": {"docs_url": "https://example.org/{"},
        "docs_url not http": {"docs_url": "example.org/{name}"},
        "primitives as text": {"primitives": "my.module:PRIMITIVES"},
        "fixers as list": {"fixers": []},
        "errors as module": {"errors": json},
        "rulesets outside": {"rulesets": "../rules"},
        "rulesets absolute": {"rulesets": "/rules"},
        "presets with backslash": {"presets": "a\\b"},
        "one language": {"languages": language},
        "language not Language": {"languages": ("lang",)},
        "language twice": {"languages": (language, language)},
        "one config key": {"config": ConfigKey("width", "int")},
        "config key twice": {"config": (ConfigKey("width", "int"), ConfigKey("width", "str"))},
        "config not ConfigKey": {"config": ({"name": "width"},)},
        "requires itself": {"requires": ("sample",)},
        "requires as text": {"requires": "cpp"},
        "requires malformed": {"requires": ("cpp>>1",)},
        "requires twice": {"requires": ("cpp", "cpp>=1")},
        "module not text": {"module": 3},
        "validate_settings as function": {"validate_settings": len},
        "validate_settings as text": {"validate_settings": "my.module:validate"},
    }
    for label, changes in cases.items():
        _refused(lambda changes=changes: _addon(**changes), label)
    for missing in ("name", "api", "title", "summary"):
        fields: dict[str, Any] = {key: value for key, value in BASE.items() if key != missing}
        expect_error(TypeError, lambda fields=fields: Addon(**fields), message=f"missing {missing} accepted")


def JT_addon_is_frozen() -> None:
    """
        Manifest objects are frozen (API-S6).

        Returns
        ----------
        None
            Nothing.
    """
    addon: Addon = _addon()
    for target, field in ((addon, "name"), (Language("lang", {"source": ("*.l",)}, FRONTEND), "name"), (ConfigKey("width", "int"), "default"), (ref("json"), "target")):
        expect_error(AttributeError, setattr, target, field, "x", message=f"{type(target).__name__}.{field} is writable")


# ---------------------------------------------------------------------------
# Language
# ---------------------------------------------------------------------------

def JT_language_refusals() -> None:
    """
        A language needs a snake_case name, at least one kind with relative patterns, shebang words, a frontend and
        valid optional fields.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, tuple[Any, ...]] = {
        "bad name": ("Lang", {"source": ("*.l",)}, FRONTEND),
        "no kind": ("lang", {}, FRONTEND),
        "kinds not mapping": ("lang", ("*.l",), FRONTEND),
        "bad kind name": ("lang", {"Source": ("*.l",)}, FRONTEND),
        "patterns as text": ("lang", {"source": "*.l"}, FRONTEND),
        "no pattern": ("lang", {"source": ()}, FRONTEND),
        "pattern with space": ("lang", {"source": ("my file",)}, FRONTEND),
        "absolute pattern": ("lang", {"source": ("/src/*.l",)}, FRONTEND),
        "pattern leaving": ("lang", {"source": ("../*.l",)}, FRONTEND),
        "no frontend": ("lang", {"source": ("*.l",)}, None),
        "frontend as text": ("lang", {"source": ("*.l",)}, "mod:Frontend"),
    }
    for label, arguments in cases.items():
        _refused(lambda arguments=arguments: Language(*arguments), label)
    _refused(lambda: Language("lang", {"source": ("*.l",)}, FRONTEND, shebangs=("/usr/bin/env python",)), "shebang path")
    _refused(lambda: Language("lang", {"source": ("*.l",)}, FRONTEND, shebangs="python"), "shebangs as text")
    _refused(lambda: Language("lang", {"source": ("*.l",)}, FRONTEND, vocabulary="mod:VOCABULARY"), "vocabulary as text")
    _refused(lambda: Language("lang", {"source": ("*.l",)}, FRONTEND, comment_syntax=("",)), "empty comment marker")
    for files in ("pyproject.toml", ("/etc/x.toml",), ("../x.toml",), ("*.toml",), ("conf/",), ("./x.toml",), ("a//b.toml",), ("a\\b.toml",),
                  ("my file.toml",), ("x.toml", "x.toml"), ("",)):
        _refused(lambda files=files: Language("lang", {"source": ("*.l",)}, FRONTEND, project_files=files), f"project_files {files!r}")
    language: Language = Language("lang", {"source": ("*.l",)}, FRONTEND, project_files=["pyproject.toml", "conf/lang.cfg"])
    Assertion.eq((language.project_files, Language("lang", {"source": ("*.l",)}, FRONTEND).project_files), (("pyproject.toml", "conf/lang.cfg"), ()),
                 "project files normalised")


def JT_language_kind_specs() -> None:
    """
        `kind_specs` gives the kinds JCCS registers: qualified ids, the addon as package, exact names with strength 3,
        globs with 2, shebang words with 1 on the first kind (plan 20, section 3.2).

        Returns
        ----------
        None
            Nothing.
    """
    language: Language = Language("lang", {"source": ("*.l", "src/**/*.inl"), "build": ("Langfile",)}, FRONTEND, shebangs=("lang3",))
    specs: tuple[Any, ...] = language.kind_specs("langaddon")
    Assertion.eq([(spec.id, spec.language, spec.name, spec.package) for spec in specs],
                 [("lang:source", "lang", "source", "langaddon"), ("lang:build", "lang", "build", "langaddon")], "specs")
    Assertion.eq([(claim.pattern, claim.strength) for claim in specs[0].claims],
                 [("*.l", GLOB_STRENGTH), ("src/**/*.inl", GLOB_STRENGTH), ("lang3", SHEBANG_STRENGTH)], "source claims")
    Assertion.eq([(claim.pattern, claim.strength) for claim in specs[1].claims], [("Langfile", NAME_STRENGTH)], "build claims")
    Assertion(specs[0].claims[0].matches("dir/a.l") and specs[1].claims[0].matches("x/Langfile"), "claims match")
    Assertion(specs[0].claims[2].matches("tool", b"#!/usr/bin/env lang3\n"), "shebang claim")


# ---------------------------------------------------------------------------
# ConfigKey
# ---------------------------------------------------------------------------

def JT_config_key_validation() -> None:
    """
        Config keys take the rule argument types: the type is converted, defaults are checked against the type, the
        choices and the bounds, and `spec()` gives the ArgumentSpec the configuration reader uses.

        Returns
        ----------
        None
            Nothing.
    """
    key: ConfigKey = ConfigKey("line_length", "int", default=79, minimum=40, maximum=200, description="Longest line.")
    Assertion.eq(key.type, ArgumentType.INT, "type converted")
    spec: ArgumentSpec = key.spec()
    Assertion.eq((spec.name, spec.type, spec.default, spec.minimum, spec.maximum, spec.description),
                 ("line_length", ArgumentType.INT, 79, 40, 200, "Longest line."), "spec")
    Assertion.eq(ConfigKey("names", "list", default=["a", "b"]).default, ("a", "b"), "list default becomes a tuple")
    Assertion.eq(ConfigKey("mode", ArgumentType.ENUM, default="fast", choices=("fast", "slow")).choices, ("fast", "slow"), "enum")
    Assertion.eq(ConfigKey("ratio", "float", default=1).default, 1, "int default of a float key")
    cases: dict[str, Callable[[], ConfigKey]] = {
        "bad name": lambda: ConfigKey("Line", "int"),
        "unknown type": lambda: ConfigKey("width", "integer"),
        "enum without choices": lambda: ConfigKey("mode", "enum"),
        "choices on int": lambda: ConfigKey("width", "int", choices=("1",)),
        "bounds on str": lambda: ConfigKey("name", "str", minimum=1),
        "bound not number": lambda: ConfigKey("width", "int", minimum="1"),
        "minimum above maximum": lambda: ConfigKey("width", "int", minimum=10, maximum=1),
        "bool default of int": lambda: ConfigKey("width", "int", default=True),
        "text default of int": lambda: ConfigKey("width", "int", default="80"),
        "default below minimum": lambda: ConfigKey("width", "int", default=0, minimum=1),
        "default above maximum": lambda: ConfigKey("width", "int", default=9, maximum=8),
        "default out of choices": lambda: ConfigKey("mode", "enum", default="medium", choices=("fast", "slow")),
        "invalid regex": lambda: ConfigKey("pattern", "regex", default="("),
        "description on two lines": lambda: ConfigKey("width", "int", description="a\nb"),
    }
    for label, build in cases.items():
        _refused(build, label)


# ---------------------------------------------------------------------------
# References
# ---------------------------------------------------------------------------

def JT_lazy_references() -> None:
    """
        `ref` validates its target; `resolve` imports once and caches, a module reference gives the module, and a
        missing module or attribute is an AddonLoadError naming the reference.

        Returns
        ----------
        None
            Nothing.
    """
    reference: LazyRef = ref("json:dumps")
    Assertion.eq((reference.module, reference.attribute, reference.resolved), ("json", "dumps", False), "parts")
    Assertion(reference.resolve() is json.dumps and reference.resolved and reference.resolve() is json.dumps, "resolve and cache")
    Assertion(ref("json").resolve() is json and ref("json").attribute is None, "module reference")
    Assertion(ref("json.decoder:JSONDecoder.decode").resolve() is json.decoder.JSONDecoder.decode, "dotted attribute")
    Assertion.eq(ref("json:dumps"), ref("json:dumps"), "references compare by target")
    for target in ("", "json:", ":dumps", "json dumps", "json::dumps", "1json", "json:dumps:x"):
        _refused(lambda target=target: ref(target), f"target {target!r}")
    missing: AddonLoadError | None = expect_error(AddonLoadError, ref("jt_api_no_such_module:X").resolve, message="missing module")
    Assertion(missing is not None and "jt_api_no_such_module:X" in str(missing), "message names the reference")
    expect_error(AddonLoadError, ref("json:no_such_attribute").resolve, message="missing attribute")


def JT_require_revision() -> None:
    """
        `require` accepts the current revision and refuses a newer revision or another major version.

        Returns
        ----------
        None
            Nothing.
    """
    require(0)
    require(jccs_api.API_REVISION)
    require((jccs_api.API_VERSION, 0))
    expect_error(AddonApiError, require, jccs_api.API_REVISION + 1, message="newer revision accepted")
    expect_error(AddonApiError, require, (jccs_api.API_VERSION + 1, 0), message="newer major accepted")
    expect_error(AddonApiError, require, (0, 0), message="older major accepted")
    expect_error(TypeError, require, "1", message="text revision accepted")
    Assertion(issubclass(AddonApiError, AddonLoadError) and issubclass(AddonLoadError, ConfigError), "error family")


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

def JT_addon_error_definitions() -> None:
    """
        Addon errors inherit the JCCS classes, carry `code` and `advice`, default to exit 4 for AddonError, and a class
        defined outside `sources` with an outcome exit code (0, 10, 84, 130) is refused at creation (API-06).

        Returns
        ----------
        None
            Nothing.
    """
    class TargetError(AddonError):
        """The configured target is not supported."""

        code = "sample:E0001"
        advice = "Set a supported target."

    error: TargetError = TargetError("bad target", "hint")
    Assertion(isinstance(error, JccsError) and error.exit_code == ExitCode.ENVIRONMENT, "AddonError defaults")
    Assertion.eq((TargetError.code, TargetError.advice, AddonError.code, JccsError.advice), ("sample:E0001", "Set a supported target.", None, None), "code and advice")

    class SettingError(ConfigError):
        """A setting is wrong."""

        exit_code = ExitCode.CONFIG

    Assertion.eq(SettingError("x").exit_code, ExitCode.CONFIG, "config error accepted")
    for exit_code in (ExitCode.OK, ExitCode.FINDINGS, ExitCode.UPDATE_AVAILABLE, ExitCode.INTERRUPTED, 84):
        def define(exit_code: Any = exit_code) -> type:
            """
                Define an addon error with an outcome exit code.

                Parameters
                ----------
                exit_code : Any
                    The exit code.

                Returns
                ----------
                type
                    The class (never reached).
            """
            return type("OutcomeError", (AddonError,), {"exit_code": exit_code, "__module__": "jccs_sample.errors"})

        expect_error(InvalidErrorDefinition, define, message=f"exit code {exit_code} accepted")
    internal: type = type("InternalOutcome", (JccsError,), {"exit_code": ExitCode.FINDINGS, "__module__": "sources.fake"})
    Assertion.eq(internal.exit_code, ExitCode.FINDINGS, "classes of sources may use any exit code")


# ---------------------------------------------------------------------------
# check_manifest
# ---------------------------------------------------------------------------

def _manifest_problems(overrides: dict[str, str | None]) -> tuple[str, ...]:
    """
        Problems `check_manifest` finds on the fake addon with some files replaced.

        Parameters
        ----------
        overrides : dict[str, str | None]
            Files to replace (None removes one).

        Returns
        ----------
        tuple[str, ...]
            The problems.
    """
    with addon_package(overrides=overrides) as module:
        return check_manifest(module.ADDON)


def JT_check_manifest_validator() -> None:
    """
        `check_manifest` resolves `validate_settings` and calls it with the default values of the config keys: a
        validator that accepts them passes.

        Returns
        ----------
        None
            Nothing.
    """
    accepting: str = "def validate(values):\n    if values != {\"width\": 80}:\n        raise ValueError(values)\n"
    Assertion.eq(_manifest_problems({"jt_api_fake/addon.py": VALIDATED_ADDON, "jt_api_fake/settings.py": accepting}), (), "sound validator")


def JT_check_manifest_sound() -> None:
    """
        The fake addon passes `check_manifest`: references import and have the right types, the rulesets exist, no
        module imports `sources`; a non-manifest is refused.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_manifest_problems({}), (), "sound addon")
    Assertion.eq(check_manifest("addon"), ("expected an Addon, got str",), "not a manifest")  # type: ignore[arg-type]


def JT_check_manifest_refusals() -> None:
    """
        `check_manifest` reports broken references, wrong types, a frontend named after another language, error codes
        of another package, bad self-test cases, missing package data, an unsupported API and imports of `sources`.

        Returns
        ----------
        None
            Nothing.
    """
    base: str = "jt_api_fake/"
    cases: dict[str, tuple[dict[str, str | None], str]] = {
        "missing frontend": ({base + "frontend.py": "X = 1\n"}, "languages.fake.frontend: The reference 'jt_api_fake.frontend:FakeFrontend' names a missing attribute"),
        "frontend of another language": ({base + "frontend.py": (
            "from jccs_api.frontend import LanguageFrontend, TextUnit\n\nclass FakeFrontend(LanguageFrontend):\n    name = \"other\"\n\n"
            "    def analyse(self, source, hints):\n        return TextUnit(source)\n")}, "the frontend is named 'other', not 'fake'"),
        "frontend not a frontend": ({base + "frontend.py": "class FakeFrontend:\n    pass\n"}, "expected a LanguageFrontend subclass or instance"),
        "primitives not a sequence": ({base + "primitives.py": "PRIMITIVES = 3\n"}, "primitives: expected a sequence of Primitive instances"),
        "fixer not a fixer": ({base + "fixers.py": "FIXERS = (object(),)\n"}, "fixers: item 0 is object, not a Fixer instance"),
        "error code of another package": ({base + "errors.py": (
            "from jccs_api.errors import AddonError\n\nclass FakeError(AddonError):\n    code = \"other:E1\"\n")}, "does not start with 'fake:'"),
        "self-test not cases": ({base + "selftest.py": "def cases():\n    return (1,)\n"}, "selftest: item 0 is int, not a SelfTestCase"),
        "self-test raising": ({base + "selftest.py": "def cases():\n    raise RuntimeError('boom')\n"}, "selftest: calling the function raised RuntimeError: boom"),
        "imports sources": ({base + "primitives.py": "from sources.enums import Layer\nPRIMITIVES = ()\n"}, "imports 'sources'; import jccs_api instead"),
        "ruleset without ruleset.ini": ({base + "rulesets/fakeset/ruleset.ini": None}, "rulesets: 'fakeset' has no ruleset.ini"),
        "api 2": ({base + "addon.py": FAKE_ADDON.replace("api=1,", "api=2,")}, "api: the addon targets jccs_api 2"),
        "newer revision": ({base + "addon.py": FAKE_ADDON.replace("api=1,", f"api=(1, {jccs_api.API_REVISION + 1}),")}, "api: the addon needs jccs_api 1."),
        "missing rulesets": ({base + "addon.py": FAKE_ADDON.replace("rulesets=\"rulesets\"", "rulesets=\"rules\"")}, "rulesets: package-data directory 'rules' not found"),
        "reference into sources": ({base + "addon.py": FAKE_ADDON.replace("jt_api_fake.fixers:FIXERS", "sources.fixers.registry:FIXERS")}, "a reference points into 'sources'"),
        "validator not callable": ({base + "addon.py": VALIDATED_ADDON, base + "settings.py": "validate = 3\n"}, "validate_settings: expected a function, got int"),
        "validator refusing the defaults": ({base + "addon.py": VALIDATED_ADDON, base + "settings.py": REFUSING_VALIDATOR},
                                            "validate_settings: the default values are refused: ConfigError: width 80 is refused."),
        "validator missing": ({base + "addon.py": VALIDATED_ADDON}, "validate_settings: Cannot import"),
    }
    for label, (overrides, expected) in cases.items():
        problems: tuple[str, ...] = _manifest_problems(overrides)
        Assertion(any(expected in problem for problem in problems), f"{label}: {expected!r} not in {problems}")


def JT_addon_rule_pages() -> None:
    """
        `generate_rule_pages` writes the README and one page per category of each ruleset of the addon, in the JCCS
        format, with its own marker and absolute links to the JCCS documentation; a second run changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_package() as module, tempfile.TemporaryDirectory(prefix="jt-api-docs-") as directory:
        output: Path = Path(directory)
        pages: tuple[Path, ...] = generate_rule_pages(module.ADDON, output)
        Assertion.eq([page.relative_to(output).as_posix() for page in pages], ["fakeset/README.md", "fakeset/lines.md"], "pages")
        readme: str = pages[0].read_text(encoding="utf-8")
        category: str = pages[1].read_text(encoding="utf-8")
        Assertion(readme.startswith(API_MARKER) and category.startswith(API_MARKER), "marker")
        Assertion("`fake:fakeset`" in readme and "`FK-L1`" in readme and "](lines.md#" in readme, "ruleset table")
        Assertion("`fake:fakeset/lines/long_lines`" in category and "](README.md)" in category, "category page")
        Assertion("](../" not in readme + category and "/blob/main/docs/reference/cli/rule.md)" in category, "links leave no relative parent")
        for page in pages:
            os.utime(page, ns=(0, 0))
        Assertion.eq(generate_rule_pages(module.ADDON, output), pages, "second run")
        Assertion.eq({page: page.stat().st_mtime_ns for page in pages}, {page: 0 for page in pages}, "unchanged pages rewritten")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of jccs_api.addon, the addon errors, check_manifest and jccs_api.docs (plan 18, section 4; plan 19).
def JT_addon_docs_url_set_placeholder() -> None:
    """
        `docs_url` accepts the `{set}` placeholder, and `reference_link` fills it with the ruleset name of the rule
        (empty when the rule has none).

        Returns
        ----------
        None
            Nothing.
    """
    manifest: Addon = _addon(docs_url="https://example.org/{set}/{category}/{code}")
    addons: dict[str, Any] = {"jccs-sample": SimpleNamespace(manifest=manifest)}
    rule: Any = SimpleNamespace(docs_url=None, package="jccs-sample", from_addon=True, category="style", name="names",
                                code="SMP-S1", id="sample:core/style/names", ruleset="core", builtin=False)
    Assertion.eq(reference_link(rule, addons), "https://example.org/core/style/SMP-S1", "{set} filled")
    rule.ruleset = None
    Assertion.eq(reference_link(rule, addons), "https://example.org//style/SMP-S1", "{set} without a ruleset")


JTT_JCCS_API_Addon: JarTest = JarTest()
JTT_JCCS_API_Addon.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_API_Addon.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_API_Addon))
