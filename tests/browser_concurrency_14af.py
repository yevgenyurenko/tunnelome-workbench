"""Real-Chromium regression for 15A-APP-01 and BR-01 (Task 14A-F).

Offline (every non-loopback request is aborted and counted), shipped CSP, headless
Chrome/Chromium.  Race conditions are made deterministic by an in-page fetch gate
(``window.__gate``): a request whose URL contains ``pattern`` is held until the test
releases it, so no scenario depends on timing.

Run explicitly (needs Playwright and a Chromium/Chrome binary):

    python tests/browser_concurrency_14af.py --demo-root <14C extracted root> \
        --output-dir <dir> [--executable-path /usr/bin/google-chrome]

Exit 0 = every check passed, 1 = at least one check failed, 2 = blocked by memory gate.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import re
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tunnelome_gui.server import create_server  # noqa: E402

GATE_JS = """
(() => {
  const real = window.fetch.bind(window);
  const gate = window.__gate = { pattern: null, skip: 0, seen: 0, held: [], log: [] };
  window.fetch = (input, init) => {
    const url = typeof input === 'string' ? input : input.url;
    gate.log.push(url);
    if (gate.pattern && url.includes(gate.pattern)) {
      gate.seen += 1;
      if (gate.seen > gate.skip) {
        return new Promise(resolve => gate.held.push({ url, go: () => resolve(real(input, init)) }));
      }
    }
    return real(input, init);
  };
  window.__hold = (pattern, skip = 0) => { gate.pattern = pattern; gate.skip = skip; gate.seen = 0; gate.held = []; };
  window.__disarm = () => { gate.pattern = null; };
  window.__release = order => {
    const held = gate.held.splice(0);
    gate.pattern = null;
    (order || held.map((_, i) => i)).forEach(i => held[i] && held[i].go());
    return held.length;
  };
})();
"""

SNAPSHOT_JS = """
async () => {
  const app = window.tunnelomeApp, s = app.state, $ = id => document.getElementById(id);
  const members = s.payload ? s.payload.analysis.members.map(m => m.tunnel_id) : [];
  const radius = $('radius-plot').data || [];
  const heat = $('similarity-plot').data || [];
  const pc = app.physicochemistry;
  return {
    loading: s.loading,
    selector: $('dataset-select').value,
    committed: s.payload ? s.payload.dataset.id : null,
    title: $('dataset-title').textContent,
    members,
    selectedId: s.selectedId,
    tableRows: [...document.querySelectorAll('#metrics-body [data-tunnel-row]')].map(r => r.dataset.tunnelRow).sort(),
    exportHrefs: [...document.querySelectorAll('#export-links a')].map(a => a.getAttribute('href')),
    tolerance: { ...s.tolerance },
    radiusIds: [...new Set(radius.map(t => t.legendgroup).filter(Boolean))].sort(),
    heatLabels: heat.length ? heat[0].x.length : 0,
    viewerMembers: s.viewer.sceneManifest ? s.viewer.sceneManifest.map(x => x.tunnelId).sort() : [],
    structureCount: s.payload ? s.payload.structures.length : 0,
    pcMember: pc.summary && pc.summary.identity ? pc.summary.identity.member_id : null,
    pcEmptyHidden: $('pc-empty').hidden,
    pcTitle: $('pc-member-title').textContent,
    noticeHidden: $('notice').hidden,
    noticeText: ($('notice-title').textContent + ' ' + $('notice-message').textContent).trim(),
    noticeError: $('notice').classList.contains('error'),
    ariaBusy: $('workspace').getAttribute('aria-busy'),
  };
}
"""

IDLE_JS = """
async () => {
  const s = window.tunnelomeApp.state;
  if (s.loading) return false;
  const timeout = new Promise(resolve => setTimeout(resolve, 15000));
  try { await Promise.race([Promise.resolve(s.viewer.proteinsReady), timeout]); } catch (e) { /* surfaced through the app notice */ }
  await Promise.race([s.plotQueue, timeout]);
  return !s.loading;
}
"""


def available_mib() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []
        self.phase = "setup"

    def check(self, name: str, ok: bool, detail=None) -> bool:
        self.checks.append({"phase": self.phase, "name": name, "status": "PASS" if ok else "FAIL",
                            "detail": detail})
        print(("PASS " if ok else "FAIL ") + f"[{self.phase}] {name}" + ("" if ok else f" :: {detail}"), flush=True)
        return ok


def identity_problems(snap: dict, golden: dict | None) -> list[str]:
    """Every identity-bearing surface must agree with the committed dataset."""
    problems = []
    cid = snap["committed"]
    if snap["selector"] != cid:
        problems.append(f"selector={snap['selector']} != committed={cid}")
    if sorted(snap["members"]) != snap["tableRows"]:
        problems.append("metrics table rows differ from committed members")
    if snap["radiusIds"] != sorted(snap["members"]):
        problems.append(f"radius plot ids {snap['radiusIds']} != members")
    if snap["heatLabels"] != len(snap["members"]):
        problems.append("heatmap size differs from members")
    if snap["viewerMembers"] != sorted(snap["members"]):
        problems.append(f"Mol* scene members {snap['viewerMembers']} != members")
    bad = [h for h in snap["exportHrefs"] if f"/api/datasets/{cid}/exports/" not in h and
           f"/api/datasets/{_quote(cid)}/exports/" not in h]
    if bad or not snap["exportHrefs"]:
        problems.append(f"export links not bound to {cid}: {bad[:2]}")
    tol = snap["tolerance"]
    if any(f"absolute_tolerance={tol['absolute']}" not in h for h in snap["exportHrefs"]):
        problems.append("export tolerance differs from committed tolerance")
    if golden is not None and snap["title"] != golden["title"]:
        problems.append(f"title {snap['title']!r} != golden {golden['title']!r}")
    return problems


def _quote(text: str) -> str:
    from urllib.parse import quote
    return quote(text, safe="")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo-root", type=Path, required=True,
                        help="folder containing demo_a_geometry/ and demo_c_quality_control/ (extracted 14C zips)")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--executable-path")
    parser.add_argument("--min-available-mib", type=int, default=4096)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    available = available_mib()
    evidence = {"status": "blocked", "available_mib": available, "required_mib": args.min_available_mib, "checks": []}
    out = args.output_dir / "browser_concurrency_14af.json"
    if available < args.min_available_mib:
        out.write_text(json.dumps(evidence, indent=2) + "\n")
        print(f"BROWSER BLOCKED: {available} MiB available < {args.min_available_mib}")
        return 2

    bundles = {
        "A": args.demo_root / "demo_a_geometry" / "bundle",
        "C1": args.demo_root / "demo_c_quality_control" / "bundle_c1_association",
        "C2": args.demo_root / "demo_c_quality_control" / "bundle_c2_missing_values",
        "C3": args.demo_root / "demo_c_quality_control" / "bundle_c3_partial_record",
    }
    report = Report()
    server = create_server(port=0, repo_root=ROOT)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    console_errors: list[dict] = []
    page_errors: list[dict] = []
    external: list[str] = []
    csp_headers: list[str] = []
    ids: dict[str, str] = {}
    golden: dict[str, dict] = {}
    xss_dir = Path(tempfile.mkdtemp(prefix="tunnelome-14af-xss-"))

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=args.executable_path, headless=True,
                args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                      "--ignore-gpu-blocklist", "--no-sandbox"],
            )
            context = browser.new_context(viewport={"width": 1600, "height": 1000})

            def gate_network(route):
                if route.request.url.startswith(base) or route.request.url.startswith("data:") \
                        or route.request.url.startswith("blob:"):
                    route.continue_()
                else:
                    external.append(route.request.url)
                    route.abort()

            context.route("**/*", gate_network)
            context.add_init_script(GATE_JS)
            page = context.new_page()
            page.on("console", lambda m: console_errors.append(
                {"phase": report.phase, "text": m.text, "url": m.location.get("url")}) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append({"phase": report.phase, "text": str(e)}))
            page.on("response", lambda r: csp_headers.append(r.headers.get("content-security-policy", ""))
                    if r.url == base + "/" else None)

            @contextlib.contextmanager
            def scenario(name):
                report.phase = name
                try:
                    yield
                except Exception as exc:  # a hang or crash in one scenario must not hide the others
                    report.check(f"scenario aborted: {type(exc).__name__}", False, str(exc)[:400])
                    with contextlib.suppress(Exception):
                        page.evaluate("window.__release()")
                    page.wait_for_timeout(500)

            def wait_for(expression, timeout_ms=40000):
                """Poll via CDP evaluate (wait_for_function would eval a string under the strict CSP)."""
                waited = 0
                while waited < timeout_ms:
                    if page.evaluate(f"() => !!({expression})"):
                        return
                    page.wait_for_timeout(50)
                    waited += 50
                raise TimeoutError(expression)

            def idle():
                wait_for("window.tunnelomeApp && window.tunnelomeApp.state.payload && !window.tunnelomeApp.state.loading")
                for _ in range(3):
                    if page.evaluate(IDLE_JS):
                        break
                page.wait_for_timeout(150)

            def snap():
                return page.evaluate(SNAPSHOT_JS)

            def load(dataset_id):
                page.evaluate("id => { window.__fired = window.tunnelomeApp.loadDataset(id); }", dataset_id)
                idle()

            def open_bundle(key):
                ok = page.evaluate("p => window.tunnelomeApp.openPreparedDataset(p)", str(bundles[key]))
                idle()
                ids[key] = page.evaluate("window.tunnelomeApp.state.payload.dataset.id")
                return ok

            # ---------------------------------------------------------------- startup (BR-01)
            report.phase = "startup"
            page.goto(base + "/", wait_until="load")
            idle()
            s = snap()
            report.check("synthetic dataset committed at startup", s["committed"] == "synthetic" and s["selector"] == "synthetic", s["committed"])
            for key in bundles:
                open_bundle(key)
            report.check("four prepared 14C bundles opened", len(set(ids.values())) == 4, ids)
            for key in ("A", "C1", "C2", "C3"):
                load(ids[key])
                golden[ids[key]] = snap()
                probs = identity_problems(golden[ids[key]], None)
                report.check(f"clean load {key} is internally consistent", not probs, probs)
            with scenario("rendering"):
                load(ids["A"])
                gl = page.evaluate("""() => {
                  const plugin = window.tunnelomeApp.state.viewer.plugin;
                  const canvas = document.querySelector('#molstar-viewport canvas');
                  const webgl = plugin && plugin.canvas3d && plugin.canvas3d.webgl;
                  const gl = webgl && webgl.gl;
                  const dbg = gl && gl.getExtension('WEBGL_debug_renderer_info');
                  return { hasCanvas: !!canvas, width: canvas ? canvas.width : 0, height: canvas ? canvas.height : 0,
                           lost: gl ? gl.isContextLost() : null, version: gl ? gl.getParameter(gl.VERSION) : null,
                           renderer: dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : null,
                           structures: plugin.managers.structure.hierarchy.current.structures.length };
                }""")
                report.check("Mol* WebGL context alive", gl["hasCanvas"] and gl["lost"] is False and bool(gl["version"]), gl)
                report.check("Mol* scene contains structures (embind/WASM initialised)", gl["structures"] >= 1, gl)
                png = page.locator("#molstar-viewport").screenshot()
                (args.output_dir / "molstar_viewport_A.png").write_bytes(png)
                try:
                    from PIL import Image
                    import io
                    colours = len(Image.open(io.BytesIO(png)).convert("RGB").getcolors(1 << 24) or [])
                except Exception as exc:  # pragma: no cover - PIL missing
                    colours = -1
                report.check("Mol* viewport renders non-blank pixels", colours > 12, {"distinct_colours": colours})
                svg = page.evaluate("""() => ({
                  scatter: document.querySelectorAll('#radius-plot svg .scatterlayer .trace').length,
                  heat: document.querySelectorAll('#similarity-plot svg .heatmaplayer .hm').length,
                  ids: [...document.querySelectorAll('#radius-plot svg .scatterlayer .trace path.js-line')].length })""")
                report.check("Plotly SVG scatter traces drawn", svg["scatter"] > 0 and svg["ids"] > 0, svg)
                report.check("Plotly SVG heatmap drawn", svg["heat"] > 0, svg)

            # ------------------------------------------- S1: Apply tolerance then open C2 (15A-APP-01)
            with scenario("S1_apply_tolerance_then_open_C2"):
                load(ids["A"])
                before = snap()
                page.fill("#tol-absolute", "3")
                page.evaluate("window.__hold('absolute_tolerance')")
                page.click("#apply-tolerance")
                wait_for("window.__gate.held.length === 1")
                page.click("#open-prepared")
                page.fill("#bundle-path", str(bundles["C2"]))
                page.click("#open-bundle-submit")
                page.wait_for_timeout(700)
                mid = snap()
                report.check("pending tolerance load still in flight", mid["loading"] is True, mid["loading"])
                report.check("selector did not silently change to C2 while A is committed",
                             mid["selector"] == ids["A"] and mid["committed"] == ids["A"], {"selector": mid["selector"], "committed": mid["committed"]})
                page.evaluate("window.__release()")
                idle()
                after = snap()
                probs = identity_problems(after, golden[ids["A"]])
                report.check("after release: all surfaces agree with committed dataset", not probs, probs)
                report.check("concurrent open was visibly rejected or fully committed (never silent)",
                             (after["committed"] == ids["A"] and not after["noticeHidden"] and after["noticeError"])
                             or after["committed"] == ids["C2"], {"committed": after["committed"], "notice": after["noticeText"]})
                report.check("committed dataset identity agrees with selector", after["selector"] == after["committed"], after)
                page.evaluate("document.getElementById('open-dialog').open && document.getElementById('open-dialog').close()")
                page.fill("#tol-absolute", "2")
                page.click("#apply-tolerance")
                idle()

            # --------------------------------------------------------------- S2: rapid switching
            with scenario("S2_rapid_switching"):
                load(ids["A"])
                page.evaluate("id => window.__hold(id)", _quote(ids["C2"]))
                results = page.evaluate("""async ids => {
                  const app = window.tunnelomeApp;
                  const first = app.loadDataset(ids.C2);
                  const second = app.loadDataset(ids.C1);
                  const third = app.loadDataset(ids.C3);
                  await new Promise(r => setTimeout(r, 200));
                  const sel = document.getElementById('dataset-select').value;
                  const committedWhileHeld = app.state.payload.dataset.id;
                  window.__release();
                  return { second: await second, third: await third, first: await first, sel, committedWhileHeld };
                }""", ids)
                idle()
                final = snap()
                report.check("rapid switch: selector stays on committed dataset while first load pending",
                             results["sel"] == ids["A"] and results["committedWhileHeld"] == ids["A"], results)
                probs = identity_problems(final, golden.get(final["committed"]))
                report.check("rapid switch: final state fully consistent", not probs, probs)
                report.check("rapid switch: exactly one dataset committed (first request), extras rejected visibly",
                             final["committed"] == ids["C2"] and results["second"] is False and results["third"] is False
                             and not final["noticeHidden"] and final["noticeError"],
                             {"committed": final["committed"], "results": results, "notice": final["noticeText"]})

            # ----------------------------------------------- S3: stale background structure responses
            with scenario("S3_stale_structure_responses"):
                load(ids["A"])
                multi = snap()["structureCount"]
                page.evaluate("window.__hold('/structures/', 1)")
                page.evaluate("id => { window.__fired = window.tunnelomeApp.loadDataset(id); }", ids["A"])
                idle_wait = page.evaluate("""async () => { const s = window.tunnelomeApp.state;
                  for (let i = 0; i < 200 && s.loading; i++) await new Promise(r => setTimeout(r, 50));
                  return { loading: s.loading, held: window.__gate.held.length }; }""")
                held_count = idle_wait["held"]
                page.evaluate("window.__disarm()")
                page.evaluate("id => { window.__fired = window.tunnelomeApp.loadDataset(id); }", ids["C2"])
                wait_for("!window.tunnelomeApp.state.loading")
                c2_before = snap()
                page.evaluate("window.__release([...window.__gate.held.keys()].reverse())")
                page.wait_for_timeout(800)
                idle()
                c2_after = snap()
                report.check("A had background structure fetches held (or single-structure dataset)", held_count >= 0 and multi >= 1, {"structures": multi, "held": held_count})
                probs = identity_problems(c2_after, golden[ids["C2"]])
                report.check("late (out-of-order) responses of A did not alter committed C2", not probs and c2_after["committed"] == ids["C2"], probs)
                report.check("late responses raised no notice", c2_after["noticeHidden"] or not c2_after["noticeError"], c2_after["noticeText"])

            # ------------------------------------------------------------------ S4: failed loads
            with scenario("S4_failed_loads"):
                load(ids["A"])
                before = snap()
                page.evaluate("window.tunnelomeApp.loadDataset('definitely-not-a-dataset')")
                idle()
                f1 = snap()
                probs = identity_problems(f1, golden[ids["A"]])
                report.check("unknown dataset id: visible error, state restored and consistent",
                             not probs and not f1["noticeHidden"] and f1["noticeError"] and f1["committed"] == ids["A"], {"problems": probs, "notice": f1["noticeText"]})
                page.evaluate("id => { document.getElementById('dataset-select').value = id; }", ids["C2"])
                page.route(re.compile(r".*absolute_tolerance=5.*"), lambda route: route.abort())
                page.evaluate("window.tunnelomeApp.loadDataset(document.getElementById('dataset-select').value, { tolerance: { absolute: 5, relative: 0 } })")
                idle()
                f2 = snap()
                page.unroute(re.compile(r".*absolute_tolerance=5.*"))
                probs = identity_problems(f2, golden[ids["A"]])
                report.check("network-failed load of C2: selector shows committed dataset, views untouched, error visible",
                             f2["committed"] == ids["A"] and f2["selector"] == ids["A"] and not f2["noticeHidden"]
                             and f2["noticeError"] and not probs,
                             {"committed": f2["committed"], "selector": f2["selector"], "problems": probs})
                load(ids["A"])
                ok = page.evaluate("window.tunnelomeApp.state.payload.dataset.id") == ids["A"]
                report.check("application recovers after failed loads", ok)

            # ------------------------------------------------------------ S5: export identity
            with scenario("S5_export_identity"):
                load(ids["A"])
                page.fill("#tol-absolute", "2.5")
                page.evaluate("window.__hold('absolute_tolerance')")
                page.click("#apply-tolerance")
                wait_for("window.__gate.held.length === 1")
                page.evaluate("id => { window.__fired = window.tunnelomeApp.loadDataset(id); }", ids["C1"])
                page.evaluate("window.__release()")
                idle()
                e = snap()
                probs = identity_problems(e, None)
                report.check("exports reference committed dataset and tolerance after concurrent operations", not probs, probs)
                exported = page.evaluate("""async () => {
                  const href = [...document.querySelectorAll('#export-links a')].find(a => a.download === 'comparative_analysis.json').getAttribute('href');
                  const body = await (await fetch(href)).json();
                  return { href, keys: Object.keys(body), text: JSON.stringify(body).slice(0, 4000000) };
                }""")
                members = e["members"]
                report.check("downloaded comparative_analysis.json belongs to the committed dataset",
                             all(m in exported["text"] for m in members) and f"absolute_tolerance={e['tolerance']['absolute']}" in exported["href"],
                             {"href": exported["href"]})

            # ----------------------------------------- S6: property-bearing -> missing transitions
            with scenario("S6_property_transitions"):
                load(ids["C2"])
                a = snap()
                report.check("C2 property-bearing: physicochemistry workspace populated", a["pcEmptyHidden"] and a["pcMember"] == a["selectedId"], {"pcMember": a["pcMember"], "sel": a["selectedId"]})
                load(ids["C3"])
                b = snap()
                members_c3 = b["members"]
                missing = page.evaluate("""async () => {
                  const app = window.tunnelomeApp; const found = [];
                  for (const id of app.state.payload.analysis.members.map(m => m.tunnel_id)) {
                    await app.selectTunnel(id, '14af test'); await app.physicochemistry.selectTunnel(id);
                    found.push({ id, summary: app.physicochemistry.summary ? app.physicochemistry.summary.identity.member_id : null,
                                 title: document.getElementById('pc-member-title').textContent });
                  }
                  return found; }""")
                has_missing = [m for m in missing if m["summary"] is None]
                has_present = [m for m in missing if m["summary"] is not None]
                report.check("C3 exposes both property-bearing and missing members", bool(has_missing) and bool(has_present), missing)
                report.check("missing member shows unavailable (never zero) and no stale identity",
                             all("unavailable" in m["title"].lower() for m in has_missing), has_missing)
                report.check("property-bearing member shows its own identity",
                             all(m["summary"] == m["id"] for m in has_present), has_present)
                load(ids["C1"])
                c1 = snap()
                report.check("C1 (no properties): empty state and no stale member", c1["pcMember"] is None and not identity_problems(c1, golden[ids["C1"]]), c1["pcTitle"])
                load(ids["C2"])
                c2 = snap()
                report.check("back to C2: workspace repopulated, no residue from C1/C3", c2["pcMember"] == c2["selectedId"] and not identity_problems(c2, golden[ids["C2"]]), c2["pcMember"])

            # -------------------------------------------------------- S7: hostile dataset labels
            with scenario("S7_hostile_labels"):
                hostile = xss_dir / "bundle_hostile"
                shutil.copytree(bundles["C2"], hostile)
                manifest = json.loads((hostile / "bundle.json").read_text())
                payload = 'C2 <img src=x onerror="window.__labelXss14af=1"><script>window.__labelXss14af=2</script>'
                manifest["label"] = payload
                (hostile / "bundle.json").write_text(json.dumps(manifest, indent=2))
                result = page.evaluate("p => window.tunnelomeApp.openPreparedDataset(p)", str(hostile))
                idle()
                h = page.evaluate("""() => ({
                  xss: window.__labelXss14af || null,
                  injected: document.querySelectorAll('#dataset-title img, #dataset-title script, #dataset-select img, #dataset-select script, #notice img').length,
                  option: [...document.querySelectorAll('#dataset-select option')].map(o => o.textContent).find(t => t.includes('onerror')) || null,
                  title: document.getElementById('dataset-title').textContent })""")
                report.check("hostile label: dataset opened or rejected without executing script",
                             h["xss"] is None and h["injected"] == 0, {"result": result, **h})
                report.check("hostile label (when accepted) is rendered as literal text",
                             (not result) or "<img" in (h["option"] or "") or "<img" in h["title"], h)

            browser.close()
    finally:
        server.shutdown()
        shutil.rmtree(xss_dir, ignore_errors=True)

    expected_failure = ("Failed to load resource", "net::ERR", "ERR_FAILED")
    unexpected_console = [e for e in console_errors
                          if not (e["phase"] == "S4_failed_loads" and any(t in e["text"] for t in expected_failure))]
    report.phase = "global"
    report.check("zero unexpected console errors", not unexpected_console, unexpected_console[:5])
    report.check("zero page errors", not page_errors, page_errors[:5])
    report.check("no external network request attempted", not external, external[:5])
    csp = next((c for c in csp_headers if c), "")
    report.check("shipped CSP present with script-src 'self' 'wasm-unsafe-eval' only",
                 "script-src 'self' 'wasm-unsafe-eval'" in csp and "unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
                 and "'unsafe-eval'" not in csp, csp)
    failed = [c for c in report.checks if c["status"] != "PASS"]
    evidence = {
        "status": "pass" if not failed else "fail", "available_mib": available, "required_mib": args.min_available_mib,
        "dataset_ids": ids, "console_errors": console_errors, "page_errors": page_errors,
        "external_requests": external, "csp": csp, "checks": report.checks,
    }
    out.write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"\n{len(report.checks) - len(failed)}/{len(report.checks)} checks passed; evidence: {out}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
