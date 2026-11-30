"""Terminal login test (no GUI). Use this BEFORE the GUI to confirm the 2-stage login works.

Usage:   python tools/test_login.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import sync_playwright  # noqa: E402

from app.auth import AuthError, Authenticator  # noqa: E402
from app.config import ConfigError, load_env, load_site_config  # noqa: E402
from app.credentials import prompt_cli, resolve_from_env  # noqa: E402
from app.logger import setup_logging  # noqa: E402


def main() -> int:
    load_env()
    setup_logging()
    try:
        cfg, problems = load_site_config()
    except ConfigError as e:
        print(f"Config error: {e}")
        return 1
    if problems:
        print("config/site_config.json is not ready yet:")
        for p in problems:
            print("  -", p)
        print("\nRun tools/inspect_site.py first, then fill these in.")
        return 1

    creds, missing = resolve_from_env(cfg)
    if missing:
        creds.update(prompt_cli(cfg, missing))

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        page = browser.new_context().new_page()
        try:
            Authenticator(page, cfg, creds, status=lambda s: print(f"[status] {s}")).run()
            print("\nSUCCESS: logged in and on the dashboard.")
        except AuthError as e:
            print(f"\nFAILED: {e}")
        finally:
            creds.clear()
            input("Press Enter to close the browser…")
            browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
