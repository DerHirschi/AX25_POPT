"""
A12 / PRIO 169: the AreaContract of core.ui_port.history (pre.get / pre.set; core/ui_port/REGISTRIEREN.md 3) - the
names, docs, roles and the net release (DEV-Security review D1-D4 of A12), plain and wire answers. The behaviour
is in tests/test_history_a12.py.
"""
import shutil
import tempfile
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from core.ui_port import history as H
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract


class TestHistoryContract(AreaContract, unittest.TestCase):
    MODULE = 'core.ui_port.history'
    AREA = 'pre'
    SAMPLE_ARGS = {'ch_id': 1, 'text': 'MD2ABC de MD1ABC'}

    def make_core(self):
        folder = tempfile.mkdtemp(prefix='popt_hist_c_')
        self.addCleanup(shutil.rmtree, folder, True)
        core = fake_core()
        hist = H.start(core, folder)
        self.addCleanup(hist.stop)
        return core


if __name__ == '__main__':
    unittest.main()
