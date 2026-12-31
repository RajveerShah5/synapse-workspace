"""Exercise authenticated indexed reads in an isolated, disposable PostgreSQL database."""

import argparse
import json
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from synapse.api import create_app
from synapse.auth import provision
from synapse.bootstrap import prepare
from synapse.db import Viewer, database


def seed(count, semantic=False):
    keys = {user: secrets.token_hex(32) for user in ("east", "west")}
    writer = database(admin=True)
    with writer.begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO organizations VALUES ('load','Scale lab');
            INSERT INTO memberships VALUES ('load','east','East','Support'),('load','west','West','Support');
            INSERT INTO sync_state(org,provider,status) VALUES ('load','github','ready')
        """)
        for user, key in keys.items():
            provision(conn, Viewer("load", user), key)
        conn.execute(
            text("""
            INSERT INTO resources(org,id,provider,external_id,location,source_uri,case_name)
            SELECT 'load','row-'||i,'github','scale/repo/'||i,'scale/repo','fixture://load/'||i,'Case '||(i/10)
            FROM generate_series(1,:n) i
        """),
            {"n": count},
        )
        conn.execute(
            text("""
            INSERT INTO access_grants SELECT 'load', CASE WHEN i%2=0 THEN 'east' ELSE 'west' END,'row-'||i
            FROM generate_series(1,:n) i
        """),
            {"n": count},
        )
        if semantic:
            from synapse.semantic_scale import populate

            populate(conn, count)
        else:
            conn.execute(
                text("""
                INSERT INTO resource_versions(org,resource_id,revision,occurred_at,source_updated_at,author,title,body,assertions)
                SELECT 'load','row-'||i,1,now(),now(),'Test','Retry ref'||i,'Status: open',
                  jsonb_build_array(jsonb_build_object('subject','github/scale/repo/'||i,'predicate','status','kind','inferred','object','open','start',0,'end',12))
                FROM generate_series(1,:n) i
            """),
                {"n": count},
            )
        conn.exec_driver_sql("ANALYZE")
    writer.dispose()
    return keys


def exercise(count, requests, concurrency):
    keys = seed(count)

    def client_run(index):
        user = ("east", "west")[index % 2]
        headers = {"X-Synapse-Action": "review"}
        results = []
        with TestClient(create_app(), headers=headers) as client:
            client.post(
                "/api/session/login", json={"key": keys[user]}
            ).raise_for_status()
            client.headers["X-Synapse-Session"] = client.get("/api/me").json()[
                "session"
            ]
            for i in range(index, requests, concurrency):
                path = ("detail", "catalog", "issue")[(i // concurrency) % 3]
                allowed = (i // concurrency) % 2 == 0
                number = (
                    2 * ((i * 7919) % (count // 2))
                    + 1
                    + int((user == "east") == allowed)
                )
                record = f"row-{number}"
                start = perf_counter()
                if path == "detail":
                    res = client.get("/api/evidence/" + record)
                    assert res.status_code == (200 if allowed else 404)
                    ids = [res.json()["id"]] if allowed else []
                elif path == "catalog":
                    res = client.get("/api/catalog", params={"q": f"ref{number}"})
                    res.raise_for_status()
                    ids = [r["id"] for r in res.json()]
                else:
                    res = client.post(
                        "/api/investigate", json={"question": f"Status of #{number}?"}
                    )
                    res.raise_for_status()
                    ids = [r["id"] for r in res.json()["sources"]]
                assert ids == ([record] if allowed else []), (path, allowed, ids)
                results.append((path, allowed, (perf_counter() - start) * 1000))
        return results

    started = perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        rows = [x for group in pool.map(client_run, range(concurrency)) for x in group]
    elapsed = perf_counter() - started
    report = {
        "records": count,
        "requests": len(rows),
        "concurrency": concurrency,
        "requests_per_second": round(len(rows) / elapsed, 2),
        "denied_checks": sum(not r[1] for r in rows),
        "scope": "FastAPI TestClient + PostgreSQL, no network, embeddings or generative model",
        "latency_ms": {},
    }
    for path in ("detail", "catalog", "issue"):
        times = sorted(ms for name, _, ms in rows if name == path)
        report["latency_ms"][path] = {
            f"p{q}": round(times[ceil(q * len(times) / 100) - 1], 2)
            for q in [50, 95, 99]
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=int, default=100000)
    parser.add_argument("--requests", type=int, default=480)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--semantic", action="store_true")
    args = parser.parse_args()
    if (
        args.records < 10
        or args.records % 2
        or not 1 <= args.concurrency <= 12
        or args.requests < 6 * args.concurrency
    ):
        parser.error(
            "Use even record count >=10, 1–12 clients and >=6 requests per client"
        )
    original = os.environ["SYNAPSE_DB_NAME"]
    name = "synapse_scale_" + uuid4().hex
    with (
        database(admin=True)
        .connect()
        .execution_options(isolation_level="AUTOCOMMIT") as control
    ):
        control.exec_driver_sql(f"CREATE DATABASE {name}")
        try:
            os.environ["SYNAPSE_DB_NAME"] = name
            prepare()
            if args.semantic:
                from synapse.semantic_scale import exercise as semantic_exercise

                report = semantic_exercise(args.records)
            else:
                report = exercise(args.records, args.requests, args.concurrency)
        finally:
            os.environ["SYNAPSE_DB_NAME"] = original
            control.exec_driver_sql(f"DROP DATABASE {name} WITH (FORCE)")
    data = json.dumps(report, indent=2)
    print(data)
    path = (
        Path(__file__).resolve().parents[2]
        / "evaluations"
        / (("semantic-" if args.semantic else "scale-") + f"{args.records}.json")
    )
    path.write_text(data + "\n")


if __name__ == "__main__":
    main()
