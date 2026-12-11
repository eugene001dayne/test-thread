import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import testthread
from testthread import server

ROOT = Path(__file__).resolve().parent.parent
VERSION = re.compile(r"\d+\.\d+\.\d+")


def read(*parts):
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


# ---- one place for the version

def test_the_package_has_a_version():
    assert VERSION.fullmatch(testthread.__version__)


def test_the_build_reads_the_version_from_the_package():
    tomllib = pytest.importorskip("tomllib")
    config = tomllib.loads(read("pyproject.toml"))
    assert "version" not in config["project"]
    assert "version" in config["project"]["dynamic"]
    assert config["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "testthread.__version__"}


def test_the_server_reports_the_same_version():
    assert server.app.version == testthread.__version__
    assert TestClient(server.app).get("/").json()["version"] == testthread.__version__


def test_the_changelog_starts_with_this_version():
    first = re.search(r"^## \[(\d+\.\d+\.\d+)\]", read("CHANGELOG.md"), re.MULTILINE)
    assert first is not None
    assert first.group(1) == testthread.__version__


# ---- publishing

def test_the_release_workflow_publishes_without_a_stored_password():
    text = read(".github", "workflows", "publish.yml")
    assert "release:" in text and "published" in text
    assert "id-token: write" in text            # PyPI trusted publishing
    assert "pypa/gh-action-pypi-publish" in text
    assert "environment: pypi" in text
    assert "password:" not in text and "PYPI_TOKEN" not in text and "secrets." not in text


def run_tag_check(tag):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_release_tag.py"), tag],
        capture_output=True, text=True, cwd=ROOT,
    )


@pytest.mark.parametrize("prefix", ["", "v"])
def test_a_tag_that_matches_the_version_is_accepted(prefix):
    assert run_tag_check(prefix + testthread.__version__).returncode == 0


@pytest.mark.parametrize("tag", ["v0.0.1", "9.9.9", "latest", ""])
def test_any_other_tag_is_refused_with_both_versions_named(tag):
    result = run_tag_check(tag)
    assert result.returncode == 1
    assert testthread.__version__ in result.stderr


# ---- the npm client moves in step with the Python package

def test_the_npm_client_has_the_same_version():
    manifest = json.loads(read("testthread-js", "package.json"))
    assert manifest["version"] == testthread.__version__


def test_the_npm_workflow_publishes_without_a_stored_token():
    text = read(".github", "workflows", "publish-npm.yml")
    assert "release:" in text and "workflow_dispatch:" in text
    assert "id-token: write" in text            # npm trusted publishing
    assert "npm stage publish" in text          # npm's trusted publishers default to stage-only
    assert "run: npm publish" not in text       # direct publishing is not allowed for them
    assert "environment: npm" in text
    for secret in ("NPM_TOKEN", "NODE_AUTH_TOKEN", "secrets."):
        assert secret not in text


def test_the_npm_client_is_tested_in_ci():
    text = read(".github", "workflows", "ci.yml")
    assert "working-directory: testthread-js" in text
    assert "npm test" in text
