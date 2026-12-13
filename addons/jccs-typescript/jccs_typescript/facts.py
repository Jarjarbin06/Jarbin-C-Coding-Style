"""
    Per-file facts of the TypeScript frontend (plan 27, section 5.8): JSON data without positions, built once per file
    from its syntax tree (hook `facts`), small enough to cross the process pool and the cache, and the cross-file
    `ModuleIndex` linked from them (hook `link`): module resolution, exports per module, importers per exported name,
    project classes, merged declarations, globals and entry points.

    Facts of one file:

    | Key          | Content                                                                                            |
    |--------------|----------------------------------------------------------------------------------------------------|
    | `module`     | Whether the file has a top-level `import` or `export` (else it is a script)                       |
    | `imports`    | `module`, `form`, `type_only`, `names` (`name`, `local`, `type_only`), `default`, `namespace`     |
    | `exports`    | Local exports: `name`, `local`, `kind`, `type_only`, `mutable`                                     |
    | `reexports`  | `module`, `form` (`named`, `star`), `alias` (`export * as x`), `type_only`, `names`, `via_import`  |
    | `classes`    | Classes and interfaces: `name`, `kind`, `exported`, `default`, `abstract`, `ambient`, `bases`,     |
    |              | `implements`, `members` (`name`, `kind`, `static`, `visibility`, `readonly`, `override`,           |
    |              | `abstract`, `optional`)                                                                            |
    | `declarations` | Top-level declarations `[name, kind]`, in order (merged declarations, `export {x}` kinds)        |
    | `ambient`    | `globals` (`declare global` names), `modules` (`declare module "x"`: `module`, `names`), `script`   |
    |              | (top-level names of a script file), `umd` (`export as namespace X`)                               |
    | `references` | `/// <reference>` directives: `kind` (`path`, `types`, `lib`, `no-default-lib`), `target`         |

    Import forms: `default`, `named`, `namespace`, `side_effect` (import declarations), `require` (`import x =
    require("y")` and `require("y")` calls), `dynamic` (`import("y")`), `type_import` (`import("y").T` in a type).
"""
import hashlib
import json
import posixpath
import re
from collections.abc import Iterator, Mapping
from functools import lru_cache
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Self

from jccs_api.frontend import LanguageIndex
from jccs_typescript.constants import (
    ALL_NAMES, ASSIGNMENT_NAME, DEFAULT_NAME, INDEX_NAME, JS_TO_TS_EXTENSIONS, RESOLVE_EXTENSIONS,
)
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.project import ProjectConfig, join_path


__all__ = [
    "DECLARATION_KIND_NAMES", "ModuleIndex", "Resolver", "TsFacts", "binding_names", "build_facts", "build_index", "glob_pattern",
    "heritage_names",
]


# Declaration kind of each declaration node kind, as the facts write it.
DECLARATION_KIND_NAMES: Mapping[str, str] = {
    "class_declaration": "class", "interface_declaration": "interface", "type_alias": "type", "enum_declaration": "enum",
    "function_declaration": "function", "variable_statement": "variable", "namespace_declaration": "namespace",
    "import_equals": "alias",
}

# Keywords of variable statements whose bindings can be reassigned (mutable exports).
MUTABLE_KEYWORDS: frozenset[str] = frozenset({"let", "var"})

# Node kinds of class members and the member kind written in the facts.
CLASS_MEMBER_KINDS: Mapping[str, str] = {
    "property_declaration": "property", "method_declaration": "method", "constructor": "constructor",
    "index_signature": "index", "static_block": "static_block", "property_signature": "property",
    "method_signature": "method", "call_signature": "call", "construct_signature": "construct",
}

# Node kinds that never hold module-level declarations (their inside is not walked for classes).
FUNCTION_KINDS: frozenset[str] = frozenset({
    "function_declaration", "function_expression", "arrow_function", "method_declaration", "constructor", "accessor",
    "static_block",
})

# Node kinds of comments placed in the tree (skipped when reading statements).
COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive", "triple_slash_directive"})

# Attribute of a triple-slash reference directive: `<reference path="x" />`.
REFERENCE_PATTERN: re.Pattern[str] = re.compile(r"<reference\s+(?P<kind>path|types|lib|no-default-lib)\s*=\s*([\"'])(?P<target>.*?)\2")


@dataclass(slots=True)
class TsFacts:
    """
        JSON-serialisable summary of one TypeScript file (plan 27, section 5.8), without positions.
        (dataclass)

        Attributes
        ----------
        module : bool
            Whether the file has a top-level import or export.
        imports : list[dict[str, Any]]
            Imports, in order.
        exports : list[dict[str, Any]]
            Local exports (declarations and local export lists), in order.
        reexports : list[dict[str, Any]]
            Re-exports from other modules, in order.
        classes : list[dict[str, Any]]
            Classes and interfaces outside function bodies.
        declarations : list[list[str]]
            Top-level declarations `[name, kind]`.
        ambient : dict[str, Any]
            `globals`, `modules`, `script`, `umd`.
        references : list[dict[str, str]]
            Triple-slash references.
    """

    module: bool = False
    imports: list[dict[str, Any]] = field(default_factory=list)
    exports: list[dict[str, Any]] = field(default_factory=list)
    reexports: list[dict[str, Any]] = field(default_factory=list)
    classes: list[dict[str, Any]] = field(default_factory=list)
    declarations: list[list[str]] = field(default_factory=list)
    ambient: dict[str, Any] = field(default_factory=lambda: {"globals": [], "modules": [], "script": [], "umd": None})
    references: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """
            JSON-compatible form.

            Returns
            ----------
            dict[str, Any]
                The data (a deep copy).
        """
        return json.loads(json.dumps({
            "module": self.module, "imports": self.imports, "exports": self.exports, "reexports": self.reexports,
            "classes": self.classes, "declarations": self.declarations, "ambient": self.ambient, "references": self.references,
        }))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """
            Rebuild facts from `to_dict` (missing keys take their defaults).

            Parameters
            ----------
            data : Mapping[str, Any]
                The data.

            Returns
            ----------
            Self
                The facts.
        """
        copy: dict[str, Any] = json.loads(json.dumps(dict(data)))
        ambient: dict[str, Any] = {"globals": [], "modules": [], "script": [], "umd": None}
        ambient.update(copy.get("ambient") or {})
        return cls(module=bool(copy.get("module", False)), imports=copy.get("imports", []), exports=copy.get("exports", []),
                   reexports=copy.get("reexports", []), classes=copy.get("classes", []), declarations=copy.get("declarations", []),
                   ambient=ambient, references=copy.get("references", []))

    def specifiers(self) -> list[str]:
        """
            Module specifiers the file names (imports and re-exports), in order, without duplicates.

            Returns
            ----------
            list[str]
                The specifiers.
        """
        found: list[str] = []
        for item in (*self.imports, *self.reexports):
            module: Any = item.get("module")
            if isinstance(module, str) and module not in found:
                found.append(module)
        return found

    def digest(self) -> str:
        """
            SHA-256 of the facts.

            Returns
            ----------
            str
                The hex digest.
        """
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode("utf-8")).hexdigest()


def _statements(node: TsNode) -> Iterator[TsNode]:
    """
        Statements directly in a file or in a `block` body (comments skipped).

        Parameters
        ----------
        node : TsNode
            The `file` node or a block.

        Returns
        ----------
        Iterator[TsNode]
            The statements.
    """
    for child in node.children:
        if child.kind not in COMMENT_KINDS:
            yield child


def binding_names(node: TsNode | None) -> list[str]:
    """
        Names a binding introduces: an identifier, or every name of a destructuring pattern (nested patterns and
        renamed properties followed).

        Parameters
        ----------
        node : TsNode | None
            The binding (an `identifier` or a `binding_pattern`).

        Returns
        ----------
        list[str]
            The names, in order.
    """
    if node is None:
        return []
    if node.kind == "identifier":
        return [node.name] if node.name else []
    names: list[str] = []
    pending: list[TsNode] = [node]
    while pending:
        current: TsNode = pending.pop()
        if current.kind == "binding_pattern":
            pending.extend(reversed([child for child in current.children if child.kind in ("binding_element", "binding_pattern", "identifier")]))
        elif current.kind == "binding_element":
            target: Any = current.fields.get("target")
            if isinstance(target, TsNode):
                pending.append(target)
            else:
                nested: list[TsNode] = [child for child in current.children if child.kind == "binding_pattern"]
                if nested:
                    pending.extend(reversed(nested))
                elif isinstance(current.fields.get("name"), str):
                    names.append(current.fields["name"])
        elif current.kind == "identifier" and current.name:
            names.append(current.name)
    return names


def _declared(node: TsNode) -> list[tuple[str, str]]:
    """
        (name, kind) of what a declaration statement declares.

        Parameters
        ----------
        node : TsNode
            A statement.

        Returns
        ----------
        list[tuple[str, str]]
            The names and kinds (empty for a statement that declares nothing).
    """
    kind: str | None = DECLARATION_KIND_NAMES.get(node.kind)
    if kind is None:
        return []
    if node.kind == "variable_statement":
        return [(name, kind) for declarator in node.children if declarator.kind == "variable_declarator"
                for name in binding_names(declarator.fields.get("binding"))]
    if node.kind == "namespace_declaration" and (node.fields.get("global") or node.fields.get("string_name")):
        return []
    name: Any = node.fields.get("name")
    if node.kind == "namespace_declaration" and isinstance(name, str):
        name = name.split(".", 1)[0]
    return [(name, kind)] if isinstance(name, str) and name else []


def heritage_names(node: TsNode, token: str) -> list[str]:
    """
        Names in the `extends` or `implements` clauses of a class or interface (`A`, `ns.B`; type arguments dropped,
        call expressions such as mixins skipped).

        Parameters
        ----------
        node : TsNode
            A class or interface declaration.
        token : str
            `extends` or `implements`.

        Returns
        ----------
        list[str]
            The names, in order.
    """
    names: list[str] = []
    for clause in node.children:
        if clause.kind != "heritage_clause" or clause.fields.get("token") != token:
            continue
        for item in clause.children:
            if item.kind in ("call", "new_expression") or item.kind in COMMENT_KINDS:
                continue
            name: Any = item.fields.get("name") if item.kind != "identifier" else item.name
            if isinstance(name, str) and name:
                names.append(name)
    return names


def _member(node: TsNode) -> dict[str, Any] | None:
    """
        Facts of one class or interface member.

        Parameters
        ----------
        node : TsNode
            The member node.

        Returns
        ----------
        dict[str, Any] | None
            The member, or None for a node that is not a member.
    """
    kind: str | None = "get" if node.kind == "accessor" and node.fields.get("kind") == "get" else "set" if node.kind == "accessor" else CLASS_MEMBER_KINDS.get(node.kind)
    if kind is None:
        return None
    fields: Mapping[str, Any] = node.fields
    name: Any = fields.get("name")
    return {
        "name": name if isinstance(name, str) else "", "kind": kind, "static": bool(fields.get("static", False)),
        "visibility": str(fields.get("visibility", "none")), "readonly": bool(fields.get("readonly", False)),
        "override": bool(fields.get("override", False)), "abstract": bool(fields.get("abstract", False)),
        "optional": bool(fields.get("optional", False)), "computed": bool(fields.get("computed_name", False)),
    }


def _parameter_properties(node: TsNode) -> list[dict[str, Any]]:
    """
        Members declared by the parameter properties of a constructor (`constructor(private x: T)`).

        Parameters
        ----------
        node : TsNode
            A `constructor` node.

        Returns
        ----------
        list[dict[str, Any]]
            The members.
    """
    members: list[dict[str, Any]] = []
    for parameter in node.children:
        if parameter.kind != "parameter":
            continue
        modifiers: list[str] = [item.text if isinstance(item, TsToken) else str(item) for item in parameter.fields.get("property_modifiers", ())]
        if not modifiers or not isinstance(parameter.fields.get("name"), str):
            continue
        visibility: str = next((item for item in modifiers if item in ("public", "private", "protected")), "none")
        members.append({
            "name": parameter.fields["name"], "kind": "property", "static": False, "visibility": visibility,
            "readonly": "readonly" in modifiers, "override": "override" in modifiers, "abstract": False,
            "optional": bool(parameter.fields.get("optional", False)), "computed": False, "parameter_property": True,
        })
    return members


def _class_facts(node: TsNode) -> dict[str, Any]:
    """
        Facts of a class or interface declaration.

        Parameters
        ----------
        node : TsNode
            A `class_declaration` or `interface_declaration`.

        Returns
        ----------
        dict[str, Any]
            The class.
    """
    members: list[dict[str, Any]] = []
    for child in node.children:
        member: dict[str, Any] | None = _member(child)
        if member is None:
            continue
        members.append(member)
        if child.kind == "constructor":
            members.extend(_parameter_properties(child))
    interface: bool = node.kind == "interface_declaration"
    return {
        "name": node.fields.get("name") or "", "kind": "interface" if interface else "class",
        "exported": bool(node.fields.get("exported", False)), "default": bool(node.fields.get("default_export", False)),
        "abstract": bool(node.fields.get("abstract", False)), "ambient": bool(node.fields.get("ambient", False) or node.fields.get("declare", False)),
        "bases": heritage_names(node, "extends"), "implements": [] if interface else heritage_names(node, "implements"),
        "members": members,
    }


def _classes(tree: TsNode) -> list[dict[str, Any]]:
    """
        Classes and interfaces of a tree that are not inside a function body, in source order.

        Parameters
        ----------
        tree : TsNode
            The `file` node.

        Returns
        ----------
        list[dict[str, Any]]
            The classes.
    """
    found: list[dict[str, Any]] = []
    pending: list[TsNode] = [tree]
    while pending:
        node: TsNode = pending.pop()
        if node.kind in ("class_declaration", "interface_declaration"):
            found.append(_class_facts(node))
        if node.kind in FUNCTION_KINDS or node.kind in ("class_declaration", "class_expression", "interface_declaration"):
            continue
        pending.extend(reversed(node.children))
    return found


def _export_entries(statement: TsNode, declarations: Mapping[str, list[str]], mutable_names: frozenset[str],
                    imported: Mapping[str, tuple[str, str, bool]], facts: TsFacts) -> None:
    """
        Record what one top-level `export_declaration` exports or re-exports.

        Parameters
        ----------
        statement : TsNode
            The `export_declaration`.
        declarations : Mapping[str, list[str]]
            Kinds of the top-level declarations by name.
        mutable_names : frozenset[str]
            Top-level `let` and `var` names.
        imported : Mapping[str, tuple[str, str, bool]]
            Imported bindings: local name -> (module, imported name, type-only).
        facts : TsFacts
            The facts (appended to).

        Returns
        ----------
        None
            Nothing.
    """
    fields: Mapping[str, Any] = statement.fields
    form: Any = fields.get("form")
    type_only: bool = bool(fields.get("type_only", False))
    declaration: Any = fields.get("declaration")
    if form == "named" and isinstance(declaration, TsNode):
        keyword: Any = declaration.fields.get("keyword")
        for name, kind in _declared(declaration):
            facts.exports.append({"name": name, "local": name, "kind": kind, "type_only": False,
                                  "mutable": declaration.kind == "variable_statement" and keyword in MUTABLE_KEYWORDS})
    elif form == "default":
        name = declaration.fields.get("name") if isinstance(declaration, TsNode) else None
        kind = DECLARATION_KIND_NAMES.get(declaration.kind, "value") if isinstance(declaration, TsNode) else "value"
        expression: Any = fields.get("expression")
        if kind == "value" and isinstance(expression, TsNode) and expression.kind == "identifier" and expression.name:
            name = expression.name
            kind = (declarations.get(name) or ["value"])[0]
        facts.exports.append({"name": DEFAULT_NAME, "local": name if isinstance(name, str) else None, "kind": kind, "type_only": False, "mutable": False})
    elif form == "assignment":
        expression = fields.get("expression")
        local: str | None = expression.name if isinstance(expression, TsNode) and expression.kind == "identifier" else None
        kind = (declarations.get(local) or ["value"])[0] if local else "value"
        facts.exports.append({"name": ASSIGNMENT_NAME, "local": local, "kind": kind, "type_only": False, "mutable": False})
    elif form == "as_namespace":
        facts.ambient["umd"] = fields.get("name")
    elif form == "star":
        facts.reexports.append({"module": fields.get("module"), "form": "star", "alias": fields.get("alias"), "type_only": type_only,
                                "names": [], "via_import": False})
    elif form == "reexport":
        names: list[dict[str, Any]] = [{"name": item.fields.get("local"), "alias": item.fields.get("exported"),
                                        "type_only": type_only or bool(item.fields.get("type_only", False))}
                                       for item in fields.get("specifiers", ())]
        facts.reexports.append({"module": fields.get("module"), "form": "named", "alias": None, "type_only": type_only, "names": names,
                                "via_import": False})
    elif form == "named":
        for item in fields.get("specifiers", ()):
            local_name: Any = item.fields.get("local")
            exported: Any = item.fields.get("exported")
            item_type_only: bool = type_only or bool(item.fields.get("type_only", False))
            if local_name in imported and local_name not in declarations:
                module, original, imported_type_only = imported[local_name]
                facts.reexports.append({"module": module, "form": "named", "alias": None, "type_only": item_type_only or imported_type_only,
                                        "names": [{"name": original, "alias": exported, "type_only": item_type_only or imported_type_only}],
                                        "via_import": True})
                continue
            facts.exports.append({"name": exported, "local": local_name, "kind": (declarations.get(local_name) or ["unknown"])[0],
                                  "type_only": item_type_only, "mutable": local_name in mutable_names})


def _import_entry(statement: TsNode) -> dict[str, Any] | None:
    """
        Facts of one `import_declaration` or external `import_equals`.

        Parameters
        ----------
        statement : TsNode
            The node.

        Returns
        ----------
        dict[str, Any] | None
            The import, or None for `import x = A.B` (a local alias, not a module import).
    """
    fields: Mapping[str, Any] = statement.fields
    if statement.kind == "import_equals":
        if not fields.get("external"):
            return None
        return {"module": fields.get("module"), "form": "require", "type_only": bool(fields.get("type_only", False)), "names": [],
                "default": None, "namespace": fields.get("name")}
    type_only: bool = bool(fields.get("type_only", False))
    names: list[dict[str, Any]] = [{"name": item.fields.get("name"), "local": item.fields.get("local"),
                                    "type_only": type_only or bool(item.fields.get("type_only", False))}
                                   for item in fields.get("specifiers", ())]
    return {"module": fields.get("module"), "form": fields.get("form"), "type_only": type_only, "names": names,
            "default": fields.get("default"), "namespace": fields.get("namespace")}


def _expression_imports(nodes: Iterator[TsNode], facts: TsFacts) -> None:
    """
        Record `require("x")` calls, `import("x")` calls and `import("x").T` types anywhere in the file.

        Parameters
        ----------
        nodes : Iterator[TsNode]
            Every node of the tree.
        facts : TsFacts
            The facts (appended to).

        Returns
        ----------
        None
            Nothing.
    """
    for node in nodes:
        kind: str = node.kind
        if kind == "import_type":
            module: Any = node.fields.get("module")
            if isinstance(module, str):
                facts.imports.append({"module": module, "form": "type_import", "type_only": True, "names": [], "default": None, "namespace": None})
        elif kind == "call":
            arguments: Any = node.fields.get("arguments", ())
            if len(arguments) != 1 or not isinstance(arguments[0], TsNode) or arguments[0].kind != "string" or arguments[0].first is None:
                continue
            if node.fields.get("dynamic_import"):
                form: str = "dynamic"
            elif node.fields.get("name") == "require" and isinstance(node.fields.get("callee"), TsNode) and node.fields["callee"].kind == "identifier":
                form = "require"
            else:
                continue
            facts.imports.append({"module": arguments[0].first.value, "form": form, "type_only": False, "names": [], "default": None, "namespace": None})


def _ambient_names(body: Any) -> list[list[str]]:
    """
        `[name, kind]` of the declarations directly in an ambient block (`declare global { }`, `declare module "x" { }`),
        `export` unwrapped.

        Parameters
        ----------
        body : Any
            The block node (or None).

        Returns
        ----------
        list[list[str]]
            The names.
    """
    if not isinstance(body, TsNode):
        return []
    names: list[list[str]] = []
    for statement in _statements(body):
        declaration: Any = statement.fields.get("declaration") if statement.kind == "export_declaration" else statement
        if isinstance(declaration, TsNode):
            names.extend([name, kind] for name, kind in _declared(declaration))
    return names


def build_facts(tree: TsNode, tokens: tuple[TsToken, ...], nodes: tuple[TsNode, ...] | None = None) -> TsFacts:
    """
        Facts of one file (plan 27, section 5.8).

        Parameters
        ----------
        tree : TsNode
            The `file` node.
        tokens : tuple[TsToken, ...]
            Every token of the file (the triple-slash directives are read from them).
        nodes : tuple[TsNode, ...] | None
            Every node of the tree in walk order, when already known (the memoised walk of the unit).

        Returns
        ----------
        TsFacts
            The facts.
    """
    facts: TsFacts = TsFacts()
    statements: list[TsNode] = list(_statements(tree))
    declarations: dict[str, list[str]] = {}
    mutable_names: set[str] = set()
    imported: dict[str, tuple[str, str, bool]] = {}
    for statement in statements:
        target: TsNode = statement.fields.get("declaration") if statement.kind == "export_declaration" and isinstance(statement.fields.get("declaration"), TsNode) else statement
        for name, kind in _declared(target):
            declarations.setdefault(name, []).append(kind)
            facts.declarations.append([name, kind])
            if target.kind == "variable_statement" and target.fields.get("keyword") in MUTABLE_KEYWORDS:
                mutable_names.add(name)
        if target.kind in ("import_declaration", "import_equals"):
            facts.module = facts.module or target.kind == "import_declaration" or bool(target.fields.get("external"))
            entry: dict[str, Any] | None = _import_entry(target)
            if entry is None:
                continue
            facts.imports.append(entry)
            if entry["default"]:
                imported[entry["default"]] = (entry["module"], DEFAULT_NAME, entry["type_only"])
            if entry["namespace"] and entry["form"] != "require":
                imported[entry["namespace"]] = (entry["module"], "*", entry["type_only"])
            for item in entry["names"]:
                if isinstance(item["local"], str):
                    imported[item["local"]] = (entry["module"], item["name"], item["type_only"])
        if statement.kind == "export_declaration":
            facts.module = True
    for statement in statements:
        if statement.kind == "export_declaration":
            _export_entries(statement, declarations, frozenset(mutable_names), imported, facts)
        elif statement.kind == "namespace_declaration" and statement.fields.get("global"):
            facts.ambient["globals"].extend(_ambient_names(statement.fields.get("body")))
        elif statement.kind == "namespace_declaration" and statement.fields.get("string_name"):
            facts.ambient["modules"].append({"module": statement.fields.get("name"), "names": [item[0] for item in _ambient_names(statement.fields.get("body"))]})
    if not facts.module:
        facts.ambient["script"] = [list(item) for item in facts.declarations]
    _expression_imports(iter(nodes) if nodes is not None else tree.walk(), facts)
    facts.classes = _classes(tree)
    for token in tokens:
        if token.kind == "directive" and token.text.startswith("///"):
            match: re.Match[str] | None = REFERENCE_PATTERN.search(token.text)
            if match is not None:
                facts.references.append({"kind": match.group("kind"), "target": match.group("target")})
    return facts


# ---------------------------------------------------------------------------
# Module index (hook `link`)
# ---------------------------------------------------------------------------

# Prefixes of a relative module specifier.
RELATIVE_PREFIXES: tuple[str, ...] = ("./", "../")

# Import forms that read every export of the module (namespace import, `require`, `import()`, `import("x").T`).
WHOLE_MODULE_FORMS: frozenset[str] = frozenset({"namespace", "require", "dynamic", "type_import"})

# File endings of the modules that are always modules under `moduleDetection` `auto` (ESM and CommonJS sources).
FORCED_MODULE_ENDINGS: tuple[str, ...] = (".mts", ".cts", ".d.mts", ".d.cts")

# Extension of a declaration file emitted next to the JavaScript of a package entry (`dist/index.d.ts`).
DECLARATION_ENDINGS: tuple[str, ...] = (".d.ts", ".d.mts", ".d.cts")


# Compiled globs kept at most by glob_pattern (immutable patterns keyed by their glob text, never a unit: plan 27,
# section 5.10).
GLOB_CACHE_SIZE: int = 256


@lru_cache(maxsize=GLOB_CACHE_SIZE)
def glob_pattern(glob: str) -> re.Pattern[str]:
    """
        Regular expression of a project glob (`*` and `?` inside one path part, `**` across parts, `[...]` sets), matched
        against the whole relative path; a glob without `/` also matches a file name in any folder. Compiled once per
        glob text (the checks of every file read the same `[addon:typescript]` globs).

        Parameters
        ----------
        glob : str
            The glob.

        Returns
        ----------
        re.Pattern[str]
            The compiled pattern.
    """
    text: str = glob.strip().replace("\\", "/").removeprefix("./")
    parts: list[str] = []
    position: int = 0
    while position < len(text):
        char: str = text[position]
        if text.startswith("**/", position):
            parts.append("(?:.*/)?")
            position += 3
            continue
        if text.startswith("**", position):
            parts.append(".*")
            position += 2
            continue
        if char == "*":
            parts.append("[^/]*")
        elif char == "?":
            parts.append("[^/]")
        elif char == "[":
            closing: int = text.find("]", position + 2)
            if closing < 0:
                parts.append(re.escape(char))
            else:
                body: str = text[position + 1:closing]
                parts.append("[" + ("^" + body[1:] if body.startswith("!") else body) + "]")
                position = closing
        else:
            parts.append(re.escape(char))
        position += 1
    prefix: str = "" if "/" in text else "(?:.*/)?"
    return re.compile(prefix + "".join(parts) + r"\Z")


class Resolver:
    """
        Module resolution of plan 27 section 5.8 over the project files: relative specifiers (exact path, TypeScript
        extensions, `.js`/`.mjs`/`.cjs`/`.jsx` mapped to their TypeScript sources, `index` files, then `rootDirs`),
        aliased specifiers through `paths` then `baseUrl`; anything else is external (None).

        Attributes
        ----------
        paths : frozenset[str]
            Project paths of the TypeScript files.
        config : ProjectConfig
            The project configuration.
    """

    __slots__ = ("config", "paths")

    def __init__(self, paths: frozenset[str], config: ProjectConfig) -> None:
        """
            Build the resolver.

            Parameters
            ----------
            paths : frozenset[str]
                Project paths of the TypeScript files.
            config : ProjectConfig
                The project configuration.

            Returns
            ----------
            None
                Nothing.
        """
        self.paths: frozenset[str] = paths
        self.config: ProjectConfig = config

    def file(self, base: str) -> str | None:
        """
            The project file a path without resolution stands for: the exact path, the path with a TypeScript
            extension, the TypeScript source of a JavaScript extension, or the `index` file of the folder.

            Parameters
            ----------
            base : str
                Project path ("" for the root).

            Returns
            ----------
            str | None
                The file, or None.
        """
        paths: frozenset[str] = self.paths
        if base and base in paths:
            return base
        if base:
            for extension in RESOLVE_EXTENSIONS:
                if base + extension in paths:
                    return base + extension
            stem, extension = posixpath.splitext(base)
            for replacement in JS_TO_TS_EXTENSIONS.get(extension.lower(), ()):
                if stem + replacement in paths:
                    return stem + replacement
        folder: str = base + "/" if base else ""
        for extension in RESOLVE_EXTENSIONS:
            if folder + INDEX_NAME + extension in paths:
                return folder + INDEX_NAME + extension
        return None

    def _relative(self, from_path: str, specifier: str) -> str | None:
        """
            Resolution of a relative specifier, then through `rootDirs`.

            Parameters
            ----------
            from_path : str
                Importing file.
            specifier : str
                The specifier (`./x`, `../y`, `.`).

            Returns
            ----------
            str | None
                The file, or None.
        """
        folder: str = posixpath.dirname(from_path)
        base: str | None = join_path(folder, specifier)
        if base is None:
            return None
        found: str | None = self.file(base)
        if found is not None:
            return found
        for root in self.config.root_dirs:
            if folder != root and not folder.startswith(root + "/") and root != "":
                continue
            inner: str = folder[len(root):].lstrip("/") if root else folder
            for other in self.config.root_dirs:
                if other == root:
                    continue
                moved: str | None = join_path(posixpath.join(other, inner) if other else inner, specifier)
                found = self.file(moved) if moved is not None else None
                if found is not None:
                    return found
        return None

    def _aliased(self, specifier: str) -> str | None:
        """
            Resolution of a non-relative specifier through `paths` (exact pattern first, then the longest prefix of a
            `*` pattern), then `baseUrl`.

            Parameters
            ----------
            specifier : str
                The specifier.

            Returns
            ----------
            str | None
                The file, or None (external).
        """
        best: tuple[int, str, tuple[str, ...]] | None = None
        for pattern, targets in self.config.paths:
            if "*" not in pattern:
                if pattern == specifier:
                    best = (len(pattern) + 1, "", targets)
                    break
                continue
            prefix, _, suffix = pattern.partition("*")
            if specifier.startswith(prefix) and specifier.endswith(suffix) and len(specifier) >= len(prefix) + len(suffix):
                if best is None or len(prefix) > best[0]:
                    best = (len(prefix), specifier[len(prefix):len(specifier) - len(suffix)], targets)
        if best is not None:
            for target in best[2]:
                found: str | None = self.file(target.replace("*", best[1], 1))
                if found is not None:
                    return found
        if self.config.base_url is not None:
            base: str | None = join_path(self.config.base_url, specifier)
            if base:
                return self.file(base)
        return None

    def resolve(self, from_path: str, specifier: str) -> str | None:
        """
            Project file a specifier of a file resolves to.

            Parameters
            ----------
            from_path : str
                Importing file.
            specifier : str
                The specifier.

            Returns
            ----------
            str | None
                The file, or None for an external module.
        """
        if not isinstance(specifier, str) or not specifier or specifier.startswith("/"):
            return None
        if specifier.startswith(RELATIVE_PREFIXES) or specifier in (".", ".."):
            return self._relative(from_path, specifier)
        return self._aliased(specifier)

    def entry(self, written: str) -> str | None:
        """
            TypeScript source of a public module named by `package.json`: the file itself, its TypeScript source
            (`.js` and `.d.ts` mapped), or the same path moved from `outDir` to `rootDir` (or the tsconfig folder).

            Parameters
            ----------
            written : str
                Project path written in `package.json`.

            Returns
            ----------
            str | None
                The source, or None.
        """
        candidates: list[str] = [written]
        for ending in DECLARATION_ENDINGS:
            if written.endswith(ending):
                candidates.append(written[:-len(ending)])
        out_dir: str | None = self.config.out_dir
        if out_dir is not None:
            source_dir: str = self.config.root_dir if self.config.root_dir is not None else self.config.tsconfig_dir
            for item in list(candidates):
                if out_dir and (item == out_dir or item.startswith(out_dir + "/")):
                    inner: str = item[len(out_dir):].lstrip("/")
                    candidates.append(posixpath.join(source_dir, inner) if source_dir else inner)
        for item in candidates:
            found: str | None = self.file(item)
            if found is not None:
                return found
        return None


def _as_facts(value: Any) -> TsFacts | None:
    """
        Facts from a `facts` hook result: TsFacts, their dict form, or anything else (None).

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        TsFacts | None
            The facts.
    """
    if isinstance(value, TsFacts):
        return value
    if isinstance(value, Mapping):
        return TsFacts.from_dict(value)
    return None


@dataclass(frozen=True, slots=True)
class ModuleIndex(LanguageIndex):
    """
        Cross-file index of the TypeScript files (hook `link`, plan 27 section 5.8). Built once per run (before the
        process pool forks the checks, inherited by the workers) and read by the PROJECT primitives through
        `project_view(run).index("typescript")`. Everything lives in `data` (read-only mappings):

        | Key                | Content                                                                                    |
        |--------------------|--------------------------------------------------------------------------------------------|
        | `facts`            | path -> TsFacts                                                                            |
        | `config`           | the ProjectConfig                                                                          |
        | `resolver`         | the Resolver                                                                               |
        | `resolved`         | path -> {specifier: resolved path or None (external)}                                      |
        | `exports`          | path -> {exported name: entry}, local exports, re-exports and `export *` chains followed   |
        | `importers`        | path -> {exported name or `*`: importing paths}                                            |
        | `module_importers` | path -> paths that name the module at all (side-effect imports and `export *` included)    |
        | `classes`          | class or interface name -> entries (the class facts with their `path`)                     |
        | `merged`           | path -> {name: kinds} of the names declared more than once at the top level               |
        | `globals`          | global name -> ((path, kind), ...): `declare global` and the top-level names of scripts    |
        | `modules`          | paths that are modules (an import or export, or `moduleDetection` says so)                 |
        | `entry_points`     | paths of the public modules (`entry_points` globs, else `package.json`)                    |

        An export entry has `kind`, `type_only`, `mutable`, `origin` (the path that declares it, None when it comes
        from an external module), `local` (its name there) and `module` (the specifier, for an external origin).
        (LanguageIndex -> ModuleIndex)
    """

    def facts_of(self, path: str) -> TsFacts | None:
        """
            Facts of a file.

            Parameters
            ----------
            path : str
                Project path.

            Returns
            ----------
            TsFacts | None
                The facts, or None for a file the index does not know.
        """
        return self.data.get("facts", {}).get(path)

    def resolve(self, from_path: str, specifier: str) -> str | None:
        """
            Project file a specifier written in a file resolves to (section 5.8).

            Parameters
            ----------
            from_path : str
                Importing file.
            specifier : str
                The specifier.

            Returns
            ----------
            str | None
                The file, or None for an external module.
        """
        known: Mapping[str, str | None] = self.data.get("resolved", {}).get(from_path, {})
        if specifier in known:
            return known[specifier]
        resolver: Resolver | None = self.data.get("resolver")
        return resolver.resolve(from_path, specifier) if resolver is not None else None

    def exports_of(self, path: str) -> Mapping[str, Mapping[str, Any]]:
        """
            Exported names of a module with their entries (re-exports and `export *` chains followed).

            Parameters
            ----------
            path : str
                Project path.

            Returns
            ----------
            Mapping[str, Mapping[str, Any]]
                Entry by exported name (empty for an unknown file).
        """
        return self.data.get("exports", {}).get(path, MappingProxyType({}))

    def exported_names(self, path: str) -> frozenset[str]:
        """
            Names a module exports (`default` and `=` included when present).

            Parameters
            ----------
            path : str
                Project path.

            Returns
            ----------
            frozenset[str]
                The names.
        """
        return frozenset(self.exports_of(path))

    def importers_of(self, path: str, name: str) -> tuple[str, ...]:
        """
            Project files that import a name of a module: directly, through a re-export chain, or through a whole-module
            import (namespace import, `require`, `import()`).

            Parameters
            ----------
            path : str
                Project path of the module.
            name : str
                Exported name (`default` for the default export, `*` for whole-module importers only).

            Returns
            ----------
            tuple[str, ...]
                The importing paths, sorted.
        """
        table: Mapping[str, tuple[str, ...]] = self.data.get("importers", {}).get(path, {})
        return tuple(sorted(set(table.get(name, ())) | set(table.get(ALL_NAMES, ()))))

    def imported_names(self, path: str) -> frozenset[str]:
        """
            Names other project files import from a module (`*` when one imports the whole module).

            Parameters
            ----------
            path : str
                Project path.

            Returns
            ----------
            frozenset[str]
                The names.
        """
        return frozenset(self.data.get("importers", {}).get(path, {}))

    def module_importers_of(self, path: str) -> tuple[str, ...]:
        """
            Project files that name a module in any import or re-export (side-effect imports and `export *` included).

            Parameters
            ----------
            path : str
                Project path.

            Returns
            ----------
            tuple[str, ...]
                The paths, sorted.
        """
        return self.data.get("module_importers", {}).get(path, ())

    def is_entry_point(self, path: str) -> bool:
        """
            Whether a module is a public entry point (`[addon:typescript] entry_points`, else `package.json`).

            Parameters
            ----------
            path : str
                Project path.

            Returns
            ----------
            bool
                True for an entry point.
        """
        return path in self.data.get("entry_points", frozenset())

    def is_module(self, path: str) -> bool:
        """
            Whether a file is a module (else a script whose top-level names are global).

            Parameters
            ----------
            path : str
                Project path.

            Returns
            ----------
            bool
                True for a module.
        """
        return path in self.data.get("modules", frozenset())

    def class_info(self, name: str) -> tuple[Mapping[str, Any], ...]:
        """
            Project classes and interfaces of a name (`ns.Base` is looked up by its last part).

            Parameters
            ----------
            name : str
                The name.

            Returns
            ----------
            tuple[Mapping[str, Any], ...]
                The class facts with their `path`, in path order (empty for a name outside the project).
        """
        simple: str = name.split("<", 1)[0].rsplit(".", 1)[-1].strip()
        return self.data.get("classes", {}).get(simple, ())

    def base_chain(self, name: str) -> tuple[Mapping[str, Any], ...]:
        """
            Project classes and interfaces of a name and of all their bases and implemented interfaces, transitively,
            breadth first, cycle-safe.

            Parameters
            ----------
            name : str
                The name.

            Returns
            ----------
            tuple[Mapping[str, Any], ...]
                The class facts with their `path`.
        """
        found: list[Mapping[str, Any]] = []
        seen: set[str] = set()
        queue: list[str] = [name]
        while queue:
            current: str = queue.pop(0)
            simple: str = current.split("<", 1)[0].rsplit(".", 1)[-1].strip()
            if simple in seen:
                continue
            seen.add(simple)
            for item in self.class_info(simple):
                found.append(item)
                queue.extend(item.get("bases", ()))
                queue.extend(item.get("implements", ()))
        return tuple(found)

    def static_members(self, name: str) -> tuple[str, ...]:
        """
            Static member names of the project classes of a name.

            Parameters
            ----------
            name : str
                The class name.

            Returns
            ----------
            tuple[str, ...]
                The names, sorted.
        """
        return tuple(sorted({member["name"] for item in self.class_info(name) for member in item.get("members", ()) if member.get("static") and member.get("name")}))

    def merged(self, path: str) -> Mapping[str, tuple[str, ...]]:
        """
            Names declared more than once at the top level of a file (declaration merging: interface and interface,
            class and interface, function and namespace, enum and namespace); function overloads count once.

            Parameters
            ----------
            path : str
                Project path.

            Returns
            ----------
            Mapping[str, tuple[str, ...]]
                Kinds by name.
        """
        return self.data.get("merged", {}).get(path, MappingProxyType({}))

    def global_declarations(self, name: str) -> tuple[tuple[str, str], ...]:
        """
            Project declarations of a global name (`declare global` blocks and the top-level names of script files).

            Parameters
            ----------
            name : str
                The name.

            Returns
            ----------
            tuple[tuple[str, str], ...]
                (path, kind) of each declaration.
        """
        return self.data.get("globals", {}).get(name, ())

    def dependency_payload(self, path: str) -> dict[str, Any]:
        """
            What the rules of a file read from other files (plan 27, section 5.7), JSON-compatible and deterministic:
            the names other files import from it, the resolution and the exports of the modules it imports from or
            re-exports, and the project classes its classes extend or implement (transitively).

            Parameters
            ----------
            path : str
                Project path.

            Returns
            ----------
            dict[str, Any]
                The payload (empty values when the file depends on nothing).
        """
        facts: TsFacts | None = self.facts_of(path)
        if facts is None:
            return {}
        imported: list[str] = sorted(self.imported_names(path))
        modules: list[list[Any]] = []
        for specifier in sorted(facts.specifiers()):
            target: str | None = self.resolve(path, specifier)
            exports: list[list[Any]] = []
            if target is not None:
                for name, entry in sorted(self.exports_of(target).items()):
                    exports.append([name, entry.get("kind"), entry.get("type_only"), entry.get("mutable"), entry.get("origin"), entry.get("local")])
            modules.append([specifier, target, exports])
        bases: list[list[Any]] = []
        names: set[str] = {base for item in facts.classes for base in (*item.get("bases", ()), *item.get("implements", ()))}
        own: set[str] = {item.get("name", "") for item in facts.classes}
        for name in sorted(names):
            for item in self.base_chain(name):
                if item.get("path") == path and item.get("name") in own:
                    continue
                bases.append([item.get("path"), item.get("name"), item.get("kind"), item.get("bases"), item.get("implements"), item.get("members")])
        return {"imported": imported, "modules": modules, "bases": bases} if imported or modules or bases else {}


def _local_exports(path: str, facts: TsFacts) -> dict[str, dict[str, Any]]:
    """
        Entries of the local exports of a file.

        Parameters
        ----------
        path : str
            Project path.
        facts : TsFacts
            Its facts.

        Returns
        ----------
        dict[str, dict[str, Any]]
            Entry by exported name.
    """
    found: dict[str, dict[str, Any]] = {}
    for item in facts.exports:
        name: Any = item.get("name")
        if isinstance(name, str) and name not in found:
            found[name] = {"kind": item.get("kind"), "type_only": bool(item.get("type_only")), "mutable": bool(item.get("mutable")),
                           "origin": path, "local": item.get("local"), "module": None}
    return found


class _Linker:
    """
        Internal: computes the exports of every module (re-export chains and `export *` followed, cycle-safe) and the
        importers of every exported name.

        Attributes
        ----------
        facts : dict[str, TsFacts]
            Facts by path.
        resolved : dict[str, dict[str, str | None]]
            Resolution of the specifiers of each file.
        exports : dict[str, dict[str, dict[str, Any]]]
            Complete export tables computed so far.
    """

    def __init__(self, facts: dict[str, TsFacts], resolved: dict[str, dict[str, str | None]]) -> None:
        """
            Prepare the linker.

            Parameters
            ----------
            facts : dict[str, TsFacts]
                Facts by path.
            resolved : dict[str, dict[str, str | None]]
                Resolution of the specifiers of each file.

            Returns
            ----------
            None
                Nothing.
        """
        self.facts: dict[str, TsFacts] = facts
        self.resolved: dict[str, dict[str, str | None]] = resolved
        self.exports: dict[str, dict[str, dict[str, Any]]] = {}

    def exports_of(self, path: str, visiting: frozenset[str] = frozenset()) -> tuple[dict[str, dict[str, Any]], bool]:
        """
            Export table of a module; a table computed while a cycle was cut is not memoised.

            Parameters
            ----------
            path : str
                Project path.
            visiting : frozenset[str]
                Modules on the current chain.

            Returns
            ----------
            tuple[dict[str, dict[str, Any]], bool]
                (entry by name, complete).
        """
        if path in self.exports:
            return self.exports[path], True
        facts: TsFacts | None = self.facts.get(path)
        if facts is None:
            return {}, True
        if path in visiting:
            return {}, False
        inner: frozenset[str] = visiting | {path}
        complete: bool = True
        table: dict[str, dict[str, Any]] = _local_exports(path, facts)
        stars: list[tuple[str | None, str, bool]] = []
        for item in facts.reexports:
            module: str = item.get("module") or ""
            target: str | None = self.resolved.get(path, {}).get(module)
            if item.get("form") == "star":
                if item.get("alias"):
                    table.setdefault(item["alias"], {"kind": "namespace", "type_only": bool(item.get("type_only")), "mutable": False,
                                                     "origin": target, "local": ALL_NAMES, "module": module})
                else:
                    stars.append((target, module, bool(item.get("type_only"))))
                continue
            for name in item.get("names", ()):
                alias: Any = name.get("alias") or name.get("name")
                if not isinstance(alias, str) or alias in table:
                    continue
                original: Any = name.get("name")
                entry: dict[str, Any] | None = None
                if target is not None and original == ALL_NAMES:
                    entry = {"kind": "namespace", "type_only": False, "mutable": False, "origin": target, "local": ALL_NAMES, "module": module}
                elif target is not None:
                    sub, done = self.exports_of(target, inner)
                    complete = complete and done
                    found: dict[str, Any] | None = sub.get(original)
                    entry = dict(found) if found is not None else {"kind": "unknown", "type_only": False, "mutable": False, "origin": target,
                                                                   "local": original, "module": module}
                else:
                    entry = {"kind": "unknown", "type_only": False, "mutable": False, "origin": None, "local": original, "module": module}
                entry["type_only"] = bool(entry.get("type_only")) or bool(name.get("type_only"))
                table[alias] = entry
        for target, module, type_only in stars:
            if target is None:
                continue
            sub, done = self.exports_of(target, inner)
            complete = complete and done
            for name, found in sub.items():
                if name in (DEFAULT_NAME, ASSIGNMENT_NAME) or name in table:
                    continue
                entry = dict(found)
                entry["type_only"] = bool(entry.get("type_only")) or type_only
                table[name] = entry
        if complete:
            self.exports[path] = table
        return table, complete

    def chain(self, path: str, name: str) -> list[tuple[str, str]]:
        """
            Modules and names a name exported by a module goes through, from the module to its declaration (the
            module itself first), cycle-safe.

            Parameters
            ----------
            path : str
                Project path of the module.
            name : str
                Exported name.

            Returns
            ----------
            list[tuple[str, str]]
                (path, name) of each step.
        """
        steps: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        current: tuple[str, str] | None = (path, name)
        while current is not None and current not in seen:
            seen.add(current)
            steps.append(current)
            module_path, exported = current
            facts: TsFacts | None = self.facts.get(module_path)
            current = None
            if facts is None or any(item.get("name") == exported for item in facts.exports):
                break
            for item in facts.reexports:
                target: str | None = self.resolved.get(module_path, {}).get(item.get("module") or "")
                if target is None:
                    continue
                if item.get("form") == "named":
                    for entry in item.get("names", ()):
                        if (entry.get("alias") or entry.get("name")) == exported and entry.get("name") != ALL_NAMES:
                            current = (target, entry.get("name"))
                            break
                elif item.get("form") == "star" and not item.get("alias") and exported not in (DEFAULT_NAME, ASSIGNMENT_NAME):
                    if exported in self.exports_of(target)[0]:
                        current = (target, exported)
                if current is not None:
                    break
        return steps


def build_index(facts: Mapping[str, Any], config: ProjectConfig | None = None) -> ModuleIndex:
    """
        Link the facts of every TypeScript file into the module index (hook `link`, plan 27 section 5.8).

        Parameters
        ----------
        facts : Mapping[str, Any]
            Facts by project path (TsFacts, their dict form, or None).
        config : ProjectConfig | None
            The project configuration (None: no tsconfig, no package.json).

        Returns
        ----------
        ModuleIndex
            The index.
    """
    settings: ProjectConfig = config if config is not None else ProjectConfig()
    files: dict[str, TsFacts] = {}
    for path in sorted(facts):
        value: TsFacts | None = _as_facts(facts[path])
        if value is not None:
            files[path] = value
    resolver: Resolver = Resolver(frozenset(files), settings)
    resolved: dict[str, dict[str, str | None]] = {path: {specifier: resolver.resolve(path, specifier) for specifier in item.specifiers()}
                                                  for path, item in files.items()}
    linker: _Linker = _Linker(files, resolved)
    exports: dict[str, Mapping[str, Mapping[str, Any]]] = {}
    for path in files:
        table, _ = linker.exports_of(path)
        exports[path] = MappingProxyType({name: MappingProxyType(entry) for name, entry in table.items()})
    importers: dict[str, dict[str, set[str]]] = {}
    module_importers: dict[str, set[str]] = {}

    def add(target: str, name: str, importer: str) -> None:
        """
            Record an importer of a name of a module and of every module of its re-export chain.

            Parameters
            ----------
            target : str
                The module imported from.
            name : str
                The name (`*` for a whole-module import).
            importer : str
                The importing file.

            Returns
            ----------
            None
                Nothing.
        """
        if target == importer:
            return
        if name == ALL_NAMES:
            importers.setdefault(target, {}).setdefault(ALL_NAMES, set()).add(importer)
            for exported, entry in exports.get(target, {}).items():
                origin: Any = entry.get("origin")
                if isinstance(origin, str) and origin != target and origin != importer:
                    importers.setdefault(origin, {}).setdefault(str(entry.get("local") or exported), set()).add(importer)
            return
        for step_path, step_name in linker.chain(target, name):
            if step_path != importer:
                importers.setdefault(step_path, {}).setdefault(step_name, set()).add(importer)

    for path, item in files.items():
        for entry in item.imports:
            target: str | None = resolved[path].get(entry.get("module") or "")
            if target is None:
                continue
            module_importers.setdefault(target, set()).add(path)
            if entry.get("form") in WHOLE_MODULE_FORMS or entry.get("namespace"):
                add(target, ALL_NAMES, path)
            if entry.get("default"):
                add(target, DEFAULT_NAME, path)
            for name in entry.get("names", ()):
                if isinstance(name.get("name"), str):
                    add(target, name["name"], path)
        for entry in item.reexports:
            target = resolved[path].get(entry.get("module") or "")
            if target is None:
                continue
            module_importers.setdefault(target, set()).add(path)
            if entry.get("form") == "star" and entry.get("alias"):
                add(target, ALL_NAMES, path)
            for name in entry.get("names", ()):
                if isinstance(name.get("name"), str):
                    add(target, name["name"], path)
    classes: dict[str, list[Mapping[str, Any]]] = {}
    merged: dict[str, Mapping[str, tuple[str, ...]]] = {}
    globals_table: dict[str, list[tuple[str, str]]] = {}
    modules: set[str] = set()
    detection: str = settings.module_detection
    for path, item in files.items():
        for entry in item.classes:
            if entry.get("name"):
                classes.setdefault(entry["name"], []).append(MappingProxyType({**entry, "path": path}))
        kinds: dict[str, list[str]] = {}
        for name, kind in item.declarations:
            if kind == "function" and "function" in kinds.get(name, ()):
                continue
            kinds.setdefault(name, []).append(kind)
        repeated: dict[str, tuple[str, ...]] = {name: tuple(values) for name, values in kinds.items() if len(values) > 1}
        if repeated:
            merged[path] = MappingProxyType(repeated)
        is_module: bool = item.module or detection == "force" or (detection != "legacy" and path.endswith(FORCED_MODULE_ENDINGS))
        if is_module:
            modules.add(path)
        for name, kind in item.ambient.get("globals", ()):
            globals_table.setdefault(name, []).append((path, kind))
        if not is_module:
            for name, kind in item.declarations:
                globals_table.setdefault(name, []).append((path, kind))
    entry_points: set[str] = set()
    if settings.entry_globs:
        patterns: list[re.Pattern[str]] = [glob_pattern(glob) for glob in settings.entry_globs]
        entry_points = {path for path in files if any(pattern.match(path) for pattern in patterns)}
    else:
        for written in settings.package_entries:
            found: str | None = resolver.entry(written)
            if found is not None:
                entry_points.add(found)
    return ModuleIndex(MappingProxyType({
        "facts": MappingProxyType(files),
        "config": settings,
        "resolver": resolver,
        "resolved": MappingProxyType({path: MappingProxyType(table) for path, table in resolved.items()}),
        "exports": MappingProxyType(exports),
        "importers": MappingProxyType({path: MappingProxyType({name: tuple(sorted(paths)) for name, paths in sorted(table.items())})
                                       for path, table in sorted(importers.items())}),
        "module_importers": MappingProxyType({path: tuple(sorted(paths)) for path, paths in sorted(module_importers.items())}),
        "classes": MappingProxyType({name: tuple(items) for name, items in classes.items()}),
        "merged": MappingProxyType(merged),
        "globals": MappingProxyType({name: tuple(items) for name, items in globals_table.items()}),
        "modules": frozenset(modules),
        "entry_points": frozenset(entry_points),
    }))
