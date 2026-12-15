"""TestThread on the command line.

Run it:  python -m testthread serve
Soon:    testthread serve
"""
import argparse
import os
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


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "demo":
        return run_demo_command(args)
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
