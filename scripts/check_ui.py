"""Browser checks against local Maya and Noah sessions."""

from browser_session import BASE, sign_in
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page(viewport={"width": 1380, "height": 880})
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    sign_in(page, fragment="#library")
    expect(page.locator("h2")).to_have_text("Salesforce sync failures at Acme")
    expect(page.locator(".health.ready")).to_have_count(2)
    page.screenshot(path=".local/desktop.png")
    page.get_by_text("Copy link").click()
    expect(page.get_by_text("Copied")).to_be_visible()
    url = page.evaluate("navigator.clipboard.readText()")
    assert url.endswith("#acme-report")
    page.locator("nav button").filter(has_text="GitHub").click()
    expect(page.locator(".entry")).to_have_count(3)
    page.get_by_role("searchbox").fill("1842")
    expect(page.locator(".entry")).to_have_count(1)
    page.locator(".related").first.click()
    expect(page.locator("h2")).to_have_text("Salesforce sync failures at Acme")
    other = browser.new_context().new_page()
    sign_in(other, "northstar_noah", "#acme-report")
    expect(other.get_by_text("Record unavailable")).to_be_visible()
    expect(other.get_by_text("Salesforce sync failures at Acme")).to_have_count(0)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(BASE + "/#library")
    page.reload()
    page.locator(".entry").first.click()
    expect(page.locator("h2")).to_be_visible()
    assert page.evaluate("document.body.scrollWidth <= window.innerWidth")
    page.screenshot(path=".local/mobile.png")
    page.get_by_text("Back", exact=True).click()
    page.get_by_label("Open navigation").click()
    page.get_by_text("Lumen · Webhooks", exact=True).click()
    expect(page.locator(".entry")).to_have_count(2)
    binding = page.request.get(BASE + "/api/me").json()["session"]
    issue = page.request.get(
        BASE + "/api/evidence/platform-1842", headers={"X-Synapse-Session": binding}
    ).json()
    if issue["revision"] == 2:
        page.goto(BASE + "/#platform-1842")
        page.reload()
        expect(page.locator(".footnote")).to_contain_text("Revision 2")
        expect(page.locator(".body")).to_contain_text(
            "production cause is still unconfirmed"
        )
        other.goto(BASE + "/#beacon-closed")
        other.reload()
        expect(other.get_by_text("Record unavailable")).to_be_visible()
    tab = other.context.new_page()
    tab.goto(BASE + "/#library")
    expect(tab.locator(".entry").first).to_be_visible()
    other.get_by_text("Sign out", exact=True).click()
    for signed_out in (tab, other):
        expect(signed_out.get_by_text("Open your workspace")).to_be_visible()
        expect(signed_out.locator(".entry")).to_have_count(0)
    assert page.request.get(BASE + "/api/me").status == 200
    browser.close()
    print("Desktop, mobile, search, filters and restricted deep link passed.")
