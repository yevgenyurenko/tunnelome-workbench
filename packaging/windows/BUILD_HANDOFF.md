# 14A-P: finish the Windows installer (local agent)

Scope: compile the installer and run native checks. Do not change application code.
Nothing below has been run on Windows.

## Prerequisites
- 64-bit Windows 10/11, Git, Python 3.11+ (build tool only; not shipped)
- Inno Setup 6 (6.3 or later, for `x64compatible`): https://jrsoftware.org/isdl.php
- https://www.python.org/ftp/python/3.11.7/python-3.11.7-embed-amd64.zip
  SHA256 a5288b63b6218902e9184d75b5ab2aaa1d37b8aa57098193464d6a48aba01496
  (the builder refuses any other bytes)

## Build (PowerShell, in the folder holding this handoff)
    git clone -c core.autocrlf=false -b task/14ap-packaging 14AP_Packaging_Source.bundle tw
    cd tw
    python packaging\build_windows_installer.py --runtime-archive C:\path\python-3.11.7-embed-amd64.zip --output-dir C:\tw-out
    git status --short      # must be empty
Add `--iscc "C:\...\ISCC.exe"` if the compiler is not found.

Expected output: C:\tw-out\Tunnelome_Workbench_0.1.0-beta.4_Setup.exe (unsigned) and its .sha256.

## Verify the payload equals the delivered DEB
    python packaging\verify_payload.py C:\tw-out\windows_stage ..\14AP_Payload_Manifest.json
Expected: `PASS`.

## Native checks (record PASS / FAIL / NOT RUN)
1. Per-user install without admin; path with spaces.
2. Start Menu entries, optional desktop shortcut, icon.
3. Launch: browser opens, control window appears, no Python or PowerShell needed.
4. Open demo A, B, C2 from %LOCALAPPDATA%\Programs\Tunnelome Workbench\demos; 3D view (hardware WebGL), properties, export.
5. Stop & Exit; `GET http://127.0.0.1:8000/api/health` then fails.
6. Put a marker file in the install folder and one in Documents; uninstall with the app running and closed;
   both markers and exports survive.
7. NTFS ACL of %LOCALAPPDATA%\TunnelomeWorkbench (instance.json).
8. `dir /s /b *.pyc` in the fresh install, before first launch: none.
Do not disable SmartScreen or antivirus. Do not claim signing.
