"""
    Manifest of the sample addon (plan 18, section 4): what the entry point `jccs.addons` named `sample` loads. It must
    stay cheap to import: the frontend, primitives, fixers, settings validator, errors and self-test are lazy references, imported only
    when a command needs them.
"""
from jccs_api import Addon, ConfigKey, Language, ref


# Default of the `max_statements` key of `[addon:sample]` (also read by the primitive when the key is absent).
DEFAULT_MAX_STATEMENTS: int = 20

# The manifest.
ADDON: Addon = Addon(
    name="sample",
    api=1,
    title="Sample",
    summary="Sample language (*.smp): the template of JCCS addons.",
    homepage="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/tree/main/addons/jccs-sample",
    issues="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues",
    docs_url="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/addons/jccs-sample/README.md#{category}",
    languages=(
        Language(
            name="sample",
            kinds={"source": ("*.smp",)},
            frontend=ref("jccs_sample.frontend:SampleFrontend"),
            comment_syntax=("#",),
        ),
    ),
    primitives=ref("jccs_sample.primitives:PRIMITIVES"),
    fixers=ref("jccs_sample.fixers:FIXERS"),
    rulesets="rulesets",
    presets="presets",
    config=(
        ConfigKey("max_statements", "int", default=DEFAULT_MAX_STATEMENTS, minimum=1, description="Most statements in one sample file."),
    ),
    validate_settings=ref("jccs_sample.settings:validate_settings"),
    errors=ref("jccs_sample.errors"),
    selftest=ref("jccs_sample.selftest:cases"),
)
