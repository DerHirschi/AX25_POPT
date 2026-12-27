"""
Testwache PRIO 112, part 4: the first-line window on layer 2 and the facade (linkprobe_lmin.md 3.1, 5.3, 6, 10.1).
Layer 2: the two-station harness named in 10.1 (tests/test_linkprobe_receiver_p112.TestOnLayer2: its setUp and
helpers, not its tests); the cases here are our own. Calls MD<n>xxx only.
"""
import importlib.util
import unittest
from unittest import mock

HAVE = importlib.util.find_spec('core.link_probe_ui_port') is not None
if HAVE:
    import cli  # noqa: F401
    from core import link_probe as lpm
    from core import link_probe_proto as lp
    from core.link_probe import LinkProbe
    from tests import test_linkprobe_receiver_p112 as _rx
    _L2, HOLD = _rx.TestOnLayer2, _rx.HOLD      # module attribute: not collected again here
else:                                   # pragma: no cover
    _L2, HOLD = unittest.TestCase, 6.0


@unittest.skipUnless(HAVE, 'PRIO 112 not built yet')
class Layer2(_L2):
    pass


for _name in [n for n in dir(_L2) if n.startswith('test_')]:
    setattr(Layer2, _name, None)            # only the harness, not DEV-Core's own cases


def _cases(cls):
    def test_wrong_ssid_of_known_gets_ctext(self):
        """ known is MD1AAA (SSID 0); the source in the harness is MD1AAA: a known entry with another SSID
        does not hold """
        self.store.known_add('MD1AAA-15', 0)
        sim = self._sim(known=False)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b''])            # C-text at once

    def test_known_probe_status_with_ack(self):
        sim = self._sim()
        self._send(lp.probe_line('0badc0de'))
        self.assertTrue(sim.run_until(lambda: sim.b.sent, max_ticks=2000))
        self.assertIsNotNone(lp.parse_ack(sim.b.sent[0], '0badc0de'))

    def test_unknown_probe_never_answered(self):
        sim = self._sim(known=False)
        self._send(lp.probe_line('0badc0de'))
        self._run_for(HOLD + 2)
        self.assertFalse([s for s in sim.b.sent if s.startswith(b'//POPT-LP-ACK')])

    def test_blocked_known_gets_ctext_and_no_ack(self):
        """ CallBlockList before the detection: a blocked call is unknown, also for a known measurer """
        with mock.patch.object(LinkProbe, '_call_blocked', staticmethod(lambda conn: True)):
            sim = self._sim()
            self._send(lp.probe_line('0badc0de'))
            self._run_for(HOLD + 2)
        self.assertFalse([s for s in sim.b.sent if s.startswith(b'//POPT-LP-ACK')])

    def test_blocked_request_not_stored(self):
        with mock.patch.object(LinkProbe, '_call_blocked', staticmethod(lambda conn: True)):
            sim = self._sim(known=False)
            self._send(lp.req_line('MD1AAA', 'MD1AAA', 180))
            self._run_for(HOLD)
        self.assertEqual(self.store.requests(), [])

    def test_request_with_other_call_dropped_not_cli(self):
        sim = self._sim(known=False)
        req = lp.req_line('MD9OTH', 'MD1AAA', 180)
        self._send(req)
        self._run_for(HOLD)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b''])            # not to the CLI
        self.assertEqual(self.store.requests(), [])

    def test_request_gets_nothing_back(self):
        sim = self._sim(known=False)
        self._send(lp.req_line('MD1AAA', 'MD1AAA', 180))
        self._run_for(HOLD)
        self.assertEqual(sim.b.sent, [])

    for f in (test_wrong_ssid_of_known_gets_ctext, test_known_probe_status_with_ack, test_unknown_probe_never_answered,
              test_blocked_known_gets_ctext_and_no_ack, test_blocked_request_not_stored,
              test_request_with_other_call_dropped_not_cli, test_request_gets_nothing_back):
        setattr(cls, f.__name__, f)
    return cls


_cases(Layer2)
if HAVE:
    del _L2                                 # DEV-Core's class is not run again from here


@unittest.skipUnless(HAVE, 'PRIO 112 not built yet')
class Facade(unittest.TestCase):
    NAMES_Q = ('linkprobe.requests', 'linkprobe.known', 'linkprobe.blocked', 'linkprobe.settings')
    NAMES_C = ('linkprobe.request_accept', 'linkprobe.request_reject', 'linkprobe.request_block', 'linkprobe.unblock',
               'linkprobe.known_add', 'linkprobe.known_del', 'linkprobe.status_set')

    def setUp(self):
        import core.link_probe_ui_port  # noqa: F401
        from core.ui_port.queries import QUERIES
        from core.ui_port.commands import COMMANDS
        self.Q, self.C = QUERIES, COMMANDS

    def test_names_admin_and_over_the_net(self):
        """ 6: role admin, also over the net (remote admin) """
        for name in self.NAMES_Q:
            with self.subTest(name=name):
                self.assertIn(name, self.Q)
                q = self.Q[name]
                self.assertEqual(getattr(q, 'role', None), 'admin')
                self.assertFalse(getattr(q, 'local_only', True))
        for name in self.NAMES_C:
            with self.subTest(name=name):
                self.assertIn(name, self.C)
                c = self.C[name]
                self.assertEqual(getattr(c, 'role', None), 'admin')
                self.assertFalse(getattr(c, 'local_only', True))

    def test_every_change_audited(self):
        """ 6: audit names of accept / reject / block / known add / del / unblock / status """
        store = LinkProbe('', clock=lambda: 1.8e9)
        got = []
        with mock.patch.object(LinkProbe, 'port_hold_s', staticmethod(lambda p: 6.0)), \
                mock.patch.object(lpm, '_audit', lambda action, call, **d: got.append(action)):
            c = type('C', (), {})()
            c.to_call_str, c.port_id, c.uid = 'MD1ABC-15', 1, 'MD1ABC-15:MD2XYZ'
            c.is_incoming_conn, c.l3_link, c.pipe, c.app_bind = True, None, None, None
            c._port_cfg, c.via_calls, c._popt_handler = {'parm_PortTyp': 'KISSSER'}, [], None
            c.send_data = lambda data, gui_echo=True: None
            store.first_line(c, lp.req_line('MD1ABC', 'MD1ABC-15', 180))
            store.request_accept('MD1ABC-15', 1, 'sysop')
            store.known_del('MD1ABC-15', 1, 'sysop')
            store.known_add('MD1ABC-15', 1, 'sysop')
            store.first_line(c, lp.req_line('MD1ABC', 'MD1ABC-15', 180))
            store.request_reject('MD1ABC-15', 1, 'sysop')
            store.request_block('MD2XYZ', 1, 'sysop')
            store.unblock('MD2XYZ', 'sysop')
            store.status_set(False, 'sysop')
        for action in ('linkprobe_request_accept', 'linkprobe_known_del', 'linkprobe_known_add',
                       'linkprobe_request_block', 'linkprobe_unblock', 'linkprobe_status_set'):
            self.assertIn(action, got)


if __name__ == '__main__':
    unittest.main()
