"""Task 14A-P-UX lean Edge/Firefox smoke against an installed beta.4 server.

Verifies badge, dataset selector inventory, demos A/B/C2 switching and readable heatmap
geometry at the compact 1536x760 viewport. Prints PASS/FAIL lines; exit 0 = all pass.

    python tests/browser_ux_beta4_smoke.py --base-url http://127.0.0.1:8118 --channel msedge --screenshot out.png
"""

from __future__ import annotations

import argparse
import sys

READY = "() => { const s = window.tunnelomeApp && window.tunnelomeApp.state; return Boolean(s && s.lastOutcome && (s.payload || s.lastOutcome.error) && s.loading === false); }"
STATE = """() => { const s = window.tunnelomeApp.state; const h = document.getElementById('similarity-plot'); const hl = h._fullLayout;
  const sel = document.getElementById('dataset-select');
  return { badge: document.getElementById('app-version').textContent, committed: s.payload ? s.payload.dataset.id : null,
    kind: s.payload ? s.payload.dataset.kind : null, members: s.payload ? s.payload.analysis.members.length : 0,
    qc: s.payload ? s.payload.analysis.qc.status : null, options: sel.options.length, selectValue: sel.value,
    heatH: h.clientHeight, heatSvg: Boolean(h.querySelector('.main-svg')), cbar: Boolean(h.querySelector('.colorbar')),
    cbtitle: [...h.querySelectorAll('.cbtitle text')].map(t => t.textContent),
    axesOk: hl ? [hl.xaxis, hl.yaxis].every(a => a && a._length > 0 && Number.isFinite(a._m)) : false,
    pcVisible: !document.getElementById('pc-content').hidden, degraded: s.degraded || null,
    notice: document.getElementById('notice-message').textContent }; }"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--channel")
    parser.add_argument("--engine", choices=("chromium", "firefox"), default="chromium")
    parser.add_argument("--screenshot")
    args = parser.parse_args()
    from playwright.sync_api import sync_playwright

    results = []

    def check(name, ok):
        results.append((name, bool(ok)))

    with sync_playwright() as playwright:
        if args.engine == "firefox":
            browser = playwright.firefox.launch(headless=True)
        else:
            browser = playwright.chromium.launch(channel=args.channel, headless=True,
                                                 args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1536, "height": 760})
        page.set_default_timeout(40000)
        page.goto(args.base_url.rstrip("/") + "/", wait_until="load", timeout=60000)
        page.wait_for_function(READY, timeout=60000)
        page.wait_for_timeout(700)
        s = page.evaluate(STATE)
        check("version badge v0.1.0-beta.4", s["badge"] == "v0.1.0-beta.4")
        check("selector lists synthetic + 5 demos + cyp3a4", s["options"] == 7)
        check("compact heatmap >= 250 px with Å colourbar and valid axes",
              s["heatH"] >= 250 and s["heatSvg"] and s["cbar"] and "Å" in s["cbtitle"] and s["axesOk"] and s["degraded"] is None)
        if args.screenshot:
            page.screenshot(path=args.screenshot)
        for option, kind, members, qc, need_pc in (
            ("bundle:synthetic-demo-a-geometry", "demo", 9, "pass", False),
            ("bundle:synthetic-demo-b-physicochemistry", "demo", 6, "pass", True),
            ("bundle:synthetic-demo-c2-missing-values", "qc_demo", 3, "warnings", True),
        ):
            page.select_option("#dataset-select", option)
            page.click("#load-dataset")
            page.wait_for_function(READY, timeout=60000)
            page.wait_for_timeout(700)
            s = page.evaluate(STATE)
            check(f"{option} loads ({members} tunnels)",
                  s["committed"] == option and s["kind"] == kind and s["members"] == members and s["qc"] == qc
                  and s["selectValue"] == s["committed"] and s["degraded"] is None and s["heatSvg"] and s["axesOk"])
            if need_pc:
                check(f"{option} physicochemistry visible", s["pcVisible"])
        browser.close()
    failed = [name for name, ok in results if not ok]
    for name, ok in results:
        print(("PASS " if ok else "FAIL ") + name)
    print(f"total={len(results)} failed={len(failed)}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
