"""Vault roles, bundled assets and shared filesystem operations."""

import json
import os
import re
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path, PurePosixPath

DATA = Path(__file__).with_name("templates_data")
HOME = "00_首页.md"
DEFAULT_FOLDERS = {
    "inbox": "00_收件箱",
    "projects": "01_项目",
    "areas": "02_领域",
    "resources": "03_资源",
    "archive": "04_归档",
    "daily": "05_日志",
    "sessions": "06_会话与记忆/01_会话档案",
    "candidates": "06_会话与记忆/02_知识候选",
    "memory": "06_会话与记忆/03_稳定记忆",
    "templates": "90_模板",
    "boards": "95_看板",
    "attachments": "99_附件",
}


def read_text(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return stream.read()


def read_json(path):
    return json.loads(read_text(path).removeprefix("\ufeff"))


def json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


_write_guard = ContextVar("obb_write_guard", default=None)


def _check_snapshot(path, expected):
    actual = read_text(path) if path.is_file() else None
    if path.is_symlink() or actual != expected:
        raise ValueError(f"{path.name} 已被修改或移动，已停止覆盖。请核对后重试")


def write_text(path, content):
    """Replace one file atomically and avoid touching identical content."""
    guard = _write_guard.get()
    guarded = guard is not None and guard[0] == path
    if guarded:
        _check_snapshot(path, guard[1])
        if guard[1] == content:
            return False
    elif path.is_file() and read_text(path) == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".obb-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(content)
        if path.exists():
            os.chmod(temporary, path.stat().st_mode)
        if guarded:
            # External editors do not participate in the OBB lock. Check again
            # after staging, immediately before committing this file.
            _check_snapshot(path, guard[1])
        if guarded and guard[1] is None:
            if os.name == "nt":
                os.rename(temporary, path)  # Windows refuses an existing target.
            else:
                os.link(temporary, path)
        else:
            os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def checked_write(path, content, expected, *, writer=write_text):
    """Guard a read/modify/write operation against a stale snapshot. None means new."""
    token = _write_guard.set((path, expected))
    try:
        return writer(path, content)
    finally:
        _write_guard.reset(token)


def folder_value(value):
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError("目录映射须使用库内相对路径和正斜杠")
    path = PurePosixPath(value)
    if any(not safe_component(part) for part in value.split("/")) or path.is_absolute():
        raise ValueError(f"无效目录映射：{value}")
    return path.as_posix()


def safe_component(value):
    return (
        bool(value)
        and not value.startswith(".")
        and value == value.strip().rstrip(".")
        and not re.search(r'[<>:"/\\|?*#\[\]^\x00-\x1f]', value)
        and not re.fullmatch(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", value, re.I)
    )


def slug(value, fallback="note"):
    cleaned = re.sub(r'[<>:"/\\|?*#\[\]^\x00-\x1f]+', "-", value)
    cleaned = " ".join(cleaned.split())[:96].strip(" .-")
    return cleaned if safe_component(cleaned) else f"{fallback}-{cleaned}" if cleaned else fallback


def available_note(folder, stem, *, reserved=()):
    candidate = folder / f"{stem}.md"
    number = 2
    while candidate in reserved or candidate.exists() or candidate.is_symlink():
        candidate = folder / f"{stem}-{number}.md"
        number += 1
    return candidate


class Vault:
    def __init__(self, root, *, allow_missing=False, engine=None):
        self.root = Path(root).expanduser().resolve()
        self.config_path = self.path(".obb.json")
        if self.config_path.exists():
            data = read_json(self.config_path)
        elif allow_missing or self.root.is_dir():
            data = {}
        else:
            raise ValueError("知识库目录不存在，先运行 obb init")
        if not isinstance(data, dict) or not isinstance(data.get("folders", {}), dict):
            raise ValueError(".obb.json 应包含 folders 对象")
        self.stored_config = data
        self.requested_engine = engine
        self.folders = DEFAULT_FOLDERS | data.get("folders", {})
        self.folders = {role: folder_value(value) for role, value in self.folders.items()}
        paths = [value.casefold() for value in self.folders.values()]
        if any(
            a == b or a.startswith(b + "/") or b.startswith(a + "/")
            for i, a in enumerate(paths) for b in paths[i + 1:]
        ):
            raise ValueError("职责目录不能重名或相互包含")
        for folder in self.folders.values():
            self.path(folder)
        self.engine = engine if engine is not None else data.get("template_engine", "core")
        if self.engine not in ("core", "templater"):
            raise ValueError("template_engine 须为 core 或 templater")
        self.config = data | {
            "version": 2, "preset": data.get("preset", "para-cn"),
            "template_engine": self.engine, "folders": self.folders,
        }

    def path(self, *parts):
        path = self.root.joinpath(*parts)
        if not path.resolve().is_relative_to(self.root):
            raise ValueError("路径须位于知识库内")
        return path

    def folder(self, role):
        return self.path(self.folders[role])

    def relative(self, path):
        return path.relative_to(self.root).as_posix()

    def link(self, path):
        return f"[[{self.relative(path.with_suffix(''))}]]"

    def files(self, folder=None, *, onerror=None):
        directory = self.root if folder is None else folder

        def fail(error):
            raise error

        for parent, dirs, files in os.walk(directory, onerror=onerror or fail):
            dirs[:] = sorted(
                name for name in dirs if not name.startswith(".")
                and not (Path(parent) / name).is_symlink()
                and (Path(parent) / name).resolve().is_relative_to(self.root)
            )
            yield from (
                path for name in sorted(files) if not name.startswith(".")
                if (path := Path(parent) / name).is_file() and not path.is_symlink()
                and path.resolve().is_relative_to(self.root)
            )

    def notes(self, folder=None):
        return (path for path in self.files(folder) if path.suffix.lower() == ".md")

    def taxonomy(self):
        path = self.path(self.folders["templates"], "_taxonomy.json")
        if self.config_path.is_file() and not path.is_file():
            raise ValueError("缺少 _taxonomy.json，请恢复原分类字典或运行 obb upgrade")
        data = read_json(path if path.exists() else DATA / "taxonomy.json")
        if (
            not isinstance(data, dict) or not isinstance(data.get("domains"), dict)
            or not isinstance(data.get("content_types"), list)
            or not all(isinstance(v, list) and all(isinstance(s, str) for s in v)
                       for v in data["domains"].values())
            or not all(isinstance(s, str) for s in data["content_types"])
        ):
            raise ValueError("分类字典须包含 domains 对象和 content_types 字符串数组")
        return data

    @contextmanager
    def mutation(self):
        """Serialize OBB writers, including import hooks from separate hosts."""
        cache = self.path(".obb-cache")
        cache.mkdir(parents=True, exist_ok=True)
        lock = self.path(".obb-cache", "write.lock")
        with lock.open("a+b") as stream:
            if os.name == "nt":
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX)
            yield
