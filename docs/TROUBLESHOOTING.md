# Troubleshooting — Tunnelome Workbench Demonstrator (`v0.1.0-alpha.3`)

| Symptom | Cause | Fix |
|---|---|---|
| Linux: `Tunnelome Workbench needs Python 3.11 or newer` | No suitable `python3` on `PATH` | `sudo apt install python3`, or set `TUNNELOME_PYTHON=/path/to/python3.11` and rerun the launcher. |
| Windows: launcher says it needs Python | The `runtime\` folder is missing (partial extraction) | Extract the complete ZIP, keeping `runtime\python\` next to `Start_Tunnelome_Workbench.bat`. Alternatively install Python 3.11+ from python.org with *Add python.exe to PATH*. |
| `ERROR: port 8000 on 127.0.0.1 is already in use` (launcher exits with code 2) | Another Tunnelome Workbench window or program is listening on the port | Close the other program or start with another port: `Start_Tunnelome_Workbench.bat --port 8010` or `./start_tunnelome_workbench.sh --port 8010`, then open `http://127.0.0.1:8010/`. |
| Browser does not open automatically | Default-browser hand-off blocked, or `TUNNELOME_NO_BROWSER=1` is set | Manually open the URL printed in the console (default `http://127.0.0.1:8000/`). |
| 3D scene stays blank / `WebGL` errors | Hardware acceleration disabled or outdated browser | Use a current Chrome, Edge or Firefox; enable hardware acceleration; update GPU drivers. The 2D table, plots and heatmap still work without WebGL. |
| Windows SmartScreen: "Windows protected your PC" | Unsigned batch script downloaded from the internet | Choose *More info → Run anyway* (the launcher is a plain-text `.bat` you can inspect in Notepad). |
| Antivirus flags `runtime\python\python.exe` | Bundled third-party runtime | It is the unmodified official `python-3.11.7-embed-amd64.zip` from python.org; compare its source SHA256 with `runtime/python/RUNTIME_INFO.txt` and `PACKAGE_INFO.json`. |
| `verify_package.py` prints `MISSING` or `MISMATCH` | Incomplete or modified download | Re-download the ZIP, compare its SHA256 with the published `.sha256` file, and extract again with a standard unzip tool. |
| CYP3A4: *Dataset setup required* or HTTP 409 | Genuine fixtures are not distributed | Start with `--cyp3a4-root <extracted Task 06 package root>` or set `TUNNELOME_EXTERNAL_FIXTURES_DIR`. The root must contain `examples/cyp3a4_ensemble/manifest.json`. |
| CYP3A4: "Aligned structure hash/size mismatch" | Fixture files changed or the wrong folder was selected | Point `--cyp3a4-root` at the verified Task 06 archive extracted with `verify_package.py` passing (79/79 files). |
| CYP3A4: `Core validation rejected cyp3a4: ... SHA256 mismatch for fixtures/...: expected ..., got ...` | A manifest-referenced fixture was modified or is from another archive | The message names the affected relative file and both SHA-256 values (local paths are sanitized). Restore the verified Task 06 archive; no partial dataset is shown. |
| CYP3A4: `No examples/cyp3a4_ensemble/manifest.json found` | `--cyp3a4-root` points at a parent/child folder rather than the package root | Point it at the folder that directly contains `examples\cyp3a4_ensemble\manifest.json` (see the sidebar hint or **?** Help for exact commands). |
| Console closes immediately after an error (Windows) | Launcher pauses on non-zero exit | Read the message above the `Press any key` prompt; it names the failing step. |
| Server stops when the console window closes | The server runs in the foreground of that window | Keep the console window open while using the workbench; stop with `Ctrl+C` when finished. |
| Firewall prompt appears | Windows Firewall noticed the loopback listener | The server binds only `127.0.0.1` (loopback). Allowing local-only access is sufficient; nothing is exposed to the network. |

## Still stuck?

- Confirm the package is intact: `python3 verify_package.py` in the extracted folder.
- Confirm the runtime from a terminal: `python3 -m tunnelome_gui --help` (Linux) or `runtime\python\python.exe -m tunnelome_gui --help` (Windows).
- Run the bundled self-contained tests from the extracted folder: `python3 -m unittest discover -s tests -v` (37 intentional skips for non-distributed genuine fixtures).
