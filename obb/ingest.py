"""Normalize session exports, then archive conversation text and daily links."""

import json
import re
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

from .config import available_note, read_text, slug, write_text
from .frontmatter import Note, get_block, markdown_lines, update_block
from .redaction import redact
from .scaffold import daily_template

HOSTS = ("auto", "claude", "codex", "cursor", "opencode", "specstory", "generic")
_SUFFIXES = {".json", ".jsonl", ".md", ".markdown"}
_TURN_META = re.compile(r"^<!-- obb:turn (.+) -->$", re.M)
_ROLE_HEADING = re.compile(
    r"^\s*(?:#{2,6}\s+|[_*]+)(User|Human|Assistant|Agent|Cursor|Codex|Claude|用户|助手)"
    r"(?=\s|[_*:：]|$)[^\r\n]*$", re.I,
)
_SESSION_ID = re.compile(r"(?i)\bsession[\s_-]*id[\s:=]+([\w.-]+)")
_LINK_BULLET = re.compile(r"^\s*[-*+]\s+\[\[([^|#\]]+)(?:[|#][^\]]*)?\]\]")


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
    token = redact(str(external_id))[0] if external_id else ""
    return Turn(role, text, _timestamp(stamp), token, count)


def _make_session(host, identifier, title, stamp, turns, path):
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
    return Session(host, identifier, " ".join(title.split()) or host, day, turns, count)


def _jsonl(text):
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            # A live export can be in the middle of writing its final line.
            if index == len(lines) and not line.endswith(("\r", "\n")):
                break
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
    turns = _merge(responses, events, key=lambda turn: (turn.role, turn.text))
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
            boundaries.append((offset, offset + len(line), match[1]))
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
    return [_make_session(selected, identifier, title, stamp, turns, path)]


def _generic(data, host, path):
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        raise ValueError("JSON 会话须包含 messages 数组")
    selected = str(data.get("host") or "generic").lower() if host == "auto" else host
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", selected) or selected == "auto":
        raise ValueError("JSON 会话的 host 无效")
    turns = [_make_turn(item.get("role"), item.get("content"), item.get("timestamp"), item.get("id"))
             for item in data["messages"] if isinstance(item, dict)]
    return [_make_session(selected, data.get("session_id") or data.get("id"), data.get("title"),
                          data.get("timestamp") or data.get("date"), turns, path)]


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


def _merge(current, incoming, key=Turn.key):
    """Align matching subsequences rather than using a set that loses repeat turns."""
    combined = []
    matcher = SequenceMatcher(None, list(map(key, current)), list(map(key, incoming)), autojunk=False)
    for op, a, b, c, d in matcher.get_opcodes():
        if op == "equal":
            for old, new in zip(current[a:b], incoming[c:d]):
                # A reimport of the same original turn may contain a more complete copy.
                combined.append(new if len(new.text) > len(old.text) else old)
        else:
            combined.extend(current[a:b])
            combined.extend(incoming[c:d])
    if combined and all(turn.time for turn in combined):
        def instant(turn):
            stamp = datetime.fromisoformat(turn.time)
            return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
        combined.sort(key=instant)
    return combined


def _turns_from_block(block):
    block = block.replace("\r\n", "\n")
    boundaries = list(_TURN_META.finditer(block))
    turns = []
    for index, marker in enumerate(boundaries):
        meta = json.loads(marker[1])
        end = boundaries[index + 1].start() if index + 1 < len(boundaries) else len(block)
        lines = block[marker.end():end].splitlines()
        text = "\n".join(line[2:] for line in lines if line.startswith("> "))
        turns.append(Turn(meta["role"], text, meta.get("time", ""),
                          meta.get("id", ""), meta.get("redactions", 0)))
    if block.strip() and not boundaries:
        # Retain existing archive text from an earlier OBB format.
        return [Turn("assistant", block.strip())]
    return turns


def _render_turns(turns):
    sections = []
    for turn in turns:
        metadata = {"role": turn.role, "time": turn.time,
                    "id": turn.external_id, "redactions": turn.redactions}
        encoded = json.dumps(metadata, ensure_ascii=False).replace(">", "\\u003e")
        quoted = "\n".join("> " + line for line in turn.text.split("\n"))
        sections.append(f"<!-- obb:turn {encoded} -->\n### {turn.role}\n\n{quoted}")
    return "\n\n".join(sections)


def _daily_links(block, link, stem, uid):
    identifier = json.dumps(uid, ensure_ascii=False).replace(">", "\\u003e")
    marker = f"<!-- obb:session {identifier} -->"
    bullet = f"- {link} {marker}"
    targets = {link[2:-2].casefold(), stem.casefold()}
    links = []
    added = False
    for line in block.splitlines():
        match = _LINK_BULLET.match(line)
        if line.rstrip().endswith(marker) or (match and match[1].casefold() in targets):
            if not added:
                links.append(bullet)
                added = True
        else:
            links.append(line)
    if not added:
        links.append(bullet)
    return "\n".join(links)


def _archive(vault, session, existing, dry_run):
    path = existing
    if path is None:
        path = available_note(vault.folder("sessions"), slug(session.title, "session"))
    note = Note(read_text(path) if existing else f"# {session.title}\n")
    block = get_block(note.body, "auto")
    turns = _merge(_turns_from_block(block), session.turns)
    day = str(note.properties.get("date") or session.day)
    day = date.fromisoformat(day).isoformat()
    title = note.properties.get("title") or session.title
    title_redactions = note.properties.get("title_redactions", session.title_redactions)
    updated = note.render({
        "uid": session.uid, "type": "agent_session", "host": session.host,
        "session_id": session.session_id, "title": title, "date": day,
        "turn_count": len(turns), "title_redactions": title_redactions,
        "redacted_count": sum(turn.redactions for turn in turns) + title_redactions,
    }, update_block(note.body, "auto", _render_turns(turns)))

    daily_path = vault.path(vault.folders["daily"], day + ".md")
    current_daily = read_text(daily_path) if daily_path.is_file() else daily_template(vault, day)
    daily = Note(current_daily)
    link = vault.link(path)
    links = _daily_links(get_block(daily.body, "sessions"), link, path.stem, session.uid)
    daily_updated = daily.render(body=update_block(daily.body, "sessions", links, "## 会话档案"))
    changed = updated != note.text or (not daily_path.is_file() or daily_updated != current_daily)
    if not dry_run:
        write_text(path, updated)
        write_text(daily_path, daily_updated)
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
        for uid, session in sessions.items():
            try:
                matches = by_uid.get(uid, [])
                if len(matches) > 1:
                    raise ValueError("归档中有重复的会话 UID，请先运行 obb doctor")
                path, changed = _archive(vault, session, matches[0] if matches else None, dry_run)
                action = "updated" if changed else "unchanged"
                if not matches:
                    action = "created"
                results.append((action, vault.relative(path)))
            except (ValueError, OSError) as error:
                errors.append(redact(f"{session.uid}：{error}")[0])
    return results, errors
