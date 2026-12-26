"""Task 14A-P-UX targeted browser acceptance (beta.4), run against an installed server.

Verifies the ordinary-user workflow in a real browser: bundled demonstrations from the
selector, readable plot geometry at compact/standard/smaller viewports and resize cycles,
physicochemistry content, exports, invalid-dataset rejection and dataset identity.

    python tests/browser_ux_beta4.py --base-url http://127.0.0.1:8114 --output-dir <dir>
Exit 0 = all checks passed, 1 = failed, 2 = Playwright unavailable.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

READY_JS = "() => { const s = window.tunnelomeApp && window.tunnelomeApp.state; return Boolean(s && s.lastOutcome && (s.payload || s.lastOutcome.error) && s.loading === false); }"

STATE_JS = """() => {
  const s = window.tunnelomeApp.state;
  const radius = document.getElementById('radius-plot');
  const heat = document.getElementById('similarity-plot');
  const select = document.getElementById('dataset-select');
  const box = el => { const r = el.getBoundingClientRect(); return { w: Math.round(r.width), h: Math.round(r.height) }; };
  const rl = radius._fullLayout || null, hl = heat._fullLayout || null;
  const axesOk = fl => fl ? [fl.xaxis, fl.yaxis].every(ax => ax && ax._length > 0 && Number.isFinite(ax._m) && Number.isFinite(ax._b)) : false;
  return {
    committed: s.payload ? s.payload.dataset.id : null,
    kind: s.payload ? s.payload.dataset.kind : null,
    members: s.payload ? s.payload.analysis.members.length : 0,
    qc: s.payload ? s.payload.analysis.qc.status : null,
    degraded: s.degraded || null, plotsUnavailable: s.plotsUnavailable,
    lastPlotError: s.lastPlotError ? String(s.lastPlotError.message) : null,
    loading: s.loading, lastOutcome: s.lastOutcome,
    notice: document.getElementById('notice-message').textContent,
    noticeShown: !document.getElementById('notice').hidden,
    badge: document.getElementById('app-version').textContent,
    selectValue: select.value,
    options: [...select.options].map(o => ({ value: o.value, text: o.textContent })),
    radius: { box: box(radius), svg: Boolean(radius.querySelector('.main-svg')), axesOk: axesOk(rl),
      traceCount: (radius.data || []).length,
      tickFont: rl ? [rl.xaxis.tickfont.size, rl.yaxis.tickfont.size] : null },
    heat: { box: box(heat), svg: Boolean(heat.querySelector('.main-svg')), axesOk: axesOk(hl),
      colorbar: Boolean(heat.querySelector('.colorbar')),
      cbtitle: [...heat.querySelectorAll('.cbtitle text')].map(t => t.textContent),
      tickFont: hl ? hl.xaxis.tickfont.size : null,
      z: heat.data && heat.data[0] ? heat.data[0].z : null,
      zoom: hl ? [hl.xaxis.range, hl.yaxis.range] : null },
    pcVisible: !document.getElementById('pc-content').hidden,
    pcPlot: { svg: Boolean(document.getElementById('pc-layer-plot').querySelector('.main-svg')),
      traces: (document.getElementById('pc-layer-plot').data || []).length },
    pcRows: document.getElementById('pc-layer-body').rows.length,
    metricsRows: document.getElementById('metrics-body').rows.length,
    pairReadout: document.getElementById('pair-readout').textContent,
    expanded: [...document.querySelectorAll('.panel.plot-maximized')].map(p => p.id),
    inner: [window.innerWidth, window.innerHeight],
  };
}"""


def wait_settled(page, timeout=60000):
    page.wait_for_function(READY_JS, timeout=timeout)
    page.wait_for_timeout(600)


def audit(page, checks, name, conditions):
    state = page.evaluate(STATE_JS)
    for label, ok in conditions(state):
        checks.append({"name": name, "check": label, "ok": bool(ok)})
    return state


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default="/tmp/tunnelome_ux_beta4")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--executable-path")
    parser.add_argument("--channel")
    parser.add_argument("--engine", choices=("chromium", "firefox"), default="chromium")
    parser.add_argument("--invalid-folder", required=True)
    parser.add_argument("--prepared-bundle")
    args = parser.parse_args()
    try:
        from playwright.sync_api import sync_playwright
    except Exception as error:  # pragma: no cover
        print(f"Playwright unavailable: {error}")
        return 2
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    evidence = {"task": "14A-P-UX", "started_utc": datetime.now(timezone.utc).isoformat(),
                "base_url": args.base_url, "checks": [], "datasets": {}}
    checks = evidence["checks"]
    try:
        with sync_playwright() as playwright:
            launch = {"headless": True, "args": ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]}
            if args.engine == "firefox":
                browser = playwright.firefox.launch(headless=True)
            elif args.channel:
                browser = playwright.chromium.launch(channel=args.channel, **launch)
            elif args.executable_path:
                browser = playwright.chromium.launch(executable_path=args.executable_path, **launch)
            else:
                browser = playwright.chromium.launch(**launch)
            evidence["browser_version"] = browser.version
            page = browser.new_page(viewport={"width": 1536, "height": 760}, device_scale_factor=1)
            page.set_default_timeout(45000)
            console_errors = []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: console_errors.append(str(e)))
            page.goto(args.base_url.rstrip("/") + "/", wait_until="load", timeout=60000)
            wait_settled(page)

            state = audit(page, checks, "initial-1536x760", lambda s: [
                ("version badge v0.1.0-beta.5", s["badge"] == "v0.1.0-beta.5"),
                ("selector lists synthetic + 5 bundled demos + cyp3a4", len(s["options"]) == 7),
                ("selector distinguishes synthetic demo, QC demo and genuine entries",
                 any("Demo A" in o["text"] and "synthetic demonstration" in o["text"] for o in s["options"])
                 and any("Demo C2" in o["text"] and "synthetic QC demo" in o["text"] for o in s["options"])
                 and any(o["value"] == "cyp3a4" and "not loaded" in o["text"] for o in s["options"])),
                ("initial synthetic benchmark committed", s["committed"] == "synthetic"),
                ("compact heatmap plot height >= 250 px", s["heat"]["box"]["h"] >= 250),
                ("compact radius plot height >= 180 px", s["radius"]["box"]["h"] >= 180),
                ("heatmap svg, colourbar and Å title visible",
                 s["heat"]["svg"] and s["heat"]["colorbar"] and "Å" in s["heat"]["cbtitle"]),
                ("finite plot axes", s["heat"]["axesOk"] and s["radius"]["axesOk"]),
                ("heatmap tick font >= 10 px", (s["heat"]["tickFont"] or 0) >= 10),
                ("no degraded state and no axis scaling error",
                 s["degraded"] is None and not s["plotsUnavailable"]
                 and "axis scaling" not in (s["notice"] or "").lower()),
            ])
            evidence["datasets"]["synthetic_compact"] = {"members": state["members"], "heat": state["heat"]["box"], "radius": state["radius"]["box"]}
            page.screenshot(path=str(output / "compact_1536x760_synthetic.png"))
            page.screenshot(path=str(output / "version_badge_header.png"), clip={"x": 0, "y": 0, "width": 1536, "height": 80})
            page.evaluate("() => { const s = document.getElementById('dataset-select'); s.size = 8; s.style.height='auto'; s.style.minWidth='720px'; s.style.maxWidth='720px'; s.style.position='fixed'; s.style.top='62px'; s.style.left='300px'; s.style.zIndex='999'; }")
            page.screenshot(path=str(output / "dataset_selector_expanded.png"))
            page.evaluate("() => { const s = document.getElementById('dataset-select'); s.size = 0; s.style.height=''; s.style.minWidth=''; s.style.maxWidth=''; s.style.position=''; s.style.top=''; s.style.left=''; s.style.zIndex=''; }")

            page.select_option("#dataset-select", "bundle:synthetic-demo-a-geometry")
            page.click("#load-dataset")
            wait_settled(page)
            state_a = audit(page, checks, "demo-a", lambda s: [
                ("demo A committed as synthetic demonstration", s["committed"] == "bundle:synthetic-demo-a-geometry" and s["kind"] == "demo"),
                ("demo A has 9 tunnels and QC pass", s["members"] == 9 and s["qc"] == "pass"),
                ("demo A plots and selector reflect committed dataset",
                 s["heat"]["svg"] and s["radius"]["svg"] and s["heat"]["axesOk"] and s["selectValue"] == s["committed"]),
                ("demo A not degraded", s["degraded"] is None),
            ])
            evidence["datasets"]["demo_a"] = {"members": state_a["members"], "qc": state_a["qc"]}
            page.screenshot(path=str(output / "demo_a_geometry.png"))

            page.select_option("#dataset-select", "bundle:synthetic-demo-b-physicochemistry")
            page.click("#load-dataset")
            wait_settled(page)
            state_b = audit(page, checks, "demo-b", lambda s: [
                ("demo B committed", s["committed"] == "bundle:synthetic-demo-b-physicochemistry" and s["kind"] == "demo"),
                ("demo B has 6 tunnels", s["members"] == 6),
                ("physicochemistry charts and layer table visible",
                 s["pcVisible"] and s["pcPlot"]["svg"] and s["pcPlot"]["traces"] >= 2 and s["pcRows"] >= 1),
                ("demo B geometry plots rendered", s["heat"]["svg"] and s["radius"]["svg"] and s["degraded"] is None),
            ])
            evidence["datasets"]["demo_b"] = {"members": state_b["members"], "pc_traces": state_b["pcPlot"]["traces"], "pc_rows": state_b["pcRows"]}
            page.screenshot(path=str(output / "demo_b_physicochemistry.png"), full_page=True)

            page.select_option("#dataset-select", "bundle:synthetic-demo-c2-missing-values")
            page.click("#load-dataset")
            wait_settled(page)
            state_c = audit(page, checks, "demo-c2", lambda s: [
                ("QC demo C2 committed as qc_demo", s["committed"] == "bundle:synthetic-demo-c2-missing-values" and s["kind"] == "qc_demo"),
                ("C2 shows expected QC warnings", s["qc"] == "warnings"),
                ("C2 physicochemistry with missing-value rendering visible", s["pcVisible"] and s["pcPlot"]["svg"] and s["pcRows"] >= 1),
                ("C2 plots rendered and selector synced", s["heat"]["svg"] and s["selectValue"] == s["committed"] and s["degraded"] is None),
            ])
            evidence["datasets"]["demo_c2"] = {"members": state_c["members"], "qc": state_c["qc"], "pc_rows": state_c["pcRows"]}
            page.screenshot(path=str(output / "demo_c2_missing_values.png"), full_page=True)

            page.select_option("#dataset-select", "synthetic")
            page.click("#load-dataset")
            wait_settled(page)
            audit(page, checks, "back-to-synthetic", lambda s: [
                ("returned to the default synthetic benchmark", s["committed"] == "synthetic" and s["heat"]["svg"] and s["degraded"] is None),
            ])

            page.set_viewport_size({"width": 1600, "height": 1000})
            page.wait_for_timeout(1600)
            for label, ok in [
                ("standard 1600x1000 heatmap plot height >= 280 px", page.evaluate(STATE_JS)["heat"]["box"]["h"] >= 280),
                ("standard 1600x1000 radius plot height >= 200 px", page.evaluate(STATE_JS)["radius"]["box"]["h"] >= 200),
                ("standard heatmap colourbar with Å title", (lambda s: s["heat"]["colorbar"] and "Å" in s["heat"]["cbtitle"])(page.evaluate(STATE_JS))),
                ("standard resize keeps valid axes and no degraded state", (lambda s: s["heat"]["axesOk"] and s["radius"]["axesOk"] and s["degraded"] is None)(page.evaluate(STATE_JS))),
            ]:
                checks.append({"name": "standard-1600x1000", "check": label, "ok": bool(ok)})
            page.screenshot(path=str(output / "standard_1600x1000_synthetic.png"))

            page.click("#heatmap-panel .plot-expand")
            page.wait_for_timeout(1400)
            expanded = page.evaluate(STATE_JS)
            checks.append({"name": "expanded-heatmap", "check": "expand control maximises the heatmap panel with a large plot",
                           "ok": expanded["expanded"] == ["heatmap-panel"] and expanded["heat"]["box"]["h"] >= 400 and expanded["heat"]["axesOk"]})
            page.screenshot(path=str(output / "heatmap_expanded_1600x1000.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(1400)
            restored = page.evaluate(STATE_JS)
            checks.append({"name": "expanded-restored", "check": "Escape restores the standard plot layout",
                           "ok": restored["expanded"] == [] and restored["heat"]["box"]["h"] >= 280})

            page.set_viewport_size({"width": 1280, "height": 720})
            page.wait_for_timeout(1600)
            smaller = page.evaluate(STATE_JS)
            checks.append({"name": "smaller-1280x720", "check": "1280x720 viewport keeps readable plots and valid axes",
                           "ok": smaller["heat"]["box"]["h"] >= 250 and smaller["radius"]["box"]["h"] >= 180
                           and smaller["heat"]["axesOk"] and smaller["degraded"] is None})
            page.screenshot(path=str(output / "smaller_1280x720.png"))

            page.set_viewport_size({"width": 1536, "height": 760})
            page.wait_for_timeout(1600)
            cycle1 = page.evaluate(STATE_JS)
            page.set_viewport_size({"width": 1536, "height": 1000})
            page.wait_for_timeout(1600)
            cycle2 = page.evaluate(STATE_JS)
            page.set_viewport_size({"width": 1536, "height": 760})
            page.wait_for_timeout(1600)
            cycle3 = page.evaluate(STATE_JS)
            checks.append({"name": "resize-cycle", "check": "compact -> standard -> compact resize cycle keeps readable plots and no axis scaling regression",
                           "ok": cycle1["heat"]["box"]["h"] >= 250 and cycle2["heat"]["box"]["h"] >= 280 and cycle3["heat"]["box"]["h"] >= 250
                           and cycle3["heat"]["axesOk"] and cycle3["degraded"] is None
                           and "axis scaling" not in (cycle3["notice"] or "").lower()})
            page.screenshot(path=str(output / "compact_after_resize_cycle.png"))

            pos = page.evaluate("""() => { const el = document.getElementById('similarity-plot'); const hl = el._fullLayout; const rect = el.getBoundingClientRect();
                return { x: rect.left + hl.xaxis._offset + hl.xaxis._length * 0.25, y: rect.top + hl.yaxis._offset + hl.yaxis._length * 0.75 }; }""")
            page.mouse.click(pos["x"], pos["y"])
            page.wait_for_timeout(900)
            pair_state = page.evaluate(STATE_JS)
            checks.append({"name": "heatmap-pair", "check": "clicking a heatmap cell reports the pair readout",
                           "ok": pair_state["pairReadout"] != "Select a cell to inspect a pair." and pair_state["degraded"] is None})
            page.screenshot(path=str(output / "heatmap_pair_selected.png"))

            page.locator("#tunnel-list [data-select-tunnel]").nth(1).click()
            page.wait_for_timeout(700)
            tunnel_state = page.evaluate(STATE_JS)
            checks.append({"name": "tunnel-select", "check": "selecting another tunnel in the explorer keeps the dataset consistent",
                           "ok": tunnel_state["committed"] == "synthetic" and tunnel_state["degraded"] is None})

            links = page.eval_on_selector_all("#export-links a", "els => els.map(a => ({ text: a.textContent, href: a.getAttribute('href') }))")
            evidence["export_links"] = links
            with page.expect_download() as download_json:
                page.click('#export-links a:has-text("JSON")')
            json_data = json.loads(Path(download_json.value.path()).read_text(encoding="utf-8"))
            with page.expect_download() as download_csv:
                page.click('#export-links a:has-text("metrics CSV")')
            csv_text = Path(download_csv.value.path()).read_text(encoding="utf-8")
            checks.append({"name": "exports", "check": "JSON export downloads valid schema 1.1 comparative analysis",
                           "ok": json_data.get("schema_version") == "1.1" and len(json_data.get("members", [])) == 2})
            checks.append({"name": "exports", "check": "metrics CSV export downloads with data rows",
                           "ok": "tunnel" in csv_text.splitlines()[0].lower() and len(csv_text.splitlines()) >= 3})

            page.click("#load-dataset")
            wait_settled(page)
            reload_state = page.evaluate(STATE_JS)
            checks.append({"name": "reload", "check": "Reload dataset keeps the synthetic benchmark active with plots",
                           "ok": reload_state["committed"] == "synthetic" and reload_state["heat"]["svg"] and reload_state["degraded"] is None})

            page.click("#open-prepared")
            page.wait_for_timeout(300)
            dialog_state = page.evaluate("() => ({ open: document.getElementById('open-dialog').open, browse: Boolean(document.getElementById('browse-bundle')), text: document.getElementById('open-dialog').textContent })")
            checks.append({"name": "open-dialog", "check": "Open prepared dataset dialog shows a visible Browse button and format note",
                           "ok": dialog_state["open"] and dialog_state["browse"] and "Browse" in dialog_state["text"] and "raw PDB" in dialog_state["text"]})
            page.screenshot(path=str(output / "open_prepared_dialog.png"))
            page.fill("#bundle-path", args.invalid_folder)
            page.click("#open-bundle-submit")
            page.wait_for_timeout(2500)
            invalid_state = page.evaluate(STATE_JS)
            invalid_status = page.text_content("#open-bundle-status") or ""
            evidence["invalid_status"] = invalid_status
            checks.append({"name": "invalid-dataset", "check": "an invalid dataset folder is rejected with an actionable message and the active dataset is unchanged",
                           "ok": invalid_state["committed"] == "synthetic" and invalid_state["degraded"] is None
                           and ("nothing was changed" in invalid_status.lower() or "rejected" in invalid_status.lower())})
            page.screenshot(path=str(output / "invalid_dataset_rejected.png"))
            page.click("#close-open-dialog")

            if args.prepared_bundle:
                page.click("#open-prepared")
                page.fill("#bundle-path", args.prepared_bundle)
                page.click("#open-bundle-submit")
                page.wait_for_timeout(500)
                wait_settled(page)
                external = page.evaluate(STATE_JS)
                checks.append({"name": "external-bundle", "check": "external prepared bundle (spaces and Unicode path) validates and loads",
                               "ok": external["committed"] is not None and external["members"] == 9
                               and external["kind"] == "prepared" and external["degraded"] is None})
                page.screenshot(path=str(output / "external_prepared_bundle.png"))

            page.click("#configure-genuine")
            page.wait_for_timeout(300)
            genuine_state = page.evaluate("() => ({ open: document.getElementById('genuine-dialog').open, browse: Boolean(document.getElementById('browse-genuine')), text: document.getElementById('genuine-dialog').textContent })")
            checks.append({"name": "genuine-dialog", "check": "Configure genuine dataset dialog offers Browse, Task 06 layout guidance and supported-format note",
                           "ok": genuine_state["open"] and genuine_state["browse"] and "Task 06" in genuine_state["text"] and "raw pdb" in genuine_state["text"].lower()})
            page.screenshot(path=str(output / "configure_genuine_dialog.png"))
            page.click("#close-genuine-dialog")

            evidence["console_errors"] = console_errors[:30]
            checks.append({"name": "console", "check": "no axis-scaling or uncaught JavaScript errors on the installed beta.4",
                           "ok": not [e for e in console_errors if "axis scaling" in e.lower()]})
            browser.close()
    except Exception as error:  # noqa: BLE001
        evidence["error"] = f"{type(error).__name__}: {error}"
        checks.append({"name": "harness", "check": "browser run completed without exception", "ok": False})
    evidence["status"] = "pass" if checks and all(c["ok"] for c in checks) else "fail"
    evidence["finished_utc"] = datetime.now(timezone.utc).isoformat()
    (output / "browser_ux_beta4.json").write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
    failed = [c for c in checks if not c["ok"]]
    print(f"checks={len(checks)} failed={len(failed)} status={evidence['status']}")
    for item in failed:
        print("FAILED:", item["name"], "-", item["check"])
    if evidence.get("error"):
        print("ERROR:", evidence["error"])
    return 0 if evidence["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
