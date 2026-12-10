import os
import sys

import pytest
import uvicorn

from testthread import cli
from testthread import server as main

GOOD_KEY = "k" * 16


@pytest.fixture
def started(monkeypatch):
    """Stands in for uvicorn.run: records how the server would have been started."""
    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append({"app": app, **kw}))
    return calls


@pytest.fixture
def secured(monkeypatch):
    monkeypatch.delenv("TESTTHREAD_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("TESTTHREAD_API_KEY", GOOD_KEY)


# ---- starting the server

def test_serve_starts_the_app_on_this_computer_by_default(started, secured):
    cli.main(["serve"])
    assert started == [{"app": main.app, "host": "127.0.0.1", "port": 8000}]


def test_host_and_port_can_be_chosen(started, secured):
    cli.main(["serve", "--host", "0.0.0.0", "--port", "9100"])
    assert (started[0]["host"], started[0]["port"]) == ("0.0.0.0", 9100)


@pytest.mark.parametrize("port", ["0", "70000", "eighty"])
def test_a_port_that_cannot_exist_is_refused(started, port):
    with pytest.raises(SystemExit) as info:
        cli.main(["serve", "--port", port])
    assert info.value.code == 2
    assert started == []


def test_no_command_shows_usage_and_starts_nothing(started, capsys):
    with pytest.raises(SystemExit) as info:
        cli.main([])
    assert info.value.code == 2
    assert "serve" in capsys.readouterr().err
    assert started == []


# ---- what it prints before starting

def test_it_says_where_the_database_lives(started, secured, capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("TESTTHREAD_DB", str(tmp_path / "my.db"))
    cli.main(["serve"])
    assert f"Database: {tmp_path / 'my.db'}" in capsys.readouterr().out


def test_the_default_database_is_shown_as_a_full_path(started, secured, capsys, tmp_path, monkeypatch):
    monkeypatch.delenv("TESTTHREAD_DB", raising=False)
    monkeypatch.chdir(tmp_path)
    cli.main(["serve"])
    assert f"Database: {os.path.join(str(tmp_path), 'testthread.db')}" in capsys.readouterr().out


def test_it_says_where_to_reach_the_server(started, secured, capsys):
    cli.main(["serve", "--port", "9100"])
    assert "http://127.0.0.1:9100" in capsys.readouterr().out


def test_a_safe_setup_prints_no_warnings(started, secured, capsys):
    cli.main(["serve"])
    assert "WARNING" not in capsys.readouterr().out


def test_it_warns_when_authentication_is_off(started, capsys, monkeypatch):
    monkeypatch.setenv("TESTTHREAD_AUTH_DISABLED", "true")
    cli.main(["serve"])
    assert "WARNING: authentication is OFF" in capsys.readouterr().out


def test_it_warns_when_no_api_key_is_set(started, capsys, monkeypatch):
    monkeypatch.delenv("TESTTHREAD_AUTH_DISABLED", raising=False)
    cli.main(["serve"])
    out = capsys.readouterr().out
    assert "WARNING: TESTTHREAD_API_KEY is not set" in out
    assert "503" in out


def test_it_warns_when_the_api_key_is_too_short(started, capsys, monkeypatch):
    monkeypatch.delenv("TESTTHREAD_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("TESTTHREAD_API_KEY", "short")
    cli.main(["serve"])
    out = capsys.readouterr().out
    assert "WARNING: TESTTHREAD_API_KEY is too short" in out
    assert "short" not in out.replace("too short", "")  # never prints the key itself


def test_it_warns_when_private_targets_are_allowed(started, secured, capsys, monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_TARGETS", "true")
    cli.main(["serve"])
    assert "WARNING: ALLOW_PRIVATE_TARGETS is on" in capsys.readouterr().out


def test_it_warns_when_other_machines_can_reach_it(started, secured, capsys):
    cli.main(["serve", "--host", "0.0.0.0"])
    assert "WARNING: other machines on your network can reach this server" in capsys.readouterr().out


# ---- running without the server's extra packages

def test_a_missing_server_package_says_how_to_install_it(started, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "uvicorn", None)  # makes "import uvicorn" fail
    with pytest.raises(SystemExit) as info:
        cli.main(["serve"])
    assert info.value.code == 1
    err = capsys.readouterr().err
    assert "uvicorn" in err
    assert 'pip install "testthread[server]"' in err
