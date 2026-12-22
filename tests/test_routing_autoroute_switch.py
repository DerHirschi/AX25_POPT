"""Global AutoRoute switch (GUI-103): routing['auto']['enabled'], engine.set_autoroute() /
autoroute_on(), CLI ROUTING AUTO ON|OFF. Off counts like port mode 0 on every port; the port
modes stay stored and apply again at once when switched on."""
import copy
import unittest
from unittest.mock import MagicMock

from ax25.ax25_netrom import codec
from core.routing.admin import RoutingAdmin
from core.routing.cli_view import show_auto
from core.routing.config import normalize_auto_cfg, normalize_routing_cfg, getNew_routing_cfg
from core.routing.constants import NETROM
from gui.routing import auto_model as am
from tests.log_assert import assert_no_logs
from tests.test_routing_auto import OWN, LOCS, drain
from tests.test_routing_config_check import draft, FakeCfg
from tests.test_routing_sim import RoutingSimBase, FakeConn


class TestSwitchConfig(unittest.TestCase):
    def test_factory_on_and_old_configs_unchanged(self):
        self.assertIs(getNew_routing_cfg()['auto']['enabled'], True)
        self.assertIs(normalize_routing_cfg({'version': 2})['auto']['enabled'], True)
        self.assertIs(normalize_auto_cfg(dict(ports={0: 4}))['enabled'], True)     # stored before the switch

    def test_off_is_kept_with_the_port_modes(self):
        cfg = normalize_auto_cfg(dict(enabled=False, ports={0: 4, 2: 1}))
        self.assertIs(cfg['enabled'], False)
        self.assertEqual(cfg['ports'], {0: 4, 2: 1})

    def test_cli_view(self):
        self.assertTrue(show_auto(dict(cfg=dict(enabled=True, ports={0: 4}))).startswith('Autorouting: P0='))
        self.assertTrue(show_auto(dict(cfg=dict(enabled=False, ports={0: 4}))).startswith(
            'Autorouting: OFF (global switch; ports P0='))

    def test_reason_text(self):
        self.assertIn('off', am.REASONS)
        self.assertEqual(am.reason_text(lambda k: k, 'off'), 'rt_auto_reason_off')


class TestSwitchEngine(RoutingSimBase):
    def setUp(self):
        super().setUp()
        self.a.auto.locate = lambda call: (OWN, LOCS.get(call.split('-')[0], ''))
        self.a.auto.configure(dict(ports={0: 4}, max_km=100, unknown=False))

    def switch(self, on):
        auto = dict(self.a.auto.cfg, enabled=on)
        self.a.auto.configure(auto)

    def incoming(self, call):
        conn = FakeConn(self.a, 'AAA', call)
        conn.is_incoming_conn = True
        return conn

    def test_off_refuses_with_its_own_reason(self):
        self.switch(False)
        self.assertFalse(self.a.autoroute_on())
        self.assertIsNone(self.a.auto.link_type(0, 0xCF))
        self.assertEqual(self.a.auto.decide('NEAR1', 0, 0xCF)[:2], (None, 'off'))
        conn = self.incoming('NEAR1')
        self.assertIs(self.a.claim_auto_link(conn, 0xCF, b'\xffL3RTT'), False)   # dropped, not for the CLI
        drain(self.a)
        self.assertIsNone(self.a.db.find_peer('NEAR1', 0))
        self.assertEqual(self.a.auto.snapshot()['refused'][0]['reason'], 'off')
        # switched on again: the still connected station is decided again with the stored port mode
        conn.l3_state_id = 5
        self.switch(True)
        self.assertTrue(self.a.autoroute_on())
        self.assertEqual([(c, t) for c, _, _, t, _ in self.a.auto.recheck()], [(conn, NETROM)])

    def test_off_removes_auto_links_port_modes_stay(self):
        self.a.claim_auto_link(self.incoming('NEAR1'), 0xCF)
        drain(self.a)
        configured = [p for p in self.a.db.peers if not p.auto]
        self.switch(False)
        self.assertEqual(len(self.a.auto.merge(configured)), len(configured))
        self.assertFalse(self.a.auto.peers)
        self.assertEqual(self.a.auto.cfg['ports'], {0: 4})

    def test_nodes_broadcast_while_off_is_silent(self):
        self.switch(False)
        payload = codec.encode_nodes_broadcast('NEAR', [])
        self.a._handle(('ui', 0, dict(from_call_str='NEAR1', to_call_str='NODES', payload=payload)))
        self.assertIsNone(self.a.db.find_peer('NEAR1', 0))
        self.assertEqual(self.a.auto.snapshot()['refused'], [])   # no refusal per NODES broadcast
        self.switch(True)
        self.a._handle(('ui', 0, dict(from_call_str='NEAR1', to_call_str='NODES', payload=payload)))
        self.assertTrue(self.a.db.find_peer('NEAR1', 0).auto)


class TestSwitchAdmin(unittest.TestCase):
    def setUp(self):
        self.eng = MagicMock()
        self.eng.popt = None
        self.eng.auto.cfg = normalize_auto_cfg(dict(ports={2: 4}))
        self.cfg = FakeCfg(draft(auto=dict(ports={2: 4})))
        self.admin = RoutingAdmin(self.eng)
        self.admin._cfg = lambda: self.cfg

    def test_off_is_saved_and_read_at_once(self):
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assertTrue(self.admin.auto_enable(False, 'GUI'))
        self.assertIn('Routing: autoroute globally off by GUI', '\n'.join(logs.output))
        self.assertIs(self.cfg.routing['auto']['enabled'], False)
        self.assertEqual(self.cfg.routing['auto']['ports'], {2: 4})
        self.assertIs(self.eng.auto.cfg['enabled'], False)          # the switch sees it before the reload
        self.eng.reload_config.assert_called_once_with()            # no wait: the Tk thread calls it

    def test_unchanged_does_nothing(self):
        with assert_no_logs(self, 'PoPT', 'INFO'):
            self.assertFalse(self.admin.auto_enable(True, 'GUI'))
        self.eng.reload_config.assert_not_called()

    def test_untouched_editor_keeps_the_switch(self):
        base = self.cfg.get_routing_cfg()
        self.admin.auto_enable(False, 'GUI')                          # switch meanwhile
        new = copy.deepcopy(base)
        new['alias'] = 'NEWAL'
        new['auto'] = am.collect_auto(new['auto'], {}, dict(max_links=str(base['auto']['max_links'])))
        result = self.admin.apply_config(new, base=base)
        self.assertIs(self.cfg.routing['auto']['enabled'], False)
        self.assertEqual(result['overwritten'], [])


if __name__ == '__main__':
    unittest.main()
