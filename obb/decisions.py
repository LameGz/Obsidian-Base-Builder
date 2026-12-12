"""Conservative, local hints for changed decisions. Never infer a replacement UID."""

from collections import defaultdict
from dataclasses import dataclass
import re
import unicodedata

from .recall import ACTIVE_ROLES, is_active
from .redaction import MASK, redact

_PREFIX = re.compile(r"^(?:决定|结论|约定|偏好|decision|preference)\s*:\s*", re.I)
_VALUE = re.compile(
    r"(?P<day>(?:周|星期|礼拜)[一二三四五六日天]|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b)"
    r"|(?P<number>(?<![a-z0-9_.])\d+(?:\.\d+)*(?![a-z0-9_]))"
    r"|(?P<state>启用|禁用|开启|关闭|\b(?:enabled|disabled|true|false)\b|\b(?:on|off)$)", re.I,
)


def _first_paragraph(summary):
    return re.split(r"\r?\n[ \t]*\r?\n", summary.strip(), maxsplit=1)[0]


def _signature(props, summary):
    """Match explicit topics or short statements that differ in one value only."""
    scope = tuple(str(props.get(k) or "").strip() for k in ("scope", "domain", "subdomain"))
    text = _PREFIX.sub("", unicodedata.normalize("NFKC", _first_paragraph(summary))).rstrip("。. ")
    if not text or MASK in text:
        return None
    key = props.get("decision_key")
    if isinstance(key, str) and key.strip():
        return (scope, "key", key.strip()), text
    if len(text) > 240 or "\n" in text or props.get("kind") in ("lesson", "todo"):
        return None
    text = re.sub(r"改为|改成|调整为|变更为|更改为", "", text)
    matches = list(_VALUE.finditer(text))
    if len(matches) != 1:
        return None
    value, = matches
    before, after = text[:value.start()].strip(), text[value.end():].strip()
    if len(re.findall(r"[^\W\d_]", before + after)) < 2:
        return None
    token = value[0].casefold()
    if value.lastgroup == "day" and not token.isascii():
        token = token[-1].replace("天", "日")
    if value.lastgroup == "state":
        token = "on" if token in ("enabled", "true", "on", "启用", "开启") else "off"
    return (scope, value.lastgroup, before, after), token


@dataclass
class Decision:
    uid: str
    path: str
    summary: str
    value: str
    kept: list

    def display(self):
        return {"uid": redact(self.uid)[0], "path": redact(self.path)[0], "summary": self.summary}


class Decisions:
    """A per-scan lookup built alongside the existing vault walk."""

    def __init__(self, vault):
        self.vault = vault
        self.folders = [vault.folder(role) for role in ACTIVE_ROLES]
        self.groups = defaultdict(list)

    def add(self, path, note):
        props = note.properties
        uid = props.get("uid")
        if (props.get("canonical") is not True or not is_active(props)
                or not isinstance(uid, str) or not uid.strip()
                or not any(path.is_relative_to(folder) for folder in self.folders)):
            return
        # A promoted note starts with its title, then the published summary.
        body = re.sub(r"^#[ \t]+[^\n]*\n", "", redact(note.body)[0].lstrip(), count=1)
        summary = _first_paragraph(body)
        signature = _signature(props, summary)
        if signature:
            topic, value = signature
            kept = props.get("coexists_with")
            self.groups[topic].append(Decision(uid, self.vault.relative(path), summary, value,
                                               kept if isinstance(kept, list) else []))

    def matches(self, props, summary):
        signature = _signature(props, summary)
        if not signature:
            return []
        topic, value = signature
        return [row for row in self.groups.get(topic, ()) if row.value != value]

    def unresolved(self):
        for group in self.groups.values():
            for i, row in enumerate(group):
                for j in range(i):
                    old = group[j]
                    if (row.value != old.value and old.uid not in row.kept and row.uid not in old.kept):
                        yield row, old
                        break
