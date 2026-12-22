# Quick-start tutorial — Tunnelome Workbench Demonstrator (`v0.1.0-alpha.3`)

This tutorial uses the bundled, non-biological **Synthetic benchmark (9SY1 / 9SY2)**, which loads automatically and needs no external data.

> **New in `v0.1.0-alpha.3`:** reliable **Reset camera** to the fitted scene after any rotation/zoom, clean 1366×768 layout with no footer overlap, all text at 11 px or larger, a fully visible metrics table at both 1366×768 and 1920×1080, actionable occupied-port and SHA-256 validation messages, and a visible genuine-data setup hint when CYP3A4 is not configured. Scientific data, units, provenance and offline behaviour are unchanged.

![Tunnelome Workbench showing the bundled synthetic benchmark](assets/07B_workbench_synthetic.png)

## Step 1 — Launch

- **Windows:** double-click `Start_Tunnelome_Workbench.bat` (no Python installation needed; the bundled Python 3.11.7 runtime is used automatically). To use another port, run `Start_Tunnelome_Workbench.bat --port 8010` from a command prompt.
- **Linux:** run `./start_tunnelome_workbench.sh`.

A console window lists the local URL (`http://127.0.0.1:8000/`) and your browser opens it. If that port is already occupied, the launcher prints an actionable `ERROR: port ... is already in use` message and suggests a `--port` alternative instead of starting a second broken server. The application is loopback-only: nothing is uploaded and no internet connection is used.

## Step 2 — Read the three synchronized panels

1. **Tunnel explorer (left):** each tunnel has a colour, an eye button and its structure/member identity.
2. **Mol* 3D scene (center):** aligned protein structures, coloured tunnel centerlines and bottleneck markers.
3. **Analytics (right/below):** sortable metrics table, *Radius vs geometric arc length* plot and the pairwise symmetric Hausdorff distance heatmap.

## Step 3 — Select and synchronize

Click any tunnel name in the explorer, a table row, a radius trace or a heatmap cell. Every view follows: the selected centerline is emphasized in Mol* and the metrics table row is marked selected. Clicking a tunnel directly in the 3D scene selects the same tunnel in all analytical views.

## Step 4 — Inspect metrics and sorting

Click a metrics-table header (for example *Centerline length*) to sort; click again to reverse. Centerline lengths and arc lengths are in ångström (Å). Stored MOLE radii/distances and the bottleneck radius are shown in **unverified source units** and are never converted.

## Step 5 — Control visibility and camera

Use the eye button or **Hide all / Show all** for individual tunnels, and the checkboxes to toggle aligned structures, centerlines or bottleneck markers. **Reset camera** reliably restores the fitted whole-scene view (including after rotation, wheel zoom and Focus selected; the fitted view is recalculated for every dataset load). **Focus selected** zooms to the selected tunnel (a hidden selection gives guidance instead of failing).

## Step 6 — Open provenance

Press **Scientific provenance** to see member identity, shared alignment reference, transform direction, association/QC status, relative source paths and full SHA256 records.

![Scientific provenance dialog for the synthetic benchmark](assets/07B_provenance_synthetic.png)

## Step 7 — Optional: load the genuine CYP3A4 dataset locally

Genuine fixtures are **not distributed** (redistribution permission is not established). Authorized collaborators holding the verified Task 06 archive can enable the genuine CYP3A4 dataset locally:

1. Extract the Task 06 review package and verify it: `runtime\python\python.exe verify_package.py` (expected `79/79` payloads, zero mismatches).
2. Launch the workbench with that folder:
   - **Windows:** `Start_Tunnelome_Workbench.bat --cyp3a4-root C:\path\to\extracted_Task06_package`
   - **Linux:** `./start_tunnelome_workbench.sh --cyp3a4-root /path/to/extracted_task06_package`
   - or set `TUNNELOME_EXTERNAL_FIXTURES_DIR` to the same root before launching.
3. Select **CYP3A4 comparative ensemble** and press **Load dataset**.

While CYP3A4 is not configured, the dataset selector shows `— setup required`, a hint in the sidebar states that genuine data is not bundled and names the `--cyp3a4-root` option, and the **?** Help dialog lists both Windows and Linux commands. The loader verifies schema 1.1, member identity, shared alignment reference and aligned-structure SHA256 before anything is shown; a rejected load keeps the validated synthetic dataset and reports the sanitized reason (including the affected relative file and expected/actual SHA-256 when a fixture was modified).

## Step 8 — Stop

Press `Ctrl+C` in the console window or close it. No data was modified or uploaded.

**Layout and readability:** the three-column workbench is verified at 1920×1080 and 1366×768. All labels, unit badges, table cells, annotations and footer text render at 11 px or larger; the metrics table shows every row of the five-structure CYP3A4 ensemble without internal scrolling; the footer never overlaps panels.

**Scientific boundary:** geometric similarity is not biological equivalence. The viewer performs no tunnel detection, alignment, resampling, clustering, consensus inference or unit conversion. See [GUI.md](GUI.md) for all controls and unit contracts.
