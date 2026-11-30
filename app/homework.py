"""Finds the homework assignments listed on the student's homework page (read-only)."""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass

from playwright.sync_api import Error as PWError
from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PWTimeout

log = logging.getLogger("myimaths.homework")


@dataclass
class Assignment:
    index: int
    title: str
    status: str

    def to_dict(self) -> dict:
        return asdict(self)


def parse_row(index: int, text: str) -> Assignment | None:
    """A row's text looks like 'Quotient rule\n\nDue in 4 days' -> title + status."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None
    title = lines[0]
    status = lines[-1] if len(lines) > 1 else ""
    return Assignment(index=index, title=title, status=status)


def list_assignments(page: Page, cfg: dict) -> list[Assignment]:
    hw = cfg["homework"]
    timeout = int(hw.get("load_timeout_ms", 15000))
    try:
        if hw["list_url"] not in page.url:
            log.info("Opening the homework list…")
            page.goto(hw["list_url"], wait_until="domcontentloaded", timeout=60_000)
        rows = page.locator(hw["row_selector"]).filter(has_text=re.compile(hw["row_text_pattern"]))
        try:
            rows.first.wait_for(state="visible", timeout=timeout)
        except PWTimeout:
            log.warning("No homework rows appeared. Either nothing is set, or the page layout "
                        "differs from config/site_config.json -> homework.")
            return []
        found: list[Assignment] = []
        for i in range(rows.count()):
            a = parse_row(len(found) + 1, rows.nth(i).inner_text(timeout=3000))
            if a:
                found.append(a)
        log.info("Found %d assignment(s).", len(found))
        return found
    except PWError as e:
        log.error("Could not read the homework list: %s", str(e).splitlines()[0])
        return []
