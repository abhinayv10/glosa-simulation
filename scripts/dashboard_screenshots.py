"""Screenshots of the dashboard for the README (docs/images/). Re-run after results change.

Needs a running dashboard (`.venv\\Scripts\\streamlit run dashboard\\app.py --server.port 8502
--client.toolbarMode viewer --theme.base light`) and Chrome or
Chromium; drives it through choreographer (installed with kaleido). Every page is opened in a 1440 px wide
window, given time to finish (no loading placeholders, charts drawn), and saved whole plus one image per section
(from one subheader to the next), so the README can show each part next to the question it answers.

Usage: python scripts/dashboard_screenshots.py [--url http://localhost:8502] [--only ghost,matrix]
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import re
from pathlib import Path

import choreographer as choreo
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "images"
WIDTH = 1440
PAGES = {                     # url path -> image name prefix
    "": "overview", "matrix": "matrix", "replay": "replay", "trip": "trip", "robustness": "robustness", "routes": "routes",
    "probes": "probes", "lankershim": "lankershim", "ghost": "ghost",
}
SETTLE_S = {"replay": 8.0, "ghost": 25.0}   # pages that load data or draw WebGL need longer
# Run on a page before capture. The 3D replay opens before either car departs; show a moment mid-trip instead.
PREPARE_JS = {"replay": """(() => {
  const f = document.querySelector('iframe'); const s = f && f.contentDocument.getElementById('scrub');
  if (!s) return JSON.stringify(false);
  s.value = +s.min + %(frac)s * (+s.max - +s.min); s.oninput(); return JSON.stringify(true);
})()"""}
REPLAY_FRACTION = 0.38
MIN_PAGE_PX = 300      # a full-page image shorter than this is a blank capture
# Sections that draw a real vehicle's trajectory (NGSIM): not saved, and the full page is cut above them, so no
# per-vehicle data ends up in the published images (ADR-0019, ADR-0021).
LOCAL_ONLY = {"ghost": ("one trip, three ways",)}

CHARTS_JS = """(() => {
  const c = [...document.querySelectorAll('[data-testid="stPlotlyChart"]')];
  return JSON.stringify({n: c.length, drawn: c.filter(x => x.querySelector('.main-svg')).length});
})()"""

READY_JS = """(() => {
  const main = document.querySelector('[data-testid="stMain"]') || document.querySelector('section.main');
  if (!main) return JSON.stringify({ready: false});
  const busy = document.querySelector('[data-testid="stSkeleton"], [data-testid="stSpinner"], .stSpinner');
  const running = document.querySelector('[data-testid="stStatusWidget"]');
  return JSON.stringify({ready: !busy && !(running && /Running|Stop/.test(running.innerText)),
                         height: Math.ceil(main.scrollHeight)});
})()"""

SECTIONS_JS = """(() => {
  const hs = [...document.querySelectorAll('[data-testid="stMain"] h1, [data-testid="stMain"] h2, [data-testid="stMain"] h3')];
  return JSON.stringify(hs.map(h => ({text: h.innerText.trim(), tag: h.tagName,
                                     top: Math.floor(h.getBoundingClientRect().top + window.scrollY)})));
})()"""


BLOCK_JS = """(() => {
  const b = document.querySelector('[data-testid="stMainBlockContainer"]') || document.querySelector('.block-container');
  const r = b.getBoundingClientRect();
  return JSON.stringify({left: Math.floor(r.left), right: Math.ceil(r.right)});
})()"""


FRAMES_JS = """(() => JSON.stringify([...document.querySelectorAll('[data-testid="stMain"] iframe')].map(f => {
  const r = f.getBoundingClientRect();
  return {x: Math.floor(r.left), y: Math.floor(r.top + window.scrollY), w: Math.ceil(r.width), h: Math.ceil(r.height)};
})))()"""


# No animations (a capture mid-transition shows a half-open sidebar), and the navigation sidebar open.
SIDEBAR_JS = """(() => {
  const st = document.createElement('style');
  st.textContent = '*, *::before, *::after { transition: none !important; animation-duration: 0s !important; }';
  document.head.appendChild(st);
  const b = document.querySelector('[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] button');
  if (b) { b.click(); return JSON.stringify('opened'); }
  return JSON.stringify('open');
})()"""


async def _eval(tab, js: str):
    r = await tab.send_command("Runtime.evaluate", params={"expression": js, "returnByValue": True})
    return json.loads(r["result"]["result"]["value"])


async def _shot(tab, height: int) -> Image.Image:
    await tab.send_command("Emulation.setDeviceMetricsOverride",
                           params={"width": WIDTH, "height": height, "deviceScaleFactor": 1, "mobile": False})
    await asyncio.sleep(1.5)
    r = await tab.send_command("Page.captureScreenshot", params={"format": "png", "captureBeyondViewport": False})   # True resizes the page and collapses the sidebar
    return Image.open(io.BytesIO(base64.b64decode(r["result"]["data"])))


def _trim_bottom(img: Image.Image, keep: int = 40) -> Image.Image:
    """Cut the empty space Streamlit leaves under the last element (judged right of the sidebar)."""
    from PIL import ImageChops
    rgb = img.convert("RGB")
    content = rgb.crop((320, 0, rgb.width - 40, rgb.height))
    box = ImageChops.difference(content, Image.new("RGB", content.size, content.getpixel((content.width - 1,
                                                                                          content.height - 1)))).getbbox()
    return img if box is None else img.crop((0, 0, img.width, min(img.height, box[3] + keep)))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


async def capture(url: str, only: set[str] | None) -> list[Path]:
    OUT.mkdir(parents=True, exist_ok=True)
    written = []
    for path, name in PAGES.items():
        if only and name not in only:
            continue
        # a fresh browser per page: in a reused one, Streamlit keeps the sidebar collapsed after the first page
        async with choreo.Browser(headless=True) as browser:
            tab = await browser.create_tab("about:blank")
            await tab.send_command("Emulation.setDeviceMetricsOverride",       # size first, so the layout (and the
                                   params={"width": WIDTH, "height": 1000,     # sidebar) is the wide one from the start
                                           "deviceScaleFactor": 1, "mobile": False})
            await tab.send_command("Page.enable")
            await tab.send_command("Runtime.enable")
            await tab.send_command("Emulation.setEmulatedMedia",                # charts follow the browser's theme:
                                   params={"features": [{"name": "prefers-color-scheme", "value": "light"}]})
            await tab.send_command("Page.navigate", params={"url": f"{url}/{path}"})
            for _ in range(240):                      # up to 2 minutes for the first render
                await asyncio.sleep(0.5)
                st = await _eval(tab, READY_JS)
                if st.get("ready") and st.get("height", 0) > 300:
                    break
            print(f"sidebar {name}: {await _eval(tab, SIDEBAR_JS)}")
            await asyncio.sleep(SETTLE_S.get(path, 4.0))
            if path in PREPARE_JS:
                ok = await _eval(tab, PREPARE_JS[path] % {"frac": REPLAY_FRACTION})
                print(f"prepare {name}: {ok}")
                await asyncio.sleep(4.0)
            # charts draw only once on screen: open the window to the full page, wait for every chart, re-measure
            height = (await _eval(tab, READY_JS))["height"] + 80
            await tab.send_command("Emulation.setDeviceMetricsOverride",
                                   params={"width": WIDTH, "height": height, "deviceScaleFactor": 1, "mobile": False})
            for _ in range(120):
                await asyncio.sleep(0.5)
                ch = await _eval(tab, CHARTS_JS)
                if ch["drawn"] == ch["n"]:
                    break
            await asyncio.sleep(2.0)
            height = (await _eval(tab, READY_JS))["height"] + 80
            img = await _shot(tab, height)
            secs_all = [s for s in await _eval(tab, SECTIONS_JS) if s["tag"] in ("H2", "H3")]
            cut = [s["top"] for s in secs_all if any(k in s["text"].lower() for k in LOCAL_ONLY.get(name, ()))]
            img = img.crop((0, 0, img.width, max(min(cut) - 12, 1))) if cut else _trim_bottom(img)
            full = OUT / f"{name}.png"
            img.save(full, optimize=True)
            written.append(full)
            for j, fr in enumerate(await _eval(tab, FRAMES_JS)):           # embedded views (the 3D replay)
                if fr["h"] > 300:
                    p = OUT / f"{name}-view{'' if j == 0 else j + 1}.png"
                    img.crop((fr["x"], fr["y"], fr["x"] + fr["w"], fr["y"] + fr["h"])).save(p, optimize=True)
                    written.append(p)
            box = await _eval(tab, BLOCK_JS)
            left, right = max(box["left"] - 24, 0), min(box["right"] + 24, img.width)
            secs = secs_all
            for i, s in enumerate(secs):
                if any(k in s["text"].lower() for k in LOCAL_ONLY.get(name, ())):
                    continue
                top = max(s["top"] - 16, 0)
                bottom = min(secs[i + 1]["top"] - 16 if i + 1 < len(secs) else img.height, img.height)
                if bottom - top < 120:          # too short, or below a local-only cut
                    continue
                p = OUT / f"{name}-{i + 1}-{_slug(s['text'])}.png"
                img.crop((left, top, right, bottom)).save(p, optimize=True)
                written.append(p)
            await browser.close_tab(tab)
    return written


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8502")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    only = set(filter(None, args.only.split(","))) or None
    written = asyncio.run(capture(args.url.rstrip("/"), only))
    # a page captured before a freshly started server has finished its first run comes out (nearly) blank:
    # capture those pages once more
    blank = {p.stem for p in written if p.stem in PAGES.values() and Image.open(p).height < MIN_PAGE_PX}
    if blank:
        print(f"blank on the first try, capturing again: {sorted(blank)}")
        written = [p for p in written if p.stem.split("-")[0] not in blank] + asyncio.run(capture(args.url.rstrip("/"), blank))
    for p in written:
        print(p.relative_to(ROOT))


if __name__ == "__main__":
    main()
