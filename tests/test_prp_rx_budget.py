"""
SECURITY>PRP-35: LZHUF unpack budget of the PRP receive path (prp/prp_rx_budget.py).

SOLL-1: per batch and, before the login, per connection; a frame over the budget is dropped.
SOLL-2: the drop line is throttled per connection; a bomb before the login is a security event
        protocol_probe (probe 'prp_lzhuf'); a budget drop and anything after the login are not.
Real classes: PRPremote with PRPProtocolHandler (port handler and connection are mocks).
"""
import unittest
from unittest import mock
from unittest.mock import MagicMock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from fnc.crc_fnc import crc16_ccitt
from fnc.lzhuf import LzhufTimeout, MAX_OUT_PRP, MAX_S_PRP
from prp import prp_rx_budget as budget
from prp.prp_const import PRP_FLAG, PRP_OPT_PRP_BATCH
from prp.prp_dec_fnc import pack_6bit_int_and_bool
from prp.prp_remote import PRPremote

OPT_UNKNOWN = 29            # no handler: only a warning, no side effect


def _prp():
    cfg = {'uid': 'MD1BGA:MD2BGB', 'remote_uid': 'MD2BGB:MD1BGA', 'to_call_str': 'MD2BGB',
           'own_call_str': 'MD1BGA', 'conn_typ': 'ax25_l3'}
    return PRPremote(MagicMock(), cfg, MagicMock())


def _bomb(announced=10 * 1024 * 1024):
    """ compressed frame whose LZHUF head claims more than any PRP frame may unpack """
    body = announced.to_bytes(4, 'little') + b'\x00' * 20
    head = pack_6bit_int_and_bool(value=OPT_UNKNOWN, flag1=True, flag2=True)
    core = head + len(body).to_bytes(2, 'little') + body
    return PRP_FLAG + core + crc16_ccitt(core)


def _big(p, size=60 * 1024, opt=OPT_UNKNOWN):
    """ real compressed frame that unpacks to size bytes """
    return bytes(p.prp_protocol.encode_frame(opt, True, b'A' * size, compress=True))



def _login(p):
    """ a real login as the auth handler records it (P5/P6: lock generation and password fingerprint) -
    own 'login_ok' alone no longer counts """
    from core.security.remote_lock import lock_generation
    auth = p.prp_auth
    p.prp_rights.get_prp_secret = lambda call: b'\x01' * 32       # N169: a stored PRP secret (H)
    auth._login_gen = lock_generation()
    auth._login_pw_fp = auth._pw_fingerprint(auth._server_password)
    p.prp_state_manager.set_own('login_ok', True)

class _FreshThrottle(unittest.TestCase):
    """ log_throttled keys are per connection uid: start every test with a clean throttle """
    def setUp(self):
        log_helpers._THROTTLE.reset()
        budget.GLOBAL_PRE_LOGIN.reset()             # shared by all connections (and all tests)

    def tearDown(self):
        budget.GLOBAL_PRE_LOGIN.reset()


class _Spy:
    """ counts the unpacks that succeeded """
    def __init__(self, handler):
        self.ok = 0
        real = handler._unpack

        def spy(opt_id, payload):
            out = real(opt_id, payload)
            if out is not None:
                self.ok += 1
            return out
        handler._unpack = spy


class TestBombBeforeLogin(_FreshThrottle):

    def setUp(self):
        super().setUp()
        self.p = _prp()
        self.h = self.p.prp_protocol

    def test_bomb_series_reports_protocol_probe_and_logs_throttled(self):
        with mock.patch('core.security.report_conn') as rep, \
                self.assertLogs(level='WARNING') as logs:
            for _ in range(5):
                self.assertEqual(self.h.decode_and_dispatch(_bomb()), b'')
        self.assertEqual(rep.call_count, 5)                   # every bomb counts for the ban rule
        args, kw = rep.call_args
        self.assertEqual(args[1:], ('prp', 'protocol_probe'))
        self.assertEqual(kw['probe'], 'prp_lzhuf')
        drops = [r for r in logs.output if 'dropped' in r]
        self.assertEqual(len(drops), 1)                       # throttled per connection

    def test_after_the_login_no_report(self):
        _login(self.p)
        with mock.patch('core.security.report_conn') as rep, self.assertLogs(level='WARNING'):
            self.assertEqual(self.h.decode_and_dispatch(_bomb()), b'')
        rep.assert_not_called()

    def test_our_login_at_the_peer_does_not_lift_the_budget(self):
        self.p.prp_state_manager.set_remote('login_ok', True)  # the peer's word only
        with mock.patch('core.security.report_conn') as rep, self.assertLogs(level='WARNING'):
            self.h.decode_and_dispatch(_bomb())
        rep.assert_called_once()

    def test_report_raising_still_drops_and_logs(self):
        with mock.patch('core.security.report_conn', side_effect=RuntimeError('boom')), \
                self.assertLogs(level='WARNING') as logs:
            self.assertEqual(self.h.decode_and_dispatch(_bomb()), b'')
        self.assertTrue(any('not reported' in r for r in logs.output))

    def test_login_state_raising_counts_as_before_the_login(self):
        _login(self.p)
        with mock.patch.object(self.h._state_manager, 'get_own', side_effect=RuntimeError('x')), \
                mock.patch('core.security.report_conn') as rep, \
                self.assertLogs(level='WARNING') as logs:
            self.h.decode_and_dispatch(_bomb())
        rep.assert_called_once()                              # fail-closed: treated as not logged in
        self.assertTrue(any('login state unreadable' in r for r in logs.output))


class TestWhatIsReported(_FreshThrottle):
    """ SECURITY>PRP-36: only what the sender provably forged is a protocol_probe (instant ban) """

    def setUp(self):
        super().setUp()
        self.p = _prp()
        self.h = self.p.prp_protocol

    def _frame(self, body):
        head = pack_6bit_int_and_bool(value=OPT_UNKNOWN, flag1=True, flag2=True)
        core = head + len(body).to_bytes(2, 'little') + body
        return PRP_FLAG + core + crc16_ccitt(core)

    def _reports(self, frame, decode_side_effect=None):
        with mock.patch('core.security.report_conn') as rep, self.assertLogs(level='WARNING'):
            if decode_side_effect is None:
                self.assertEqual(self.h.decode_and_dispatch(frame), b'')
            else:
                with mock.patch('prp.prp_protocol_handler.LZHUF_Comp.decode', side_effect=decode_side_effect):
                    self.assertEqual(self.h.decode_and_dispatch(frame), b'')
        return rep.call_count

    def test_timeout_with_full_budget_is_not_reported(self):
        a = self.h._rx_budget.allowance(False)
        self.assertFalse(a.reduced)                           # full budget: no budget excuse
        self.assertEqual(self._reports(_big(self.p), LzhufTimeout('LZHUF: decoding took longer')), 0)

    def test_real_timeout_is_not_reported(self):
        import fnc.lzhuf as lz
        real = lz.LZHUF_Comp.decode

        def slow(self_, data, max_out, max_s):              # our CPU "too slow": real decoder, tiny time limit
            return real(self_, data, max_out=max_out, max_s=1e-9)
        with mock.patch.object(lz, '_TIME_STEP', 1), \
                mock.patch('prp.prp_protocol_handler.LZHUF_Comp.decode', slow), \
                mock.patch('core.security.report_conn') as rep, self.assertLogs(level='WARNING') as logs:
            self.assertEqual(self.h.decode_and_dispatch(_big(self.p)), b'')
        rep.assert_not_called()
        self.assertTrue(any('longer than' in r for r in logs.output))

    def test_no_length_head_is_reported(self):
        self.assertEqual(self._reports(self._frame(b'\x01\x02')), 1)

    def test_input_ending_before_the_length_is_reported(self):
        self.assertEqual(self._reports(self._frame((5000).to_bytes(4, 'little') + b'\xaa' * 4)), 1)

    def test_decoder_index_error_is_not_reported(self):
        self.assertEqual(self._reports(_big(self.p), IndexError('x')), 0)

class TestConnectionBudget(_FreshThrottle):

    def test_pre_login_bytes_per_window(self):
        p = _prp()
        spy = _Spy(p.prp_protocol)
        frame = _big(p)
        n = budget.PRE_LOGIN_OUT // (60 * 1024)               # 4 fit, the 5th does not
        with mock.patch('core.security.report_conn') as rep, self.assertLogs(level='WARNING') as logs:
            for _ in range(n + 2):
                p.prp_protocol.decode_and_dispatch(frame)
        self.assertEqual(spy.ok, n)
        rep.assert_not_called()                               # a used-up budget is no abuse
        self.assertTrue(any('budget used up' in r for r in logs.output))

    def test_logged_in_has_no_connection_budget(self):
        p = _prp()
        _login(p)
        spy = _Spy(p.prp_protocol)
        frame = _big(p)
        for _ in range(8):
            p.prp_protocol.decode_and_dispatch(frame)
        self.assertEqual(spy.ok, 8)

    def test_window_recovers(self):
        now = [1000.0]
        b = budget.RxBudget(clock=lambda: now[0])
        b.spend(False, budget.PRE_LOGIN_OUT, 1.0)
        self.assertTrue(b.allowance(False).empty)
        self.assertFalse(b.allowance(True).empty)
        now[0] += budget.WINDOW_S + 1
        a = b.allowance(False)
        self.assertEqual((a.max_out, a.max_s, a.reduced), (MAX_OUT_PRP, MAX_S_PRP, False))

    def test_seconds_count_too(self):
        b = budget.RxBudget(clock=lambda: 5.0)
        b.spend(False, 10, budget.PRE_LOGIN_S - 1)
        a = b.allowance(False)
        self.assertTrue(a.reduced)
        self.assertAlmostEqual(a.max_s, 1.0)

    def test_window_list_stays_bounded(self):
        w = budget.SpendWindow(10 ** 9, 10 ** 6, clock=lambda: 1.0)
        for _ in range(5000):
            w.spend(1, 0.0)
        self.assertLessEqual(len(w._spent), 513)
        self.assertEqual(w.left()[0], 10 ** 9 - 5000)


class TestGlobalPreLogin(_FreshThrottle):
    """ SECURITY>PRP-38 SOLL-1: many connections cannot add up their budgets """

    def test_connections_share_the_global_window(self):
        spent = 0
        frames_ok = 0
        conns = [_prp() for _ in range(8)]
        spies = [_Spy(p.prp_protocol) for p in conns]
        frame = _big(conns[0])
        with mock.patch('core.security.report_conn') as rep, self.assertLogs(level='WARNING'):
            for p in conns:
                for _ in range(4):                            # 4 x 60 KiB fit the per-connection window
                    p.prp_protocol.decode_and_dispatch(frame)
        frames_ok = sum(s.ok for s in spies)
        spent = frames_ok * 60 * 1024
        self.assertLessEqual(spent, budget.GLOBAL_PRE_LOGIN_OUT)
        self.assertEqual(frames_ok, budget.GLOBAL_PRE_LOGIN_OUT // (60 * 1024))
        rep.assert_not_called()

    def test_logged_in_does_not_use_the_global_window(self):
        budget.GLOBAL_PRE_LOGIN.spend(budget.GLOBAL_PRE_LOGIN_OUT, 0.0)
        p = _prp()
        _login(p)
        spy = _Spy(p.prp_protocol)
        p.prp_protocol.decode_and_dispatch(_big(p))
        self.assertEqual(spy.ok, 1)

    def test_shared_window_unit(self):
        now = [0.0]
        shared = budget.SharedWindow(1000, 1.0, clock=lambda: now[0])
        a = budget.RxBudget(clock=lambda: now[0], shared=shared)
        b = budget.RxBudget(clock=lambda: now[0], shared=shared)
        a.spend(False, 800, 0.1)
        self.assertEqual(b.allowance(False).max_out, 200)
        now[0] += budget.WINDOW_S + 1
        self.assertEqual(b.allowance(False).max_out, 1000)

class TestBatchBudget(_FreshThrottle):

    def test_inner_frames_share_one_budget(self):
        p = _prp()
        _login(p)         # only the batch budget applies
        spy = _Spy(p.prp_protocol)
        inner = _big(p)                                       # 60 KiB each
        n = budget.BATCH_OUT // (60 * 1024)
        batch = bytes(p.prp_protocol.encode_frame(PRP_OPT_PRP_BATCH, True, inner * (n + 2), compress=True))
        with self.assertLogs(level='WARNING'):
            p.prp_protocol.decode_and_dispatch(batch)
        self.assertEqual(spy.ok, 1 + n)                       # the batch itself + n inner frames
        self.assertIsNone(p.prp_protocol._rx_budget.batch)    # reset after the batch

    def test_next_batch_gets_a_fresh_budget(self):
        p = _prp()
        _login(p)
        spy = _Spy(p.prp_protocol)
        inner = _big(p, size=1024)
        batch = bytes(p.prp_protocol.encode_frame(PRP_OPT_PRP_BATCH, True, inner * 3, compress=True))
        p.prp_protocol.decode_and_dispatch(batch)
        p.prp_protocol.decode_and_dispatch(batch)
        self.assertEqual(spy.ok, 8)

    def test_batch_budget_reset_when_an_inner_frame_raises(self):
        p = _prp()
        h = p.prp_protocol
        with mock.patch.object(h, '_prp_rx_batch_frames', side_effect=RuntimeError('x')):
            with self.assertRaises(RuntimeError):
                h._prp_rx_batch(b'')
        self.assertIsNone(h._rx_budget.batch)


if __name__ == '__main__':
    unittest.main()
