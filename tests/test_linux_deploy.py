"""Verify release switching without calling the machine's real service manager."""

import importlib
import json
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux deployment symlinks")


@pytest.fixture
def deploy(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("deploy_linux")


def release(root, name):
    target = root / "releases" / name
    target.mkdir(parents=True)
    config = {"commit": name, "release": str(target)}
    (target / "release.json").write_text(json.dumps(config), encoding="utf-8")
    return target, config


def test_failed_health_restores_previous_release(deploy, tmp_path, monkeypatch):
    old, old_config = release(tmp_path, "old")
    new, new_config = release(tmp_path, "new")
    (tmp_path / "current").symlink_to(old, target_is_directory=True)
    state = tmp_path / "current.json"
    state.write_text(json.dumps(old_config), encoding="utf-8")
    restarts = []
    monkeypatch.setattr(deploy, "service_command", lambda action: restarts.append(action))

    def health(commit):
        if commit == "new":
            raise RuntimeError("Unhealthy new release")
        assert (tmp_path / "current").resolve() == old

    monkeypatch.setattr(deploy, "wait_health", health)
    with pytest.raises(RuntimeError, match="Unhealthy new release"):
        deploy.activate_release(tmp_path, new, new_config)
    assert (tmp_path / "current").resolve() == old
    assert json.loads(state.read_text(encoding="utf-8")) == old_config
    assert restarts == ["restart", "restart"]


def test_failed_first_release_stops_service(deploy, tmp_path, monkeypatch):
    new, config = release(tmp_path, "new")
    actions = []
    monkeypatch.setattr(deploy, "service_command", lambda action: actions.append(action))

    def health(commit):
        raise RuntimeError("Startup failed")

    monkeypatch.setattr(deploy, "wait_health", health)
    with pytest.raises(RuntimeError, match="Startup failed"):
        deploy.activate_release(tmp_path, new, config)
    assert not (tmp_path / "current").is_symlink()
    assert not (tmp_path / "current.json").exists()
    assert actions == ["restart", "stop"]


def test_success_records_verified_release(deploy, tmp_path, monkeypatch):
    new, config = release(tmp_path, "new")
    monkeypatch.setattr(deploy, "service_command", lambda action: None)
    monkeypatch.setattr(deploy, "wait_health", lambda commit: None)
    deploy.activate_release(tmp_path, new, config)
    assert (tmp_path / "current").resolve() == new
    assert json.loads((tmp_path / "current.json").read_text(encoding="utf-8")) == config
