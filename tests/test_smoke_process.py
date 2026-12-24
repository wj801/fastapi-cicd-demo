"""Exercise real processes and Windows file locks from the deployment smoke check."""

import importlib
import json
import multiprocessing
import re
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest


@pytest.fixture
def smoke(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("smoke_test")


def test_stop_waits_for_real_server_and_releases_log(smoke, tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = multiprocessing.get_context("spawn").Process(
        target=smoke.serve, args=(port, str(tmp_path)),
    )
    process.start()
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                    assert json.load(response) == {"status": "ok"}
                break
            except (urllib.error.URLError, TimeoutError):
                assert process.is_alive(), "Server exited before becoming ready"
                assert time.monotonic() < deadline, "Server startup timed out"
                time.sleep(0.1)
        log = tmp_path / "uvicorn.log"
        server_pid = re.search(r"Started server process \[(\d+)\]", log.read_text(encoding="utf-8"))
        assert server_pid and int(server_pid.group(1)) == process.pid
    finally:
        smoke.stop_server(process)
    with socket.socket() as sock:
        sock.settimeout(1)
        assert sock.connect_ex(("127.0.0.1", port)) != 0
    # Windows rejects this operation if any process still owns the log handle.
    log.rename(tmp_path / "closed.log")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file sharing semantics")
def test_cleanup_retries_a_transient_file_lock(smoke, tmp_path):
    directory = tempfile.TemporaryDirectory(dir=tmp_path)
    log = (Path(directory.name) / "uvicorn.log").open("w", encoding="utf-8")
    release = threading.Timer(0.3, log.close)
    release.start()
    try:
        smoke.cleanup_directory(directory)
        assert not Path(directory.name).exists()
    finally:
        release.join()
        log.close()
        directory.cleanup()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file sharing semantics")
def test_cleanup_does_not_hide_a_persistent_file_lock(smoke, tmp_path):
    directory = tempfile.TemporaryDirectory(dir=tmp_path)
    try:
        with (Path(directory.name) / "uvicorn.log").open("w", encoding="utf-8"):
            with pytest.raises(PermissionError) as error:
                smoke.cleanup_directory(directory, timeout=0.2)
            assert error.value.winerror == 32
    finally:
        directory.cleanup()
