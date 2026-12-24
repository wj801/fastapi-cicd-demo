"""GitHub Actions Windows CD: build an isolated release and switch the local scheduled task."""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from windows_tasks import export_task, register_task, start_task, stop_task, task_xml

TASK_NAME = "FastApiGitHubCD"
PORT = 8140


def read_json(url: str, timeout: float = 1.5) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.load(response)


def current_user_sid() -> str:
    output = subprocess.check_output(["whoami", "/user"], text=True)
    match = re.search(r"S-1-\d+(?:-\d+)+", output)
    if not match:
        raise RuntimeError("Could not determine current user SID")
    return match.group(0)


def wait_port_free(port: int = PORT, timeout: float = 15) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return
        time.sleep(0.25)
    raise RuntimeError(f"Port {port} is still occupied")


def wait_health(commit: str, port: int = PORT, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            health = read_json(f"http://127.0.0.1:{port}/health")
            version = read_json(f"http://127.0.0.1:{port}/version")
            if health == {"status": "ok"} and version.get("commit") == commit:
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    raise RuntimeError(f"Service did not become healthy for commit {commit}")


def activate_release(root: Path, release: Path, config: dict, user_sid: str) -> None:
    previous_task = export_task(TASK_NAME)
    state_file = root / "current.json"
    previous = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else None
    xml_path = release / "task.xml"
    xml_path.write_bytes(
        task_xml(
            release / ".venv" / "Scripts" / "pythonw.exe",
            f'"{release / "serve_windows.py"}"',
            release,
            user_sid,
        )
    )
    backup = release / "previous-task.xml"
    if previous_task:
        backup.write_bytes(previous_task)
    try:
        if previous_task:
            stop_task(TASK_NAME)
        wait_port_free()
        register_task(TASK_NAME, xml_path)
        start_task(TASK_NAME)
        wait_health(config["commit"])
        pending = root / "current.pending.json"
        pending.write_text(json.dumps(config, indent=2), encoding="utf-8")
        pending.replace(state_file)
    except Exception:
        stop_task(TASK_NAME)
        if previous_task:
            wait_port_free()
            register_task(TASK_NAME, backup)
            start_task(TASK_NAME)
            if previous:
                wait_health(previous["commit"])
            print("Restored the previous scheduled service after deployment failure", flush=True)
        raise


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("This script requires Windows")
    commit = os.environ.get("APP_COMMIT", "")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit("APP_COMMIT must be a full 40-character Git SHA")

    source = Path(__file__).resolve().parents[1]
    root = Path(os.environ.get("FASTAPI_CD_ROOT", os.environ["LOCALAPPDATA"] + r"\FastApiGitHubCD"))
    root.mkdir(parents=True, exist_ok=True)
    release = root / "releases" / f"{commit[:12]}-{uuid.uuid4().hex[:8]}"
    release.mkdir(parents=True)

    python = release / ".venv" / "Scripts" / "python.exe"
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PIP_INDEX_URL"] = "https://pypi.tuna.tsinghua.edu.cn/simple"
    env["APP_COMMIT"] = commit

    def run(*args: str) -> None:
        subprocess.run([str(arg) for arg in args], check=True, cwd=release, env=env)

    run(sys.executable, "-m", "venv", release / ".venv")
    run(python, "-m", "pip", "install", "--upgrade", "pip")
    run(python, "-m", "pip", "install", "-r", source / "requirements-ci.lock")
    run(python, "-m", "build", "--no-isolation", "--wheel", "--outdir", release / "dist", source)
    wheels = list((release / "dist").glob("*.whl"))
    if len(wheels) != 1:
        raise RuntimeError("Expected exactly one built wheel")
    run(python, "-m", "pip", "install", "--force-reinstall", "--no-deps", wheels[0])
    run(python, "-m", "pip", "check")
    run(python, "-m", "pytest", "-q", source / "tests")
    run(python, source / "scripts" / "smoke_test.py")

    for name in ("serve_windows.py", "windows_tasks.py"):
        shutil.copy2(source / "scripts" / name, release / name)

    config = {
        "commit": commit,
        "release": str(release),
        "runtime_root": str(root),
        "port": PORT,
        "url": f"http://127.0.0.1:{PORT}",
        "deployed_at": datetime.now(timezone.utc).isoformat(),
    }
    (release / "release.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    activate_release(root, release, config, current_user_sid())
    print(f"Deployed {commit} to {config['url']} (Scheduled Task: {TASK_NAME})", flush=True)


if __name__ == "__main__":
    main()
