"""Both READMEs explain the audit trail. The main one is the PyPI page; testthread-js has the npm page."""
import json
import re
from pathlib import Path

import pytest

from testthread import cli

ROOT = Path(__file__).resolve().parent.parent
PAGES = {
    "pypi": (ROOT / "README.md").read_text(encoding="utf-8"),
    "npm": (ROOT / "testthread-js" / "README.md").read_text(encoding="utf-8"),
}
JS_SOURCE = (ROOT / "testthread-js" / "index.js").read_text(encoding="utf-8")


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("phrase", [
    "## Prove the results were not edited", "testthread export", "testthread verify", "--key-id", "--head",
    "testthread.key", ".gitignore", 'pip install "testthread[verify]"', "What it cannot prove",
])
def test_each_page_explains_the_evidence(page, phrase):
    assert phrase in PAGES[page]


def test_the_npm_page_has_no_links_that_break_there():
    page = PAGES["npm"]
    assert re.findall(r"\]\((?!https?://|#|mailto:)([^)\s]+)\)", page) == []
    into_repo = re.findall(r"github(?:usercontent)?\.com/eugene001dayne/test-thread/(?:blob/|raw/)?main/([^)\s#]+)", page)
    assert "docs/attestation.md" in into_repo
    assert [path for path in into_repo if not (ROOT / path).exists()] == []


@pytest.mark.parametrize("page", PAGES)
def test_each_page_shows_the_evidence_view(page):
    assert "raw.githubusercontent.com/eugene001dayne/test-thread/main/docs/images/evidence.jpg" in PAGES[page]
    assert (ROOT / "docs" / "images" / "evidence.jpg").stat().st_size < 400_000


@pytest.mark.parametrize("page", PAGES)
def test_every_command_on_each_page_exists(page):
    parser = cli.build_parser()
    commands = set(next(a for a in parser._actions if a.dest == "command").choices)
    bash = "\n".join(re.findall(r"```bash\n(.*?)```", PAGES[page], re.DOTALL))
    used = set(re.findall(r"^testthread ([a-z]\w*)", bash, re.MULTILINE))
    assert {"export", "verify"} <= used <= commands


@pytest.mark.parametrize("page", PAGES)
def test_every_javascript_method_on_each_page_exists(page):
    code = "\n".join(re.findall(r"```(?:js|javascript)\n(.*?)```", PAGES[page], re.DOTALL))
    called = set(re.findall(r"\btt\.(\w+)\(", code))
    assert {"exportEvidence", "verifyEvidence"} <= called
    assert [name for name in called if not re.search(rf"\b{name}\(", JS_SOURCE)] == []


def test_typescript_users_see_the_new_fields():
    types = (ROOT / "testthread-js" / "index.d.ts").read_text(encoding="utf-8")
    for name in ("attestation", "hash_salt", "attestationHead", "attestationPublicKey", "exportEvidence", "verifyEvidence"):
        assert name in types


def test_both_package_listings_can_be_found_by_searching_for_an_audit_trail():
    manifest = json.loads((ROOT / "testthread-js" / "package.json").read_text(encoding="utf-8"))
    assert "audit-trail" in manifest["keywords"]
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"audit-trail"' in project and "Changelog" in project
