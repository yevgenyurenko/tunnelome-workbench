"""Task 14A-P-FIX targeted browser regression: plot rendering in the compact layout.

The beta.2 installer failed on the default synthetic benchmark whenever the browser viewport was
short enough for the compact layout (``@media (max-height: 850px)`` -> .heatmap = 90 px, a 40 px
plot area): Plotly 2.35.3 derived an inverted colorbar pseudo-axis domain for the vertical
heatmap colorbar with a top-side unit title and threw "Something went wrong with axis scaling",
which cleared both plots and the physicochemistry panel.

This test verifies *rendered chart content*, not merely HTTP 200 or console silence:
radius-profile traces/axes against the served payload, heatmap matrix against the pairwise
symmetric distance matrix, a visible colorbar, finite valid axis ranges and no degraded state,
in the compact layout (1536x760) and at 1600x1000, plus a height sweep of the heatmap container.

    python tests/browser_plot_layout_14apfix.py --output-dir <dir> [--base-url http://127.0.0.1:8010]
Exit 0 = all checks passed, 1 = at least one check failed, 2 = Playwright unavailable.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tunnelome_gui.server import create_server  # noqa: E402

READY_JS = """() => {
  const app = window.tunnelomeApp, s = app && app.state;
  // A dataset load is finished when it ran, committed or failed, and the busy lock was released.
  return Boolean(s && s.lastOutcome && (s.payload || s.lastOutcome.error) && s.loading === false);
}"""
STATE_JS = """() => {
  const s = window.tunnelomeApp.state;
  const radius = document.getElementById('radius-plot');
  const heat = document.getElementById('similarity-plot');
  return {
    committedDataset: s.payload ? s.payload.dataset.id : null,
    degraded: s.degraded || null, plotsUnavailable: s.plotsUnavailable,
    lastPlotError: s.lastPlotError ? String(s.lastPlotError.message) : null,
    notice: document.getElementById('notice-message').textContent,
    radius: { w: radius.clientWidth, h: radius.clientHeight, svg: Boolean(radius.querySelector('.main-svg')) },
    heat: { w: heat.clientWidth, h: heat.clientHeight, svg: Boolean(heat.querySelector('.main-svg')),
            colorbar: Boolean(heat.querySelector('.colorbar')), cbtitle: [...heat.querySelectorAll('.cbtitle text')].map(t => t.textContent) },
    versionBadge: (document.getElementById('app-version') || {}).textContent || null,
    inner: [window.innerWidth, window.innerHeight],
  };
}"""
CHARTS_JS = """() => {
  const s = window.tunnelomeApp.state;
  const radius = document.getElementById('radius-plot');
  const heat = document.getElementById('similarity-plot');
  const rl = radius._fullLayout || null, hl = heat._fullLayout || null;
  const finite = v => typeof v === 'number' && Number.isFinite(v);
  const axis = ax => ax ? { range: ax.range, _length: ax._length, _m: ax._m, _b: ax._b, domain: ax.domain,
    valid: ax.range.length === 2 && finite(ax.range[0]) && finite(ax.range[1]) && finite(ax._m) && finite(ax._b) && ax._length >= 0 } : null;
  const members = s.payload.analysis.members;
  const heatTrace = heat.data ? heat.data[0] : null;
  const radiusTraces = radius.data || [];
  return {
    radius: rl ? { axes: [axis(rl.xaxis), axis(rl.yaxis)], traceCount: radiusTraces.length,
      traces: radiusTraces.map(t => ({ type: t.type, mode: t.mode, n: (t.x || []).length, x: t.x, y: t.y })) } : null,
    heat: hl ? { axes: [axis(hl.xaxis), axis(hl.yaxis)], z: heatTrace ? heatTrace.z : null,
      x: heatTrace ? heatTrace.x : null, y: heatTrace ? heatTrace.y : null,
      colorbarTitleSide: heatTrace && heatTrace.colorbar && heatTrace.colorbar.title ? heatTrace.colorbar.title.side : null,
      colorbarTitle: heatTrace && heatTrace.colorbar && heatTrace.colorbar.title ? heatTrace.colorbar.title.text : null } : null,
    expected: {
      profiles: members.map(m => ({ x: m.points.map(p => p.geometric_arc_length), y: m.points.map(p => p.radius) })),
      bottlenecks: members.map(m => ({ x: [m.bottleneck.geometric_arc_length_angstrom], y: [m.bottleneck.radius_source_units] })),
      matrix: s.payload.analysis.pairwise_similarity.symmetric_distance_matrix,
      order: s.payload.analysis.pairwise_similarity.tunnel_order,
    },
  };
}"""
JSON_EQ = """([a, b]) => JSON.stringify(a) === JSON.stringify(b)"""


def jeq(page, a, b) -> bool:
    return bool(page.evaluate(JSON_EQ, [a, b]))


def wait_settled(page, timeout_ms: int = 90000) -> None:
    page.wait_for_function(READY_JS, timeout=timeout_ms)
    page.wait_for_function("() => window.tunnelomeApp.state.plotQueue.then(() => true)", timeout=timeout_ms)
    page.wait_for_timeout(600)


def audit_layout(page, name: str, checks: list) -> dict:
    state = page.evaluate(STATE_JS)
    charts = page.evaluate(CHARTS_JS) if state["committedDataset"] else None

    def check(cid: str, ok: bool, detail) -> None:
        checks.append({"layout": name, "id": cid, "ok": bool(ok), "detail": detail})

    check("default-dataset-committed", state["committedDataset"] == "synthetic", state["committedDataset"])
    check("no-degraded-state", state["degraded"] is None, state["degraded"])
    check("plots-not-marked-unavailable", state["plotsUnavailable"] is False, state["lastPlotError"])
    check("no-axis-scaling-error", "axis scaling" not in (state["notice"] or "") and state["lastPlotError"] is None, state["notice"][:200])
    check("radius-plot-rendered", state["radius"]["svg"] and state["radius"]["h"] > 0, state["radius"])
    check("heatmap-rendered", state["heat"]["svg"] and state["heat"]["h"] > 0, state["heat"])
    check("heatmap-colorbar-visible", state["heat"]["colorbar"] and "Å" in state["heat"]["cbtitle"], state["heat"]["cbtitle"])
    if charts:
        r = charts["radius"] or {}
        h = charts["heat"] or {}
        check("radius-axes-valid", all(a and a["valid"] for a in r.get("axes", [])), r.get("axes"))
        check("heatmap-axes-valid", all(a and a["valid"] for a in h.get("axes", [])), h.get("axes"))
        traces = r.get("traces", [])
        lines = [t for t in traces if t.get("mode") == "lines"]
        markers = [t for t in traces if t.get("mode") == "markers"]
        check("radius-traces-present", len(lines) == len(charts["expected"]["profiles"]) and len(markers) == len(charts["expected"]["bottlenecks"]),
              {"lines": len(lines), "markers": len(markers)})
        check("radius-profile-values-match-source",
              jeq(page, [t["x"] for t in lines], [p["x"] for p in charts["expected"]["profiles"]])
              and jeq(page, [t["y"] for t in lines], [p["y"] for p in charts["expected"]["profiles"]]),
              {"points": [len(t["x"]) for t in lines]})
        check("radius-bottleneck-markers-match-source",
              jeq(page, [t["x"] for t in markers], [p["x"] for p in charts["expected"]["bottlenecks"]])
              and jeq(page, [t["y"] for t in markers], [p["y"] for p in charts["expected"]["bottlenecks"]]), None)
        check("heatmap-matrix-matches-source", jeq(page, h.get("z"), charts["expected"]["matrix"]), h.get("z"))
        check("heatmap-category-labels-match-source", len(h.get("x") or []) == len(charts["expected"]["order"]), h.get("x"))
        expected_side = "right" if state["heat"]["h"] < 160 else "top"
        check("colorbar-title-side-for-layout", h.get("colorbarTitleSide") == expected_side,
              {"side": h.get("colorbarTitleSide"), "expected": expected_side, "heatHeight": state["heat"]["h"]})
    return {"state": state, "charts": charts}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default="/tmp/tunnelome_14apfix_evidence")
    parser.add_argument("--base-url", help="Audit an already-running server instead of starting one from this source tree")
    parser.add_argument("--executable-path", help="Optional Chromium/Chrome executable")
    args = parser.parse_args()
    try:
        from playwright.sync_api import sync_playwright
    except Exception as error:  # pragma: no cover - environment gate
        print(f"Playwright unavailable: {error}")
        return 2
    output = Path(args.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    server = None
    base_url = args.base_url
    if not base_url:
        server = create_server(port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
    evidence = {"task": "14A-P-FIX", "started_utc": datetime.now(timezone.utc).isoformat(), "base_url": base_url,
                "checks": [], "layouts": {}, "resize_cycle": None}
    try:
        with urlopen(base_url.rstrip("/") + "/api/health", timeout=10) as response:
            evidence["health"] = json.loads(response.read())
        with sync_playwright() as playwright:
            launch_args = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
            browser = playwright.chromium.launch(headless=True, args=launch_args, executable_path=args.executable_path)
            evidence["browser_version"] = browser.version
            for name, width, height in (("compact-1536x760", 1536, 760), ("standard-1600x1000", 1600, 1000)):
                page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
                page.set_default_timeout(30000)
                page.goto(base_url, wait_until="load", timeout=60000)
                wait_settled(page)
                evidence["layouts"][name] = audit_layout(page, name, evidence["checks"])
                page.screenshot(path=str(output / f"plots_{name}.png"), full_page=False)
                if name == "compact-1536x760":
                    # The shipped stylesheet only ever yields two heatmap heights (90 px compact,
                    # 165 px standard) and switches between them through the max-height media
                    # query. Exercise that real transition, which the browser also performs when
                    # the window is resized across 850 px.
                    evidence["resize_cycle"] = []
                    for resize_name, resize_height in (("resized-1536x1000", 1000), ("resized-back-1536x760", 760)):
                        page.set_viewport_size({"width": 1536, "height": resize_height})
                        page.wait_for_timeout(2000)
                        result = audit_layout(page, resize_name, evidence["checks"])
                        evidence["resize_cycle"].append({"name": resize_name, "heat": result["state"]["heat"],
                                                         "degraded": result["state"]["degraded"]})
                        page.screenshot(path=str(output / f"plots_{resize_name}.png"), full_page=False)
                page.close()
            browser.close()
        evidence["status"] = "pass" if evidence["checks"] and all(c["ok"] for c in evidence["checks"]) else "fail"
    except Exception as error:  # noqa: BLE001 - report any unexpected failure as a failed run
        evidence["status"] = "fail"
        evidence["error"] = f"{type(error).__name__}: {error}"
    finally:
        if server:
            server.shutdown()
            server.server_close()
    evidence["finished_utc"] = datetime.now(timezone.utc).isoformat()
    (output / "browser_plot_layout_14apfix.json").write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
    failed = [c for c in evidence["checks"] if not c["ok"]]
    print(f"status={evidence['status']} checks={len(evidence['checks'])} failed={len(failed)} browser={evidence.get('browser_version')}")
    for item in failed[:12]:
        print(f"  FAIL [{item['layout']}] {item['id']}: {json.dumps(item['detail'], default=str)[:220]}")
    if evidence.get("error"):
        print("  ERROR:", evidence["error"])
    return 0 if evidence["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
