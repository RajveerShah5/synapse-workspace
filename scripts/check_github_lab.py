"""Optional local browser test for the four Juniper issues after the restore drill."""

from browser_session import sign_in
from playwright.sync_api import expect, sync_playwright

QUESTION = "Is Juniper ready to ship? What must happen first and what rollout policy did we choose?"

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 1050})
    sign_in(page, "github-lab_reviewer")
    box = page.get_by_label("Investigation question")
    page.get_by_role("button", name="AI options").click()
    page.get_by_label("Plan with local Ollama").check()

    def ask(question):
        box.fill(question)
        with page.expect_response(
            lambda r: r.url.endswith("/api/investigate"), timeout=65000
        ) as response:
            box.press("Enter")
        assert response.value.status == 200
        result = response.value.json()
        print(
            result["trace"]["planning"],
            result["trace"]["steps"],
            result["uncertainty"],
            flush=True,
        )
        sources = {row["id"]: row for row in result["sources"]}
        for finding in result["findings"]:
            source = sources[finding["source"]]
            assert finding["revision"] == source["revision"]
            assert (
                finding["quote"]
                == source[finding["field"]][finding["start"] : finding["end"]]
            )
        assert not result["can_draft"]
        return result

    result = ask(QUESTION)
    assert result["trace"]["planning"]["mode"] == "local"
    assert len(result["sources"]) == 4
    assert "#2" in result["recommendation"]
    assert "Start with one site" in str(result["findings"])
    expect(page.locator(".findings")).to_contain_text("closed")
    page.locator(".trace summary").click()
    page.screenshot(path=".local/juniper.png", full_page=True)
    page.locator(".source-row").filter(has_text="Juniper restore drill").click()
    expect(page.locator("dialog.citation[open]")).to_contain_text(
        "Verified all 240 fictional records"
    )
    page.get_by_role("button", name="Close", exact=True).click()
    result = ask("Who owns #1?")
    assert result["trace"]["planning"]["mode"] == "direct"
    assert len(result["sources"]) == 1 and "Delivery" in str(result["findings"])
    other = browser.new_page()
    sign_in(other, "solstice_riley", "#overview")
    expect(other.locator(".overview")).to_be_visible()
    expect(other.get_by_text("Juniper", exact=False)).to_have_count(0)
    browser.close()
    print(
        "Juniper plan, exact citations, closed dependency, direct lookup and tenant separation passed."
    )
