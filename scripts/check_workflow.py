"""Run against local synthetic viewers with an active worker. Creates one sandbox comment."""

from browser_session import sign_in
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as runtime:
    browser = runtime.chromium.launch()
    page = browser.new_page(viewport={"width": 1390, "height": 990})
    sign_in(page)
    expect(page.get_by_text("Current team")).to_be_visible()
    page.screenshot(path=".local/investigation.png")
    page.locator("button.cite").first.click()
    expect(page.locator("dialog mark")).to_contain_text("Platform")
    page.get_by_text("Close", exact=True).click()
    page.get_by_text("Prepare escalation").click()
    expect(page.get_by_label("Comment", exact=True)).to_be_visible()
    box = page.get_by_label("Comment", exact=True)
    original = box.input_value()
    box.fill(original + "\n\nPlease record the comparison here.")
    page.get_by_text("Save new revision").click()
    expect(page.get_by_text("Comment · revision 2")).to_be_visible()
    page.screenshot(path=".local/review.png")
    page.get_by_text("Approve and post to sandbox").click()
    expect(page.locator(".review .badge")).to_have_text("Completed", timeout=15000)
    expect(page.get_by_text("Tracker receipt", exact=False)).to_be_visible()
    page.screenshot(path=".local/complete.png")
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator("header .mobile").click()
    page.locator("nav").get_by_text("Investigate", exact=True).click()
    expect(page.get_by_text("Current team")).to_be_visible()
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    page.screenshot(path=".local/investigate-mobile.png", full_page=True)
    browser.close()
    print("Investigation, source highlight, edit, approval, worker and receipt passed.")
