"""Real Chromium audit for Task 07A. Run explicitly; requires Playwright."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import threading
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

# Standard PDB visualization transport rounds coordinates to 0.001 Å (max 0.0005 Å);
# Mol* stores atom positions as Float32, adding up to ~1e-5 Å at typical protein
# coordinate magnitudes (e.g. 60 Å -> float32 ulp ~7.6e-6 Å). The audit tolerance is
# therefore 0.00051 Å; full-precision exported values stay in plots/tables/provenance.
PDB_TRANSPORT_TOLERANCE = 0.00051

from playwright.sync_api import sync_playwright  # noqa: E402
from tests.gui_verification import verify_comparative_payload  # noqa: E402
from tunnelome_core.mmcif import read_mmcif_atoms_text  # noqa: E402
from tunnelome_gui.server import create_server  # noqa: E402


def match_coordinates(expected, actual, tolerance=0.001):
    """Order-independent nearest-coordinate matching within ``tolerance`` A."""
    buckets: dict[tuple[int, int, int], list[int]] = {}
    for index, point in enumerate(actual):
        key = (
            math.floor(point[0] * 100),
            math.floor(point[1] * 100),
            math.floor(point[2] * 100),
        )
        buckets.setdefault(key, []).append(index)
    used: set[int] = set()
    maximum = 0.0
    for point in expected:
        base = (
            math.floor(point[0] * 100),
            math.floor(point[1] * 100),
            math.floor(point[2] * 100),
        )
        best = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for index in buckets.get((base[0] + dx, base[1] + dy, base[2] + dz), []):
                        if index in used:
                            continue
                        distance = math.dist(point, actual[index])
                        if best is None or distance < best[0]:
                            best = (distance, index)
        if best is None or best[0] > tolerance:
            return False, None
        used.add(best[1])
        maximum = max(maximum, best[0])
    return len(expected) == len(actual), maximum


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
              const p=app.state.payload;
              return p.dataset.id===id && app.state.viewer.records.length===p.analysis.tunnel_count*2+p.structures.length &&
                app.state.viewer.proteinByStructure.size===p.structures.length &&
                document.getElementById('radius-plot').data?.length===p.analysis.tunnel_count*2 &&
                document.getElementById('similarity-plot').data?.length===1; }""",
            arg=dataset_id, timeout=240000,
        )
        notice = self.page.locator("#notice")
        self.check(notice.is_hidden(), f"{dataset_id}: load completes without an error notice", notice.inner_text() if notice.is_visible() else None)

    def payload_from_api(self, dataset_id: str):
        with urllib.request.urlopen(f"{self.base_url}/api/datasets/{dataset_id}", timeout=60) as response:
            return json.load(response)

    def structure_from_api(self, dataset_id: str, structure_id: str):
        with urllib.request.urlopen(
            f"{self.base_url}/api/datasets/{dataset_id}/structures/{structure_id}", timeout=60
        ) as response:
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
        structure_data = {}
        structure_expected = {}
        structure_by_id = {item["structure_id"]: item for item in payload["structures"]}
        maximum_error = 0.0
        for member, actual in zip(members, coordinates):
            expected = [[point[f"aligned_{axis}"] for axis in ("x", "y", "z")] for point in member["points"]]
            self.check(len(actual["center"]) == len(expected), f'{dataset_id}: Mol* point count {member["tunnel_id"]}')
            for actual_point, expected_point in zip(actual["center"], expected):
                maximum_error = max(maximum_error, *(abs(a - e) for a, e in zip(actual_point, expected_point)))
            bottleneck = expected[member["bottleneck"]["point_index"]]
            self.check(len(actual["marker"]) == 1 and all(abs(a - e) <= PDB_TRANSPORT_TOLERANCE for a, e in zip(actual["marker"][0], bottleneck)), f'{dataset_id}: bottleneck marker coordinates {member["tunnel_id"]}')
            structure_id = payload["structure_associations"][member["tunnel_id"]]
            if structure_id not in structure_data:
                fetched_structure = self.structure_from_api(dataset_id, structure_id)
                structure_data[structure_id] = fetched_structure["data"]
                self.check(
                    structure_by_id[structure_id]["sha256"] == fetched_structure["sha256"]
                    and structure_by_id[structure_id].get("format", "pdb")
                    == fetched_structure.get("format", "pdb"),
                    f'{dataset_id}: lazy structure SHA256/format match {structure_id}',
                )
            structure_meta = structure_by_id[structure_id]
            structure_format = structure_meta.get("format", "pdb")
            if structure_format == "mmcif":
                if structure_id not in structure_expected:
                    atoms = read_mmcif_atoms_text(
                        structure_data[structure_id], context=f"browser:{structure_id}"
                    )
                    structure_expected[structure_id] = [
                        list(coords) for coords in atoms.values()
                    ]
                expected_atoms = structure_expected[structure_id]
                matched, maximum_delta = match_coordinates(
                    expected_atoms, actual["protein"], tolerance=0.001
                )
                self.check(
                    matched and maximum_delta is not None and maximum_delta <= 0.001,
                    f'{dataset_id}: all aligned mmCIF protein coordinates {member["tunnel_id"]}',
                    {
                        "structure_id": structure_id,
                        "format": "mmcif",
                        "source_atom_count": len(expected_atoms),
                        "molstar_atom_count": len(actual["protein"]),
                        "max_absolute_difference_angstrom": maximum_delta,
                        "tolerance_angstrom": 0.001,
                        "comparison": "order-independent nearest-coordinate match of Mol* mmcif-parsed coordinates against the verified source mmCIF",
                    },
                )
            else:
                if structure_id not in structure_expected:
                    structure_expected[structure_id] = [[float(line[30:38]), float(line[38:46]), float(line[46:54])] for line in structure_data[structure_id].splitlines() if line.startswith(("ATOM  ", "HETATM"))]
                expected_atoms = structure_expected[structure_id]
                expected_keys = sorted(tuple(round(value, 3) for value in point) for point in expected_atoms)
                actual_keys = sorted(tuple(round(value, 3) for value in point) for point in actual["protein"])
                mismatch = next(({"index": index, "source": source, "molstar": scene} for index, (source, scene) in enumerate(zip(expected_keys, actual_keys)) if source != scene), None)
                self.check(expected_keys == actual_keys, f'{dataset_id}: all aligned protein coordinates {member["tunnel_id"]}', {"structure_id": structure_id, "format": "pdb", "source_atom_count": len(expected_keys), "molstar_atom_count": len(actual_keys), "first_mismatch": mismatch, "comparison": "order-independent coordinate multisets at source PDB precision"})
        self.check(maximum_error <= PDB_TRANSPORT_TOLERANCE, f"{dataset_id}: all actual Mol* centerline coordinates", {"maximum_absolute_error_angstrom": maximum_error, "tolerance_angstrom": PDB_TRANSPORT_TOLERANCE, "note": "Standard PDB visualization transport (0.001 A rounding, <= 0.0005 A) plus Mol* Float32 storage (<= 1e-5 A); exported values remain full precision."})
        self.check(not self.console_errors, f"{dataset_id}: no browser or WebGL errors", self.console_errors)

    def wait_rows(self, expected_ids, timeout: int = 30000) -> None:
        """Wait until the metrics table rows exactly match ``expected_ids`` (state-based)."""
        self.page.wait_for_function(
            """expected => {
                const rows = [...document.querySelectorAll('[data-tunnel-row]')].map(r => r.dataset.tunnelRow);
                return rows.length === expected.length && expected.every(id => rows.includes(id));
            }""",
            arg=list(expected_ids),
            timeout=timeout,
        )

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
        self.page.wait_for_function(
            "() => tunnelomeApp.state.selectionSource.startsWith('radius plot')",
            timeout=30000,
        )
        picked = self.page.evaluate(
            "() => ({id: tunnelomeApp.state.selectedId, source: tunnelomeApp.state.selectionSource})"
        )
        member_ids = [member["tunnel_id"] for member in members]
        self.check(
            picked["id"] in member_ids
            and self.page.locator(f'[data-tunnel-item="{picked["id"]}"]').get_attribute("class").endswith("selected")
            and self.page.locator(f'[data-tunnel-row="{picked["id"]}"]').get_attribute("aria-selected") == "true",
            f"{dataset_id}: actual Plotly radius marker click synchronizes selection",
            {"clicked": picked, "requested": second},
        )
        # Await queued Plotly redraw before reading layout coordinates or clicking.
        self.page.evaluate("() => window.tunnelomeApp.state.plotQueue")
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
        self.page.wait_for_function(
            """id => { const r=tunnelomeApp.state.viewer.records.find(r=>r.tunnelId===id&&r.kind==='centerline');
                return r && Object.values(r.preset.representation.representations).every(s=>s.cell.params.values.type.params.sizeFactor===0.28); }""",
            arg=second,
        )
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
        positions = [
            (x_fraction, y_fraction)
            for y_fraction in (0.50, 0.46, 0.54, 0.42, 0.58)
            for x_fraction in (0.55, 0.50, 0.60, 0.45, 0.40, 0.65, 0.35, 0.30)
        ]
        for x_fraction, y_fraction in positions:
            self.page.mouse.click(bounds["x"] + bounds["width"] * x_fraction, bounds["y"] + bounds["height"] * y_fraction)
            self.page.wait_for_timeout(400)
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
        structure_id = payload["structure_associations"][member["tunnel_id"]]
        structure = next(item for item in payload["structures"] if item["structure_id"] == structure_id)
        dialog_title = self.page.locator("#dialog-title").inner_text()
        self.check(
            member["pdb_id"].upper() in dialog_title and member["domain_id"] in text and member["tunnel_id"] in text
            and "chain" in text.lower() and structure["sha256"] in text and "source units" in text and "not biological equivalence" in text,
            f'{payload["dataset"]["id"]}: provenance shows structure, chain, domain, tunnel, SHA256, units and scope',
        )
        self.page.click("#close-dialog")
        self.page.click("#open-help")
        self.check("python3 -m tunnelome_gui" in self.page.locator("#dialog-content").inner_text(), "Help dialog includes reproducible local launch")
        self.page.click("#close-dialog")

    def test_controls_and_exports(self, payload: dict) -> None:
        dataset_id = payload["dataset"]["id"]
        members = payload["analysis"]["members"]
        first = members[0]
        row = self.page.locator(f'[data-tunnel-row="{first["tunnel_id"]}"] td').first
        row_text = row.inner_text()
        row_title = self.page.locator(f'tr[data-tunnel-row="{first["tunnel_id"]}"]').get_attribute("title") or ""
        prefix = f'{first["pdb_id"]}_{first["chain_id"]}_'.lower()
        compact = f'{first["pdb_id"]}{first["chain_id"]}'.lower()
        domain_value = first["domain_id"]
        if domain_value.lower().startswith(prefix):
            domain_short = domain_value[len(prefix):]
        elif domain_value.lower().startswith(compact) and len(domain_value) > len(compact):
            domain_short = domain_value[len(compact):]
        else:
            domain_short = domain_value
        self.check(
            first["pdb_id"].upper() in row_text and f'·{first["chain_id"]}·' in row_text
            and f'·D{domain_short}·' in row_text and f'·T{first["tunnel_number"]}' in row_text
            and first["domain_id"] in row_title and first["tunnel_id"] in row_title,
            f"{dataset_id}: unambiguous structure/chain/domain/tunnel label in table", {"text": row_text, "title": row_title},
        )
        labels = self.page.evaluate("() => document.getElementById('similarity-plot').data[0].x")
        self.check(len(labels) == len(set(labels)), f"{dataset_id}: collision-free heatmap labels", labels[:3])
        target = first["domain_id"].lower()
        expected_matches = [
            member["tunnel_id"] for member in members
            if target in " ".join([
                member["pdb_id"], member["chain_id"], member["domain_id"], str(member["tunnel_number"]),
                member["tunnel_id"], member["association_status"], member["qc"]["status"],
            ]).lower()
        ]
        self.page.fill("#search-input", target)
        self.wait_rows(expected_matches)
        visible_ids = self.page.locator("[data-tunnel-row]").evaluate_all("rows=>rows.map(r=>r.dataset.tunnelRow)")
        self.check(set(visible_ids) == set(expected_matches), f"{dataset_id}: search filters explorer and table", {"visible": len(visible_ids), "expected": len(expected_matches)})
        self.page.fill("#search-input", "")
        self.wait_rows([member["tunnel_id"] for member in members])
        expected_attested = [member["tunnel_id"] for member in members if member["association_status"] == "curated_attested"]
        self.page.select_option("#filter-association", "curated_attested")
        self.wait_rows(expected_attested)
        visible = self.page.locator("[data-tunnel-row]").evaluate_all("rows=>rows.map(r=>r.dataset.tunnelRow)")
        self.check(visible == expected_attested, f"{dataset_id}: association filter", {"visible": len(visible), "expected": len(expected_attested)})
        if not visible:
            self.check("No tunnels match" in self.page.locator("#tunnel-list").inner_text(), f"{dataset_id}: empty filter message")
        self.page.select_option("#filter-association", "all")
        self.wait_rows([member["tunnel_id"] for member in members])
        self.page.click("#open-qc")
        qc_text = self.page.locator("#dialog-content").inner_text()
        self.check(
            payload["analysis"]["ensemble_id"] in qc_text and "independently verified" in qc_text and "Comparison tolerance" in qc_text,
            f"{dataset_id}: dataset QC dialog opens with provenance",
        )
        self.page.click("#close-dialog")
        links = self.page.locator("#export-links a.export-link").evaluate_all("links=>links.map(a=>({download:a.download,href:a.getAttribute('href')}))")
        expected_names = payload["exports"]["documents"]
        self.check(
            [link["download"] for link in links] == expected_names
            and all("absolute_tolerance=2" in link["href"] and "relative_tolerance=0" in link["href"] for link in links),
            f"{dataset_id}: deterministic export links", links[:2],
        )
        self.page.fill("#tol-absolute", "1000000")
        self.page.fill("#tol-relative", "0")
        self.page.click("#apply-tolerance")
        self.page.wait_for_function(
            "() => !tunnelomeApp.state.loading && tunnelomeApp.state.payload.analysis.analysis_configuration.absolute_tolerance_angstrom === 1000000 && document.getElementById('export-links').querySelector('a').getAttribute('href').includes('absolute_tolerance=1000000')",
            timeout=240000,
        )
        self.page.wait_for_function(
            """() => { const app=tunnelomeApp, p=app.state.payload; return app.state.viewer.proteinByStructure.size===p.structures.length && app.state.viewer.records.length===p.analysis.tunnel_count*2+p.structures.length; }""",
            timeout=120000,
        )
        equivalent = self.page.evaluate("() => tunnelomeApp.state.payload.analysis.pairwise_similarity.equivalent_matrix.every(row=>row.every(Boolean))")
        self.check(equivalent, f"{dataset_id}: configurable tolerance recomputes equivalence via unchanged core")
        self.check("1000000" in self.page.locator("#tolerance-note").inner_text(), f"{dataset_id}: active tolerance caveat shown")
        self.page.fill("#tol-absolute", "2")
        self.page.fill("#tol-relative", "0")
        self.page.click("#apply-tolerance")
        self.page.wait_for_function("() => !tunnelomeApp.state.loading && tunnelomeApp.state.payload.analysis.analysis_configuration.absolute_tolerance_angstrom === 2")
        self.page.wait_for_function(
            """() => { const app=tunnelomeApp, p=app.state.payload; return app.state.viewer.proteinByStructure.size===p.structures.length && app.state.viewer.records.length===p.analysis.tunnel_count*2+p.structures.length; }""",
            timeout=120000,
        )

    def open_bundle_via_gui(self, bundle_path: str, expected_dataset_id: str) -> dict:
        self.page.click("#open-prepared")
        self.page.wait_for_function(
            "() => document.getElementById('open-dialog')?.open === true"
        )
        self.page.fill("#bundle-path", bundle_path)
        self.page.click("#open-bundle-submit")
        self.wait_ready(expected_dataset_id)
        bundle_state = self.page.evaluate(
            "() => ({bundle: tunnelomeApp.state.bundle, selected: document.getElementById('dataset-select').value, dialogOpen: document.getElementById('open-dialog').open})"
        )
        self.check(
            bundle_state["bundle"] is not None
            and bool(bundle_state["bundle"].get("bundle_id"))
            and bool(bundle_state["bundle"].get("manifest_sha256")),
            f"{expected_dataset_id}: opened via GUI dialog with verified bundle metadata",
            {"bundle_id": bundle_state["bundle"] and bundle_state["bundle"].get("bundle_id")},
        )
        self.check(
            bundle_state["selected"] == expected_dataset_id
            and bundle_state["dialogOpen"] is False,
            f"{expected_dataset_id}: selector and dialog closed after open",
            bundle_state,
        )
        return self.payload_from_api(expected_dataset_id)

    def test_labels_and_chain_ui(self, payload: dict) -> None:
        dataset_id = payload["dataset"]["id"]
        annotations = payload.get("member_annotations") or {}
        members = payload["analysis"]["members"]
        labelled = [
            member["tunnel_id"]
            for member in members
            if annotations.get(member["tunnel_id"], {}).get("classification_labels")
        ]
        if labelled:
            chips = self.page.locator(".label-chip").count()
            self.check(
                chips >= len(labelled),
                f"{dataset_id}: classification label chips rendered in explorer",
                {"chips": chips, "labelled_members": len(labelled)},
            )
            self.page.select_option("#filter-labels", "labeled")
            visible = self.page.locator("[data-tunnel-row]").evaluate_all(
                "rows=>rows.map(r=>r.dataset.tunnelRow)"
            )
            self.check(
                set(visible) == set(labelled),
                f"{dataset_id}: label filter 'labeled'",
                {"visible": len(visible), "expected": len(labelled)},
            )
            first_label = annotations[labelled[0]]["classification_labels"][0]["label"]
            self.page.select_option("#filter-labels", first_label)
            visible = self.page.locator("[data-tunnel-row]").evaluate_all(
                "rows=>rows.map(r=>r.dataset.tunnelRow)"
            )
            expected = [
                member["tunnel_id"]
                for member in members
                if first_label
                in [
                    item["label"]
                    for item in annotations.get(member["tunnel_id"], {}).get(
                        "classification_labels", []
                    )
                ]
            ]
            self.check(
                visible == expected,
                f"{dataset_id}: label filter '{first_label}'",
                {"visible": len(visible), "expected": len(expected)},
            )
            self.page.select_option("#filter-labels", "all")
            target_id = labelled[0]
            self.page.locator(f'[data-select-tunnel="{target_id}"]').click()
            self.wait_selected(target_id, "tunnel explorer")
            details = self.page.locator("#selected-details").inner_text()
            self.check(
                "Classification" in details and first_label in details,
                f"{dataset_id}: selected panel exposes classification label",
                {"label": first_label},
            )
            self.page.click("#open-provenance")
            provenance = self.page.locator("#dialog-content").inner_text()
            label_sha = annotations[target_id]["classification_labels"][0]["source"]["sha256"]
            self.check(
                first_label in provenance
                and "attested external classification label" in provenance
                and "not independently verified" in provenance
                and label_sha in provenance,
                f"{dataset_id}: provenance dialog shows pinned attested label evidence",
            )
            self.page.click("#close-dialog")
        else:
            self.check(
                self.page.locator(".label-chip").count() == 0,
                f"{dataset_id}: no fabricated label chips for unlabelled dataset",
            )
        first = members[0]
        row_cells = self.page.locator(f'[data-tunnel-row="{first["tunnel_id"]}"] td')
        labels_cell = row_cells.last.inner_text().strip()
        expected_text = ", ".join(
            item["label"]
            for item in annotations.get(first["tunnel_id"], {}).get(
                "classification_labels", []
            )
        ) or "—"
        self.check(
            labels_cell == expected_text,
            f"{dataset_id}: metrics table Labels column",
            {"cell": labels_cell, "expected": expected_text},
        )
        cross_members = [
            member
            for member in members
            if annotations.get(member["tunnel_id"], {}).get("mole_structure_chain_id")
            and annotations[member["tunnel_id"]]["mole_structure_chain_id"]
            != member["chain_id"]
        ]
        if cross_members:
            target = cross_members[0]
            mole_chain = annotations[target["tunnel_id"]]["mole_structure_chain_id"]
            self.page.locator(f'[data-select-tunnel="{target["tunnel_id"]}"]').click()
            self.wait_selected(target["tunnel_id"], "tunnel explorer")
            details = self.page.locator("#selected-details").inner_text()
            self.check(
                "MOLE subset chain" in details and mole_chain in details,
                f"{dataset_id}: selected panel exposes declared MOLE subset chain",
                {"chain": mole_chain},
            )
            self.page.click("#open-provenance")
            provenance = self.page.locator("#dialog-content").inner_text()
            self.check(
                "Declared MOLE subset chain" in provenance
                and "mole_structure_chain_id" in provenance
                and mole_chain in provenance,
                f"{dataset_id}: provenance dialog shows cross-chain transform-coverage policy",
            )
            self.page.click("#close-dialog")

    def test_export_links_and_qc(self, payload: dict) -> None:
        dataset_id = payload["dataset"]["id"]
        links = self.page.locator("#export-links a.export-link").evaluate_all(
            "links=>links.map(a=>({download:a.download,href:a.getAttribute('href')}))"
        )
        expected_names = payload["exports"]["documents"]
        self.check(
            [link["download"] for link in links] == expected_names
            and all(
                "absolute_tolerance=2" in link["href"]
                and "relative_tolerance=0" in link["href"]
                for link in links
            ),
            f"{dataset_id}: deterministic export links for prepared bundle",
            links[:2],
        )
        self.page.click("#open-qc")
        qc_text = self.page.locator("#dialog-content").inner_text()
        self.check(
            payload["analysis"]["ensemble_id"] in qc_text
            and "Classification labels" in qc_text
            and "Declared MOLE subset chains" in qc_text
            and "Dataset source" in qc_text,
            f"{dataset_id}: QC dialog exposes classification, cross-chain and source metadata",
        )
        bundle = payload.get("bundle")
        if bundle:
            preparation = bundle.get("preparation") or {}
            self.check(
                str(bundle.get("bundle_id")) in qc_text
                and str(bundle.get("manifest_sha256"))[:16] in qc_text
                and (
                    not preparation.get("tolerances")
                    or "Atom tolerance basis" in qc_text
                ),
                f"{dataset_id}: QC dialog shows verified bundle identity and tolerance basis",
            )
        self.page.click("#close-dialog")

    def capture(self, payload: dict, prefix: str = "09B3", label: str | None = None) -> None:
        dataset_id = payload["dataset"]["id"]
        first = payload["analysis"]["members"][0]["tunnel_id"]
        if self.page.evaluate("() => tunnelomeApp.state.sort.key") != "pdb_id":
            self.page.locator('[data-sort="pdb_id"]').click()
        self.page.locator(f'[data-select-tunnel="{first}"]').click()
        self.wait_selected(first)
        self.page.click("#reset-camera")
        self.page.wait_for_timeout(800)
        stem = label or ("CYP3A4" if dataset_id == "cyp3a4" else "synthetic")
        main_path = self.output_dir / f"{prefix}_workbench_{stem}.png"
        self.page.screenshot(path=str(main_path), full_page=True)
        if dataset_id == "synthetic" or prefix != "09B1":
            self.page.click("#open-provenance")
            self.page.screenshot(
                path=str(self.output_dir / f"{prefix}_provenance_{stem}.png"),
                full_page=True,
            )
            self.page.click("#close-dialog")
            self.page.click("#open-qc")
            self.page.screenshot(
                path=str(self.output_dir / f"{prefix}_qc_{stem}.png"),
                full_page=True,
            )
            self.page.click("#close-dialog")

    def test_unconfigured_error(self) -> None:
        self.page.select_option("#dataset-select", "cyp3a4")
        self.check("Dataset setup required" in self.page.locator("#notice").inner_text(), "Unconfigured CYP3A4 selection explains setup")
        self.page.click("#load-dataset")
        self.page.wait_for_function("() => !tunnelomeApp.state.loading && !document.getElementById('notice').hidden")
        text = self.page.locator("#notice").inner_text()
        self.check("--cyp3a4-root" in text and "No partial dataset" in text and self.page.evaluate("() => tunnelomeApp.state.payload.dataset.id") == "synthetic", "Rejected genuine load retains validated synthetic dataset with actionable error", text)
        expected = [item for item in self.console_errors if "409" in item and "Failed to load resource" in item]
        for item in expected:
            self.console_errors.remove(item)
        if expected:
            self.check(True, "Unconfigured genuine request produces only the expected browser-native 409 console observation", expected)
        self.page.select_option("#dataset-select", "synthetic")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cyp3a4-root", help="Optional authorized fixture root for genuine-data browser validation")
    parser.add_argument("--bundles-dir", help="Optional folder of prepared dataset bundles to open via the GUI dialog")
    parser.add_argument("--output-dir", default="/tmp/tunnelome07_evidence")
    args = parser.parse_args()
    output = Path(args.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    server = create_server(port=0, external_root=args.cyp3a4_root)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    evidence = {
        "status": "fail",
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "application_url": base_url,
        "bundles": [],
    }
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
                audit.test_controls_and_exports(synthetic)
                audit.test_labels_and_chain_ui(synthetic)
                audit.test_export_links_and_qc(synthetic)
                audit.capture(synthetic, prefix="09B3", label="synthetic")
                if args.cyp3a4_root:
                    genuine = audit.load_dataset("cyp3a4")
                    audit.verify_science(genuine)
                    audit.test_selection_and_sorting(genuine)
                    audit.test_visibility_and_camera(genuine)
                    audit.test_dialogs(genuine)
                    audit.test_labels_and_chain_ui(genuine)
                    audit.test_export_links_and_qc(genuine)
                    audit.capture(genuine, prefix="09B3", label="CYP3A4")
                else:
                    audit.test_unconfigured_error()
                if args.bundles_dir:
                    bundles_root = Path(args.bundles_dir).resolve()
                    for bundle_dir in sorted(bundles_root.iterdir(), key=lambda p: p.name):
                        if not bundle_dir.is_dir() or not (bundle_dir / "bundle.json").is_file():
                            continue
                        meta = json.loads(
                            (bundle_dir / "bundle.json").read_text(encoding="utf-8")
                        )
                        slug = re.sub(
                            r"[^a-z0-9._-]+", "-", str(meta["bundle_id"]).lower()
                        ).strip("-")
                        dataset_id = f"bundle:{slug}"
                        print(f"Opening prepared bundle {meta['bundle_id']} via GUI dialog", flush=True)
                        bundle_payload = audit.open_bundle_via_gui(str(bundle_dir), dataset_id)
                        audit.verify_science(bundle_payload)
                        audit.test_selection_and_sorting(bundle_payload)
                        audit.test_visibility_and_camera(bundle_payload)
                        audit.test_dialogs(bundle_payload)
                        audit.test_labels_and_chain_ui(bundle_payload)
                        audit.test_export_links_and_qc(bundle_payload)
                        if bundle_payload["analysis"]["tunnel_count"] <= 5:
                            audit.test_controls_and_exports(bundle_payload)
                        audit.capture(
                            bundle_payload, prefix="09B3", label=str(meta["bundle_id"])
                        )
                        evidence["bundles"].append(
                            {
                                "dataset_id": dataset_id,
                                "bundle_id": meta["bundle_id"],
                                "label": meta.get("label"),
                                "tunnel_count": bundle_payload["analysis"]["tunnel_count"],
                                "structure_formats": bundle_payload["validation"].get(
                                    "structure_formats"
                                ),
                                "bundle_manifest_sha256": bundle_payload["bundle"][
                                    "manifest_sha256"
                                ],
                            }
                        )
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
