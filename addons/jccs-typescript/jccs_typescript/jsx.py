"""
    Parser of JSX (plan 27, section 5.3, row "JSX"; kind `typescript:tsx` only): elements, fragments, attributes,
    spread attributes, expression containers, namespaced and member tag names. The tokens of JSX come from the
    rescanning entry points of the stream: tag and attribute names (`rescan_jsx_identifier`, names with `-`), attribute
    strings without escapes (`rescan_jsx_attribute_value`) and the text between tags (`rescan_jsx_text`, whitespace
    kept in the token text).

    `JsxParser` is a mixin of `jccs_typescript.parser.Parser`: it uses the token cursor, the node helpers and the
    expression parser.
"""
from typing import Any

from jccs_typescript.errors import ParseFailure
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode


__all__ = ["JsxParser"]


class JsxParser:
    """
        JSX syntax of the parser (mixin of `Parser`; every method reads and moves its token cursor).
    """

    tok: TsToken
    prev: TsToken | None
    i: int
    depth: int
    eof: TsToken
    stream: Any

    def parse_jsx_element(self) -> TsNode:
        """
            A JSX element, self-closing element or fragment whose `<` is the current token. The tag name is field
            `name` (and `closing_name`) and one `identifier` child per part of it, in the opening tag (first children)
            and in the closing tag (last children).

            Returns
            ----------
            TsNode
                The `jsx_element`, `jsx_self_closing` or `jsx_fragment` node.

            Raises
            ----------
            ParseFailure
                The element is malformed or never closed.
        """
        self.enter()
        first: TsToken = self.advance()
        if self.tok.kind == "punctuator" and self.tok.text == ">":
            self.advance()
            children: list[TsNode] = self.parse_jsx_children()
            self.expect("<")
            self.expect("/")
            self.expect(">")
            self.depth -= 1
            return self.node("jsx_fragment", first, children)
        name, parts = self.parse_jsx_name()
        if self.tok.kind == "punctuator" and self.tok.text in ("<", "<<"):
            parts.extend(self.parse_type_arguments())
        while not (self.tok.kind == "punctuator" and self.tok.text in ("/", ">")):
            parts.append(self.parse_jsx_attribute())
        if self.tok.text == "/":
            self.advance()
            self.expect(">")
            self.depth -= 1
            return self.node("jsx_self_closing", first, parts, {"name": name})
        opening_end: TsToken = self.advance()
        children = self.parse_jsx_children()
        closing_first: TsToken = self.expect("<")
        self.expect("/")
        closing: str = ""
        closing_parts: list[TsNode] = []
        if not (self.tok.kind == "punctuator" and self.tok.text == ">"):
            closing, closing_parts = self.parse_jsx_name()
        self.expect(">")
        self.depth -= 1
        return self.node("jsx_element", first, (*parts, *children, *closing_parts),
                         {"name": name, "closing_name": closing, "opening_end": opening_end, "closing": closing_first})

    def parse_jsx_name(self) -> tuple[str, list[TsNode]]:
        """
            A tag or attribute name: an identifier (with `-`), `this`, a member chain `a.b.c` or a namespaced name
            `a:b`.

            Returns
            ----------
            tuple[str, list[TsNode]]
                The name as written and one `identifier` node per part.

            Raises
            ----------
            ParseFailure
                No name.
        """
        token: TsToken = self.rescan(self.stream.rescan_jsx_identifier)
        if token.kind not in ("identifier", "keyword"):
            raise ParseFailure("JSX tag name expected")
        self.advance()
        name: str = token.text
        parts: list[TsNode] = [TsNode("identifier", token, token)]
        if self.tok.kind == "punctuator" and self.tok.text == ":":
            self.advance()
            local: TsToken = self.rescan(self.stream.rescan_jsx_identifier)
            if local.kind != "identifier":
                raise ParseFailure("JSX name expected after ':'")
            self.advance()
            parts.append(TsNode("identifier", local, local))
            return f"{name}:{local.text}", parts
        while self.tok.kind == "punctuator" and self.tok.text == ".":
            self.advance()
            part: TsToken = self.tok
            if part.kind not in ("identifier", "keyword"):
                raise ParseFailure("JSX member name expected")
            self.advance()
            name = f"{name}.{part.text}"
            parts.append(TsNode("identifier", part, part))
        return name, parts

    def parse_jsx_attribute(self) -> TsNode:
        """
            One attribute: `{...spread}`, `name`, `name="text"`, `name={expression}` or `name=<element />`.

            Returns
            ----------
            TsNode
                The `jsx_attribute` (fields `name`, `value`) or `jsx_spread_attribute` node.

            Raises
            ----------
            ParseFailure
                A malformed attribute.
        """
        first: TsToken = self.tok
        if first.kind == "punctuator" and first.text == "{":
            self.advance()
            self.expect("...")
            argument: TsNode = self.parse_assignment()
            self.expect("}")
            return self.node("jsx_spread_attribute", first, (argument,), {"argument": argument})
        name, _ = self.parse_jsx_name()
        value: TsNode | None = None
        if self.tok.kind == "punctuator" and self.tok.text == "=":
            self.advance()
            token: TsToken = self.tok
            if token.kind == "string":
                token = self.rescan(self.stream.rescan_jsx_attribute_value)
                self.advance()
                value = TsNode("string", token, token)
            elif token.kind == "punctuator" and token.text == "{":
                value = self.parse_jsx_expression(False)
            elif token.kind == "punctuator" and token.text == "<":
                value = self.parse_jsx_element()
            else:
                raise ParseFailure("JSX attribute value expected")
        return self.node("jsx_attribute", first, (value,), {"name": name, "value": value})

    def parse_jsx_expression(self, child: bool) -> TsNode:
        """
            An expression container `{expression}`, `{...spread}` (children) or an empty `{}` / `{/* comment */}`.

            Parameters
            ----------
            child : bool
                Whether it is a child of an element (JSX text follows its `}`).

            Returns
            ----------
            TsNode
                The `jsx_expression` node (fields `expression`, `spread`).
        """
        first: TsToken = self.advance()
        spread: bool = False
        expression: TsNode | None = None
        if not (self.tok.kind == "punctuator" and self.tok.text == "}"):
            if self.tok.kind == "punctuator" and self.tok.text == "...":
                self.advance()
                spread = True
            expression = self.parse_expression()
        if not (self.tok.kind == "punctuator" and self.tok.text == "}"):
            raise ParseFailure("'}' expected in a JSX expression")
        self.advance()
        node: TsNode = self.node("jsx_expression", first, (expression,), {"expression": expression, "spread": spread})
        if child:
            self.rescan(self.stream.rescan_jsx_text)
        return node

    def parse_jsx_children(self) -> list[TsNode]:
        """
            The children of an element, after the `>` of its opening tag: JSX text, expression containers and
            elements, up to the `</` of the closing tag (not consumed).

            Returns
            ----------
            list[TsNode]
                The child nodes.

            Raises
            ----------
            ParseFailure
                The element is never closed.
        """
        children: list[TsNode] = []
        self.rescan(self.stream.rescan_jsx_text)
        while True:
            token: TsToken = self.tok
            if token is self.eof:
                raise ParseFailure("JSX element never closed")
            if token.kind == "jsx_text":
                self.advance()
                children.append(TsNode("jsx_text", token, token))
                continue
            if token.kind == "punctuator" and token.text == "{":
                children.append(self.parse_jsx_expression(True))
                continue
            if token.kind == "punctuator" and token.text == "<":
                if self.peek().text == "/" and self.peek().kind == "punctuator":
                    return children
                children.append(self.parse_jsx_element())
                self.rescan(self.stream.rescan_jsx_text)
                continue
            raise ParseFailure(f"JSX child expected, found {token.text!r}")
