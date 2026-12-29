"""TestThread on the command line.

Run it:  python -m testthread serve
Soon:    testthread serve
"""
import argparse
import json
import os
import re
import sys

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
TRUTHY = {"1", "true", "yes", "on"}


def port_number(text):
    try:
        port = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not a number") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("a port must be between 1 and 65535")
    return port


def record_number(text):
    if not (text.isdigit() and int(text) < 2 ** 63):
        raise argparse.ArgumentTypeError(f"'{text}' is not a record number")
    return int(text)


def sha256_hex(text):
    value = text.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise argparse.ArgumentTypeError("expected 64 hex characters")
    return value


def build_parser():
    parser = argparse.ArgumentParser(prog="testthread", description="Regression and drift testing for AI agents.")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="start the TestThread server")
    serve.add_argument("--host", default="127.0.0.1", help="address to listen on (default: 127.0.0.1, this computer only)")
    serve.add_argument("--port", type=port_number, default=8000, help="port to listen on (default: 8000)")
    demo = commands.add_parser("demo", help="a two-minute tour with a toy agent (no accounts, nothing kept)")
    demo.add_argument("--no-browser", action="store_true", help="do not open the dashboard in your browser")
    demo.add_argument("--no-wait", action="store_true", help="print the story and exit instead of staying up")
    demo.add_argument("--port", type=port_number, default=None, help="port for the demo server (default: any free one)")
    export = commands.add_parser("export", help="save the signed audit trail to a file")
    export.add_argument("--after", type=record_number, default=0, help="only records after this number")
    export.add_argument("--out", default="testthread-evidence.json", help="file to write (default: testthread-evidence.json)")
    verify = commands.add_parser("verify", help="check an exported audit trail, offline")
    verify.add_argument("file", help="a file made by testthread export")
    verify.add_argument("--head", type=sha256_hex, help="a head hash published earlier, which must be in the file")
    verify.add_argument("--key-id", type=sha256_hex, action="append", default=[],
                        help="accept only this signing key (may be repeated)")
    return parser


def startup_report(env, host, port, min_key_length):
    """The lines printed before the server starts: where things are, and what is unsafe."""
    lines = [
        f"TestThread is starting at http://{host}:{port}",
        f"Dashboard: http://{host}:{port}/dashboard",
        f"Database: {os.path.abspath(env.get('TESTTHREAD_DB') or 'testthread.db')}",
    ]
    key = (env.get("TESTTHREAD_API_KEY") or "").strip()
    if (env.get("TESTTHREAD_AUTH_DISABLED") or "").strip().lower() in TRUTHY:
        lines.append("WARNING: authentication is OFF (TESTTHREAD_AUTH_DISABLED). Only do this on your own computer.")
    elif not key:
        lines.append(
            "WARNING: TESTTHREAD_API_KEY is not set, so every route except / will answer 503. "
            f"Put a secret of at least {min_key_length} characters in .env."
        )
    elif len(key) < min_key_length:
        lines.append(f"WARNING: TESTTHREAD_API_KEY is too short. Use at least {min_key_length} characters.")
    if (env.get("ALLOW_PRIVATE_TARGETS") or "").strip().lower() in TRUTHY:
        lines.append("WARNING: ALLOW_PRIVATE_TARGETS is on, so agents on this computer and your network can be called. Own machine only.")
    if host not in LOOPBACK_HOSTS:
        lines.append("WARNING: other machines on your network can reach this server. Make sure the API key is set.")
    return lines


def run_demo_command(args):
    try:
        from testthread import demo
    except ModuleNotFoundError as err:
        print(
            f"The demo needs extra packages ({err.name} is missing). Install them with:\n"
            '  pip install "testthread[server]"',
            file=sys.stderr,
        )
        sys.exit(1)
    demo.run_demo(open_browser=not args.no_browser, wait=not args.no_wait, port=args.port)


def stop(message):
    print(message, file=sys.stderr)
    sys.exit(1)


def run_export_command(args):
    from testthread import attest  # no extra packages needed to export
    from testthread.envfile import load_env_file
    from testthread.store import Store

    load_env_file(os.path.join(os.getcwd(), ".env"), os.environ)
    database = os.path.abspath(os.environ.get("TESTTHREAD_DB") or "testthread.db")
    if not os.path.isfile(database):  # opening it would create an empty one
        stop(
            f"No TestThread database at {database}. Run this in the folder where you run `testthread serve`, "
            "or set TESTTHREAD_DB."
        )
    store = Store(database)
    try:
        bundle = attest.build_export(store, args.after)
    finally:
        store.close()
    try:
        with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(bundle, handle, ensure_ascii=False, indent=1)
    except OSError as err:
        stop(f"Cannot write {args.out}: {err.strerror}")
    path, links = os.path.abspath(args.out), bundle["links"]
    if not links:
        print(f"Saved the export to {path}. There are no records in it yet.")
        return
    print(f"Saved {attest.describe(links)} to {path}")
    print(f"Head:   {links[-1]['hash']}")
    print("Key ID: " + ", ".join(sorted({link["key_id"] for link in links})))
    print("Publish the head where others can see it: it shows if records are later cut off.")
    print("Give the checker the key ID by another route, not together with the file.")


def run_verify_command(args):
    try:
        from testthread import evidence
    except ModuleNotFoundError as err:
        stop(
            f"Verifying needs one extra package ({err.name} is missing). Install it with:\n"
            '  pip install "testthread[verify]"'
        )
    try:
        bundle = evidence.load_bundle(args.file)
    except evidence.BundleError as err:
        stop(str(err))
    passed, lines = evidence.check_bundle(bundle, key_ids=args.key_id, head=args.head)
    for line in lines:
        print(line)
    if not passed:
        sys.exit(1)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "demo":
        return run_demo_command(args)
    if args.command == "export":
        return run_export_command(args)
    if args.command == "verify":
        return run_verify_command(args)
    try:
        import uvicorn
        from testthread import server  # loads .env, so the report below sees the same settings the server will
    except ModuleNotFoundError as err:
        print(
            f"The server needs extra packages ({err.name} is missing). Install them with:\n"
            '  pip install "testthread[server]"',
            file=sys.stderr,
        )
        sys.exit(1)

    for line in startup_report(os.environ, args.host, args.port, server.MIN_API_KEY_LENGTH):
        print(line)
    sys.stdout.flush()
    uvicorn.run(server.app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
