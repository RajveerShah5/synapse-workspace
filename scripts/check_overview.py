"""Verify multi-step investigations, source visibility, alerts and two private workflows."""

from browser_session import sign_in
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1420, "height": 970})
    sign_in(page, "solstice_riley", "#overview")
    expect(page.locator(".signal").first).to_be_visible()
    blocked = page.get_by_label("Blocked work", exact=True)
    if not blocked.is_checked():
        blocked.click()
        expect(blocked).to_be_checked()
    page.screenshot(path=".local/overview.png")
    initial = page.locator(".signal").count()
    page.get_by_role("button", name="Acknowledge", exact=True).first.click()
    expect(page.locator(".signal")).to_have_count(initial - 1)
    page.get_by_label("Show acknowledged").check()
    page.get_by_text("Reopen", exact=True).first.click()
    expect(page.get_by_text("Reopen", exact=True)).to_have_count(0)
    page.get_by_label("Blocked work", exact=True).click()
    expect(page.locator(".signal .flag").filter(has_text="Blocked work")).to_have_count(
        0
    )
    page.get_by_label("Blocked work", exact=True).click()
    expect(page.locator(".signal .flag").filter(has_text="Blocked work")).to_have_count(
        2
    )
    page.get_by_text("Project status", exact=True).click()
    expect(page.locator(".status-entry")).to_have_count(4)
    page.get_by_text("Approve private report").click()
    expect(page.get_by_text("Withdraw approval")).to_be_visible()
    page.screenshot(path=".local/report.png")
    page.get_by_text("Withdraw approval").click()
    expect(page.get_by_text("Approve private report")).to_be_visible()
    page.get_by_text("Onboarding", exact=True).click()
    page.locator(".reading input").first.click()
    expect(page.locator(".progress")).to_contain_text("1 of 4")
    page.reload()
    page.get_by_text("Onboarding", exact=True).click()
    expect(page.locator(".progress")).to_contain_text("1 of 4")
    page.locator(".reading input").first.click()
    expect(page.locator(".progress")).to_contain_text("0 of 4")
    page.locator("nav").get_by_text("Investigate", exact=True).click()
    box = page.get_by_label("Investigation question")
    expect(page.get_by_text("What is blocking Aurora?", exact=True)).to_be_visible()
    box.fill("What blocks #451 and what was decided?")
    box.press("Enter")
    expect(page.locator(".findings")).to_contain_text("Mira Patel")
    page.locator("nav").get_by_text("Knowledge", exact=True).click()
    page.locator("nav").get_by_text("Investigate", exact=True).click()
    expect(box).to_have_value("What blocks #451 and what was decided?")
    expect(page.locator(".findings")).to_contain_text("Mira Patel")
    page.locator(".trace summary").click()
    expect(page.locator(".trace")).to_contain_text("Checked dependency #453")
    page.screenshot(path=".local/plan.png", full_page=True)
    page.get_by_text("Follow up on #451").click()
    box.fill("Who owned it on March 19?")
    box.press("Enter")
    expect(page.locator(".metrics")).to_contain_text("Platform")
    page.locator("nav").get_by_text("Integrations", exact=True).click()
    expect(page.get_by_role("region", name="Execution health")).to_contain_text(
        "Online"
    )
    page.locator("nav").get_by_text("Overview", exact=False).click()
    page.set_viewport_size({"width": 390, "height": 844})
    for view in ("Alerts", "Project status", "Onboarding"):
        page.locator(".overview-nav button").filter(has_text=view).click()
        assert page.evaluate(
            "document.body.scrollWidth<=innerWidth && document.querySelector('.overview').scrollWidth<=document.querySelector('.overview').clientWidth"
        )
    other = browser.new_page()
    sign_in(other, "solstice_sam", "#overview")
    other.get_by_text("Project status", exact=True).click()
    expect(other.locator(".status-entry")).to_have_count(3)
    expect(other.get_by_text("Mira Patel", exact=False)).to_have_count(0)
    browser.close()
    print(
        "Alerts, report approval, onboarding, multi-hop plan, follow-up, worker and access checks passed."
    )
