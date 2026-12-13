import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import FixContext
from jccs_api.primitives import Layer
from jccs_api.testing import FixResult, run_fix
from jccs_python.addon import ADDON
from jccs_python.fixers import FIXERS
from jccs_python.fixers.docstrings import edit_distance
from jccs_python.fixers.layout import FixShebang
from jccs_python.fixers.module import dunder_all_text, file_quote, public_names
from jccs_python.fixers.layout import file_layout
from jccs_python.fixers.proofs import parse
from jccs_python.frontend import PythonFrontend
from jccs_python.primitives.code import Imports

from ..helpers import source, suite_exit_code
from ..projects import SET_CONFIGS


# Kinds of the fixers of plan 28 M6 tested here (`docstring_template` renames are tested with the template).
M6_KINDS: tuple[str, ...] = ("raw_docstring", "capitalize_comment", "fix_shebang", "exception_base", "add_total_ordering", "wrap_main_guard",
                             "insert_dunder_all", "move_module_dunders", "hoist_import", "import_module")


def _fix(files: Mapping[str, str], code: str, set_name: str, unsafe: bool = True) -> FixResult:
    """
        `jccs check --fix [--unsafe-fixes]` on files held in memory, with one rule only.

        Parameters
        ----------
        files : Mapping[str, str]
            Content by path.
        code : str
            Code of the rule.
        set_name : str
            Ruleset.
        unsafe : bool
            Apply the unsafe fixes too.

        Returns
        ----------
        FixResult
            The result.
    """
    return run_fix(dict(files), SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",), only=(code,), unsafe=unsafe)


def _fixed(label: str, files: Mapping[str, str], expected: Mapping[str, str], code: str, set_name: str, unsafe: bool = True) -> None:
    """
        Assert that the fix of a rule gives the expected files, leaves no finding of the rule, and that a second run
        changes nothing (idempotence).

        Parameters
        ----------
        label : str
            Case label.
        files : Mapping[str, str]
            Content by path.
        expected : Mapping[str, str]
            Expected content of the changed files.
        code : str
            Code of the rule.
        set_name : str
            Ruleset.
        unsafe : bool
            Apply the unsafe fixes too.

        Returns
        ----------
        None
            Nothing.
    """
    first: FixResult = _fix(files, code, set_name, unsafe)
    changed: dict[str, str] = {path: text for path, text in first.files.items() if text != files.get(path)}
    Assertion.eq(changed, dict(expected), f"{label}: fixed")
    Assertion.eq([diagnostic.code for diagnostic in first.diagnostics if diagnostic.code == code], [], f"{label}: nothing left")
    second: FixResult = _fix(first.files, code, set_name, unsafe)
    Assertion.eq((len(second.applied), dict(second.files)), (0, dict(first.files)), f"{label}: idempotent")


def _refused(label: str, files: Mapping[str, str], code: str, set_name: str) -> None:
    """
        Assert that the fix of a rule is refused: nothing changes and the finding stays.

        Parameters
        ----------
        label : str
            Case label.
        files : Mapping[str, str]
            Content by path.
        code : str
            Code of the rule.
        set_name : str
            Ruleset.

        Returns
        ----------
        None
            Nothing.
    """
    result: FixResult = _fix(files, code, set_name)
    Assertion.eq({path: text for path, text in result.files.items() if text != files.get(path)}, {}, f"{label}: refused")
    Assertion(code in [diagnostic.code for diagnostic in result.diagnostics], f"{label}: finding kept")


def JT_module_fixers_registered() -> None:
    """
        Every fixer of plan 28 M6 is registered, unsafe ones with a proof, and `raw_docstring` is the only safe one.

        Returns
        ----------
        None
            Nothing.
    """
    kinds: dict[str, Any] = {fixer.kind: fixer for fixer in FIXERS}
    Assertion.eq([kind for kind in M6_KINDS if kind not in kinds], [], "registered")
    Assertion.eq([kind for kind in M6_KINDS if kind != "raw_docstring" and not kinds[kind].proofs], [], "unsafe fixers name a proof")


def JT_module_fixers_raw_docstring() -> None:
    """
        P-08: a docstring whose escapes are all invalid gets the `r` prefix, `\\\\` becomes `\\`; a meaningful escape,
        a `u` prefix and a raw form ending with a backslash are refused.

        Returns
        ----------
        None
            Nothing.
    """
    _fixed("invalid escape", {"a.py": '"""Match \\d+ digits."""\n'}, {"a.py": 'r"""Match \\d+ digits."""\n'}, "PYPEP257-D301", "pep257", unsafe=False)
    _fixed("doubled backslash", {"a.py": '"""Match \\\\d and \\s."""\n'}, {"a.py": 'r"""Match \\d and \\s."""\n'}, "PYPEP257-D301", "pep257", unsafe=False)
    for label, text in (("newline escape", '"""Tab\\there \\d."""\n'), ("unicode prefix", 'u"""Uni \\d."""\n'),
                        ("ends with a backslash", '"""End \\\\"""\n'), ("hex escape", '"""Byte \\x41 \\d."""\n')):
        _refused(label, {"a.py": text}, "PYPEP257-D301", "pep257")


def JT_module_fixers_capitalize_comment() -> None:
    """
        P-10: the first letter of a comment is capitalised; a unit, a name of another module of the project and a
        word glued to code are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "total = 0\n# add every price.\nprice = 1  # in cents.\n"
    _fixed("sentence", {"a.py": text}, {"a.py": "total = 0\n# Add every price.\nprice = 1  # In cents.\n"}, "PYPEP8-P701", "pep8")
    _refused("unit", {"a.py": "total = 0\n# ms between two polls.\n"}, "PYPEP8-P701", "pep8")
    _refused("other module", {"a.py": "total = 0\n# helper does it.\n", "b.py": "def helper():\n    return 1\n"}, "PYPEP8-P701", "pep8")
    _refused("abbreviation", {"a.py": "total = 0\n# etc. is fine.\n"}, "PYPEP8-P701", "pep8")


def JT_module_fixers_fix_shebang() -> None:
    """
        P-12: `form` writes `#!/usr/bin/env python3`; `module` removes the `#!` line of a module without entry code,
        and is refused for a script, an executable file and a file held in memory.

        Returns
        ----------
        None
            Nothing.
    """
    tool: str = '#!/usr/bin/python\n"""Tool."""\n\n\ndef main():\n    pass\n\n\nif __name__ == "__main__":\n    main()\n'
    _fixed("form", {"tool.py": tool}, {"tool.py": tool.replace("/usr/bin/python", "/usr/bin/env python3")}, "PYGOOGLE-M2", "google")
    library: str = '#!/usr/bin/env python3\n"""Library."""\n\n\ndef helper():\n    pass\n'
    _refused("module in memory", {"lib.py": library}, "PYGOOGLE-M2", "google")
    parameters: Mapping[str, Any] = MappingProxyType({"aspect": "shebang_without_main"})
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=1, column=1), data={})
    with tempfile.TemporaryDirectory() as root:
        path: Path = Path(root) / "lib.py"
        path.write_text(library)
        context: FixContext = FixContext(source(library, "lib.py"), None, diagnostic, parameters, root)
        edits: tuple[Any, ...] = FixShebang().propose(context)
        after: str = library[:edits[0].start] + edits[0].replacement + library[edits[0].end:] if edits else library
        Assertion.eq(after, library.split("\n", 1)[1], "module: line removed")
        Assertion(FixShebang().proof(context, after), "module: proven")
        Assertion(not FixShebang().proof(context, after.replace("helper", "other")), "proof refuses a code change")
        os.chmod(path, 0o755)
        Assertion.eq(FixShebang().propose(context), (), "executable: refused")
        script: str = library + "\nhelper()\n"
        path.write_text(script)
        os.chmod(path, 0o644)
        Assertion.eq(FixShebang().propose(FixContext(source(script, "lib.py"), None, diagnostic, parameters, root)), (), "script: refused")


def JT_module_fixers_exception_base() -> None:
    """
        P-34: `BaseException` becomes `Exception`, `builtins.BaseException` too; refused when the module binds
        `Exception`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "class AppError(BaseException):\n    pass\n"
    _fixed("plain", {"a.py": text}, {"a.py": "class AppError(Exception):\n    pass\n"}, "PYPEP8-P1004", "pep8")
    dotted: str = "import builtins\n\n\nclass AppError(builtins.BaseException):\n    pass\n"
    _fixed("dotted", {"a.py": dotted}, {"a.py": dotted.replace("builtins.BaseException", "builtins.Exception")}, "PYPEP8-P1004", "pep8")
    _refused("rebound", {"a.py": "Exception = 1\n\n\n" + text}, "PYPEP8-P1004", "pep8")


def JT_module_fixers_total_ordering() -> None:
    """
        P-33: `@functools.total_ordering` and `import functools` (at its sorted place) for a class with `__eq__` and one
        ordering method; an existing import is reused; refused without `__eq__` or with two ordering methods.

        Returns
        ----------
        None
            Nothing.
    """
    methods: str = "    def __eq__(self, other):\n        return True\n\n    def __lt__(self, other):\n        return False\n"
    alone: str = '"""V."""\n\n\nclass Version:\n' + methods
    _fixed("no import", {"a.py": alone}, {"a.py": '"""V."""\n\n\nimport functools\n\n\n@functools.total_ordering\nclass Version:\n' + methods},
           "PYPEP8-P1007", "pep8")
    block: str = '"""V."""\n\nimport os\nimport sys\n\n\nclass Version:\n' + methods
    _fixed("sorted import", {"a.py": block},
           {"a.py": '"""V."""\n\nimport functools\nimport os\nimport sys\n\n\n@functools.total_ordering\nclass Version:\n' + methods}, "PYPEP8-P1007", "pep8")
    imported: str = '"""V."""\n\nfrom functools import total_ordering\n\n\nclass Version:\n' + methods
    _fixed("imported name", {"a.py": imported}, {"a.py": imported.replace("class Version", "@total_ordering\nclass Version")}, "PYPEP8-P1007", "pep8")
    _refused("no __eq__", {"a.py": '"""V."""\n\n\nclass Version:\n    def __lt__(self, other):\n        return False\n'}, "PYPEP8-P1007", "pep8")
    _refused("two orderings", {"a.py": alone + "\n    def __gt__(self, other):\n        return False\n"}, "PYPEP8-P1007", "pep8")
    _refused("functools bound", {"a.py": '"""V."""\n\nfunctools = None\n\n\nclass Version:\n' + methods}, "PYPEP8-P1007", "pep8")


def JT_module_fixers_main_guard() -> None:
    """
        P-37: the trailing calls after the last definition move under `if __name__ == '__main__':` with their comments;
        refused with an assignment after the definitions, code between definitions, or no definition.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = '"""Tool."""\n\n\ndef main():\n    """Run."""\n    print(\'run\')\n\n\n'
    _fixed("calls", {"tool.py": head + "# Run it.\nmain()\nprint('done')\n"},
           {"tool.py": head + "if __name__ == '__main__':\n    # Run it.\n    main()\n    print('done')\n"}, "PYGOOGLE-M1", "google")
    _refused("assignment", {"tool.py": head + "main()\nRESULT = 1\n"}, "PYGOOGLE-M1", "google")
    _refused("code between definitions", {"tool.py": head + "main()\n\n\ndef other():\n    \"\"\"Other.\"\"\"\n\n\nother()\n"}, "PYGOOGLE-M1", "google")
    _refused("no definition", {"tool.py": '"""Tool."""\n\nprint(\'run\')\n'}, "PYGOOGLE-M1", "google")
    _refused("multi-line string", {"tool.py": head + "print('''a\nb''')\n"}, "PYGOOGLE-M1", "google")


def JT_module_fixers_dunder_all() -> None:
    """
        P-38: `__all__` lists the sorted public names after the docstring, with the quote of the file, wrapped when
        long; refused when a public name is bound inside an `if`.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = '"""Helpers."""\n\n\ndef run():\n    pass\n\n\nclass Tool:\n    pass\n\n\nLIMIT = 3\n_HIDDEN = 1\n'
    _fixed("names", {"a.py": text}, {"a.py": text.replace('"""Helpers."""\n\n\n', '"""Helpers."""\n\n\n__all__ = ["LIMIT", "Tool", "run"]\n\n\n')},
           "PYPEP8-P1101", "pep8")
    _refused("conditional name", {"a.py": text + "if LIMIT:\n    def other():\n        pass\n"}, "PYPEP8-P1101", "pep8")
    tree: Any = parse("def a():\n    pass\n\n\nb = 1\n_c = 2\n")
    Assertion.eq(public_names(tree), ["a", "b"], "public names")
    long: list[str] = [f"name_number_{index}" for index in range(6)]
    Assertion.eq(dunder_all_text(long, "'", "    ", "\n").splitlines()[:2], ["__all__ = [", "    'name_number_0',"], "long list wrapped")
    Assertion.eq(file_quote(file_layout(FixContext(source("a = 'x'\nb = 'y'\nc = \"z\"\n"), None, SimpleNamespace(location=None, data={})))), "'",
                 "quote of the file")


def JT_module_fixers_move_dunders() -> None:
    """
        P-39: a late dunder moves above the imports, after the dunders already there, with its comment; refused for a
        value that is not a literal.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = '"""Run."""\n\nimport os\n\n# The release.\n__version__ = "1.0"\n'
    _fixed("first dunder", {"a.py": text}, {"a.py": '"""Run."""\n\n# The release.\n__version__ = "1.0"\n\nimport os\n'}, "PYPEP8-P203", "pep8")
    two: str = '"""Run."""\n\n__all__ = []\n\nimport os\n\n__version__ = "1.0"\n\nX = os.sep\n'
    _fixed("after the others", {"a.py": two}, {"a.py": '"""Run."""\n\n__all__ = []\n__version__ = "1.0"\n\nimport os\n\nX = os.sep\n'},
           "PYPEP8-P203", "pep8")
    _refused("not a literal", {"a.py": '"""Run."""\n\nimport os\n\n__version__ = os.sep\n'}, "PYPEP8-P203", "pep8")


def JT_module_fixers_hoist_import() -> None:
    """
        P-43: a late import after literal constants moves into the import block at its sorted place; refused after a
        call, an `if`, or when its group has no import in the block.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = '"""Late."""\n\nimport os\n\nLIMIT = 3\n\nimport sys\n'
    _fixed("pep8", {"a.py": text}, {"a.py": '"""Late."""\n\nimport os\nimport sys\n\nLIMIT = 3\n'}, "PYPEP8-E402", "pep8")
    _fixed("google", {"a.py": text.replace("import os", "import abc")}, {"a.py": '"""Late."""\n\nimport abc\nimport sys\n\nLIMIT = 3\n'}, "PYGOOGLE-I7",
           "google")
    _refused("after a call", {"a.py": '"""Late."""\n\nimport os\n\nprint(os.name)\n\nimport sys\n'}, "PYPEP8-E402", "pep8")
    _refused("after an if", {"a.py": '"""Late."""\n\nimport os\n\nif os.name:\n    pass\nLIMIT = 3\n\nimport sys\n'}, "PYPEP8-E402", "pep8")
    _refused("other group", {"a.py": '"""Late."""\n\nimport os\n\nLIMIT = 3\n\nimport requests\n'}, "PYPEP8-E402", "pep8")


def JT_module_fixers_import_module() -> None:
    """
        P-42: `from a.b import f` becomes `from a import b` and each use `b.f` (`import json` for a top-level module);
        refused when the name is rebound, mentioned in a string, imported from this module by another file, or in a
        package `__init__.py`.

        Returns
        ----------
        None
            Nothing.
    """
    package: dict[str, str] = {"app/__init__.py": '"""App."""\n', "app/util.py": '"""Util."""\n\n\nclass Helper:\n    """Help."""\n'}
    main: str = '"""Main."""\n\nfrom app.util import Helper\n\n\ndef main():\n    """Run."""\n    return Helper()\n'
    _fixed("first party", {**package, "main.py": main}, {"main.py": main.replace("from app.util import Helper", "from app import util").replace("return Helper()",
                                                                                                                                         "return util.Helper()")},
           "PYGOOGLE-I1", "google")
    decoder: str = '"""Main."""\n\nfrom json import JSONDecoder\n\nDECODER = JSONDecoder\n'
    _fixed("top-level module", {"main.py": decoder}, {"main.py": '"""Main."""\n\nimport json\n\nDECODER = json.JSONDecoder\n'}, "PYGOOGLE-I1", "google")
    _refused("rebound", {"main.py": decoder + "JSONDecoder = None\n"}, "PYGOOGLE-I1", "google")
    _refused("string", {"main.py": decoder + "NAMES = ['JSONDecoder']\n"}, "PYGOOGLE-I1", "google")
    _refused("module name taken", {"main.py": decoder + "json = None\n"}, "PYGOOGLE-I1", "google")
    _refused("re-export", {"pkg/__init__.py": decoder}, "PYGOOGLE-I1", "google")
    elsewhere: FixResult = _fix({"main.py": decoder, "other.py": '"""Other."""\n\nfrom main import JSONDecoder\n\nX = JSONDecoder\n'}, "PYGOOGLE-I1", "google")
    Assertion.eq(elsewhere.files["main.py"], decoder, "imported elsewhere: refused in the module that holds the name")


def JT_module_fixers_project_scope() -> None:
    """
        `python:imports` declares the PROJECT layer for `modules_only` only (PYGOOGLE-I1 reads the module index), the
        frontend offers it, and a first-party function imported from a module is fixed end to end (its finding exists
        only on the whole project, where the fix verification counts it).

        Returns
        ----------
        None
            Nothing.
    """
    primitive: Imports = Imports()
    layers: dict[str, Any] = {aspect: primitive.required_layer(SimpleNamespace(parameters={"aspect": SimpleNamespace(value=aspect, reference=None)}))
                              for aspect in Imports.aspects}
    Assertion.eq({aspect for aspect, layer in layers.items() if layer == Layer.PROJECT}, {"modules_only"}, "modules_only only")
    Assertion(Layer.PROJECT in PythonFrontend.layers, "frontend offers the project layer")
    package: dict[str, str] = {"app/__init__.py": '"""App."""\n', "app/util.py": '"""Util."""\n\n\ndef helper():\n    """Help."""\n    return 1\n'}
    main: str = '"""Main."""\n\nfrom app.util import helper\n\n\ndef main():\n    """Run."""\n    return helper()\n'
    _fixed("first-party function", {**package, "main.py": main},
           {"main.py": main.replace("from app.util import helper", "from app import util").replace("return helper()", "return util.helper()")},
           "PYGOOGLE-I1", "google")


def JT_module_fixers_edit_distance() -> None:
    """
        Edit distance of `docstring_template` renames (P-49): a swap of two neighbours counts once.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([edit_distance("frist", "first"), edit_distance("key", "keys"), edit_distance("a", "a"), edit_distance("abc", "xyz")], [1, 1, 0, 3],
                 "distances")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the module structure, comment and docstring fixers of plan 28 M6.
JTT_PYTHON_UNITS_ModuleFixers: JarTest = JarTest()
JTT_PYTHON_UNITS_ModuleFixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_ModuleFixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_ModuleFixers))
