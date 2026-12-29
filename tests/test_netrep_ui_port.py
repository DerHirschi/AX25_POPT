"""NETX S2 (bbs_netx.md 3.4, 6.4): AreaContract of core/netrep/ui_port.py (core/ui_port/REGISTRIEREN.md 3).
The store of the queries is a temporary one (never the data folder of the runner). Invented calls only."""
import shutil
import tempfile
import unittest
from unittest import mock

from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

from core.netrep.store import NetRepStore


class TestNetrepUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.netrep.ui_port'
    AREA = 'netrep'
    SAMPLE_ARGS = {'call': 'MD2BBS', 'kind': 'status_m', 'period': ''}

    def make_core(self):
        folder = tempfile.mkdtemp(prefix='popt_netrep_c_')
        self.addCleanup(shutil.rmtree, folder, True)
        store = NetRepStore(folder)
        store.put('MD2BBS', 'status_m', '2026-12', '2027-01-01T03:00Z', {'call': 'MD2BBS', 'ports': '2'})
        patch = mock.patch('core.netrep.store.get_store', return_value=store)
        patch.start()
        self.addCleanup(patch.stop)
        core = fake_core()
        core.get_bbs = lambda: None             # no BBS: reader state None
        return core


if __name__ == '__main__':
    unittest.main()
