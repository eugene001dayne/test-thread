import ast
import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from testthread import TestThread, cli
from testthread import server

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def blocks(language):
    return re.findall(rf"```{language}\n(.*?)```", README, re.DOTALL)


# ---- nothing out of date

@pytest.mark.parametrize(
    "dead",
    ["onrender.com", "lovable.app", "railway.app", "supabase", "testthread.yml", "TESTTHREAD_SUITE_ID", "Gemini explains", "requires Gemini"],
)
def test_the_readme_mentions_no_retired_service_or_missing_file(dead):
    assert dead.lower() not in README.lower()


def test_links_and_the_image_work_on_pypi_and_npm_too():
    """Relative links break on PyPI and npm, so every link is absolute, and each one into this repo is a real file."""
    relative = re.findall(r"\]\((?!https?://|#|mailto:)([^)\s]+)\)", README)
    assert relative == []
    into_repo = re.findall(r"github(?:usercontent)?\.com/eugene001dayne/test-thread/(?:blob/|raw/)?main/([^)\s#]+)", README)
    assert "docs/images/dashboard.jpg" in into_repo and "CHANGELOG.md" in into_repo
    assert [path for path in into_repo if not (ROOT / path).exists()] == []


# ---- what a newcomer needs is there

@pytest.mark.parametrize(
    "phrase",
    ['pip install "testthread[server]"', "testthread demo", "testthread serve", "TESTTHREAD_API_KEY", "JUDGE_PROVIDER",
     "allowed_pii", "X-TestThread-Run-Id", "X-TestThread-Case-Id", "/dashboard", "http://127.0.0.1:8000"],
)
def test_the_readme_explains(phrase):
    assert phrase in README


# ---- every example is real

def test_every_testthread_command_in_the_readme_exists():
    parser = cli.build_parser()
    commands = set(next(a for a in parser._actions if a.dest == "command").choices)
    used = {m.group(1) for block in blocks("bash") for m in re.finditer(r"^testthread (\w[\w-]*)", block, re.MULTILINE)}
    assert used and used <= commands, used - commands


def test_every_python_example_is_valid_python():
    assert blocks("python")
    for block in blocks("python"):
        ast.parse(block)


def test_every_client_method_the_python_examples_call_exists():
    called = set(re.findall(r"\btt\.(\w+)\(", "\n".join(blocks("python"))))
    assert called and all(hasattr(TestThread, name) for name in called), [n for n in called if not hasattr(TestThread, n)]


def test_every_client_method_the_javascript_examples_call_exists():
    source = (ROOT / "testthread-js" / "index.js").read_text(encoding="utf-8")
    called = set(re.findall(r"\btt\.(\w+)\(", "\n".join(blocks("js") + blocks("javascript"))))
    assert called and all(re.search(rf"\b{name}\(", source) for name in called), called


def test_every_setting_the_readme_names_exists_in_the_code():
    code = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "testthread").rglob("*.py"))
    named = set(re.findall(r"\b(?:TESTTHREAD|JUDGE|GEMINI)_[A-Z_]+\b|\bALLOW_PRIVATE_TARGETS\b|\bCORS_ORIGINS\b", README))
    assert named and [n for n in named if n not in code] == []


def normal(path):
    return re.sub(r"\{[^}]+\}", "{}", path)


def test_the_route_table_lists_every_route_and_nothing_else():
    documented = {(m.group(1), normal(m.group(2))) for m in re.finditer(r"\|\s*`(GET|POST|PUT)`\s*\|\s*`([^`]+)`", README)}
    real = {
        (method, normal(route.path))
        for route in server.app.routes if isinstance(route, APIRoute)
        for method in route.methods if method != "HEAD"
    }
    assert documented == real, (documented ^ real)

