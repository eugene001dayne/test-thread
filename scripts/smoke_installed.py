"""Build the package and try it the way a new user would: in a clean environment, from the built wheel.

    python -m pip install build
    python scripts/smoke_installed.py

Checks that the plain install is just the client, that the [server] extra brings the server,
that `testthread serve` really starts and answers, that the Python client can talk to it, and that the
dashboard page is inside the wheel and is served.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import venv
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8765
KEY = "smoke-test-key-0123456789"


CLIENT_CHECK = f"""
from testthread import TestThread, TestThreadError

url = "http://127.0.0.1:{PORT}"
tt = TestThread(url, api_key="{KEY}")
tt.create_suite("smoke", "http://8.8.8.8/chat", allowed_pii=["support@acme.com"])
suites = tt.list_suites()
assert [s["name"] for s in suites] == ["smoke"], suites
assert suites[0]["allowed_pii"] == ["support@acme.com"], suites
try:
    TestThread(url).list_suites()
except TestThreadError as err:
    assert err.status_code == 401, err
else:
    raise SystemExit("a request without the API key was accepted")
print("the Python client works against the installed server")
"""


def say(message):
    print(f"==> {message}", flush=True)


def run(*args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def tool(env_dir, name):
    folder = "Scripts" if os.name == "nt" else "bin"
    return Path(env_dir) / folder / (name + (".exe" if os.name == "nt" else ""))


def stop(process):
    """Stop the server and anything it started. On Windows the `testthread` command is a small launcher
    that starts Python as a child, so ending only the launcher would leave the server running."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
    else:
        process.terminate()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()


def importable(python, module):
    return subprocess.run([str(python), "-c", f"import {module}"], capture_output=True).returncode == 0


def wait_for_server(process, url, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise SystemExit("the server stopped before it answered")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                return json.load(response)
        except (urllib.error.URLError, OSError):
            time.sleep(0.5)
    raise SystemExit("the server did not answer in time")


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        work = Path(work)
        dist = work / "dist"

        say("building the wheel")
        run(sys.executable, "-m", "build", "--wheel", "--outdir", dist, ROOT, stdout=subprocess.DEVNULL)
        (wheel,) = dist.glob("testthread-*.whl")
        version = re.search(r'^__version__ = "([^"]+)"', (ROOT / "testthread" / "__init__.py").read_text(encoding="utf-8"), re.MULTILINE).group(1)
        assert wheel.name.startswith(f"testthread-{version}-"), f"built {wheel.name}, expected version {version}"

        with zipfile.ZipFile(wheel) as built:
            assert "testthread/dashboard.html" in built.namelist(), "the dashboard page is missing from the wheel"

        say("creating a clean environment")
        env_dir = work / "env"
        venv.EnvBuilder(with_pip=True).create(env_dir)
        python = tool(env_dir, "python")

        say("installing the client only")
        run(python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", wheel)
        assert importable(python, "testthread"), "the client does not import"
        assert not importable(python, "fastapi"), "the plain install pulled in the server's packages"
        plain = subprocess.run([str(tool(env_dir, "testthread")), "serve"], capture_output=True, text=True)
        assert plain.returncode == 1 and 'pip install "testthread[server]"' in plain.stderr, plain.stderr

        say("installing the server extra")
        run(python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", f"{wheel}[server]")
        assert importable(python, "fastapi")
        run(tool(env_dir, "testthread"), "--help", stdout=subprocess.DEVNULL)

        say("starting `testthread serve` from an empty folder")
        folder = work / "data"
        folder.mkdir()
        (folder / ".env").write_text(f"TESTTHREAD_API_KEY={KEY}\n", encoding="utf-8")
        environment = {k: v for k, v in os.environ.items() if not k.startswith(("TESTTHREAD_", "JUDGE_"))}
        log_path = work / "server.log"
        with open(log_path, "w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [str(tool(env_dir, "testthread")), "serve", "--port", str(PORT)],
                cwd=folder, env=environment, stdout=log, stderr=subprocess.STDOUT, text=True,
            )
            try:
                answer = wait_for_server(process, f"http://127.0.0.1:{PORT}/")
                assert answer["status"] == "running", answer
                run(python, "-c", CLIENT_CHECK, cwd=folder, env=environment)
                with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/dashboard", timeout=10) as page:
                    body = page.read().decode("utf-8")
                    assert page.status == 200 and "TestThread" in body, "the dashboard page was not served"
                    assert "script-src 'sha256-" in page.headers.get("Content-Security-Policy", ""), "the page has no safety policy"
            except BaseException:
                stop(process)
                log.flush()
                print("---- server output ----", log_path.read_text(encoding="utf-8", errors="replace"), sep="\n")
                raise
            finally:
                stop(process)
        assert (folder / "testthread.db").exists(), "the database was not created in the folder it ran in"

        say("running `testthread demo` from the installed package")
        story = subprocess.run(
            [str(tool(env_dir, "testthread")), "demo", "--no-browser", "--no-wait"],
            cwd=folder, env=environment, capture_output=True, text=True, timeout=180,
        )
        assert story.returncode == 0, story.stdout + story.stderr
        assert "6/6 passed" in story.stdout and "REGRESSION" in story.stdout, story.stdout
        assert "FAIL  verifies identity before cancelling" in story.stdout, story.stdout
        assert "chain intact" in story.stdout and "Caught: Record 2 was changed" in story.stdout, story.stdout

    say("all good: the built package installs and runs on its own")


if __name__ == "__main__":
    main()
