"""NETX S2 (bbs_netx.md 3.4, 6.4): AreaContract of core/netrep/ui_port.py (core/ui_port/REGISTRIEREN.md 3).
The store of the queries is a temporary one (never the data folder of the runner). Invented calls only."""
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from test_ui_port_s2_facade import fake_core, tasker_round
from ui_port_area_check import AreaContract

from core.netrep import ui_port as up

from core.netrep.store import NetRepStore


class TestNetrepUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.netrep.ui_port'
    AREA = 'netrep'
    SAMPLE_ARGS = {'call': 'MD2BBS', 'kind': 'status_m', 'period': ''}

    def make_core(self):
        folder = tempfile.mkdtemp(prefix='popt_netrep_c_')
        self.addCleanup(shutil.rmtree, folder, True)
        store = NetRepStore(folder, clock=lambda: 1798761600.0)     # 2027-01-01: the gens are not ahead
        store.put('MD2BBS', 'status_m', '2026-12', '2027-01-01T03:00Z', {'call': 'MD2BBS', 'ports': '2'})
        patch = mock.patch('core.netrep.store.get_store', return_value=store)
        patch.start()
        self.addCleanup(patch.stop)
        core = fake_core()
        core.get_bbs = lambda: None             # no BBS: reader state None
        return core


class TestNetMask(unittest.TestCase):
    """ SECURITY>BBS-105: data of other stations, address-like values '***' for a network client only """
    DATA = {'call': 'MD2BBS', 'bbs': 'box.example.org', 'via': '203.0.113.5', 'h': 'MD2BBS.#AB.DEU.EU',
            'fr.1': 'DEU.EU,R,MD3BBS,3,2,17', 'fr.2': 'host.example,B,198.51.100.7,1,0,4', 'ports': '2'}

    def setUp(self):
        folder = tempfile.mkdtemp(prefix='popt_netrep_m_')
        self.addCleanup(shutil.rmtree, folder, True)
        store = NetRepStore(folder, clock=lambda: 1798761600.0)     # 2027-01-01: the gens are not ahead
        self.assertEqual(store.put('MD2BBS', 'status_m', '2026-12', '2027-01-01T03:00Z', self.DATA, via='MD9VIA'),
                         'stored')
        patch = mock.patch('core.netrep.store.get_store', return_value=store)
        patch.start()
        self.addCleanup(patch.stop)
        self.core = fake_core()
        self.core.get_bbs = lambda: None
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        tasker_round(self.core)

    def answer(self, client, name, **args):
        return AreaContract._slow_result(self, self.core, client, name, args)

    def test_remote_masked_local_as_stored(self):
        from core.ui_port import LocalClient
        from core.ui_port.client import NetSession
        local = self.answer(LocalClient(self.core), 'netrep.get', call='MD2BBS')
        self.assertEqual(local['data'], self.DATA)
        net = NetSession(self.core, 'admin')
        remote = self.answer(net, 'netrep.get', call='MD2BBS')['data']
        self.assertEqual(remote['bbs'], '***')
        self.assertEqual(remote['via'], '***')
        self.assertEqual(remote['fr.2'], '***,B,***,1,0,4')
        self.assertEqual((remote['h'], remote['fr.1'], remote['call']), ('MD2BBS.#AB.DEU.EU', 'DEU.EU,R,MD3BBS,3,2,17',
                                                                          'MD2BBS'))
        listed = self.answer(net, 'netrep.list')
        self.assertEqual(listed['stations'][0]['call'], 'MD2BBS')
        self.assertNotIn('203.0.113.5', str(listed) + str(remote))

    def test_unknown_client_counts_as_remote(self):
        self.assertTrue(up._remote(self.core, 'no-such-client'))
        self.assertEqual(up.mask_addresses({'a': ['203.0.113.5', 'DEU.EU', 'deu.eu', '2001:db8::1']}),
                         {'a': ['***', 'DEU.EU', '***', '***']})


if __name__ == '__main__':
    unittest.main()
