"""Suggest possible links in opt-in search results. Never save an inferred edge."""

import itertools
import re
from datetime import timedelta

from synapse.knowledge import ISSUE, canonical


def phrases(text):
    tokens = re.findall(r"[a-z0-9]+", text.casefold())
    return {
        (a, b)
        for a, b in itertools.pairwise(tokens)
        if len(a) > 2
        and len(b) > 2
        and not {"the", "and", "for", "with", "from"} & {a, b}
    }


def values(row, predicate):
    return {
        canonical(predicate, f["object"]).casefold()
        for f in row["assertions"]
        if f["predicate"] == predicate
    }


def review_matches(query, ranked, visible):
    """Return review-only candidates from the same authorized snapshot as ranking."""
    if ISSUE.search(query):
        return []
    customers = {
        name
        for row in ranked[:5]
        for name in values(row, "mentions customer")
        if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", query, re.IGNORECASE)
    }
    if len(customers) != 1:
        return []
    reports = [
        row
        for row in ranked[:5]
        if row["provider"] in ("slack", "gmail")
        and values(row, "mentions customer") == customers
    ]
    if not reports or any(values(r, "references") for r in reports):
        return []

    # One week is a review window, not evidence of a relationship. Text alone
    # cannot establish ownership, even when exactly one visible issue matches.
    matches = {}
    for report in reports:
        terms = phrases(report["body"])
        for issue in visible:
            if issue["provider"] != "github" or abs(
                issue["occurred_at"] - report["occurred_at"]
            ) > timedelta(days=7):
                continue
            if values(issue, "mentions customer") - customers:
                continue
            projects = values(report, "part of")
            if projects and values(issue, "part of") - projects:
                continue
            title = terms & phrases(issue["title"])
            body = (terms & phrases(issue["body"])) - title
            if title and body:
                matches[issue["id"], report["id"]] = (issue, report, title, body)
    if len(matches) != 1:
        return []

    issue, report, title, body = next(iter(matches.values()))
    refs = values(issue, "tracks")
    if len(refs) != 1 or sum(bool(refs & values(r, "tracks")) for r in visible) != 1:
        return []
    # Look for a second record, including competing references
    # whose issue may be absent from the reader's current snapshot.
    related = []
    for row in visible:
        if row["provider"] not in ("slack", "gmail") or row["id"] == report["id"]:
            continue
        if abs(row["occurred_at"] - report["occurred_at"]) > timedelta(days=7):
            continue
        links = values(row, "references")
        if not links or not title & phrases(row["body"]):
            continue
        if links != refs:
            return []
        if values(row, "mentions customer") - customers:
            continue
        if values(report, "part of") and values(row, "part of") - values(
            report, "part of"
        ):
            continue
        related.append(row)
    if len(related) != 1:
        return []
    note = {
        "verification_required": True,
        "report": report["id"],
        "issue": issue["id"],
        "title_phrase": " ".join(min(title)),
        "body_phrase": " ".join(min(body)),
        "corroboration": related[0]["id"],
        "reason": "Two records share phrases with a ticket within seven days. Verify the link before relying on it.",
    }
    return [dict(r, review=note) for r in [issue, related[0]]]
