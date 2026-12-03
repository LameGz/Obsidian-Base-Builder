"""Read-only checks for vault integrity and note governance."""

import posixpath
import re
from collections import defaultdict
from datetime import date, datetime, timedelta

from .config import HOME, read_json, read_text
from .frontmatter import Note, markdown_lines, without_inline_code
from .redaction import redact

_LINK = re.compile(r"(?<!\\)\[\[([^\]\r\n]+)\]\]")
_COMMENTS = re.compile(r"<!--.*?(?:-->|\Z)|%%.*?(?:%%|\Z)", re.S)
_ORPHAN_EXEMPT = ("templates", "boards", "inbox", "daily", "sessions", "attachments")


def _link_target(link):
    return link.split("|", 1)[0].split("#", 1)[0].strip().replace("\\", "/")


def _links(note):
    source = "".join(without_inline_code(line) for _, line in markdown_lines(note.body)
                     if not line.startswith(("    ", "\t")))
    source = _COMMENTS.sub("", source)
    yield from (_link_target(match[1]) for match in _LINK.finditer(source))
    for value in note.properties.values():
        if isinstance(value, list):
            values = value
        else:
            values = [value]
        for item in values:
            if isinstance(item, str):
                yield from (_link_target(match[1]) for match in _LINK.finditer(item))


def _targets(vault, paths):
    result = defaultdict(set)
    for path in paths:
        relative = vault.relative(path)
        names = [relative]
        if path.suffix.lower() == ".md":
            names.append(relative[:-3])
        for name in names:
            parts = name.split("/")
            for index in range(len(parts)):
                result["/".join(parts[index:]).casefold()].add(path)
    return result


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


def doctor(vault, stale_days=14):
    issues = []

    def add(severity, code, path, detail):
        issues.append({"severity": severity, "code": code, "path": redact(vault.relative(path))[0],
                       "message": redact(detail)[0]})

    for role in vault.folders:
        folder = vault.folder(role)
        if not folder.is_dir():
            add("error", "missing-directory", folder, f"缺少职责目录 {role}")
    _plugin_checks(vault, add)
    try:
        taxonomy = vault.taxonomy()
    except (OSError, ValueError) as error:
        add("error", "taxonomy-file", vault.path(vault.folders["templates"], "_taxonomy.json"), str(error))
        taxonomy = None
    files = list(vault.files())
    targets = _targets(vault, files)
    notes = [path for path in files if path.suffix.lower() == ".md"]
    connected = set()
    audited = []
    uids = defaultdict(list)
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
        if isinstance(uid, str) and uid:
            uids[uid].append(path)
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
        audited.append(path)
        for target in sorted(set(_links(note)) - {""}):
            if target.startswith(("./", "../")):
                parent = vault.relative(path.parent)
                target = posixpath.normpath(posixpath.join(parent, target))
            matches = targets.get(target.lstrip("/").casefold(), set()) - {path}
            if matches:
                connected.add(path)
                connected.update(matches)
            elif path not in targets.get(target.casefold(), set()):
                add("warn", "broken-wikilink", path, f"找不到 [[{target}]]")
    for uid, matches in uids.items():
        if len(matches) > 1:
            for path in matches:
                add("error", "duplicate-uid", path, f"UID 重复：{uid}")
    for path in audited:
        if path not in connected and path.name != HOME and not any(path.is_relative_to(p) for p in exempt):
            add("info", "orphan-note", path, "没有与其他文件互链")
    return issues
