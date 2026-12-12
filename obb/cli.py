"""Command-line entry point."""

import argparse
import sys
from collections import Counter

from . import __version__
from .config import HOME, Vault, json_text
from .doctor import doctor
from .ingest import HOSTS, ingest
from .integrate import TARGETS, integrate
from .memory import DESTINATIONS, distill, promote
from .recall import recall
from .redaction import redact
from .scaffold import scaffold, taxonomy_sync


def _nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("请输入非负整数")
    return number


def _positive(value):
    number = _nonnegative(value)
    if number == 0:
        raise argparse.ArgumentTypeError("请输入正整数")
    return number


def _parser():
    parser = argparse.ArgumentParser(prog="obb", description="搭建和维护本地 Obsidian 知识库")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, help_text):
        child = commands.add_parser(name, help=help_text, description=help_text)
        child.add_argument("vault", help="Obsidian 知识库路径")
        return child

    init = command("init", "创建知识库")
    init.add_argument("--template-engine", choices=("core", "templater"))
    init.add_argument("--with-demo", action="store_true", help="加入五条示例笔记")
    init.add_argument("--install-plugins", action="store_true", help="从 GitHub 安装推荐社区插件")
    init.add_argument("--force", action="store_true", help="在已有笔记的目录继续补齐缺失文件")
    command("upgrade", "补齐文件并保留现有内容")
    command("taxonomy-sync", "从 JSON 更新分类说明")
    check = command("doctor", "只读检查知识库")
    check.add_argument("--json", action="store_true")
    check.add_argument("--stale-days", type=_nonnegative, default=14)
    check.add_argument("--strict", action="store_true", help="有警告时也返回非零状态")

    archive = command("ingest", "脱敏并归档会话")
    archive.add_argument("--source", required=True, help="导出文件或目录")
    archive.add_argument("--host", default="auto", choices=HOSTS)
    archive.add_argument("--dry-run", action="store_true")
    candidates = command("distill", "提炼待复核知识候选")
    mode = candidates.add_mutually_exclusive_group()
    mode.add_argument("--session", help="库内会话笔记路径")
    mode.add_argument("--from-json", help="结构化候选 JSON 文件")

    publish = command("promote", "晋升候选，或替代一条旧知识")
    publish.add_argument("candidate_path", help="知识候选文件路径")
    publish.add_argument("--to", required=True, choices=tuple(DESTINATIONS))
    publish.add_argument("--domain")
    publish.add_argument("--subdomain")
    publish.add_argument("--supersedes", help="被替代的旧笔记 UID")

    search = command("recall", "检索知识")
    search.add_argument("query")
    search.add_argument("--top", type=_positive, default=5)
    search.add_argument("--include-sessions", action="store_true")
    search.add_argument("--include-all", action="store_true")
    search.add_argument("--canonical-only", action="store_true", help="仅检索标记为 canonical: true 的活跃知识")
    search.add_argument("--domain")
    search.add_argument("--json", action="store_true")

    export = command("integrate", "导出智能体和剪藏集成文件")
    export.add_argument("--target", required=True, choices=(*TARGETS, "all"))
    export.add_argument("--out", help="集成文件输出目录")
    export.add_argument("--overwrite", action="store_true", help="覆盖所选目标的已有集成文件，包含人工改动")
    return parser


def _error(message):
    print(redact(str(message))[0], file=sys.stderr)


def _rows(rows, dry_run=False):
    for action, value in rows:
        print(f"{'dry-run ' if dry_run else ''}{action} {redact(str(value))[0]}")


def _check(args, vault):
    issues = doctor(vault, args.stale_days)
    counts = Counter(issue["severity"] for issue in issues)
    summary = {name: counts[name] for name in ("error", "warn", "info")}
    if args.json:
        print(json_text({"summary": summary, "issues": issues}), end="")
    else:
        for issue in issues:
            print(f"[{issue['severity']}] {issue['path']} · {issue['message']}")
        print(f"{counts['error']} 错误 · {counts['warn']} 警告 · {counts['info']} 提示")
    return int(bool(counts["error"] or (args.strict and counts["warn"])))


def _search(args, vault):
    if args.canonical_only and (args.include_all or args.include_sessions):
        raise ValueError("--canonical-only 不能与 --include-all 或 --include-sessions 同用")
    results = recall(vault, args.query, top=args.top, include_sessions=args.include_sessions,
                     include_all=args.include_all, domain=args.domain, canonical_only=args.canonical_only)
    if args.json:
        print(json_text(results), end="")
    elif results:
        for result in results:
            print(f"- {result['wikilink']} · {result['score']:.3f} · {result['status'] or '未标记状态'}")
            print(f"  {result['excerpt']}")
            if result["source_session"]:
                print(f"  来源 {result['source_session']}")
    else:
        print("未找到相关笔记。")
    return 0


def main(argv=None):
    # Keep non-ASCII paths and JSON usable in redirected Windows terminals.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = _parser().parse_args(argv)
    try:
        name = args.command
        vault = Vault(args.vault, allow_missing=name in ("init", "upgrade"),
                      engine=getattr(args, "template_engine", None))
        if name == "init":
            def onboarding_event(line):
                if not line.startswith(("created ", "skipped ")):
                    print(line)
            failures = scaffold(vault, initialize=True, force=args.force, demo=args.with_demo,
                                install=args.install_plugins, report=onboarding_event)
            for message in failures:
                _error(message)
            print(f"知识库就绪。\n1. 在 Obsidian 中打开该文件夹，进入 {HOME}。\n"
                  "2. 打开今日日志，或把第一条素材放进收件箱。\n"
                  "3. 用 obb ingest 归档会话，再用 obb distill 生成待复核候选。")
            return int(bool(failures))
        if name == "upgrade":
            scaffold(vault)
        elif name == "taxonomy-sync":
            with vault.mutation():
                path, changed = taxonomy_sync(vault)
            _rows([("updated" if changed else "unchanged", path)])
        elif name == "doctor":
            return _check(args, vault)
        elif name == "ingest":
            results, failures = ingest(vault, args.source, args.host, args.dry_run)
            _rows(results, dry_run=args.dry_run)
            for message in failures:
                _error(message)
            return int(bool(failures))
        elif name == "distill":
            _rows(distill(vault, args.session, args.from_json))
        elif name == "promote":
            path, uid = promote(vault, args.candidate_path, args.to, args.domain, args.subdomain, args.supersedes)
            _rows([("promoted", f"{path} ({uid})")])
        elif name == "recall":
            return _search(args, vault)
        elif name == "integrate":
            _rows(integrate(vault, args.target, args.out, overwrite=args.overwrite))
        return 0
    except (OSError, ValueError) as error:
        _error(f"obb：{error}")
        return 1
