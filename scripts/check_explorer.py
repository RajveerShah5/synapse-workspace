"""Verify a permission-scoped path from a customer to a ticket to its ownership history."""

from browser_session import BASE, member_key, sign_in
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1380, "height": 880})
    page.goto(BASE + "/#knowledge")
    page.screenshot(path=".local/signin.png")
    page.get_by_label("Open a key file").set_input_files(
        {
            "name": "member.key",
            "mimeType": "text/plain",
            "buffer": member_key("northstar_maya").encode(),
        }
    )
    expect(page.locator(".node-heading h2")).to_have_text("Acme")
    page.locator(".neighbors button").filter(has_text="#1842").click()
    expect(page.locator(".node-heading h2")).to_have_text("#1842")
    past = page.locator(".assertion").filter(has_text="until Mar 20, 2026")
    expect(past).to_contain_text("Integrations")
    expect(past.locator("blockquote")).to_contain_text("Platform took ownership")
    page.screenshot(path=".local/knowledge.png")
    page.get_by_label("Include past ownership").uncheck()
    expect(past).to_have_count(0)
    page.locator(".neighbors button").filter(has_text="Platform").click()
    expect(page.locator(".node-heading h2")).to_have_text("Platform")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    page.screenshot(path=".local/knowledge-mobile.png")
    page.locator(".proof>button").first.click()
    expect(page.locator("article .body")).to_contain_text("Platform took ownership")
    other = browser.new_page()
    sign_in(other, "northstar_noah", "#knowledge")
    expect(other.get_by_role("heading", name="Knowledge explorer")).to_be_visible()
    other.get_by_label("Find an entity").fill("#1842")
    expect(other.get_by_text("Reference only.", exact=False)).to_be_visible()
    expect(other.locator(".proof")).to_have_count(1)
    expect(other.locator(".proof")).to_contain_text(
        "Salesforce session refresh shipped"
    )
    expect(other.get_by_text("Platform took ownership", exact=False)).to_have_count(0)
    other.get_by_label("Find an entity").fill("Integrations")
    expect(other.get_by_text("No matching entities.")).to_be_visible()
    browser.close()
    print(
        "File login, entity navigation, provenance, history, mobile and restricted viewer passed."
    )
