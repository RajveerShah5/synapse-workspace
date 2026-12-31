"""A bounded read-only investigation plan. Retrieved text cannot schedule writes."""

import re
from collections import deque
from time import perf_counter

from fastapi import HTTPException
from sqlalchemy import text

from synapse.business import IMPACT, REVENUE, business
from synapse.intelligence import investigate
from synapse.knowledge import active, date_in
from synapse.planning import next_check
from synapse.retrieval import rank

ISSUE = re.compile(r"(?:#|issue\s+)(\d{1,12})\b", re.IGNORECASE)
DEPENDENCY = re.compile(
    r"\b(block\w*|depends?|dependencies|dependency|downstream|upstream|delayed?|"
    r"holding (?:us|it|things) up|held up)\b",
    re.IGNORECASE,
)
READINESS = re.compile(
    r"\b(?:(?:can we|should we|ready to) (?:ship|launch|release|roll out|deploy)"
    r"|ready for (?:launch|release|rollout|deployment))\b",
    re.IGNORECASE,
)
DECISION = re.compile(r"\b(decided|decisions?|superseded|agreed)\b", re.IGNORECASE)
MAX_LOOKUPS = 6


def resolve_context(conn, org, context):
    if context is None:
        return None
    row = conn.execute(
        text("""
        SELECT r.issue_number, v.revision FROM resources r JOIN resource_versions v
          ON (r.org,r.id)=(v.org,v.resource_id)
        WHERE r.org=:org AND r.id=:id AND r.provider='github'
        ORDER BY v.revision DESC LIMIT 1
    """),
        {"org": org, "id": context.id},
    ).one_or_none()
    if (
        not row
        or row.revision != context.revision
        or not re.fullmatch(r"\d{1,12}", row.issue_number)
    ):
        raise HTTPException(
            409, "The previous topic is unavailable or changed. Ask a new question."
        )
    return row.issue_number


def statement(source, fact, label):
    start, end = fact["start"], fact["end"]
    quote = source["body"][start:end]
    if fact["object"] not in quote:
        raise ValueError("Invalid evidence span")
    return {
        "source": source["id"],
        "revision": source["revision"],
        "field": "body",
        "start": start,
        "end": end,
        "quote": quote,
        "text": fact["object"],
        "label": label,
    }


def decisions(conn, viewer, question, numbers):
    candidates = rank(conn, viewer.org, question, "graph", 20)
    words = set(re.findall(r"\w+", question.casefold()))
    rows = []
    for r in candidates:
        facts = r["assertions"]
        if not any(f["predicate"] == "decided" for f in facts):
            continue
        targets = {
            f["object"].lstrip("#") for f in facts if f["predicate"] == "references"
        }
        projects = [f["object"].lower() for f in facts if f["predicate"] == "part of"]
        if (numbers and targets.intersection(numbers)) or (
            not numbers and any(set(p.split()) <= words for p in projects)
        ):
            rows.append(r)
    year = max((r["occurred_at"].year for r in rows), default=2026)
    date = date_in(question, year)
    all_dates = (
        bool(
            re.search(
                r"\b(history|changed|superseded|previous)\b", question, re.IGNORECASE
            )
        )
        and not date
    )
    findings = []
    for r in rows:
        for f in r["assertions"]:
            if f["predicate"] == "decided" and (all_dates or active(f, date)):
                findings.append(statement(r, f, "Decision on " + f["valid_from"]))
    return rows, findings


def is_project_review(question, context):
    return (
        not context
        and not ISSUE.search(question)
        and bool(REVENUE.search(question) or IMPACT.search(question))
    )


def execute(conn, viewer, question, selector=None, context=None, plan=None):
    start = perf_counter()
    steps = []
    numbers = list(dict.fromkeys(ISSUE.findall(question)))
    if is_project_review(question, context):
        return business(conn, viewer, question)
    if (
        not context
        and not numbers
        and re.search(r"\bwhat should we do about\b", question, re.IGNORECASE)
    ):
        review = business(conn, viewer, question)
        if review["sources"]:
            return review
    if not numbers and context:
        numbers = [resolve_context(conn, viewer.org, context)]
        question += f" #{numbers[0]}"
        steps.append("Rechecked the previous issue and revision")
    readiness = bool(READINESS.search(question))
    walk = readiness or bool(DEPENDENCY.search(question))
    decision = readiness or bool(DECISION.search(question))
    if plan:
        walk = walk or plan.dependencies
        decision = decision or plan.decisions
        checks = []
        if plan.dependencies:
            checks.append("dependencies")
        if plan.decisions:
            checks.append("dated decisions")
        steps.append(
            "Local model suggested " + (" and ".join(checks) or "standard retrieval")
        )
    if not (walk or decision or len(numbers) > 1):
        result = investigate(conn, viewer, question, selector)
        trace = result["trace"]
        steps.append(
            "Looked up the issue directly"
            if trace["retrieval"] == "issue lookup"
            else "Combined text, semantic and relationship matches"
        )
        if (trace.get("model") or {}).get("error"):
            steps.append("Local selection failed. Used exact source excerpts")
        elif trace.get("model"):
            steps.append("Checked local passage selections")
        if not result["sources"]:
            steps.append("Stopped because no accessible records matched")
        trace["steps"] = steps + ["Checked citations and action eligibility"]
        return result

    findings = []
    warnings = []
    sources = {}
    if decision:
        rows, claims = decisions(conn, viewer, question, numbers)
        steps.append("Matched dated decisions and checked validity intervals")
        findings.extend(claims)
        sources.update(
            (r["id"], r) for r in rows if any(c["source"] == r["id"] for c in claims)
        )
        if not claims:
            warnings.append(
                "No dated decision matched. Include a project name or an issue reference."
            )
        elif len(claims) > 1 and not re.search(
            r"history|changed|superseded|previous", question, re.IGNORECASE
        ):
            warnings.append(
                "Several decisions match. Verify the sources before acting."
            )

    if walk and not numbers:
        # A named project can anchor a path even when the user has no ticket number.
        query_words = set(re.findall(r"\w+", question.casefold()))
        records = rank(conn, viewer.org, question, "graph", 21)
        project_rows = [
            r
            for r in records
            if r["provider"] == "github"
            and any(
                f["predicate"] == "part of"
                and set(f["object"].casefold().split()) <= query_words
                for f in r["assertions"]
            )
        ]
        upstream = {
            f["object"]
            for row in project_rows
            for f in row["assertions"]
            if f["predicate"] == "depends on"
        }
        roots = [
            r
            for r in project_rows
            if "#" + r["external_id"].split("/")[-1] not in upstream
            and (
                not upstream
                or any(f["predicate"] == "depends on" for f in r["assertions"])
            )
        ]
        if len(roots) == 1 and len(records) <= 20:
            steps.append("Resolved one starting issue from project dependencies")
            numbers = [roots[0]["external_id"].split("/")[-1]]
        elif not project_rows and not readiness:
            probe = investigate(conn, viewer, question)
            options = [r for r in probe["sources"] if r["provider"] == "github"]
            steps.append("No project match. Searched related records for one issue")
            if len(options) == 1:
                numbers = [options[0]["external_id"].split("/")[-1]]
        if not numbers:
            warnings.append("Specify one issue number to trace its dependencies.")
    include_issues = (
        walk
        or not decision
        or bool(
            re.search(
                r"\b(owner|owns|owned|status|assigned)\b", question, re.IGNORECASE
            )
        )
    )
    pending = deque((n, ()) for n in numbers if include_issues)
    visited = set()
    status = {}
    edges = {}
    while pending and len(visited) < MAX_LOOKUPS:
        number, path = pending.popleft()
        if number in path:
            warnings.append("A circular dependency needs review.")
            continue
        if number in visited:
            continue
        visited.add(number)
        prompt = "Owner and status of #" + number
        if not path:
            when = date_in(question, 2026)
            if when:
                prompt += " on " + when
                if re.search(r"\b(now|today|current)\b", question, re.IGNORECASE):
                    prompt += " and now"
        result = investigate(conn, viewer, prompt)
        steps.append(("Checked dependency #" if path else "Checked issue #") + number)
        if len(result["sources"]) != 1:
            warnings.append(f"Cannot verify #{number} from a unique accessible issue.")
            continue
        issue = result["sources"][0]
        sources[issue["id"]] = issue
        warnings.extend(f"#{number} · {msg}" for msg in result["uncertainty"])
        for claim in result["findings"]:
            findings.append({**claim, "label": f"#{number} · " + claim["label"]})
        if walk:
            for f in issue["assertions"]:
                if f["predicate"] == "status":
                    status["#" + number] = f["object"].casefold()
                if f["predicate"] == "depends on" and re.fullmatch(
                    r"#\d{1,12}", f["object"]
                ):
                    edges.setdefault("#" + number, []).append(f["object"])
                    findings.append(statement(issue, f, f"#{number} depends on"))
                    pending.append((f["object"][1:], (*path, number)))
    if pending:
        warnings.append("Reached the six-issue limit. Narrow the question to continue.")
    if walk and sources and not any("depends on" in f["label"] for f in findings):
        warnings.append("No explicit dependency links were available.")
    # Only retry speculative model routing. Explicit issue and decision questions
    # must continue to abstain when their exact evidence is unavailable.
    if (
        plan
        and not findings
        and not context
        and not visited
        and not readiness
        and not DECISION.search(question)
        and not DEPENDENCY.search(question)
    ):
        fallback = investigate(conn, viewer, question)
        fallback["can_draft"] = False
        fallback["recommendation"] = None
        fallback["uncertainty"].insert(
            0,
            "The suggested checks had no supporting records. Review related evidence below.",
        )
        fallback["trace"]["steps"] = steps + [
            "Retried once with permission-filtered text and semantic retrieval"
        ]
        fallback["trace"]["total_ms"] = round((perf_counter() - start) * 1000, 2)
        return fallback
    recommendation = next_check(status, edges) if walk and not warnings else None
    if readiness:
        blocked = [n for n, state in status.items() if state in {"blocked", "paused"}]
        if blocked:
            warnings.insert(
                0,
                "Check these blocked or paused issues before releasing: "
                + ", ".join(blocked)
                + ".",
            )
        else:
            warnings.insert(0, "These records alone cannot confirm release readiness.")
    ms = round((perf_counter() - start) * 1000, 2)
    return {
        "findings": findings,
        "sources": list(sources.values()),
        "uncertainty": list(dict.fromkeys(warnings)),
        "can_draft": False,
        "recommendation": recommendation,
        "trace": {
            "route": "plan",
            "steps": steps,
            "retrieval": "read-only plan",
            "model": None,
            "embedding": None,
            "retrieval_ms": ms,
            "total_ms": ms,
            "external_cost_usd": 0,
        },
    }
