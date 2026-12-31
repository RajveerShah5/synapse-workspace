"""Cross-source analysis, private feedback, canonical customers and narrow access."""

from browser_session import sign_in
from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1420, "height": 970})
    sign_in(page, "summit_lee")
    expect(page.locator(".snapshot")).to_contain_text("Down $24,000")
    expect(page.locator(".source-row")).to_have_count(8)
    expect(page.locator(".caution")).to_contain_text("decision records differ")
    page.screenshot(path=".local/summit.png")
    page.get_by_role("button", name="Save question", exact=True).click()
    score = page.get_by_label("Rate Why did Atlas revenue change?")
    score.select_option("helpful")
    expect(score).to_be_enabled()
    page.reload()
    page.get_by_role("button", name="Saved questions (1)").click()
    expect(score).to_have_value("helpful")
    page.get_by_role("button", name="Remove", exact=True).click()
    expect(score).to_have_count(0)
    page.locator("nav").get_by_text("Knowledge", exact=True).click()
    page.get_by_label("Find an entity").fill("Lumen Labs")
    expect(page.locator(".node-heading")).to_contain_text("Also recorded as Lumen Labs")
    page.locator("nav").get_by_text("Overview", exact=False).click()
    expect(
        page.locator(".signal").filter(has_text="Different decisions")
    ).to_have_count(1)
    page.locator("nav").get_by_text("Investigate", exact=True).click()
    expect(page.locator(".snapshot")).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate(
        "document.body.scrollWidth<=innerWidth && document.querySelector('.page').scrollWidth <= document.querySelector('.page').clientWidth"
    )
    page.screenshot(path=".local/summit-phone.png")
    other = browser.new_page()
    sign_in(other, "summit_kai")
    expect(other.locator(".snapshot")).to_contain_text("Finance")
    box = other.get_by_label("Investigation question")
    box.fill("Why did Atlas revenue change?")
    box.press("Enter")
    expect(other.locator(".caution")).to_contain_text("No change was calculated")
    expect(other.locator(".source-row")).to_have_count(6)
    assert "$120,000" not in other.locator("body").inner_text()
    browser.close()
    print(
        "Revenue, eight sources, conflicts, alias, saved rating, phone and restricted access passed."
    )
