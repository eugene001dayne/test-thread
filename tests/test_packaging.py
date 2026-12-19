import ast
import re
import sys
from pathlib import Path

import pytest

tomllib = pytest.importorskip("tomllib")  # Python 3.11+; the install check in CI covers older versions

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def pyproject():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


@pytest.fixture
def project(pyproject):
    return pyproject["project"]


def names(requirements):
    return {re.split(r"[\s<>=!~;\[]", r, maxsplit=1)[0].lower() for r in requirements}


def test_the_old_setup_files_are_gone():
    assert not (ROOT / "setup.py").exists()
    assert not (ROOT / "requirements.txt").exists()


def test_the_client_needs_only_httpx(project):
    assert names(project["dependencies"]) == {"httpx"}


def test_the_server_extra_lists_what_the_server_needs(project):
    assert names(project["optional-dependencies"]["server"]) == {
        "fastapi", "uvicorn", "pydantic", "apscheduler", "slowapi", "cryptography",
    }


def test_the_scheduler_stays_on_the_version_the_code_was_written_for(project):
    (scheduler,) = [r for r in project["optional-dependencies"]["server"] if r.startswith("apscheduler")]
    assert "<4" in scheduler


def test_testthread_serve_is_a_command(project):
    assert project["scripts"]["testthread"] == "testthread.cli:main"


def test_only_the_package_is_shipped_not_the_tests(pyproject):
    assert pyproject["tool"]["setuptools"]["packages"]["find"]["include"] == ["testthread*"]


def test_the_supported_python_versions_are_declared(project):
    assert project["requires-python"] == ">=3.10"


def third_party_imports():
    found = set()
    for path in (ROOT / "testthread").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.add(node.module.split(".")[0])
    return {name for name in found if name not in sys.stdlib_module_names and name != "testthread"}


def test_every_package_the_code_imports_is_declared(project):
    declared = names(project["dependencies"]) | names(project["optional-dependencies"]["server"])
    assert third_party_imports() - declared == set()


def test_the_dev_requirements_install_the_package_itself():
    lines = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").split()
    assert ".[server]" in " ".join(lines)


def test_no_file_contains_text_that_looks_like_a_real_secret():
    """Test keys are written in two pieces so scanners (and GitHub) don't mistake them for leaks."""
    import os

    from testthread.pii import API_KEY

    suffixes = {".py", ".md", ".yml", ".yaml", ".toml", ".txt", ".example", ".js", ".json"}
    skip = {".git", ".venv", "venv", "node_modules", "build", "dist", "__pycache__", ".pytest_cache"}
    leaks = []
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in skip and not d.endswith(".egg-info")]
        for name in files:
            path = Path(folder) / name
            if path.suffix in suffixes and API_KEY.search(path.read_text(encoding="utf-8", errors="ignore")):
                leaks.append(str(path.relative_to(ROOT)))
    assert leaks == []
