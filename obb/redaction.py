"""Mask recognizable secrets before any importer output is persisted."""

import re

MASK = "[REDACTED]"
_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)"),
    # Token alphabets are ASCII. Adjacent Han characters belong to the prose.
    re.compile(r"(?a)(?<![\w-])sk-[A-Za-z0-9_-]{12,}"),
    re.compile(r"(?a)(?<![\w-])(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{12,}"),
    re.compile(r"(?ai)(?P<scheme>\bbearer[ \t]+)[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?a)(?<!\w)AIza[A-Za-z0-9_-]{35}(?![\w-])"),
    re.compile(r"(?a)(?<!\w)(?:AKIA|ASIA)[A-Z0-9]{16}(?!\w)"),
    re.compile(
        r"""(?ix)
        (?P<label>(?a:\b(?:[\w-]*[_-])?(?:password|passwd|token|secret|api[_-]?key|access[_-]?key)\b)
        ["']?[ \t]*[:=][ \t]*)
        (?P<value>\[REDACTED\]|"(?:\\.|[^"\r\n\\])*"|'(?:\\.|[^'\r\n\\])*'|[^\s,;\])}]+)
        """
    ),
)


def redact(text):
    count = 0
    for pattern in _PATTERNS:
        if "label" not in pattern.groupindex:
            replacement = r"\g<scheme>" + MASK if "scheme" in pattern.groupindex else MASK
            text, hits = pattern.subn(replacement, text)
            count += hits
            continue

        def replace(match):
            nonlocal count
            value = match["value"]
            bare = value.strip("\"'")
            if bare == MASK or bare.lower() in {"", "null", "none", "true", "false"}:
                return match[0]
            count += 1
            wrapped = f"{value[0]}{MASK}{value[-1]}" if value[0] in "\"'" and value[-1] == value[0] else MASK
            return match["label"] + wrapped

        text = pattern.sub(replace, text)
    return text, count
