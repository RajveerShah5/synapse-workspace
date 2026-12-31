"""Supervise the local API and worker from a single terminal."""

import argparse
import fcntl
import os
import signal
import socket
import subprocess
import sys
import time
import webbrowser
from http.client import HTTPConnection, HTTPException
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".local"
URL = "http://127.0.0.1:8010"


def ready():
    client = HTTPConnection("127.0.0.1", 8010, timeout=1)
    try:
        client.request("GET", "/api/me")
        response = client.getresponse()
        return response.status == 401 and b"Sign in to continue" in response.read()
    except (OSError, HTTPException):
        return False
    finally:
        client.close()


def stop(*_args):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--open", action="store_true", help="Open Synapse in your browser"
    )
    parser.add_argument(
        "--github-lab",
        action="store_true",
        help="Refresh a previously bound CLI fixture before opening",
    )
    args = parser.parse_args()
    os.chdir(ROOT)
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    member_key = STATE / (
        "github-lab_reviewer.key" if args.github_lab else "northstar_maya.key"
    )
    if args.github_lab:
        print(
            "Refreshing the private GitHub fixture using the signed-in GitHub CLI…",
            flush=True,
        )
        if subprocess.call(
            [sys.executable, "scripts/local.py", "github", "--fixture-cli"]
        ):
            sys.exit(
                "Lab refresh failed. Check gh sign-in and the pinned fixture in docs/ingestion.md."
            )
    lock = (STATE / "launcher.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        if args.open and ready():
            webbrowser.open(URL)
        print("Synapse is already starting or running.", URL)
        if args.github_lab:
            print("Sign in with the lab key file", member_key)
        return
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 8010)) == 0:
            sys.exit(
                "Port 8010 is occupied. Stop the previous server before starting this launcher."
            )
    if (
        not (ROOT / "backend/.venv/bin/python").exists()
        or not (ROOT / "frontend/dist/index.html").exists()
    ):
        sys.exit("Complete native setup in README.md first.")
    print("Starting the local Synapse workspace…", flush=True)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    processes = []
    try:
        for command in ("serve", "worker"):
            child = subprocess.Popen(
                [sys.executable, "scripts/local.py", command], start_new_session=True
            )
            processes.append(child)
            if command == "serve":
                for _ in range(240):
                    if child.poll() is not None:
                        sys.exit("The workspace failed to start.")
                    if ready():
                        break
                    time.sleep(0.25)
                else:
                    sys.exit("The workspace did not become ready in time.")
        print(
            f"Open {URL}\nChoose 'Or open a .key file'. On Mac, press Command-Shift-G and paste the path below.",
            flush=True,
        )
        print(member_key, flush=True)
        print(
            "Keep this terminal open. Press Ctrl+C to stop the app and worker.",
            flush=True,
        )
        if args.open:
            webbrowser.open(URL)
        while all(child.poll() is None for child in processes):
            time.sleep(1)
        sys.exit("A Synapse process stopped. Review the output above.")
    except KeyboardInterrupt:
        print("Stopping Synapse…")
    finally:
        for child in processes:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGTERM)
        for child in processes:
            try:
                child.wait(6)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()


if __name__ == "__main__":
    main()
