"""Create reviewable candidates and publish explicit canonical revisions."""

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from uuid import uuid4

from .config import available_note, checked_write, read_json, read_text, safe_component, slug, write_text
from .decisions import Decisions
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
_SUMMARY_START = "<!-- obb:summary:start -->"
_SUMMARY_END = "<!-- obb:summary:end -->"


def _note_path(vault, argument):
    candidate = Path(argument).expanduser()
    path = candidate if candidate.is_absolute() else vault.root / candidate
    path = vault.path(path.resolve())
    if not path.is_file() or path.suffix.lower() != ".md":
        raise ValueError(f"找不到库内 Markdown 笔记：{argument}")
    return path


class _Sessions:
    """Resolve display links independently from stable import identities."""

    def __init__(self, vault):
        self.vault = vault
        self.by_uid = {}
        self.by_name = {}

    def add(self, path, uid):
        if not isinstance(uid, str) or not uid:
            return
        self.by_uid.setdefault(uid, []).append(path)
        for name in {self.vault.relative(path)[:-3], path.stem}:
            self.by_name.setdefault(name.casefold(), []).append(uid)

    def resolve(self, source, uid=None):
        if uid is not None or source in self.by_uid:
            uid = uid if uid is not None else source
        elif not source:
            return None, None
        else:
            link = _WIKILINK.fullmatch(source)
            if link:
                name = re.split("[|#]", link[1], maxsplit=1)[0]
            elif source.startswith("session:") or any(char in source for char in "\r\n[]|#"):
                raise ValueError("source_session 须为已归档的 UID、库内路径或 Wikilink")
            elif source.endswith(".md"):
                name = self.vault.relative(_note_path(self.vault, source))[:-3]
            else:
                name = source
            matches = self.by_name.get(name.removesuffix(".md").casefold(), [])
            if not matches:
                return source if link else f"[[{name}]]", None
            if len(matches) != 1:
                raise ValueError("来源链接匹配多份会话，请提供唯一 UID")
            uid = matches[0]
        paths = self.by_uid.get(uid, [])
        if len(paths) != 1:
            raise ValueError("来源会话 UID 缺失或重复，请先运行 obb doctor")
        return self.vault.link(paths[0]), uid


def _identity(source, kind, summary):
    # Do not fold case or interior whitespace in code, arguments or paths.
    parts = [source, kind.casefold(), summary.replace("\r\n", "\n")]
    payload = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return "v2:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _scoped_key(key, props):
    """Keep identical statements in different projects independently reviewable."""
    fields = [props.get(k) for k in ("scope", "domain", "subdomain", "decision_key")]
    payload = json.dumps([key, *fields], ensure_ascii=False)
    return "v3:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _clean(value, name, *, required=False, preserve_indent=False):
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        if not required and isinstance(value, str):
            return None
        raise ValueError(f"候选 {name} 须为非空文本")
    return redact(value.strip("\r\n") if preserve_indent else value.strip())[0]


def _normalize(item, sessions):
    if not isinstance(item, dict):
        raise ValueError("候选须为 JSON 对象")
    title = " ".join(_clean(item.get("title"), "title", required=True).split())
    summary = _clean(item.get("summary"), "summary", required=True, preserve_indent=True)
    if _SUMMARY_START in summary or _SUMMARY_END in summary:
        raise ValueError("候选摘要不能包含保留的 obb:summary 标记")
    scope = _clean(item.get("scope"), "scope")
    kind = _clean(item.get("kind"), "kind") or "insight"
    source, uid = sessions.resolve(_clean(item.get("source_session"), "source_session"))
    confidence = item.get("confidence")
    if confidence is not None and (
        type(confidence) not in (int, float) or not 0 <= confidence <= 1
    ):
        raise ValueError("候选 confidence 须为 0 到 1 的数字")
    details = {
        "title": title, "kind": kind, "scope": scope, "source_session": source,
        "source_session_uid": uid,
        "domain": _clean(item.get("domain"), "domain"),
        "subdomain": _clean(item.get("subdomain"), "subdomain"), "confidence": confidence,
    }
    if item.get("decision_key") is not None:
        details["decision_key"] = _clean(item["decision_key"], "decision_key", required=True)
    return details, summary, _scoped_key(_identity(uid or source, kind, summary), details)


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


def _existing_key(candidate, sessions, unresolved):
    """Upgrade the old case-folded key only when the original text is still identifiable."""
    props = candidate.properties
    key = props.get("candidate_key")
    if not isinstance(key, str) or key.startswith(("v2:", "v3:")):
        return key if isinstance(key, str) else None
    try:
        parts = json.loads(key)
        if not isinstance(parts, list) or len(parts) != 3:
            return None
        original, kind, folded = parts
        summary = _summary(candidate)
        if not isinstance(kind, str) or " ".join(summary.split()).casefold() != folded:
            return None
        source, uid = sessions.resolve(_clean(props.get("source_session") or original, "source_session"),
                                       _clean(props.get("source_session_uid"), "source_session_uid"))
    except ValueError:
        return None
    if not uid and source and source.startswith(f"[[{sessions.vault.folders['sessions']}/"):
        # Old candidates have no stable source identity. Never infer one from
        # the summary alone after an out-of-band rename.
        unresolved.add(_identity(None, kind, summary))
    return _identity(uid or source, kind, summary)


def _refresh_source(vault, path, details, key):
    """Refresh only managed provenance of an exact match, preserving all human edits."""
    candidate = Note(read_text(path))
    props = candidate.properties
    provenance = {field: details[field] for field in ("source_session", "source_session_uid")}
    updates = {"candidate_key": key}
    if provenance["source_session_uid"]:
        updates.update(provenance)
    link = props.get("promoted_to")
    match = _WIKILINK.fullmatch(link) if isinstance(link, str) else None
    if match and props.get("uid") and provenance["source_session_uid"]:
        target = vault.path(match[1] + ".md")
        if target.is_file() and not target.is_symlink():
            note = Note(read_text(target))
            if (note.properties.get("source_candidate") == props["uid"]
                    and note.properties.get("source_session_uid") in (None, provenance["source_session_uid"])
                    and any(note.properties.get(field) != value for field, value in provenance.items())):
                checked_write(target, note.render(provenance), note.text, writer=write_text)
    updated = candidate.render(updates)
    if updated != candidate.text:
        checked_write(path, updated, candidate.text, writer=write_text)


def distill(vault, session=None, from_json=None, *, session_paths=None):
    if sum(arg is not None for arg in (session, from_json, session_paths)) > 1:
        raise ValueError("请只选择一种候选来源")
    with vault.mutation():
        archives = list(vault.notes(vault.folder("sessions")))
        sessions = _Sessions(vault)
        for path in archives:
            sessions.add(path, Note(read_text(path)).properties.get("uid"))
        if from_json:
            source = read_json(Path(from_json).expanduser())
            if not isinstance(source, list):
                raise ValueError("候选文件须包含 JSON 数组")
        else:
            scoped = [_note_path(vault, session)] if session else archives
            if session_paths is not None:
                scoped = list(dict.fromkeys(_note_path(vault, path) for path in session_paths))
                if set(scoped).difference(archives):
                    raise ValueError("批量提炼仅接受已归档的会话")
            source = _extract(vault, scoped)
        items = [_normalize(item, sessions) for item in source]

        folder = vault.folder("candidates")
        seen = {}
        unresolved = set()
        # A v2 candidate may have gained a scope during manual review.
        # Prefer a matching scoped input, then its original unscoped form.
        imported = {identity for _, _, identity in items}
        for path in vault.notes(folder):
            candidate = Note(read_text(path))
            key = _existing_key(candidate, sessions, unresolved)
            if isinstance(key, str):
                if key.startswith("v2:"):
                    original = _scoped_key(key, {})
                    key = _scoped_key(key, candidate.properties)
                    if key not in imported and original in imported:
                        key = original
                if key in seen:
                    raise ValueError("存在重复的候选来源和摘要，请核对 candidate_key")
                seen[key] = path
        for details, summary, identity in items:
            if (identity not in seen and details["source_session_uid"]
                    and _identity(None, details["kind"], summary) in unresolved):
                raise ValueError("同一摘要的旧候选来源已失效，请核对并更新 source_session 后重试")
        outcomes = []
        for details, summary, identity in items:
            if identity in seen:
                _refresh_source(vault, seen[identity], details, identity)
                outcomes.append(("skipped", vault.relative(seen[identity])))
                continue
            path = available_note(folder, slug(details["title"], "candidate"))
            note = Note(f"# {details['title']}\n\n## 摘要\n\n{_SUMMARY_START}\n"
                        f"{summary}\n{_SUMMARY_END}\n\n## 复核备注\n")
            if _summary(note) != summary:
                raise ValueError("摘要标记不完整，请核对 Markdown 代码围栏")
            checked_write(path, note.render(details | {
                "uid": f"candidate:{uuid4()}", "type": "memory_candidate",
                "review_status": "pending", "created": date.today().isoformat(),
                "candidate_key": identity, "summary_format": "marked",
            }), None, writer=write_text)
            seen[identity] = path
            outcomes.append(("created", vault.relative(path)))
        return outcomes


def _summary(note):
    if note.properties.get("summary_format") == "marked" or "obb:summary:" in note.body:
        summary = get_block(note.body, "summary")
        if not summary:
            raise ValueError("候选缺少 obb:summary 摘要标记或摘要为空")
        return summary.strip("\r\n")
    sections = list(markdown_lines(note.body))
    starts = [offset + len(line) for offset, line in sections
              if re.match(r"^##\s+(?:摘要|Summary)\s*$", line, re.I)]
    ends = [offset for offset, line in sections
            if re.match(r"^##\s+(?:复核备注|Review notes)\s*$", line, re.I)]
    if len(starts) != 1 or len(ends) != 1 or starts[0] > ends[0]:
        raise ValueError("候选摘要边界不明确，请保留唯一的「## 摘要」和「## 复核备注」标题")
    return note.body[starts[0]:ends[0]].strip("\r\n")


def _title(note, fallback):
    # Never borrow a heading from the reviewer's private notes as the title.
    heading = re.match(r"^#[ \t]+([^\r\n]+)", note.body.lstrip())
    return str(note.properties.get("title") or (heading[1] if heading else fallback))


def _taxonomy_check(vault, domain, subdomain):
    domains = vault.taxonomy()["domains"]
    if domain and (not isinstance(domain, str) or domain not in domains):
        raise ValueError(f"未知分类领域：{domain}")
    if subdomain and (not domain or subdomain not in domains[domain]):
        raise ValueError(f"子领域与领域不匹配：{subdomain}")


def review(vault):
    """Read pending summaries and live conflicts without touching the vault."""
    decisions = Decisions(vault)
    folder = vault.folder("candidates")
    for path in vault.notes():
        if any(path.is_relative_to(root) for root in decisions.folders):
            decisions.add(path, Note(read_text(path)))
    rows = []
    for path in vault.notes(folder):
        note = Note(read_text(path))
        props = note.properties
        if props.get("review_status") not in ("pending", "approved"):
            continue
        row = {"path": redact(vault.relative(path))[0], "summary": "", "conflicts": []}
        for key in ("uid", "scope", "domain", "subdomain", "decision_key", "source_session"):
            value = props.get(key)
            row[key] = redact(value)[0] if isinstance(value, str) else None
        try:
            row["summary"] = redact(_summary(note))[0]
            row["conflicts"] = [match.display() for match in decisions.matches(props, row["summary"])]
        except ValueError as error:
            row["error"] = str(error)
        rows.append(row)
    return sorted(rows, key=lambda row: (not row["conflicts"], row["path"]))


def promote(vault, candidate_path, to, domain=None, subdomain=None, supersedes=None, *, keep_both=False):
    if supersedes and keep_both:
        raise ValueError("--supersedes 与 --keep-both 不能同时使用")
    with vault.mutation():
        source = _note_path(vault, candidate_path)
        if not source.is_relative_to(vault.folder("candidates")):
            raise ValueError("请选择知识候选目录中的笔记")
        candidate = Note(read_text(source))
        props = candidate.properties
        if props.get("review_status") not in ("pending", "approved", "promoted"):
            raise ValueError("候选状态须为 pending、approved 或 promoted")
        if props.get("uid") is not None and (not isinstance(props["uid"], str) or not props["uid"].strip()):
            raise ValueError(f"{source.name} 的 uid 须为非空文本")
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
        successors = {}
        decisions = Decisions(vault)
        sessions = _Sessions(vault)
        archive = vault.folder("sessions")
        excluded = (vault.folder("templates"), vault.folder("boards"))
        for path in vault.notes():
            if any(path.is_relative_to(directory) for directory in excluded):
                continue
            note = Note(read_text(path))
            decisions.add(path, note)
            uid = note.properties.get("uid")
            if isinstance(uid, str):
                by_uid.setdefault(uid, []).append((path, note))
            if path.is_relative_to(archive):
                sessions.add(path, uid)
            prior = note.properties.get("supersedes")
            if isinstance(prior, str) and prior:
                successors.setdefault(prior, []).append(path)
            if note.properties.get("source_candidate") == candidate_uid:
                targets.append((path, note))
        if len(by_uid.get(candidate_uid, [])) > 1 or len(targets) > 1:
            raise ValueError("候选或已生成的规范笔记重复，请先运行 obb doctor")
        if props.get("review_status") == "promoted" and not targets:
            raise ValueError("找不到已晋升笔记，请检查 promoted_to")
        source_link, source_uid = sessions.resolve(_clean(props.get("source_session"), "source_session"),
                                                   _clean(props.get("source_session_uid"), "source_session_uid"))
        provenance = {"source_session": source_link, "source_session_uid": source_uid}
        if targets:
            target, current = targets[0]
            if current.properties.get("type") != to:
                raise ValueError("该候选已经晋升为其他笔记类型")
            if supersedes and current.properties.get("supersedes") != supersedes:
                raise ValueError("该候选已有不同的修订关系")
            supersedes = current.properties.get("supersedes")
            if supersedes and keep_both:
                raise ValueError("该候选已开始替代旧版，不能改用 --keep-both。请核对后重试原命令")
            if supersedes is not None and not isinstance(supersedes, str):
                raise ValueError(f"{target.name} 的 supersedes 须为文本")
            new_uid = current.properties.get("uid")
            if not isinstance(new_uid, str) or not new_uid.strip():
                raise ValueError(f"{target.name} 缺少有效的 uid，请核对后重试")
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
                "canonical": not supersedes, "status": "pending" if supersedes else "active",
                "source_candidate": candidate_uid, **provenance, "domain": domain, "subdomain": subdomain,
                "kind": _clean(props.get("kind"), "kind"), "scope": _clean(props.get("scope"), "scope"),
            }
            if props.get("decision_key") is not None:
                metadata["decision_key"] = _clean(props["decision_key"], "decision_key", required=True)
            conflicts = decisions.matches(metadata, summary)
            if len(conflicts) > 1 and not keep_both:
                raise ValueError("有多条生效结论可能冲突。请先用 obb review 核对，区分范围或停用过期记录，"
                                 "确认全部并存时使用 --keep-both。")
            if conflicts and not keep_both and not any(old.uid == supersedes for old in conflicts):
                choices = "\n".join(f"  {old.path}  --supersedes {old.uid}" for old in conflicts)
                raise ValueError(redact("发现可能冲突的生效结论，已暂停发布。请用 obb review 核对。\n"
                                        f"{choices}\n替换请指定上面的旧 UID，确认并存请用 --keep-both。")[0])
            if keep_both and conflicts:
                if any(redact(old.uid)[1] for old in conflicts):
                    raise ValueError("旧笔记 UID 疑似包含凭据，请核对后再确认并存")
                metadata["coexists_with"] = [old.uid for old in conflicts]
            if supersedes:
                metadata["supersedes"] = supersedes
            created = Note(f"# {title}\n\n{summary}\n").render(metadata)
            current = Note(created)

        revision = None
        if supersedes:
            if any(path != target for path in successors.get(supersedes, ())):
                raise ValueError("该旧笔记已有其他修订，请先重试未完成的晋升或运行 obb doctor")
            matches = by_uid.get(supersedes, [])
            if len(matches) != 1:
                raise ValueError("supersedes 须准确对应一条已存在的笔记 UID")
            old_path, old = matches[0]
            if (
                old_path == target or old.properties.get("status") == "pending"
                or not any(old_path.is_relative_to(vault.folder(key))
                           for key in (*DESTINATIONS.values(), "archive", "areas"))
                or old.properties.get("superseded_by") not in (None, "", new_uid)
            ):
                raise ValueError("旧笔记已被其他版本取代，或不在可修订的知识目录")
            revision = old_path, old.render({
                "status": "superseded", "canonical": False, "superseded_by": new_uid,
            }), old.text
        reviewed = candidate.render({
            "uid": candidate_uid, "review_status": "promoted", "promoted_to": vault.link(target),
            **(provenance if source_uid else {}),
        })
        # Assign a UID to a manual candidate before writing its target, so an
        # interrupted promotion can reconnect the target on retry.
        expected = candidate.text
        if not props.get("uid"):
            assigned = candidate.render({"uid": candidate_uid})
            checked_write(source, assigned, expected, writer=write_text)
            expected = assigned
        # A pending successor reserves its predecessor. Either side of an
        # interrupted switch can be resumed by looking up source_candidate.
        if created is not None:
            checked_write(target, created, None, writer=write_text)
        if revision:
            checked_write(*revision, writer=write_text)
            if current.properties.get("status") == "pending":
                published = current.render({"status": "active", "canonical": True})
                checked_write(target, published, current.text, writer=write_text)
        checked_write(source, reviewed, expected, writer=write_text)
        return vault.relative(target), new_uid
