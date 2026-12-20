"""Real Chromium audit for Task 07A. Run explicitly; requires Playwright."""

from __future__ import annotations

import argparse
import json
import sys
import threading
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402
from tests.gui_verification import verify_comparative_payload  # noqa: E402
from tunnelome_gui.server import create_server  # noqa: E402


class BrowserAudit:
    def __init__(self, page, base_url: str, output_dir: Path):
        self.page = page
        self.base_url = base_url
        self.output_dir = output_dir
        self.results = []
        self.console_errors = []
        self.numerical = {}
        page.on("pageerror", lambda error: self.console_errors.append(f"pageerror: {error}"))
        page.on("console", lambda message: self.console_errors.append(f"console error: {message.text}") if message.type == "error" else None)

    def check(self, condition: bool, name: str, details=None) -> None:
        self.results.append({"name": name, "status": "pass" if condition else "fail", "details": details})
        print(f"{'PASS' if condition else 'FAIL'} {name}", flush=True)
        if not condition:
            raise AssertionError(f"{name}: {details}")

    def wait_ready(self, dataset_id: str) -> None:
        self.page.wait_for_function(
            """id => { const app=window.tunnelomeApp; if (!app?.state.payload || app.state.loading) return false;
              return app.state.payload.dataset.id===id && app.state.viewer.records.length===app.state.payload.analysis.tunnel_count*3 &&
                document.getElementById('radius-plot').data?.length===app.state.payload.analysis.tunnel_count*2 &&
                document.getElementById('similarity-plot').data?.length===1; }""",
            arg=dataset_id, timeout=240000,
        )
        notice = self.page.locator("#notice")
        self.check(notice.is_hidden(), f"{dataset_id}: load completes without an error notice", notice.inner_text() if notice.is_visible() else None)

    def payload_from_api(self, dataset_id: str):
        with urllib.request.urlopen(f"{self.base_url}/api/datasets/{dataset_id}", timeout=60) as response:
            return json.load(response)

    def load_dataset(self, dataset_id: str):
        self.page.select_option("#dataset-select", dataset_id)
        self.page.click("#load-dataset")
        loading = self.page.evaluate("() => ({loading:tunnelomeApp.state.loading,busy:document.getElementById('workspace').getAttribute('aria-busy'),text:document.getElementById('load-dataset').innerText})")
        self.check(loading["loading"] and loading["busy"] == "true" and "Loading" in loading["text"], f"{dataset_id}: visible loading state", loading)
        self.wait_ready(dataset_id)
        return self.payload_from_api(dataset_id)

    def verify_science(self, payload: dict) -> None:
        dataset_id = payload["dataset"]["id"]
        numerical = verify_comparative_payload(payload)
        self.numerical[dataset_id] = numerical
        self.check(True, f"{dataset_id}: independent core numerical agreement", {"maximum_pairwise_error": numerical["maximum_pairwise_error"], "maximum_arc_error": numerical["maximum_arc_error"]})
        members = payload["analysis"]["members"]
        plot_data = self.page.evaluate("""() => ({lines:document.getElementById('radius-plot').data.filter(t=>t.mode==='lines').map(t=>({id:t.customdata[0][0],x:t.x,y:t.y,color:t.line.color})),z:document.getElementById('similarity-plot').data[0].z,colors:tunnelomeApp.state.colors})""")
        lines = {line["id"]: line for line in plot_data["lines"]}
        for member in members:
            line = lines[member["tunnel_id"]]
            assert line["x"] == [point["geometric_arc_length"] for point in member["points"]]
            assert line["y"] == [point["radius"] for point in member["points"]]
            assert line["color"] == plot_data["colors"][member["tunnel_id"]]
            cells = self.page.locator(f'[data-tunnel-row="{member["tunnel_id"]}"] td')
            self.check(cells.nth(1).inner_text() == f'{member["centerline_length_angstrom"]:.3f}' and cells.nth(2).inner_text() == f'{member["bottleneck"]["radius_source_units"]:.2f}' and cells.nth(3).inner_text() == f'{member["bottleneck"]["geometric_arc_length_angstrom"]:.3f}', f'{dataset_id}: table values {member["tunnel_id"]}')
        self.check(plot_data["z"] == payload["analysis"]["pairwise_similarity"]["symmetric_distance_matrix"], f"{dataset_id}: exact Plotly heatmap matrix")
        coordinates = self.page.evaluate("""members => members.map(m=>({id:m.tunnel_id,center:tunnelomeApp.state.viewer.getCoordinates(m.tunnel_id),marker:tunnelomeApp.state.viewer.getCoordinates(m.tunnel_id,'marker'),protein:tunnelomeApp.state.viewer.getCoordinates(m.tunnel_id,'protein')}))""", members)
        maximum_error = 0.0
        for member, actual in zip(members, coordinates):
            expected = [[point[f"aligned_{axis}"] for axis in ("x", "y", "z")] for point in member["points"]]
            self.check(len(actual["center"]) == len(expected), f'{dataset_id}: Mol* point count {member["tunnel_id"]}')
            for actual_point, expected_point in zip(actual["center"], expected):
                maximum_error = max(maximum_error, *(abs(a - e) for a, e in zip(actual_point, expected_point)))
            bottleneck = expected[member["bottleneck"]["point_index"]]
            self.check(len(actual["marker"]) == 1 and all(abs(a - e) <= 0.00050001 for a, e in zip(actual["marker"][0], bottleneck)), f'{dataset_id}: bottleneck marker coordinates {member["tunnel_id"]}')
            structure = next(item for item in payload["structures"] if item["tunnel_id"] == member["tunnel_id"])
            expected_atoms = [[float(line[30:38]), float(line[38:46]), float(line[46:54])] for line in structure["data"].splitlines() if line.startswith(("ATOM  ", "HETATM"))]
            expected_keys = sorted(tuple(round(value, 3) for value in point) for point in expected_atoms)
            actual_keys = sorted(tuple(round(value, 3) for value in point) for point in actual["protein"])
            mismatch = next(({"index": index, "source": source, "molstar": scene} for index, (source, scene) in enumerate(zip(expected_keys, actual_keys)) if source != scene), None)
            self.check(expected_keys == actual_keys, f'{dataset_id}: all aligned protein coordinates {member["tunnel_id"]}', {"source_atom_count": len(expected_keys), "molstar_atom_count": len(actual_keys), "first_mismatch": mismatch, "comparison": "order-independent coordinate multisets at source PDB precision"})
        self.check(maximum_error <= 0.00050001, f"{dataset_id}: all actual Mol* centerline coordinates", {"maximum_absolute_error_angstrom": maximum_error, "tolerance_angstrom": 0.00050001, "note": "Standard PDB visualization transport only; exported values remain full precision."})
        self.check(not self.console_errors, f"{dataset_id}: no browser or WebGL errors", self.console_errors)

    def wait_selected(self, tunnel_id: str, source: str | None = None) -> None:
        self.page.wait_for_function("""({id,source}) => tunnelomeApp.state.selectedId===id && (!source || tunnelomeApp.state.selectionSource.startsWith(source))""", arg={"id": tunnel_id, "source": source})
        self.page.wait_for_function("""id => { const r=tunnelomeApp.state.viewer.records.find(r=>r.tunnelId===id&&r.kind==='centerline');
          return Object.values(r.preset.representation.representations).every(s=>s.cell.params.values.type.params.sizeFactor===0.28); }""", arg=tunnel_id)

    def test_selection_and_sorting(self, payload: dict) -> None:
        dataset_id = payload["dataset"]["id"]
        members = payload["analysis"]["members"]
        first, second = members[0]["tunnel_id"], members[1]["tunnel_id"]
        self.page.locator(f'[data-tunnel-row="{second}"]').click()
        self.wait_selected(second, "metrics table")
        self.check(self.page.locator(f'[data-tunnel-item="{second}"]').get_attribute("class").endswith("selected"), f"{dataset_id}: table selection synchronizes explorer and Mol* emphasis")
        self.page.locator(f'[data-select-tunnel="{first}"]').click()
        self.wait_selected(first, "tunnel explorer")
        marker = self.page.locator("#radius-plot .scatterlayer .trace").nth(3).locator(".point").first
        marker.click(force=True)
        self.wait_selected(second, "radius plot")
        self.check(True, f"{dataset_id}: actual Plotly radius marker click synchronizes selection")
        point = self.page.evaluate("""() => { const gd=document.getElementById('similarity-plot'),x=gd._fullLayout.xaxis,y=gd._fullLayout.yaxis,r=gd.getBoundingClientRect();
          return {x:r.left+x._offset+x.d2p(gd.data[0].x[1]),y:r.top+y._offset+y.d2p(gd.data[0].y[0])}; }""")
        self.page.mouse.click(point["x"], point["y"])
        self.wait_selected(second, "similarity heatmap")
        expected_distance = payload["analysis"]["pairwise_similarity"]["symmetric_distance_matrix"][0][1]
        self.check(f"{expected_distance:.6f}" in self.page.locator("#pair-readout").inner_text(), f"{dataset_id}: actual heatmap cell click and pair readout")
        sorter = self.page.locator('[data-sort="centerline_length_angstrom"]')
        sorter.click()
        actual = self.page.locator("[data-tunnel-row]").evaluate_all("rows=>rows.map(r=>r.dataset.tunnelRow)")
        expected = [member["tunnel_id"] for member in sorted(members, key=lambda item: item["centerline_length_angstrom"])]
        self.check(actual == expected, f"{dataset_id}: numeric length sort ascending", actual)
        sorter.click()
        actual = self.page.locator("[data-tunnel-row]").evaluate_all("rows=>rows.map(r=>r.dataset.tunnelRow)")
        self.check(actual == list(reversed(expected)), f"{dataset_id}: numeric length sort descending", actual)
        appearance = self.page.evaluate("""id => { const app=tunnelomeApp,r=app.state.viewer.records.find(r=>r.tunnelId===id&&r.kind==='centerline'),p=Object.values(r.preset.representation.representations)[0].cell.params.values;
          return {color:p.colorTheme.params.value,expected:parseInt(app.state.colors[id].slice(1),16),size:p.type.params.sizeFactor}; }""", second)
        self.check(appearance["color"] == appearance["expected"] and appearance["size"] == 0.28, f"{dataset_id}: consistent Mol* color and selected size emphasis", appearance)

    def hidden_state(self, kind: str, tunnel_id: str | None = None) -> bool:
        return self.page.evaluate("""({kind,id}) => tunnelomeApp.state.viewer.records.filter(r=>r.kind===kind&&(!id||r.tunnelId===id)).every(r=>Object.values(r.preset.representation.representations).every(s=>s.cell.state.isHidden))""", {"kind": kind, "id": tunnel_id})

    def test_visibility_and_camera(self, payload: dict) -> None:
        dataset_id = payload["dataset"]["id"]
        first = payload["analysis"]["members"][0]["tunnel_id"]
        self.page.locator(f'[data-select-tunnel="{first}"]').click()
        self.wait_selected(first)
        self.page.locator(f'[data-visibility="{first}"]').click()
        self.page.wait_for_function("id=>document.getElementById('radius-plot').data.find(t=>t.customdata?.[0]?.[0]===id&&t.mode==='lines').visible===false", arg=first)
        self.check(self.hidden_state("centerline", first) and self.hidden_state("marker", first), f"{dataset_id}: individual visibility hides actual Mol* objects and plot")
        self.page.locator(f'[data-visibility="{first}"]').click()
        self.page.click("#toggle-all")
        self.check(all(value is False for value in self.page.evaluate("() => Object.values(tunnelomeApp.state.visibility)")), f"{dataset_id}: hide all control")
        self.page.click("#toggle-all")
        for control, kind in (("show-proteins", "protein"), ("show-centerlines", "centerline"), ("show-bottlenecks", "marker")):
            label = self.page.locator(f'label:has(#{control})')
            label.click()
            self.page.wait_for_function("id=>!document.getElementById(id).checked", arg=control)
            self.check(self.hidden_state(kind), f"{dataset_id}: {control} hides actual Mol* representations")
            label.click()
        self.page.locator(f'[data-visibility="{first}"]').click()
        self.page.click("#focus-selected")
        self.check("Selected tunnel is hidden" in self.page.locator("#notice").inner_text(), f"{dataset_id}: hidden-selection focus gives actionable guidance")
        self.page.click("#dismiss-notice")
        self.page.locator(f'[data-visibility="{first}"]').click()
        self.page.click("#focus-selected")
        self.page.click("#reset-camera")
        self.check(not self.console_errors, f"{dataset_id}: camera focus/reset and visibility controls produce no errors", self.console_errors)

    def test_molstar_pick(self, payload: dict) -> None:
        first, second = [member["tunnel_id"] for member in payload["analysis"]["members"][:2]]
        self.page.locator(f'[data-select-tunnel="{second}"]').click()
        self.wait_selected(second)
        self.page.click("#reset-camera")
        self.page.wait_for_timeout(500)
        bounds = self.page.locator("#molstar-viewport").bounding_box()
        picked = None
        for x_fraction, y_fraction in ((0.29, 0.51), (0.36, 0.51), (0.42, 0.51)):
            self.page.mouse.click(bounds["x"] + bounds["width"] * x_fraction, bounds["y"] + bounds["height"] * y_fraction)
            self.page.wait_for_timeout(800)
            picked = self.page.evaluate("() => ({id:tunnelomeApp.state.selectedId,source:tunnelomeApp.state.selectionSource})")
            if picked["id"] == first and picked["source"] == "3D viewer":
                break
        self.check(picked["id"] == first and picked["source"] == "3D viewer", "synthetic: actual Mol* canvas pick synchronizes table, plots and explorer", picked)
        self.check(self.page.locator(f'[data-tunnel-row="{first}"]').get_attribute("aria-selected") == "true", "synthetic: Mol* pick updates selected table row")

    def test_dialogs(self, payload: dict) -> None:
        member = payload["analysis"]["members"][0]
        self.page.locator(f'[data-select-tunnel="{member["tunnel_id"]}"]').click()
        self.wait_selected(member["tunnel_id"])
        self.page.click("#open-provenance")
        self.check(self.page.locator("#info-dialog").is_visible(), f'{payload["dataset"]["id"]}: provenance dialog opens')
        text = self.page.locator("#dialog-content").inner_text()
        structure = next(item for item in payload["structures"] if item["tunnel_id"] == member["tunnel_id"])
        self.check(member["tunnel_id"] in self.page.locator("#dialog-title").inner_text() and structure["sha256"] in text and "source units" in text and "not biological equivalence" in text, f'{payload["dataset"]["id"]}: provenance shows identity, SHA256, units and scope')
        self.page.click("#close-dialog")
        self.page.click("#open-help")
        self.check("python3 -m tunnelome_gui" in self.page.locator("#dialog-content").inner_text(), "Help dialog includes reproducible local launch")
        self.page.click("#close-dialog")

    def capture(self, payload: dict) -> None:
        dataset_id = payload["dataset"]["id"]
        first = payload["analysis"]["members"][0]["tunnel_id"]
        if self.page.evaluate("() => tunnelomeApp.state.sort.key") != "pdb_id":
            self.page.locator('[data-sort="pdb_id"]').click()
        self.page.locator(f'[data-select-tunnel="{first}"]').click()
        self.wait_selected(first)
        self.page.click("#reset-camera")
        self.page.wait_for_timeout(800)
        main_path = self.output_dir / f'07A_workbench_{"CYP3A4" if dataset_id == "cyp3a4" else "synthetic"}.png'
        self.page.screenshot(path=str(main_path), full_page=True)
        if dataset_id == "synthetic":
            self.page.click("#open-provenance")
            self.page.screenshot(path=str(self.output_dir / "07A_provenance_synthetic.png"), full_page=True)
            self.page.click("#close-dialog")

    def test_unconfigured_error(self) -> None:
        self.page.select_option("#dataset-select", "cyp3a4")
        self.check("Dataset setup required" in self.page.locator("#notice").inner_text(), "Unconfigured CYP3A4 selection explains setup")
        self.page.click("#load-dataset")
        self.page.wait_for_function("() => !tunnelomeApp.state.loading && !document.getElementById('notice').hidden")
        text = self.page.locator("#notice").inner_text()
        self.check("--cyp3a4-root" in text and "No partial dataset" in text and self.page.evaluate("() => tunnelomeApp.state.payload.dataset.id") == "synthetic", "Rejected genuine load retains validated synthetic dataset with actionable error", text)
        self.page.select_option("#dataset-select", "synthetic")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cyp3a4-root", help="Optional authorized fixture root for genuine-data browser validation")
    parser.add_argument("--output-dir", default="/tmp/tunnelome07_evidence")
    args = parser.parse_args()
    output = Path(args.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    server = create_server(port=0, external_root=args.cyp3a4_root)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    evidence = {"status": "fail", "started_utc": datetime.now(timezone.utc).isoformat(), "application_url": base_url}
    audit = None
    return_code = 1
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            evidence["browser_version"] = browser.version
            page = browser.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=1)
            page.set_default_timeout(30000)
            audit = BrowserAudit(page, base_url, output)
            try:
                page.goto(base_url, wait_until="domcontentloaded", timeout=60000)
                audit.wait_ready("synthetic")
                synthetic = audit.payload_from_api("synthetic")
                audit.verify_science(synthetic)
                audit.test_selection_and_sorting(synthetic)
                audit.test_visibility_and_camera(synthetic)
                audit.test_molstar_pick(synthetic)
                audit.test_dialogs(synthetic)
                audit.capture(synthetic)
                if args.cyp3a4_root:
                    genuine = audit.load_dataset("cyp3a4")
                    audit.verify_science(genuine)
                    audit.test_selection_and_sorting(genuine)
                    audit.test_visibility_and_camera(genuine)
                    audit.test_dialogs(genuine)
                    audit.capture(genuine)
                else:
                    audit.test_unconfigured_error()
                audit.check(not audit.console_errors, "Complete browser audit has no JavaScript/WebGL errors", audit.console_errors)
                evidence["status"] = "pass"
                return_code = 0
            except Exception as error:
                import traceback
                evidence["error"] = str(error)
                evidence["traceback"] = traceback.format_exc()
                page.screenshot(path=str(output / "07A_failure.png"), full_page=True)
                print(f"BROWSER AUDIT FAILED: {error}", flush=True)
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        if audit:
            evidence["checks"] = audit.results
            evidence["check_count"] = len(audit.results)
            evidence["console_errors"] = audit.console_errors
            evidence["numerical_agreement"] = audit.numerical
        evidence["completed_utc"] = datetime.now(timezone.utc).isoformat()
        evidence_path = output / "07A_browser_results.json"
        evidence_path.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Evidence: {evidence_path} [{evidence['status']}]", flush=True)
    return return_code


if __name__ == "__main__":
    sys.exit(main())
