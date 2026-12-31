"""End-to-end authenticated search timings over controlled repeated semantic topics."""

from time import perf_counter

from fastapi.testclient import TestClient
from sqlalchemy import text

from synapse.api import create_app
from synapse.embedding import vector

TOPICS = [
    (
        "Invoice reconciliation",
        "Billing exports dropped rows",
        "How do we reconcile missing invoice rows?",
    ),
    (
        "Restore drill",
        "Testing backups before failover",
        "How can we restore the backup?",
    ),
    (
        "Login failures",
        "Locked accounts after a session timeout",
        "Which accounts had login timeouts?",
    ),
    (
        "Shipping delay",
        "Warehouse inventory and parcel tracking",
        "Where is the shipment?",
    ),
    ("Campaign planning", "Launch new product website", "What is our marketing plan?"),
    ("Vendor audit", "Review supplier contracts", "Supplier agreement review"),
]


def exercise(count):
    from synapse.scale import seed

    keys = seed(count, semantic=True)
    samples = []
    for user in ("east", "west"):
        with TestClient(create_app(), headers={"X-Synapse-Action": "review"}) as client:
            client.post(
                "/api/session/login", json={"key": keys[user]}
            ).raise_for_status()
            client.headers["X-Synapse-Session"] = client.get("/api/me").json()[
                "session"
            ]
            for strategy in ("vector", "hybrid", "graph"):
                for i, (title, _, question) in enumerate(TOPICS[:3]):
                    start = perf_counter()
                    res = client.post(
                        "/api/search", json={"strategy": strategy, "question": question}
                    )
                    duration = round(1000 * (perf_counter() - start), 2)
                    res.raise_for_status()
                    rows = res.json()
                    if len(rows) != 6 or any(
                        (int(r["id"][4:]) % 2 == 0) != (user == "east") for r in rows
                    ):
                        raise AssertionError("Result count or access mismatch")
                    samples.append(
                        {
                            "method": strategy,
                            "viewer": user,
                            "topic": i,
                            "correct_top6": sum(r["title"] == title for r in rows),
                            "ms": duration,
                        }
                    )
                    print(strategy, user, i, duration, flush=True)
    by_method = {}
    for method in ("vector", "hybrid", "graph"):
        subset = [s for s in samples if s["method"] == method]
        by_method[method] = {
            "mean_ms": round(sum(s["ms"] for s in subset) / len(subset), 2),
            "correct_topic": sum(s["correct_top6"] for s in subset),
            "returned": 6 * len(subset),
        }
    return {
        "records": count,
        "distinct_texts": len(TOPICS),
        "scope": "Sequential TestClient requests, real query embeddings, repeated topic documents, no generation",
        "results": by_method,
        "samples": samples,
    }


def populate(conn, count):
    conn.exec_driver_sql(
        "CREATE TEMP TABLE topics(id int,title text,body text,embedding vector(384)) ON COMMIT DROP"
    )
    for i, (title, body, _) in enumerate(TOPICS):
        conn.execute(
            text(
                "INSERT INTO topics VALUES (:id,:title,:body,CAST(:vector AS vector))"
            ),
            {
                "id": i,
                "title": title,
                "body": body,
                "vector": vector(title + "\n" + body),
            },
        )
    conn.execute(
        text("""
        INSERT INTO resource_versions(org,resource_id,revision,occurred_at,source_updated_at,author,title,body,embedding,assertions)
        SELECT 'load','row-'||i,1,now(),now(),'Synthetic',title,body,embedding,
        jsonb_build_array(jsonb_build_object('predicate','tracks','object','#'||i))
        FROM generate_series(1,:n) i JOIN topics t ON t.id=((i-1)/2)%:size
    """),
        {"n": count, "size": len(TOPICS)},
    )
