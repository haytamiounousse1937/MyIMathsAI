"""CustomTkinter desktop interface (Phase 1: connect, login status, logs, settings)."""
from __future__ import annotations

import logging
import os
import queue
import tkinter.messagebox as mb

import customtkinter as ctk

from app.ai_solver import DEFAULT_MODELS
from app.imaging import thumbnail

from app.browser import BrowserWorker
from app.config import CONFIG_PATH, ConfigError, load_env, load_site_config, save_site_config
from app.credentials import resolve_from_env
from app.logger import register_secret, setup_logging

BG, PANEL, CARD = "#0d0f14", "#141720", "#1b1f2b"
ACCENT, ACCENT_H = "#7c6cff", "#9387ff"
OK, WARN, ERR, MUTED = "#35d08a", "#f5b84b", "#ff5d6c", "#8b93a7"

log = logging.getLogger("myimaths.gui")


class CredentialDialog(ctk.CTkToplevel):
    """Asks for missing credentials. Secret fields are masked."""

    def __init__(self, parent, fields: list[tuple[str, str, bool]]):
        super().__init__(parent)
        self.title("Enter credentials")
        self.configure(fg_color=PANEL)
        self.geometry("380x%d" % (120 + 78 * len(fields)))
        self.resizable(False, False)
        self.result: dict | None = None
        self.entries: dict[str, ctk.CTkEntry] = {}

        ctk.CTkLabel(self, text="Credentials stay in memory only",
                     font=ctk.CTkFont(size=15, weight="bold")).pack(pady=(18, 4))
        ctk.CTkLabel(self, text="They are never saved or logged.", text_color=MUTED).pack(pady=(0, 8))
        for key, label, secret in fields:
            ctk.CTkLabel(self, text=label, anchor="w").pack(fill="x", padx=28)
            e = ctk.CTkEntry(self, show="•" if secret else "", height=34, fg_color=CARD, border_color="#2a3040")
            e.pack(fill="x", padx=28, pady=(2, 10))
            self.entries[key] = e
        ctk.CTkButton(self, text="Continue", fg_color=ACCENT, hover_color=ACCENT_H,
                      command=self._ok).pack(pady=8)
        first = next(iter(self.entries.values()), None)
        self.bind("<Return>", lambda _e: self._ok())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.transient(parent)
        self.after(150, lambda: (self.grab_set(), first.focus() if first else None))

    def _ok(self) -> None:
        vals = {k: e.get() for k, e in self.entries.items()}
        if not all(vals.values()):
            mb.showwarning("Missing", "Please fill in every field.", parent=self)
            return
        self.result = vals
        self.destroy()


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        load_env()
        ctk.set_appearance_mode("dark")
        self.title("MyiMaths AI Assistant")
        self.geometry("1000x640")
        self.minsize(900, 580)
        self.configure(fg_color=BG)

        self.events: queue.Queue = queue.Queue()
        setup_logging(self.events)
        self.worker: BrowserWorker | None = None
        self.logged_in = False
        self._preview_img = None

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self.pages = {"Dashboard": self._build_dashboard(), "Homework": self._build_homework(), "Solver": self._build_solver(),
                      "Activity log": self._build_logs(),
                      "Settings": self._build_settings()}
        self._show("Dashboard")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)
        log.info("Ready. Click 'Connect to MyiMaths'.")

    # ---------- layout ----------
    def _build_sidebar(self) -> None:
        sb = ctk.CTkFrame(self, width=200, corner_radius=0, fg_color=PANEL)
        sb.grid(row=0, column=0, sticky="nsw")
        sb.grid_propagate(False)
        ctk.CTkLabel(sb, text="∑  MyiMaths\nAI Assistant", justify="left",
                     font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w", padx=20, pady=(26, 30))
        self.nav = {}
        for name in ("Dashboard", "Homework", "Solver", "Activity log", "Settings"):
            b = ctk.CTkButton(sb, text=name, anchor="w", height=38, fg_color="transparent",
                              hover_color=CARD, command=lambda n=name: self._show(n))
            b.pack(fill="x", padx=12, pady=3)
            self.nav[name] = b

    def _show(self, name: str) -> None:
        for n, f in self.pages.items():
            f.grid_forget()
            self.nav[n].configure(fg_color="transparent")
        self.pages[name].grid(row=0, column=1, sticky="nsew", padx=24, pady=24)
        self.nav[name].configure(fg_color=CARD)

    def _card(self, parent) -> ctk.CTkFrame:
        return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14)

    def _build_dashboard(self) -> ctk.CTkFrame:
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(f, text="Dashboard", font=ctk.CTkFont(size=26, weight="bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 16))

        card = self._card(f)
        card.grid(row=1, column=0, sticky="ew")
        card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(card, text="Login status", text_color=MUTED).grid(row=0, column=0, padx=20, pady=(18, 0), sticky="w")
        self.dot = ctk.CTkLabel(card, text="●", text_color=MUTED, font=ctk.CTkFont(size=18))
        self.dot.grid(row=1, column=0, padx=(20, 6), pady=(0, 6), sticky="w")
        self.status_lbl = ctk.CTkLabel(card, text="Not connected", font=ctk.CTkFont(size=18, weight="bold"))
        self.status_lbl.grid(row=1, column=1, sticky="w", pady=(0, 6))
        self.progress = ctk.CTkProgressBar(card, progress_color=ACCENT, fg_color="#262b3a")
        self.progress.grid(row=2, column=0, columnspan=2, sticky="ew", padx=20, pady=(6, 14))
        self.progress.set(0)

        row = ctk.CTkFrame(card, fg_color="transparent")
        row.grid(row=3, column=0, columnspan=2, sticky="w", padx=20, pady=(0, 20))
        self.connect_btn = ctk.CTkButton(row, text="Connect to MyiMaths", height=40, width=200,
                                         fg_color=ACCENT, hover_color=ACCENT_H, command=self._connect)
        self.connect_btn.pack(side="left")
        self.stop_btn = ctk.CTkButton(row, text="Stop", height=40, width=100, fg_color="#2a3040",
                                      hover_color=ERR, state="disabled", command=self._stop)
        self.stop_btn.pack(side="left", padx=10)

        info = self._card(f)
        info.grid(row=2, column=0, sticky="ew", pady=16)
        ctk.CTkLabel(info, justify="left", text_color=MUTED, anchor="w",
                     text="After login, your assignments appear in the Homework tab.\nThe AI solution panel and answer review "
                          "come next, once question pages have been inspected.").pack(
            anchor="w", padx=20, pady=16)
        return f

    def _build_homework(self) -> ctk.CTkFrame:
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(f, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ctk.CTkLabel(head, text="Homework assignments", font=ctk.CTkFont(size=26, weight="bold")).pack(side="left")
        self.refresh_btn = ctk.CTkButton(head, text="Refresh", width=100, fg_color=ACCENT, hover_color=ACCENT_H,
                                         state="disabled", command=self._refresh_homework)
        self.refresh_btn.pack(side="right")
        self.hw_list = ctk.CTkScrollableFrame(f, fg_color=CARD, corner_radius=14)
        self.hw_list.grid(row=1, column=0, sticky="nsew")
        ctk.CTkLabel(self.hw_list, text="Connect to MyiMaths to load your assignments.",
                     text_color=MUTED).pack(pady=24)
        return f

    def _refresh_homework(self) -> None:
        if self.worker and self.worker.is_alive():
            self.worker.list_homework()

    def _show_assignments(self, items: list[dict]) -> None:
        for w in self.hw_list.winfo_children():
            w.destroy()
        if not items:
            ctk.CTkLabel(self.hw_list, text="No assignments found. See the Activity log.",
                         text_color=MUTED).pack(pady=24)
            return
        for it in items:
            row = ctk.CTkFrame(self.hw_list, fg_color="#222737", corner_radius=10)
            row.pack(fill="x", padx=8, pady=4)
            ctk.CTkLabel(row, text=f"{it['index']}.  {it['title']}", anchor="w",
                         font=ctk.CTkFont(size=14)).pack(side="left", padx=14, pady=12)
            st = it["status"]
            color = ERR if "overdue" in st.lower() else WARN if "due" in st.lower() else OK
            ctk.CTkLabel(row, text=st, text_color=color).pack(side="right", padx=14)

    # ---------- AI solution panel ----------
    LEVEL_COLOR = {"ok": OK, "warn": WARN, "err": ERR}

    def _build_solver(self) -> ctk.CTkFrame:
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.grid_columnconfigure(1, weight=1)
        f.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(f, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        ctk.CTkLabel(head, text="AI solution", font=ctk.CTkFont(size=26, weight="bold")).pack(side="left")
        self.solve_btn = ctk.CTkButton(head, text="Solve what's on screen", width=200, height=38,
                                       fg_color=ACCENT, hover_color=ACCENT_H, state="disabled",
                                       command=self._solve_screen)
        self.solve_btn.pack(side="right")
        self.solve_status = ctk.CTkLabel(head, text="", text_color=MUTED)
        self.solve_status.pack(side="right", padx=12)

        left = self._card(f)
        left.grid(row=1, column=0, sticky="n", padx=(0, 12))
        ctk.CTkLabel(left, text="Captured page", text_color=MUTED).pack(padx=14, pady=(12, 6))
        self.preview = ctk.CTkLabel(
            left, width=260, justify="left", text_color=MUTED,
            text="Nothing captured yet.\n\n1. Connect to MyiMaths.\n2. In the browser window,\n    open a homework question.\n3. Click 'Solve what's\n    on screen'.")
        self.preview.pack(padx=14, pady=(0, 14))

        self.sol_list = ctk.CTkScrollableFrame(f, fg_color=CARD, corner_radius=14)
        self.sol_list.grid(row=1, column=1, sticky="nsew")
        ctk.CTkLabel(self.sol_list, text="Solutions appear here.\nYou review every answer yourself - "
                     "nothing is typed or submitted for you.", text_color=MUTED, justify="left").pack(pady=24, padx=16)
        return f

    def _solve_screen(self) -> None:
        if self.worker and self.worker.is_alive():
            self._solver_busy(True)
            self.worker.solve_screen()

    def _solver_busy(self, busy: bool) -> None:
        self.solve_btn.configure(state="disabled" if busy or not self.logged_in else "normal")
        self.solve_status.configure(text="Reading the page and solving…" if busy else "")

    def _show_capture(self, png: bytes) -> None:
        img = thumbnail(png, 260)
        self._preview_img = ctk.CTkImage(light_image=img, dark_image=img, size=img.size)
        self.preview.configure(image=self._preview_img, text="")

    def _clear_solutions(self) -> None:
        for w in self.sol_list.winfo_children():
            w.destroy()

    def _show_solutions(self, res: dict) -> None:
        self._clear_solutions()
        if res.get("error"):
            ctk.CTkLabel(self.sol_list, text=res["error"], text_color=ERR, wraplength=430,
                         justify="left").pack(pady=24, padx=16, anchor="w")
            return
        if res.get("page_summary"):
            ctk.CTkLabel(self.sol_list, text=res["page_summary"], text_color=MUTED, wraplength=430,
                         justify="left").pack(pady=(10, 4), padx=14, anchor="w")
        if not res["questions"]:
            ctk.CTkLabel(self.sol_list, text="No maths question detected on this page.\nOpen a question and try again.",
                         text_color=MUTED, justify="left").pack(pady=24, padx=16, anchor="w")
            return
        for q in res["questions"]:
            self._question_card(q)

    def _question_card(self, q: dict) -> None:
        color = self.LEVEL_COLOR.get(q.get("level"), MUTED)
        card = ctk.CTkFrame(self.sol_list, fg_color="#222737", corner_radius=12)
        card.pack(fill="x", padx=8, pady=8)
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(12, 4))
        num = f"Question {q['number']}" if q.get("number") else "Question"
        ctk.CTkLabel(top, text=f"{num}  ·  {q.get('topic', '')}", font=ctk.CTkFont(size=13, weight="bold")).pack(side="left")
        ctk.CTkLabel(top, text="● " + q.get("confidence_label", ""), text_color=color).pack(side="right")

        ctk.CTkLabel(card, text=q.get("question_text", ""), wraplength=430, justify="left", anchor="w").pack(
            fill="x", padx=14, pady=(2, 8))

        if q.get("needs_visual_info"):
            ctk.CTkLabel(card, text="⚠ Extra visual information needed: " + str(q.get("visual_note") or
                         "this question depends on a diagram or data the AI could not read."),
                         text_color=WARN, wraplength=430, justify="left").pack(fill="x", padx=14, pady=(0, 8))

        for i, step in enumerate(q.get("steps", []), 1):
            ctk.CTkLabel(card, text=f"{i}.  {step}", wraplength=430, justify="left", anchor="w",
                         text_color="#cfd5e6").pack(fill="x", padx=14, pady=1)

        ans = q.get("final_answer")
        row = ctk.CTkFrame(card, fg_color="#171a23", corner_radius=10)
        row.pack(fill="x", padx=14, pady=(10, 6))
        ctk.CTkLabel(row, text="Final answer", text_color=MUTED).pack(anchor="w", padx=12, pady=(8, 0))
        ctk.CTkLabel(row, text=ans if ans else "- (no answer given)", wraplength=330, justify="left",
                     font=ctk.CTkFont(size=18, weight="bold"), text_color=ACCENT_H if ans else MUTED).pack(
            side="left", padx=12, pady=(0, 10))
        if ans:
            ctk.CTkButton(row, text="Copy", width=70, fg_color="#2a3040", hover_color=ACCENT,
                          command=lambda a=ans: self._copy(a)).pack(side="right", padx=12)

        try:
            conf = f"AI confidence {int(float(q.get('confidence') or 0) * 100)}%"
        except (TypeError, ValueError):
            conf = "AI confidence n/a"
        ctk.CTkLabel(card, text=f"{conf}  ·  SymPy: {q.get('verification', {}).get('message', '')}",
                     text_color=MUTED, wraplength=430, justify="left").pack(fill="x", padx=14, pady=(0, 12))

    def _copy(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        log.info("Answer copied to clipboard.")

    def _build_logs(self) -> ctk.CTkFrame:
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(f, text="Activity log", font=ctk.CTkFont(size=26, weight="bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 12))
        self.log_box = ctk.CTkTextbox(f, fg_color=CARD, corner_radius=14, font=ctk.CTkFont(family="Consolas", size=12))
        self.log_box.grid(row=1, column=0, sticky="nsew")
        self.log_box.tag_config("ERROR", foreground=ERR)
        self.log_box.tag_config("WARNING", foreground=WARN)
        self.log_box.configure(state="disabled")
        return f

    def _build_settings(self) -> ctk.CTkFrame:
        f = ctk.CTkFrame(self, fg_color="transparent")
        ctk.CTkLabel(f, text="Settings", font=ctk.CTkFont(size=26, weight="bold")).pack(anchor="w", pady=(0, 16))
        card = self._card(f)
        card.pack(fill="x")
        try:
            cfg, problems = load_site_config()
            persist = bool(cfg.get("browser", {}).get("persist_session"))
        except ConfigError:
            persist = False
        self.persist_var = ctk.BooleanVar(value=persist)
        ctk.CTkSwitch(card, text="Remember browser session between runs (stores cookies in browser_profile/)",
                      variable=self.persist_var, progress_color=ACCENT,
                      command=self._save_persist).pack(anchor="w", padx=20, pady=(20, 8))
        ctk.CTkLabel(card, text=f"Config file:\n{CONFIG_PATH}", justify="left", text_color=MUTED).pack(
            anchor="w", padx=20, pady=8)
        ctk.CTkButton(card, text="Open config file", width=160, fg_color="#2a3040", hover_color=ACCENT,
                      command=self._open_config).pack(anchor="w", padx=20, pady=(4, 12))
        try:
            ai = load_site_config()[0].get("ai", {})
        except ConfigError:
            ai = {}
        for label, env in (("Gemini (free)", "GEMINI_API_KEY"), ("Claude", "ANTHROPIC_API_KEY")):
            found = bool(os.getenv(env, "").strip())
            ctk.CTkLabel(card, text=f"{label} key: " + ("found in .env ✓ (hidden)" if found else f"not set ({env})"),
                         text_color=OK if found else MUTED).pack(anchor="w", padx=20, pady=(8, 0))
        mrow = ctk.CTkFrame(card, fg_color="transparent")
        mrow.pack(anchor="w", padx=20, pady=(12, 20))
        self.provider_var = ctk.StringVar(value=ai.get("provider", "gemini"))
        ctk.CTkOptionMenu(mrow, variable=self.provider_var, values=["gemini", "claude"], width=110,
                          fg_color=CARD, button_color="#2a3040").pack(side="left")
        self.model_var = ctk.StringVar(value=ai.get("model", DEFAULT_MODELS["gemini"]))
        ctk.CTkEntry(mrow, textvariable=self.model_var, width=200, fg_color=CARD).pack(side="left", padx=8)
        ctk.CTkButton(mrow, text="Save", width=70, fg_color=ACCENT, hover_color=ACCENT_H,
                      command=self._save_model).pack(side="left")
        return f

    # ---------- actions ----------
    def _save_persist(self) -> None:
        try:
            cfg, _ = load_site_config()
            cfg.setdefault("browser", {})["persist_session"] = self.persist_var.get()
            save_site_config(cfg)
            log.info("Setting saved. It applies next time the browser is opened.")
        except ConfigError as e:
            mb.showerror("Config error", str(e))

    def _save_model(self) -> None:
        try:
            cfg, _ = load_site_config()
            ai = cfg.setdefault("ai", {})
            provider = self.provider_var.get()
            model = self.model_var.get().strip()
            if not model.lower().startswith(provider):
                model = DEFAULT_MODELS[provider]
                self.model_var.set(model)
            ai["provider"], ai["model"] = provider, model
            save_site_config(cfg)
            log.info("AI saved: %s / %s (applies on next Connect).", provider, model)
        except ConfigError as e:
            mb.showerror("Config error", str(e))

    def _open_config(self) -> None:
        try:
            os.startfile(CONFIG_PATH)  # Windows
        except AttributeError:
            mb.showinfo("Config", f"Open this file in your editor:\n{CONFIG_PATH}")

    def _connect(self) -> None:
        try:
            cfg, problems = load_site_config()
        except ConfigError as e:
            mb.showerror("Config error", str(e))
            return
        if problems:
            log.error("Config is not ready:")
            for p in problems:
                log.error("  - %s", p)
            mb.showwarning("Setup needed",
                           "config/site_config.json is not filled in yet.\n"
                           "Run tools/inspect_site.py first (see README). Details are in the Activity log.")
            return

        creds, missing = resolve_from_env(cfg)
        if missing:
            defs = cfg["credentials"]
            fields = [(k, defs[k].get("label", k), bool(defs[k].get("secret"))) for k in missing]
            dlg = CredentialDialog(self, fields)
            self.wait_window(dlg)
            if not dlg.result:
                return
            for k, v in dlg.result.items():
                creds[k] = v
                if defs[k].get("secret"):
                    register_secret(v)

        if self.worker is None or not self.worker.is_alive():
            self.worker = BrowserWorker(cfg, lambda kind, *a: self.events.put((kind, *a)))
            self.worker.start()
        else:
            self.worker.cfg = cfg
        self.worker.login(creds)

    def _stop(self) -> None:
        if self.worker:
            self.worker.stop()
            log.info("Stopping…")

    # ---------- events from background threads ----------
    def _poll(self) -> None:
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "log":
                    self._append_log(ev[1], ev[2])
                elif kind == "status":
                    self.status_lbl.configure(text=ev[1])
                elif kind == "state":
                    self._set_state(ev[1])
                elif kind == "assignments":
                    self._show_assignments(ev[1])
                elif kind == "capture":
                    self._show_capture(ev[1])
                elif kind == "solutions":
                    self._show_solutions(ev[1])
                elif kind == "solver_state":
                    self._solver_busy(ev[1] == "working")
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _append_log(self, level: str, text: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n", level)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _set_state(self, state: str) -> None:
        busy = state == "working"
        self.refresh_btn.configure(state="normal" if state == "ok" else "disabled")
        self.logged_in = state == "ok"
        self.solve_btn.configure(state="normal" if self.logged_in else "disabled")
        self.connect_btn.configure(state="disabled" if busy else "normal")
        self.stop_btn.configure(state="normal" if busy else "disabled")
        if busy:
            self.progress.configure(mode="indeterminate")
            self.progress.start()
            self.dot.configure(text_color=WARN)
        else:
            self.progress.stop()
            self.progress.configure(mode="determinate")
            self.progress.set(1 if state == "ok" else 0)
            self.dot.configure(text_color={"ok": OK, "error": ERR}.get(state, MUTED))
            if state == "idle":
                self.status_lbl.configure(text="Not connected")

    def _on_close(self) -> None:
        if self.worker and self.worker.is_alive():
            self.worker.shutdown()
            self.worker.join(timeout=5)
        self.destroy()
