"""Give each launcher test its own throwaway application state (19B-D02).

Without this, a test run that forgets ``TUNNELOME_STATE_DIR`` writes synthetic
entries into the real per-user ``launcher.log``.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


def isolate_launcher_state(case: unittest.TestCase) -> Path:
    """Redirect every launcher state location for the duration of ``case``."""
    temporary = tempfile.TemporaryDirectory(
        prefix="tunnelome-test-state-", ignore_cleanup_errors=True
    )
    case.addCleanup(temporary.cleanup)
    root = Path(temporary.name).resolve()
    environment = mock.patch.dict(os.environ, {
        "TUNNELOME_STATE_DIR": str(root / "state"),
        # The per-user fallbacks, in case a test removes the variable above.
        "LOCALAPPDATA": str(root / "localappdata"),
        "XDG_STATE_HOME": str(root / "xdg-state"),
        "TUNNELOME_NO_DIALOGS": "1",
    })
    environment.start()
    # Cleanups run last-in first-out: restore the environment, then delete.
    case.addCleanup(environment.stop)
    return root / "state"


class IsolatedStateTestCase(unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.isolated_state_dir = isolate_launcher_state(self)
