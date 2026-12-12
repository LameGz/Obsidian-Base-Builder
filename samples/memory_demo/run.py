"""用两份合成会话模拟人工复核，在临时库中验证修订和召回。"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
QUERY = "周报周几交"


def demo(vault):
    def cli(command, *args, expected=0):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "obb", command, str(vault), *args],
            cwd=HERE.parents[1], capture_output=True, encoding="utf-8", timeout=30,
        )
        if result.returncode != expected:
            raise RuntimeError(result.stderr or result.stdout or f"{command} 退出码异常")
        return (result.stderr if expected else result.stdout).strip()

    def recall(*options):
        return json.loads(cli("recall", QUERY, "--json", "--top", "20", *options))

    def review():
        return json.loads(cli("review", "--json"))

    cli("init")
    print("周报周几交？  合成会话演示，摘录 CLI 输出，省略随机 UID。")
    previous = None
    for name in ("first.json", "revised.json"):
        sample = HERE / name
        data = json.loads(sample.read_text(encoding="utf-8"))
        print(f"\n{data['date']}  {data['title']}")
        archive = cli("ingest", "--source", str(sample))
        print(archive)
        candidate = cli("distill", "--session", archive.removeprefix("created "))
        print(candidate)
        pending = recall("--canonical-only")
        if [row["uid"] for row in pending] != ([previous] if previous else []):
            raise RuntimeError("未复核的候选改变了当前结论")
        print("复核前", pending[0]["excerpt"] if pending else "尚无已确认的结论")

        candidate_path = candidate.removeprefix("created ")
        publish = ["promote", candidate_path, "--to", "memory"]
        if previous:
            queue = review()
            item, = queue
            conflict, = item["conflicts"]
            if (item["path"] != candidate_path or item["summary"] != data["messages"][-1]["content"]
                    or conflict["uid"] != previous or conflict["path"] != pending[0]["path"]
                    or conflict["summary"] != pending[0]["excerpt"]):
                raise RuntimeError("待复核提示与新旧约定不符")
            warning = cli(*publish, expected=1)
            if not all(value in warning for value in (previous, "--supersedes", "--keep-both")):
                raise RuntimeError("缺少旧笔记 UID 或处理选项")
            if review() != queue or recall("--canonical-only") != pending:
                raise RuntimeError("暂停发布后，待复核候选或生效结论发生变化")
            print("新旧约定可能冲突，已暂停发布。用 --supersedes 替换旧版，或用 --keep-both 保留两条。")
            publish.extend(["--supersedes", previous])
        published = cli(*publish)
        print(published.rsplit(" (", 1)[0])
        if review() != []:
            raise RuntimeError("发布后仍有待复核候选")
        current, = recall("--canonical-only")
        if (recall() != [current] or current["status"] != "active" or not current["canonical"]
                or current["excerpt"] != data["messages"][-1]["content"]
                or current["source_session_uid"] != "session:generic:" + data["session_id"]):
            raise RuntimeError("生效结论或来源与本次会话不符")
        print("复核后", current["excerpt"])
        print("来源", current["source_session"])
        if previous:
            old, = [row for row in recall("--include-all") if row["uid"] == previous]
            if old["status"] != "superseded" or old["canonical"]:
                raise RuntimeError("旧版仍然生效")
            print("旧版", old["status"], old["excerpt"])
        previous = current["uid"]
    print("\n" + cli("doctor", "--strict"))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="obb-demo-") as work:
        demo(Path(work) / "vault")
