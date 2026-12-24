"""Sequential real-browser regression for Task 14A dataset-label XSS and CSP."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.test_dataset_bundle import _prepared_manifest
from tunnelome_core.dataset_bundle import create_bundle
from tunnelome_gui.server import create_server


def available_mib() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--executable-path")
    parser.add_argument("--min-available-mib", type=int, default=4096)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    available = available_mib()
    evidence = {"status": "blocked", "available_mib": available,
                "required_mib": args.min_available_mib, "checks": []}
    if available < args.min_available_mib:
        (args.output_dir / "security_browser.json").write_text(json.dumps(evidence, indent=2) + "\n")
        print(f"BROWSER BLOCKED: {available} MiB available")
        return 2

    server = create_server(port=0, repo_root=ROOT)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    errors = []
    requests = []
    try:
        with tempfile.TemporaryDirectory() as temporary, sync_playwright() as playwright:
            manifest, report, _root = _prepared_manifest(Path(temporary))
            payload = 'Prepared <img src=x onerror="window.__datasetLabelXss=1">'
            bundle = Path(temporary) / "bundle"
            create_bundle(manifest, bundle, report_path=report,
                          bundle_id="xss-14a", label=payload)
            browser = playwright.chromium.launch(
                executable_path=args.executable_path, headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            context = browser.new_context(viewport={"width": 1600, "height": 1000})
            page = context.new_page()
            page.add_init_script("window.__datasetLabelXss=0")
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda message: errors.append(message.text)
                    if message.type == "error" else None)
            page.on("request", lambda request: requests.append(request.url))
            page.route("**/*", lambda route: route.continue_()
                       if route.request.url.startswith((base, "data:", "blob:")) else route.abort())
            response = page.goto(base, wait_until="domcontentloaded")
            page.wait_for_function("() => tunnelomeApp.state.payload && !tunnelomeApp.state.loading")
            page.click("#open-prepared")
            page.fill("#bundle-path", str(bundle))
            page.click("#open-bundle-submit")
            page.wait_for_function("""() => tunnelomeApp.state.payload.dataset.id==='bundle:xss-14a' &&
              !tunnelomeApp.state.loading && tunnelomeApp.state.visibility && document.getElementById('notice').hidden""")
            checks = [
                (page.evaluate("window.__datasetLabelXss") == 0, "label script did not execute"),
                (page.locator("#dataset-select img").count() == 0, "label creates no injected element"),
                (payload in page.locator("#dataset-select").inner_text(), "label remains literal visible text"),
                ("script-src 'self'" in response.headers.get("content-security-policy", ""), "restrictive CSP present"),
                (not errors, "no browser, JavaScript or WebGL errors"),
                (all(url.startswith((base, "data:", "blob:")) for url in requests), "offline loopback requests only"),
            ]
            evidence["checks"] = [{"name": name, "status": "pass" if ok else "fail"}
                                  for ok, name in checks]
            evidence["console_errors"] = errors
            evidence["browser_version"] = browser.version
            evidence["literal_label"] = page.locator("#dataset-select").inner_text()
            page.screenshot(path=str(args.output_dir / "14A_XSS_Regression.png"), full_page=True)
            context.close()
            browser.close()
            evidence["status"] = "pass" if all(ok for ok, _name in checks) else "fail"
    except Exception as error:
        evidence["status"] = "fail"
        evidence["error"] = str(error)
        evidence["console_errors"] = errors
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        (args.output_dir / "security_browser.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"SECURITY BROWSER {evidence['status'].upper()}")
    return 0 if evidence["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
