"""Offline retrieval comparison on the public fixtures or the pinned FiQA sample."""

import argparse
import csv
import json
import os
import re
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import mean, median
from time import perf_counter

import numpy as np
import onnxruntime as ort
from sqlalchemy import text
from synapse.benchmark_data import ledger, questions, render
from synapse.db import database
from synapse.embedding import vector
from synapse.knowledge import ISSUE, extract
from synapse.retrieval import graph_bonus, words
from tokenizers import Tokenizer

STATE = Path(__file__).resolve().parents[1] / ".local"
CACHE = STATE / "retrieval-lab"
DIGESTS = {
    "BAAI-model.onnx": "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
    "cross-encoder-model.onnx": "5d3e70fd0c9ff14b9b5169a51e957b7a9c74897afd0a35ce4bd318150c1d4d4a",
    "BAAI-tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "corpus.parquet": "b36bb07dab3bfad488190818828e749a52faf5ba391c1d51dac8b06064576f99",
    "queries.parquet": "e9b3863724ffd538d8efff19684ef8ae495bdbddd96b35e81bdc39e3e22860d6",
    "test.tsv": "6adc2a640dcdd22bb8b3858f89107adef2a7c3db20a63550dfa7a0f71e379e44",
}


def checked(name):
    path = CACHE / name
    if sha256(path.read_bytes()).hexdigest() != DIGESTS[name]:
        raise ValueError(f"Unexpected contents for {name}")
    return str(path)


def fixtures(split):
    rows = []
    prompts = []
    for e in ledger():
        for provider, c in render(e):
            if "reviewer" not in c.readers:
                continue
            body = c.content.body
            if split == "missing-links" and c.key.startswith("report-"):
                body = re.sub(r"#\d+", "the engineering tracker", body)
            rows.append(
                {
                    "id": c.key,
                    "provider": provider,
                    "external_id": c.external_id,
                    "title": c.content.title,
                    "body": body,
                    "assertions": extract(
                        provider, c.external_id, body, c.content.author, c.changed_at
                    ),
                }
            )
        if e.split == "held-out":
            prompts.extend((q, set(gold)) for _, q, gold in questions(e))
    return sorted(rows, key=lambda r: r["id"]), prompts


def fiqa():
    import duckdb

    labels = defaultdict(set)
    with Path(checked("test.tsv")).open() as f:
        for r in csv.DictReader(f, delimiter="\t"):
            if int(r["score"]) > 0:
                labels[r["query-id"]].add(r["corpus-id"])
    # Fix the pool across all queries, before selecting the 80 questions.
    ids = set.union(*labels.values())
    selected = sorted(labels, key=lambda i: sha256(i.encode()).digest())[:80]
    with duckdb.connect() as db:
        q = dict(
            db.execute(
                "SELECT _id, text FROM read_parquet(?)", [checked("queries.parquet")]
            ).fetchall()
        )
        docs = db.execute(
            "SELECT _id,title,text FROM read_parquet(?) WHERE _id IN (SELECT unnest(?)) ORDER BY _id",
            [checked("corpus.parquet"), sorted(ids)],
        ).fetchall()
    assert len(docs) == len(ids)
    return [{"id": i, "title": t or "", "body": b} for i, t, b in docs], [
        (q[k], labels[k]) for k in selected
    ]


def model(name):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(
        checked(name + "-model.onnx"), options, providers=["CPUExecutionProvider"]
    )
    # The two pinned tokenizers have byte-identical content.
    tok = Tokenizer.from_file(checked("BAAI-tokenizer.json"))
    tok.no_padding()
    tok.enable_truncation(max_length=256)

    def run(s, passage=None):
        seq = tok.encode(s, passage)
        ids = np.array([seq.ids], dtype=np.int64)
        out = session.run(
            None,
            {
                "input_ids": ids,
                "attention_mask": np.ones_like(ids),
                "token_type_ids": np.array([seq.type_ids], dtype=np.int64),
            },
        )[0]
        if passage is not None:
            return float(out[0, 0])
        cls = out[0, 0]
        return cls / np.linalg.norm(cls)

    return run


def lexical(conn, rows, q):
    # Use the same weighted PostgreSQL terms as the app without writing any data.
    scores = (
        conn.execute(
            text("""
        SELECT ts_rank_cd(setweight(to_tsvector('english',t),'A') ||
            setweight(to_tsvector('english',b),'B'),to_tsquery('english',:terms),32)
        FROM unnest(CAST(:titles AS text[]), CAST(:bodies AS text[])) WITH ORDINALITY AS docs(t,b,pos)
        ORDER BY pos
    """),
            {
                "terms": " | ".join(words(q)) or "zzemptyqueryzz",
                "titles": [r["title"] for r in rows],
                "bodies": [r["body"] for r in rows],
            },
        )
        .scalars()
        .all()
    )
    nums = set(ISSUE.findall(q))
    return np.array(
        [
            s
            + int(
                r.get("provider") == "github"
                and r["external_id"].split("/")[-1] in nums
            )
            for r, s in zip(rows, scores, strict=True)
        ]
    )


def reciprocal(scores):
    order = np.argsort(-scores, kind="stable")
    return np.where(scores > 0, 1 / (11 + np.argsort(order)), 0)


def compare(split):
    rows, prompts = fiqa() if split == "fiqa" else fixtures(split)
    docs = [r["title"] + "\n" + r["body"] for r in rows]
    print(split, len(docs), "records", len(prompts), "questions", flush=True)
    cross = model("cross-encoder")
    bge = model("BAAI")
    encoders = {
        "MiniLM": lambda s: np.array(json.loads(vector(s)), dtype=np.float32),
        "BGE": bge,
    }
    matrices = {
        name: np.stack([encode(d) for d in docs]) for name, encode in encoders.items()
    }
    print("Encoded documents", flush=True)
    metrics = defaultdict(list)
    times = defaultdict(list)
    results = []
    os.environ.update(
        SYNAPSE_DB_HOST=str(STATE),
        SYNAPSE_DB_NAME="postgres",
        READER_PASSWORD=(STATE / "reader").read_text().strip(),
    )
    with database().connect() as conn:
        for idx, (q, expected) in enumerate(prompts):
            lex = reciprocal(lexical(conn, rows, q))
            picks = {}
            for name, encode in encoders.items():
                start = perf_counter()
                query = encode(
                    (
                        "Represent this sentence for searching relevant passages: "
                        if name == "BGE"
                        else ""
                    )
                    + q
                )
                times[name].append((perf_counter() - start) * 1000)
                dense = reciprocal(matrices[name] @ query)
                hybrid = lex + dense
                picks[name + " vector"] = np.argsort(-dense, kind="stable")[:10]
                picks[name + " hybrid"] = np.argsort(-hybrid, kind="stable")[:10]
                if split != "fiqa":
                    scores = Counter(
                        {r["id"]: float(h) for r, h in zip(rows, hybrid, strict=True)}
                    )
                    graph_bonus(q, rows, scores, True)
                    picks[name + " graph"] = np.argsort(
                        [-scores[r["id"]] for r in rows], kind="stable"
                    )[:10]
            for label, ids in list(picks.items()):
                if label.endswith("vector"):
                    continue
                start = perf_counter()
                picks[label + " + rerank"] = sorted(
                    ids, key=lambda i: cross(q, docs[i]), reverse=True
                )
                times["rerank"].append((perf_counter() - start) * 1000)
            entry = {}
            for label, ids in picks.items():
                top = [rows[i]["id"] for i in ids][:5]
                count = len(expected.intersection(top))
                metrics[label].append(
                    (int(count == len(expected)), count / len(expected), int(count > 0))
                )
                entry[label] = top
            results.append(entry)
            if (idx + 1) % 20 == 0:
                print(idx + 1, flush=True)
    summary = {
        "dataset": split,
        "documents": len(rows),
        "queries": len(prompts),
        "median_ms": {k: round(median(v), 2) for k, v in times.items()},
        "results": {
            k: {
                "complete5": sum(a for a, _, _ in v),
                "recall5": round(mean(b for _, b, _ in v), 4),
                "hit5": sum(c for _, _, c in v),
            }
            for k, v in metrics.items()
        },
    }
    print(json.dumps(summary), flush=True)
    (CACHE / (split + "-scores.json")).write_text(json.dumps(summary, indent=2) + "\n")
    (CACHE / (split + "-picks.json")).write_text(json.dumps(results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=["held-out", "missing-links", "fiqa"])
    compare(parser.parse_args().dataset)
