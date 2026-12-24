"""Build and verify a release, then switch the dedicated Linux systemd service."""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

UNIT = "wl814-fastapi.service"
PORT = 8140


def read_json(url: str, *, token: str | None = None, timeout: float = 10) -> dict:
    headers = {"Authorization": "token " + token} if token else {}
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def wait_health(commit: str, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            health = read_json(f"http://127.0.0.1:{PORT}/health", timeout=1)
            version = read_json(f"http://127.0.0.1:{PORT}/version", timeout=1)
            if health == {"status": "ok"} and version.get("commit") == commit:
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    raise RuntimeError(f"Service did not become healthy for {commit}")


def service_command(action: str) -> None:
    if action not in {"restart", "stop"}:
        raise ValueError("Unsupported service action")
    subprocess.run(["sudo", "-n", "/usr/bin/systemctl", action, UNIT], check=True, timeout=60)


def switch_link(root: Path, release: Path) -> None:
    releases = (root / "releases").resolve()
    target = release.resolve(strict=True)
    if target.parent != releases:
        raise ValueError("Release must be an immediate child of the releases directory")
    pending = root / (".current-" + uuid.uuid4().hex)
    pending.symlink_to(target, target_is_directory=True)
    try:
        pending.replace(root / "current")
    finally:
        pending.unlink(missing_ok=True)


def activate_release(root: Path, release: Path, config: dict) -> None:
    current = root / "current"
    if current.exists() and not current.is_symlink():
        raise RuntimeError("Refusing to replace a current path that is not a symlink")
    previous = current.resolve(strict=True) if current.is_symlink() else None
    previous_config = None
    if previous:
        if previous.parent != (root / "releases").resolve():
            raise RuntimeError("Previous release is outside the managed releases directory")
        previous_config = json.loads((previous / "release.json").read_text(encoding="utf-8"))
    switch_link(root, release)
    try:
        service_command("restart")
        wait_health(config["commit"])
        pending_state = root / "current.pending.json"
        pending_state.write_text(json.dumps(config, indent=2), encoding="utf-8")
        pending_state.replace(root / "current.json")
    except Exception:
        if previous:
            switch_link(root, previous)
            service_command("restart")
            wait_health(previous_config["commit"])
            print("Restored the previous cloud release", flush=True)
        else:
            service_command("stop")
            current.unlink()
        raise


def deploy(root: Path, commit: str) -> None:
    source = Path(__file__).resolve().parents[1]
    token = os.environ["SOURCE_TOKEN"]
    server = os.environ["GITEA_SERVER"].rstrip("/")
    repository = os.environ["GITEA_REPOSITORY"]
    branch_url = f"{server}/api/v1/repos/{repository}/branches/main"
    if read_json(branch_url, token=token)["commit"]["id"] != commit:
        print("Skipped an outdated commit: main has a newer push", flush=True)
        return
    release = root / "releases" / f"{commit[:12]}-{uuid.uuid4().hex[:8]}"
    release.mkdir(parents=True)
    python = release / ".venv" / "bin" / "python"
    uv = os.environ["WL814_UV"]
    child_env = {key: value for key, value in os.environ.items()
                 if not any(marker in key.upper() for marker in ("TOKEN", "SECRET", "PASSWORD"))}
    child_env.pop("PYTHONPATH", None)
    child_env["UV_LINK_MODE"] = "copy"
    child_env["UV_DEFAULT_INDEX"] = "https://pypi.tuna.tsinghua.edu.cn/simple"

    def run(*args) -> None:
        subprocess.run(list(map(str, args)), cwd=release, env=child_env, check=True)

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
    config = {"commit": commit, "release": str(release), "port": PORT,
              "deployed_at": datetime.now(timezone.utc).isoformat()}
    (release / "release.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    (release / "release.env").write_text(f"APP_COMMIT={commit}\n", encoding="utf-8")
    if read_json(branch_url, token=token)["commit"]["id"] != commit:
        print("Skipped switching: main changed while the release was prepared", flush=True)
        return
    activate_release(root, release, config)
    print(f"Deployed {commit} to cloud port {PORT} ({UNIT})", flush=True)


if __name__ == "__main__":
    if sys.platform != "linux":
        raise SystemExit("Cloud deployment requires Linux")
    import fcntl

    commit = os.environ["GITEA_COMMIT"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit("Expected a full Git SHA-1 commit id")
    root = Path(os.environ["WL814_RUNTIME_ROOT"]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        deploy(root, commit)
