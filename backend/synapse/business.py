"""Compare explicit ledger totals and trace the supporting operational records."""

import re
from decimal import Decimal
from time import perf_counter

from sqlalchemy import text

from synapse.knowledge import MONTH, MONTH_NUMBERS, active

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


PERIOD = re.compile(
    rf"\b(?:(20\d{{2}})-(0[1-9]|1[0-2])|({MONTH})\.?(?:\s+(20\d{{2}}))?)\b",
    re.IGNORECASE,
)


def comparison_periods(amounts, question):
    """One month means the preceding calendar month. Never substitute other periods."""
    # Do not turn a day-specific request into an entire month's comparison.
    if re.search(
        rf"\b(?:20\d{{2}}-\d{{2}}-\d{{2}}|{MONTH}\.? +\d{{1,2}})\b",
        question,
        re.IGNORECASE,
    ):
        return []
    matches = list(PERIOD.finditer(question))
    remaining = PERIOD.sub("", question)
    if re.search(
        r"\b(?:20\d\d|quarter\w*|q[1-4]|ytd|annual\w*|year\w*|week\w*|last month|this month)\b",
        remaining,
        re.IGNORECASE,
    ):
        return []
    if not matches:
        return sorted(amounts)[-2:]
    if len(matches) > 2:
        return []
    years = {m[1] or m[4] for m in matches} - {None}
    if not years:
        years = {p[:4] for p in amounts}
    requested = []
    for m in matches:
        year = m[1] or m[4]
        if not year and len(years) != 1:
            return []
        year = year or next(iter(years))
        month = int(m[2]) if m[2] else MONTH_NUMBERS[m[3].lower()]
        requested.append(f"{year}-{month:02}")
    if len(requested) == 1:
        previous = f"{int(year) - 1}-12" if month == 1 else f"{year}-{month - 1:02}"
        requested.insert(0, previous)
    if requested[0] > requested[1] and re.search(
        r"\bfrom\b.+\bto\b", question, re.IGNORECASE
    ):
        return []
    return sorted(set(requested))


def compare(amounts, question=""):
    periods = comparison_periods(amounts, question)
    if len(periods) != 2 or any(len(amounts.get(p, ())) != 1 for p in periods):
        return None
    previous, current = periods
    a, b = (next(iter(amounts[p])) for p in periods)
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
    if revenue:
        for row in rows:
            if row["provider"] == "ledger":
                for match in AMOUNT.finditer(row["body"]):
                    amounts.setdefault(match[1], set()).add(int(match[2]))
        totals = compare(amounts, question)
        # Put the citations for a calculated result before the project context.
        rows.sort(key=lambda row: row["provider"] != "ledger")
    for row in rows:
        before = len(findings)
        if row["provider"] == "ledger":
            if totals:
                for match in AMOUNT.finditer(row["body"]):
                    if match[1] in (totals["previous"], totals["current"]):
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
        if LOSS.search(question):
            warnings.append(
                "Profit or loss is unknown. Revenue alone cannot establish it without costs."
            )
        steps.append(
            f"Compared ledger totals for {totals['previous']} and {totals['current']}"
            if totals
            else "Checked for two unambiguous ledger periods"
        )
        if not totals:
            warnings.append(
                "The requested revenue comparison is unavailable. No change was calculated. Check access and specify one or two months with years."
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
            if len(decisions) > 1 and (not revenue or totals)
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
