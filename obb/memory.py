"""Create reviewable candidates and publish explicit canonical revisions."""

import json
import re
from datetime import date
from pathlib import Path
from uuid import uuid4

from .config import available_note, read_json, read_text, safe_component, slug, write_text
from .frontmatter import Note, get_block, markdown_lines
from .ingest import _turns_from_block
from .redaction import redact

DESTINATIONS = {"evergreen": "resources", "memory": "memory", "project": "projects"}
_HEURISTIC = re.compile(
    r"(?P<decision>决定|结论|\bdecision\b)|"
    r"(?P<lesson>教训|踩坑|\blessons? learned\b|\btakeaway\b)|"
    r"(?P<preference>记住|约定|偏好|\bpreference\b|\bremember\b)|"
    r"(?P<todo>\btodo\b|待办)", re.I,
)
_WIKILINK = re.compile(r"^\[\[([^\r\n\[\]]+)\]\]$")


def _note_path(vault, argument):
    candidate = Path(argument).expanduser()
    path = candidate if candidate.is_absolute() else vault.root / candidate
    path = vault.path(path.resolve())
    if not path.is_file() or path.suffix.lower() != ".md":
        raise ValueError(f"找不到库内 Markdown 笔记：{argument}")
    return path


def _source_link(vault, source, sessions):
    if not source:
        return None
    text = str(source).strip()
    if text in sessions:
        return vault.link(sessions[text])
    if _WIKILINK.fullmatch(text):
        return text
    if text.startswith("session:") or "\n" in text or any(char in text for char in "[]|#"):
        raise ValueError("source_session 须为已归档的 UID、库内路径或 Wikilink")
    if text.replace("\\", "/").endswith(".md"):
        return vault.link(_note_path(vault, text))
    return f"[[{text}]]"


def _clean(value, name, *, required=False):
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        if not required and isinstance(value, str):
            return None
        raise ValueError(f"候选 {name} 须为非空文本")
    return redact(value.strip())[0]


def _normalize(vault, item, sessions):
    if not isinstance(item, dict):
        raise ValueError("候选须为 JSON 对象")
    title = " ".join(_clean(item.get("title"), "title", required=True).split())
    summary = _clean(item.get("summary"), "summary", required=True)
    scope = _clean(item.get("scope"), "scope")
    kind = _clean(item.get("kind"), "kind") or "insight"
    source = _source_link(vault, _clean(item.get("source_session"), "source_session"), sessions)
    confidence = item.get("confidence")
    if confidence is not None and (
        type(confidence) not in (int, float) or not 0 <= confidence <= 1
    ):
        raise ValueError("候选 confidence 须为 0 到 1 的数字")
    details = {
        "title": title, "kind": kind, "scope": scope, "source_session": source,
        "domain": _clean(item.get("domain"), "domain"),
        "subdomain": _clean(item.get("subdomain"), "subdomain"), "confidence": confidence,
    }
    # The import identity is independent of the editable candidate title, summary,
    # and filename. UUIDs are assigned once; the identity stores no file digest.
    identity = json.dumps([source, kind.casefold(), " ".join(summary.split()).casefold()], ensure_ascii=False)
    return details, summary, identity


def _extract(vault, session_paths):
    for path in session_paths:
        note = Note(read_text(path))
        block = get_block(note.body, "auto")
        texts = [turn.text for turn in _turns_from_block(block)] if block else [note.body]
        for text in texts:
            for _, line in markdown_lines(text):
                words = line.strip().lstrip("-*># ").strip()
                if not words or len(words) > 800:
                    continue
                match = _HEURISTIC.search(words)
                if not match or not re.search(r"[\w\u3400-\u9fff]", words[match.end():]):
                    continue
                title = " ".join(words.split())[:72]
                yield {"title": title, "kind": match.lastgroup, "summary": words,
                       "source_session": vault.link(path)}


def distill(vault, session=None, from_json=None):
    with vault.mutation():
        session_paths = list(vault.notes(vault.folder("sessions")))
        sessions = {}
        for path in session_paths:
            uid = Note(read_text(path)).properties.get("uid")
            if isinstance(uid, str):
                sessions[uid] = path
        if from_json:
            source = read_json(Path(from_json).expanduser())
            if not isinstance(source, list):
                raise ValueError("候选文件须包含 JSON 数组")
        else:
            scoped = [_note_path(vault, session)] if session else session_paths
            source = _extract(vault, scoped)
        items = [_normalize(vault, item, sessions) for item in source]

        folder = vault.folder("candidates")
        seen = {}
        for path in vault.notes(folder):
            candidate = Note(read_text(path))
            key = candidate.properties.get("candidate_key")
            if isinstance(key, str):
                seen[key] = path
        outcomes = []
        for details, summary, identity in items:
            if identity in seen:
                outcomes.append(("skipped", vault.relative(seen[identity])))
                continue
            path = available_note(folder, slug(details["title"], "candidate"))
            note = Note(f"# {details['title']}\n\n## 摘要\n\n{summary}\n\n## 复核备注\n")
            write_text(path, note.render(details | {
                "uid": f"candidate:{uuid4()}", "type": "memory_candidate",
                "review_status": "pending", "created": date.today().isoformat(),
                "candidate_key": identity,
            }))
            seen[identity] = path
            outcomes.append(("created", vault.relative(path)))
        return outcomes


def _summary(note):
    sections = list(markdown_lines(note.body))
    start = next((offset + len(line) for offset, line in sections
                  if re.match(r"^##\s+(?:摘要|Summary)\s*$", line, re.I)), None)
    if start is None:
        return re.sub(r"^# [^\n]*\n+", "", note.body, count=1).strip()
    end = next((offset for offset, line in sections if offset >= start
                and re.match(r"^##\s+(?:复核备注|Review notes)\s*$", line, re.I)), len(note.body))
    return note.body[start:end].strip()


def _title(note, fallback):
    heading = re.search(r"^#\s+([^\r\n]+)", note.body, re.M)
    return str(note.properties.get("title") or (heading[1] if heading else fallback))


def _taxonomy_check(vault, domain, subdomain):
    domains = vault.taxonomy()["domains"]
    if domain and (not isinstance(domain, str) or domain not in domains):
        raise ValueError(f"未知分类领域：{domain}")
    if subdomain and (not domain or subdomain not in domains[domain]):
        raise ValueError(f"子领域与领域不匹配：{subdomain}")


def promote(vault, candidate_path, to, domain=None, subdomain=None, supersedes=None):
    with vault.mutation():
        source = _note_path(vault, candidate_path)
        if not source.is_relative_to(vault.folder("candidates")):
            raise ValueError("请选择知识候选目录中的笔记")
        candidate = Note(read_text(source))
        props = candidate.properties
        if props.get("review_status") not in ("pending", "approved", "promoted"):
            raise ValueError("候选状态须为 pending、approved 或 promoted")
        if props.get("review_status") == "promoted" and not props.get("uid"):
            raise ValueError("已晋升候选缺少 UID，请核对候选与目标笔记")
        candidate_uid = props.get("uid") or f"candidate:{uuid4()}"
        domain = domain if domain is not None else props.get("domain")
        subdomain = subdomain if subdomain is not None else props.get("subdomain")
        _taxonomy_check(vault, domain, subdomain)
        role = DESTINATIONS[to]
        folder = vault.folder(role)
        if to == "evergreen" and domain:
            if not safe_component(domain):
                raise ValueError("资源子目录名称无效")
            folder = vault.path(vault.folders[role], domain)

        by_uid = {}
        targets = []
        excluded = (vault.folder("templates"), vault.folder("boards"))
        for path in vault.notes():
            if any(path.is_relative_to(directory) for directory in excluded):
                continue
            note = Note(read_text(path))
            uid = note.properties.get("uid")
            if isinstance(uid, str):
                by_uid.setdefault(uid, []).append((path, note))
            if note.properties.get("source_candidate") == candidate_uid:
                targets.append((path, note))
        if len(by_uid.get(candidate_uid, [])) > 1 or len(targets) > 1:
            raise ValueError("候选或已生成的规范笔记重复，请先运行 obb doctor")
        if props.get("review_status") == "promoted" and not targets:
            raise ValueError("找不到已晋升笔记，请检查 promoted_to")
        if targets:
            target, current = targets[0]
            if current.properties.get("type") != to:
                raise ValueError("该候选已经晋升为其他笔记类型")
            if supersedes and current.properties.get("supersedes") != supersedes:
                raise ValueError("该候选已有不同的修订关系")
            supersedes = current.properties.get("supersedes")
            new_uid = current.properties["uid"]
            if len(by_uid.get(new_uid, [])) != 1:
                raise ValueError("规范笔记 UID 重复，请先运行 obb doctor")
            created = None
        else:
            title = " ".join(redact(_title(candidate, source.stem))[0].split())
            summary = redact(_summary(candidate))[0]
            if not summary.strip():
                raise ValueError("候选缺少可晋升的摘要")
            target = available_note(folder, slug(title, to))
            new_uid = f"{to}:{uuid4()}"
            metadata = {
                "uid": new_uid, "type": to, "title": title, "created": date.today().isoformat(),
                "canonical": True, "status": "active", "source_candidate": candidate_uid,
                "source_session": props.get("source_session"), "domain": domain, "subdomain": subdomain,
                "kind": props.get("kind"), "scope": props.get("scope"),
            }
            if supersedes:
                metadata["supersedes"] = supersedes
            created = Note(f"# {title}\n\n{summary}\n").render(metadata)

        revision = None
        if supersedes:
            matches = by_uid.get(supersedes, [])
            if len(matches) != 1:
                raise ValueError("supersedes 须准确对应一条已存在的笔记 UID")
            old_path, old = matches[0]
            if (
                old_path == target or not any(old_path.is_relative_to(vault.folder(key))
                                              for key in (*DESTINATIONS.values(), "archive", "areas"))
                or old.properties.get("superseded_by") not in (None, "", new_uid)
            ):
                raise ValueError("旧笔记已被其他版本取代，或不在可修订的知识目录")
            revision = old_path, old.render({
                "status": "superseded", "canonical": False, "superseded_by": new_uid,
            })
        reviewed = candidate.render({
            "uid": candidate_uid, "review_status": "promoted", "promoted_to": vault.link(target),
        })
        # Assign a UID to a manual candidate before writing its target, so an
        # interrupted promotion can reconnect the target on retry.
        if not props.get("uid"):
            write_text(source, candidate.render({"uid": candidate_uid}))
        if created is not None:
            write_text(target, created)
        if revision:
            write_text(*revision)
        write_text(source, reviewed)
        return vault.relative(target), new_uid
