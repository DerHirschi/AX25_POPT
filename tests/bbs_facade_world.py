"""
Test helper (Fern-GUI S2 order 6): the real BBS facade (bbs/bbs_ui_port.py) over the fake core of the S2 facade
tests, with a BBS of the test's choice. A window gets owner() - something gui.guiMain.ui_access finds a UiClient
in - and the test turns the core's tasker with pump(). No Tk here.

    world = FacadeWorld(self, bbs)          # bbs: a mock with what the handlers read
    dlg = Window(root, world.owner())
    world.pump()                            # snapshots, fast jobs, events in this thread
"""
import threading
from types import SimpleNamespace
from unittest import mock

import bbs.bbs_ui_port  # noqa: F401  (registers the bbs.* names)
from core.ui_port import LocalClient
from test_ui_port_s2_facade import fake_core, tasker_round


class FacadeWorld:
    def __init__(self, test, bbs, role='admin'):
        self.bbs = bbs
        if isinstance(bbs, mock.Mock):          # the other bbs.* snapshots: empty, not a Mock
            bbs.get_status_snapshot.return_value = {}
            bbs.sevenplus_inbox.return_value.files.return_value = []
            bbs.sevenplus_inbox.return_value.pending.return_value = []
        self.core = fake_core()
        test.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.get_bbs = lambda: self.bbs
        self.client = LocalClient(self.core, role=role)
        test.addCleanup(self.client.close)
        tasker_round(self.core)

    def owner(self):
        return SimpleNamespace(ui_client=self.client)

    def pump(self, rounds: int = 2):
        for _ in range(rounds):
            tasker_round(self.core)
