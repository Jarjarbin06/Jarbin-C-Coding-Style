"""
    Parser of the TypeScript type syntax (plan 27, section 5.3, row "Types"): unions and intersections (with leading
    `|` and `&`), arrays, tuples (labels, optional and rest elements), function and constructor types (`abstract new`),
    type literals and their members, mapped types (`as`, `+`/`-` modifiers), conditional types with
    `infer X extends Y`, indexed access, `keyof`, `typeof` queries, `unique symbol`, template literal types,
    `import("x").T`, type predicates, `this` types (`this_type`), literal and parenthesised types, type parameters and arguments.

    `TypeParser` is a mixin of `jccs_typescript.parser.Parser`: it uses the token cursor, the node helpers and the
    error recovery of the parser. In a type, `>` is never joined with what follows (TS-06).
"""
from typing import Any

from jccs_typescript.constants import KEYWORD_TYPES, PARAMETER_MODIFIERS, RECOVER_MEMBER
from jccs_typescript.errors import ParseFailure
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode


__all__ = ["TypeParser"]


# Words that start a type operator when a type follows them.
TYPE_OPERATORS: frozenset[str] = frozenset({"keyof", "unique", "readonly"})

# Punctuators after an operator word that make it a type name rather than an operator (`keyof]`, `readonly,`).
NOT_AFTER_TYPE_OPERATOR: frozenset[str] = frozenset({",", ")", "]", ">", "=", ";", "|", "&", "}", ":", "?", "."})


class TypeParser:
    """
        Type syntax of the parser (mixin of `Parser`; every method reads and moves its token cursor).
    """

    tok: TsToken
    prev: TsToken | None
    nl: bool
    no_conditional: bool
    depth: int
    eof: TsToken
    stream: Any

    def parse_type(self) -> TsNode:
        """
            A type: function and constructor types, unions, intersections and conditional types (`extends` is a
            conditional only where conditional types are allowed, so that `infer X extends Y` reads its constraint).

            Returns
            ----------
            TsNode
                The type node.

            Raises
            ----------
            ParseFailure
                No type starts here.
        """
        self.enter()
        first: TsToken = self.tok
        result: TsNode
        if self.function_type_follows():
            result = self.parse_function_type()
        else:
            result = self.parse_union_type()
            if not self.no_conditional and self.tok.kind == "keyword" and self.tok.text == "extends" and not self.nl:
                self.advance()
                saved: bool = self.no_conditional
                self.no_conditional = True
                extends: TsNode = self.parse_type()
                self.no_conditional = saved
                self.expect("?")
                true_type: TsNode = self.parse_type_allowing_conditional()
                self.expect(":")
                false_type: TsNode = self.parse_type_allowing_conditional()
                result = self.node("conditional_type", first, (result, extends, true_type, false_type),
                                   {"check": result, "extends": extends, "true_type": true_type, "false_type": false_type})
        self.depth -= 1
        return result

    def parse_type_allowing_conditional(self) -> TsNode:
        """
            A type in a position that allows conditional types again (inside brackets, branches, arguments).

            Returns
            ----------
            TsNode
                The type node.
        """
        saved: bool = self.no_conditional
        self.no_conditional = False
        try:
            return self.parse_type()
        finally:
            self.no_conditional = saved

    def function_type_follows(self) -> bool:
        """
            Whether a function or constructor type starts here: `<`, `new`, `abstract new`, or a `(` that starts a
            parameter list (`()`, `(...`, `(a:`, `(a,`, `(a?`, `(a=`, `(a) =>`).

            Returns
            ----------
            bool
                True for a function or constructor type.
        """
        token: TsToken = self.tok
        if token.kind == "punctuator":
            if token.text in ("<", "<<"):
                return True
            if token.text != "(":
                return False
            return self.parameter_list_follows()
        if token.kind == "keyword" and token.text == "new":
            return True
        return token.kind == "identifier" and token.text == "abstract" and self.peek().text == "new"

    def parameter_list_follows(self) -> bool:
        """
            Whether the current `(` opens the parameter list of a function type (TypeScript's
            `isUnambiguouslyStartOfFunctionType`).

            Returns
            ----------
            bool
                True for a parameter list.
        """
        second: TsToken = self.peek()
        if second.text in (")", "...") and second.kind == "punctuator":
            return True
        distance: int = self.skip_parameter_start(1)
        if distance < 0:
            return False
        token: TsToken = self.peek(distance)
        if token.kind == "punctuator" and token.text in (":", ",", "?", "="):
            return True
        return token.kind == "punctuator" and token.text == ")" and self.peek(distance + 1).text == "=>"

    def skip_parameter_start(self, distance: int) -> int:
        """
            Skip, by lookahead, the start of a parameter: modifiers, then a name, `this`, or a balanced binding pattern.

            Parameters
            ----------
            distance : int
                Distance of the first token of the parameter.

            Returns
            ----------
            int
                Distance of the token after it, or -1 when no parameter starts there.
        """
        token: TsToken = self.peek(distance)
        while token.kind == "identifier" and token.text in PARAMETER_MODIFIERS and self.peek(distance + 1).kind == "identifier":
            distance += 1
            token = self.peek(distance)
        if token.kind == "identifier" or (token.kind == "keyword" and token.text == "this"):
            return distance + 1
        if token.kind != "punctuator" or token.text not in ("[", "{"):
            return -1
        level: int = 0
        while True:
            token = self.peek(distance)
            if token is self.eof:
                return -1
            if token.kind == "punctuator":
                if token.text in ("[", "{", "("):
                    level += 1
                elif token.text in ("]", "}", ")"):
                    level -= 1
                    if level == 0:
                        return distance + 1
            distance += 1

    def parse_function_type(self) -> TsNode:
        """
            `<T>(a: A) => R`, `new (a: A) => R` or `abstract new () => R`.

            Returns
            ----------
            TsNode
                The `function_type` or `constructor_type` node.
        """
        first: TsToken = self.tok
        abstract: bool = False
        constructor: bool = False
        if self.tok.kind == "identifier" and self.tok.text == "abstract":
            self.contextual("abstract")
            abstract = True
        if self.tok.kind == "keyword" and self.tok.text == "new":
            self.advance()
            constructor = True
        saved: bool = self.no_conditional
        self.no_conditional = False
        type_parameters: list[TsNode] = self.parse_type_parameters() if self.tok.text in ("<", "<<") else []
        parameters: list[TsNode] = self.parse_parameters()
        self.no_conditional = saved
        self.expect("=>")
        returned: TsNode = self.parse_return_type()
        return self.node("constructor_type" if constructor else "function_type", first, (*type_parameters, *parameters, returned),
                         {"abstract": abstract, "type_parameters": tuple(type_parameters), "parameters": tuple(parameters), "return_type": returned})

    def parse_return_type(self) -> TsNode:
        """
            A return type, type predicates included: `x is T`, `this is T`, `asserts x`, `asserts x is T`,
            `asserts this`.

            Returns
            ----------
            TsNode
                The `type_predicate` node or the type.
        """
        token: TsToken = self.tok
        following: TsToken = self.peek()
        subject_kind: bool = token.kind == "identifier" or (token.kind == "keyword" and token.text == "this")
        if subject_kind and following.kind == "identifier" and following.text == "is" and not self.peek_nl():
            self.advance()
            self.contextual("is")
            checked: TsNode = self.parse_type()
            return self.node("type_predicate", token, (checked,), {"asserts": False, "parameter": token.text, "type": checked})
        if (token.kind == "identifier" and token.text == "asserts" and not self.peek_nl()
                and (following.kind == "identifier" or (following.kind == "keyword" and following.text == "this"))):
            self.contextual("asserts")
            subject: TsToken = self.advance()
            checked_type: TsNode | None = None
            if self.tok.kind == "identifier" and self.tok.text == "is" and not self.nl:
                self.contextual("is")
                checked_type = self.parse_type()
            return self.node("type_predicate", token, (checked_type,), {"asserts": True, "parameter": subject.text, "type": checked_type})
        return self.parse_type()

    def parse_union_type(self) -> TsNode:
        """
            A union `A | B` (a leading `|` allowed), or an intersection.

            Returns
            ----------
            TsNode
                The `union_type` node or the single member.
        """
        first: TsToken = self.tok
        leading: bool = self.optional("|") is not None
        members: list[TsNode] = [self.parse_intersection_type()]
        while self.tok.kind == "punctuator" and self.tok.text == "|":
            self.advance()
            members.append(self.parse_intersection_type())
        if len(members) == 1 and not leading:
            return members[0]
        return self.node("union_type", first, members, {"leading": leading})

    def parse_intersection_type(self) -> TsNode:
        """
            An intersection `A & B` (a leading `&` allowed), or a type operator.

            Returns
            ----------
            TsNode
                The `intersection_type` node or the single member.
        """
        first: TsToken = self.tok
        leading: bool = self.optional("&") is not None
        members: list[TsNode] = [self.parse_type_operator()]
        while self.tok.kind == "punctuator" and self.tok.text == "&":
            self.advance()
            members.append(self.parse_type_operator())
        if len(members) == 1 and not leading:
            return members[0]
        return self.node("intersection_type", first, members, {"leading": leading})

    def parse_type_operator(self) -> TsNode:
        """
            `keyof T`, `unique symbol`, `readonly T[]`, `infer X extends C`, or a postfix type. Nested operators are
            read in a loop.

            Returns
            ----------
            TsNode
                The node.
        """
        operators: list[TsToken] = []
        while self.tok.kind == "identifier" and self.tok.text in TYPE_OPERATORS:
            following: TsToken = self.peek()
            if following is self.eof or (following.kind == "punctuator" and following.text in NOT_AFTER_TYPE_OPERATOR):
                break
            self.tok.keyword = self.tok.text
            operators.append(self.advance())
        result: TsNode
        if self.tok.kind == "identifier" and self.tok.text == "infer" and self.peek().kind == "identifier":
            result = self.parse_infer_type()
        else:
            result = self.parse_postfix_type()
        last: TsToken | None = self.prev
        for operator in reversed(operators):
            result = TsNode("type_operator", operator, last, (result,), {"operator": operator.text, "type": result})
        return result

    def parse_infer_type(self) -> TsNode:
        """
            `infer X` with an optional `extends C` constraint, kept when conditional types are not allowed here or
            when no `?` follows (TypeScript's `tryParseConstraintOfInferType`).

            Returns
            ----------
            TsNode
                The `infer_type` node (field `name`; children: the `identifier` of the name, then the constraint).
        """
        first: TsToken = self.contextual("infer")
        name: TsToken = self.advance()
        constraint: TsNode | None = None
        if self.tok.kind == "keyword" and self.tok.text == "extends":
            state: tuple[Any, ...] = self.mark()
            self.advance()
            saved: bool = self.no_conditional
            self.no_conditional = True
            try:
                constraint = self.parse_type()
            except ParseFailure:
                constraint = None
            self.no_conditional = saved
            if constraint is None or (not saved and self.tok.kind == "punctuator" and self.tok.text == "?"):
                self.reset(state)
                constraint = None
        return self.node("infer_type", first, (TsNode("identifier", name, name), constraint), {"name": name.text, "constraint": constraint})

    def parse_postfix_type(self) -> TsNode:
        """
            Array types `T[]` and indexed access types `T[K]` (no line break before `[`).

            Returns
            ----------
            TsNode
                The node.
        """
        result: TsNode = self.parse_primary_type()
        while self.tok.kind == "punctuator" and self.tok.text == "[" and not self.nl:
            self.advance()
            if self.tok.kind == "punctuator" and self.tok.text == "]":
                self.advance()
                result = TsNode("array_type", result.first, self.prev, (result,), {"element": result})
            else:
                index: TsNode = self.parse_type_allowing_conditional()
                self.expect("]")
                result = TsNode("indexed_access_type", result.first, self.prev, (result, index), {"object": result, "index": index})
        return result

    def parse_primary_type(self) -> TsNode:
        """
            A primary type: keyword types, `this` (kind `this_type`), literal types, template literal types, type references, `typeof`
            queries, `import()` types, parenthesised types, tuples, type literals and mapped types.

            Returns
            ----------
            TsNode
                The node.

            Raises
            ----------
            ParseFailure
                No type starts here.
        """
        token: TsToken = self.tok
        kind: str = token.kind
        text: str = token.text
        if kind == "identifier":
            if text in KEYWORD_TYPES and self.peek().text != ".":
                token.keyword = text
                self.advance()
                return TsNode("keyword_type", token, token, (), {"keyword": text})
            return self.parse_type_reference()
        if kind == "keyword":
            if text in ("void", "null"):
                self.advance()
                return TsNode("keyword_type", token, token, (), {"keyword": text})
            if text == "this":
                self.advance()
                return TsNode("this_type", token, token)
            if text in ("true", "false"):
                self.advance()
                return TsNode("literal_type", token, token, (), {"value": text == "true"})
            if text == "typeof":
                return self.parse_type_query()
            if text == "import":
                return self.parse_import_type()
            raise ParseFailure(f"type expected, found {text!r}")
        if kind in ("string", "number", "bigint", "template_string"):
            self.advance()
            return TsNode("literal_type", token, token, (), {"value": token.value})
        if kind == "template_head":
            return self.parse_template_literal_type()
        if kind == "punctuator":
            if text == "-" and self.peek().kind in ("number", "bigint"):
                self.advance()
                number: TsToken = self.advance()
                value: Any = number.value
                return self.node("literal_type", token, (), {"value": -value if isinstance(value, int | float) else None})
            if text == "(":
                self.advance()
                inner: TsNode = self.parse_type_allowing_conditional()
                self.expect(")")
                return self.node("parenthesized_type", token, (inner,), {"type": inner})
            if text == "[":
                return self.parse_tuple_type()
            if text == "{":
                return self.parse_mapped_type() if self.mapped_type_follows() else self.parse_type_literal()
        raise ParseFailure(f"type expected, found {text or 'the end of the file'!r}")

    def parse_type_reference(self) -> TsNode:
        """
            A type reference: a dotted name with optional type arguments (no line break before `<`).

            Returns
            ----------
            TsNode
                The `type_reference` node (field `name`: the dotted name; children: one `identifier` per part of the
                name, then the type arguments).
        """
        first: TsToken = self.tok
        parts: list[TsToken] = [self.entity_part()]
        while self.tok.kind == "punctuator" and self.tok.text == ".":
            self.advance()
            parts.append(self.entity_part())
        arguments: list[TsNode] = []
        if self.tok.kind == "punctuator" and self.tok.text in ("<", "<<") and not self.nl:
            arguments = self.parse_type_arguments()
        names: list[TsNode] = [TsNode("identifier", part, part) for part in parts]
        return self.node("type_reference", first, (*names, *arguments),
                         {"name": ".".join(part.name or part.text for part in parts), "type_arguments": tuple(arguments)})

    def entity_part(self) -> TsToken:
        """
            One part of a dotted type name (an identifier or a keyword).

            Returns
            ----------
            TsToken
                Its token.

            Raises
            ----------
            ParseFailure
                No name.
        """
        token: TsToken = self.tok
        if token.kind not in ("identifier", "keyword", "private_name"):
            raise ParseFailure(f"type name expected, found {token.text or 'the end of the file'!r}")
        self.advance()
        return token

    def parse_type_query(self) -> TsNode:
        """
            `typeof x.y` (with type arguments) or `typeof import("m")`.

            Returns
            ----------
            TsNode
                The `type_query` node.
        """
        first: TsToken = self.advance()
        if self.tok.kind == "keyword" and self.tok.text == "import":
            target: TsNode = self.parse_import_type()
            return self.node("type_query", first, (target,), {"name": None, "type_arguments": ()})
        part: TsToken = self.entity_part()
        names: list[str] = [part.name or part.text]
        while self.tok.kind == "punctuator" and self.tok.text == ".":
            self.advance()
            part = self.entity_part()
            names.append(part.name or part.text)
        arguments: list[TsNode] = []
        if self.tok.kind == "punctuator" and self.tok.text in ("<", "<<") and not self.nl:
            arguments = self.parse_type_arguments()
        return self.node("type_query", first, arguments, {"name": ".".join(names), "type_arguments": tuple(arguments)})

    def parse_import_type(self) -> TsNode:
        """
            `import("m")`, `import("m", { with: { ... } })`, then an optional qualified name and type arguments.

            Returns
            ----------
            TsNode
                The `import_type` node (fields `module`, `qualifier`).
        """
        first: TsToken = self.advance()
        self.expect("(")
        specifier: TsToken = self.tok
        if specifier.kind != "string":
            raise ParseFailure("module specifier expected in an import type")
        self.advance()
        children: list[TsNode] = [TsNode("string", specifier, specifier)]
        if self.optional(",") is not None and not (self.tok.kind == "punctuator" and self.tok.text == ")"):
            children.append(self.parse_assignment())
            self.optional(",")
        self.expect(")")
        names: list[str] = []
        while self.tok.kind == "punctuator" and self.tok.text == ".":
            self.advance()
            part: TsToken = self.entity_part()
            names.append(part.name or part.text)
        arguments: list[TsNode] = []
        if self.tok.kind == "punctuator" and self.tok.text in ("<", "<<") and not self.nl:
            arguments = self.parse_type_arguments()
        children.extend(arguments)
        return self.node("import_type", first, children, {"module": specifier.value, "qualifier": ".".join(names) or None,
                                                          "type_arguments": tuple(arguments)})

    def parse_template_literal_type(self) -> TsNode:
        """
            A template literal type `` `a${T}b` ``; each `}` is rescanned as the continuation of the template.

            Returns
            ----------
            TsNode
                The `template_literal_type` node, its types as children.
        """
        first: TsToken = self.advance()
        parts: list[TsToken] = [first]
        types: list[TsNode] = []
        while True:
            types.append(self.parse_type_allowing_conditional())
            token: TsToken = self.tok
            if token.kind == "punctuator" and token.text == "}":
                token = self.rescan(self.stream.rescan_template)
            if token.kind == "template_middle":
                parts.append(self.advance())
                continue
            if token.kind == "template_tail":
                parts.append(self.advance())
                break
            raise ParseFailure("'}' expected in a template literal type")
        return self.node("template_literal_type", first, types, {"parts": tuple(parts)})

    def parse_tuple_type(self) -> TsNode:
        """
            A tuple `[A, b?: B, ...C[]]`: each element type gets the fields `label`, `optional` and `rest` when it
            has them.

            Returns
            ----------
            TsNode
                The `tuple_type` node.
        """
        first: TsToken = self.advance()
        saved: bool = self.no_conditional
        self.no_conditional = False
        elements: list[TsNode] = []
        while not (self.tok.kind == "punctuator" and self.tok.text == "]"):
            rest: bool = self.optional("...") is not None
            label: str | None = None
            optional: bool = False
            following: TsToken = self.peek()
            if self.tok.kind in ("identifier", "keyword") and (following.text == ":" or (following.text == "?" and self.peek(2).text == ":")):
                label = self.advance().text
                optional = self.optional("?") is not None
                self.expect(":")
            element: TsNode = self.parse_type()
            if label is None and self.tok.kind == "punctuator" and self.tok.text == "?":
                self.advance()
                optional = True
            if label is not None or optional or rest:
                element.set("label", label)
                element.set("optional", optional)
                element.set("rest", rest)
            elements.append(element)
            if self.optional(",") is None:
                break
        self.no_conditional = saved
        self.expect("]")
        return self.node("tuple_type", first, elements)

    def mapped_type_follows(self) -> bool:
        """
            Whether the current `{` starts a mapped type: `{ [K in T]`, `{ readonly [K in T]`, `{ +readonly [`,
            `{ -readonly [`.

            Returns
            ----------
            bool
                True for a mapped type.
        """
        distance: int = 1
        token: TsToken = self.peek(distance)
        if token.kind == "punctuator" and token.text in ("+", "-"):
            return self.peek(2).text == "readonly"
        if token.kind == "identifier" and token.text == "readonly":
            distance += 1
            token = self.peek(distance)
        return (token.kind == "punctuator" and token.text == "[" and self.peek(distance + 1).kind in ("identifier", "keyword")
                and self.peek(distance + 2).text == "in" and self.peek(distance + 2).kind == "keyword")

    def parse_mapped_type(self) -> TsNode:
        """
            `{ readonly [K in T as N]?: V }` with `+` / `-` modifiers.

            Returns
            ----------
            TsNode
                The `mapped_type` node (fields `name`, `readonly`, `optional`: "", `+`, `-` or `true`; children: the
                `identifier` of the key name, the constraint, the `as` type and the value type).
        """
        first: TsToken = self.advance()
        readonly: str = ""
        if self.tok.kind == "punctuator" and self.tok.text in ("+", "-"):
            readonly = self.advance().text
            self.contextual("readonly")
        elif self.tok.kind == "identifier" and self.tok.text == "readonly":
            self.contextual("readonly")
            readonly = "true"
        self.expect("[")
        name: TsToken = self.advance()
        self.expect("in")
        saved: bool = self.no_conditional
        self.no_conditional = False
        constraint: TsNode = self.parse_type()
        renamed: TsNode | None = None
        if self.tok.kind == "identifier" and self.tok.text == "as":
            self.contextual("as")
            renamed = self.parse_type()
        self.expect("]")
        optional: str = ""
        if self.tok.kind == "punctuator" and self.tok.text in ("+", "-"):
            optional = self.advance().text
            self.expect("?")
        elif self.tok.kind == "punctuator" and self.tok.text == "?":
            self.advance()
            optional = "true"
        value: TsNode | None = None
        if self.optional(":") is not None:
            value = self.parse_type()
        self.no_conditional = saved
        if not self.optional(";"):
            self.optional(",")
        self.expect("}")
        return self.node("mapped_type", first, (TsNode("identifier", name, name), constraint, renamed, value),
                         {"name": name.text, "readonly": readonly, "optional": optional, "constraint": constraint, "as": renamed, "type": value})

    def parse_type_literal(self) -> TsNode:
        """
            A type literal `{ members }`.

            Returns
            ----------
            TsNode
                The `type_literal` node.
        """
        first: TsToken = self.tok
        members: list[TsNode] = self.parse_type_members()
        return self.node("type_literal", first, members, {"members": tuple(members)})

    def parse_type_members(self) -> list[TsNode]:
        """
            The `{ ... }` members of an interface or a type literal; a member the grammar cannot parse becomes an
            `error` node.

            Returns
            ----------
            list[TsNode]
                The member nodes.
        """
        self.enter()
        opening: TsToken = self.expect("{")
        saved: bool = self.no_conditional
        self.no_conditional = False
        members: list[TsNode] = []
        while not (self.tok.kind == "punctuator" and self.tok.text == "}") and self.tok is not self.eof:
            members.append(self.guarded(self.parse_type_member, RECOVER_MEMBER))
        self.no_conditional = saved
        if self.tok is self.eof:
            members.insert(0, TsNode("error", opening, opening, (), {"reason": "'{' is never closed"}))
        else:
            self.advance()
        self.depth -= 1
        return members

    def parse_type_member(self) -> TsNode:
        """
            One member of an interface or a type literal: call and construct signatures, index signatures, get and
            set accessors, method and property signatures, each with its separator (field `terminator`: `explicit`,
            `comma`, `asi_newline`, `asi_brace`).

            Returns
            ----------
            TsNode
                The member node.
        """
        first: TsToken = self.tok
        fields: dict[str, Any] = {"readonly": False, "optional": False}
        if first.kind == "punctuator" and first.text in ("(", "<", "<<"):
            type_parameters, parameters, returned = self.parse_signature()
            fields.update({"type_parameters": tuple(type_parameters), "parameters": tuple(parameters), "return_type": returned})
            self.terminate_member(fields)
            return self.node("call_signature", first, (*type_parameters, *parameters, returned), fields)
        if first.kind == "keyword" and first.text == "new" and self.peek().text in ("(", "<"):
            self.advance()
            type_parameters, parameters, returned = self.parse_signature()
            fields.update({"type_parameters": tuple(type_parameters), "parameters": tuple(parameters), "return_type": returned})
            self.terminate_member(fields)
            return self.node("construct_signature", first, (*type_parameters, *parameters, returned), fields)
        if first.kind == "identifier" and first.text == "readonly" and self.modifier_follows():
            self.contextual("readonly")
            fields["readonly"] = True
        if self.tok.kind == "punctuator" and self.tok.text == "[" and self.index_signature_follows():
            return self.parse_index_signature(first, [], fields)
        accessor_kind: str = ""
        if self.tok.kind == "identifier" and self.tok.text in ("get", "set") and self.modifier_follows():
            accessor_kind = self.tok.text
            self.contextual(accessor_kind)
        name, info = self.parse_property_name()
        fields.update(info)
        if self.tok.kind == "punctuator" and self.tok.text == "?":
            self.advance()
            fields["optional"] = True
        if accessor_kind or (self.tok.kind == "punctuator" and self.tok.text in ("(", "<", "<<")):
            type_parameters, parameters, returned = self.parse_signature()
            fields.update({"type_parameters": tuple(type_parameters), "parameters": tuple(parameters), "return_type": returned, "body": None})
            self.terminate_member(fields)
            if accessor_kind:
                fields["kind"] = accessor_kind
                return self.node("accessor", first, (name, *type_parameters, *parameters, returned), fields)
            return self.node("method_signature", first, (name, *type_parameters, *parameters, returned), fields)
        annotation: TsNode | None = None
        if self.optional(":") is not None:
            annotation = self.parse_type()
        fields["type"] = annotation
        self.terminate_member(fields)
        return self.node("property_signature", first, (name, annotation), fields)

    def parse_type_parameters(self) -> list[TsNode]:
        """
            `<const T extends C = D, in out U>` (a `<<` is split first).

            Returns
            ----------
            list[TsNode]
                The `type_parameter` nodes (fields `name`, `const`, `in`, `out`, `constraint`, `default`, `has_constraint`; children:
                the `identifier` of the name, the constraint and the default).
        """
        self.rescan(self.stream.rescan_less)
        self.expect("<")
        saved: bool = self.no_conditional
        self.no_conditional = False
        parameters: list[TsNode] = []
        while not (self.tok.kind == "punctuator" and self.tok.text == ">"):
            first: TsToken = self.tok
            modifiers: set[str] = set()
            while self.tok.text in ("const", "in", "out") and self.tok.kind in ("identifier", "keyword") and self.peek().kind in ("identifier", "keyword") \
                    and self.peek().text not in ("extends",):
                if self.tok.kind == "identifier":
                    self.tok.keyword = self.tok.text
                modifiers.add(self.advance().text)
            name: TsToken = self.name_token()
            constraint: TsNode | None = None
            default: TsNode | None = None
            if self.tok.kind == "keyword" and self.tok.text == "extends":
                self.advance()
                constraint = self.parse_type()
            if self.optional("=") is not None:
                default = self.parse_type()
            parameters.append(self.node("type_parameter", first, (TsNode("identifier", name, name), constraint, default),
                                        {"name": name.text, "const": "const" in modifiers, "in": "in" in modifiers, "out": "out" in modifiers,
                                         "constraint": constraint, "default": default, "has_constraint": constraint is not None}))
            if self.optional(",") is None:
                break
        self.no_conditional = saved
        self.expect(">")
        return parameters

    def parse_type_arguments(self) -> list[TsNode]:
        """
            `<A, B>` (a `<<` is split first; `>` is never joined).

            Returns
            ----------
            list[TsNode]
                The type nodes.

            Raises
            ----------
            ParseFailure
                The list does not parse (in an expression, the caller backtracks).
        """
        self.rescan(self.stream.rescan_less)
        self.expect("<")
        saved: bool = self.no_conditional
        self.no_conditional = False
        arguments: list[TsNode] = [self.parse_type()]
        while self.optional(",") is not None:
            if self.tok.kind == "punctuator" and self.tok.text == ">":
                break
            arguments.append(self.parse_type())
        self.no_conditional = saved
        self.expect(">")
        return arguments
