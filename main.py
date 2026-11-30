"""MyiMaths AI Assistant - entry point.  Run:  python main.py"""
import os
import sys

# A packaged "windowed" app has no console, so sys.stdout/stderr are None. Libraries (Playwright) expect real handles.
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w"))

from app.gui import App  # noqa: E402

if __name__ == "__main__":
    App().mainloop()
