"""Lifecycle hook copied into a host project by the user."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def _receipt(vault, source, host, state, attempt, code=None):
    """One local status per host and transcript, without paths, text or CLI output."""
    directory = (vault / ".obb-cache" / "hooks").resolve()
    if not directory.is_relative_to(vault):
        raise ValueError("invalid receipt directory")
    directory.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(os.fsencode(source)).hexdigest()[:24]
    data = {"host": host, "state": state, "attempt": attempt, "exit_code": code,
            "time": datetime.now(timezone.utc).isoformat()}
    with tempfile.NamedTemporaryFile(dir=directory, mode="w", encoding="utf-8", delete=False) as temp:
        json.dump(data, temp)
    try:
        os.replace(temp.name, directory / f"{host}-{key}.json")
    finally:
        Path(temp.name).unlink(missing_ok=True)


def worker(vault, source, host):
    """Detached importer. Allow a live transcript to finish flushing before reading."""
    # Compare resolved paths throughout, including Windows short-name aliases.
    vault, source = vault.resolve(), source.resolve()
    command = [sys.executable, "-m", "obb", "ingest", str(vault), "--host", host, "--source", str(source)]
    if os.environ.get("OBB_AUTO_DISTILL") == "1":
        command.append("--distill")
    for attempt, delay in enumerate((0.35, 1, 3), 1):
        time.sleep(delay)
        try:
            before = source.stat().st_mtime_ns
            result = subprocess.run(
                command,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=120,
            )
            code = result.returncode
            if code == 0 and source.stat().st_mtime_ns == before:
                _receipt(vault, source, host, "ok", attempt, code)
                return
        except (OSError, subprocess.TimeoutExpired):
            code = None
        _receipt(vault, source, host, "failed" if attempt == 3 else "retrying", attempt, code)


def main():
    try:
        if len(sys.argv) == 5 and sys.argv[1] == "--worker" and sys.argv[2] in ("codex", "claude"):
            worker(Path(sys.argv[3]), Path(sys.argv[4]), sys.argv[2])
            return
        if len(sys.argv) != 2 or sys.argv[1] not in ("codex", "claude"):
            raise ValueError("invalid host")
        host = sys.argv[1]
        vault_path = os.environ.get("OBB_VAULT")
        if not vault_path:
            return
        payload = json.load(getattr(sys.stdin, "buffer", sys.stdin))
        source_path = payload.get("transcript_path")
        if not source_path:
            return
        if not isinstance(source_path, str):
            raise ValueError("invalid path")
        vault = Path(vault_path).expanduser().resolve()
        if not (vault / ".obb.json").is_file():
            raise ValueError("invalid vault")
        source = Path(source_path).expanduser().resolve()
        if source.suffix.lower() != ".jsonl":
            raise ValueError("invalid transcript")
        _receipt(vault, source, host, "queued", 0)
        if os.name == "nt":
            detach = {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
        else:
            detach = {"start_new_session": True}
        try:
            subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--worker", host, str(vault), str(source)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detach,
            )
        except OSError:
            _receipt(vault, source, host, "failed", 0)
            raise
    except (OSError, ValueError, AttributeError):
        print("obb: hook failed. Check UTF-8 JSON, OBB_VAULT and .obb-cache/hooks.", file=sys.stderr)


if __name__ == "__main__":
    main()
