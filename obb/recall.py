"""Local BM25 retrieval for mixed Chinese and English notes."""

import math
import re
import unicodedata
from collections import Counter

from .config import HOME, read_text
from .frontmatter import Note
from .redaction import redact

_HAN = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af"
_WORDS = re.compile(f"[{_HAN}]+|[a-z0-9]+(?:[-_][a-z0-9]+)*")
_ACTIVE = ("projects", "areas", "resources", "memory")
_INACTIVE = {"inactive", "archived", "superseded", "retired", "done", "completed", "closed", "cancelled"}


def tokens(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    for match in _WORDS.finditer(normalized):
        word = match[0]
        if word[0].isascii():
            yield word
            if "-" in word or "_" in word:
                yield from re.split("[-_]", word)
        else:
            yield from word
            yield from (word[index:index + 2] for index in range(len(word) - 1))


def _excerpt(body, query, fallback):
    candidates = []
    for line in body.splitlines():
        line = line.strip().lstrip("#> ").strip()
        if not line or line.startswith("<!--"):
            continue
        line = redact(line)[0]
        if len(line) <= 190:
            candidates.append((len(query.intersection(tokens(line))), line))
            continue
        for start in range(0, len(line), 125):
            excerpt = line[start:start + 185]
            count = len(query.intersection(tokens(excerpt)))
            candidates.append((count, ("…" if start else "") + excerpt +
                               ("…" if start + 185 < len(line) else "")))
    return max(candidates, key=lambda item: item[0])[1] if candidates else fallback


def recall(vault, query, *, top=5, include_sessions=False, include_all=False, domain=None):
    terms = set(tokens(query))
    if not terms:
        return []
    active = [vault.folder(role) for role in _ACTIVE]
    sessions = vault.folder("sessions")
    archive = vault.folder("archive")
    excluded = [vault.folder(role) for role in ("templates", "boards")]
    candidates = []
    frequencies = Counter()
    total_length = 0
    for path in vault.notes():
        if path == vault.root / HOME or any(path.is_relative_to(folder) for folder in excluded):
            continue
        active_path = any(path.is_relative_to(folder) for folder in active)
        if not (include_all or active_path or (include_sessions and path.is_relative_to(sessions))):
            continue
        note = Note(read_text(path))
        props = note.properties
        status = str(props.get("status") or "")
        if not include_all and status.casefold() in _INACTIVE:
            continue
        if domain and domain != props.get("domain"):
            continue
        title = str(props.get("title") or path.stem)
        tags = props.get("tags") or ""
        if isinstance(tags, list):
            tags = " ".join(map(str, tags))
        field_tokens = set(tokens(f"{title} {tags} {props.get('domain') or ''} {props.get('subdomain') or ''}"))
        counts = Counter(tokens(f"{title} {tags} {props.get('domain') or ''}\n{note.body}"))
        matches = terms.intersection(counts)
        length = sum(counts.values())
        total_length += length
        frequencies.update(matches)
        candidates.append((path, note, title, status, field_tokens, counts, length, matches))
    if not candidates or total_length == 0:
        return []
    size = len(candidates)
    average = total_length / size
    inverse = {term: math.log1p((size - count + 0.5) / (count + 0.5))
               for term, count in frequencies.items()}
    results = []
    for path, note, title, status, field_tokens, counts, length, matches in candidates:
        if not matches:
            continue
        props = note.properties
        penalty = 1.5 * (0.25 + 0.75 * length / average)
        score = sum(inverse[term] * counts[term] * 2.5 / (counts[term] + penalty)
                    for term in sorted(matches))
        score *= 1 + 0.35 * len(matches & field_tokens) / len(terms)
        canonical = props.get("canonical") is True
        if canonical:
            score *= 1.35
        if status.casefold() == "superseded":
            score *= 0.25
        if path.is_relative_to(archive):
            score *= 0.4
        results.append({
            "title": redact(title)[0], "path": vault.relative(path), "wikilink": vault.link(path),
            "uid": props.get("uid"), "status": props.get("status"), "canonical": canonical,
            "source_session": props.get("source_session"), "score": round(score, 6),
            "excerpt": _excerpt(note.body, terms, redact(title)[0]),
        })
    return sorted(results, key=lambda item: (-item["score"], item["path"]))[:top]
