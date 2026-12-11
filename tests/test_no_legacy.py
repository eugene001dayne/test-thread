import os
from pathlib import Path

from testthread import server as main

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "tests", "__pycache__", ".pytest_cache"}
TEXT_SUFFIXES = {".py", ".md", ".yaml", ".yml", ".txt", ".toml", ".json", ".js", ".ts", ".example"}


def project_files():
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.endswith(".egg-info")]
        for name in files:
            path = Path(folder) / name
            if name == "CHANGELOG.md":
                continue  # the changelog is history: it may say what was removed
            if path.suffix in TEXT_SUFFIXES or name == "Procfile":
                yield path


def test_the_old_supabase_helper_is_gone():
    leftovers = [name for name in ("db", "HEADERS", "SUPABASE_URL", "SUPABASE_KEY") if hasattr(main, name)]
    assert leftovers == []


def test_no_project_file_still_mentions_supabase():
    mentions = [
        str(path.relative_to(ROOT))
        for path in project_files()
        if "supabase" in path.read_text(encoding="utf-8", errors="ignore").lower()
    ]
    assert mentions == []


def test_env_example_documents_where_the_database_lives():
    assert "TESTTHREAD_DB=" in (ROOT / ".env.example").read_text(encoding="utf-8")
