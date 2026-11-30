"""Configurable multi-stage login engine.

It only does what config/site_config.json describes. It never solves or bypasses CAPTCHA/MFA:
if a security check appears, it pauses and waits for YOU to complete it in the browser window.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from typing import Callable

from playwright.sync_api import Error as PWError
from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PWTimeout

log = logging.getLogger("myimaths.auth")

# Generic indicators that a human verification step may be on screen.
DEFAULT_CHALLENGE_SELECTORS = [
    "iframe[src*='recaptcha']",
    "iframe[src*='hcaptcha']",
    "iframe[src*='challenges.cloudflare.com']",
]


class AuthError(Exception):
    pass


class Cancelled(AuthError):
    pass


class Authenticator:
    def __init__(self, page: Page, cfg: dict, creds: dict,
                 status: Callable[[str], None] | None = None,
                 cancel: threading.Event | None = None):
        self.page = page
        self.cfg = cfg
        self.creds = creds
        self.status = status or (lambda s: None)
        self.cancel = cancel or threading.Event()
        t = cfg.get("timeouts", {})
        self.stage_timeout = float(t.get("stage_seconds", 45))
        self.human_timeout = float(t.get("human_seconds", 300))
        self.challenge_selectors = DEFAULT_CHALLENGE_SELECTORS + list(cfg.get("challenge_selectors", []))

    # ---------- public ----------
    def run(self) -> None:
        stages = self.cfg["stages"]
        self.status("Opening MyiMaths…")
        log.info("Opening %s", self.cfg["base_url"])
        self.page.goto(self.cfg["base_url"], wait_until="domcontentloaded", timeout=60_000)

        for i, stage in enumerate(stages, start=1):
            self._check_cancel()
            self._run_stage(i, len(stages), stage)

        self._go_dashboard()
        self.status("Logged in")
        log.info("Authentication complete.")

    # ---------- stage logic ----------
    def _run_stage(self, n: int, total: int, stage: dict) -> None:
        name = stage.get("name", f"Stage {n}")
        self.status(f"{name} ({n}/{total})")
        log.info("Starting %s", name)

        if self.cfg.get("auto_accept_cookies") and self.cfg.get("cookie_accept_selector"):
            self._do_step({"action": "click", "selector": self.cfg["cookie_accept_selector"], "optional": True})
        for step in stage.get("before", []):
            self._do_step(step)

        scope = self._scope(stage)
        first_sel = stage["fields"][0]["selector"]
        try:
            scope.locator(first_sel).first.wait_for(
                state="visible", timeout=int(stage.get("field_timeout_ms", 15_000)))
        except PWTimeout:
            if self._met(stage["success"]):
                log.info("%s already satisfied (existing session). Skipping.", name)
                return
            raise AuthError(f"{name}: login field not found ('{first_sel}'). "
                            "Re-run the inspector and check the selector.")

        for f in stage["fields"]:
            self._check_cancel()
            value = self.creds.get(f["credential"])
            if value is None:
                raise AuthError(f"Missing credential '{f['credential']}'")
            loc = scope.locator(f["selector"]).first
            loc.click()
            loc.fill(value)
            label = self.cfg["credentials"].get(f["credential"], {}).get("label", f["credential"])
            log.info("Entered: %s", label)  # label only, never the value

        sub = stage.get("submit", {})
        last_field = scope.locator(stage["fields"][-1]["selector"]).first
        if sub.get("selector"):
            try:
                scope.locator(sub["selector"]).first.click(timeout=8000)
            except PWError:
                log.warning("Could not click the submit button (maybe covered by the cookie banner). "
                            "Pressing Enter instead.")
                last_field.press("Enter")
        else:
            last_field.press("Enter")
        log.info("Submitted %s", name)

        self._wait_success(name, stage)
        log.info("%s complete.", name)

    def _go_dashboard(self) -> None:
        dash = self.cfg.get("dashboard", {})
        self.status("Opening dashboard…")
        if not self._met(dash["success"]) and dash.get("url"):
            self.page.goto(dash["url"], wait_until="domcontentloaded", timeout=60_000)
        self._wait_success("Dashboard", {"success": dash["success"], "failure": []})

    # ---------- waiting / detection ----------
    def _wait_success(self, name: str, stage: dict) -> None:
        deadline = time.monotonic() + self.stage_timeout
        human_mode = False
        while True:
            self._check_cancel()
            if self._met(stage["success"]):
                return
            for sel in stage.get("failure", []):
                if self._visible(sel):
                    try:
                        text = self.page.locator(sel).first.inner_text(timeout=1000).strip()
                    except PWError:
                        text = ""
                    raise AuthError(f"{name}: the site rejected the login. {text[:200]}")
            if not human_mode and self._challenge_present():
                human_mode = True
                deadline = time.monotonic() + self.human_timeout
                log.warning("A security/verification step may be on screen. Complete it yourself in the "
                            "browser window (and click the button if needed). Waiting up to %d s…",
                            int(self.human_timeout))
                self.status(f"{name}: waiting for you to complete verification")
            if time.monotonic() > deadline:
                raise AuthError(f"{name}: timed out waiting for success. The browser was on: {self._where()}. "
                                "Check the 'success' condition or complete any prompts in the browser.")
            try:
                self.page.wait_for_timeout(500)
            except PWError:
                raise AuthError("The browser window was closed.")

    def _met(self, success: dict) -> bool:
        conds = success.get("conditions", [])
        results = [self._check(c) for c in conds]
        if not results:
            return False
        return all(results) if success.get("mode") == "all" else any(results)

    def _check(self, c: dict) -> bool:
        t, v = c.get("type"), str(c.get("value", ""))
        try:
            if t == "url_contains":
                return v in self.page.url
            if t == "url_not_contains":
                return v not in self.page.url
            if t == "url_regex":
                return re.search(v, self.page.url) is not None
            if t == "selector_visible":
                return self.page.locator(v).first.is_visible()
            if t == "selector_hidden":
                return not self.page.locator(v).first.is_visible()
            if t == "text_visible":
                return self.page.get_by_text(v).first.is_visible()
        except PWError:
            return False  # page is mid-navigation; try again next poll
        raise AuthError(f"Unknown success condition type: '{t}'")

    def _where(self) -> str:
        from urllib.parse import urlparse
        try:
            u = urlparse(self.page.url)
            return f"{u.netloc}{u.path}"  # no query string: it may contain tokens
        except Exception:
            return "unknown page"

    def _visible(self, selector: str) -> bool:
        try:
            return self.page.locator(selector).first.is_visible()
        except PWError:
            return False

    def _challenge_present(self) -> bool:
        return any(self._visible(s) for s in self.challenge_selectors)

    # ---------- helpers ----------
    def _scope(self, stage: dict):
        fs = stage.get("frame_selector", "")
        return self.page.frame_locator(fs) if fs else self.page

    def _do_step(self, step: dict) -> None:
        action = step.get("action")
        if action == "click":
            try:
                self.page.locator(step["selector"]).first.click(
                    timeout=3000 if step.get("optional") else 15_000)
            except PWTimeout:
                if not step.get("optional"):
                    raise AuthError(f"Could not click '{step['selector']}'")
        elif action == "goto":
            self.page.goto(step["url"], wait_until="domcontentloaded", timeout=60_000)
        elif action == "wait_ms":
            self.page.wait_for_timeout(int(step.get("ms", 500)))
        else:
            raise AuthError(f"Unknown step action: {action}")

    def _check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Cancelled("Cancelled by user")
