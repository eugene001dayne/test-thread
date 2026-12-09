import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MODULES = ["server", "store", "netguard", "outbound", "envfile", "cors_config", "pii", "cli"]
LOOSE = ["main.py", "store.py", "netguard.py", "outbound.py", "envfile.py", "cors_config.py", "pii.py", "cli.py", "judge"]


def run_python(*args, cwd=ROOT, env=None):
    return subprocess.run(
        [sys.executable, *args], capture_output=True, text=True, cwd=cwd, env=env, timeout=120
    )


@pytest.mark.parametrize("name", MODULES)
def test_each_server_module_lives_inside_the_package(name):
    importlib.import_module(f"testthread.{name}")


def test_the_judge_lives_inside_the_package():
    importlib.import_module("testthread.judge.core")


@pytest.mark.parametrize("name", LOOSE)
def test_nothing_is_left_loose_at_the_top_of_the_repo(name):
    assert not (ROOT / name).exists()


def test_the_package_can_be_run_as_a_command():
    result = run_python("-m", "testthread", "--help")
    assert result.returncode == 0
    assert "serve" in result.stdout


def test_the_client_alone_does_not_pull_in_the_server():
    code = (
        "import sys, testthread\n"
        "loaded = [m for m in ('fastapi', 'uvicorn', 'apscheduler', 'slowapi') if m in sys.modules]\n"
        "assert not loaded, loaded"
    )
    result = run_python("-c", code)
    assert result.returncode == 0, result.stderr


def test_settings_come_from_the_env_file_in_the_folder_you_run_in(tmp_path):
    (tmp_path / ".env").write_text(f"TESTTHREAD_DB={tmp_path / 'x.db'}\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "TESTTHREAD_DB"}
    env["PYTHONPATH"] = str(ROOT)
    code = "import os, testthread.server; print(os.environ.get('TESTTHREAD_DB'))"
    result = run_python("-c", code, cwd=tmp_path, env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(tmp_path / "x.db")
