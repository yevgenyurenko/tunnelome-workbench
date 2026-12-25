"""Task 14A-V real-Chromium acceptance and measurement script (additive to browser_concurrency_14af.py).

Covers: offline startup timing, Mol* scene + WebGL/WASM, genuine canonical-five CYP3A4 (optional, needs the
authorised Task 06 folder), dataset switching and tolerance recomputation timings (3 repetitions + median),
physicochemistry panel timing, export timing, peak process memory, screenshots, and the targeted 14A-V
post-commit failure scenarios (injected in the page; the shipped CSP and security checks are never weakened).

    python tests/browser_acceptance_14av.py --demo-root <14C root> --task06-root <extracted Task 06 package> \
        --output-dir <dir> [--executable-path /usr/bin/google-chrome]
Exit 0 = every check passed, 1 = a check failed, 2 = blocked by the memory gate.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import platform
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote

import psutil
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from browser_concurrency_14af import IDLE_JS, SNAPSHOT_JS, Report, available_mib, identity_problems  # noqa: E402
from tunnelome_gui.server import create_server  # noqa: E402

ENV_JS = """() => { const c = document.createElement('canvas'); const gl = c.getContext('webgl2') || c.getContext('webgl');
  const d = gl && gl.getExtension('WEBGL_debug_renderer_info');
  return { userAgent: navigator.userAgent, webgl: gl ? gl.getParameter(gl.VERSION) : null,
           renderer: d ? gl.getParameter(d.UNMASKED_RENDERER_WEBGL) : null, vendor: d ? gl.getParameter(d.UNMASKED_VENDOR_WEBGL) : null,
           wasm: typeof WebAssembly === 'object', cores: navigator.hardwareConcurrency, deviceMemory: navigator.deviceMemory || null }; }"""
SCENE_JS = """() => { const s = window.tunnelomeApp.state, v = s.viewer, plugin = v.plugin;
  const kinds = {}; (v.records || []).forEach(r => { kinds[r.kind] = (kinds[r.kind] || 0) + 1; });
  const gl = plugin && plugin.canvas3d && plugin.canvas3d.webgl && plugin.canvas3d.webgl.gl;
  return { structures: plugin.managers.structure.hierarchy.current.structures.length, kinds,
           manifest: v.sceneManifest.length, glLost: gl ? gl.isContextLost() : null,
           unavailableShown: !document.getElementById('viewer-unavailable').hidden }; }"""
TIMED_LOAD_JS = """async ({id, options}) => { const app = window.tunnelomeApp, s = app.state;
  const t0 = performance.now(); const ok = await app.loadDataset(id, options || {}); const t1 = performance.now();
  await s.plotQueue; const t2 = performance.now();
  try { await Promise.race([Promise.resolve(s.viewer.proteinsReady), new Promise(r => setTimeout(r, 60000))]); } catch (e) {}
  const t3 = performance.now();
  return { ok, load_ms: t1 - t0, plots_settled_ms: t2 - t0, background_structures_ms: t3 - t0 }; }"""
FIRST_PC_MEMBER_JS = """() => { const s = window.tunnelomeApp.state; const d = s.payload.physicochemistry;
  return d && d.available ? Object.keys(d.members)[0] : null; }"""


def med(values):
    return round(statistics.median(values), 1) if values else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo-root", type=Path, required=True)
    ap.add_argument("--task06-root", type=Path)
    ap.add_argument("--output-dir", type=Path, required=True)
    ap.add_argument("--executable-path")
    ap.add_argument("--min-available-mib", type=int, default=4096)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--genuine-bundle", action="append", default=[], metavar="LABEL=PATH[:TUNNELS[:CHAIN_B]]",
                    help="prepared genuine bundle to exercise in the browser (e.g. 7KVH=C:\\\\bundles\\\\cyp3a4_7kvh_all24_verified:24:14); "
                         "optional expected tunnel count and expected chain-B tunnel count; repeatable")
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()
    out_dir = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    shots = out_dir / "screenshots"
    shots.mkdir(exist_ok=True)
    avail = available_mib()
    result = {"task": "14A-V", "status": "blocked", "available_mib_before": avail, "required_mib": args.min_available_mib}
    out = out_dir / "browser_acceptance_14av.json"
    if avail < args.min_available_mib:
        out.write_text(json.dumps(result, indent=2) + "\n")
        print(f"BROWSER BLOCKED: {avail} MiB available < {args.min_available_mib}")
        return 2

    bundles = {"A": args.demo_root / "demo_a_geometry" / "bundle",
               "B": args.demo_root / "demo_b_physicochemistry" / "bundle",
               "C1": args.demo_root / "demo_c_quality_control" / "bundle_c1_association",
               "C2": args.demo_root / "demo_c_quality_control" / "bundle_c2_missing_values",
               "C3": args.demo_root / "demo_c_quality_control" / "bundle_c3_partial_record"}
    report = Report()
    server = create_server(port=0, repo_root=ROOT, external_root=args.task06_root)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    console_errors, page_errors, external, expected_console = [], [], [], []
    perf: dict = {}
    ids: dict[str, str] = {}
    proc = psutil.Process()
    peak = {"server_rss_mib": 0.0, "browser_tree_rss_mib": 0.0, "samples": 0}
    stop = threading.Event()
    browser_pid = {"pid": None}

    def sampler():
        while not stop.is_set():
            try:
                peak["server_rss_mib"] = max(peak["server_rss_mib"], proc.memory_info().rss / 2**20)
                if browser_pid["pid"]:
                    root = psutil.Process(browser_pid["pid"])
                    total = root.memory_info().rss + sum(c.memory_info().rss for c in root.children(recursive=True))
                    peak["browser_tree_rss_mib"] = max(peak["browser_tree_rss_mib"], total / 2**20)
                peak["samples"] += 1
            except psutil.Error:
                pass
            stop.wait(0.25)

    threading.Thread(target=sampler, daemon=True).start()
    expect_errors = {"on": False}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path=args.executable_path, headless=not args.headed,
                args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--no-sandbox"])
            result["browser_version"] = browser.version
            with contextlib.suppress(Exception):
                import subprocess
                pids = subprocess.check_output(["pgrep", "-f", "--newest", "chrome"], text=True).split()
                browser_pid["pid"] = None
                for p in psutil.process_iter(["pid", "name", "cmdline"]):
                    if "chrome" in (p.info["name"] or "") and "--type=" not in " ".join(p.info["cmdline"] or []):
                        browser_pid["pid"] = p.info["pid"]
                        break

            def new_context():
                ctx = browser.new_context(viewport={"width": 1600, "height": 1000})

                def gate(route):
                    u = route.request.url
                    if u.startswith(base) or u.startswith(("data:", "blob:")):
                        route.continue_()
                    else:
                        external.append(u)
                        route.abort()
                ctx.route("**/*", gate)
                return ctx

            def attach(page):
                page.on("console", lambda m: (expected_console if expect_errors["on"] else console_errors).append(
                    {"phase": report.phase, "text": m.text, "url": m.location.get("url")}) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append({"phase": report.phase, "text": str(e)}))

            def wait_for(page, expression, timeout_ms=60000):
                waited = 0
                while waited < timeout_ms:
                    if page.evaluate(f"() => !!({expression})"):
                        return
                    page.wait_for_timeout(50)
                    waited += 50
                raise TimeoutError(expression)

            def idle(page):
                wait_for(page, "window.tunnelomeApp && window.tunnelomeApp.state.payload && !window.tunnelomeApp.state.loading")
                for _ in range(3):
                    if page.evaluate(IDLE_JS):
                        break
                page.wait_for_timeout(150)

            # ------------------------------------------------ A. cold offline startup x repeats
            report.phase = "startup"
            starts = []
            for i in range(args.repeats):
                ctx = new_context()
                page = ctx.new_page()
                attach(page)
                t0 = time.perf_counter()
                page.goto(base + "/", wait_until="load")
                wait_for(page, "window.tunnelomeApp && window.tunnelomeApp.state.payload && !window.tunnelomeApp.state.loading")
                idle(page)
                starts.append(round((time.perf_counter() - t0) * 1000, 1))
                if i < args.repeats - 1:
                    ctx.close()
            perf["startup_to_first_dataset_ms"] = {"runs": starts, "median": med(starts)}
            report.check("offline startup commits the synthetic dataset (3 cold contexts)", all(s > 0 for s in starts), starts)
            env = page.evaluate(ENV_JS)
            result["environment_browser"] = env
            report.check("WebGL and WebAssembly available", bool(env["webgl"]) and env["wasm"], env)

            def snap():
                return page.evaluate(SNAPSHOT_JS)

            def open_bundle(key):
                ok = page.evaluate("p => window.tunnelomeApp.openPreparedDataset(p)", str(bundles[key]))
                idle(page)
                ids[key] = page.evaluate("window.tunnelomeApp.state.payload.dataset.id")
                return ok

            def timed_load(dataset_id, options=None):
                r = page.evaluate(TIMED_LOAD_JS, {"id": dataset_id, "options": options})
                idle(page)
                return r

            def shot(name, selector=None):
                path = shots / f"{name}.png"
                (page.locator(selector).screenshot(path=str(path)) if selector else page.screenshot(path=str(path)))
                return path.name

            # ------------------------------------------------ B. synthetic scene, rendering, screenshots
            report.phase = "synthetic_scene"
            sc = page.evaluate(SCENE_JS)
            report.check("Mol* scene has structures and WebGL context alive", sc["structures"] >= 1 and sc["glLost"] is False, sc)
            kinds = sc["kinds"]
            report.check("tunnel centerlines and bottleneck markers registered for every member",
                         kinds.get("centerline", 0) == sc["manifest"] == kinds.get("marker", 0) and sc["manifest"] > 0, sc)
            svg = page.evaluate("""() => ({ lines: document.querySelectorAll('#radius-plot svg .scatterlayer .trace path.js-line').length,
                                             heat: document.querySelectorAll('#similarity-plot svg .heatmaplayer .hm').length })""")
            report.check("Plotly SVG charts drawn", svg["lines"] > 0 and svg["heat"] > 0, svg)
            shot("01_synthetic_full_page")
            shot("02_synthetic_molstar_viewport", "#molstar-viewport")

            # ------------------------------------------------ C. prepared bundles opened
            report.phase = "open_bundles"
            for key in bundles:
                open_bundle(key)
            report.check("five prepared 14C bundles opened", len(set(ids.values())) == 5, ids)

            # ------------------------------------------------ D. genuine canonical-five CYP3A4 in real Chrome
            report.phase = "genuine_cyp3a4"
            cat = page.evaluate("() => window.tunnelomeApp.state.catalog.datasets.map(d => [d.id, d.available])")
            genuine = dict(cat).get("cyp3a4")
            if genuine:
                r = timed_load("cyp3a4")
                s = snap()
                probs = identity_problems(s, None)
                report.check("genuine CYP3A4 loads; every surface agrees with the committed dataset", r["ok"] and not probs, probs or r)
                report.check("genuine CYP3A4 has the five canonical tunnels", sorted(s["members"]) == sorted(
                    f"{p}_A_01_tunnel_1" for p in ("1tqn", "1w0e", "3tjs", "4d75", "6da5")), s["members"])
                sc = page.evaluate(SCENE_JS)
                report.check("genuine scene: 5 centerlines + 5 bottleneck markers + structures", sc["kinds"].get("centerline") == 5 and sc["kinds"].get("marker") == 5 and sc["structures"] >= 1, sc)
                page.evaluate("id => window.tunnelomeApp.selectTunnel(id, 'acceptance')", "6da5_A_01_tunnel_1")
                idle(page)
                s2 = snap()
                report.check("selecting 6da5 updates table/selection state consistently", s2["selectedId"] == "6da5_A_01_tunnel_1" and s2["noticeHidden"], s2["selectedId"])
                shot("10_genuine_cyp3a4_full_page")
                shot("11_genuine_cyp3a4_molstar_viewport", "#molstar-viewport")
                shot("12_genuine_cyp3a4_plots", ".analytics")
            else:
                report.check("genuine CYP3A4 dataset available (needs --task06-root)", False, "NOT RUN: --task06-root absent")

            # ------------------------------------------------ D2. operator-supplied genuine bundles (7KVH, GPCR, ...)
            report.phase = "genuine_bundles"
            genuine_results = {}
            for spec in args.genuine_bundle:
                label, _, rest = spec.partition("=")
                parts = rest.split(":")
                nums = []
                while len(parts) > 1 and parts[-1].isdigit() and len(nums) < 2:
                    nums.insert(0, int(parts.pop()))
                path = ":".join(parts)
                exp_tunnels = nums[0] if nums else None
                exp_chain_b = nums[1] if len(nums) > 1 else None
                ok = page.evaluate("p => window.tunnelomeApp.openPreparedDataset(p)", path)
                idle(page)
                gid = page.evaluate("window.tunnelomeApp.state.payload.dataset.id")
                report.check(f"{label}: prepared genuine bundle opens", bool(ok), path)
                runs = []
                for _ in range(args.repeats):
                    timed_load(ids["A"])
                    runs.append(timed_load(gid))
                s = snap()
                members = page.evaluate("() => window.tunnelomeApp.state.payload.analysis.members.map(m => [m.member_id, m.mole_structure_chain_id, m.chain_id])")
                chain_b = [m for m in members if m[1] == "B"]
                report.check(f"{label}: every surface agrees with the committed dataset after {args.repeats} loads", not identity_problems(s, None) and all(r["ok"] for r in runs), identity_problems(s, None))
                if exp_tunnels is not None:
                    report.check(f"{label}: tunnel count equals the documented {exp_tunnels}", len(members) == exp_tunnels, len(members))
                if exp_chain_b is not None:
                    report.check(f"{label}: chain-B subset equals the documented {exp_chain_b}", len(chain_b) == exp_chain_b, len(chain_b))
                sc = page.evaluate(SCENE_JS)
                report.check(f"{label}: scene has one centerline and one bottleneck marker per tunnel", sc["kinds"].get("centerline") == len(members) == sc["kinds"].get("marker"), sc)
                entry = {"tunnels": len(members), "chain_B": len(chain_b), "load_runs_ms": [round(r["load_ms"], 1) for r in runs],
                         "load_median_ms": med([r["load_ms"] for r in runs]), "background_structures_median_ms": med([r["background_structures_ms"] for r in runs])}
                pc_member = page.evaluate(FIRST_PC_MEMBER_JS)
                if pc_member:
                    ms = []
                    for _ in range(args.repeats):
                        page.evaluate("() => { const pc = window.tunnelomeApp.physicochemistry; pc.cache.clear(); pc.summaryCache.clear(); }")
                        ms.append(page.evaluate("async id => { const t0 = performance.now(); await window.tunnelomeApp.selectTunnel(id, 'acceptance'); return performance.now() - t0; }", pc_member))
                    idle(page)
                    entry["physicochemistry_panel_cold_ms"] = [round(x, 1) for x in ms]
                    entry["physicochemistry_panel_median_ms"] = med(ms)
                shot(f"40_genuine_{label}_full_page")
                genuine_results[label] = entry
            perf["genuine_bundles"] = genuine_results

            # ------------------------------------------------ E. dataset switching timings (cold + warm x repeats)
            report.phase = "dataset_switching"
            order = ["A", "B", "C1", "C2", "C3"]
            switch = {}
            for key in order + (["cyp3a4"] if genuine else []):
                did = ids.get(key, key)
                runs = []
                for _ in range(args.repeats):
                    other = ids["A"] if did != ids["A"] else ids["B"]
                    timed_load(other)
                    runs.append(timed_load(did))
                s = snap()
                probs = identity_problems(s, None)
                switch[key] = {"runs_ms": [round(x["load_ms"], 1) for x in runs],
                               "median_ms": med([x["load_ms"] for x in runs]),
                               "plots_settled_median_ms": med([x["plots_settled_ms"] for x in runs]),
                               "background_structures_median_ms": med([x["background_structures_ms"] for x in runs]),
                               "tunnels": len(s["members"]), "structures": s["structureCount"]}
                report.check(f"switch to {key} x{args.repeats}: consistent after every repetition", not probs and all(x["ok"] for x in runs), probs)
            perf["dataset_switch"] = switch

            # ------------------------------------------------ F. tolerance changes
            report.phase = "tolerance"
            tol_runs = []
            timed_load(ids["A"])
            for i in range(args.repeats):
                absolute = 3 if i % 2 == 0 else 2
                tol_runs.append(timed_load(ids["A"], {"tolerance": {"absolute": absolute, "relative": 0}, "keepSelection": True, "preserveFilters": True}))
                s = snap()
                report.check(f"tolerance {absolute} A applied: inputs, state and exports agree",
                             s["tolerance"]["absolute"] == absolute and all(f"absolute_tolerance={absolute}" in h for h in s["exportHrefs"])
                             and not identity_problems(s, None), s["tolerance"])
            perf["tolerance_recompute"] = {"runs_ms": [round(x["load_ms"], 1) for x in tol_runs], "median_ms": med([x["load_ms"] for x in tol_runs])}
            timed_load(ids["A"], {"tolerance": {"absolute": 2, "relative": 0}, "keepSelection": True, "preserveFilters": True})

            # ------------------------------------------------ G. physicochemistry panel, selection sync, timing
            report.phase = "physicochemistry"
            timed_load(ids["B"])
            member = page.evaluate(FIRST_PC_MEMBER_JS)
            report.check("dataset B declares physicochemistry members", bool(member), member)
            pc_runs = []
            for _ in range(args.repeats):
                page.evaluate("() => { const pc = window.tunnelomeApp.physicochemistry; pc.cache.clear(); pc.summaryCache.clear(); }")
                ms = page.evaluate("""async id => { const t0 = performance.now(); await window.tunnelomeApp.selectTunnel(id, 'acceptance'); return performance.now() - t0; }""", member)
                pc_runs.append(ms)
            idle(page)
            pcs = page.evaluate("""() => { const a = window.tunnelomeApp, pc = a.physicochemistry; return { selected: a.state.selectedId,
               pcMember: pc.summary && pc.summary.identity ? pc.summary.identity.member_id : null, layers: pc.layers ? pc.layers.layers.length : 0,
               title: document.getElementById('pc-member-title').textContent }; }""")
            report.check("physicochemistry panel synchronised with the selected tunnel", pcs["pcMember"] == pcs["selected"] == member and pcs["layers"] > 0, pcs)
            perf["physicochemistry_panel_cold_ms"] = {"runs": [round(x, 1) for x in pc_runs], "median": med(pc_runs)}
            shot("20_physicochemistry_B_full_page")
            shot("21_physicochemistry_B_panel", "#pc-workspace")
            # property present -> missing -> present
            timed_load(ids["C3"])
            tid = page.evaluate("() => { const d = window.tunnelomeApp.state.payload.physicochemistry; const all = window.tunnelomeApp.state.payload.analysis.members.map(m => m.tunnel_id); return { with: Object.keys(d.members), all }; }")
            missing = [t for t in tid["all"] if t not in tid["with"]]
            if tid["with"] and missing:
                page.evaluate("id => window.tunnelomeApp.selectTunnel(id, 'acceptance')", tid["with"][0]); idle(page)
                a = page.evaluate("document.getElementById('pc-member-title').textContent")
                page.evaluate("id => window.tunnelomeApp.selectTunnel(id, 'acceptance')", missing[0]); idle(page)
                b = page.evaluate("() => ({ t: document.getElementById('pc-member-title').textContent, summary: !!window.tunnelomeApp.physicochemistry.summary })")
                shot("22_physicochemistry_C3_property_missing_panel", "#pc-workspace")
                page.evaluate("id => window.tunnelomeApp.selectTunnel(id, 'acceptance')", tid["with"][0]); idle(page)
                c = page.evaluate("() => window.tunnelomeApp.physicochemistry.summary && window.tunnelomeApp.physicochemistry.summary.identity.member_id")
                report.check("property-present -> property-missing -> property-present transition (missing shown unavailable, no stale values)",
                             "unavailable" in b["t"].lower() and not b["summary"] and c == tid["with"][0], {"present": a, "missing": b, "back": c})
            else:
                report.check("C3 has both property-bearing and missing members", False, tid)

            # ------------------------------------------------ H. export timing and byte identity
            report.phase = "exports"
            timed_load(ids["A"])
            export_runs = []
            for _ in range(args.repeats):
                r = page.evaluate("""async id => { const t0 = performance.now(); const resp = await fetch('/api/datasets/' + encodeURIComponent(id) + '/exports/comparative_analysis.json?absolute_tolerance=2&relative_tolerance=0', {cache: 'no-store'});
                  const buf = new Uint8Array(await resp.arrayBuffer()); const dig = await crypto.subtle.digest('SHA-256', buf);
                  return { ms: performance.now() - t0, bytes: buf.length, sha: [...new Uint8Array(dig)].map(b => b.toString(16).padStart(2, '0')).join('') }; }""", ids["A"])
                export_runs.append(r)
            report.check("export bytes identical across repetitions", len({r["sha"] for r in export_runs}) == 1, [r["sha"][:12] for r in export_runs])
            perf["export_comparative_json"] = {"runs_ms": [round(r["ms"], 1) for r in export_runs], "median_ms": med([r["ms"] for r in export_runs]), "bytes": export_runs[0]["bytes"]}

            # ------------------------------------------------ I. targeted 14A-V post-commit failure scenarios (real Mol*)
            report.phase = "post_commit_failure"
            timed_load(ids["A"])
            before_scene = page.evaluate(SCENE_JS)
            page.evaluate("""() => { const v = window.tunnelomeApp.state.viewer, orig = v.load.bind(v);
               v.load = async () => { v.load = orig; throw new Error('injected Mol* load failure (14A-V fault injection)'); }; }""")
            page.evaluate("p => { document.getElementById('open-dialog').showModal(); document.getElementById('bundle-path').value = p; }", str(bundles["C2"]))
            page.click("#open-bundle-submit")
            wait_for(page, "!window.tunnelomeApp.state.loading && document.getElementById('open-bundle-status').textContent.length > 0")
            page.wait_for_timeout(400)
            st = page.evaluate("""() => { const a = window.tunnelomeApp, s = a.state, $ = id => document.getElementById(id);
              const g = SCENE_PLACEHOLDER; return { status: $('open-bundle-status').textContent, committed: s.payload.dataset.id, selector: $('dataset-select').value,
                degraded: s.degraded, attr: $('workspace').getAttribute('data-degraded-stage'), plotsData: !!$('radius-plot').data, plotText: $('radius-plot').textContent.slice(0, 160),
                pc: $('pc-member-title').textContent, notice: $('notice-title').textContent, exportHrefs: [...document.querySelectorAll('#export-links a')].map(x => x.getAttribute('href')) }; }""".replace("SCENE_PLACEHOLDER", "null"))
            sc_after = page.evaluate(SCENE_JS)
            report.check("real Chrome: status says the NEW dataset is active (not 'previous dataset is unchanged')",
                         "now the active dataset" in st["status"] and "previous dataset is unchanged" not in st["status"], st["status"])
            report.check("real Chrome: selector, committed dataset and exports all name the new dataset",
                         st["committed"] == st["selector"] and st["committed"] != ids["A"] and all(f"/api/datasets/{quote(st['committed'], safe='')}/exports/" in h for h in st["exportHrefs"]), st)
            report.check("real Chrome: old Mol* scene removed and marked unavailable",
                         before_scene["structures"] >= 1 and sc_after["structures"] == 0 and sc_after["unavailableShown"], {"before": before_scene, "after": sc_after})
            report.check("real Chrome: stale plots cleared and labelled; degraded marker set",
                         (not st["plotsData"]) and "unavailable" in st["plotText"].lower() and st["attr"] == "3D scene" and "unavailable" in st["pc"].lower(), st)
            shot("30_post_commit_failure_degraded_full_page")
            page.evaluate("document.getElementById('open-dialog').open && document.getElementById('open-dialog').close()")
            # blocked export of the previous dataset's link identity
            blocked = page.evaluate("""() => { const link = document.querySelector('#export-links a'); link.dataset.datasetId = 'other'; let prevented = false;
               link.addEventListener('click', e => { prevented = e.defaultPrevented; }, { once: false }); const ev = new MouseEvent('click', { bubbles: true, cancelable: true });
               document.getElementById('export-links').dispatchEvent(new MouseEvent('click', {bubbles: true})); link.dispatchEvent(ev); return ev.defaultPrevented; }""")
            report.check("real Chrome: export link with a mismatched dataset identity is blocked", blocked is True, blocked)
            ok = page.evaluate("id => window.tunnelomeApp.loadDataset(id)", st["committed"])
            idle(page)
            sc_fix = page.evaluate(SCENE_JS)
            s = snap()
            report.check("Reload dataset repairs the degraded state in real Chrome", ok and sc_fix["structures"] >= 1 and not sc_fix["unavailableShown"] and not identity_problems(s, None), identity_problems(s, None))
            shot("31_post_commit_failure_after_reload_full_page")

            report.phase = "plot_failure"
            page.evaluate("""() => { const orig = window.Plotly.react; window.Plotly.react = async function () { window.Plotly.react = orig; throw new Error('injected Plotly failure (14A-V fault injection)'); }; }""")
            ok = page.evaluate("id => window.tunnelomeApp.loadDataset(id)", ids["A"])
            idle(page)
            pst = page.evaluate("""() => ({ committed: window.tunnelomeApp.state.payload.dataset.id, stage: window.tunnelomeApp.state.degraded && window.tunnelomeApp.state.degraded.stage,
                  radiusData: !!document.getElementById('radius-plot').data, text: document.getElementById('radius-plot').textContent.slice(0, 120) })""")
            report.check("real Chrome: plot failure after commit clears the plots and reports stage 'plots'",
                         ok is False and pst["stage"] == "plots" and not pst["radiusData"] and "unavailable" in pst["text"].lower() and pst["committed"] == ids["A"], pst)
            sc2 = page.evaluate(SCENE_JS)
            report.check("real Chrome: scene stays valid when only the plots failed", sc2["structures"] >= 1 and not sc2["unavailableShown"], sc2)
            page.evaluate("id => window.tunnelomeApp.loadDataset(id)", ids["A"]); idle(page)
            report.check("Reload dataset repairs plot degradation", not identity_problems(snap(), None) and page.evaluate("() => window.tunnelomeApp.state.degraded === null"), identity_problems(snap(), None))

            # ------------------------------------------------ J. negative test: failed dataset (expected console errors recorded separately)
            report.phase = "negative_failed_load"
            expect_errors["on"] = True
            pre = snap()
            ok = page.evaluate("id => window.tunnelomeApp.loadDataset(id)", "does-not-exist")
            idle(page)
            post = snap()
            expect_errors["on"] = False
            report.check("failed dataset load leaves committed dataset, selector and exports unchanged",
                         ok is False and post["committed"] == pre["committed"] and post["selector"] == pre["selector"] and not post["noticeHidden"] and not identity_problems(post, None), post["noticeText"])

            browser.close()
    finally:
        stop.set()
        server.shutdown()

    result.update({"status": "pass" if all(c["status"] == "PASS" for c in report.checks) else "fail",
                   "available_mib_after": available_mib(), "peak_memory": peak, "performance": perf,
                   "host": {"platform": platform.platform(), "python": platform.python_version(), "cpus": psutil.cpu_count(),
                            "total_mib": psutil.virtual_memory().total // 2**20, "headless": not args.headed},
                   "console_errors_unexpected": console_errors, "console_errors_expected_negative_tests": expected_console,
                   "page_errors": page_errors, "external_requests": external, "checks": report.checks})
    result["checks"].append({"phase": "global", "name": "zero unexpected console errors", "status": "PASS" if not console_errors else "FAIL", "detail": console_errors[:5]})
    result["checks"].append({"phase": "global", "name": "zero page errors", "status": "PASS" if not page_errors else "FAIL", "detail": page_errors[:5]})
    result["checks"].append({"phase": "global", "name": "zero external network requests", "status": "PASS" if not external else "FAIL", "detail": external[:5]})
    result["status"] = "pass" if all(c["status"] == "PASS" for c in result["checks"]) else "fail"
    out.write_text(json.dumps(result, indent=2) + "\n")
    for c in result["checks"][-3:]:
        print(c["status"], c["name"], c["detail"] if c["status"] == "FAIL" else "")
    print("RESULT", result["status"], sum(c["status"] == "PASS" for c in result["checks"]), "pass /", len(result["checks"]))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
