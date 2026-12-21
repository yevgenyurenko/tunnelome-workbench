# Quick-start tutorial — Tunnelome Workbench Demonstrator (`v0.1.0-alpha.2`)

This tutorial uses the bundled, non-biological **Synthetic benchmark (9SY1 / 9SY2)**, which loads automatically and needs no external data.

![Tunnelome Workbench showing the bundled synthetic benchmark](assets/07B_workbench_synthetic.png)

## Step 1 — Launch

- **Windows:** double-click `Start_Tunnelome_Workbench.bat`.
- **Linux:** run `./start_tunnelome_workbench.sh`.

A console window lists the local URL (`http://127.0.0.1:8000/`) and your browser opens it. The application is loopback-only: nothing is uploaded and no internet connection is used.

## Step 2 — Read the three synchronized panels

1. **Tunnel explorer (left):** each tunnel has a colour, an eye button and its structure/member identity.
2. **Mol* 3D scene (center):** aligned protein structures, coloured tunnel centerlines and bottleneck markers.
3. **Analytics (right/below):** sortable metrics table, *Radius vs geometric arc length* plot and the pairwise symmetric Hausdorff distance heatmap.

## Step 3 — Select and synchronize

Click any tunnel name in the explorer, a table row, a radius trace or a heatmap cell. Every view follows: the selected centerline is emphasized in Mol* and the metrics table row is marked selected. Clicking a tunnel directly in the 3D scene selects the same tunnel in all analytical views.

## Step 4 — Inspect metrics and sorting

Click a metrics-table header (for example *Centerline length*) to sort; click again to reverse. Centerline lengths and arc lengths are in ångström (Å). Stored MOLE radii/distances and the bottleneck radius are shown in **unverified source units** and are never converted.

## Step 5 — Control visibility and camera

Use the eye button or **Hide all / Show all** for individual tunnels, and the checkboxes to toggle aligned structures, centerlines or bottleneck markers. **Reset camera** fits the whole scene; **Focus selected** zooms to the selected tunnel (a hidden selection gives guidance instead of failing).

## Step 6 — Open provenance

Press **Scientific provenance** to see member identity, shared alignment reference, transform direction, association/QC status, relative source paths and full SHA256 records.

![Scientific provenance dialog for the synthetic benchmark](assets/07B_provenance_synthetic.png)

## Step 7 — Optional: load the genuine CYP3A4 dataset locally

Genuine fixtures are not distributed. With an authorized Task 06 extraction on disk, start with `--cyp3a4-root <folder>` (see [INSTALL.md](INSTALL.md)), choose **CYP3A4 comparative ensemble** and press **Load dataset**. The loader verifies schema 1.1, member identity, shared alignment reference and aligned-structure SHA256 before anything is shown; a rejected load keeps the validated synthetic dataset and explains the problem. Without configuration, the selector explains exactly how to enable it.

## Step 8 — Stop

Press `Ctrl+C` in the console window or close it. No data was modified or uploaded.

**Scientific boundary:** geometric similarity is not biological equivalence. The viewer performs no tunnel detection, alignment, resampling, clustering, consensus inference or unit conversion. See [GUI.md](GUI.md) for all controls and unit contracts.
