"""Genuine sequential Chromium acceptance for Task 10-PC-C (requires Playwright)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402
from tunnelome_gui.data import DatasetLoader  # noqa: E402
from tunnelome_gui.server import STATIC_ROOT, WorkbenchHTTPServer, WorkbenchRequestHandler  # noqa: E402


def available_mib() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


class MemoryMonitor:
    """Sample sum-RSS for this harness and all its browser/driver descendants."""
    def __init__(self):
        self.root = os.getpid()
        self.label = "startup"
        self.peaks = {}
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def mark(self, label: str):
        self.label = label
        self.peaks.setdefault(label, 0)

    def _loop(self):
        while self.running:
            try:
                rows = {}
                for entry in Path("/proc").iterdir():
                    if not entry.name.isdigit():
                        continue
                    try:
                        stat = (entry / "stat").read_text()
                        ppid = int(stat[stat.rfind(")") + 2:].split()[1])
                        resident = int((entry / "statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
                        rows[int(entry.name)] = (ppid, resident)
                    except (OSError, ValueError, IndexError):
                        continue
                descendants = {self.root}
                changed = True
                while changed:
                    changed = False
                    for pid, (ppid, _rss) in rows.items():
                        if pid not in descendants and ppid in descendants:
                            descendants.add(pid); changed = True
                total = sum(rows[pid][1] for pid in descendants if pid in rows)
                self.peaks[self.label] = max(self.peaks.get(self.label, 0), total)
            except OSError:
                pass
            time.sleep(0.4)

    def close(self):
        self.running = False
        self.thread.join(timeout=2)


class BrowserAcceptance:
    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self.loader = DatasetLoader(REPO_ROOT)
        handler = type("BrowserPCHandler", (WorkbenchRequestHandler,), {
            "loader": self.loader, "static_root": STATIC_ROOT,
        })
        self.server = WorkbenchHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.checks = []
        self.console_errors = []
        self.requests = []

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def check(self, condition: bool, name: str, details=None):
        self.checks.append({"name": name, "status": "pass" if condition else "fail", "details": details})
        print(f"{'PASS' if condition else 'FAIL'} {self.current}: {name}", flush=True)
        if not condition:
            raise AssertionError(f"{self.current}: {name}: {details}")

    def open_dataset(self, page, bundle: Path, dataset_id: str):
        page.goto(self.base, wait_until="domcontentloaded", timeout=120000)
        page.wait_for_function("() => window.tunnelomeApp?.state.payload && !tunnelomeApp.state.loading", timeout=120000)
        self.check(not any("/physicochemistry/" in url for url in self.requests),
                   "legacy synthetic dataset issues zero PC requests")
        page.click("#open-prepared")
        page.fill("#bundle-path", str(bundle))
        page.click("#open-bundle-submit")
        page.wait_for_function("""id => { const app=window.tunnelomeApp, pc=app?.physicochemistry;
          if (!app?.state.payload || app.state.loading || app.state.payload.dataset.id!==id || !pc?.summary || !pc?.layers) return false;
          const p=app.state.payload;
          return app.state.viewer.records.length===p.analysis.tunnel_count*2+p.structures.length &&
            app.state.viewer.proteinByStructure.size===p.structures.length &&
            document.getElementById('pc-layer-plot').data?.length>0 &&
            document.getElementById('pc-workspace').getAttribute('aria-busy')==='false'; }""",
            arg=dataset_id, timeout=600000)
        self.check(page.locator("#notice").is_hidden(), "genuine dataset and PC workspace load without errors",
                   page.locator("#notice").inner_text() if page.locator("#notice").is_visible() else None)

    def run_dataset(self, playwright, executable: str | None, bundle: Path, dataset_id: str,
                    member_id: str, slug: str, expected: dict):
        self.current = expected["name"]
        self.checks = []
        self.console_errors = []
        self.requests = []
        browser = playwright.chromium.launch(
            executable_path=executable, headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        context = browser.new_context(viewport={"width": 1600, "height": 1000},
                                      device_scale_factor=1, accept_downloads=True)
        page = context.new_page()
        page.set_default_timeout(60000)
        page.on("request", lambda request: self.requests.append(request.url))
        page.on("pageerror", lambda error: self.console_errors.append(f"pageerror: {error}"))
        page.on("console", lambda message: self.console_errors.append(f"console error: {message.text}")
                if message.type == "error" else None)
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(self.base)
                   or route.request.url.startswith(("data:", "blob:")) else route.abort())
        try:
            self.open_dataset(page, bundle, dataset_id)
            summary = page.evaluate("() => tunnelomeApp.physicochemistry.summary")
            self.check(summary["identity"]["member_id"] == member_id, "selected member summary identity")
            self.check(summary["namespaces"]["summary"]["properties"]["Hydropathy"]["raw"] == expected["summary"],
                       "original summary displayed from genuine source")
            self.check(summary["namespaces"]["layer_weighted"]["properties"]["Hydropathy"]["raw"] == expected["weighted"],
                       "weighted summary displayed separately")
            self.check(page.locator(".pc-value-row").count() == 22, "all 11 values shown in both namespaces")
            self.check(page.locator('[data-pc-namespace="layer_weighted"] .pc-value-row.missing').count() == 4,
                       "weighted missing counts are explicit")
            self.check(page.locator("#pc-layer-body tr").count() > 0, "genuine layer table populated")
            self.check("MOLE source Distance" in page.evaluate(
                "() => document.getElementById('pc-layer-plot').layout.xaxis.title.text"),
                "Plotly x-axis is original source Distance")
            second = page.locator("#pc-layer-body tr").nth(1)
            second.scroll_into_view_if_needed()
            second.click()
            page.wait_for_function("""() => { const app=tunnelomeApp,pc=app.physicochemistry;
              return pc.selectedLayerId===app.state.viewer.selectedLayerId &&
                document.querySelectorAll('[data-pc-layer].selected').length===1 &&
                document.querySelector('[data-pc-layer].selected').dataset.pcLayer===pc.selectedLayerId; }""")
            self.check(page.locator("#pc-layer-detail").inner_text().find("Residue information") >= 0,
                       "layer selection exposes residue information")
            selected = page.evaluate("() => ({layer:tunnelomeApp.physicochemistry.selectedLayerId,molstar:tunnelomeApp.state.viewer.selectedLayerId})")
            self.check(selected["layer"] == selected["molstar"], "table/plot/Mol* layer identity synchronized", selected)
            other_member = page.evaluate("() => tunnelomeApp.state.payload.analysis.members[1].tunnel_id")
            page.locator(f'[data-tunnel-row="{other_member}"]').click()
            page.wait_for_function("id => tunnelomeApp.physicochemistry.summary.identity.member_id===id && tunnelomeApp.state.viewer.selectedTunnelId===id", arg=other_member)
            self.check(True, "metrics table selection synchronizes PC summary and Mol* tunnel")
            page.locator(f'[data-tunnel-row="{member_id}"]').click()
            page.wait_for_function("id => tunnelomeApp.physicochemistry.summary.identity.member_id===id", arg=member_id)
            page.select_option("#pc-property", "LogP")
            page.wait_for_function("() => tunnelomeApp.physicochemistry.layers.property.name==='LogP' && document.getElementById('pc-layer-plot').layout.yaxis.title.text.includes('LogP')")
            self.check("chemicalize_fragment_logp" in page.evaluate(
                "() => tunnelomeApp.physicochemistry.layers.property.unit"), "property switch updates scientific legend/unit")
            pc_request_count = len([url for url in self.requests if "/physicochemistry/" in url])
            page.fill("#tol-absolute", "1.0")
            page.click("#apply-tolerance")
            page.wait_for_function("() => !tunnelomeApp.state.loading && tunnelomeApp.state.tolerance.absolute===1 && tunnelomeApp.physicochemistry.layers.property.name==='LogP'", timeout=240000)
            self.check(len([url for url in self.requests if "/physicochemistry/" in url]) == pc_request_count,
                       "tolerance-only change reuses PC browser cache with zero refetch")
            page.select_option("#pc-property", "Charge")
            page.wait_for_function("() => tunnelomeApp.physicochemistry.layers.property.name==='Charge'")
            page.select_option("#pc-color-namespace", "layer_weighted")
            page.wait_for_function("() => document.getElementById('pc-color-legend').textContent.includes('all values unavailable')")
            colors = page.evaluate("() => Object.values(tunnelomeApp.state.colors)")
            self.check(all(color.lower() == '#87949a' for color in colors),
                       "weighted missing Charge uses explicit grey, never zero")
            self.check(page.evaluate("() => tunnelomeApp.physicochemistry.layers.layers[0].value.raw") is not None,
                       "valid layer Charge remains available during weighted missing colouring")
            page.select_option("#pc-color-namespace", "summary")
            page.wait_for_function("() => document.getElementById('pc-color-legend').textContent.includes('Original MOLE summary')")
            mol_colors = page.evaluate("""() => tunnelomeApp.state.viewer.records.filter(r=>r.kind==='centerline').map(record => {
              const expected=parseInt(tunnelomeApp.state.colors[record.tunnelId].slice(1),16);
              return Object.values(record.preset.representation.representations).every(s=>s.cell.params.values.colorTheme.params.value===expected); })""")
            self.check(all(mol_colors), "Mol* colors match summary-property state and legend")
            page.click("#pc-open-provenance")
            provenance = page.locator("#dialog-content").inner_text()
            self.check("Independent eligibility axes" in provenance and "source-lexeme" in provenance
                       and "SOURCE PROVENANCE" in page.locator("#dialog-eyebrow").inner_text(),
                       "provenance dialog exposes eligibility and precision")
            page.screenshot(path=str(self.output_dir / f"10PCC_{slug}_Provenance.png"), full_page=True)
            page.click("#close-dialog")
            page.click("#pc-raw-charge")
            page.wait_for_function("() => document.getElementById('info-dialog').open && document.getElementById('dialog-eyebrow').textContent.includes('PROVENANCE-ONLY')")
            raw_text = page.locator("#dialog-content").inner_text()
            self.check(expected["charge_reason"] in raw_text and "PROVENANCE-ONLY" in page.locator("#dialog-eyebrow").inner_text(),
                       "raw point Charge is provenance-only with correct missing semantics")
            page.click("#close-dialog")
            with page.expect_download() as download_info:
                page.locator('#pc-export-links a[download="physicochemistry_summary.csv"]').click()
            download = download_info.value
            download_dir = self.output_dir / "downloads"
            download_dir.mkdir(exist_ok=True)
            destination = download_dir / f"{slug}_summary.csv"
            download.save_as(destination)
            body = destination.read_bytes()
            self.check(b"summary,Hydropathy," + expected["summary"].encode() in body
                       and b"layer_weighted,Hydropathy," + expected["weighted"].encode() in body,
                       "actual browser export contains separate exact namespaces")
            page.select_option("#pc-property", "Hydropathy")
            page.wait_for_function("() => tunnelomeApp.physicochemistry.layers.property.name==='Hydropathy'")
            page.screenshot(path=str(self.output_dir / f"10PCC_{slug}_Physicochemistry.png"), full_page=True)
            self.check(all(url.startswith(self.base) or url.startswith(("data:", "blob:")) for url in self.requests),
                       "offline-capable operation uses only loopback/vendored resources")
            self.check(not self.console_errors, "no browser, JavaScript or WebGL errors", self.console_errors)
            metrics = page.evaluate("""() => { const pc=tunnelomeApp.physicochemistry; return {
              api:pc.metrics.api, interactions:pc.metrics.interactions,
              cacheHits:pc.cache.hits+pc.summaryCache.hits,cacheMisses:pc.cache.misses+pc.summaryCache.misses,
              layerCount:pc.layers.total,pointCount:pc.scalar.total,
              selectedLayerId:pc.selectedLayerId,scene:tunnelomeApp.state.viewer.getSceneManifest()}; }""")
            evidence = {"dataset": self.current, "dataset_id": dataset_id, "status": "pass",
                        "checks": self.checks, "metrics": metrics, "requests": self.requests,
                        "download_sha256": hashlib.sha256(body).hexdigest(),
                        "screenshots": [f"10PCC_{slug}_Physicochemistry.png", f"10PCC_{slug}_Provenance.png"]}
            (self.output_dir / f"{slug}_browser.json").write_text(json.dumps(evidence, indent=2) + "\n")
            return evidence
        finally:
            context.close()
            browser.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cyp-bundle", type=Path, required=True)
    parser.add_argument("--gpcr-bundle", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--executable-path")
    parser.add_argument("--min-available-mib", type=int, default=4096)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    monitor = MemoryMonitor()
    acceptance = BrowserAcceptance(args.output_dir)
    results = []
    try:
        datasets = [
            ("CYP3A4 canonical five", "cyp5", args.cyp_bundle, "bundle:10pcc-cyp5", "1tqn_A_01_tunnel_1",
             {"summary": "-0.05", "weighted": "-0.13", "charge_reason": "not_present"}),
            ("GPCR P07700 representative 47", "gpcr47", args.gpcr_bundle, "bundle:10pcc-gpcr47", "2vt4A00_tunnel_1",
             {"summary": "0.1", "weighted": "-0.43", "charge_reason": "empty_charge_source_default_zero"}),
        ]
        with sync_playwright() as playwright:
            for name, slug, bundle, dataset_id, member_id, expected in datasets:
                available = available_mib()
                gate = {"dataset": name, "available_mib": available,
                        "required_mib": args.min_available_mib,
                        "status": "pass" if available >= args.min_available_mib else "blocked"}
                (args.output_dir / f"{slug}_ram_gate.json").write_text(json.dumps(gate, indent=2) + "\n")
                if available < args.min_available_mib:
                    blocked = {"status": "blocked", "reason": "insufficient host RAM before browser launch",
                               "gate": gate, "completed_datasets": results,
                               "process_tree_peak_rss_bytes": monitor.peaks}
                    (args.output_dir / "browser_blocked.json").write_text(json.dumps(blocked, indent=2) + "\n")
                    print(f"BROWSER BLOCKED {name}: {available} MiB available < {args.min_available_mib} MiB", flush=True)
                    return 2
                monitor.mark(slug)
                expected["name"] = name
                results.append(acceptance.run_dataset(
                    playwright, args.executable_path, bundle, dataset_id, member_id, slug, expected,
                ))
        summary = {"status": "pass", "sequential": True, "datasets": results,
                   "process_tree_peak_rss_bytes": monitor.peaks,
                   "memory_note": "Peak sum of harness/browser descendant RSS; shared pages may be counted more than once."}
        (args.output_dir / "browser_performance.json").write_text(json.dumps(summary, indent=2) + "\n")
        print("SEQUENTIAL BROWSER ACCEPTANCE PASS", flush=True)
        return 0
    except Exception as error:
        failure = {"status": "fail", "error": str(error), "checks": acceptance.checks,
                   "console_errors": acceptance.console_errors,
                   "process_tree_peak_rss_bytes": monitor.peaks}
        (args.output_dir / "browser_failure.json").write_text(json.dumps(failure, indent=2) + "\n")
        raise
    finally:
        acceptance.close()
        monitor.close()


if __name__ == "__main__":
    raise SystemExit(main())
