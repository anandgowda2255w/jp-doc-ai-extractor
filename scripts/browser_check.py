"""Run against a clean local demo instance."""

import os
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(
        executable_path=os.getenv("CHROME_PATH"), args=["--no-sandbox"]
    )
    tab = b.new_page(viewport={"width": 1550, "height": 1050})
    tab.set_default_timeout(60000)
    tab.goto(os.getenv("DEMO_URL", "http://localhost:8000"))
    tab.locator(".chip").first.wait_for()
    tab.screenshot(path="docs/upload.png", full_page=True)
    tab.locator("input[type=file]").set_input_files("samples/pdf/doc_003.pdf")
    tab.get_by_text("確認する", exact=False).first.click()
    tab.get_by_label("quantity 1", exact=True).focus()
    tab.locator(".preview img").evaluate("(img)=>img.decode()")
    tab.screenshot(path="docs/review.png", full_page=True)
    tab.get_by_role("button", name="承認", exact=True).click()
    tab.get_by_text("CSV", exact=True).wait_for()
    with tab.expect_download() as download:
        tab.get_by_text("CSV", exact=True).click()
    assert "精密加工部品" in download.value.path().read_text(encoding="utf-8-sig")
    b.close()
