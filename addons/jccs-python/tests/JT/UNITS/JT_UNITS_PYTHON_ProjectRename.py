import json
from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import FixContext
from jccs_api.testing import FixResult, run_fix
from jccs_python.addon import ADDON
from jccs_python.constants import SYMBOL_INDEX_KEY
from jccs_python.fixers.layout import file_layout
from jccs_python.fixers.rename import RenameSymbol
from jccs_python.fixers.symbols import FileRename, project_alpha_proof
from jccs_python.frontend import ImportFacts, PythonFrontend, SymbolIndex, import_facts

from ..helpers import analyse, source, suite_exit_code
from ..projects import SET_CONFIGS


# Module of the project renames: a public function with a mixedCase name (PYPEP8-N802).
SHAPES: str = '"""Shapes."""\n\n\ndef computeArea(radius):\n    """Return the area."""\n    return 3.14 * radius ** 2\n'

# The same module once renamed.
SHAPES_FIXED: str = SHAPES.replace("computeArea", "compute_area")

# Package of the module.
PACKAGE: dict[str, str] = {"pkg/__init__.py": '"""Package."""\n', "pkg/shapes.py": SHAPES}


def _rename(files: Mapping[str, str], only: tuple[str, ...] = ("PYPEP8-N802",), set_name: str = "pep8", config: str = "") -> FixResult:
    """
        `jccs check --fix --unsafe-fixes` on files held in memory, with some rules only.

        Parameters
        ----------
        files : Mapping[str, str]
            Content by path.
        only : tuple[str, ...]
            Rule codes.
        set_name : str
            Ruleset.
        config : str
            Configuration added to the one of the ruleset.

        Returns
        ----------
        FixResult
            The result.
    """
    return run_fix(dict(files), SET_CONFIGS[set_name] + config, addons=(ADDON,), languages=("python",), only=only, unsafe=True)


def _layout(text: str) -> Any:
    """
        Layout of a text, as a fixer reads it.

        Parameters
        ----------
        text : str
            Python text.

        Returns
        ----------
        Any
            The FileLayout.
    """
    return file_layout(FixContext(source(text), None, SimpleNamespace(location=None, data={})))


def _renamed(label: str, files: Mapping[str, str], expected: Mapping[str, str], only: tuple[str, ...] = ("PYPEP8-N802",), set_name: str = "pep8") -> None:
    """
        Assert that a project rename gives the expected files as one fix, leaves no finding of the rule, and that a
        second run changes nothing (idempotence).

        Parameters
        ----------
        label : str
            Case label.
        files : Mapping[str, str]
            Content by path.
        expected : Mapping[str, str]
            Expected content of the changed files.
        only : tuple[str, ...]
            Rule codes.
        set_name : str
            Ruleset.

        Returns
        ----------
        None
            Nothing.
    """
    first: FixResult = _rename(files, only, set_name)
    changed: dict[str, str] = {path: text for path, text in first.files.items() if text != files.get(path)}
    Assertion.eq(changed, dict(expected), f"{label}: renamed")
    Assertion.eq((len(first.applied), [fix.applicability.value for fix in first.applied]), (1, ["unsafe"]), f"{label}: one unsafe fix")
    Assertion.eq([diagnostic.code for diagnostic in first.diagnostics], [], f"{label}: nothing left")
    second: FixResult = _rename(first.files, only, set_name)
    Assertion.eq((len(second.applied), dict(second.files)), (0, dict(first.files)), f"{label}: idempotent")


def _refused(label: str, files: Mapping[str, str], config: str = "", code: str = "PYPEP8-N802") -> None:
    """
        Assert that a project rename is refused: nothing changes and the finding stays.

        Parameters
        ----------
        label : str
            Case label.
        files : Mapping[str, str]
            Content by path.
        config : str
            Configuration added.
        code : str
            Rule code of the rename.

        Returns
        ----------
        None
            Nothing.
    """
    result: FixResult = _rename(files, (code,), config=config)
    Assertion.eq((len(result.applied), {path: text for path, text in result.files.items() if text != files.get(path)}), (0, {}), f"{label}: refused")
    Assertion(code in [diagnostic.code for diagnostic in result.diagnostics], f"{label}: finding kept")


def JT_project_rename_import_facts() -> None:
    """
        The facts of a file are its imports, relative ones resolved, with their level and stars; they round-trip
        through JSON; a file that does not parse is broken.

        Returns
        ----------
        None
            Nothing.
    """
    facts: ImportFacts = import_facts("src/pkg/sub/m.py", "from . import a\nfrom ..x import b as c\nimport os.path\nimport q as r\nfrom z import *\n"
                                                          "def f():\n    from y import k\n")
    Assertion.eq(facts.names, ("pkg.sub.m", "src.pkg.sub.m"), "module names")
    Assertion.eq(facts.imports, (("pkg.sub", "a", None, True), ("pkg.x", "b", "c", True), ("y", "k", None, False)), "from imports")
    Assertion.eq(facts.modules, (("os.path", None, True), ("q", "r", True)), "imports")
    Assertion.eq(facts.stars, ("z",), "stars")
    Assertion.eq(ImportFacts.from_dict(json.loads(json.dumps(facts.to_dict()))), facts, "JSON round trip")
    Assertion(facts.refers_to(frozenset({"pkg.sub.a"})) and facts.refers_to(frozenset({"os.sep"})) and facts.refers_to(frozenset({"z.w"})),
              "submodule, package and star importers")
    Assertion(not facts.refers_to(frozenset({"other"})), "unrelated module")
    Assertion(import_facts("a.py", "from x import (\n").broken, "broken file")


def JT_project_rename_symbol_index() -> None:
    """
        `PythonFrontend.link` builds the project symbol index: the files of a module (a stub too) and its importers.

        Returns
        ----------
        None
            Nothing.
    """
    texts: dict[str, str] = {"pkg/__init__.py": "", "pkg/shapes.py": "x = 1\n", "pkg/shapes.pyi": "x: int\n", "main.py": "from pkg import shapes\n",
                             "other.py": "import pkg\n", "alone.py": "import os\n"}
    frontend: PythonFrontend = PythonFrontend()
    facts: dict[str, Any] = {path: frontend.facts(analyse(text, path)) for path, text in texts.items()}
    index: Any = frontend.link(MappingProxyType(facts), MappingProxyType({path: source(text, path) for path, text in texts.items()})).data[SYMBOL_INDEX_KEY]
    Assertion(isinstance(index, SymbolIndex), "symbol index")
    Assertion.eq(index.files_of(frozenset({"pkg.shapes"})), ("pkg/shapes.py", "pkg/shapes.pyi"), "module and stub")
    Assertion.eq(index.importers(frozenset({"pkg.shapes"})), ("main.py", "other.py"), "importers")
    Assertion("pkg.shapes" in index.modules.modules, "module index")
    Assertion(frontend.facts(SimpleNamespace()) is None, "no facts of another unit")


def JT_project_rename_renamed() -> None:
    """
        rename_symbol renames a public module-level name in its module and in every first-party module that reaches
        it: `from` imports, module aliases and dotted paths, relative imports, a package that re-exports it with its
        `__all__`, an import under another name, an import inside a function, a stub, and a module bound under
        another name by a package.

        Returns
        ----------
        None
            Nothing.
    """
    _renamed("from import and module attribute", {**PACKAGE, "main.py": '"""Main."""\nfrom pkg.shapes import computeArea\nfrom pkg import shapes\n\n'
                                                                          'print(computeArea(2), shapes.computeArea(1))\n'},
             {"pkg/shapes.py": SHAPES_FIXED, "main.py": '"""Main."""\nfrom pkg.shapes import compute_area\nfrom pkg import shapes\n\n'
                                                        'print(compute_area(2), shapes.compute_area(1))\n'})
    _renamed("dotted path and alias", {**PACKAGE, "main.py": '"""Main."""\nimport pkg.shapes\nimport pkg.shapes as s\n\n'
                                                             'print(pkg.shapes.computeArea(1), s.computeArea(2))\n'},
             {"pkg/shapes.py": SHAPES_FIXED, "main.py": '"""Main."""\nimport pkg.shapes\nimport pkg.shapes as s\n\n'
                                                        'print(pkg.shapes.compute_area(1), s.compute_area(2))\n'})
    _renamed("re-export, alias and local import", {
        **PACKAGE, "pkg/__init__.py": '"""Package."""\nfrom pkg.shapes import computeArea\n\n__all__ = ["computeArea"]\n',
        "main.py": '"""Main."""\nfrom pkg import computeArea\nfrom pkg.shapes import computeArea as area\n\n\ndef run():\n    """Run."""\n'
                   '    from pkg.shapes import computeArea\n    return computeArea(1) + area(2)\n'}, {
        "pkg/__init__.py": '"""Package."""\nfrom pkg.shapes import compute_area\n\n__all__ = ["compute_area"]\n', "pkg/shapes.py": SHAPES_FIXED,
        "main.py": '"""Main."""\nfrom pkg import compute_area\nfrom pkg.shapes import compute_area as area\n\n\ndef run():\n    """Run."""\n'
                   '    from pkg.shapes import compute_area\n    return compute_area(1) + area(2)\n'})
    _renamed("relative imports", {**PACKAGE, "pkg/use.py": '"""Use."""\nfrom .shapes import computeArea\n\n\ndef run():\n    """Run."""\n'
                                                           '    from . import shapes\n    return computeArea(1) + shapes.computeArea(2)\n'},
             {"pkg/shapes.py": SHAPES_FIXED, "pkg/use.py": '"""Use."""\nfrom .shapes import compute_area\n\n\ndef run():\n    """Run."""\n'
                                                           '    from . import shapes\n    return compute_area(1) + shapes.compute_area(2)\n'})
    _renamed("stub", {**PACKAGE, "pkg/shapes.pyi": "def computeArea(radius: float) -> float: ...\n"},
             {"pkg/shapes.py": SHAPES_FIXED, "pkg/shapes.pyi": "def compute_area(radius: float) -> float: ...\n"})
    _renamed("module bound under another name", {**PACKAGE, "pkg/__init__.py": '"""Package."""\nfrom pkg import shapes as geometry\n',
                                                 "main.py": '"""Main."""\nfrom pkg import geometry\n\nprint(geometry.computeArea(1))\n'},
             {"pkg/shapes.py": SHAPES_FIXED, "main.py": '"""Main."""\nfrom pkg import geometry\n\nprint(geometry.compute_area(1))\n'})
    _renamed("Google N3", {**PACKAGE, "main.py": '"""Main."""\nfrom pkg import shapes\n\nprint(shapes.computeArea(1))\n'},
             {"pkg/shapes.py": SHAPES_FIXED, "main.py": '"""Main."""\nfrom pkg import shapes\n\nprint(shapes.compute_area(1))\n'}, ("PYGOOGLE-N3",), "google")


def JT_project_rename_globals() -> None:
    """
        rename_local renames a public global (PYPEP8-N816) in its module and its importers.

        Returns
        ----------
        None
            Nothing.
    """
    _renamed("public global", {"conf.py": '"""Conf."""\nmaxValue = 10\n', "main.py": '"""Main."""\nimport conf\nfrom conf import maxValue\n\n'
                                                                                     'print(conf.maxValue, maxValue)\n'},
             {"conf.py": '"""Conf."""\nmax_value = 10\n',
              "main.py": '"""Main."""\nimport conf\nfrom conf import max_value\n\nprint(conf.max_value, max_value)\n'},
             ("PYPEP8-N816",))


def JT_project_rename_refused() -> None:
    """
        rename_symbol refuses a project rename it cannot follow: a star import, a string naming the object or the
        module, a module used as a value or rebound, an attribute of the name in its own module, a file that does
        not parse, an entry point of `pyproject.toml`, a collision with the new name and a module declared third
        party.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, str], ...] = (
        ("star import", '"""Main."""\nfrom pkg.shapes import *\n\nprint(computeArea(1))\n'),
        ("getattr string", '"""Main."""\nfrom pkg import shapes\n\nprint(getattr(shapes, "computeArea")(1))\n'),
        ("module as a value", '"""Main."""\nfrom pkg import shapes\n\nmodule = shapes\n'),
        ("module string", '"""Main."""\nimport importlib\n\nprint(importlib.import_module("pkg.shapes"))\n'),
        ("string annotation", '"""Main."""\nfrom pkg import shapes\n\narea: "shapes.computeArea" = shapes.computeArea\n'),
        ("rebound module name", '"""Main."""\nimport pkg.shapes as s\n\nprint(s.computeArea(1))\ns = None\n'),
        ("collision", '"""Main."""\nfrom pkg import shapes\n\ncompute_area = 1\nprint(shapes.computeArea(1))\n'),
        ("file that does not parse", '"""Main."""\nfrom pkg.shapes import computeArea\nprint(computeArea(1)\n'),
    )
    for label, main in cases:
        _refused(label, {**PACKAGE, "main.py": main})
    _refused("attribute in its module", {**PACKAGE, "pkg/shapes.py": SHAPES + '\n\nclass Shape:\n    """Shape."""\n\n    def area(self):\n        """Area."""\n'
                                                                              '        return self.computeArea(1)\n'})
    _refused("entry point", {**PACKAGE, "pyproject.toml": '[project]\nname = "pkg"\n\n[project.scripts]\narea = "pkg.shapes:computeArea"\n'})
    _refused("third party", {**PACKAGE, "main.py": '"""Main."""\nfrom pkg import shapes\n\nprint(shapes.computeArea(1))\n'},
             "[addon:python]\nknown_third_party = pkg\n")


# Module of the parameter renames: a public function with a CapWords parameter (PYPEP8-N803, plan 31 FIXQ-04).
AREA: str = '"""Shapes."""\n\n\ndef area(Radius):\n    """Return the area."""\n    return 3.14 * Radius ** 2\n'

# Package of the module of the parameter renames.
AREA_PACKAGE: dict[str, str] = {"pkg/__init__.py": '"""Package."""\n', "pkg/shapes.py": AREA}


def JT_project_rename_parameter_callers() -> None:
    """
        A parameter of a public module-level function is renamed with the keyword arguments of the calls that resolve to
        the function in every file: `from m import f`, an alias, `import m`, `from pkg import m`, a re-export, and the
        calls of its own module (plan 31, FIXQ-04; IDEAS 1.7); the same keyword passed to another function is left to
        that function's own rename. Without callers, the function alone.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: str = AREA.replace("Radius", "radius")
    _renamed("no caller", AREA_PACKAGE, {"pkg/shapes.py": fixed}, only=("PYPEP8-N803",))
    use: str = ('"""Use."""\nimport pkg.shapes\nfrom pkg import shapes\nfrom pkg.shapes import area\nfrom pkg.shapes import area as surface\n\n\n'
                'def run():\n    """Run."""\n    return area(Radius=1) + surface(Radius=2) + shapes.area(Radius=3) + pkg.shapes.area(Radius=4)\n')
    _renamed("callers", {**AREA_PACKAGE, "pkg/use.py": use}, {"pkg/shapes.py": fixed, "pkg/use.py": use.replace("Radius", "radius")}, only=("PYPEP8-N803",))
    own: str = AREA + '\n\nTOTAL = area(Radius=2)\n'
    _renamed("own module", {**AREA_PACKAGE, "pkg/shapes.py": own}, {"pkg/shapes.py": own.replace("Radius", "radius")}, only=("PYPEP8-N803",))
    export: dict[str, str] = {**AREA_PACKAGE, "pkg/__init__.py": '"""Package."""\nfrom pkg.shapes import area\n',
                              "main.py": '"""Main."""\nimport pkg\n\nprint(pkg.area(Radius=1))\n'}
    listed: str = AREA.replace('"""Shapes."""\n', '"""Shapes."""\n\n__all__ = ["area"]\n')
    _renamed("listed in __all__", {**AREA_PACKAGE, "pkg/shapes.py": listed}, {"pkg/shapes.py": listed.replace("Radius", "radius")}, only=("PYPEP8-N803",))
    cycle: dict[str, str] = {"pkg/__init__.py": '"""Package."""\n'}
    for index in range(3):
        cycle[f"pkg/mod_{index}.py"] = (f'"""Module {index}."""\nfrom pkg.mod_{(index + 1) % 3} import compute_{(index + 1) % 3}\n\n\n'
                                       f'def compute_{index}(Value, count=0):\n    """Compute."""\n    return compute_{(index + 1) % 3}(Value=Value + count)\n')
    result: FixResult = _rename(cycle, ("PYPEP8-N803",))
    Assertion.eq(([item.code for item in result.diagnostics], {path: text.count("Value") for path, text in result.files.items()}),
                 ([], {path: 0 for path in cycle}), "keywords of the other functions left to their own renames")
    _renamed("re-export", export, {"pkg/shapes.py": fixed, "main.py": export["main.py"].replace("Radius", "radius")}, only=("PYPEP8-N803",))


def JT_project_rename_parameter_refused() -> None:
    """
        The parameter rename is refused when a call may pass the keyword where the plan cannot see it: `**` unpacking,
        the function (or the module attribute that reaches it) used as a value, a string holding the parameter or the
        function name; and for a decorated function or a new name already a parameter (plan 31, FIXQ-04).

        Returns
        ----------
        None
            Nothing.
    """
    header: str = '"""Use."""\nfrom pkg.shapes import area\n\n\n'
    for label, use in (
        ("mapping unpacked", header + 'def run(options):\n    """Run."""\n    return area(**options)\n'),
        ("used as a value", header + 'CALLBACK = area\n'),
        ("function name in a string", header + 'def run(module):\n    """Run."""\n    return area(1) + getattr(module, "area")(Radius=2)\n'),
        ("module attribute as a value", '"""Use."""\nfrom pkg import shapes\n\nCALLBACK = shapes.area\n'),
        ("string of the parameter", header + 'OPTIONS = {"Radius": 1}\n'),
    ):
        _refused(label, {**AREA_PACKAGE, "pkg/use.py": use}, code="PYPEP8-N803")
    _refused("decorated", {**AREA_PACKAGE, "pkg/shapes.py": AREA.replace("def area", "@cache\ndef area")}, code="PYPEP8-N803")
    _refused("new name taken", {**AREA_PACKAGE, "pkg/shapes.py": AREA.replace("(Radius)", "(Radius, radius=0)")}, code="PYPEP8-N803")


def JT_project_rename_proof() -> None:
    """
        The alpha proof of a file of a project rename accepts the complete part and refuses a use left behind or a
        name the file already holds; without a project the public name is not renamed.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = '"""Main."""\nfrom pkg.shapes import computeArea\n\nprint(computeArea(1))\n'
    before: Any = _layout(text)
    first: int = text.index("computeArea")
    second: int = text.index("computeArea", first + 1)
    part: FileRename = FileRename("a.py", (first, second), (0,))

    complete: str = text.replace("computeArea", "compute_area")
    partial: str = text[:first] + "compute_area" + text[first + len("computeArea"):]
    Assertion(project_alpha_proof(before, _layout(complete), "computeArea", "compute_area", part), "complete part proven")
    Assertion(not project_alpha_proof(before, _layout(partial), "computeArea", "compute_area", part), "use left behind refused")
    held: str = text + "compute_area = 1\n"
    Assertion(not project_alpha_proof(_layout(held),
                                      _layout(held.replace("computeArea", "compute_area")), "computeArea", "compute_area", part), "held name refused")
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=4, column=5), data={"class": "function"})
    alone: FixContext = FixContext(source(SHAPES), None, diagnostic, MappingProxyType({"style": "lower"}))
    Assertion.eq(RenameSymbol().propose(alone), (), "no project: refused")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the project renames (plan 28, P-47 and PY4): import facts, symbol index, renamed and refused cases, proof.
JTT_PYTHON_UNITS_ProjectRename: JarTest = JarTest()
JTT_PYTHON_UNITS_ProjectRename.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_ProjectRename.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_ProjectRename))
