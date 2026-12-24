"""GitHub Actions Linux CD: build an isolated release and switch the systemd service."""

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

UNIT = "fastapi-github-cd.service"
PORT = 8140


def read_json(url: str, timeout: float = 1.5) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.load(response)


def wait_health(commit: str, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            health = read_json(f"http://127.0.0.1:{PORT}/health")
            version = read_json(f"http://127.0.0.1:{PORT}/version")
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
    target = release.resolve(strict=True)
    if target.parent != (root / "releases").resolve():
        raise ValueError("Release must be an immediate child of releases/")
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
            raise RuntimeError("Previous release is outside releases/")
        previous_config = json.loads((previous / "release.json").read_text(encoding="utf-8"))
    switch_link(root, release)
    try:
        service_command("restart")
        wait_health(config["commit"])
        pending = root / "current.pending.json"
        pending.write_text(json.dumps(config, indent=2), encoding="utf-8")
        pending.replace(root / "current.json")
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


def main() -> None:
    if sys.platform != "linux":
        raise SystemExit("This script requires Linux")
    commit = os.environ.get("APP_COMMIT", "")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit("APP_COMMIT must be a full 40-character Git SHA")

    source = Path(__file__).resolve().parents[1]
    root = Path(os.environ.get("FASTAPI_CD_ROOT", "/opt/fastapi-github-cd"))
    root.mkdir(parents=True, exist_ok=True)
    (root / "releases").mkdir(exist_ok=True)
    release = root / "releases" / f"{commit[:12]}-{uuid.uuid4().hex[:8]}"
    release.mkdir(parents=True)

    python = release / ".venv" / "bin" / "python"
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PIP_INDEX_URL"] = "https://pypi.tuna.tsinghua.edu.cn/simple"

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

    config = {
        "commit": commit,
        "release": str(release),
        "port": PORT,
        "deployed_at": datetime.now(timezone.utc).isoformat(),
    }
    (release / "release.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    (release / "release.env").write_text(f"APP_COMMIT={commit}\n", encoding="utf-8")
    activate_release(root, release, config)
    print(f"Deployed {commit} to cloud port {PORT} ({UNIT})", flush=True)


if __name__ == "__main__":
    main()
