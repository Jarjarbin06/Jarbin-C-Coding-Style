from collections.abc import Mapping

from jarbin_toolkit_jartest import JarTest

from jccs_api.testing import addon_contract_suite
from jccs_typescript.addon import ADDON

from .helpers import corpus, suite_exit_code


# Sample files of the `typescript` language for the frontend contract: the valid corpus, plus broken files (an
# unterminated template, regular expression and comment, unbalanced braces and JSX, invalid UTF-8, CRLF and a BOM).
SAMPLES: Mapping[str, Mapping[str, str | bytes]] = {
    "typescript": {
        **corpus(),
        "broken.ts": b"class A { m( { let x = `a${b\n}}} /re\xff\n",
        "broken.tsx": b"const v = <div a=\"x\"><span>{y</div>\n",
        "crlf_bom.d.ts": b"\xef\xbb\xbfdeclare const a: number;\r\n/* open\r\n",
    },
}


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Contract of the addon (jccs_api.testing): manifest, rules and their examples, primitives, fixers, frontend.
JTT_TYPESCRIPT_CONTRACT: JarTest = addon_contract_suite(ADDON, SAMPLES)

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_CONTRACT.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_CONTRACT))
