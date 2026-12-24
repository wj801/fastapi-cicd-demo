"""Wait until the deployed local service is healthy and reports the expected commit."""

import json
import os
import sys
import time
import urllib.request


def main() -> None:
    commit = os.environ.get("APP_COMMIT", "")
    port = int(os.environ.get("PORT", "8140"))
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                health = json.load(response)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/version", timeout=1) as response:
                version = json.load(response)
            if health == {"status": "ok"} and (not commit or version.get("commit") == commit):
                print(f"Healthy: {version}", flush=True)
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    raise SystemExit(f"Service did not become healthy for commit {commit}")


if __name__ == "__main__":
    main()
