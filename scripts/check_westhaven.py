"""Run the fixed Westhaven questions against a signed-in loopback workspace."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from time import perf_counter

from browser_session import BASE, sign_in
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = ROOT / "evaluations/westhaven.jsonl"
PRIVATE = {
    "coast-scan",
    "qr-complaint",
    "credit-complaint",
    "yard-complaint",
    "lantern-usd",
    "keel-usd",
    "drift-usd",
}
ENGINEERING = {"confidential", "t612", "t613"}
TOTALS = ("previous", "current", "start", "end", "change", "percent")


def check(case, data, records):
    """Validate access and citation provenance separately from answer content."""
    failures = []
    sources = {row["id"]: row for row in data["sources"]}
    findings = data["findings"]
    for key, row in sources.items():
        if key not in records or any(
            row[k] != records[key][k]
            for k in (
                "revision",
                "body",
                "author",
                "title",
                "external_id",
                "provider",
                "location",
            )
        ):
            raise AssertionError(f"Unexpected source or version {key}")
    for f in findings:
        r = records[f["source"]]
        if (
            f["source"] not in sources
            or f["revision"] != r["revision"]
            or not 0 <= f["start"] < f["end"] <= len(r[f["field"]])
            or not f["text"].strip()
            or f["text"] not in f["quote"]
            or r[f["field"]][f["start"] : f["end"]] != f["quote"]
        ):
            raise AssertionError("Bad citation")
    if case["user"] == "ben" and any(
        token in json.dumps(data)
        for token in ("BRASS-73", "Omar Lane", "KITE-814", "Kim Ross")
    ):
        raise AssertionError("Restricted content in an answer")
    if data["can_draft"]:
        raise AssertionError("Draft permission outside the sandbox")
    note = " ".join(data["uncertainty"])
    action = data["recommendation"] or ""
    analysis = data.get("analysis") or {}
    totals = analysis.get("totals")
    if case.get("empty") and (sources or findings or not note):
        failures.append("expected abstention")
    for key, parts in case.get("facts", {}).items():
        assert key in records, key
        evidence = [f["text"] for f in findings if f["source"] == key]
        for part in parts:
            assert part in records[key]["body"], (part, key)
            if not any(part in line for line in evidence):
                failures.append(f"{key} missing {part}")
    if "label" in case and not any(
        f["label"] == case["label"] and f["text"] in case["facts"].get(f["source"], [])
        for f in findings
    ):
        failures.append("missing dated attribution")
    if any(
        word in " ".join([f["text"] for f in findings] + [note, action])
        for word in case.get("exclude", [])
    ):
        failures.append("obsolete or unrelated claim")
    if not re.search(case.get("warning", ""), note, re.IGNORECASE):
        failures.append("missing warning")
    if case.get("stop") and action:
        failures.append("unexpected recommendation")
    if case.get("next", "").lower() not in action.lower():
        failures.append("wrong next step")
    if "teams" in case and analysis.get("teams") != case["teams"]:
        failures.append("wrong teams")
    if case.get("noTotals") and totals is not None:
        failures.append("unsupported comparison")
    if "totals" in case and (
        not totals or [totals[k] for k in TOTALS] != case["totals"]
    ):
        failures.append("wrong periods or arithmetic")
    return failures


def login(browser, user):
    page = browser.new_page(viewport={"width": 1320, "height": 850})
    sign_in(page, "westhaven_" + user)
    session = page.request.get(BASE + "/api/me").json()["session"]
    headers = {"X-Synapse-Session": session, "X-Synapse-Action": "review"}
    rows = page.request.get(BASE + "/api/evidence", headers=headers).json()
    records = {r["id"]: r for r in rows}
    restricted = (PRIVATE if user != "ada" else set()) | (
        ENGINEERING if user == "ben" else set()
    )
    assert len(records) == 56 - len(restricted) and not restricted.intersection(records)
    assert records["t610"]["revision"] == records["keel-log"]["revision"] == 2
    for key in restricted | {"acme-report"}:
        assert (
            page.request.get(BASE + "/api/evidence/" + key, headers=headers).status
            == 404
        )
    return page, headers, records


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--split", choices=["development", "holdout", "all"], default="development"
    )
    parser.add_argument(
        "--browser",
        action="store_true",
        help="Type every question in Chrome and inspect rendered findings",
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="Enable both local Ollama options and record actual model use",
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--inspect", type=Path, help="Write synthetic answers for manual review"
    )
    opts = parser.parse_args()
    cases = [json.loads(line) for line in QUESTIONS.read_text().splitlines()]
    assert len(cases) == len({c["q"] for c in cases}) == 50
    sessions = {}
    report = []
    answers = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome" if opts.browser else None)
        for n, c in enumerate(cases, 1):
            split = "development" if n <= 40 else "holdout"
            if opts.split not in (split, "all"):
                continue
            user = c["user"]
            if user not in sessions:
                sessions[user] = login(browser, user)
                if opts.local and opts.browser:
                    new_page = sessions[user][0]
                    new_page.get_by_role("button", name="AI options").click()
                    new_page.get_by_label("Plan with local Ollama").check()
                    new_page.get_by_label("Select passages with local Ollama").check()
            page, headers, records = sessions[user]
            started = perf_counter()
            if opts.browser:
                box = page.get_by_label("Investigation question")
                box.fill(c["q"])
                with page.expect_response(
                    BASE + "/api/investigate", timeout=95000
                ) as pending:
                    box.press("Enter")
                response = pending.value
            else:
                response = page.request.post(
                    BASE + "/api/investigate",
                    headers=headers,
                    data={
                        "question": c["q"],
                        "plan_with_model": opts.local,
                        "local_model": opts.local,
                    },
                    timeout=95000,
                )
            assert response.ok, (n, response.status)
            data = response.json()
            failures = check(c, data, records)
            planning = data["trace"].get("planning") or {}
            selection = data["trace"].get("model") or {}
            if opts.local and (
                selection.get("error") or planning.get("mode") == "fallback"
            ):
                failures.append("local inference unavailable")
            if opts.browser:
                brief = page.locator(".brief")
                brief.wait_for()
                rendered = " ".join(brief.inner_text().split())
                expected = [f["text"] for f in data["findings"]] + data["uncertainty"]
                if data["recommendation"]:
                    expected.append(data["recommendation"])
                if any(" ".join(s.split()) not in rendered for s in expected):
                    failures.append("missing rendered text")
                if brief.locator("button.cite").count() != len(data["findings"]):
                    failures.append("missing citation control")
                if data["findings"]:
                    button = brief.locator("button.cite").first
                    quote = button.get_attribute("title")
                    button.click()
                    dialog = page.locator("dialog.citation")
                    marked = dialog.locator("mark").text_content()
                    title = dialog.locator("h2").text_content()
                    if marked != quote or not any(
                        f["quote"] == marked and records[f["source"]]["title"] == title
                        for f in data["findings"]
                    ):
                        failures.append("wrong source highlight")
                    dialog.get_by_role("button", name="Close", exact=True).click()
                    dialog.wait_for(state="detached")
                if "totals" in c and not failures:
                    delta = c["totals"][4]
                    summary = brief.locator(".snapshot").inner_text()
                    if (f"${abs(delta):,}" if delta else "No change") not in summary:
                        failures.append("wrong chart value")
            elapsed = round(1000 * (perf_counter() - started), 1)
            report.append(
                {
                    "id": n,
                    "user": user,
                    "group": c["group"],
                    "split": split,
                    "route": data["trace"]["route"],
                    "planner": planning.get("mode", "rules"),
                    "selector": selection.get("name"),
                    "citations": len(data["findings"]),
                    "sources": [r["id"] for r in data["sources"]],
                    "ms": elapsed,
                    "failures": failures,
                }
            )
            answers[n] = data
            if failures:
                print(n, c["q"], failures, flush=True)
        for page, headers, _ in sessions.values():
            assert page.request.post(
                BASE + "/api/session/logout", headers=headers, data={}
            ).ok
        browser.close()
    if opts.inspect:
        opts.inspect.write_text(json.dumps(answers, indent=2))
    opts.out.write_text(json.dumps(report, indent=2) + "\n")
    print(Counter(row["group"] for row in report if row["failures"]))
    passed = sum(not r["failures"] for r in report)
    print(
        f"{passed}/{len(report)} passed, {sum(r['citations'] for r in report)} citation spans checked"
    )
    raise SystemExit(int(passed != len(report)))


if __name__ == "__main__":
    run()
