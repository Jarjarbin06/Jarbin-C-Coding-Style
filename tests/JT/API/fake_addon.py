import importlib
import os
import sys
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType


# Files of a small, sound addon package `jt_api_fake` that imports only jccs_api: a text-only language `fake`, one
# primitive, one fixer (used by no rule: rules cannot reach addon fixers before the addon loader), one error, one
# self-test case, and a ruleset `fakeset` of the vanilla language `make` (rulesets of addon languages need the loader).
FAKE_FILES: Mapping[str, str] = {
    "jt_api_fake/__init__.py": "",
    "jt_api_fake/addon.py": (
        "from jccs_api import Addon, ConfigKey, Language, ref\n"
        "\n"
        "ADDON = Addon(\n"
        "    name=\"fake\",\n"
        "    api=1,\n"
        "    title=\"Fake\",\n"
        "    summary=\"Test addon of the API group.\",\n"
        "    issues=\"https://example.org/fake/issues\",\n"
        "    docs_url=\"https://example.org/fake/{category}.html#{name}\",\n"
        "    languages=(Language(\"fake\", {\"source\": (\"*.fake\",), \"build\": (\"Fakefile\",)}, ref(\"jt_api_fake.frontend:FakeFrontend\"),\n"
        "                        shebangs=(\"fake\",), comment_syntax=\"#\"),),\n"
        "    primitives=ref(\"jt_api_fake.primitives:PRIMITIVES\"),\n"
        "    fixers=ref(\"jt_api_fake.fixers:FIXERS\"),\n"
        "    rulesets=\"rulesets\",\n"
        "    config=(ConfigKey(\"width\", \"int\", default=80, minimum=1, description=\"Longest line.\"),),\n"
        "    errors=ref(\"jt_api_fake.errors\"),\n"
        "    selftest=ref(\"jt_api_fake.selftest:cases\"),\n"
        ")\n"
    ),
    "jt_api_fake/frontend.py": (
        "from jccs_api.frontend import LanguageFrontend, TextUnit\n"
        "\n"
        "class FakeFrontend(LanguageFrontend):\n"
        "    name = \"fake\"\n"
        "\n"
        "    def analyse(self, source, hints):\n"
        "        return TextUnit(source)\n"
    ),
    "jt_api_fake/primitives.py": (
        "from jccs_api.primitives import Finding, Layer, Primitive, project_view\n"
        "\n"
        "class FakeLines(Primitive):\n"
        "    kind = \"fake_lines\"\n"
        "    layer = Layer.TEXT\n"
        "    languages = (\"fake\",)\n"
        "\n"
        "    def run(self, run):\n"
        "        for source in project_view(run).files(\"fake\"):\n"
        "            yield Finding(source.path, 1, 1)\n"
        "\n"
        "PRIMITIVES = (FakeLines(),)\n"
    ),
    "jt_api_fake/fixers.py": (
        "from jccs_api.fixers import Fixer\n"
        "\n"
        "class FakeFix(Fixer):\n"
        "    kind = \"fake_fix\"\n"
        "    description = \"Changes nothing.\"\n"
        "\n"
        "    def propose(self, context):\n"
        "        return ()\n"
        "\n"
        "FIXERS = (FakeFix(),)\n"
    ),
    "jt_api_fake/errors.py": (
        "from jccs_api.errors import AddonError\n"
        "\n"
        "class FakeError(AddonError):\n"
        "    \"\"\"Something fake went wrong.\"\"\"\n"
        "\n"
        "    code = \"fake:E1\"\n"
        "    advice = \"Do it again.\"\n"
    ),
    "jt_api_fake/selftest.py": (
        "from jccs_api.testing import SelfTestCase\n"
        "\n"
        "def cases():\n"
        "    return (SelfTestCase(\"always\", \"Always passes.\", lambda: None),)\n"
    ),
    "jt_api_fake/rulesets/fakeset/ruleset.ini": (
        "[ruleset]\n"
        "name = fakeset\n"
        "language = make\n"
        "title = Fake Makefile rules\n"
        "summary = Makefile rules of the fake addon.\n"
        "code_prefix = FK-\n"
        "default = false\n"
        "silent =\n"
        "\n"
        "[standard]\n"
        "name = Fake guide\n"
        "version = 1\n"
        "url =\n"
    ),
    "jt_api_fake/rulesets/fakeset/lines/long_lines.ini": (
        "[rule]\n"
        "schema = 4\n"
        "id = lines/long_lines\n"
        "code = FK-L1\n"
        "title = Long lines\n"
        "summary = No line of a Makefile is longer than 20 columns.\n"
        "applies_to = make\n"
        "severity = minor\n"
        "detection = automatic\n"
        "status = stable\n"
        "\n"
        "[check:width]\n"
        "kind = line_metric\n"
        "measure = visual_columns\n"
        "tab_width = 4\n"
        "max = 20\n"
        "message = {code}: line is {value} columns long (max {limit})\n"
        "\n"
        "[example:good_1]\n"
        "kind = good\n"
        "\n"
        "[example:good_1:file:Makefile]\n"
        "code =\n"
        "    |all:\n"
        "    |\\techo ok\n"
        "\n"
        "[example:bad_1]\n"
        "kind = bad\n"
        "expect =\n"
        "    Makefile:2:18:width\n"
        "\n"
        "[example:bad_1:file:Makefile]\n"
        "code =\n"
        "    |all:\n"
        "    |\\techo 12345678901234\n"
    ),
}


@contextmanager
def addon_package(files: Mapping[str, str] = FAKE_FILES, overrides: Mapping[str, str | None] | None = None) -> Iterator[ModuleType]:
    """
        Write an addon package to a temporary directory, put it on `sys.path`, import its `addon` module, then remove
        every trace (path, modules, files) on exit.

        Parameters
        ----------
        files : Mapping[str, str]
            Files by relative path; the first path segment is the package name.
        overrides : Mapping[str, str | None] | None
            Files to replace (None removes a file).

        Returns
        ----------
        Iterator[ModuleType]
            The imported `<package>.addon` module.
    """
    content: dict[str, str] = dict(files)
    for path, text in (overrides or {}).items():
        if text is None:
            content.pop(path, None)
        else:
            content[path] = text
    package: str = next(iter(content)).split("/")[0]
    with tempfile.TemporaryDirectory(prefix="jt-api-addon-") as directory:
        root: Path = Path(directory)
        for path, text in content.items():
            target: Path = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        sys.path.insert(0, directory)
        importlib.invalidate_caches()
        try:
            yield importlib.import_module(f"{package}.addon")
        finally:
            sys.path.remove(directory)
            for name in [name for name in sys.modules if name == package or name.startswith(package + ".")]:
                del sys.modules[name]


@contextmanager
def restored_imports() -> Iterator[None]:
    """
        Restore `sys.path` on exit and forget the modules imported from the entries added meanwhile (an addon imported
        from its source directory, like the official sample addon), so that no test sees what another one imported.
        Modules of entries already on `sys.path` stay cached, so JCCS classes keep their identity.

        Returns
        ----------
        Iterator[None]
            Nothing.
    """
    saved_path: list[str] = list(sys.path)
    saved_modules: set[str] = set(sys.modules)
    try:
        yield
    finally:
        added: tuple[str, ...] = tuple(str(Path(entry).resolve()) + os.sep for entry in sys.path if entry and entry not in saved_path)
        sys.path[:] = saved_path
        for name in [name for name in sys.modules if name not in saved_modules]:
            location: str | None = getattr(sys.modules[name], "__file__", None)
            if location is not None and str(Path(location).resolve()).startswith(added):
                del sys.modules[name]
        importlib.invalidate_caches()


@contextmanager
def environment(**values: str | None) -> Iterator[None]:
    """
        Set (str) or remove (None) some variables of `os.environ`, restored on exit.

        Parameters
        ----------
        **values : str | None
            Variables by name.

        Returns
        ----------
        Iterator[None]
            Nothing.
    """
    saved: dict[str, str | None] = {name: os.environ.get(name) for name in values}
    try:
        for name, value in values.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
