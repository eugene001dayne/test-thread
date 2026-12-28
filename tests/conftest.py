import pytest

HIDDEN_SETTINGS = (
    "JUDGE_PROVIDER",
    "JUDGE_MODEL",
    "JUDGE_API_KEY",
    "JUDGE_BASE_URL",
    "JUDGE_TIMEOUT",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "ALLOW_PRIVATE_TARGETS",
    "TESTTHREAD_API_KEY",
    "TESTTHREAD_AUTH_DISABLED",
    "TESTTHREAD_SIGNING_KEY",
    "TESTTHREAD_ATTEST",
)


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    """main.py loads .env at import; tests must never inherit real settings from it."""
    for name in HIDDEN_SETTINGS:
        monkeypatch.delenv(name, raising=False)
    # Most tests call routes directly. The auth tests switch this off and set a key.
    monkeypatch.setenv("TESTTHREAD_AUTH_DISABLED", "true")


@pytest.fixture(autouse=True)
def isolated_store(monkeypatch, tmp_path):
    """Every test gets its own empty database file, never a real one."""
    from testthread import server as main

    monkeypatch.setenv("TESTTHREAD_DB", str(tmp_path / "testthread.db"))
    monkeypatch.setattr(main, "_store", None, raising=False)
    yield
    store = getattr(main, "_store", None)
    if store is not None:
        store.close()