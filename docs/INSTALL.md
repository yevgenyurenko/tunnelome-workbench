# Installation — Tunnelome Workbench Demonstrator (`v0.1.0-alpha.3`)

Tunnelome Workbench is a read-only, loopback-only local scientific viewer. The downloadable demonstrator is self-contained: **no Node.js, npm, Conda, Python package installation, API key, paid service or internet connection is required** once extracted. Windows uses the bundled Python runtime; Linux uses a standard Python 3.11+ interpreter (standard library only).

## 1. Verify the download (recommended)

From the extracted `Tunnelome_Workbench_v0.1.0-alpha.3` folder:

```bash
python3 verify_package.py
# equivalent on Linux:  sha256sum -c SHA256SUMS.txt
```

Expected output: `PACKAGE VERIFIED: <N>/<N> listed files match SHA256SUMS.txt; zero mismatches`. The SHA256 of the ZIP itself is published next to the download (`Tunnelome_Workbench_v0.1.0-alpha.3_Demonstrator.zip.sha256`).

## 2. Windows 10/11 (64-bit) — nothing to install

1. Extract the complete ZIP (right-click → *Extract All…*). Keep `runtime\` next to the launchers.
2. Double-click **`Start_Tunnelome_Workbench.bat`**.
3. The launcher uses the bundled, unmodified Python 3.11.7 embeddable runtime (`runtime\python\`, PSF license) and opens **http://127.0.0.1:8000/** in your default browser.
4. Stop the server with `Ctrl+C` in the console window or by closing that window.

If the port is already occupied, the launcher prints `ERROR: port 8000 on 127.0.0.1 is already in use` with a `--port` example and exits with code 2; close the other instance or choose another port. The interface is verified at 1366×768 and 1920×1080 with all text at 11 px or larger.

If the `runtime\` folder is missing, the launcher automatically falls back to a system Python 3.11+ (`py -3.x` or `python`) and prints instructions if neither exists. Options are forwarded: `Start_Tunnelome_Workbench.bat --port 8010`. Set `TUNNELOME_NO_BROWSER=1` to suppress automatic browser opening.

## 3. Linux (x86_64)

```bash
sudo apt install python3        # only if Python 3.11+ is not already present (Debian/Ubuntu)
chmod +x start_tunnelome_workbench.sh
./start_tunnelome_workbench.sh
```

The launcher finds `python3.14` down to `python3.11`, then `python3`/`python`, requires version ≥ 3.11 and opens **http://127.0.0.1:8000/**. Override with `TUNNELOME_PYTHON=/path/to/python3`. Mol* 4.18.0 and Plotly.js 2.35.3 are vendored locally; Python uses only the standard library.

## 4. Manual launch (any platform)

```bash
python3 -m tunnelome_gui --host 127.0.0.1 --port 8000 --open-browser
```

## 5. Optional: authorized CYP3A4 dataset (not distributed)

Genuine CYP3A4 structures and derived outputs are **not** included in the downloaded package (redistribution permission has not been established). Authorized collaborators holding the verified Task 06 archive can load it locally:

```bash
# Linux
./start_tunnelome_workbench.sh --cyp3a4-root /path/to/extracted_task06_package
# Windows
Start_Tunnelome_Workbench.bat --cyp3a4-root C:\path\to\extracted_task06_package
```

Then select *CYP3A4 comparative ensemble* and press **Load dataset**. The same root can be provided through `TUNNELOME_EXTERNAL_FIXTURES_DIR`. See `docs/EXTERNAL_FIXTURES.md` and `docs/GUI.md`.

## 6. Supported platforms

| Platform | Launcher | Requirement |
|---|---|---|
| Windows 10/11 x64 | `Start_Tunnelome_Workbench.bat` | none (Python 3.11.7 runtime bundled) |
| Linux x86_64 | `start_tunnelome_workbench.sh` | system Python ≥ 3.11 (standard library only) |
| Browser | any current WebGL-capable browser (Chrome, Edge, Firefox) | — |

## 7. Security acceptance note for the beta.2 source candidate

On POSIX, the desktop launcher tests verify mode `0700` for the per-user state directory and `0600` for `instance.json`, which contains the per-session shutdown token. These POSIX mode checks do **not** inspect Windows NTFS ACLs. Native Windows acceptance must confirm that the state directory and token file are readable only by the intended current user (and required system principals). Until that platform-specific check is performed, Windows session-token ACL acceptance is **NOT RUN**, not inferred from `os.open(..., 0o600)` or a Linux test.

Next: [QUICKSTART.md](QUICKSTART.md) · Problems: [TROUBLESHOOTING.md](TROUBLESHOOTING.md)
