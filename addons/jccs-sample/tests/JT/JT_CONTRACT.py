from collections.abc import Mapping

from jarbin_toolkit_jartest import JarTest

from jccs_api.testing import addon_contract_suite
from jccs_sample.addon import ADDON

from .helpers import suite_exit_code


# Sample files of the `sample` language for the frontend contract: every token kind, an unterminated string, CRLF.
SAMPLES: Mapping[str, Mapping[str, str | bytes]] = {
    "sample": {
        "main.smp": "# Greets the world.\nlet name = \"world\"\nprint name\n",
        "loop.smp": "IF ready\r\n\tPrint 42 + x\r\nend\r\n",
        "broken.smp": b"let s = \"unterminated\n\xff@@\n",
    },
}


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Contract of the addon (jccs_api.testing): manifest, rules and their examples, primitives, fixers, frontend.
JTT_SAMPLE_CONTRACT: JarTest = addon_contract_suite(ADDON, SAMPLES)

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_SAMPLE_CONTRACT.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_SAMPLE_CONTRACT))
