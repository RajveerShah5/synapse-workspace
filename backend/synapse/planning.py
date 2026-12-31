"""Route ambiguous questions without giving the model tools, evidence or identifiers to invent."""

import re
from http.client import HTTPException
from time import perf_counter

from synapse.models import Ollama, ReadPlan

SIMPLE_LOOKUP = re.compile(
    r"(?:who (?:owns|owned|is assigned to|is responsible for)|(?:what(?:'s| is) (?:the )?)?(?:status|owner|assignee)(?: of| for)?) "
    r"(?:#\d{1,12}|issue \d{1,12}|it|this)(?: on (?:20\d\d-\d\d-\d\d|\w+ \d{1,2}(?:,? 20\d\d)?))?[?!. ]*",
    re.IGNORECASE,
)


def propose(question, model=None):
    if SIMPLE_LOOKUP.fullmatch(question):
        return None, {"mode": "direct", "ms": 0}
    started = perf_counter()
    try:
        model = model or Ollama()
        plan, stats = model.plan(question)
        plan = ReadPlan.model_validate(plan)
        report = {"mode": model.provider, **plan.model_dump(), **stats}
    except (
        OSError,
        HTTPException,
        KeyError,
        IndexError,
        ValueError,
        TypeError,
        OverflowError,
    ):
        plan, report = None, {"mode": "fallback"}
    report["ms"] = round((perf_counter() - started) * 1000, 2)
    return plan, report


def next_check(status, edges):
    """Suggest a check only for an open dependency with no unresolved prerequisite."""
    targets = {target for values in edges.values() for target in values}
    if not targets or not targets <= status.keys():
        return None
    actionable = [
        n
        for n, state in status.items()
        if n in targets
        and state in {"blocked", "open", "in progress", "paused"}
        and all(status.get(target) == "closed" for target in edges.get(n, []))
    ]
    if actionable:
        return (
            "Verify the remaining work on "
            + ", ".join(actionable)
            + " before moving the dependent issues forward."
        )
    if all(status[target] == "closed" for target in targets):
        return "All listed dependencies are closed. Check the release criteria before proceeding."
    return None
