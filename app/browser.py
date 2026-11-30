"""Runs Playwright in its own thread so the GUI never freezes.

(Playwright objects must be used from the thread that created them, so all browser work
 is done here and the GUI only sends commands / receives events.)
"""
from __future__ import annotations

import logging
import queue
import threading
from typing import Callable

from app.auth import AuthError, Authenticator, Cancelled
from app.config import ROOT
from app.homework import list_assignments
from app.ai_solver import SolverError, solve_page
from app.logger import clear_secrets

log = logging.getLogger("myimaths.browser")
Emit = Callable[..., None]


class BrowserWorker(threading.Thread):
    def __init__(self, cfg: dict, emit: Emit):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.emit = emit
        self.cmds: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self._pw = None
        self._browser = None
        self._context = None
        self.page = None

    # ----- called from the GUI thread -----
    def login(self, creds: dict) -> None:
        self.cancel.clear()
        self.cmds.put(("login", creds))

    def list_homework(self) -> None:
        self.cmds.put(("list", None))

    def solve_screen(self) -> None:
        self.cmds.put(("solve", None))

    def stop(self) -> None:
        self.cancel.set()

    def shutdown(self) -> None:
        self.cancel.set()
        self.cmds.put(("quit", None))

    # ----- worker thread -----
    def run(self) -> None:
        from playwright.sync_api import sync_playwright
        try:
            with sync_playwright() as pw:
                self._pw = pw
                while True:
                    try:
                        cmd, arg = self.cmds.get(timeout=0.1)
                    except queue.Empty:
                        self._pump()
                        continue
                    if cmd == "quit":
                        break
                    if cmd == "login":
                        self._do_login(arg)
                    elif cmd == "list":
                        self._do_list()
                    elif cmd == "solve":
                        self._do_solve()
                self._close()
        except Exception as e:  # e.g. Playwright browsers not installed
            log.error("Browser engine failed: %s", e)
            self.emit("state", "error")

    def _ensure_page(self) -> None:
        if self.page is not None:
            try:
                if not self.page.is_closed():
                    return
            except Exception:
                pass
            self._close()
        b = self.cfg.get("browser", {})
        kwargs = {"headless": False}
        if b.get("channel"):
            kwargs["channel"] = b["channel"]
        if b.get("slow_mo_ms"):
            kwargs["slow_mo"] = int(b["slow_mo_ms"])
        try:
            self._open(b, kwargs)
        except Exception as e:
            if "channel" not in kwargs:
                raise
            log.warning("Could not start '%s' (%s). Using the built-in Chromium instead.",
                        kwargs["channel"], str(e).splitlines()[0])
            kwargs.pop("channel")
            self._open(b, kwargs)

    def _open(self, b: dict, kwargs: dict) -> None:
        if b.get("persist_session"):
            profile = ROOT / "browser_profile"
            self._context = self._pw.chromium.launch_persistent_context(str(profile), **kwargs)
            self.page = self._context.pages[0] if self._context.pages else self._context.new_page()
        else:
            self._browser = self._pw.chromium.launch(**kwargs)
            self._context = self._browser.new_context()
            self.page = self._context.new_page()

    def _do_login(self, creds: dict) -> None:
        self.emit("state", "working")
        try:
            self._ensure_page()
            Authenticator(self.page, self.cfg, creds,
                          status=lambda s: self.emit("status", s),
                          cancel=self.cancel).run()
            self.emit("state", "ok")
            self._do_list()
        except Cancelled:
            log.info("Login cancelled.")
            self.emit("status", "Cancelled")
            self.emit("state", "idle")
        except AuthError as e:
            log.error("%s", e)
            self.emit("status", "Login failed")
            self.emit("state", "error")
        except Exception as e:
            log.error("Unexpected browser error: %s", e)
            self.emit("status", "Login failed")
            self.emit("state", "error")
        finally:
            creds.clear()
            clear_secrets()

    def _active_page(self):
        """The newest open tab (homework usually opens in a new tab), else the main page."""
        try:
            pages = [p for p in self._context.pages if not p.is_closed() and p.url != "about:blank"]
            return pages[-1] if pages else self.page
        except Exception:
            return self.page

    def _page_text(self, pg) -> str:
        parts = []
        for fr in pg.frames:
            try:
                parts.append(fr.inner_text("body", timeout=3000))
            except Exception:
                continue
        return "\n".join(parts)[:8000]

    def _do_solve(self) -> None:
        try:
            if self.page is None or self.page.is_closed():
                log.warning("Browser is not open. Connect first.")
                self.emit("solver_state", "idle")
                return
            pg = self._active_page()
            pg.bring_to_front()
            pg.wait_for_timeout(400)
            full = bool(self.cfg.get("ai", {}).get("full_page_screenshot"))
            png = pg.screenshot(type="png", full_page=full)
            text = self._page_text(pg)
            log.info("Captured the current page (%d KB).", len(png) // 1024)
            self.emit("capture", png)
        except Exception as e:
            log.error("Could not capture the page: %s", str(e).splitlines()[0])
            self.emit("solver_state", "idle")
            return
        threading.Thread(target=self._solve_thread, args=(png, text), daemon=True).start()

    def _solve_thread(self, png: bytes, text: str) -> None:
        try:
            result = solve_page(png, text, self.cfg.get("ai", {}))
            n = len(result["questions"])
            log.info("AI returned %d question(s).", n)
            self.emit("solutions", result)
        except SolverError as e:
            log.error("%s", e)
            self.emit("solutions", {"error": str(e), "questions": []})
        except Exception as e:
            log.error("Unexpected solver error: %s", type(e).__name__)
            self.emit("solutions", {"error": "Unexpected error while solving. See the Activity log.", "questions": []})
        finally:
            self.emit("solver_state", "idle")

    def _pump(self) -> None:
        """Lets Playwright process browser events (e.g. popups/new tabs) while idle."""
        try:
            if self.page is not None and not self.page.is_closed():
                self.page.wait_for_timeout(100)
        except Exception:
            pass

    def _do_list(self) -> None:
        try:
            if self.page is None or self.page.is_closed():
                log.warning("Browser is not open. Connect first.")
                return
            items = list_assignments(self.page, self.cfg)
            self.emit("assignments", [a.to_dict() for a in items])
        except Exception as e:
            log.error("Could not list homework: %s", e)

    def _close(self) -> None:
        for obj in (self._context, self._browser):
            try:
                if obj:
                    obj.close()
            except Exception:
                pass
        self._context = self._browser = self.page = None
