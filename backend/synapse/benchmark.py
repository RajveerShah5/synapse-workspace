"""Isolated, deterministic retrieval evaluation. No benchmark records enter the demo."""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
from statistics import mean
from time import perf_counter
from uuid import uuid4

from sqlalchemy import text

from synapse.benchmark_data import ledger, questions, render
from synapse.db import Viewer, authorized, database
from synapse.embedding import MODEL, REVISION
from synapse.ingestion import apply_change
from synapse.retrieval import rank


def evaluate(split):
    org = "benchmark-" + uuid4().hex
    writer = database(admin=True)
    reader = database()
    results = []
    try:
        with writer.begin() as conn:
            conn.execute(
                text("INSERT INTO organizations VALUES (:org,'Evaluation')"),
                {"org": org},
            )
            conn.execute(
                text("""INSERT INTO memberships VALUES
              (:org,'reviewer','Reader','Support'),(:org,'admin','Restricted','Admin')"""),
                {"org": org},
            )
            conn.execute(
                text("""INSERT INTO sync_state(org,provider,status) VALUES
              (:org,'slack','ready'),(:org,'github','ready')"""),
                {"org": org},
            )
            for event in ledger():
                for provider, change in render(event):
                    if split == "missing-links" and change.key.startswith("report-"):
                        body = re.sub(
                            r"#\d+", "the engineering tracker", change.content.body
                        )
                        change = change.model_copy(
                            update={
                                "content": change.content.model_copy(
                                    update={"body": body}
                                )
                            }
                        )
                    apply_change(conn, org, provider, change)
        with authorized(reader, Viewer(org, "reviewer")) as conn:
            for e in ledger():
                if e.split != ("held-out" if split == "missing-links" else split):
                    continue
                for category, prompt, expected in questions(e):
                    for mode in ("keyword", "vector", "hybrid", "structured", "graph"):
                        start = perf_counter()
                        hits = rank(conn, org, prompt, mode, 10)
                        ms = round(1000 * (perf_counter() - start), 2)
                        ids = [hit["id"] for hit in hits]
                        if any(x.startswith("private-") for x in ids):
                            raise RuntimeError("Permission regression")
                        matches = set(ids[:5]) & set(expected)
                        results.append(
                            {
                                "category": category,
                                "mode": mode,
                                "question": prompt,
                                "expected": expected,
                                "ids": ids,
                                "latency_ms": ms,
                                "recall5": len(matches) / len(expected),
                                "precision5": len(matches) / 5,
                                "recall10": len(set(ids) & set(expected))
                                / len(expected),
                                "complete5": int(len(matches) == len(expected)),
                                "mrr10": next(
                                    (
                                        1 / i
                                        for i, x in enumerate(ids, 1)
                                        if x in expected
                                    ),
                                    0,
                                ),
                            }
                        )
    finally:
        with writer.begin() as conn:
            for table in (
                "sync_events",
                "sync_state",
                "access_grants",
                "resource_versions",
                "resources",
                "memberships",
                "organizations",
            ):
                key = "id" if table == "organizations" else "org"
                conn.execute(
                    text(f"DELETE FROM {table} WHERE {key}=:org"), {"org": org}
                )
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--split",
        choices=["development", "validation", "held-out", "missing-links"],
        default="development",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Compare development metrics against the last recorded baseline",
    )
    options = parser.parse_args()
    split = options.split
    results = evaluate(split)
    summary = {}
    for mode in ("keyword", "vector", "hybrid", "structured", "graph"):
        rows = [r for r in results if r["mode"] == mode]
        summary[mode] = {
            name: round(mean(r[name] for r in rows), 4)
            for name in (
                "recall5",
                "precision5",
                "recall10",
                "complete5",
                "mrr10",
                "latency_ms",
            )
        }
    out = Path(__file__).resolve().parents[2] / "evaluations"
    out.mkdir(exist_ok=True)
    path = out / f"{split}-results.json"
    if options.check:
        baseline = json.loads(path.read_text())
        if baseline["questions"] != len(results) // 5:
            raise SystemExit("Benchmark question count changed")
        regressions = [
            f"{mode} {metric}"
            for mode in summary
            for metric in ("recall5", "complete5", "mrr10")
            if summary[mode][metric] + 0.02 < baseline["summary"][mode][metric]
        ]
        if regressions:
            raise SystemExit(
                "Investigate retrieval regressions: " + ", ".join(regressions)
            )
        print("No retrieval regression beyond 2 percentage points")
        return
    path.write_text(
        json.dumps(
            {
                "split": split,
                "model": MODEL,
                "revision": REVISION,
                "ledger_sha256": sha256(
                    Path(__file__).with_name("benchmark_data.py").read_bytes()
                ).hexdigest(),
                "questions": len(results) // 5,
                "summary": summary,
                "results": results,
            },
            indent=2,
        )
        + "\n"
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
