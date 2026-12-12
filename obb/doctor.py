"""Read-only checks for vault integrity and note governance."""

import posixpath
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import DEFAULT_FOLDERS, HOME, read_json, read_text
from .decisions import Decisions
from .frontmatter import Note, markdown_lines, without_inline_code
from .redaction import redact

_LINK = re.compile(r"(?<!\\)\[\[([^\]\r\n]+)\]\]")
_COMMENTS = re.compile(r"<!--.*?(?:-->|\Z)|%%.*?(?:%%|\Z)", re.S)
_ORPHAN_EXEMPT = ("templates", "boards", "inbox", "daily", "sessions", "attachments")


def _link_target(link):
    return link.split("|", 1)[0].split("#", 1)[0].strip().replace("\\", "/")


def _links(note):
    lines = []
    in_list = False
    for _, line in markdown_lines(note.body):
        indented = line.startswith(("    ", "\t"))
        bullet = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", line)
        if indented and not (in_list and bullet):
            continue
        if line.strip():
            in_list = bool(bullet)
        lines.append(without_inline_code(line))
    source = "".join(lines)
    source = _COMMENTS.sub("", source)
    yield from (_link_target(match[1]) for match in _LINK.finditer(source))
    for key, value in note.properties.items():
        if key == "candidate_key":
            continue  # Legacy keys contain a historical snapshot, not a live link.
        if isinstance(value, list):
            values = value
        else:
            values = [value]
        for item in values:
            if isinstance(item, str):
                yield from (_link_target(match[1]) for match in _LINK.finditer(item))


def _targets(vault, paths):
    result = defaultdict(set)
    exact = defaultdict(set)
    for path in paths:
        relative = vault.relative(path)
        names = [relative]
        if path.suffix.lower() == ".md":
            names.append(relative[:-3])
        for name in names:
            exact[name.casefold()].add(path)
            parts = name.split("/")
            for index in range(len(parts)):
                result["/".join(parts[index:]).casefold()].add(path)
    return result, exact


def _plugin_checks(vault, add):
    config = vault.path(".obsidian", "community-plugins.json")
    plugins = vault.path(".obsidian", "plugins")
    enabled = []
    if config.is_file():
        try:
            enabled = read_json(config)
            if not isinstance(enabled, list) or not all(isinstance(item, str) for item in enabled):
                raise ValueError("配置须为插件 ID 数组")
        except (OSError, ValueError) as error:
            add("error", "plugin-config", config, str(error))
            enabled = []
    manifests = {}
    if plugins.is_dir():
        for folder in sorted(plugins.iterdir()):
            if not folder.is_dir():
                continue
            try:
                manifest = vault.path(".obsidian", "plugins", folder.name, "manifest.json")
                if manifest.is_file():
                    manifest_id = read_json(manifest)["id"]
                    if not isinstance(manifest_id, str) or not manifest_id:
                        raise ValueError("manifest ID 须为非空字符串")
                    manifests[folder.name] = manifest_id
                    if folder.name in enabled and not manifest.with_name("main.js").is_file():
                        add("error", "plugin-entry", folder, "已启用插件缺少 main.js 入口")
                    if manifest_id != folder.name:
                        add("error", "plugin-id-mismatch", manifest,
                            f"目录 {folder.name} 与 manifest ID {manifest_id} 不一致")
                        if {folder.name, manifest_id} == {"calendar", "calendar-beta"}:
                            add("error", "calendar-id", folder, "Calendar Beta 安装目录应使用 calendar-beta")
            except (OSError, KeyError, ValueError, TypeError) as error:
                add("error", "plugin-manifest", folder, f"无法读取插件 manifest：{error}")
    for plugin_id in sorted(set(enabled) - manifests.keys()):
        add("error", "plugin-id-mismatch", config, f"已启用 {plugin_id} 缺少对应目录或 manifest")
        if plugin_id in ("calendar", "calendar-beta"):
            add("error", "calendar-id", config, "请核对 Calendar 发行版的目录及启用 ID")
    if "calendar" in enabled and manifests.get("calendar") == "calendar-beta":
        add("error", "calendar-id", config, "Calendar Beta 启用项应使用 calendar-beta")


def _inbox_date(note, modified):
    for key in ("created", "clipped", "date"):
        value = note.properties.get(key)
        if isinstance(value, str):
            try:
                return date.fromisoformat(value[:10])
            except ValueError:
                continue
    return datetime.fromtimestamp(modified).date()


def _check_memory(vault, properties, uids, add):
    """Check both directions of a revision and the commit state of its candidate."""
    successors = defaultdict(list)
    published = defaultdict(list)
    sessions = vault.folder("sessions")
    candidates = vault.folder("candidates")

    def unique(uid):
        matches = uids.get(uid, []) if isinstance(uid, str) else []
        return matches[0] if len(matches) == 1 else None

    for path, props in properties.items():
        uid = props.get("uid")
        if "source_session_uid" in props and props["source_session_uid"] is not None:
            session = unique(props["source_session_uid"])
            if session is None or not session.is_relative_to(sessions):
                add("error", "session-source", path, "来源会话 UID 缺失、重复或目录不正确")
        if "source_candidate" in props:
            if isinstance(props["source_candidate"], str):
                published[props["source_candidate"]].append(path)
            candidate = unique(props["source_candidate"])
            if not uid:
                add("error", "missing-uid", path, "晋升目标缺少 UID")
            if (props.get("status") == "pending" or candidate is None
                    or not candidate.is_relative_to(candidates)
                    or properties[candidate].get("review_status") != "promoted"):
                add("error", "incomplete-promotion", path, "晋升尚未完成或候选缺失，请核对来源并重试原命令")
        for key, inverse in (("supersedes", "superseded_by"), ("superseded_by", "supersedes")):
            other = props.get(key)
            if other in (None, ""):
                continue
            peer = unique(other)
            if key == "supersedes" and isinstance(other, str):
                successors[other].append(path)
            if not uid or peer is None or peer == path or properties[peer].get(inverse) != uid:
                add("error", "revision-link", path, f"{key} 缺少唯一且互相对应的修订记录")
            elif key == "superseded_by" and (props.get("status") != "superseded" or props.get("canonical") is True):
                add("error", "revision-state", path, "已被替代的版本仍处于生效状态")
    for paths in successors.values():
        if len(paths) > 1:
            for path in paths:
                add("error", "revision-fork", path, "同一旧版对应多个修订目标，请检查未完成的晋升")
    for path, props in properties.items():
        if path.is_relative_to(candidates) and props.get("review_status") == "promoted":
            uid = props.get("uid")
            if not isinstance(uid, str) or len(published.get(uid, ())) != 1:
                add("error", "missing-promotion", path, "已晋升候选未对应唯一目标，请核对 promoted_to 和 UID")


def _check_hooks(vault, add):
    folder = vault.path(".obb-cache", "hooks")
    if not folder.is_dir():
        return
    for path in sorted(folder.glob("*.json")):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            receipt = read_json(path)
            if not isinstance(receipt, dict):
                raise ValueError("invalid status")
            if receipt.get("state") == "failed":
                add("warn", "hook-failed", path, "上次后台归档失败，请核对宿主环境和会话导出后重新导入")
            elif receipt.get("state") in ("queued", "retrying"):
                # Each worker gets at most three attempts of two minutes each.
                if datetime.fromtimestamp(path.stat().st_mtime) < datetime.now() - timedelta(minutes=10):
                    add("warn", "hook-stale", path, "后台归档长时间没有完成记录，请核对会话档案")
        except (ValueError, OSError):
            add("warn", "hook-status", path, "无法读取后台归档状态")


def doctor(vault, stale_days=14):
    issues = []

    def add(severity, code, path, detail):
        issues.append({"severity": severity, "code": code, "path": redact(vault.relative(path))[0],
                       "message": redact(detail)[0]})

    for role in sorted(vault.folders.keys() - DEFAULT_FOLDERS.keys()):
        add("warn", "unknown-folder-role", vault.config_path, f"未知目录职责 {role}，请检查拼写")
    for role in vault.folders:
        folder = vault.folder(role)
        if not folder.is_dir():
            add("error", "missing-directory", folder, f"缺少职责目录 {role}")
    _plugin_checks(vault, add)
    _check_hooks(vault, add)
    try:
        taxonomy = vault.taxonomy()
    except (OSError, ValueError) as error:
        add("error", "taxonomy-file", vault.path(vault.folders["templates"], "_taxonomy.json"), str(error))
        taxonomy = None

    def unreadable(error):
        path = Path(error.filename) if error.filename else vault.root
        add("error", "unreadable-directory", path if path.is_relative_to(vault.root) else vault.root,
            "目录不可读，扫描结果不完整")

    files = list(vault.files(onerror=unreadable))
    targets, exact = _targets(vault, files)
    notes = [path for path in files if path.suffix.lower() == ".md"]
    connected = set()
    audited = []
    uids = defaultdict(list)
    properties = {}
    decisions = Decisions(vault)
    exempt = [vault.folder(role) for role in _ORPHAN_EXEMPT]
    stale_cutoff = date.today() - timedelta(days=stale_days)
    for path in notes:
        try:
            text = read_text(path)
            metadata = path.stat()
        except (OSError, UnicodeError) as error:
            add("error", "unreadable-note", path, str(error))
            continue
        note = Note(text)
        props = note.properties
        uid = props.get("uid")
        if note.opening and not note.closing:
            add("error", "frontmatter", path, "YAML 属性区缺少结束分隔线")
        if metadata.st_size > 500 * 1024:
            add("warn", "oversized-note", path, f"文件超过 500 KiB（{metadata.st_size} 字节）")
        hits = redact(text)[1]
        if hits:
            add("error", "secret", path, f"发现 {hits} 处疑似凭据，内容已遮蔽")
        if taxonomy:
            domain = props.get("domain")
            subdomain = props.get("subdomain")
            content_type = props.get("content_type")
            domains = taxonomy["domains"]
            if domain and (not isinstance(domain, str) or domain not in domains):
                add("warn", "invalid-taxonomy", path, f"无效 domain：{domain}")
            allowed = domains.get(domain, []) if isinstance(domain, str) else []
            if subdomain and subdomain not in allowed:
                add("warn", "invalid-taxonomy", path, f"无效 subdomain：{subdomain}")
            if content_type and content_type not in taxonomy["content_types"]:
                add("warn", "invalid-taxonomy", path, f"无效 content_type：{content_type}")
        if path.is_relative_to(vault.folder("inbox")) and _inbox_date(note, metadata.st_mtime) < stale_cutoff:
            add("warn", "stale-inbox", path, f"收件箱笔记已超过 {stale_days} 天")
        if path.is_relative_to(vault.folder("candidates")) and props.get("review_status") == "pending":
            add("info", "pending-candidate", path, "知识候选等待复核")
        if path.is_relative_to(vault.folder("templates")):
            continue
        properties[path] = props
        decisions.add(path, note)
        if isinstance(uid, str) and uid.strip():
            uids[uid].append(path)
        elif uid is not None:
            add("error", "invalid-property", path, "uid 须为非空字符串")
        if path.is_relative_to(vault.folder("sessions")):
            for key in ("turn_count", "title_redactions", "redacted_count"):
                if key in props and (type(props[key]) is not int or props[key] < 0):
                    add("error", "invalid-property", path, f"{key} 须为非负整数")
        audited.append(path)
        for target in sorted(set(_links(note)) - {""}):
            explicit = target.startswith(("./", "../", "/"))
            if target.startswith(("./", "../")):
                parent = vault.relative(path.parent)
                target = posixpath.normpath(posixpath.join(parent, target))
            resolved = (exact if explicit else targets).get(target.lstrip("/").casefold(), set())
            matches = resolved - {path}
            if matches:
                connected.add(path)
                connected.update(matches)
            elif not resolved:
                add("warn", "broken-wikilink", path, f"找不到 [[{target}]]")
    _check_memory(vault, properties, uids, add)
    for first, other in decisions.unresolved():
        add("warn", "decision-conflict", vault.root / first.path,
            f"与 {other.path} 的生效结论可能冲突，请核对两条笔记的范围与内容")
    for uid, matches in uids.items():
        if len(matches) > 1:
            for path in matches:
                add("error", "duplicate-uid", path, f"UID 重复：{uid}")
    for path in audited:
        if path not in connected and path.name != HOME and not any(path.is_relative_to(p) for p in exempt):
            add("info", "orphan-note", path, "没有与其他文件互链")
    return issues
