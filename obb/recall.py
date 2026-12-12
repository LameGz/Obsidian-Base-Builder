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
ACTIVE_ROLES = ("projects", "areas", "resources", "memory")
_INACTIVE = {"inactive", "archived", "superseded", "retired", "done", "completed", "closed",
             "cancelled", "canceled", "draft", "pending", "rejected", "in-review", "in_review"}


def is_active(props, include_sessions=False):
    status = str(props.get("status") or "").strip().casefold()
    review = str(props.get("review_status") or "").strip().casefold()
    kind = str(props.get("type") or "").strip().casefold()
    return (status not in _INACTIVE and review not in _INACTIVE and kind != "memory_candidate"
            and (include_sessions or kind != "agent_session"))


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
        if len(line) <= 190:
            candidates.append((len(query.intersection(tokens(line))), line))
            continue
        for start in range(0, len(line), 125):
            excerpt = line[start:start + 185]
            count = len(query.intersection(tokens(excerpt)))
            candidates.append((count, ("…" if start else "") + excerpt +
                               ("…" if start + 185 < len(line) else "")))
    return max(candidates, key=lambda item: item[0])[1] if candidates else fallback


def _display(value):
    return redact(str(value))[0] if value is not None else None


def _session_uid(path):
    # Resolving a backlink should not read the full text of every transcript.
    with path.open(encoding="utf-8-sig") as stream:
        header = [stream.readline()]
        if header[0].rstrip() != "---":
            return None
        for line in stream:
            header.append(line)
            if line.rstrip() in ("---", "..."):
                return Note("".join(header)).properties.get("uid")
    return None


def _refresh_links(vault, rows):
    """Resolve the top results by UID without trusting stale or ambiguous paths."""
    wanted = {row["source_session_uid"] for row in rows if row["source_session_uid"]}
    if not wanted:
        return
    links = {}
    for path in vault.notes(vault.folder("sessions")):
        uid = _session_uid(path)
        if isinstance(uid, str) and uid in wanted:
            links[uid] = None if uid in links else _display(vault.link(path))
    for row in rows:
        if row["source_session_uid"]:
            row["source_session"] = links.get(row["source_session_uid"])


def recall(vault, query, *, top=5, include_sessions=False, include_all=False, domain=None,
           canonical_only=False, scope=None):
    if canonical_only and (include_sessions or include_all):
        raise ValueError("canonical_only 不能与 include_sessions 或 include_all 同用")
    terms = set(tokens(query))
    if not terms:
        return []
    active = [vault.folder(role) for role in ACTIVE_ROLES]
    sessions = vault.folder("sessions")
    archive = vault.folder("archive")
    excluded = [vault.folder(role) for role in ("templates", "boards")]
    candidates = []
    replaced = set()
    frequencies = Counter()
    total_length = 0
    size = 0
    for path in vault.notes():
        if path == vault.root / HOME or any(path.is_relative_to(folder) for folder in excluded):
            continue
        active_path = any(path.is_relative_to(folder) for folder in active)
        if not (include_all or active_path or (include_sessions and path.is_relative_to(sessions))):
            continue
        note = Note(read_text(path))
        props = note.properties
        if canonical_only and props.get("canonical") is not True:
            continue
        if not include_all:
            if not is_active(props, include_sessions):
                continue
            # A writer can commit between reads of two separate notes. If we
            # saw its published successor, never return an earlier snapshot too.
            previous = props.get("supersedes")
            if props.get("canonical") is True and isinstance(previous, str) and previous:
                replaced.add(previous)
        if domain and domain != props.get("domain"):
            continue
        if scope is not None and scope != props.get("scope"):
            continue
        title = _display(props.get("title") or path.stem)
        tags = props.get("tags") or ""
        if isinstance(tags, list):
            tags = " ".join(_display(tag) or "" for tag in tags)
        fields = [title, _display(tags), _display(props.get("domain")), _display(props.get("subdomain"))]
        field_counts = Counter(tokens(" ".join(field for field in fields if field)))
        # Secrets can span lines. Mask the entire document before either
        # indexing it or choosing a line to return as an excerpt.
        body = redact(note.body)[0]
        counts = Counter(tokens(body))
        counts.update(field_counts)
        matches = terms.intersection(counts)
        length = sum(counts.values())
        size += 1
        total_length += length
        frequencies.update(matches)
        if matches:
            hits = {term: counts[term] for term in matches}
            status = str(props.get("status") or "").strip().casefold()
            candidates.append((path, props, title, body, status, len(matches.intersection(field_counts)),
                               hits, length))
    if not candidates or total_length == 0:
        return []
    average = total_length / size
    inverse = {term: math.log1p((size - count + 0.5) / (count + 0.5))
               for term, count in frequencies.items()}
    results = []
    for path, props, title, body, status, field_hits, counts, length in candidates:
        if isinstance(props.get("uid"), str) and props["uid"] in replaced:
            continue
        penalty = 1.5 * (0.25 + 0.75 * length / average)
        score = sum(inverse[term] * counts[term] * 2.5 / (counts[term] + penalty)
                    for term in sorted(counts))
        score *= 1 + 0.35 * field_hits / len(terms)
        canonical = props.get("canonical") is True
        if canonical:
            score *= 1.35
        if status == "superseded":
            score *= 0.25
        if path.is_relative_to(archive):
            score *= 0.4
        results.append({
            "title": title, "path": _display(vault.relative(path)), "wikilink": _display(vault.link(path)),
            "uid": _display(props.get("uid")), "status": _display(props.get("status")), "canonical": canonical,
            "scope": _display(props.get("scope")), "decision_key": _display(props.get("decision_key")),
            "source_session": _display(props.get("source_session")), "score": round(score, 6),
            "source_session_uid": _display(props.get("source_session_uid")), "_body": body,
        })
    rows = sorted(results, key=lambda item: (-item["score"], item["path"]))[:top]
    for row in rows:
        row["excerpt"] = _excerpt(row.pop("_body"), terms, row["title"])
    _refresh_links(vault, rows)
    return rows
