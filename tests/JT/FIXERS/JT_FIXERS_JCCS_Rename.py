import tempfile
from pathlib import Path
from types import MappingProxyType

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import build_project_context
from sources.configs.project import ProjectConfig
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.plan import ActivePlan, build_plan
from sources.enums import SeverityLevel
from sources.fixers.engine import FixOutcome, fix_project
from sources.fixers.model import FixContext
from sources.fixers.project import FixProject
from sources.fixers.rename import RenameIdentifier, collision_key, declarations, mentioned_outside, project_rename_targets, rename_targets
from sources.fixers.verify import consistent_rename
from tests.JT.FIXERS.JT_FIXERS_JCCS_Comments import CATALOG, UNSAFE, fixed
from tests.JT.FIXERS.JT_FIXERS_JCCS_Tokens import context_of, fixed_files, stable
from tests.JT.helpers import suite_exit_code


# Naming rules of the rename fix (plan 28, V-53).
EPITECH_NAMES: tuple[str, ...] = ("jccs:epitech/functions/naming_functions", "jccs:epitech/variables_and_types/naming_identifiers")
GNU_NAMES: tuple[str, ...] = ("jccs:gnu/variables_and_types/naming_identifiers",)
LINUX_NAMES: tuple[str, ...] = ("jccs:linux/variables_and_types/naming_identifiers",)


def JT_rename_epitech() -> None:
    """
        V-53, Epitech: a function-like macro and its parameter, a typedef (with `_t`), a static function, its parameter
        and its local renamed at the declaration and every use; a second pass changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = (
        "#define is_aligned(X) (!(X))\n\ntypedef int age;\n\nstatic int countItems(int maxCount)\n{\n"
        "    int myTotal = maxCount;\n\n    return myTotal;\n}\n\nint main(void)\n{\n    age a = countItems(3);\n\n"
        "    return a + is_aligned(4);\n}\n"
    )
    expected: str = (
        "#define IS_ALIGNED(x) (!(x))\n\ntypedef int age_t;\n\nstatic int count_items(int max_count)\n{\n"
        "    int my_total = max_count;\n\n    return my_total;\n}\n\nint main(void)\n{\n    age_t a = count_items(3);\n\n"
        "    return a + IS_ALIGNED(4);\n}\n"
    )
    stable(EPITECH_NAMES, source, expected, "Epitech names")


def JT_rename_scopes() -> None:
    """
        V-53 scopes (C12): a label and its gotos, a field used through `.` and `->`, a local of two functions, a
        function with external linkage in a program, a parameter of a prototype in a header.

        Returns
        ----------
        None
            Nothing.
    """
    head: str = "int main(void)\n{\n    return 0;\n}\n\n"
    stable(EPITECH_NAMES, head + "void run(int a)\n{\n    if (a)\n        goto endLabel;\n    a++;\nendLabel:\n    return;\n}\n",
           head + "void run(int a)\n{\n    if (a)\n        goto end_label;\n    a++;\nend_label:\n    return;\n}\n", "label")
    stable(EPITECH_NAMES, "struct point {\n    int posX;\n};\n\nstatic int get_x(struct point *p, struct point q)\n{\n    return p->posX + q.posX;\n}\n",
           "struct point {\n    int pos_x;\n};\n\nstatic int get_x(struct point *p, struct point q)\n{\n    return p->pos_x + q.pos_x;\n}\n", "field")
    stable(EPITECH_NAMES, "static int get_a(void)\n{\n    int myCount = 1;\n\n    return myCount;\n}\n\nstatic int get_b(int myCount)\n{\n    return myCount;\n}\n",
           "static int get_a(void)\n{\n    int my_count = 1;\n\n    return my_count;\n}\n\nstatic int get_b(int my_count)\n{\n    return my_count;\n}\n", "local of two functions")
    stable(EPITECH_NAMES, head.replace("return 0", "return getOne()") + "int getOne(void)\n{\n    return 1;\n}\n",
           head.replace("return 0", "return get_one()") + "int get_one(void)\n{\n    return 1;\n}\n", "function of a program")
    stable(EPITECH_NAMES, "int get_one(int firstValue);\n", "int get_one(int first_value);\n", "parameter of a prototype", "a.h")
    stable(GNU_NAMES, "#define maxLines 10\n\nenum color { Red, DARK_GREEN };\n\nstatic int\ncount_lines (int lineCount)\n{\n  return lineCount + maxLines + Red;\n}\n",
           "#define MAX_LINES 10\n\nenum color { RED, DARK_GREEN };\n\nstatic int\ncount_lines (int line_count)\n{\n  return line_count + MAX_LINES + RED;\n}\n", "GNU names")
    stable(LINUX_NAMES, "#define constant 0x12345\n\nstatic int ThisCounter;\n\nstatic int cnt_usr(int slaveId)\n{\n\treturn ThisCounter + slaveId + constant;\n}\n",
           "#define CONSTANT 0x12345\n\nstatic int this_counter;\n\nstatic int cnt_usr(int slave_id)\n{\n\treturn this_counter + slave_id + CONSTANT;\n}\n", "Linux names")


def JT_rename_refusals() -> None:
    """
        V-53 refusals: a name declared in a header, a function with external linkage outside a program, a field used
        without a member operator, a name in a string, given to a stringifying macro or built by `##`, a new name that
        exists or is a keyword, a local whose name also refers to something else in the file.

        Returns
        ----------
        None
            Nothing.
    """
    for label, path, source in (
        ("function declared in a header", "a.h", "int getOne(void);\n"),
        ("typedef in a header", "a.h", "typedef int age;\n"),
        ("external function of a library", "a.c", "int getOne(void)\n{\n    return 1;\n}\n"),
        ("field without a member operator", "a.c", "#include <stddef.h>\n\nstruct point {\n    int posX;\n};\n\nstatic int get_x(void)\n{\n    return offsetof(struct point, posX);\n}\n"),
        ("name in a string", "a.c", "static int myCount;\n\nstatic char const *get_name(void)\n{\n    return \"myCount\" + myCount;\n}\n"),
        ("stringifying macro", "a.c", "#define SHOW(x) show(#x, x)\n\nstatic int get_x(int myCount)\n{\n    return SHOW(myCount);\n}\n"),
        ("pasted name", "a.c", "#define GET(n) get_##n()\n\nstatic int get_Value(void)\n{\n    return 1;\n}\n\nstatic int get_x(void)\n{\n    return GET(Value);\n}\n"),
        ("new name exists", "a.c", "static int get_x(int my_count)\n{\n    int myCount = my_count;\n\n    return myCount;\n}\n"),
        ("new name is a keyword", "a.c", "static int get_x(int Int)\n{\n    return Int;\n}\n"),
        ("name used outside its block", "a.c", "static int get_x(void)\n{\n    {\n        int myCount = 1;\n\n        return myCount;\n    }\n    return myCount;\n}\n"),
    ):
        Assertion.eq(fixed(EPITECH_NAMES, source, path), source, label)
    project: dict[str, str] = {
        "a.c": "static int helperOne(void)\n{\n    return 1;\n}\n",
        "b.c": "int helperOne(void);\n",
        "main.c": "int main(void)\n{\n    return useMe();\n}\n\nint useMe(void)\n{\n    return 0;\n}\n",
        "other.c": "int get_y(void)\n{\n    return use_me();\n}\n",
    }
    result: dict[str, str] = fixed_files(EPITECH_NAMES, project)
    Assertion.eq(result["a.c"], project["a.c"], "static name another file mentions")
    Assertion.eq(result["main.c"], project["main.c"], "new name another file holds")


def JT_rename_case_collisions() -> None:
    """
        Plan 37 HARDEN-01: a rename is refused when another name of the file, a macro or a type name shares the
        collision key of the new name, so that two names never get the same one in a pass (`has_e`/`has_E` of lua
        became `HAS_E` twice; `fooBar`/`FooBar` became `foo_bar` twice), in every ruleset; a lone name is still renamed.

        Returns
        ----------
        None
            Nothing.
    """
    macros: str = "#define has_e 8\n#define has_E 16\n\nint main(void)\n{\n    return has_e | has_E;\n}\n"
    parameters: str = "static int foo(int fooBar, int FooBar)\n{\n    return fooBar - FooBar;\n}\n"
    for rules in (EPITECH_NAMES, GNU_NAMES, LINUX_NAMES):
        Assertion.eq(fixed(rules, macros), macros, f"macros differing by case ({rules[0]})")
        Assertion.eq(fixed(rules, parameters), parameters, f"parameters differing by case ({rules[0]})")
    Assertion.eq(collision_key("has_E"), collision_key("HAS_E"), "shared key")
    Assertion(collision_key("has_e") != collision_key("has_f"), "different names")
    alone: str = "static int foo(int fooBar)\n{\n    return fooBar;\n}\n"
    Assertion.eq(fixed(EPITECH_NAMES, alone), alone.replace("fooBar", "foo_bar"), "a lone name is renamed")


def JT_rename_helper() -> None:
    """
        C12 helper and proof: the declarations of a name with their scope group, the tokens of a rename, the refusal of
        a file-scope name without a project view, and `consistent_rename`, which refuses a missed use and a new name
        that already existed.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "static int get_x(int myCount)\n{\n    return myCount + 1;\n}\n"
    context: FixContext = context_of(text, 1, 22)
    assert context.unit is not None
    declared = declarations(context.unit, "myCount")
    Assertion(declared is not None and len(declared) == 1 and declared[0].group == "local", "parameter declaration")
    token = declared[0].token if declared else None
    targets = rename_targets(context, token, "parameter") if token is not None else None
    Assertion(targets is not None and [item.line for item in targets] == [1, 3], "tokens of the rename")
    Assertion(RenameIdentifier.new_name("pixel", __import__("re").compile(r"[a-z0-9_]*_t")) == "pixel_t", "typedef suffix")
    Assertion(consistent_rename(text, text.replace("myCount", "my_count"), {"myCount": "my_count"}), "rename refused by the proof")
    Assertion(not consistent_rename(text, text.replace("myCount + 1", "my_count + 1"), {"myCount": "my_count"}), "missed declaration accepted")
    static: str = "static int myCount;\n"
    global_context: FixContext = context_of(static, 1, 12)
    assert global_context.unit is not None
    name = global_context.unit.tokens[4]
    Assertion(name.text == "myCount" and rename_targets(global_context, name, "variable") is not None, "static variable refused")
    bare: FixContext = FixContext(global_context.source, global_context.unit, global_context.diagnostic, global_context.parameters)
    Assertion(rename_targets(bare, name, "variable") is None, "file-scope name renamed without a project view")
    clash: str = "static int my_count;\n" + text
    Assertion(not consistent_rename(clash, clash.replace("myCount", "my_count"), {"myCount": "my_count"}), "existing name accepted")
    Assertion(fixed(EPITECH_NAMES, text) == text.replace("myCount", "my_count"), "rename through the engine")


# A program whose header declares a tag, a field, a function and a global variable that the other files use (V-54).
SHARED_HEADER: str = (
    "typedef struct pointData {\n    int posX;\n} point_t;\n\nextern int globalCount;\n\nint getValue(point_t const *point);\n"
)
SHARED_TOOLS: str = (
    "#include \"tools.h\"\n\nint globalCount = 0;\n\nint getValue(point_t const *point)\n{\n    return point->posX + globalCount;\n}\n"
)
SHARED_MAIN: str = (
    "#include \"tools.h\"\n\nint main(void)\n{\n    struct pointData point = {.posX = 3};\n\n    return getValue(&point);\n}\n"
)

# A program whose header defines a macro, an enumeration and a typedef that the other files use (V-54).
CONSTANTS_HEADER: str = "#define maxSize 4\n\nenum color { Red, GREEN };\n\ntypedef int score;\n"
CONSTANTS_MAIN: str = "#include \"constants.h\"\n\nint main(void)\n{\n    score total = maxSize + Red;\n\n    return total;\n}\n"


def _project_fixed(files: dict[str, str], root: str = ".") -> dict[str, str]:
    """
        Fixed texts of a project with the Epitech naming rules (unsafe fixes included, files of the project read from
        `root` for the unseen files); no fix may be rejected.

        Parameters
        ----------
        files : dict[str, str]
            Content of each file, by path.
        root : str
            Project root (an absolute directory: the files under it that the project does not hold are searched).

        Returns
        ----------
        dict[str, str]
            The fixed content of each file.
    """
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=EPITECH_NAMES)
    result: FixOutcome = fix_project(plan, {path: text.encode("utf-8") for path, text in files.items()}, root=root, options=UNSAFE)
    Assertion(not any(file.rejected for file in result.files), f"a fix was rejected: {[item.reason for file in result.files for item in file.rejected]}")
    return {path: result.contents[path].decode("utf-8") for path in files}


def JT_rename_project() -> None:
    """
        V-54: a tag, a field, a function and a global variable declared in a header, then a macro, an enumerator and a
        typedef of a header, renamed in every file of the program that uses them, each as one multi-file fix; a
        second run changes nothing; a static function that another file only mentions in a comment is renamed in its
        file (the comment stays).

        Returns
        ----------
        None
            Nothing.
    """
    project: dict[str, str] = {"tools.h": SHARED_HEADER, "tools.c": SHARED_TOOLS, "main.c": SHARED_MAIN}
    renames: dict[str, str] = {"pointData": "point_data", "posX": "pos_x", "getValue": "get_value", "globalCount": "global_count"}
    expected: dict[str, str] = {}
    for path, text in project.items():
        for old, new in renames.items():
            text = text.replace(old, new)
        expected[path] = text
    result: dict[str, str] = _project_fixed(project)
    Assertion.eq(result, expected, "tag, field, function and variable renamed in every file")
    Assertion.eq(_project_fixed(result), result, "a second run changed the project")
    constants: dict[str, str] = {"constants.h": CONSTANTS_HEADER, "main.c": CONSTANTS_MAIN}
    renamed: dict[str, str] = {path: text.replace("maxSize", "MAX_SIZE").replace("Red", "RED").replace("score", "score_t") for path, text in constants.items()}
    result = _project_fixed(constants)
    Assertion.eq(result, renamed, "macro, enumerator and typedef renamed in every file")
    Assertion.eq(_project_fixed(result), result, "a second run changed the constants")
    header: dict[str, str] = {"tools.h": SHARED_HEADER + CONSTANTS_HEADER, "tools.c": SHARED_TOOLS, "main.c": SHARED_MAIN.replace("return getValue(&point);", "score total = maxSize + Red;\n\n    return getValue(&point) + total;")}
    every: dict[str, str] = {**renames, "maxSize": "MAX_SIZE", "Red": "RED", "score": "score_t"}
    expected = {}
    for path, text in header.items():
        for old, new in every.items():
            text = text.replace(old, new)
        expected[path] = text
    Assertion.eq(_project_fixed(header), expected, "seven renames of one header in one run (more passes than MAX_PASSES)")
    commented: dict[str, str] = {"a.c": "static int helperOne(void)\n{\n    return 1;\n}\n", "b.c": "/* Unlike helperOne, it returns 2. */\nint get_two(void)\n{\n    return 2;\n}\n"}
    Assertion.eq(_project_fixed(commented), {**commented, "a.c": commented["a.c"].replace("helperOne", "helper_one")}, "name another file only mentions in a comment")


def JT_rename_project_refusals() -> None:
    """
        V-54 refusals: a library (no `main`), a name built by `##`, written in a string or given to a stringifying macro
        in another file, a local of another file with the same name, a new name another file holds, a macro a
        Makefile defines, a field declared twice, a function defined twice or declared `static` elsewhere, a function
        the project only declares (a library symbol), and a name an unseen source file under the root uses.

        Returns
        ----------
        None
            Nothing.
    """
    base: dict[str, str] = {"tools.h": "int getValue(void);\n", "tools.c": "#include \"tools.h\"\n\nint getValue(void)\n{\n    return 1;\n}\n"}
    main: str = "#include \"tools.h\"\n\nint main(void)\n{\n    return getValue();\n}\n"
    for label, files in (
        ("library without main", dict(base)),
        ("pasted name", {**base, "main.c": "#include \"tools.h\"\n\n#define CALL(n) get##n()\n\nint main(void)\n{\n    return CALL(Value);\n}\n"}),
        ("name in a string", {**base, "main.c": "#include \"tools.h\"\n\nint main(void)\n{\n    char const *name = \"getValue\";\n\n    return getValue() + name[0];\n}\n"}),
        ("stringifying macro", {**base, "main.c": "#include \"tools.h\"\n\n#define SHOW(x) (#x[0] + x())\n\nint main(void)\n{\n    return SHOW(getValue);\n}\n"}),
        ("new name in another file", {**base, "main.c": main, "other.c": "int get_value_twice(void);\n\nint get_one(int get_value)\n{\n    return get_value;\n}\n"}),
        ("defined twice", {**base, "main.c": main, "other.c": "static int getValue(void)\n{\n    return 2;\n}\n"}),
        ("library symbol", {"tools.h": "int getValue(void);\n", "main.c": main}),
    ):
        Assertion.eq(_project_fixed(files), files, label)
    local: dict[str, str] = {**base, "main.c": main, "other.c": "int get_one(void)\n{\n    int getValue = 1;\n\n    return getValue;\n}\n"}
    Assertion.eq(_project_fixed(local), {**local, "other.c": local["other.c"].replace("getValue", "get_value")}, "local of another file (renamed in its file only)")
    made: dict[str, str] = {"sizes.h": "#define maxSize 4\n", "main.c": "#include \"sizes.h\"\n\nint main(void)\n{\n    return maxSize;\n}\n", "Makefile": "CFLAGS += -DmaxSize=8\n"}
    Assertion.eq(_project_fixed(made), made, "macro a Makefile names")
    fields: dict[str, str] = {
        "a.h": "struct first {\n    int posX;\n};\n", "b.h": "struct second {\n    int posX;\n};\n",
        "main.c": "#include \"a.h\"\n#include \"b.h\"\n\nint main(void)\n{\n    struct first a = {1};\n    struct second b = {2};\n\n    return a.posX + b.posX;\n}\n",
    }
    Assertion.eq(_project_fixed(fields), fields, "field declared twice")
    shared: dict[str, str] = {**base, "main.c": main}
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / "tests").mkdir()
        (root / "tests/test_tools.c").write_text("int test_value(void)\n{\n    return getValue();\n}\n", encoding="utf-8")
        Assertion.eq(_project_fixed(shared, str(root)), shared, "name an unseen file uses")
        (root / "tests/test_tools.c").write_text("int test_value(void)\n{\n    return 1;\n}\n", encoding="utf-8")
        Assertion.eq(_project_fixed(shared, str(root))["main.c"], main.replace("getValue", "get_value"), "unseen file without the name")


def JT_rename_project_helper() -> None:
    """
        V-54 helper and proof: the tokens of a project rename by file, the files outside the C index, and the proof in
        another file, which refuses a missed use there.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {"tools.h": b"int getValue(void);\n", "tools.c": b"int getValue(void)\n{\n    return 1;\n}\n",
                               "main.c": b"int main(void)\n{\n    return getValue() + getValue();\n}\n", "Makefile": b"all:\n\techo getValue\n"}
    project = build_project_context({path: text for path, text in files.items() if path != "Makefile"})
    parameters = build_plan(CATALOG, ProjectConfig(), only=("jccs:epitech/functions/naming_functions",)).rules[0].checks[0].parameters  # snake_case
    diagnostic: Diagnostic = Diagnostic("r", "c", "X", SeverityLevel.MINOR, "m", Location("tools.h", 1, 5), data=MappingProxyType({"class": "function"}))
    header: FixContext = FixContext(project.files["tools.h"], project.unit("tools.h"), diagnostic, parameters, project=FixProject(project, "tools.h"))
    assert header.unit is not None
    found = project_rename_targets(header, header.unit.tokens[2], "function")
    Assertion(found is not None and {path: len(tokens) for path, tokens in found.items()} == {"tools.h": 1, "tools.c": 1, "main.c": 2}, "tokens of the project rename")
    Assertion(rename_targets(header, header.unit.tokens[2], "function") is None, "a header name renamed in its file only")
    with_make = build_project_context(files)
    Assertion(mentioned_outside(FixContext(with_make.files["main.c"], with_make.unit("main.c"), diagnostic, project=FixProject(with_make, "main.c")), ("getValue",)), "Makefile mention missed")
    Assertion(not mentioned_outside(header, ("getValue",)), "C files counted as outside")
    other: FixContext = FixContext(project.files["main.c"], project.unit("main.c"), diagnostic, parameters, project=FixProject(project, "main.c"))
    text: str = files["main.c"].decode("utf-8")
    Assertion(RenameIdentifier().proof(other, text.replace("getValue", "get_value")), "rename of another file refused by the proof")
    Assertion(not RenameIdentifier().proof(other, text.replace("getValue()", "get_value()", 1)), "missed use in another file accepted")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the rename fix (sources/fixers/rename.py, plan 28 V-53 and C12).
JTT_JCCS_FIXERS_Rename: JarTest = JarTest()
JTT_JCCS_FIXERS_Rename.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Rename.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Rename))
