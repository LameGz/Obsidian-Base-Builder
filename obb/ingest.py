"""Normalize session exports, then archive conversation text and daily links."""

import hashlib
import json
import os
import re
from collections import defaultdict, deque
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone
from difflib import SequenceMatcher
from io import StringIO
from pathlib import Path

from .config import available_note, checked_write, read_text, slug, write_text
from .frontmatter import Note, get_block, markdown_lines, update_block
from .redaction import redact
from .scaffold import daily_template

HOSTS = ("auto", "claude", "codex", "cursor", "opencode", "specstory", "generic")
_SUFFIXES = {".json", ".jsonl", ".md", ".markdown"}
_TURN_META = re.compile(r"^<!-- obb:turn (.+) -->$", re.M)
_ROLE_HEADING = re.compile(
    r"^ {0,3}(?:#{2,6}[ \t]+|[_*]+)(User|Human|Assistant|Agent|Cursor|Codex|Claude|用户|助手)"
    r"(?:[ \t]+\([^\r\n)]*\))?(?:[:：][_*]*|[_*]+[:：]?|$)(?P<inline>[^\r\n]*)$", re.I,
)
_SESSION_ID = re.compile(r"(?i)\bsession[\s_-]*id[\s:=]+([\w.-]+)")
_LINK_BULLET = re.compile(r"^\s*[-*+]\s+\[\[([^|#\]]+)(?:[|#][^\]]*)?\]\]")
_SESSION_MARKER = re.compile(r"<!-- obb:session (.+?) -->")


def _timestamp(value):
    try:
        if isinstance(value, (float, int)):
            epoch = value / 1000 if value > 10**11 else value
            return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()
        if isinstance(value, str):
            return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()
    except (ValueError, OverflowError, OSError):
        pass
    return ""


@dataclass
class Turn:
    role: str
    text: str
    time: str = ""
    external_id: str = ""
    redactions: int = 0
    event_time: str | None = None

    def key(self):
        if self.external_id:
            return (self.role, self.external_id)
        # Preserve repeated prompts at distinct timestamps.
        return (self.role, self.text, self.time)


@dataclass
class Session:
    host: str
    session_id: str
    title: str
    day: str
    turns: list[Turn] = field(default_factory=list)
    title_redactions: int = 0
    legacy_uid: str | None = None

    @property
    def uid(self):
        return f"session:{self.host}:{self.session_id}"


def _content(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return _content(value.get("text", ""))
    if isinstance(value, list):
        return "\n".join(_content(block) for block in value if isinstance(block, str) or (
            isinstance(block, dict) and block.get("type") in ("text", "input_text", "output_text")
        ))
    return ""


def _make_turn(role, content, stamp=None, external_id=None):
    role = {
        "human": "user", "agent": "assistant", "cursor": "assistant",
        "codex": "assistant", "claude": "assistant", "用户": "user", "助手": "assistant",
    }.get(str(role).lower(), str(role).lower())
    text = _content(content).replace("\r\n", "\n").replace("\r", "\n").strip()
    if role not in ("user", "assistant") or not text:
        return None
    text, count = redact(text)
    token, masked = redact(str(external_id)) if external_id is not None else ("", 0)
    # Distinct redacted IDs must not become a single shared message identifier.
    return Turn(role, text, _timestamp(stamp), "" if masked else token, count + masked)


def _make_session(host, identifier, title, stamp, turns, path, *, namespace=False):
    legacy_uid = None
    if namespace and not identifier:
        # A stem alone collides across export directories. Do not store the local path.
        legacy_uid = f"session:{host}:{path.stem}"
        origin = os.path.normcase(str(path.resolve())).encode("utf-8")
        identifier = f"{path.stem}-{hashlib.sha256(origin).hexdigest()[:16]}"
    identifier = str(identifier or path.stem).strip()
    if redact(identifier)[1]:
        raise ValueError("检测到敏感会话标识，请先用非敏感 ID 重新导出")
    if not identifier:
        raise ValueError("会话 ID 不能为空")
    turns = [turn for turn in turns if turn is not None]
    if not turns:
        raise ValueError("没有可归档的用户或助手文本")
    fallback = datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()
    timestamps = [_timestamp(stamp), *(turn.time for turn in turns)]
    day = min((value[:10] for value in timestamps if value), default=fallback)
    title, count = redact(str(title or f"{host}-{identifier}"))
    return Session(host, identifier, " ".join(title.split()) or host, day, turns, count, legacy_uid)


def _jsonl(text):
    # JSON strings may contain U+2028, U+2029 and other Unicode line separators.
    lines = text.split("\n")
    for index, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            if index == len(lines):
                raise ValueError(f"JSONL 第 {index} 行未完成或无效，请等待文件写入结束后重试") from None
            raise ValueError(f"JSONL 第 {index} 行无效") from None
        if isinstance(record, dict):
            yield record


def _claude(records, path):
    groups = {}
    fallback_id = next((record["sessionId"] for record in records if record.get("sessionId")), path.stem)
    for record in records:
        if record.get("isSidechain") or record.get("isMeta"):
            continue
        identifier = str(record.get("sessionId") or fallback_id)
        turns, metadata = groups.setdefault(identifier, ([], {}))
        if record.get("type") == "custom-title":
            metadata["title"] = record.get("customTitle")
        role = record.get("type")
        message = record.get("message", {})
        if role in ("user", "assistant") and isinstance(message, dict):
            # Claude streams assistant content blocks as separate records with the same message.id.
            turns.append(_make_turn(role, message.get("content", record.get("content")),
                                    record.get("timestamp"), record.get("uuid")))
    return [_make_session("claude", identifier, meta.get("title"), None, turns, path)
            for identifier, (turns, meta) in groups.items() if any(turns)]


def _codex(records, path):
    meta = {}
    responses = []
    events = []
    for record in records:
        payload = record.get("payload")
        if not isinstance(payload, dict):
            continue
        kind = record.get("type")
        stamp = record.get("timestamp") or payload.get("timestamp")
        if kind == "session_meta":
            meta.update(payload)
            meta.setdefault("timestamp", stamp)
        elif kind == "response_item" and payload.get("type") == "message":
            text = _content(payload.get("content"))
            if payload.get("role") == "user" and text.startswith(("<environment_context>", "# AGENTS.md instructions")):
                continue
            turn = _make_turn(payload.get("role"), text, stamp, payload.get("id"))
            if turn:
                responses.append(turn)
        elif kind == "event_msg":
            event_type = payload.get("type")
            role = {"user_message": "user", "agent_message": "assistant"}.get(event_type)
            turn = _make_turn(role, payload.get("message"), stamp)
            if turn:
                events.append(turn)

    # The two event streams often contain the same text. Align equivalent turns
    # by occurrence so event-only turns still survive and repeated prompts remain.
    turns = _merge(responses, events, pair_streams=True)
    return [_make_session("codex", meta.get("thread_id") or meta.get("id") or meta.get("session_id"),
                          meta.get("title"), meta.get("timestamp"), turns, path)]


def _markdown(text, host, path):
    note = Note(text)
    heading = re.search(r"^#\s+(.+)$", note.body, re.M)
    title = note.properties.get("title") or (heading[1].strip() if heading else path.stem)
    identifier = note.properties.get("session_id") or note.properties.get("sessionId")
    if not identifier:
        for comment in re.findall(r"<!--(.*?)-->", note.body, re.S):
            match = _SESSION_ID.search(comment)
            if match:
                identifier = match[1]
                break
    selected = host
    if host == "auto":
        selected = "specstory" if ".specstory" in path.parts or re.search(
            r"^_\*\*User\*\*_", note.body, re.M | re.I
        ) else "generic"
    boundaries = []
    for offset, line in markdown_lines(note.body):
        match = _ROLE_HEADING.fullmatch(line.rstrip())
        if match:
            boundaries.append((offset, offset + match.start("inline"), match[1]))
    turns = []
    for index, (_, start, role) in enumerate(boundaries):
        end = boundaries[index + 1][0] if index + 1 < len(boundaries) else len(note.body)
        content = note.body[start:end].strip()
        content = re.sub(r"(?:\r?\n|\A)---[ \t]*$", "", content).strip()
        turns.append(_make_turn(role, content))
    if not boundaries:
        turns.append(_make_turn("user", note.body))
    stamp = note.properties.get("timestamp") or note.properties.get("date")
    if not stamp:
        dated = re.search(r"\b\d{4}-\d{2}-\d{2}\b", path.stem)
        stamp = dated[0] if dated else None
    return [_make_session(selected, identifier, title, stamp, turns, path, namespace=True)]


def _generic(data, host, path):
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        raise ValueError("JSON 会话须包含 messages 数组")
    selected = str(data.get("host") or "generic").lower() if host == "auto" else host
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", selected) or selected == "auto":
        raise ValueError("JSON 会话的 host 无效")
    turns = [_make_turn(item.get("role"), item.get("content"), item.get("timestamp"), item.get("id"))
             for item in data["messages"] if isinstance(item, dict)]
    return [_make_session(selected, data.get("session_id") or data.get("id"), data.get("title"),
                           data.get("timestamp") or data.get("date"), turns, path, namespace=True)]


def read_sessions(path, host):
    text = read_text(path).removeprefix("\ufeff")
    suffix = path.suffix.lower()
    if suffix in (".md", ".markdown"):
        return _markdown(text, host, path)
    if suffix == ".json":
        return _generic(json.loads(text), host, path)
    if suffix != ".jsonl":
        raise ValueError("支持 .jsonl、.json、.md 和 .markdown")

    records = list(_jsonl(text))
    selected = host
    if host == "auto":
        if any(record.get("type") in ("session_meta", "response_item", "event_msg") for record in records):
            selected = "codex"
        elif any(record.get("sessionId") or record.get("type") in ("user", "assistant") for record in records):
            selected = "claude"
        else:
            selected = "generic"
    if selected == "claude":
        return _claude(records, path)
    if selected == "codex":
        return _codex(records, path)
    return _generic({"messages": records}, selected, path)


def _match_event_copies(turns, other):
    """Upgrade event-only turns using observed response/event pairs, never time proximity."""
    paired = defaultdict(deque)
    for turn in other:
        if turn.event_time is not None:
            paired[turn.role, turn.text, turn.event_time].append(turn)
    if not paired:
        return turns
    return [paired[t.key()].popleft()
            if t.event_time is None and not t.external_id and paired.get(t.key()) else t
            for t in turns]


def _instant(turn):
    stamp = datetime.fromisoformat(turn.time)
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def _prefer(old, new):
    # Re-exports can carry a more complete copy of the same recorded turn.
    if len(new.text) > len(old.text) or (new.text == old.text and old.event_time is None
                                         and new.event_time is not None):
        return new
    return old


def _merge(current, incoming, *, pair_streams=False):
    """Align both sides in the same order. Preserve repeated prompts without IDs."""
    def key(turn):
        return (turn.role, turn.text) if pair_streams else turn.key()

    if not pair_streams:
        current, incoming = (_match_event_copies(current, incoming),
                             _match_event_copies(incoming, current))
    timed = all(t.time for t in current) and all(t.time for t in incoming)
    if timed:
        current = sorted(current, key=_instant)
        incoming = sorted(incoming, key=_instant)
    combined = []
    matcher = SequenceMatcher(None, list(map(key, current)), list(map(key, incoming)), autojunk=False)
    for op, a, b, c, d in matcher.get_opcodes():
        if op == "equal":
            for old, new in zip(current[a:b], incoming[c:d]):
                combined.append(replace(old, event_time=new.time) if pair_streams else _prefer(old, new))
        else:
            combined.extend(current[a:b])
            combined.extend(incoming[c:d])
    # Stable IDs still identify a single turn when timestamps tie or order changes.
    unique = []
    positions = {}
    for turn in combined:
        if turn.external_id:
            i = positions.setdefault(turn.key(), len(unique))
            if i < len(unique):
                unique[i] = _prefer(unique[i], turn)
                continue
        unique.append(turn)
    return sorted(unique, key=_instant) if timed else unique


def _turn_metadata(raw):
    meta = json.loads(raw)
    if not isinstance(meta, dict) or meta.get("role") not in ("user", "assistant"):
        raise ValueError("obb:turn 的角色无效")
    if not isinstance(meta.get("id", ""), str):
        raise ValueError("obb:turn 的 id 须为文本")
    count = meta.get("redactions", 0)
    if type(count) is not int or count < 0:
        raise ValueError("obb:turn 的 redactions 须为非负整数")
    for field in ("time", "event_time"):
        stamp = meta.get(field, "")
        if not isinstance(stamp, str) or (stamp and not _timestamp(stamp)):
            raise ValueError(f"obb:turn 的 {field} 须为有效时间")
    return meta


def _turns_from_block(block):
    block = block.replace("\r\n", "\n")
    boundaries = list(_TURN_META.finditer(block))
    turns = []
    for index, marker in enumerate(boundaries):
        meta = _turn_metadata(marker[1])
        end = boundaries[index + 1].start() if index + 1 < len(boundaries) else len(block)
        lines = block[marker.end():end].split("\n")
        text = "\n".join(line[2:] for line in lines if line.startswith("> "))
        text, count = redact(text)
        turns.append(Turn(meta["role"], text, meta.get("time", ""),
                          meta.get("id", ""), meta.get("redactions", 0) + count, meta.get("event_time")))
    if block.strip() and not boundaries:
        # Retain existing archive text from an earlier OBB format.
        return [Turn("assistant", block.strip())]
    return turns


def _render_turns(turns):
    sections = []
    for turn in turns:
        metadata = {"role": turn.role, "time": turn.time,
                    "id": turn.external_id, "redactions": turn.redactions}
        if turn.event_time is not None:
            metadata["event_time"] = turn.event_time
        encoded = json.dumps(metadata, ensure_ascii=False).replace(">", "\\u003e")
        quoted = "\n".join("> " + line for line in turn.text.split("\n"))
        sections.append(f"<!-- obb:turn {encoded} -->\n### {turn.role}\n\n{quoted}")
    return "\n\n".join(sections)


def _daily_links(block, link, stem, uid, known_links):
    identifier = json.dumps(uid, ensure_ascii=False).replace(">", "\\u003e")
    marker = f"<!-- obb:session {identifier} -->"
    bullet = f"- {link} {marker}"
    targets = {link[2:-2].casefold(), stem.casefold()}
    links = []
    added = False
    for raw in StringIO(block, newline=""):
        line = raw.rstrip("\r\n")
        match = _LINK_BULLET.match(line)
        marked = _SESSION_MARKER.search(line)
        if marked:
            linked_uid = json.loads(marked[1])
            if not isinstance(linked_uid, str):
                raise ValueError("日记中的 obb:session 标记须包含会话 UID")
            # A renamed archive can free a title now used by an unrelated UID.
            if linked_uid != uid and match and linked_uid in known_links:
                target = known_links[linked_uid][2:-2]
                line = line[:match.start(1)] + target + line[match.end(1):]
            same_session = linked_uid == uid
        else:
            same_session = match and match[1].casefold() in targets
        if same_session:
            if not added:
                links.append(bullet)
                added = True
        else:
            links.append(line)
    if not added:
        links.append(bullet)
    return "\n".join(links)


def _archive(vault, session, existing, dry_run, *, reserved, known_links):
    path = existing
    if path is None:
        path = available_note(vault.folder("sessions"), slug(session.title, "session"), reserved=reserved)
    snapshot = read_text(path) if existing else None
    note = Note(snapshot if existing else f"# {session.title}\n")
    if existing and note.properties.get("uid") != session.uid:
        raise ValueError(f"{path.name} 的 UID 已发生变化，请重新导入")
    block = get_block(note.body, "auto")
    turns = _merge(_turns_from_block(block), session.turns)
    day = str(note.properties.get("date") or session.day)
    day = date.fromisoformat(day).isoformat()
    title = note.properties.get("title") or session.title
    title_redactions = note.properties.get("title_redactions", session.title_redactions)
    if not isinstance(title, str):
        raise ValueError(f"{path.name} 的 title 须为文本")
    if type(title_redactions) is not int or title_redactions < 0:
        raise ValueError(f"{path.name} 的 title_redactions 须为非负整数")
    updated = note.render({
        "uid": session.uid, "type": "agent_session", "host": session.host,
        "session_id": session.session_id, "title": title, "date": day,
        "turn_count": len(turns), "title_redactions": title_redactions,
        "redacted_count": sum(turn.redactions for turn in turns) + title_redactions,
    }, update_block(note.body, "auto", _render_turns(turns)))

    daily_path = vault.path(vault.folders["daily"], day + ".md")
    daily_snapshot = read_text(daily_path) if daily_path.is_file() else None
    daily = Note(daily_snapshot if daily_snapshot is not None else daily_template(vault, day))
    link = vault.link(path)
    links = _daily_links(get_block(daily.body, "sessions"), link, path.stem, session.uid, known_links)
    daily_updated = daily.render(body=update_block(daily.body, "sessions", links, "## 会话档案"))
    changed = updated != snapshot or daily_updated != daily_snapshot
    if not dry_run:
        checked_write(path, updated, snapshot, writer=write_text)
        checked_write(daily_path, daily_updated, daily_snapshot, writer=write_text)
    return path, changed


def ingest(vault, source, host="auto", dry_run=False):
    source = Path(source).expanduser().resolve()
    if source.is_dir():
        paths = sorted(path for path in source.rglob("*") if path.is_file() and path.suffix.lower() in _SUFFIXES)
    elif source.is_file():
        paths = [source]
    else:
        raise ValueError("会话源路径不存在")
    sessions = {}
    errors = []
    for path in paths:
        if path.is_relative_to(vault.folder("sessions")):
            continue
        try:
            parsed = read_sessions(path, host)
            if not parsed:
                raise ValueError("没有可归档的用户或助手文本")
            for session in parsed:
                old = sessions.setdefault(session.uid, session)
                if old is not session:
                    old.turns = _merge(old.turns, session.turns)
                    old.day = min(old.day, session.day)
        except (ValueError, OSError) as error:
            errors.append(redact(f"{path.name}：{error}")[0])
    if not sessions and not errors:
        raise ValueError("没有找到会话导出文件")

    results = []
    with nullcontext() if dry_run else vault.mutation():
        by_uid = {}
        for path in vault.notes(vault.folder("sessions")):
            uid = Note(read_text(path)).properties.get("uid")
            if isinstance(uid, str):
                by_uid.setdefault(uid, []).append(path)
        known_links = {uid: vault.link(files[0]) for uid, files in by_uid.items() if len(files) == 1}
        reserved = set()
        for uid, session in sessions.items():
            try:
                matches = by_uid.get(uid, [])
                if len(matches) > 1:
                    raise ValueError("归档中有重复的会话 UID，请先运行 obb doctor")
                if not matches and session.legacy_uid in by_uid:
                    raise ValueError("旧档案使用同名文件作为会话 ID，请先为导出指定明确的 session_id")
                path, changed = _archive(vault, session, matches[0] if matches else None, dry_run,
                                         reserved=reserved, known_links=known_links)
                reserved.add(path)
                action = "updated" if changed else "unchanged"
                if not matches:
                    action = "created"
                results.append((action, vault.relative(path)))
            except (ValueError, OSError) as error:
                errors.append(redact(f"{session.uid}：{error}")[0])
    return results, errors
