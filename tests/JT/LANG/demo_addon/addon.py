"""
    Manifest of the test-only `demo` addon: a language with a syntax tree whose rules use the generic primitives of JCCS
    (plan 21, section 4.2) and whose frontend reads `[addon:demo] keyword`, checked when the configuration loads, or the
    keyword of the project file `demo.toml`.
"""
from jccs_api import Addon, ConfigKey, Language, ref


# The manifest.
ADDON: Addon = Addon(
    name="demo",
    api=1,
    title="Demo",
    summary="Test-only language with a syntax tree (*.demo).",
    issues="https://example.org/demo/issues",
    languages=(
        Language(
            name="demo",
            kinds={"source": ("*.demo",)},
            frontend=ref("tests.JT.LANG.demo_addon.frontend:DemoFrontend"),
            comment_syntax=("#",),
            project_files=("demo.toml",),
        ),
    ),
    fixers=ref("tests.JT.LANG.demo_addon.fixers:FIXERS"),
    rulesets="rulesets",
    config=(
        ConfigKey("keyword", "str", default="fn", description="Keyword that opens a function."),
    ),
    validate_settings=ref("tests.JT.LANG.demo_addon.settings:validate_settings"),
)
