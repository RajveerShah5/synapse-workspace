"""Manage a dedicated Unix-socket-only PostgreSQL cluster for this checkout."""

import argparse
import json
import os
import secrets
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".local"
DATA = STATE / "pg"
BACKEND = ROOT / "backend"
PYTHON = BACKEND / ".venv/bin/python"


def run(*args, **kwargs):
    subprocess.run(args, check=True, cwd=BACKEND, **kwargs)


def password(name: str) -> str:
    path = STATE / name
    if not path.exists():
        with path.open("x") as out:
            out.write(secrets.token_hex(24) + "\n")
    return path.read_text().strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "serve",
            "rotate",
            "github",
            "intake",
            "test",
            "stop",
            "init",
            "sync",
            "benchmark",
            "scale",
            "worker",
        ],
    )
    parser.add_argument("--viewer", default="northstar:maya")
    parser.add_argument("--port", default="8010", type=int)
    args, extra = parser.parse_known_args()
    if extra and args.command not in ("sync", "benchmark", "github", "scale", "intake"):
        parser.error(f"Unexpected flags {extra}")
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    if args.command == "stop":
        run("pg_ctl", "-D", DATA, "-m", "fast", "stop")
        return
    admin = password("admin")
    reader = password("reader")
    if not (DATA / "PG_VERSION").exists():
        run(
            "initdb",
            "-D",
            DATA,
            "-U",
            "synapse_admin",
            "--encoding=UTF8",
            "--locale=C",
            "--auth-local=scram-sha-256",
            "--auth-host=reject",
            "--pwfile",
            STATE / "admin",
        )
        with (DATA / "postgresql.conf").open("a") as config:
            socket = str(STATE).replace("'", "''")
            config.write(
                f"\nlisten_addresses = ''\nunix_socket_directories = '{socket}'\n"
            )
    if subprocess.run(
        ["pg_ctl", "-D", DATA, "status"], check=False, stdout=subprocess.DEVNULL
    ).returncode:
        run("pg_ctl", "-D", DATA, "-l", STATE / "postgres.log", "-w", "start")
    org, user = args.viewer.split(":", maxsplit=1)
    env = dict(
        os.environ,
        SYNAPSE_DB_HOST=str(STATE),
        SYNAPSE_DB_NAME="postgres",
        READER_PASSWORD=reader,
    )
    env["AUTH_PASSWORD"] = password("auth")
    env.pop("SYNAPSE_LAB_TOKEN", None)
    env.pop("SYNAPSE_SOURCE_TOKEN", None)
    env.pop("SYNAPSE_SLACK_SIGNING_SECRET", None)
    ingest = password("ingest")
    env["COORDINATOR_PASSWORD"] = password("coordinator")
    worker = password("worker")
    setup = dict(
        env, ADMIN_PASSWORD=admin, INGEST_PASSWORD=ingest, WORKER_PASSWORD=worker
    )
    run(PYTHON, "-m", "synapse.embedding", env=env)
    if args.command == "scale":
        run(PYTHON, "-m", "synapse.scale", *extra, env=setup)
        return
    if args.command == "test":
        setup.update(DEMO_ORG="northstar", DEMO_USER="maya")
        run(PYTHON, "-m", "pytest", "-q", env=setup)
        return
    setup.pop("SYNAPSE_ROTATE", None)
    rotated = None
    if args.command in ("init", "serve", "rotate"):
        for tenant in json.loads((ROOT / "datasets/foundation.json").read_text()):
            for member, _, _ in tenant["members"]:
                name = tenant["id"] + "_" + member
                suffix = name.upper().replace("-", "_")
                path = STATE / (name + ".key")
                if args.command == "rotate" and (tenant["id"], member) == (org, user):
                    setup["SYNAPSE_ROTATE"] = suffix
                    rotated = path
                    path = path.with_suffix(".pending")
                if not path.exists():
                    with path.open("x") as out:
                        out.write(secrets.token_hex(32) + "\n")
                setup["SYNAPSE_KEY_" + suffix] = path.read_text().strip()
        if args.command == "rotate" and not rotated:
            parser.error("Unknown synthetic member")
    run(PYTHON, "-m", "synapse.bootstrap", env=setup)
    if rotated:
        rotated.with_suffix(".pending").replace(rotated)
        print("Rotated access key and revoked existing sessions.")
    if args.command == "worker":
        worker_env = dict(
            {"HOME": str(Path.home()), "PATH": os.environ["PATH"]},
            SYNAPSE_DB_HOST=str(STATE),
            SYNAPSE_DB_NAME="postgres",
            WORKER_PASSWORD=worker,
        )
        os.chdir(BACKEND)
        os.execve(PYTHON, [str(PYTHON), "-m", "synapse.worker"], worker_env)
    if args.command == "benchmark":
        run(PYTHON, "-m", "synapse.benchmark", *extra, env=setup)
        return
    if args.command in ("github", "intake"):
        lab = {
            "SYNAPSE_DB_HOST": str(STATE),
            "SYNAPSE_DB_NAME": "postgres",
            "INGEST_PASSWORD": ingest,
            "SYNAPSE_LAB_TOKEN": os.getenv("SYNAPSE_LAB_TOKEN", ""),
            "HOME": str(Path.home()),
            "PATH": os.environ["PATH"],
        }
        if args.command == "intake":
            lab.pop("SYNAPSE_LAB_TOKEN")
            if "--events-port" in extra:
                lab["SYNAPSE_SLACK_SIGNING_SECRET"] = os.getenv(
                    "SYNAPSE_SLACK_SIGNING_SECRET", ""
                )
            lab["SYNAPSE_SOURCE_TOKEN"] = os.getenv("SYNAPSE_SOURCE_TOKEN", "")
        run(
            PYTHON,
            "-m",
            "synapse.github_sync" if args.command == "github" else "synapse.intake",
            *extra,
            env=lab,
        )
        return
    if args.command == "sync":
        env.pop("ADMIN_PASSWORD", None)
        env.pop("READER_PASSWORD")
        env.pop("COORDINATOR_PASSWORD")
        env.pop("AUTH_PASSWORD")
        run(PYTHON, "-m", "synapse.sync", *extra, env=dict(env, INGEST_PASSWORD=ingest))
        return
    if args.command == "serve":
        env["SYNAPSE_CHATGPT_DIR"] = str(STATE / "chatgpt")
        env.pop("INGEST_PASSWORD", None)
        env.pop("WORKER_PASSWORD", None)
        if not (ROOT / "frontend/dist/index.html").exists():
            parser.error(
                "Build the frontend with npm run build --prefix frontend first"
            )
        env.pop("ADMIN_PASSWORD", None)
        os.chdir(BACKEND)
        os.execve(
            PYTHON,
            [
                str(PYTHON),
                "-m",
                "uvicorn",
                "synapse.api:create_app",
                "--factory",
                "--no-access-log",
                "--host",
                "127.0.0.1",
                "--port",
                str(args.port),
            ],
            env,
        )


if __name__ == "__main__":
    main()
