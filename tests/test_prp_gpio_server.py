"""
PRIO 106 step 3: the GPIO service at the Pi (prp/prp_gpio/server.py, PRP_GPIO.md sections 3-6) against a fake
GPIO side: rights (T1, T6), audit fail closed (T2), limits, collisions, rate limit, unknown type (T9) - each
with its counter-check. T1 runs over two real PRP-UI hubs.
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from prp.prp_gpio import proto as P
from prp.prp_gpio.server import GpioService, RATE_MAX
from prp.prp_ui import frame as dgram
from prp.prp_ui.hub import PRPDatagramHub
from prp.prp_ui.ui_sig import UISigStore
from prp_gpio_fake import FakeAudit, FakeGpio, FakeRights

OP, PI, OTHER = 'MD1OPR', 'MD2PI', 'MD3XXX'


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.gpio = FakeGpio()
        self.audit = FakeAudit()
        self.rights = FakeRights({OP: {'gpio_read', 'gpio_set'}, OTHER: {'gpio_read'}})
        self.notices = []
        self.clock = Clock()
        self.backend = lambda: self.gpio
        self.svc = GpioService(lambda: self.backend(), self.rights, self.audit,
                               notice=lambda *a: self.notices.append(a), clock=self.clock)

    def ask(self, data, call=OP):
        return self.svc.handle(call, data, {'digis': 0, 'port_id': 0})

    def crc(self, call=OP):
        return self.svc.layout_for(call)[2]

    # -------------------------------------------------------------- reading
    def test_list_then_unchanged(self):
        ans = P.decode_answer(self.ask(P.req_list(0)), P.T_LIST)
        self.assertEqual(ans.status, P.ST_OK)
        self.assertEqual(ans.fields['layout'].set_mask, P.mask_of([17, 22]))
        self.assertEqual(dict(ans.fields['layout'].names), {17: 'Relais', 22: 'Lüfter'})
        again = P.decode_answer(self.ask(P.req_list(ans.fields['crc'])), P.T_LIST)
        self.assertEqual((again.status, again.fields['layout']), (P.ST_UNCHANGED, None))

    def test_set_mask_follows_the_right(self):
        """ T6: SET_MASK 0 without gpio.set, the CRC changes with the grant """
        lay = P.decode_answer(self.ask(P.req_list(0), OTHER), P.T_LIST).fields['layout']
        self.assertEqual((lay.set_mask, lay.limits), (0, ()))
        crc_before = self.crc(OTHER)
        self.rights.table[OTHER] = {'gpio_read', 'gpio_set'}
        self.assertNotEqual(self.crc(OTHER), crc_before)
        lay = P.decode_answer(self.ask(P.req_list(0), OTHER), P.T_LIST).fields['layout']
        self.assertEqual(lay.set_mask, P.mask_of([17, 22]))

    def test_read_masks_and_layout_changed(self):
        self.gpio.levels[5] = 1                                  # not released: never shown
        self.gpio.held = [(17, 590), (5, 9)]
        crc = self.crc()
        ans = P.decode_answer(self.ask(P.req_read(crc)), P.T_READ)
        self.assertEqual(ans.status, P.ST_OK)
        self.assertEqual(ans.fields['level'], P.mask_of([22, 4]))
        self.assertEqual(ans.fields['valid'], P.mask_of([4, 17, 22, 27]))
        self.assertEqual(ans.fields['held'], [(17, 590)])
        old = P.decode_answer(self.ask(P.req_read(crc ^ 1)), P.T_READ)
        self.assertEqual(old.status, P.ST_LAYOUT_CHANGED)
        self.assertEqual(old.fields['level'], ans.fields['level'])

    def test_sens_only_released(self):
        ans = P.decode_answer(self.ask(P.req_sens(self.crc())), P.T_SENS)
        self.assertEqual(ans.fields['values'], [(0, 215, False), (1, 480, True)])
        self.assertEqual(ans.fields['age_s'], 30)

    def test_no_read_right(self):
        for req in (P.req_list(0), P.req_read(0), P.req_sens(0), P.req_set([(17, 1, 60)]), P.req_pulse(17, 100)):
            with self.subTest(req=req):
                ans = P.decode_answer(self.ask(req, 'MD4NOB'), req[0])
                self.assertEqual(ans.status, P.ST_NO_READ_RIGHT)
        self.assertEqual(self.gpio.writes + self.gpio.pulses, [])
        self.assertTrue(self.notices)

    def test_no_device(self):
        self.backend = lambda: None
        ans = P.decode_answer(self.ask(P.req_read(0)), P.T_READ)
        self.assertEqual(ans.status, P.ST_NO_DEVICE)

    def test_right_error_is_refused(self):
        self.svc._has_right = mock.Mock(side_effect=KeyError('db'))
        self.assertEqual(P.decode_answer(self.ask(P.req_read(0)), P.T_READ).status, P.ST_NO_READ_RIGHT)

    # -------------------------------------------------------------- switching
    def test_set_switches_and_is_audited(self):
        ans = P.decode_answer(self.ask(P.req_set([(17, 1, 600)])), P.T_SET, n_set=1)
        self.assertEqual(ans.fields['results'], [(17, P.R_DONE, 1)])
        self.assertTrue(ans.fields['level'] >> 17 & 1)
        self.assertEqual(self.gpio.writes, [(17, 1, 600, OP, 'ui')])
        self.assertEqual(self.audit.entries, [('gpio_remote', OP, {'way': 'ui', 'op': 'set', 'pin': 17,
                                                                   'value': 1, 'dur': 600, 'result': 'DONE',
                                                                   'level': 1})])

    def test_no_set_right(self):
        ans = P.decode_answer(self.ask(P.req_set([(17, 1, 600)]), OTHER), P.T_SET)
        self.assertEqual(ans.status, P.ST_NO_SET_RIGHT)
        self.assertEqual(self.gpio.writes, [])
        self.assertEqual(self.audit.entries[0][2]['result'], 'NO_SET_RIGHT')       # refused ones too
        pulse = P.decode_answer(self.ask(P.req_pulse(17, 100), OTHER), P.T_PULSE)
        self.assertEqual(pulse.status, P.ST_NO_SET_RIGHT)

    def test_audit_down_no_switch_read_allowed(self):
        """ T2 (SECURITY>PRP-74 SOLL 2) with counter-check """
        self.audit.ok = False
        for req in (P.req_set([(17, 1, 600)]), P.req_pulse(17, 100)):
            self.assertEqual(P.decode_answer(self.ask(req), req[0]).status, P.ST_BUSY)
        self.assertEqual(self.gpio.writes + self.gpio.pulses, [])
        self.assertEqual(P.decode_answer(self.ask(P.req_read(self.crc())), P.T_READ).status, P.ST_OK)
        self.audit.ok = True
        ans = P.decode_answer(self.ask(P.req_set([(17, 1, 600)])), P.T_SET, n_set=1)
        self.assertEqual(ans.fields['results'][0][1], P.R_DONE)
        self.assertEqual(len(self.gpio.writes), 1)

    def test_audit_health_error_no_switch(self):
        self.audit.healthy = mock.Mock(side_effect=OSError('disk'))
        self.assertEqual(P.decode_answer(self.ask(P.req_set([(17, 1, 600)])), P.T_SET).status, P.ST_BUSY)
        self.assertEqual(self.gpio.writes, [])

    def test_limits_per_entry(self):
        entries = [(17, 1, 0), (17, 1, 3601), (5, 1, 10), (22, 0, 0), (17, 0, 0), (17, 1, 3600)]
        ans = P.decode_answer(self.ask(P.req_set(entries)), P.T_SET, n_set=len(entries))
        self.assertEqual([r[1] for r in ans.fields['results']],
                         [P.R_TOO_LONG, P.R_TOO_LONG, P.R_NOT_RELEASED, P.R_DONE, P.R_DONE, P.R_DONE])
        # 22 has no limit (0): until further notice is allowed; 17 back to REST 0 needs no time
        self.assertEqual([w[:3] for w in self.gpio.writes], [(22, 0, 0), (17, 0, 0), (17, 1, 3600)])
        self.assertEqual(len(self.audit.entries), len(entries))

    def test_conflict_from_gpio_side(self):
        self.gpio.conflict = {22}
        ans = P.decode_answer(self.ask(P.req_set([(22, 0, 0), (17, 1, 60)])), P.T_SET, n_set=2)
        self.assertEqual([r[1] for r in ans.fields['results']], [P.R_CONFLICT, P.R_DONE])

    def test_pulse_limits(self):
        self.assertEqual(P.decode_answer(self.ask(P.req_pulse(17, 5001)), P.T_PULSE).fields['result'],
                         P.R_TOO_LONG)
        self.assertEqual(P.decode_answer(self.ask(P.req_pulse(22, 100)), P.T_PULSE).fields['result'],
                         P.R_TOO_LONG)                          # MAX_PULSE_MS 0: no pulse
        self.assertEqual(P.decode_answer(self.ask(P.req_pulse(4, 100)), P.T_PULSE).fields['result'],
                         P.R_NOT_RELEASED)                      # an input
        self.assertEqual(self.gpio.pulses, [])
        ans = P.decode_answer(self.ask(P.req_pulse(17, 5000)), P.T_PULSE)
        self.assertEqual((ans.fields['result'], ans.fields['level']), (P.R_DONE, 1))
        self.assertEqual(self.gpio.pulses, [(17, 5000, OP, 'ui')])

    def test_gpio_error_is_busy_never_switched(self):
        self.gpio.fail = OSError('line')
        ans = P.decode_answer(self.ask(P.req_set([(17, 1, 60)])), P.T_SET)
        self.assertEqual(ans.status, P.ST_BUSY)
        self.assertEqual([e[2]['result'] for e in self.audit.entries], ['error'])     # the attempt is audited
        self.gpio.fail = None
        self.gpio.layout = mock.Mock(side_effect=RuntimeError('cfg'))
        self.assertEqual(P.decode_answer(self.ask(P.req_read(0)), P.T_READ).status, P.ST_BUSY)

    # -------------------------------------------------------------- format, version, rate
    def test_unknown_type_and_format(self):
        """ T9 """
        self.assertEqual(self.ask(b'\x09\x00'), bytes((0x89, P.ST_UNKNOWN_TYPE)))
        self.assertEqual(self.ask(b'\x03\x00'), bytes((0x83, P.ST_FORMAT)))
        self.assertEqual(self.ask(b''), bytes((0x80, P.ST_FORMAT)))
        # extra bytes after the known fields: answered as usual
        ans = P.decode_answer(self.ask(P.req_read(self.crc()) + b'\x01\x02'), P.T_READ)
        self.assertEqual(ans.status, P.ST_OK)

    def test_rate_limit_no_answer(self):
        for _ in range(RATE_MAX):
            self.assertIsNotNone(self.ask(P.req_read(0)))
        self.assertIsNone(self.ask(P.req_read(0)))
        self.assertIsNotNone(self.ask(P.req_read(0), OTHER))     # per peer
        self.clock.now += 3600
        self.assertIsNotNone(self.ask(P.req_read(0)))


class OverHubTest(unittest.TestCase):
    """ T1: the right is the one of the call whose key made the tag valid, nothing from the frame """

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.clock = Clock()
        self.air = []
        self.gpio = FakeGpio()
        self.rights = FakeRights({OP: {'gpio_read', 'gpio_set'}})
        self.audit = FakeAudit()
        self.pi = self._hub('pi', PI, {OP: bytes(range(16)), OTHER: bytes(range(1, 17))})
        self.svc = GpioService(lambda: self.gpio, self.rights, self.audit, clock=self.clock)
        self.pi.register_service(P.SERVICE_ID, P.SERVICE_NAME, self.svc.handle, max_digis=P.MAX_DIGIS)

    def _hub(self, name, own, keys):
        store = UISigStore(os.path.join(self.dir, name + '.json'), clock=self.clock, security=lambda: mock.Mock())
        for peer, key in keys.items():
            store.set_key(own, peer, key)
        return PRPDatagramHub(store, lambda *f: self.air.append(f), lambda port: 100.0, enabled=lambda: True,
                              cfg=lambda: {'mode': 'aggressive'}, clock=self.clock, rng=lambda: 0.0)

    def _conf(self, frm, info):
        return {'pid_hex': '0xf0', 'payload': info, 'from_call_str': frm, 'to_call_str': PI,
                'via_calls_str_c_bit': [], 'axip_add': ('', 0)}

    def _signed(self, signer, key, frm, data):
        store = UISigStore(os.path.join(self.dir, signer + '.json'), clock=self.clock)
        store.set_key(signer, PI, key)
        counter, tag = store.sign(signer, PI, P.SERVICE_ID, 0, data)
        return dgram.encode(dgram.Datagram(P.SERVICE_ID, 0, counter, data, tag))

    def test_foreign_from_with_other_pairs_tag_dropped(self):
        data = P.req_set([(17, 1, 60)])
        # signed by OTHER with its own key, but sent with FROM = OP (who has gpio.set)
        info = self._signed(OTHER, bytes(range(1, 17)), OP, data)
        self.pi.rx(0, self._conf(OP, info))
        self.pi.process()
        self.assertEqual((self.gpio.writes, self.rights.asked, self.air), ([], [], []))
        # the same frame with its true FROM = OTHER runs, with OTHER's rights (no gpio.set)
        self.pi.rx(0, self._conf(OTHER, info))
        self.pi.process()
        self.assertEqual(self.gpio.writes, [])
        self.assertTrue(self.rights.asked and all(c == OTHER for c, _n in self.rights.asked))
        self.assertEqual(len(self.air), 1)
        # counter-check: OP's own frame switches
        info = self._signed(OP, bytes(range(16)), OP, data)
        self.pi.rx(0, self._conf(OP, info))
        self.pi.process()
        self.assertEqual([w[3] for w in self.gpio.writes], [OP])


if __name__ == '__main__':
    unittest.main()
