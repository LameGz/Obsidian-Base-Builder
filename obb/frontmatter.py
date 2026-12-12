"""Read Obsidian's flat YAML properties without reserializing unrelated fields."""

import json
import re
from io import StringIO

_OPENING = re.compile(r"^\ufeff?---[ \t]*\r?\n")
_CLOSING = re.compile(r"^(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z)", re.M)
_KEY = re.compile(r"""^(?P<key>[^\s:#'"][^:]*|"[^"]+"|'[^']+'):\s*(?P<value>[^\r\n]*)""")
_ITEM = re.compile(r"^[ \t]*-[ \t]+(.*)")
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+)")
_INLINE = re.compile(r"`+")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def _split_comment(value):
    quote = None
    escaped = False
    for index, char in enumerate(value):
        if escaped:
            escaped = False
        elif quote == '"' and char == "\\":
            escaped = True
        elif quote == char:
            quote = None
        elif quote is None and char in "\"'" and (index == 0 or value[index - 1] in " [,"):
            quote = char
        elif quote is None and char == "#" and (index == 0 or value[index - 1].isspace()):
            before = value[:index].rstrip()
            return before.strip(), value[len(before):] if before else " " + value[index:]
    return value.strip(), ""


def _uncomment(value):
    return _split_comment(value)[0]


def _flow_values(value):
    parts = []
    start = 0
    quote = None
    escaped = False
    for index, char in enumerate(value):
        if escaped:
            escaped = False
        elif char == "\\" and quote == '"':
            escaped = True
        elif char == quote:
            quote = None
        elif quote is None and char in "\"'" and not value[start:index].strip():
            quote = char
        elif char == "," and quote is None:
            parts.append(_scalar(value[start:index]))
            start = index + 1
    if value[start:].strip():
        parts.append(_scalar(value[start:]))
    return parts


def _scalar(value):
    value = _uncomment(value)
    if not value or value.lower() in ("null", "~"):
        return None
    if value.lower() in ("true", "false"):
        return value.lower() == "true"
    if value.startswith('"') and value.endswith('"'):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value[1:-1]
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    if value.startswith("[") and value.endswith("]") and not value.startswith("[["):
        return _flow_values(value[1:-1])
    if _NUMBER.fullmatch(value):
        return float(value) if any(c in value.lower() for c in ".e") else int(value)
    return value


class Note:
    def __init__(self, text):
        self.text = text
        self.eol = "\r\n" if "\r\n" in text else "\n"
        opening = _OPENING.match(text)
        self.opening = opening.group(0) if opening else ""
        self.closing = ""
        self.header = ""
        self.body = text
        self.properties = {}
        self.fields = {}
        self.comments = {}
        if not opening:
            return
        closing = _CLOSING.search(text, opening.end())
        if not closing:
            return
        self.header = text[opening.end():closing.start()]
        self.closing = closing.group(0)
        self.body = text[closing.end():]
        fields = []
        offset = 0
        for line in StringIO(self.header, newline=""):
            match = _KEY.match(line.rstrip("\r\n"))
            if match:
                key = str(_scalar(match["key"].strip())) if match["key"][0] in "\"'" else match["key"].strip()
                fields.append((key, offset, offset + len(line), match["value"]))
            offset += len(line)
        for index, (key, start, line_end, initial) in enumerate(fields):
            limit = fields[index + 1][1] if index + 1 < len(fields) else len(self.header)
            end = line_end
            entries = []
            block = []
            for line in StringIO(self.header[line_end:limit], newline=""):
                item = _ITEM.match(line)
                if item:
                    entries.append(_scalar(item[1]))
                if line.startswith((" ", "\t")) or item or not line.strip():
                    block.append(line)
                    if line.strip() and not line.lstrip().startswith("#"):
                        end = line_end + sum(map(len, block))
                else:
                    break
            raw, self.comments[key] = _split_comment(initial)
            if raw.startswith(("|", ">")) and block:
                separator = " " if raw.startswith(">") else "\n"
                value = separator.join(line.strip() for line in block).strip()
            elif not raw and entries:
                value = entries
            else:
                value = _scalar(initial)
            self.properties[key] = value
            self.fields[key] = (start, end)

    def render(self, updates=None, body=None):
        updates = updates or {}
        body = self.body if body is None else body
        if not updates and body == self.body:
            return self.text
        if self.opening and not self.closing:
            raise ValueError("笔记的 YAML 属性区缺少结束分隔线")
        if not self.opening and not updates:
            return body
        header = self.header
        replacements = []
        added = []
        for key, value in updates.items():
            if key in self.properties and self.properties[key] == value:
                continue
            encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
            line = f"{key}: {encoded}{self.comments.get(key, '')}{self.eol}"
            if key in self.fields:
                replacements.append((*self.fields[key], line))
            else:
                added.append(line)
        for start, end, line in sorted(replacements, reverse=True):
            header = header[:start] + line + header[end:]
        header += "".join(added)
        opening = self.opening or "---" + self.eol
        closing = self.closing or "---" + self.eol
        if body and not closing.endswith("\n"):
            closing += self.eol
        return opening + header + closing + body


def markdown_lines(text):
    """Yield line ranges outside fenced code (including quoted fenced examples)."""
    fence = None
    fence_depth = 0
    offset = 0
    for line in StringIO(text, newline=""):
        quote = re.match(r"^(?: {0,3}>[ \t]?)+", line)
        depth = quote[0].count(">") if quote else 0
        if depth < fence_depth:
            fence = None
            fence_depth = 0
        candidate = line[quote.end():] if quote else line
        marker = _FENCE.match(candidate.rstrip("\r\n"))
        if fence is None:
            if marker and (marker[1][0] != "`" or "`" not in marker[2]):
                fence = marker[1]
                fence_depth = depth
            else:
                yield offset, line
        elif depth == fence_depth and marker and marker[1].startswith(fence) and not marker[2].strip():
            fence = None
            fence_depth = 0
        offset += len(line)


def without_inline_code(line):
    parts = []
    start = 0
    runs = list(_INLINE.finditer(line))
    index = 0
    while index < len(runs):
        opening = runs[index]
        closing = next((i for i in range(index + 1, len(runs))
                        if runs[i][0] == opening[0]), None)
        if closing is None:
            index += 1
            continue
        parts.append(line[start:opening.start()])
        start = runs[closing].end()
        index = closing + 1
    return " ".join([*parts, line[start:]])


def _block_range(body, name):
    start_tag = f"<!-- obb:{name}:start -->"
    end_tag = f"<!-- obb:{name}:end -->"
    starts = []
    ends = []
    for offset, line in markdown_lines(body):
        if line.startswith(("    ", "\t")):
            continue
        if line.strip() == start_tag:
            starts.append(offset + len(line))
        elif line.strip() == end_tag:
            ends.append(offset)
    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1 or starts[0] > ends[0]:
        raise ValueError(f"笔记中 obb:{name} 标记不完整或重复")
    return starts[0], ends[0]


def get_block(body, name):
    bounds = _block_range(body, name)
    return body[slice(*bounds)] if bounds else ""


def update_block(body, name, content, heading=None):
    bounds = _block_range(body, name)
    # A Windows editor may append CRLF annotations to an LF archive.
    # Keep the existing block's own line ending for idempotent re-imports.
    if bounds:
        eol = "\r\n" if body.endswith("\r\n", 0, bounds[0]) else "\n"
    else:
        eol = "\r\n" if "\r\n" in body else "\n"
    inner = "".join(line.rstrip("\r\n") + eol for line in StringIO(content, newline=""))
    if bounds:
        updated = body[:bounds[0]] + inner + body[bounds[1]:]
    else:
        prefix = body
        if prefix and not prefix.endswith(eol):
            prefix += eol
        if prefix and not prefix.endswith(eol * 2):
            prefix += eol
        if heading:
            prefix += heading + eol * 2
        updated = prefix + f"<!-- obb:{name}:start -->" + eol + inner + f"<!-- obb:{name}:end -->" + eol
    # An open code fence can make even an apparently well-formed new block invisible.
    located = _block_range(updated, name)
    if not located or updated[slice(*located)] != inner:
        raise ValueError(f"无法定位 obb:{name} 标记，请检查未闭合的代码围栏")
    return updated
