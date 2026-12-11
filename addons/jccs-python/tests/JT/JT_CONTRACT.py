from collections.abc import Mapping

from jarbin_toolkit_jartest import JarTest

from jccs_api.testing import addon_contract_suite
from jccs_python.addon import ADDON

from .helpers import corpus, suite_exit_code


# Sample files of the `python` language for the frontend contract: the corpus (every token kind, non-ASCII, tabs, a
# stub), a script claimed by its shebang, CRLF line breaks, and broken files (truncated copies are added by the kit).
SAMPLES: Mapping[str, Mapping[str, str | bytes]] = {
    "python": {
        **corpus(),
        "scripts/run": "#!/usr/bin/env python3\nprint('hello')\n",
        "crlf.py": "def f():\r\n    return {'a': 1}\r\n\r\nx = f'{{a}}'\r\n",
        "broken.py": b"s = 'unterminated\nx = (1,\n\xff\ndef ok():\n\treturn 1\r\n",
        "indent.py": "if x:\n    a = 1\n  b = 2\nc = 3\n",
    },
}


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Contract of the addon (jccs_api.testing): manifest, rules and their examples, primitives, fixers, frontend.
JTT_PYTHON_CONTRACT: JarTest = addon_contract_suite(ADDON, SAMPLES)

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_CONTRACT.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_CONTRACT))
