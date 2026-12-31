"""Exact dense and lexical scoring on the same authorized current revisions."""

import re
from collections import Counter, defaultdict
from typing import Literal

from sqlalchemy import Connection, text

from synapse.embedding import vector
from synapse.knowledge import ALIASES, ISSUE, canonical
from synapse.ranked_sql import RANKED
from synapse.review_matches import review_matches

Strategy = Literal["keyword", "vector", "hybrid", "structured", "graph", "review"]
WORDS = re.compile(r"[a-zA-Z0-9]+")
STOP = {
    "who",
    "owned",
    "owns",
    "responsible",
    "assigned",
    "current",
    "happened",
    "when",
    "what",
    "the",
    "which",
    "with",
    "from",
    "should",
    "this",
    "about",
    "please",
    "again",
    "and",
    "was",
    "how",
    "are",
    "have",
    "does",
    "can",
    "for",
    "did",
    "now",
    "why",
    "investigate",
    "has",
    "had",
    "their",
    "our",
}

SQL = text("""
 WITH latest AS MATERIALIZED (
   SELECT DISTINCT ON (r.id) r.id,r.location,r.external_id,r.provider,r.source_uri,
      v.revision,v.title,v.body,v.occurred_at,coalesce(v.source_updated_at,v.occurred_at) as source_updated_at,v.author,v.assertions,v.terms,v.embedding
   FROM resources r JOIN resource_versions v ON (r.org,r.id)=(v.org,v.resource_id)
   WHERE r.org=:org
   ORDER BY r.id,v.revision DESC
 )
 SELECT id,location,external_id,provider,source_uri,revision,title,body,occurred_at,source_updated_at,author,assertions,
    CASE WHEN :lexical THEN ts_rank_cd(terms,to_tsquery('english',:words),32) ELSE 0 END AS lexical,
    CASE WHEN :dense THEN 1-(embedding <=> CAST(:embedding AS vector)) ELSE 0 END AS semantic
 FROM latest ORDER BY id
""")


def words(query):
    return list(
        dict.fromkeys(
            x for x in WORDS.findall(query.lower()) if len(x) > 1 and x not in STOP
        )
    )[:40]


def linked(row):
    return {
        canonical(fact["predicate"], fact["object"]).casefold()
        for fact in row["assertions"]
        if fact["predicate"] in ("tracks", "references", "mentions customer")
    }


def graph_bonus(query, rows, scores, expand):
    """Traverse customer -> report -> issue number -> other reports / issue.
    Avoid linking an ambiguous bare issue number to multiple repositories.
    """
    index = defaultdict(set)
    tracks = Counter()
    for row in rows:
        for key in linked(row):
            index[key].add(row["id"])
        if row["provider"] == "github":
            tracks["#" + row["external_id"].split("/")[-1]] += 1
    querykeys = {"#" + n for n in ISSUE.findall(query)} & index.keys()
    for key in index:
        if key.startswith("#") and key[1:].isdigit():
            continue
        names = next(
            (aliases for name, aliases in ALIASES.items() if name.lower() == key),
            (key,),
        )
        if any(
            re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", query, re.IGNORECASE)
            for alias in names
        ):
            querykeys.add(key)
    direct = set().union(*(index[k] for k in querykeys))
    frontier = direct or set(sorted(scores, key=scores.get, reverse=True)[:2])
    bridges = set().union(*(linked(r) for r in rows if r["id"] in frontier))
    neighbors = set().union(
        *(index[k] for k in bridges if k.startswith("#") and tracks[k] == 1)
    )
    for row in rows:
        key = row["id"]
        if key in direct:
            scores[key] += 0.11
        if expand and key in neighbors:
            scores[key] += (
                (0.115 if row["provider"] == "github" else 0.11) if direct else 0.009
            )
        if (
            row["provider"] == "github"
            and ("#" + row["external_id"].split("/")[-1]) in querykeys
        ):
            scores[key] += 0.18


def rank(
    conn: Connection, org: str, query: str, strategy: Strategy = "graph", limit: int = 6
):
    dense = strategy != "keyword"
    terms = words(query)
    numbers = set(ISSUE.findall(query))
    params = {
        "org": org,
        "dense": dense,
        "lexical": strategy != "vector",
        "words": " | ".join(terms) or "zzemptyqueryzz",
        "embedding": vector(query) if dense else None,
        "numbers": list(numbers),
        "k": limit,
    }
    if strategy in ("keyword", "vector", "hybrid"):
        return [
            {**row, "score": round(row.score, 6)}
            for row in conn.execute(RANKED, params).mappings()
        ]
    rows = [dict(r) for r in conn.execute(SQL, params).mappings()]
    if numbers:
        for row in rows:
            if (
                row["provider"] == "github"
                and row["external_id"].split("/")[-1] in numbers
            ):
                row["lexical"] += 1
    scores = Counter()
    for field in ("lexical", "semantic"):
        ranked = sorted(rows, key=lambda r: r[field] or 0, reverse=True)
        for position, row in enumerate(ranked, 1):
            if (row[field] or 0) > 0:
                scores[row["id"]] += 1 / (10 + position)
    graph_bonus(query, rows, scores, strategy in ("graph", "review"))
    ranked = sorted(
        (r for r in rows if scores[r["id"]] > 0), key=lambda r: -scores[r["id"]]
    )
    if strategy == "review":
        suggestions = review_matches(query, ranked, rows)
        if suggestions:
            ids = {s["id"] for s in suggestions}
            organic = [r for r in ranked if r["id"] not in ids]
            ranked = organic[:2] + suggestions + organic[2:]
    return [dict(r, score=round(scores[r["id"]], 6)) for r in ranked[:limit]]
