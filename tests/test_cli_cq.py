import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
CQ in the node CLI (PRIO 9 E12, SKIZZE_PRIO9_CLI 5/6, decision DEV-Koordination): one UI frame to CQ on the port
of the user, sender the node call, text 'CQ de <user>: <text>'; throttle 5 min per call, 6/h per node; never for
an unproven call; only over a direct AX.25 link.
"""
import unittest
from unittest.mock import MagicMock

from cli_fake import make_cli, resolve
from cli.cli_commands import cli_cmd_tnn as T


class Port:
    def __init__(self, port_id=1, ok=True):
        self.port_id, self.ok, self.sent = port_id, ok, []

    def send_UI_frame(self, own_call, add_str, text, **_kw):
        self.sent.append((own_call, add_str, text))
        return self.ok


class CqBase(unittest.TestCase):
    def setUp(self):
        self.t = [1000.0]
        self.throttle = T.CqThrottle(clock=lambda: self.t[0])
        self._old, T.CQ_THROTTLE = T.CQ_THROTTLE, self.throttle
        self.port = Port()

    def tearDown(self):
        T.CQ_THROTTLE = self._old

    def cli(self, call='MD2ABC-3', port='own', unproven=False):
        c, _ = make_cli('NODE', call=call)
        mod = c._tnn_cmds
        port = self.port if port == 'own' else port
        mod._connection = MagicMock(own_port=port)
        mod._popt_handler = MagicMock()
        mod._popt_handler.port_manager.ax25_ports = {1: self.port}
        mod._my_call_str = 'MD1NOD'
        mod._to_call_str = call
        c.call_unproven = lambda: unproven
        return c

    def cq(self, c, args=''):
        c.set_parameter([a.encode() for a in args.split()])
        return c._tnn_cmds.cmd_cq()


class TestCq(CqBase):
    def test_resolver(self):
        c, _ = make_cli('NODE')
        self.assertEqual(resolve(c, 'CQ'), 'CQ')
        self.assertEqual(resolve(c, 'C'), 'CONNECT')

    def test_sent_from_the_node_call(self):
        out = self.cq(self.cli(), 'hello  all')
        self.assertIn('CQ sent on port 1.', out)
        self.assertEqual(self.port.sent, [('MD1NOD', 'CQ', b'CQ de MD2ABC-3: hello all')])

    def test_without_text(self):
        self.cq(self.cli())
        self.assertEqual(self.port.sent[0][2], b'CQ de MD2ABC-3')

    def test_7bit_only(self):
        self.cq(self.cli(), 'grüße\x07')
        self.assertEqual(self.port.sent[0][2], b'CQ de MD2ABC-3: gr??e?')

    def test_too_long(self):
        out = self.cq(self.cli(), 'x' * 80)
        self.assertIn('Text too long', out)
        self.assertEqual(self.port.sent, [])
        self.cq(self.cli(), 'x' * (T.CQ_MAX - len('CQ de MD2ABC-3: ')))
        self.assertEqual(len(self.port.sent[0][2]), T.CQ_MAX)

    def test_unproven_never(self):
        self.assertIn('needs a login', self.cq(self.cli(unproven=True), 'x'))
        c = self.cli()

        def broken():
            raise RuntimeError('x')
        c.call_unproven = broken
        self.assertIn('needs a login', self.cq(c, 'x'))         # fail closed
        self.assertEqual(self.port.sent, [])

    def test_only_a_direct_ax25_link(self):
        for port in (None, object(), Port(port_id=1)):        # no port, no UI, not the registered port
            self.assertIn('direct radio link', self.cq(self.cli(port=port), 'x'), port)
        self.assertEqual(self.port.sent, [])

    def test_never_on_telnet_or_intern(self):
        """ SECURITY>CLI-19 NIT 5 / KOORDINATION>CLI-69 B5: UI is dropped there; 'sent' would be wrong """
        for typ in ('TELNET', 'telnet', 'INTERN'):
            self.port.port_typ = typ
            self.assertIn('direct radio link', self.cq(self.cli(), 'x'), typ)
        self.assertEqual(self.port.sent, [])
        self.port.port_typ = 'KISSSER'
        self.assertIn('sent', self.cq(self.cli(), 'x').lower())

    def test_send_failed_does_not_count(self):
        self.port.ok = False
        self.assertIn('could not be sent', self.cq(self.cli(), 'x'))
        self.port.ok = True
        self.assertIn('CQ sent', self.cq(self.cli(), 'x'))


class TestThrottle(CqBase):
    def test_per_call_5_min(self):
        c = self.cli()
        self.assertIn('CQ sent', self.cq(c, 'a'))
        out = self.cq(c, 'b')
        self.assertIn('next CQ is possible in 5 min', out)
        self.assertIn('next CQ', self.cq(self.cli(call='MD2ABC-7'), 'c'))     # same call, other SSID
        self.t[0] += 299
        self.assertIn('in 1 min', self.cq(c, 'd'))
        self.t[0] += 1
        self.assertIn('CQ sent', self.cq(c, 'e'))
        self.assertEqual(len(self.port.sent), 2)

    def test_node_6_per_hour(self):
        for i in range(6):
            self.assertIn('CQ sent', self.cq(self.cli(call=f'MD2A{chr(65 + i)}'), 'x'), i)
        out = self.cq(self.cli(call='MD2ZZZ'), 'x')
        self.assertIn('Too many CQ on this node, again in 60 min', out)
        self.t[0] += 3600
        self.assertIn('CQ sent', self.cq(self.cli(call='MD2ZZZ'), 'x'))
        self.assertEqual(len(self.port.sent), 7)

    def test_reserve_is_atomic(self):
        """ SECURITY>CLI-15 N1: the check counts at once, a second reserve before the send is refused """
        th = self.throttle
        self.assertEqual(th.reserve('MD2AAA'), (None, 0))
        self.assertEqual(th.reserve('MD2AAA')[0], 'call')
        for i in range(5):
            self.assertEqual(th.reserve(f'MD2B{chr(65 + i)}'), (None, 0))
        self.assertEqual(th.reserve('MD2ZZZ')[0], 'node')
        th.release('MD2AAA')                            # not sent: frees call and node slot
        self.assertEqual(th.reserve('MD2ZZZ'), (None, 0))

    def test_loop_sends_once(self):
        c = self.cli()
        for _ in range(20):
            self.cq(c, 'spam')
        self.assertEqual(len(self.port.sent), 1)


class TestTexts(unittest.TestCase):
    def test_every_language(self):
        from cfg.string_tab_stationtext import STR_TABLE_STATIONTEXT as S
        keys = [k for k in S if k.startswith('cli_cq_')]
        self.assertEqual(len(keys), 7)
        for k in keys:
            self.assertEqual(len(S[k]), 11, k)
            for i, text in enumerate(S[k]):
                self.assertEqual(text.count('{'), S[k][1].count('{'), (k, i))
                self.assertLessEqual(len(text), 76, (k, i))


if __name__ == '__main__':
    unittest.main()
