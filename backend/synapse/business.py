"""Compare explicit ledger totals and trace the supporting operational records."""

import re
from decimal import Decimal
from time import perf_counter

from sqlalchemy import text

from synapse.knowledge import active

LOSS = re.compile(
    r"\b(money (?:did we lose|lost)|lost money|financial losses?|profit|net loss)\b",
    re.IGNORECASE,
)
REVENUE = re.compile(
    r"\b(revenue|sales decline|monthly receipts)\b|" + LOSS.pattern, re.IGNORECASE
)
IMPACT = re.compile(
    r"\b(impact|affected|stakeholders?|downstream effects?|what changes if)\b",
    re.IGNORECASE,
)
AMOUNT = re.compile(
    r"^Revenue (20\d\d-(?:0[1-9]|1[0-2])): USD (\d{1,13})$", re.MULTILINE
)
PROJECTS = text("""
WITH latest AS (
 SELECT DISTINCT ON (r.id) r.id,r.provider,r.case_name,r.external_id,r.location,r.source_uri,
 v.revision,v.author,v.title,v.occurred_at,v.source_updated_at,v.body,v.assertions
 FROM resources r JOIN resource_versions v ON (r.org,r.id)=(v.org,v.resource_id)
 WHERE r.org=:org ORDER BY r.id,v.revision DESC
)
SELECT * FROM latest WHERE assertions @> '[{"predicate":"part of"}]'::jsonb ORDER BY id LIMIT 501
""")


def compare(amounts):
    if len(amounts) < 2 or any(len(values) != 1 for values in amounts.values()):
        return None
    previous, current = sorted(amounts)[-2:]
    a, b = next(iter(amounts[previous])), next(iter(amounts[current]))
    delta = b - a
    return {
        "previous": previous,
        "current": current,
        "start": a,
        "end": b,
        "change": delta,
        "percent": str((Decimal(delta) * 100 / a).quantize(Decimal("0.1")))
        if a
        else None,
    }


def business(conn, viewer, question):
    started = perf_counter()
    revenue = bool(REVENUE.search(question))
    projects = {}
    for row in conn.execute(PROJECTS, {"org": viewer.org}).mappings():
        names = {
            f["object"].casefold()
            for f in row.assertions
            if f["predicate"] == "part of"
        }
        if len(names) == 1:
            projects.setdefault(next(iter(names)), []).append(dict(row))
    matches = [
        p
        for p in projects
        if re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", question, re.IGNORECASE)
    ]
    rows = (
        projects[matches[0]]
        if len(matches) == 1 and sum(map(len, projects.values())) <= 500
        else []
    )
    steps = ["Matched the named project against visible current revisions"]
    findings = []
    sources = []
    warnings = []
    teams = set()
    decisions = set()
    amounts = {}
    totals = None

    def cite(row, label, start, end, value=None):
        quote = row["body"][start:end]
        if not quote or (value and value not in quote):
            return
        findings.append(
            {
                "source": row["id"],
                "revision": row["revision"],
                "field": "body",
                "start": start,
                "end": end,
                "label": label,
                "quote": quote,
                "text": value or quote,
            }
        )

    if not rows or len(rows) > 32:
        warnings.append(
            "Name one accessible project with at most 32 records to narrow this investigation."
        )
        rows = []
    for row in rows:
        before = len(findings)
        if row["provider"] == "ledger":
            if revenue:
                for match in AMOUNT.finditer(row["body"]):
                    amounts.setdefault(match[1], set()).add(int(match[2]))
                    cite(row, "Recorded revenue", *match.span())
        else:
            for fact in row["assertions"]:
                pred = fact["predicate"]
                if not active(fact, None) or pred not in {
                    "owned by",
                    "assigned to",
                    "status",
                    "depends on",
                    "decided",
                }:
                    continue
                if pred == "owned by":
                    teams.add(fact["object"])
                if pred == "decided":
                    decisions.add(fact["object"])
                cite(
                    row,
                    {
                        "owned by": "Team",
                        "assigned to": "Contact",
                        "status": "Status",
                        "depends on": "Dependency",
                        "decided": "Decision",
                    }[pred],
                    fact["start"],
                    fact["end"],
                    fact["object"],
                )
            detail = row["body"].split("\n\n")[-1].strip()[:340]
            if detail and not detail.startswith(
                ("Decision ", "Synthetic test fixture.")
            ):
                offset = row["body"].rindex(detail)
                cite(row, "Context", offset, offset + len(detail))
        if len(findings) > before:
            sources.append(row)
    if revenue:
        totals = compare(amounts)
        if LOSS.search(question):
            warnings.append(
                "Profit or loss is unknown. Revenue alone cannot establish it without costs."
            )
        steps.append(
            "Compared the two latest unambiguous ledger periods with integer arithmetic"
        )
        if not totals:
            warnings.append(
                "Two consistent, authorized revenue totals were unavailable. No change was calculated."
            )
        else:
            warnings.append(
                "The records cannot establish how much any event contributed to the revenue figures."
            )
    if len(decisions) > 1:
        warnings.append(
            "Current decision records differ. Reconcile the policies before acting."
        )
    steps.append("Checked active decisions, source spans and affected teams")
    ms = round((perf_counter() - started) * 1000, 2)
    return {
        "findings": findings,
        "sources": sources,
        "uncertainty": warnings,
        "can_draft": False,
        "analysis": {
            "totals": totals,
            "teams": sorted(teams),
            "decisions": len(decisions),
        },
        "recommendation": (
            "Review the conflicting instructions with the affected teams before proceeding."
            if len(decisions) > 1
            else "Compare individual invoices with the ledger before attributing a cause."
            if totals
            else None
        ),
        "trace": {
            "route": "revenue" if revenue else "impact",
            "steps": steps,
            "retrieval": "project evidence",
            "model": None,
            "embedding": None,
            "retrieval_ms": ms,
            "total_ms": ms,
            "external_cost_usd": 0,
        },
    }
