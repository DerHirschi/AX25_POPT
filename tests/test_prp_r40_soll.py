"""
SECURITY>PRP-38 (hardening review R40) SOLL:
SOLL-2 remote monitor frames (OPT 0-19) only with our own subscription (remote 'gui_rem_mon', set only by the
       ACK of our request); fail-closed on an unreadable state. LZHUF in the monitor decoder has its own budget.
SOLL-3 a handshake answer without our own request does not start auto_login.
Real classes: PRPremote with PRPProtocolHandler (port handler and connection are mocks).
"""
import unittest
from unittest import mock
from unittest.mock import MagicMock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from prp import prp_mon_decoder, prp_rx_budget
from prp.prp_const import PRP_OPT_20
from prp.prp_remote import PRPremote


def _prp():
    cfg = {'uid': 'MD1SLA:MD2SLB', 'remote_uid': 'MD2SLB:MD1SLA', 'to_call_str': 'MD2SLB',
           'own_call_str': 'MD1SLA', 'conn_typ': 'ax25_l3'}
    return PRPremote(MagicMock(), cfg, MagicMock())


def _mon_frame(p, port=3):
    # 3 byte time + a minimal AX.25 UI frame is not needed: the decode is mocked, only the gate is tested
    return bytes(p.prp_protocol.encode_frame(port, True, b'\x01\x02\x03' + b'\x00' * 20, compress=False))


class _Base(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()
        prp_rx_budget.GLOBAL_PRE_LOGIN.reset()
        self.p = _prp()
        self.h = self.p.prp_protocol


class TestMonitorNeedsOwnSubscription(_Base):

    def _feed(self):
        with mock.patch.object(type(self.h), '_decode_remote_mon_frame', return_value={'x': 1}) as dec:
            self.h.decode_and_dispatch(_mon_frame(self.p))
        return dec.call_count

    def test_without_subscription_dropped(self):
        with self.assertLogs(level='WARNING') as logs:
            self.assertEqual(self._feed(), 0)
        self.p.port_handler.handle_remote_monitor_rx.assert_not_called()
        self.assertTrue(any('without own subscription' in r for r in logs.output))

    def test_with_acked_subscription_accepted(self):
        self.p.prp_state_manager.add_pending(26, {'gui_rem_mon': True})
        self.p.prp_state_manager.ack_pending_remote_states(26)
        self.assertEqual(self._feed(), 1)
        self.p.port_handler.handle_remote_monitor_rx.assert_called_once()

    def test_pending_request_is_not_enough(self):
        self.p.prp_state_manager.add_pending(26, {'gui_rem_mon': True})   # not ACKed yet
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self._feed(), 0)

    def test_peer_own_state_is_not_our_subscription(self):
        self.p.prp_state_manager.set_own('gui_rem_mon', True)              # the peer subscribed at us
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self._feed(), 0)

    def test_unasked_answer_does_not_subscribe(self):
        """ R72 bug hunt B2: an OPT 26 answer we never asked for (no pending request) must not switch on our
        subscriptions; switching off is taken """
        sm = self.p.prp_state_manager
        payload = sm.encode_updates({'gui_rem_mon': True, 'log_stream': True, 'cli_rem_mon': True, 'batch_wait': 30})
        with self.assertLogs(level='WARNING'):
            sm.rx_resp_remote_state_update(payload)
        for key in ('gui_rem_mon', 'log_stream', 'cli_rem_mon'):
            self.assertIs(sm.get_remote(key), False, key)
        self.assertEqual(sm.get_remote('batch_wait'), 30)                  # other states as before
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self._feed(), 0)

    def test_answer_beyond_our_request_does_not_subscribe(self):
        """ asked for the log stream only: the answer's gui_rem_mon=True is not taken, log_stream is """
        sm = self.p.prp_state_manager
        sm.add_pending(26, {'log_stream': True})
        with self.assertLogs(level='WARNING'):
            sm.rx_resp_remote_state_update(sm.encode_updates({'gui_rem_mon': True, 'log_stream': True}))
        self.assertIs(sm.get_remote('gui_rem_mon'), False)
        self.assertIs(sm.get_remote('log_stream'), True)

    def test_asked_answer_subscribes_and_off_is_taken(self):
        sm = self.p.prp_state_manager
        sm.add_pending(26, {'gui_rem_mon': True})
        sm.rx_resp_remote_state_update(sm.encode_updates({'gui_rem_mon': True}))
        self.assertIs(sm.get_remote('gui_rem_mon'), True)
        self.assertEqual(self._feed(), 1)
        sm.rx_resp_remote_state_update(sm.encode_updates({'gui_rem_mon': False}))   # unasked off: taken
        self.assertIs(sm.get_remote('gui_rem_mon'), False)

    def test_handshake_states_do_not_subscribe(self):
        """ the long handshake form carries the peer's states: none of our subscriptions comes on by it """
        sm = self.p.prp_state_manager
        states = sm.encode_updates({'gui_rem_mon': True, 'log_stream': True, 'batch_wait': 45})
        with self.assertLogs(level='WARNING'):
            self.p.prp_handshake._handle_long_format(b'{PoPT-2.127.12-4}\x00' + states)
        self.assertIs(sm.get_remote('gui_rem_mon'), False)
        self.assertIs(sm.get_remote('log_stream'), False)
        self.assertEqual(sm.get_remote('batch_wait'), 45)
        self.assertIsNotNone(sm.get_remote('stat_identy'))
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self._feed(), 0)

    def test_unreadable_state_drops(self):
        with mock.patch.object(self.h._state_manager, 'get_remote', side_effect=RuntimeError('x')), \
                self.assertLogs(level='WARNING') as logs:
            self.assertEqual(self._feed(), 0)
        self.assertTrue(any('subscription unreadable' in r for r in logs.output))


class TestMonitorDecoderBudget(unittest.TestCase):

    def test_budget_stops_unpacking(self):
        from fnc.lzhuf import LZHUF_Comp
        dec = prp_mon_decoder.PRPMonDecoder()
        packed = bytes(LZHUF_Comp().encode(b'A' * 60000))
        unpacked = 0
        for _ in range(8):
            info = dec.describe(29, True, True, packed)
            if 'budget' not in info['detail']:
                unpacked += 1
        self.assertEqual(unpacked, prp_mon_decoder.MON_LZ_OUT // 60000)
        info = dec.describe(29, True, True, packed)
        self.assertIn('budget', info['detail'])

    def test_each_decoder_has_its_own_budget(self):
        a, b = prp_mon_decoder.PRPMonDecoder(), prp_mon_decoder.PRPMonDecoder()
        a._lz_window.spend(prp_mon_decoder.MON_LZ_OUT, 0.0)
        from fnc.lzhuf import LZHUF_Comp
        packed = bytes(LZHUF_Comp().encode(b'B' * 1000))
        self.assertIn('budget', a.describe(29, True, True, packed)['detail'])
        self.assertNotIn('budget', b.describe(29, True, True, packed)['detail'])


class TestHandshakeAnswerNeedsOwnRequest(_Base):

    def test_unasked_answer_no_auto_login(self):
        hs = self.p.prp_handshake
        self.assertFalse(hs.is_pending)
        with mock.patch.object(self.p, 'auto_login') as login, self.assertLogs(level='WARNING') as logs:
            self.assertFalse(hs.handle_resp(b'MD2SLB-PoPT-2.127.55'))
        login.assert_not_called()
        self.assertTrue(any('without own request' in r for r in logs.output))

    def test_asked_answer_goes_on(self):
        hs = self.p.prp_handshake
        hs._pending = True
        with mock.patch.object(hs, '_handle_short_format', return_value=True), \
                mock.patch.object(self.p, 'auto_login') as login:
            self.assertTrue(hs.handle_resp(b'MD2SLB-PoPT-2.127.55'))
        login.assert_called_once()
        self.assertFalse(hs.is_pending)

    def test_unasked_answer_via_frame(self):
        frame = bytes(self.h.encode_frame(PRP_OPT_20, False, b'MD2SLB-PoPT-2.127.55', compress=False))
        with mock.patch.object(self.p, 'auto_login') as login, self.assertLogs(level='WARNING'):
            self.h.decode_and_dispatch(frame)
        login.assert_not_called()


if __name__ == '__main__':
    unittest.main()
