"""Site inspector: helps you (and me) find the REAL login fields. Read-only and safe.

Usage:   python tools/inspect_site.py https://www.myimaths.com

How it works
  1. A browser opens at the URL.
  2. On each page you want to analyse, come back to the terminal and press Enter.
     The tool saves a screenshot + a list of inputs/buttons/forms/iframes (NO typed values).
  3. Log in manually, go to the next page, press Enter again. Type q + Enter to finish.

IMPORTANT: press Enter BEFORE typing credentials on each page, so screenshots show empty fields.
Results go to the "inspection" folder. Review the screenshots before sharing them
(blur names, classes or anything personal).
"""
from __future__ import annotations

import json
import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import sync_playwright  # noqa: E402

from app.config import ROOT  # noqa: E402

OUT = ROOT / "inspection"

JS = """
() => {
  const vis = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const sel = el => {
    if (el.id) return '#' + CSS.escape(el.id);
    const n = el.getAttribute('name'); if (n) return el.tagName.toLowerCase() + '[name="' + n + '"]';
    const t = el.getAttribute('type'); return el.tagName.toLowerCase() + (t ? '[type="' + t + '"]' : '');
  };
  const inputs = [...document.querySelectorAll('input, select, textarea')].map(el => ({
    tag: el.tagName.toLowerCase(), type: el.getAttribute('type'), id: el.id || null,
    name: el.getAttribute('name'), placeholder: el.getAttribute('placeholder'),
    ariaLabel: el.getAttribute('aria-label'), autocomplete: el.getAttribute('autocomplete'),
    label: (el.labels && el.labels[0]) ? el.labels[0].innerText.trim() : null,
    visible: vis(el), suggested_selector: sel(el)
  }));
  const buttons = [...document.querySelectorAll('button, input[type=submit], input[type=button], [role=button]')].map(el => ({
    tag: el.tagName.toLowerCase(), type: el.getAttribute('type'), id: el.id || null,
    text: (el.innerText || el.value || '').trim().slice(0, 80), visible: vis(el), suggested_selector: sel(el)
  }));
  const links = [...document.querySelectorAll('a[href]')].filter(vis).map(a => ({
    text: (a.innerText || a.getAttribute('aria-label') || '').trim().slice(0, 60),
    href: a.getAttribute('href'), id: a.id || null, suggested_selector: sel(a)
  })).slice(0, 80);
  const forms = [...document.forms].map(f => ({ id: f.id || null, name: f.getAttribute('name'),
    action: f.getAttribute('action'), method: f.getAttribute('method') }));
  const iframes = [...document.querySelectorAll('iframe')].map(f => ({ id: f.id || null, src: f.src, title: f.title }));
  const media = {
    images: [...document.images].filter(vis).slice(0, 40).map(i => ({ src: (i.currentSrc || i.src || '').slice(0, 160),
      alt: i.alt || null, w: i.naturalWidth, h: i.naturalHeight })),
    canvases: document.querySelectorAll('canvas').length,
    svgs: document.querySelectorAll('svg').length,
    mathml: document.querySelectorAll('math').length,
    katex: document.querySelectorAll('.katex').length,
    mathjax: document.querySelectorAll('mjx-container, .MathJax, .MathJax_Display').length
  };
  const text = (document.body.innerText || '').slice(0, 8000);
  return { title: document.title, inputs, buttons, links, forms, iframes, media, text };
}
"""


def snapshot(page, index: int, tab: int = 1) -> None:
    OUT.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%H%M%S")
    base = OUT / f"snapshot_{index:02d}_tab{tab}_{stamp}"
    page.screenshot(path=str(base.with_suffix(".png")), full_page=True)

    frames = []
    for fr in page.frames:
        try:
            data = fr.evaluate(JS)
            data["frame_url"] = fr.url
            frames.append(data)
        except Exception:
            pass
    result = {"page_url": page.url, "page_title": page.title(), "frames": frames}
    base.with_suffix(".json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\nSaved {base.name}.png and {base.name}.json")
    print(f"URL: {page.url}")
    for fr in frames:
        vis_inputs = [i for i in fr["inputs"] if i["visible"]]
        vis_buttons = [b for b in fr["buttons"] if b["visible"]]
        print(f"  frame: {fr['frame_url'][:80]}")
        for i in vis_inputs:
            print(f"    INPUT  type={i['type']} label={i['label']} placeholder={i['placeholder']} -> {i['suggested_selector']}")
        for b in vis_buttons:
            print(f"    BUTTON text='{b['text']}' -> {b['suggested_selector']}")
        for l in fr.get("links", []):
            print(f"    LINK   text='{l['text']}' href={l['href']}")


def ask(prompt: str, context) -> str:
    """Waits for terminal input WITHOUT freezing the browser (new tabs need Playwright to keep running)."""
    q: queue.Queue = queue.Queue()
    threading.Thread(target=lambda: q.put(input(prompt)), daemon=True).start()
    while q.empty():
        pumped = False
        for pg in list(context.pages):
            try:
                if not pg.is_closed():
                    pg.wait_for_timeout(200)
                    pumped = True
                    break
            except Exception:
                continue
        if not pumped:
            time.sleep(0.2)
    return q.get()


def main() -> None:
    url = sys.argv[1] if len(sys.argv) > 1 else input("Start URL: ").strip()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        i = 1
        while True:
            cmd = ask("\nReady on the page you want to capture? Enter = capture (all open tabs), q = quit: ",
                      context).strip().lower()
            if cmd == "q":
                break
            tab = 0
            for pg in list(context.pages):
                try:
                    if pg.is_closed() or pg.url == "about:blank":
                        continue
                    try:
                        pg.wait_for_load_state("domcontentloaded", timeout=10_000)
                    except Exception:
                        pass
                    tab += 1
                    snapshot(pg, i, tab)
                except Exception as e:
                    print(f"  (could not capture a tab: {str(e).splitlines()[0]})")
            if tab == 0:
                print("No loaded page found to capture. Wait for the page to finish loading and try again.")
            else:
                i += 1
        browser.close()
    print(f"\nDone. Files are in: {OUT}")


if __name__ == "__main__":
    main()
