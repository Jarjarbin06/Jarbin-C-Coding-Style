"""
    Per-file facts of the C++ frontend and the cross-file index built from them (plan 24, section 5.7). Facts are JSON
    data without positions (classes, functions, namespaces, includes, macros, guard, names, identifier spellings),
    cached by content and hints; `build_index` links them: classes by qualified and simple name, member functions
    defined out of class linked to their class, include graph with the resolution of the plan, files by stem, and a
    digest of each file's facts for `dependency_digest`.
"""
import dataclasses
import hashlib
import json
import posixpath
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Self

from jccs_api.frontend import LanguageIndex
from jccs_cpp.constants import FUNCTION_DECLARATION_KINDS
from jccs_cpp.hints import collect_names
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode


__all__ = ["CppFacts", "build_facts", "build_index", "guard_of", "paths_by_name", "resolve_include", "scope_prefix", "transitive_includes"]


# Node kinds that open a named scope in a qualified name.
NAMED_SCOPE_KINDS: frozenset[str] = frozenset({"namespace_definition", "class_definition"})


@dataclass(frozen=True)
class CppFacts:
    """
        JSON-serialisable summary of one C++ file (plan 24, section 5.7), without positions.
        (dataclass)

        Attributes
        ----------
        classes : list[dict[str, Any]]
            Classes, structs and unions defined: qualified name, key, template, final, bases, methods, data members.
        functions : list[dict[str, Any]]
            Functions declared or defined outside class bodies: qualified name, defined, member of, role, inline,
            static, template.
        namespaces : list[dict[str, Any]]
            Namespaces opened: qualified name, unnamed, inline.
        includes : list[dict[str, Any]]
            Includes: target, angled, order.
        macros : list[dict[str, Any]]
            Macros defined: name, function-like, `#undef` seen.
        guard : dict[str, str]
            Include guard: style (`pragma_once`, `guard`, `none`) and macro.
        names : dict[str, list[str]]
            Type and template names of the file (its hints).
        references : list[str] | None
            Every identifier spelling of the file, directive lines included, sorted (plan 28, CPP3: a rename asks
            whether another file names a spelling); None when unknown (facts of an older analysis).
    """

    classes: list[dict[str, Any]] = field(default_factory=list)
    functions: list[dict[str, Any]] = field(default_factory=list)
    namespaces: list[dict[str, Any]] = field(default_factory=list)
    includes: list[dict[str, Any]] = field(default_factory=list)
    macros: list[dict[str, Any]] = field(default_factory=list)
    guard: dict[str, str] = field(default_factory=lambda: {"style": "none", "macro": ""})
    names: dict[str, list[str]] = field(default_factory=lambda: {"types": [], "templates": []})
    references: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        """
            JSON-compatible form.

            Returns
            ----------
            dict[str, Any]
                The data (a deep copy).
        """
        return json.loads(json.dumps({
            "classes": self.classes, "functions": self.functions, "namespaces": self.namespaces, "includes": self.includes,
            "macros": self.macros, "guard": self.guard, "names": self.names, "references": self.references,
        }))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """
            Rebuild facts from `to_dict`.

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
        return cls(classes=copy.get("classes", []), functions=copy.get("functions", []), namespaces=copy.get("namespaces", []),
                   includes=copy.get("includes", []), macros=copy.get("macros", []), guard=copy.get("guard", {"style": "none", "macro": ""}),
                   names=copy.get("names", {"types": [], "templates": []}), references=copy.get("references"))

    def names_defined(self) -> frozenset[str]:
        """
            Names the file defines: classes (qualified and simple), functions, macros.

            Returns
            ----------
            frozenset[str]
                The names.
        """
        names: set[str] = set()
        for item in self.classes:
            names.update((item["qualified_name"], item["name"]))
        names.update(item["qualified_name"] for item in self.functions if item["defined"])
        names.update(item["name"] for item in self.macros)
        return frozenset(name for name in names if name)

    def names_used(self) -> frozenset[str]:
        """
            Names the file uses from elsewhere: base classes, classes it defines members of, included files.

            Returns
            ----------
            frozenset[str]
                The names.
        """
        names: set[str] = {base["name"] for item in self.classes for base in item["bases"]}
        names.update(item["member_of"] for item in self.functions if item["member_of"])
        names.update(item["target"] for item in self.includes)
        return frozenset(name for name in names if name)

    def digest(self) -> str:
        """
            SHA-256 of the facts, for the dependency digests of the files that depend on this one. The identifier
            spellings (`references`) are left out: the findings of a file do not depend on the names its headers use.

            Returns
            ----------
            str
                The hex digest.
        """
        data: dict[str, Any] = self.to_dict()
        data.pop("references", None)
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()


def scope_prefix(node: CppNode) -> str:
    """
        Qualified prefix of a node: the names of its enclosing namespaces and classes (`a::b::C::`).

        Parameters
        ----------
        node : CppNode
            The node.

        Returns
        ----------
        str
            The prefix ("" at file scope).
    """
    parts: list[str] = []
    ancestor: CppNode | None = node.parent
    while ancestor is not None:
        if ancestor.kind in NAMED_SCOPE_KINDS and ancestor.fields.get("name"):
            parts.append(str(ancestor.fields.get("qualified_name") or ancestor.fields["name"]))
        ancestor = ancestor.parent
    return "".join(f"{part}::" for part in reversed(parts))


def _members(node: CppNode) -> Iterator[CppNode]:
    """
        Member nodes of a class body, templated members unwrapped.

        Parameters
        ----------
        node : CppNode
            A `class_definition`.

        Returns
        ----------
        Iterator[CppNode]
            The members.
    """
    for child in node.children:
        if child.kind == "template_declaration":
            declaration: Any = child.fields.get("declaration")
            if isinstance(declaration, CppNode):
                yield declaration
        else:
            yield child


def _templated(node: CppNode) -> bool:
    """
        Whether a node is the declaration of a template.

        Parameters
        ----------
        node : CppNode
            The node.

        Returns
        ----------
        bool
            True under a template header.
    """
    return bool(node.fields.get("template")) or (node.parent is not None and node.parent.kind == "template_declaration")


def _class_facts(node: CppNode) -> dict[str, Any]:
    """
        Facts of one class definition.

        Parameters
        ----------
        node : CppNode
            A `class_definition`.

        Returns
        ----------
        dict[str, Any]
            Its facts.
    """
    key: str = str(node.fields.get("key", "class"))
    default_access: str = "private" if key == "class" else "public"
    bases: list[dict[str, Any]] = [
        {"name": str(base.fields["name"]), "access": str(base.fields.get("access") or default_access), "virtual": bool(base.fields.get("virtual"))}
        for base in node.children if base.kind == "base_specifier"
    ]
    methods: list[dict[str, Any]] = []
    members: list[dict[str, Any]] = []
    for member in _members(node):
        access: str = str(member.fields.get("access", default_access))
        if member.kind in FUNCTION_DECLARATION_KINDS:
            methods.append({
                "name": str(member.fields.get("name", "")), "parameters": len(member.fields.get("parameters", ())),
                "virtual": bool(member.fields.get("virtual")), "override": bool(member.fields.get("override")),
                "final": bool(member.fields.get("final")), "pure": bool(member.fields.get("pure")),
                "static": bool(member.fields.get("static")), "const": bool(member.fields.get("const")),
                "role": str(member.fields.get("role", "method")), "default": bool(member.fields.get("default")),
                "delete": bool(member.fields.get("delete")), "access": access, "defined": member.kind == "function_definition",
                "template": _templated(member),
            })
        elif member.kind == "field_declaration":
            specifiers: frozenset[str] = member.fields.get("specifiers", frozenset())
            for declarator in member.children:
                if declarator.kind != "declarator":
                    continue
                members.append({
                    "name": str(declarator.fields.get("name", "")), "static": "static" in specifiers,
                    "const": "const" in specifiers or "constexpr" in specifiers, "reference": bool(declarator.fields.get("reference")),
                    "initializer": declarator.fields.get("initializer") is not None, "access": access,
                })
    name: str = str(node.fields.get("name", ""))
    qualified: str = scope_prefix(node) + str(node.fields.get("qualified_name") or name)
    return {"name": name, "qualified_name": qualified, "key": key, "template": _templated(node), "final": bool(node.fields.get("final")),
            "bases": bases, "methods": methods, "data_members": members}


def guard_of(tokens: tuple[CppToken, ...]) -> dict[str, str]:
    """
        Include guard of a file: `#pragma once`, or `#ifndef X` + `#define X` first and `#endif` last.

        Parameters
        ----------
        tokens : tuple[CppToken, ...]
            Every token of the file.

        Returns
        ----------
        dict[str, str]
            Style (`pragma_once`, `guard`, `none`) and macro name.
    """
    lines: list[list[CppToken]] = []
    code_outside: list[int] = []
    for token in tokens:
        if token.kind in ("whitespace", "newline", "comment", "line_splice"):
            continue
        if token.kind == "directive":
            lines.append([token])
        elif token.in_directive and lines:
            lines[-1].append(token)
        else:
            code_outside.append(len(lines))
    for line in lines:
        if line[0].text.lstrip("#%:").strip() == "pragma" and len(line) > 1 and line[1].text == "once":
            return {"style": "pragma_once", "macro": ""}
    if len(lines) < 3 or (code_outside and (code_outside[0] < 2 or code_outside[-1] >= len(lines))):
        return {"style": "none", "macro": ""}
    first: list[CppToken] = lines[0]
    second: list[CppToken] = lines[1]
    last: list[CppToken] = lines[-1]
    name: str = first[0].text.lstrip("#%:").strip()
    macro: str = ""
    if name == "ifndef" and len(first) > 1:
        macro = first[1].text
    elif name == "if" and len(first) >= 4 and first[1].value == "!" and first[2].text == "defined":
        macro = next((token.text for token in first[3:] if token.kind == "identifier"), "")
    if (macro and second[0].text.lstrip("#%:").strip() == "define" and len(second) > 1 and second[1].text == macro
            and last[0].text.lstrip("#%:").strip() == "endif"):
        return {"style": "guard", "macro": macro}
    return {"style": "none", "macro": ""}


def build_facts(tree: CppNode, tokens: tuple[CppToken, ...]) -> CppFacts:
    """
        Facts of one file, from its tree and its tokens.

        Parameters
        ----------
        tree : CppNode
            The `file` node.
        tokens : tuple[CppToken, ...]
            Every token.

        Returns
        ----------
        CppFacts
            The facts.
    """
    facts: CppFacts = CppFacts()
    macros: dict[str, dict[str, Any]] = {}
    for node in tree.walk():
        kind: str = node.kind
        if kind == "class_definition":
            facts.classes.append(_class_facts(node))
        elif kind in FUNCTION_DECLARATION_KINDS and node.nearest("class_definition", "lambda") is None:
            facts.functions.append({
                "name": str(node.fields.get("name", "")), "qualified_name": scope_prefix(node) + str(node.fields.get("qualified_name", "")),
                "defined": kind == "function_definition", "member_of": str(node.fields.get("member_of", "")),
                "role": str(node.fields.get("role", "free")), "inline": bool(node.fields.get("inline")),
                "static": bool(node.fields.get("static")), "template": _templated(node),
            })
        elif kind == "namespace_definition":
            facts.namespaces.append({"name": scope_prefix(node) + str(node.fields.get("name", "")), "unnamed": bool(node.fields.get("unnamed")),
                                     "inline": bool(node.fields.get("inline"))})
        elif kind == "include":
            facts.includes.append({"target": str(node.fields["target"]), "angled": bool(node.fields["angled"]), "order": len(facts.includes)})
        elif kind == "macro_definition" and node.fields.get("name"):
            name: str = str(node.fields["name"])
            macros.setdefault(name, {"name": name, "function_like": bool(node.fields.get("function_like")), "undef": False})
        elif kind == "directive" and node.fields.get("name") == "undef":
            target: str = str(node.fields.get("argument", "")).split(" ")[0]
            if target in macros:
                macros[target]["undef"] = True
    facts.macros.extend(macros.values())
    facts.guard.update(guard_of(tokens))
    names = collect_names(tokens)
    facts.names["types"] = sorted(names.types)
    facts.names["templates"] = sorted(names.templates)
    return dataclasses.replace(facts, references=sorted({token.text for token in tokens if token.kind == "identifier"}))


def resolve_include(including: str, target: str, paths: frozenset[str], by_name: dict[str, tuple[str, ...]] | None = None) -> str | None:
    """
        Project file an include names (plan 24, section 5.7): relative to the including file, then the unique project
        file whose path ends with the include text; several candidates or none: unresolved (external).

        Parameters
        ----------
        including : str
            Relative POSIX path of the including file.
        target : str
            Include text without delimiters.
        paths : frozenset[str]
            Relative POSIX paths of the C++ files of the project.
        by_name : dict[str, tuple[str, ...]] | None
            `paths_by_name(paths)`, when already computed.

        Returns
        ----------
        str | None
            The included path, or None.
    """
    if not target:
        return None
    relative: str = posixpath.normpath(posixpath.join(posixpath.dirname(including), target))
    if relative in paths:
        return relative
    named: tuple[str, ...] = (by_name if by_name is not None else paths_by_name(paths)).get(posixpath.basename(target), ())
    candidates: list[str] = [path for path in named if path == target or path.endswith("/" + target)]
    return candidates[0] if len(candidates) == 1 else None



def paths_by_name(paths: frozenset[str]) -> dict[str, tuple[str, ...]]:
    """
        Project paths by file name, for the suffix search of `resolve_include`.

        Parameters
        ----------
        paths : frozenset[str]
            Relative POSIX paths.

        Returns
        ----------
        dict[str, tuple[str, ...]]
            Sorted paths by base name.
    """
    table: dict[str, list[str]] = {}
    for path in sorted(paths):
        table.setdefault(posixpath.basename(path), []).append(path)
    return {name: tuple(items) for name, items in table.items()}


def build_index(facts: Mapping[str, Any]) -> LanguageIndex:
    """
        Cross-file index of the C++ files (the `link` hook).

        Parameters
        ----------
        facts : Mapping[str, Any]
            Facts by path (CppFacts, their dict form, or None).

        Returns
        ----------
        LanguageIndex
            Data: `classes` (qualified name -> paths), `classes_by_name` (simple name -> qualified names), `members`
            (class simple name -> (path, function, role) defined out of class), `includes` (path -> resolved paths, None
            for external ones), `files_by_stem` (stem -> paths), `digests` (path -> facts digest).
    """
    files: dict[str, CppFacts] = {}
    for path in sorted(facts):
        value: Any = facts[path]
        if isinstance(value, CppFacts):
            files[path] = value
        elif isinstance(value, Mapping):
            files[path] = CppFacts.from_dict(value)
    paths: frozenset[str] = frozenset(files)
    names_table: dict[str, tuple[str, ...]] = paths_by_name(paths)
    classes: dict[str, list[str]] = {}
    by_name: dict[str, list[str]] = {}
    members: dict[str, list[tuple[str, str, str]]] = {}
    includes: dict[str, tuple[str | None, ...]] = {}
    stems: dict[str, list[str]] = {}
    digests: dict[str, str] = {}
    for path, item in files.items():
        for entry in item.classes:
            classes.setdefault(entry["qualified_name"], []).append(path)
            names: list[str] = by_name.setdefault(entry["name"], [])
            if entry["qualified_name"] not in names:
                names.append(entry["qualified_name"])
        for function in item.functions:
            if function["member_of"] and function["defined"]:
                owner: str = function["member_of"].split("<")[0].split("::")[-1]
                members.setdefault(owner, []).append((path, function["qualified_name"], function["role"]))
        includes[path] = tuple(resolve_include(path, entry["target"], paths, names_table) for entry in item.includes)
        stem: str = posixpath.splitext(posixpath.basename(path))[0]
        stems.setdefault(stem, []).append(path)
        digests[path] = item.digest()
    return LanguageIndex(MappingProxyType({
        "classes": MappingProxyType({key: tuple(value) for key, value in classes.items()}),
        "classes_by_name": MappingProxyType({key: tuple(value) for key, value in by_name.items()}),
        "members": MappingProxyType({key: tuple(value) for key, value in members.items()}),
        "includes": MappingProxyType(includes),
        "files_by_stem": MappingProxyType({key: tuple(value) for key, value in stems.items()}),
        "digests": MappingProxyType(digests),
        "facts": MappingProxyType(files),
    }))


def transitive_includes(index: LanguageIndex, path: str) -> list[str]:
    """
        Project files a file includes, directly or not, in breadth-first order (the file itself excluded).

        Parameters
        ----------
        index : LanguageIndex
            The C++ index.
        path : str
            Relative POSIX path.

        Returns
        ----------
        list[str]
            The included paths.
    """
    graph: Mapping[str, tuple[str | None, ...]] = index.data.get("includes", {})
    seen: list[str] = []
    queue: list[str] = [path]
    while queue:
        current: str = queue.pop(0)
        for target in graph.get(current, ()):
            if target is not None and target != path and target not in seen:
                seen.append(target)
                queue.append(target)
    return seen
