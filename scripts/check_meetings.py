"""Save and re-open a personal agenda. Use the alternate tenant to check isolation."""

from browser_session import sign_in
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1380, "height": 880})
    sign_in(page, fragment="#meetings")
    expect(page.get_by_label("Meeting case")).to_have_value("Acme · Salesforce sync")
    topics = page.locator(".meeting-controls input")
    expect(topics).to_have_count(5)
    for box in topics.all():
        box.uncheck()
    topics.nth(1).check()
    topics.first.check()
    page.get_by_text("Save private agenda").click()
    expect(page.get_by_text("Private agenda saved", exact=False)).to_be_visible()
    page.reload()
    expect(page.get_by_text("Private agenda saved", exact=False)).to_be_visible()
    expect(page.locator(".agenda-topic")).to_have_count(2)
    page.screenshot(path=".local/meetings.png")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    page.locator(".agenda-topic button").first.click()
    expect(page.locator("article .body")).to_be_visible()
    other = browser.new_page()
    sign_in(other, "meridian_maya", "#meetings")
    expect(other.locator(".agenda-topic")).to_have_count(1)
    expect(other.get_by_text("Acme", exact=False)).to_have_count(0)
    browser.close()
    print(
        "Private agenda, reload, mobile, citation navigation and tenant isolation passed."
    )
