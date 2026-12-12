"""用两份合成会话模拟人工复核，在临时库中验证修订和召回。"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
QUERY = "周报周几交"


def demo(vault):
    def cli(command, *args):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "obb", command, str(vault), *args],
            cwd=HERE.parents[1], capture_output=True, encoding="utf-8", timeout=30,
        )
        if result.returncode:
            raise RuntimeError(result.stderr or result.stdout)
        return result.stdout.strip()

    def recall(*options):
        return json.loads(cli("recall", QUERY, "--json", "--top", "20", *options))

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

        revision = ["--supersedes", previous] if previous else []
        published = cli("promote", candidate.removeprefix("created "), "--to", "memory", *revision)
        print(published.rsplit(" (", 1)[0])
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
