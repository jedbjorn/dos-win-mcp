"""Edit one key of a JSON or JSONC file and leave every other character as it was.

New in dos-win-mcp. OpenCode reads ``opencode.json`` and ``opencode.jsonc``, where a person may
keep comments and trailing commas; ``json.loads`` then ``json.dumps`` would drop both. So the text
is parsed into values that remember where they start and end, and a change replaces, inserts or
cuts only those characters. Anything this parser does not understand is an error, never a guess:
the caller leaves the file alone and shows the text to add by hand.

``//`` and ``/* */`` comments and a trailing comma are accepted, as OpenCode's own editor
(``opencode mcp add``) accepts them. A key that appears twice in one object is refused.

What separates tokens must be read exactly as OpenCode's reader (the ``jsonc-parser`` package)
reads it, or the two see different documents and an edit lands in the wrong one: white space is
a space or a tab, a line ends at a line feed or at a carriage return, alone or together, and a
digit is one of 0 to 9. A ``//`` comment ends where its line ends, so also at a lone carriage
return.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

# [0-9], not \d: \d also matches digits of other scripts, which int() would then read as a number.
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
_LITERALS = {"true": True, "false": False, "null": None}
_SPACE = " \t\r\n"
_LINE_END = re.compile(r"\r\n|\r|\n")
_DEPTH = 200


class JsoncError(ValueError):
    """The text is not JSON or JSONC this module can edit safely."""


@dataclass
class Node:
    """One value, with the half-open span of its characters."""

    start: int
    end: int
    value: Any = None
    members: list[Member] | None = None  # an object
    items: list[Node] | None = None  # an array

    def get(self, key: str) -> Node | None:
        member = self.member(key)
        return member.node if member else None

    def member(self, key: str) -> Member | None:
        return next((m for m in self.members or [] if m.key == key), None)


@dataclass
class Member:
    key: str
    start: int  # of the key's opening quote
    node: Node = field(repr=False)


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.at = 0

    def fail(self, what: str) -> JsoncError:
        line = len(_LINE_END.findall(self.text, 0, self.at)) + 1
        return JsoncError(f"{what} on line {line}")

    def skip(self) -> None:
        """Past white space and comments."""
        text, size = self.text, len(self.text)
        while self.at < size:
            char = text[self.at]
            if char in _SPACE:
                self.at += 1
            elif text.startswith("//", self.at):
                end = _LINE_END.search(text, self.at)
                self.at = size if end is None else end.start()
            elif text.startswith("/*", self.at):
                end = text.find("*/", self.at + 2)
                if end < 0:
                    raise self.fail("A comment is not closed")
                self.at = end + 2
            else:
                return

    def string(self) -> str:
        start, text = self.at, self.text
        self.at += 1
        while self.at < len(text) and text[self.at] != '"':
            if text[self.at] in "\r\n":
                break
            self.at += 2 if text[self.at] == "\\" else 1
        if self.at >= len(text) or text[self.at] != '"':
            raise self.fail("A string is not closed")
        self.at += 1
        try:
            value = json.loads(text[start : self.at])
        except ValueError:
            raise self.fail("A string is not valid JSON") from None
        return str(value)

    def value(self, depth: int = 0) -> Node:
        if depth > _DEPTH:
            raise self.fail("The values are nested too deeply")
        text, start = self.text, self.at
        char = text[start : start + 1]
        if char == "{":
            return self.object(depth)
        if char == "[":
            return self.array(depth)
        if char == '"':
            value = self.string()
            return Node(start, self.at, value)
        number = _NUMBER.match(text, start)
        if number:
            self.at = number.end()
            literal = number.group()
            return Node(start, self.at, float(literal) if any(c in literal for c in ".eE") else int(literal))
        for word, value in _LITERALS.items():
            if text.startswith(word, start):
                self.at = start + len(word)
                return Node(start, self.at, value)
        raise self.fail("A value was expected")

    def object(self, depth: int) -> Node:
        start, members, seen = self.at, [], set()
        self.at += 1
        while True:
            self.skip()
            char = self.text[self.at : self.at + 1]
            if char == "}":
                self.at += 1
                return Node(start, self.at, members=members)
            if char != '"':
                raise self.fail("A key in double quotes was expected")
            key_start = self.at
            key = self.string()
            if key in seen:
                raise self.fail(f"The key {key!r} appears twice")
            seen.add(key)
            self.skip()
            if self.text[self.at : self.at + 1] != ":":
                raise self.fail("A colon was expected")
            self.at += 1
            self.skip()
            members.append(Member(key, key_start, self.value(depth + 1)))
            self.skip()
            char = self.text[self.at : self.at + 1]
            if char == ",":
                self.at += 1
            elif char != "}":
                raise self.fail("A comma or a closing brace was expected")

    def array(self, depth: int) -> Node:
        start, items = self.at, []
        self.at += 1
        while True:
            self.skip()
            if self.text[self.at : self.at + 1] == "]":
                self.at += 1
                return Node(start, self.at, items=items)
            items.append(self.value(depth + 1))
            self.skip()
            char = self.text[self.at : self.at + 1]
            if char == ",":
                self.at += 1
            elif char != "]":
                raise self.fail("A comma or a closing bracket was expected")


def parse(text: str) -> Node | None:
    """The root value of *text*, or ``None`` when it holds no value (empty, or comments only)."""
    parser = _Parser(text)
    parser.skip()
    if parser.at >= len(text):
        return None
    root = parser.value()
    parser.skip()
    if parser.at < len(text):
        raise parser.fail("Text follows the end of the document")
    return root


def plain(node: Node | None) -> Any:
    """The value as ``json.loads`` would give it."""
    if node is None:
        return None
    if node.members is not None:
        return {member.key: plain(member.node) for member in node.members}
    if node.items is not None:
        return [plain(item) for item in node.items]
    return node.value


def loads(text: str) -> Any:
    return plain(parse(text))


# --- Layout ---------------------------------------------------------------------------------


def _eol(text: str) -> str:
    """The line ending this file uses: the first one in it, else a line feed."""
    found = _LINE_END.search(text)
    return found.group() if found else "\n"


def _line_start(text: str, at: int) -> int:
    return max(text.rfind("\n", 0, at), text.rfind("\r", 0, at)) + 1


def _indent_of(text: str, at: int) -> str:
    """The white space that starts the line holding *at*."""
    start = _line_start(text, at)
    end = start
    while end < len(text) and text[end] in " \t":
        end += 1
    return text[start:end]


def _unit(text: str, root: Node) -> str:
    """One level of indentation as this file writes it, else two spaces.

    It is how far the first member or item that starts a line stands in from the line its object
    or array starts on. Comments are not asked: the ``*`` lines of a block comment stand one space in.
    """
    queue = [root]
    while queue:
        node = queue.pop(0)
        starts = [(member.start, member.node) for member in node.members or []]
        starts += [(item.start, item) for item in node.items or []]
        outer = _indent_of(text, node.start)
        for start, child in starts:
            line = _line_start(text, start)
            inner = text[line:start]
            if line > node.start and not inner.strip(" \t") and inner.startswith(outer) and inner != outer:
                return inner[len(outer) :]
            queue.append(child)
    return "  "


def _render(value: Any, indent: str, unit: str, eol: str) -> str:
    lines = json.dumps(value, indent=unit, ensure_ascii=False).split("\n")
    return (eol + indent).join(lines)


def _after(text: str, at: int) -> int:
    """*at* moved past white space and comments."""
    parser = _Parser(text)
    parser.at = at
    parser.skip()
    return parser.at


# --- Edits ----------------------------------------------------------------------------------


def _object(node: Node | None, path: list[str]) -> Node:
    if node is None or node.members is None:
        where = ".".join(path) or "The document"
        raise JsoncError(f"{where} is not an object")
    return node


def _insert(text: str, root: Node, parent: Node, key: str, value: Any) -> str:
    """*text* with ``key: value`` added as the last member of *parent*."""
    eol, unit = _eol(text), _unit(text, root)
    close = parent.end - 1
    outer = _indent_of(text, parent.start)
    members = parent.members or []
    first = members[0].start if members else None
    if first is not None and _line_start(text, first) > parent.start:
        inner = _indent_of(text, first)
    else:
        inner = outer + unit
    comma = None
    if members:
        last_end = members[-1].node.end
        if text[_after(text, last_end) : _after(text, last_end) + 1] != ",":
            comma = last_end
    added = inner + json.dumps(key, ensure_ascii=False) + ": " + _render(value, inner, unit, eol)
    if members and comma is None:
        added += ","  # the file ends its members with a comma: so does ours
    line = _line_start(text, close)
    if line > parent.start and not text[line:close].strip(" \t"):
        # The closing brace has a line to itself: ours go above it, and nothing else moves.
        result = text[:line] + added + eol + text[line:]
    else:
        tail = close
        while tail > parent.start + 1 and text[tail - 1] in _SPACE:
            tail -= 1
        result = text[:tail] + eol + added + eol + outer + text[close:]
    if comma is not None:
        result = result[:comma] + "," + result[comma:]
    return result


def set_value(text: str, path: list[str], value: Any) -> str:
    """*text* with the value at *path* set to *value*; objects on the way are created as needed.

    An existing value is replaced where it stands. A missing one is added after its parent's last
    member. Text with no value at all becomes a new document.
    """
    root = parse(text)
    if root is None:
        if text.strip():
            raise JsoncError("The file holds comments but no value")
        nested = value
        for key in reversed(path):
            nested = {key: nested}
        return json.dumps(nested, indent=2, ensure_ascii=False) + "\n"
    node = _object(root, [])
    for depth, key in enumerate(path):
        member = node.member(key)
        if member is None:
            nested = value
            for missing in reversed(path[depth + 1 :]):
                nested = {missing: nested}
            return _insert(text, root, node, key, nested)
        if depth == len(path) - 1:
            found = member.node
            rendered = _render(value, _indent_of(text, member.start), _unit(text, root), _eol(text))
            return text[: found.start] + rendered + text[found.end :]
        node = _object(member.node, path[: depth + 1])
    raise JsoncError("An empty path cannot be set")


def _member(text: str, path: list[str]) -> Member | None:
    node, member = parse(text), None
    for key in path:
        member = node.member(key) if node is not None and node.members is not None else None
        if member is None:
            return None
        node = member.node
    return member


def source(text: str, path: list[str]) -> tuple[str, str] | None:
    """The characters the value at *path* is written in, and the white space that starts its line.

    ``None`` when there is no such value. With :func:`with_source` it moves a value to another
    text as it stands, comments and all.
    """
    member = _member(text, path)
    if member is None:
        return None
    return text[member.node.start : member.node.end], _indent_of(text, member.start)


def with_source(text: str, path: list[str], written: str, indent: str) -> str:
    """*text* with the value at *path* replaced by the characters *written*, from :func:`source`.

    Their lines are moved from *indent* to the indentation of the line they now start on and take
    this text's line ending. No line break can be inside a string, so no value changes.
    """
    member = _member(text, path)
    if member is None:
        raise JsoncError(".".join(path) + " is not there")
    eol, here = _eol(text), _indent_of(text, member.start)
    lines = _LINE_END.split(written)
    moved = [here + line[len(indent) :] if line.startswith(indent) else line for line in lines[1:]]
    return text[: member.node.start] + eol.join([lines[0], *moved]) + text[member.node.end :]


def remove(text: str, path: list[str]) -> str:
    """*text* without the member at *path*; unchanged when it is not there."""
    node = parse(text)
    for depth, key in enumerate(path[:-1]):
        node = node.get(key) if node is not None and node.members is not None else None
        if node is None:
            return text
        _object(node, path[: depth + 1])
    if node is None or node.members is None:
        return text
    members = node.members
    index = next((i for i, member in enumerate(members) if member.key == path[-1]), None)
    if index is None:
        return text
    start, end = members[index].start, members[index].node.end
    if len(members) == 1 and not (text[node.start + 1 : start] + text[end : node.end - 1]).strip(_SPACE + ","):
        return text[: node.start] + "{}" + text[node.end :]  # nothing else inside, not even a comment
    following = _after(text, end)
    if text[following : following + 1] == ",":
        if text[end:following].strip(_SPACE):
            # A comment stands between the value and its comma: the comma goes, the comment stays.
            text = text[:following] + text[following + 1 :]
        else:
            end = following + 1  # our own comma goes with us
    elif index > 0:
        # The last member: the comma that separated it from the one before goes instead.
        before = _after(text, members[index - 1].node.end)
        if text[before : before + 1] == ",":
            text = text[:before] + text[before + 1 :]
            start, end = start - 1, end - 1
    line, rest = _line_start(text, start), end
    while rest < len(text) and text[rest] in " \t":
        rest += 1
    alone = not text[line:start].strip() and (rest >= len(text) or text[rest] in "\r\n")
    if alone:
        # The member had its lines to itself: take them whole, with their line ending.
        if text.startswith("\r\n", rest):
            rest += 2
        elif rest < len(text):
            rest += 1
        return text[:line] + text[rest:]
    return text[:start] + text[rest:]


def remove_if_empty(text: str, path: list[str]) -> str:
    """*text* without the object at *path* when it has no members and no comment of its own.

    A comment inside its braces, or between its key and its opening brace, keeps it.
    """
    member = _member(text, path)
    if member is None or member.node.members is None or member.node.members:
        return text
    node = member.node
    key_end = _Parser(text)
    key_end.at = member.start
    key_end.string()
    if text[node.start + 1 : node.end - 1].strip(_SPACE) or text[key_end.at : node.start].strip(_SPACE + ":"):
        return text
    return remove(text, path)
