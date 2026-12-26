import os
import sys

sys.path.insert(0, os.path.join(os.environ["TASK_DIR"], ".."))
from _page import app_page, check, until  # noqa: E402

with app_page() as page:
    until(lambda: page.locator("#status").inner_text() == "4 books, 2 to read",
          f"the page still says {page.locator('#status').inner_text()!r}")
    rows = [" ".join(t.split()) for t in page.locator("#books li").all_inner_texts()]
    check(rows == ["Invisible Cities by Italo Calvino, added 30 June 2026",
                   "Piranesi by Susanna Clarke, added 11 May 2026",
                   "The Summer Book by Tove Jansson, finished 19 March 2026",
                   "The Left Hand of Darkness by Ursula K. Le Guin, finished 8 February 2026"],
          f"the books aren't right: {rows}")
