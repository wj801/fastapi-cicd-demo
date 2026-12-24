"""Build an isolated release, verify it, switch the scheduled service, and roll back on failure."""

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

TASK_NAME = "WL814-FastAPI"
PORT = 8140


def read_json(url: str, *, token: str | None = None, timeout: float = 10) -> dict:
    headers = {"Authorization": "token " + token} if token else {}
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as response:
        return json.load(response)


def wait_health(commit: str, port: int = PORT, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            health = read_json(f"http://127.0.0.1:{port}/health", timeout=1)
            version = read_json(f"http://127.0.0.1:{port}/version", timeout=1)
            if health == {"status": "ok"} and version["commit"] == commit:
                return
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.5)
    raise RuntimeError(f"The service did not become healthy for commit {commit}")


def wait_port_free(port: int = PORT) -> None:
    for _ in range(40):
        with socket.socket() as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return
        time.sleep(0.25)
    raise RuntimeError(f"Port {port} remains occupied; refusing to stop an unidentified process")


def activate_release(root: Path, release: Path, config: dict, user_sid: str,
                     *, task_name: str = TASK_NAME, port: int = PORT) -> None:
    previous_task = export_task(task_name)
    state_file = root / "current.json"
    previous = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else None
    xml_path = release / "task.xml"
    xml_path.write_bytes(task_xml(release / ".venv" / "Scripts" / "pythonw.exe",
                                 f'"{release / "serve_windows.py"}"', release, user_sid))
    # Keep a durable copy of the old definition before touching the running service.
    backup = release / "previous-task.xml"
    if previous_task:
        backup.write_bytes(previous_task)
    try:
        if previous_task:
            stop_task(task_name)
        wait_port_free(port)
        register_task(task_name, xml_path)
        start_task(task_name)
        wait_health(config["commit"], port)
        pending = root / "current.pending.json"
        pending.write_text(json.dumps(config, indent=2), encoding="utf-8")
        pending.replace(state_file)
    except Exception:
        stop_task(task_name)
        if previous_task:
            wait_port_free(port)
            register_task(task_name, backup)
            start_task(task_name)
            if previous:
                wait_health(previous["commit"], port)
            print("Restored the previous scheduled service after deployment failure", flush=True)
        raise


def deploy(root: Path, commit: str) -> None:
    source = Path(__file__).resolve().parents[1]
    token = os.environ["SOURCE_TOKEN"]
    repository = os.environ["GITEA_REPOSITORY"]
    server = os.environ["GITEA_SERVER"].rstrip("/")
    branch_url = f"{server}/api/v1/repos/{repository}/branches/main"
    if read_json(branch_url, token=token)["commit"]["id"] != commit:
        print("Skipped an outdated commit: main already has a newer push", flush=True)
        return
    release = root / "releases" / f"{commit[:12]}-{uuid.uuid4().hex[:8]}"
    release.mkdir(parents=True)
    python = release / ".venv" / "Scripts" / "python.exe"
    uv = os.environ["WL814_UV"]
    # Package installers and tests do not need the source-download token.
    child_env = {k: v for k, v in os.environ.items()
                 if not any(marker in k.upper() for marker in ("TOKEN", "SECRET", "PASSWORD"))}
    child_env.pop("PYTHONPATH", None)
    child_env["UV_LINK_MODE"] = "copy"
    child_env["UV_DEFAULT_INDEX"] = "https://pypi.tuna.tsinghua.edu.cn/simple"

    def run(*args: str) -> None:
        subprocess.run(list(map(str, args)), check=True, cwd=release, env=child_env)

    run(uv, "venv", "--python", sys.executable, release / ".venv")
    run(uv, "pip", "sync", "--python", python, "--require-hashes", source / "requirements-ci.lock")
    run(python, "-m", "build", "--no-isolation", "--wheel", "--outdir", release / "dist", source)
    wheels = list((release / "dist").glob("*.whl"))
    if len(wheels) != 1:
        raise RuntimeError("Expected exactly one built wheel")
    run(uv, "pip", "install", "--python", python, "--no-deps", wheels[0])
    run(uv, "pip", "check", "--python", python)
    run(python, "-m", "pytest", "-q", source / "tests")
    run(python, source / "scripts" / "smoke_test.py")
    shutil.copy2(source / "scripts" / "serve_windows.py", release / "serve_windows.py")
    config = {"commit": commit, "release": str(release), "runtime_root": str(root),
              "port": PORT, "url": f"http://127.0.0.1:{PORT}",
              "deployed_at": datetime.now(timezone.utc).isoformat()}
    (release / "release.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    if read_json(branch_url, token=token)["commit"]["id"] != commit:
        print("Skipped switching: main changed while this release was being prepared", flush=True)
        return
    activate_release(root, release, config, os.environ["WL814_USER_SID"])
    print(f"Deployed {commit} to {config['url']} (Task Scheduler: {TASK_NAME})", flush=True)


if __name__ == "__main__":
    if sys.platform != "win32":
        raise SystemExit("This deployment script requires Windows")
    import msvcrt

    commit = os.environ["GITEA_COMMIT"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit("Expected a full Git SHA-1 commit id")
    runtime = Path(os.environ["WL814_RUNTIME_ROOT"]).resolve()
    runtime.mkdir(parents=True, exist_ok=True)
    with (runtime / "deploy.lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            deploy(runtime, commit)
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
