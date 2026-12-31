"""Exercise source controls as a synthetic trainee and restore the original scope."""

from browser_session import sign_in
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1380, "height": 880})
    sign_in(page, "northstar_noah", "#integrations")
    github = page.get_by_role("region", name="GitHub")
    expect(github.get_by_text("Synced", exact=True)).to_be_visible()
    page.screenshot(path=".local/integrations.png")
    github.get_by_text("Exclude from workspace").click()
    github.get_by_text("Cancel", exact=True).click()
    github.get_by_text("Exclude from workspace").click()
    github.get_by_text("Confirm exclusion").click()
    try:
        expect(github.get_by_text("Excluded", exact=True)).to_be_visible()
        expect(page.locator("nav .health")).to_have_count(1)
        page.reload()
        expect(github.get_by_text("Include in workspace")).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.body.scrollWidth<=innerWidth")
    finally:
        github.get_by_text("Include in workspace").click()
        expect(github.get_by_text("View evidence")).to_be_visible()
    github.get_by_text("View evidence").click()
    expect(page.locator(".entry")).to_have_count(1)
    browser.close()
    print("Integration health, cancel, exclusion, persistence and restoration passed.")
