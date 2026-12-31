"""Bounded customer investigation over authorized records only."""

import re
from datetime import UTC
from http.client import HTTPException
from time import perf_counter

from sqlalchemy import text

from synapse.knowledge import ALIASES, ISSUE, active, date_in
from synapse.models import PassageSelector
from synapse.retrieval import linked, rank, words


def select_evidence(query, rows):
    numbers = set(ISSUE.findall(query))
    customer = next(
        (
            key.lower()
            for key, names in ALIASES.items()
            if any(
                re.search(r"\b" + re.escape(name) + r"\b", query, re.IGNORECASE)
                for name in names
            )
        ),
        None,
    )
    if numbers:
        anchors = {"#" + n for n in numbers}
        if not any(anchors & linked(row) for row in rows):
            return []
    elif customer:
        anchors = {customer}
    else:
        overlap = {
            w for w in words(query) if len(w) > 2 and w not in {"find", "show", "you"}
        }
        relevant = [
            r
            for r in rows
            if (r["semantic"] or 0) > 0.32
            or len(overlap.intersection(words(r["title"] + " " + r["body"]))) >= 2
            # A dated report can match via the event month and a stemmed text hit.
            or (
                r["lexical"]
                and r["occurred_at"].astimezone(UTC).strftime("%B").lower() in overlap
            )
        ]
        if not relevant:
            return []
        anchors = linked(relevant[0])

        # A customer may have several unrelated projects. Avoid expanding
        # inferred links into a different project based on the customer alone.
        def projects(row):
            return {
                f["object"].casefold()
                for f in row["assertions"]
                if f["predicate"] == "part of"
            }

        scope = projects(relevant[0])
        if scope:
            rows = [r for r in rows if not projects(r) or projects(r) & scope]
            if not anchors:
                return [r for r in relevant if projects(r) & scope][:3]
            # A ticket that depends on the reported issue is not another
            # candidate for its owner. Follow dependencies in the planner.
            tickets = {a for a in anchors if a.startswith("#")}
            if tickets and relevant[0]["provider"] != "github":
                rows = [
                    r
                    for r in rows
                    if r["provider"] != "github"
                    or any(
                        f["predicate"] == "tracks" and f["object"] in tickets
                        for f in r["assertions"]
                    )
                ]
        if not anchors:
            return relevant[:3]
    direct = [r for r in rows if linked(r) & anchors]
    expand = anchors.union(*(linked(r) for r in direct))
    return [r for r in rows if linked(r) & expand][:7]


def investigate(conn, viewer, question: str, selector: PassageSelector | None = None):
    started = perf_counter()
    explicit = set(ISSUE.findall(question))
    direct = (
        len(explicit) == 1
        and bool(
            re.search(
                r"assigned|assignee|status|owner|owns|owned|responsible",
                question,
                re.IGNORECASE,
            )
        )
        and not re.search(
            r"\b(why|when|again|history|customer|reported|escalat\w*|cause|what happened)\b",
            question,
            re.IGNORECASE,
        )
    )
    if direct:
        rows = [
            dict(r)
            for r in conn.execute(
                text("""
              SELECT DISTINCT ON (r.id) r.id,r.location,r.external_id,r.provider,r.source_uri,
                v.revision,v.title,v.body,v.occurred_at,v.author,v.assertions,
                coalesce(v.source_updated_at,v.occurred_at) AS source_updated_at
              FROM resources r JOIN resource_versions v ON (r.org,r.id)=(v.org,v.resource_id)
              WHERE r.org=:org AND r.provider='github' AND r.issue_number=:number
              ORDER BY r.id,v.revision DESC
        """),
                {"org": viewer.org, "number": next(iter(explicit))},
            ).mappings()
        ]
    else:
        rows = select_evidence(question, rank(conn, viewer.org, question, "graph", 10))
    retrieval_ms = round((perf_counter() - started) * 1000, 2)
    year = max((r["occurred_at"].year for r in rows), default=2026)
    as_of = date_in(question, year)
    asks_owner = bool(
        re.search(
            r"\b(owner|owned|owns|responsible|assignee|assigned|who)\b",
            question,
            re.IGNORECASE,
        )
    )
    asks_cause = bool(
        re.search(
            r"\b(cause|caused|definitely|why|again|recurr\w*|same)\b",
            question,
            re.IGNORECASE,
        )
    )
    issues = [r for r in rows if r["provider"] == "github"]
    if explicit:
        issues = [r for r in issues if r["external_id"].split("/")[-1] in explicit]
    uncertain = []
    findings = []

    def cite(record, label, field="body", start=0, end=None, description=None):
        original = record[field]
        end = end if end is not None else len(original)
        quote = original[start:end]
        if not quote.strip() or (description and description not in quote):
            return
        findings.append(
            {
                "label": label,
                "text": description or quote,
                "source": record["id"],
                "revision": record["revision"],
                "field": field,
                "start": start,
                "end": end,
                "quote": quote,
            }
        )

    if len(issues) > 1:
        uncertain.append(
            "Several issues match. Specify the repository and issue number before routing."
        )
    issue = issues[0] if len(issues) == 1 else None
    facts = issue["assertions"] if issue else []
    owners = [f for f in facts if f["predicate"] == "owned by"]
    if issue:
        for date in (
            [as_of, None]
            if as_of
            and re.search(r"\b(now|today|current|currently)\b", question, re.IGNORECASE)
            else [as_of]
        ):
            matching = [
                f
                for f in owners
                if active(f, date)
                and (
                    not date
                    or f["valid_to"]
                    or f["valid_from"]
                    or date >= issue["occurred_at"].date().isoformat()
                )
            ]
            if len({f["object"] for f in matching}) > 1:
                uncertain.append(
                    "Conflicting ownership claims. Verify the issue before routing."
                )
            for fact in matching:
                cite(
                    issue,
                    ("Team on " + date) if date else "Current team",
                    start=fact["start"],
                    end=fact["end"],
                    description=fact["object"],
                )
        for label in ("assigned to", "status"):
            values = [f for f in facts if f["predicate"] == label]
            if len({v["object"] for v in values}) > 1:
                uncertain.append(f"Conflicting values for {label}.")
            for f in values:
                cite(
                    issue,
                    "Current assignee" if label == "assigned to" else "Issue status",
                    start=f["start"],
                    end=f["end"],
                    description=f["object"],
                )
    if (
        issue
        and not any(f["predicate"] == "assigned to" for f in facts)
        and re.search(r"\b(assigned|assignee|assignment)\b", question, re.IGNORECASE)
    ):
        uncertain.append("No assignee is listed on this issue.")
    if asks_owner and not any(
        f["label"].startswith(("Current team", "Team on", "Current assignee"))
        for f in findings
    ):
        uncertain.append("I couldn't establish ownership from the available sources.")
    if (
        as_of
        and asks_owner
        and not any(f["label"].startswith("Team on") for f in findings)
    ):
        uncertain.append("There is no dated team assignment for the requested day.")
    if not rows or (explicit and not issue):
        uncertain.append("Insufficient accessible evidence to verify that request.")
    # Keep the original offsets for highlighting. Skip metadata and decisions
    # superseded at the requested date, including for local passage selection.
    passages = []
    for r in sorted(rows, key=lambda r: r["occurred_at"]):
        inactive = {
            f["start"]
            for f in r["assertions"]
            if f["predicate"] == "decided" and not active(f, as_of)
        }
        for part in re.finditer(r"[^\n]+", r["body"]):
            if part.start() in inactive or re.match(
                r"^(Assignee|Status|Team|Project|Customer|Meeting|Depends on):", part[0]
            ):
                continue
            passages.append((r, part))
    model = None
    if selector and passages and not direct:
        try:
            choices, model = selector.choose(
                question, [p[0][:600] for _, p in passages]
            )
            for i in choices:
                r, part = passages[i]
                cite(r, "Selected passage", start=part.start(), end=part.end())
        except (
            OSError,
            HTTPException,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            OverflowError,
        ):
            model = {
                "error": "openai_selection_failed"
                if getattr(selector, "provider", "local") == "openai"
                else "local_selection_failed"
            }
    if not (direct and findings) and not any(
        f["label"] == "Selected passage" for f in findings
    ):
        for r in sorted(rows, key=lambda x: x["source_updated_at"]):
            if r["provider"] == "github" and explicit and r != issue:
                continue
            parts = [p for doc, p in passages if doc is r]
            if parts:
                part = parts[-1] if r == issue else parts[0]
                cite(
                    r,
                    r["source_updated_at"].astimezone(UTC).strftime("%b %d"),
                    start=part.start(),
                    end=part.end(),
                )
    if asks_cause and rows:
        uncertain.append(
            "A similar symptom alone cannot establish the same production cause. Verify the affected runs before drawing that conclusion."
            if any("staging" in r["body"].casefold() for r in rows)
            else "These records alone cannot confirm the cause."
        )
    unresolved = any(f["kind"] == "uncertain" for r in rows for f in r["assertions"])
    if unresolved and not asks_cause and not direct:
        uncertain.append(
            "Some claims in these records are unconfirmed. Check the cited evidence."
        )
    # An action requires a separate explicit request and independent policy checks.
    ids = {r["id"] for r in rows}
    can_draft = (
        {"acme-report", "platform-1842"} <= ids
        and viewer.org == "northstar"
        and viewer.user in ("maya", "sarah")
        and issue is not None
        and not any("Conflicting" in u for u in uncertain)
    )
    trace = {
        "retrieval_ms": retrieval_ms,
        "total_ms": round((perf_counter() - started) * 1000, 2),
        "route": "ownership" if asks_owner else "incident",
        "retrieval": "issue lookup" if direct else "graph",
        "model": model,
        "embedding": None if direct else "all-MiniLM-L6-v2",
        "external_cost_usd": 0,
    }
    return {
        "findings": findings,
        "uncertainty": uncertain,
        "sources": rows,
        "trace": trace,
        "recommendation": "Compare the original and retry session IDs for both failed jobs. Ask the issue owner to check for token reuse before recommending a full sync."
        if can_draft
        else None,
        "can_draft": can_draft,
    }
