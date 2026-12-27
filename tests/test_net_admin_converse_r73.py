import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R73 SOLL S1 (GUI audit, SECURITY>KOORDINATION-593): converse is a network endpoint area (NET_AREAS).

From the net a remote admin may (N172) switch on the host links, the TCP server (listen, bind, port), set a
partner's address and port or to_radio - but each with a notice and, with gui.step_up, the password. Turning the
host links or the TCP server off stays free (CLOSE_ALWAYS). Other converse fields (guard, admins, rates) stay as
any setting. The config import keeps its own protection (cfg_transfer), LOCAL_FIELDS is unchanged.
Addresses RFC 5737, calls MD<n>xxx; nothing is written to data/.
"""
import copy
import unittest
from unittest import mock

from core.ui_port import net_admin as N
from core.ui_port import secret_gate
from core.ui_port.commands import CommandRefused
from test_ui_port_net_admin_r69 import Base

STORED = {'rate_lines': 20, 'host_enabled': True, 'tcp_listen': True, 'tcp_bind': '127.0.0.1',
          'tcp_listen_port': 3600, 'admins': ['MD1ADM'],
          'host_links': [{'call': 'MD2CNV', 'way': 'tcp', 'addr': '192.0.2.10', 'tcp_port': 3600,
                          'to_radio': False}]}


class TestTables(unittest.TestCase):
    def test_converse_is_an_endpoint_area(self):
        self.assertIn('converse', N.NET_AREAS)
        self.assertEqual(N.NET_EXTRA_FIELDS['converse'],
                         {'host_enabled', 'tcp_listen', 'tcp_bind', 'tcp_listen_port', 'addr', 'tcp_port',
                          'to_radio'})
        self.assertEqual(N.CLOSE_ALWAYS['converse'], {'host_enabled', 'tcp_listen'})

    def test_import_unchanged(self):
        """ not via LOCAL_FIELDS: that would change the config import, which protects converse itself """
        from cfg.schema import LOCAL_FIELDS
        self.assertNotIn('converse', LOCAL_FIELDS)


class TestFromTheNet(Base):
    """ the real way: NetSession -> commands.dispatch -> net_admin """
    def setUp(self):
        super().setUp()
        self.stored = {'converse': copy.deepcopy(STORED)}
        p = mock.patch.object(N, '_stored', lambda area: copy.deepcopy(self.stored.get(area, {})))
        p.start()
        self.addCleanup(p.stop)
        self.set = self.cmd('cfg.set', args={'area': str, 'value': dict})
        self.many = self.cmd('cfg.set_many', args={'items': list})

    def value(self, change, base=None):
        new = copy.deepcopy(base if base is not None else self.stored['converse'])
        change(new)
        return new

    def goes(self, value):
        self.adm.call(self.set, area='converse', value=value)
        self.run_jobs()

    def endpoint_texts(self):
        return [c.kwargs['text'] for c in self.notices('remote_endpoint')]

    def test_open_server_needs_step_up_and_notice(self):
        off = dict(STORED, host_enabled=False, tcp_listen=False)
        self.stored['converse'] = copy.deepcopy(off)
        wide = self.value(lambda v: v.update(tcp_listen=True, tcp_bind='0.0.0.0'))
        self.step_up(True)
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call(self.set, area='converse', value=wide)
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call(self.many, items=[{'area': 'converse', 'value': wide}])
        self.run_jobs()
        self.assertEqual(self.ran, [])
        self.step_up(False)                     # no step-up configured: it goes, with the notice (N172)
        self.goes(wide)
        self.assertEqual(len(self.ran), 1)
        self.assertTrue(any('converse.tcp_listen' in t and 'converse.tcp_bind' in t for t in self.endpoint_texts()))

    def test_every_endpoint_field(self):
        self.step_up(True)
        for change in (lambda v: v.update(tcp_bind='0.0.0.0'),
                       lambda v: v.update(tcp_listen_port=3601),
                       lambda v: v['host_links'][0].update(addr='198.51.100.9'),
                       lambda v: v['host_links'][0].update(tcp_port=3700),
                       lambda v: v['host_links'][0].update(to_radio=True),
                       lambda v: v['host_links'].append({'call': 'MD3NEW', 'way': 'tcp', 'addr': '203.0.113.5',
                                                          'tcp_port': 3600})):
            with self.subTest(change), self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
                self.adm.call(self.set, area='converse', value=self.value(change))
        self.run_jobs()
        self.assertEqual(self.ran, [])

    def test_switching_off_stays_free(self):
        self.step_up(True)
        for change in (lambda v: v.update(tcp_listen=False),
                       lambda v: v.update(host_enabled=False),
                       lambda v: v.update(host_enabled=False, tcp_listen=False),
                       lambda v: v['host_links'].clear(),                   # a partner removed
                       lambda v: v.update(rate_lines=5, admins=['MD1ADM', 'MD4OPR'])):    # other fields
            with self.subTest(change):
                self.goes(self.value(change))
        self.assertEqual(len(self.ran), 5)
        self.assertEqual(self.endpoint_texts(), [])

    def test_off_and_a_new_bind_together_is_no_close(self):
        self.step_up(True)
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call(self.set, area='converse',
                          value=self.value(lambda v: v.update(tcp_listen=False, tcp_bind='0.0.0.0')))

    def test_local_core_and_operator(self):
        self.step_up(True)
        wide = self.value(lambda v: v.update(tcp_bind='0.0.0.0'))
        self.loc.call(self.set, area='converse', value=wide)               # at the core itself: free
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)
        with self.assertRaises(CommandRefused):
            self.op.call(self.set, area='converse', value=wide)            # below admin: never from the net


if __name__ == '__main__':
    unittest.main()
