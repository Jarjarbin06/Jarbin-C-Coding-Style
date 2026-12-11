from collections.abc import Mapping

from jarbin_toolkit_jartest import JarTest

from jccs_api.testing import addon_contract_suite
from jccs_cpp.addon import ADDON

from .helpers import corpus, suite_exit_code


# Sample files of the `cpp` language for the frontend contract: the valid corpus, plus broken files (unterminated raw
# string and comment, unbalanced braces and templates, invalid UTF-8, CRLF and a BOM).
SAMPLES: Mapping[str, Mapping[str, str | bytes]] = {
    "cpp": {
        **corpus(),
        "broken.cpp": b"class A { void f( { std::vector<std::map<int, x;\n}}} R\"x(open\xff\n",
        "crlf_bom.hpp": b"\xef\xbb\xbf#pragma once\r\nint a; /* open\r\n",
    },
}


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Contract of the addon (jccs_api.testing): manifest, rules and their examples, primitives, fixers, frontend.
JTT_CPP_CONTRACT: JarTest = addon_contract_suite(ADDON, SAMPLES)

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_CONTRACT.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_CONTRACT))
