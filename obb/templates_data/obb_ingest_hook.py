"""Lifecycle hook copied into a host project by the user."""

import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    try:
        payload = json.load(sys.stdin)
        vault_path = os.environ.get("OBB_VAULT")
        source_path = payload.get("transcript_path")
        if not vault_path or not isinstance(source_path, str) or not source_path:
            return
        vault = Path(vault_path).expanduser().resolve()
        if not (vault / ".obb.json").is_file():
            return
        source = Path(source_path).expanduser().resolve()
        if not source.is_file() or source.suffix.lower() != ".jsonl":
            return
        if os.name == "nt":
            detach = {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
        else:
            detach = {"start_new_session": True}
        subprocess.Popen(
            [sys.executable, "-m", "obb", "ingest", str(vault), "--host", sys.argv[1],
             "--source", str(source)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detach,
        )
    except (OSError, ValueError, AttributeError):
        return


if __name__ == "__main__":
    main()
