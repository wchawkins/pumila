import os
import sys

sys.path.insert(0, os.path.join(os.environ["TASK_DIR"], ".."))
from _page import app_page, check, seen, until  # noqa: E402

with app_page() as page:
    def shown():
        return [t.strip() for t in page.locator("#items li:visible").all_inner_texts()]

    def expect(items, count, when):
        until(lambda: shown() == items, f"{when}, the list should show {items}")
        until(lambda: count in " ".join(page.locator("#count").inner_text().split()),
              f"{when}, #count should say '{count}', not '{page.locator('#count').inner_text()}'")

    seen(page.get_by_text("Walking boots"), "the items aren't on the page")
    check(page.locator("#count").count() == 1, "there's no element with the id count")
    hide = page.get_by_role("checkbox", name="Hide packed")
    seen(hide, 'there\'s no checkbox labelled "Hide packed"')
    check(not hide.is_checked(), "Hide packed should start off")
    everything = ["Passport", "Toothbrush", "Rain jacket", "Phone charger", "Walking boots"]
    expect(everything, "2 of 5 packed", "at the start")

    hide.click()
    expect(["Toothbrush", "Rain jacket", "Walking boots"], "2 of 5 packed", "with packed items hidden")
    page.get_by_role("checkbox", name="Rain jacket").click()
    expect(["Toothbrush", "Walking boots"], "3 of 5 packed", "after packing an item while they're hidden")
    page.get_by_label("New item").fill("Sunglasses")
    page.get_by_role("button", name="Add").click()
    expect(["Toothbrush", "Walking boots", "Sunglasses"], "3 of 6 packed", "after adding an item")

    hide.click()
    expect([*everything, "Sunglasses"], "3 of 6 packed", "with Hide packed off again")
    page.get_by_role("checkbox", name="Passport").click()
    expect([*everything, "Sunglasses"], "2 of 6 packed", "after unpacking an item")
