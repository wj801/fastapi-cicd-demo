"""Start the installed wheel outside the source tree and check a real HTTP request."""

import json
import multiprocessing
import os
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path


def serve(port: int, folder: str) -> None:
    """Keep the server and its log handle in the same managed process."""
    import uvicorn

    os.environ.pop("PYTHONPATH", None)
    os.chdir(folder)
    with Path("uvicorn.log").open("w", encoding="utf-8") as log:
        with redirect_stdout(log), redirect_stderr(log):
            uvicorn.run("wl814_fastapi_demo.main:app", host="127.0.0.1", port=port)


def stop_server(process) -> None:
    if process.is_alive():
        process.terminate()
    process.join(timeout=5)
    if process.is_alive():
        process.kill()
        process.join(timeout=5)
    if process.is_alive():
        raise RuntimeError("The smoke-test server did not stop")
    process.close()


def cleanup_directory(directory: tempfile.TemporaryDirectory, timeout: float = 3) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            directory.cleanup()
            return
        except OSError as exc:
            # Windows may briefly retain a file handle after process exit.
            # Other errors and persistent locks must still fail the check.
            if getattr(exc, "winerror", None) not in (32, 33) or time.monotonic() >= deadline:
                raise
            time.sleep(0.1)


def main() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    directory = tempfile.TemporaryDirectory(prefix="fastapi-smoke-")
    log_path = Path(directory.name) / "uvicorn.log"
    try:
        # spawn bypasses the Windows venv redirector, so join() waits for
        # the actual Uvicorn process, not just its short-lived launcher.
        process = multiprocessing.get_context("spawn").Process(
            target=serve, args=(port, directory.name),
        )
        process.start()
        try:
            for _ in range(60):
                if not process.is_alive():
                    raise RuntimeError("The packaged service exited before becoming ready")
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as r:
                        if r.status != 200 or json.load(r) != {"status": "ok"}:
                            raise RuntimeError("Unexpected health response")
                    print("Installed wheel started successfully; GET /health returned 200 / ok")
                    break
                except (urllib.error.URLError, TimeoutError):
                    time.sleep(0.25)
            else:
                raise RuntimeError("The packaged service did not become ready in time")
        finally:
            stop_server(process)
    except Exception:
        if log_path.exists():
            print(log_path.read_text(encoding="utf-8", errors="replace"), file=sys.stderr)
        raise
    finally:
        cleanup_directory(directory)


if __name__ == "__main__":
    main()
