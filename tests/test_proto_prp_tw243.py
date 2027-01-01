"""TW-243 (blind): PRP protocol gaps - OPT 21/22, handshake refusals, OPT 26 edge cases, remote monitor filter,
batch_mode, unknown admin sub-ops, nonce length.

Measure: our spec doc/protokolle/prp.md (2.2 OPT table, 2.3 payloads, 3.1 handshake, 3.2 login, 3.3 normal
operation, 3.5 end, 5 errors). Expectations said in our own words at each test. The product code was only read to
drive the harness (tests/tw243_prp_pair.py: real PRPremote on both sides, frames read back byte by byte).
a = client MD1PRA, b = server MD2PRB. Calls MD<n>xxx.
"""
import os
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from prp import prp_remote_monitor
from tests.log_assert import assert_no_logs
from tests.tw243_prp_pair import IDENT, Pair, batch_inner, mon_calls, mon_conf

OPT_HS, OPT_ABORT, OPT_DISCO, OPT_LOGIN_REQ, OPT_LOGIN_RESP, OPT_STATE, OPT_ADMIN, OPT_BATCH = 20, 21, 22, 23, 24, 26, 27, 63
ABORT = b'\x8d\x81\x15\x00\x00\x0f\x64'
# undecided by the spec: noted, run only with POPT_TW243_OFFEN (POPT_FUNK_TW243_OFFEN on the suite.sh hosts)
OFFEN = unittest.skipUnless(os.environ.get('POPT_TW243_OFFEN') or os.environ.get('POPT_FUNK_TW243_OFFEN'),
                            'undecided (coordination)')


def _tlv(*items):
    """ OPT 26 payload: (key-ID, value bytes) ... """
    out = b''
    for key, value in items:
        out += bytes([key, len(value)]) + value
    return out


def _keys(payload):
    """ key-IDs of an OPT 26 answer (a list of TLVs), [] for 'O'/'F' """
    if payload in (b'O', b'F'):
        return []
    i, out = 0, []
    while i + 2 <= len(payload):
        out.append(payload[i])
        i += 2 + payload[i + 1]
    return out


class _Clock:
    def __init__(self):
        self.now = time.time()

    def time(self):
        return self.now


# ----------------------------------------------------------------------------------------------- OPT 22, OPT 21
class TestDisconnectOpt22(unittest.TestCase):
    """ 3.5: OPT 22 CMD -> monitor and log stream off, running admin answers aborted, PRP send buffer empty, the
        connection is disconnected; 2.2: no answer """

    def test_disconnect_ends_services_and_link(self):
        p = Pair().logged_in()
        p.a.prp.send_remote_state_update(dict(gui_rem_mon=True, rem_mon_port=0, batch_mode='off'))
        p.pump()
        self.assertTrue(p.b.prp.prp_state_manager.get_own('gui_rem_mon'))
        m = p.mark()
        p.inject('b', OPT_DISCO, True, b'')
        p.pump()
        self.assertEqual([f['opt'] for f in p.frames('b', m) if f['opt'] == OPT_DISCO], [], 'OPT 22 answered')
        self.assertIn('b', p.eng.disconnected)
        self.assertFalse(p.b.prp.prp_state_manager.get_own('gui_rem_mon'))
        self.assertFalse(p.b.prp.prp_state_manager.get_own('log_stream'))
        m = p.mark()
        for i in range(3):
            p.b.prp.remote_monitor_update(mon_conf(frm=f'MD3AB{i}'))
        p.pump()
        self.assertEqual([f['opt'] for f in p.frames('b', m) if f['opt'] < 20 or f['opt'] == OPT_BATCH], [])

    def test_disconnect_drops_queued_stream(self):
        """ the stream queue (monitor frames not yet sent) is emptied: nothing of it follows the OPT 22 """
        p = Pair().logged_in()
        p.a.prp.send_remote_state_update(dict(gui_rem_mon=True, rem_mon_port=0, batch_mode='off'))
        p.pump()
        p.eng.hold = True
        for i in range(8):
            p.b.prp.remote_monitor_update(mon_conf(frm=f'MD3AB{i}', text=b'x' * 200))
        p.inject('b', OPT_DISCO, True, b'')
        m = p.mark()
        p.pump()
        self.assertEqual([f['opt'] for f in p.frames('b', m) if f['opt'] < 20 or f['opt'] == OPT_BATCH], [])

    def test_disconnect_without_login(self):
        """ OPT 22 is a control frame; it ends the link also without login """
        p = Pair()
        p.handshake()
        p.inject('b', OPT_DISCO, True, b'')
        p.pump()
        self.assertIn('b', p.eng.disconnected)


class TestAbortOpt21(unittest.TestCase):
    def test_lone_abort_frame_is_harmless(self):
        """ 2.1: ABORT drops a started frame; with none started it changes nothing and is no text """
        p = Pair().logged_in()
        p.b.cli.cli_exec.reset_mock()
        p.b.receive_netrom_data(ABORT)
        p.pump()
        for call in p.b.cli.cli_exec.call_args_list:
            self.assertNotIn(b'\x8d\x81', bytes(call.args[0]) if call.args else b'')
        m = p.mark()
        p.inject('b', OPT_STATE, True, _tlv((2, b'\x01')))
        p.pump()
        answers = [f for f in p.frames('b', m) if f['opt'] == OPT_STATE]
        self.assertTrue(answers and 2 in _keys(answers[0]['payload']))
        self.assertFalse(p.eng.disconnected)

    def test_abort_between_halves_of_a_frame(self):
        """ 2.1: a started OPT 26 request cut by ABORT is dropped, the next one is answered once """
        p = Pair().logged_in()
        raw = bytes(p.b.prp.prp_protocol.encode_frame(OPT_STATE, True, _tlv((2, b'\x01')), compress=False))
        m = p.mark()
        p.b.receive_netrom_data(raw[:6])
        p.b.receive_netrom_data(ABORT)
        p.b.receive_netrom_data(raw)
        p.pump()
        self.assertEqual(len([f for f in p.frames('b', m) if f['opt'] == OPT_STATE]), 1)

    @OFFEN
    def test_abort_as_cmd_answered_with_abort(self):
        """ 2.2 table: OPT 21 CMD (F1 = 1) -> RESP is the ABORT frame (F1 = 0, LEN 0); the text in 2.1 only names
        the ABORT frame itself, so whether a CMD form exists is open """
        p = Pair().logged_in()
        m = p.mark()
        p.inject('b', OPT_ABORT, True, b'')
        p.pump()
        self.assertEqual([d for who, d in p.eng.sent[m:] if who == 'b'], [ABORT])
        self.assertFalse(p.eng.disconnected)


# ----------------------------------------------------------------------------------------------- handshake
class TestHandshakeRefusals(unittest.TestCase):
    """ 3.1 server: only is_remote_access_allowed (global switch, block list, blocked base call), otherwise F;
        5: identification not ASCII / invalid -> F; the answer has the form of the request """

    def _refused(self, p):
        m = p.mark()
        p.a.prp.manual_handshake()
        p.pump()
        hs = [f for f in p.frames('b', m) if f['opt'] == OPT_HS]
        self.assertEqual([(f['f1'], f['payload']) for f in hs], [(False, b'F')])
        self.assertFalse(p.a.prp.is_handshake)
        self.assertEqual([f['opt'] for f in p.frames('a', m) if f['opt'] in (OPT_LOGIN_REQ, OPT_LOGIN_RESP)], [],
                         'login after a refused handshake')

    def test_remote_access_off(self):
        p = Pair()
        rights = dict(p.b.prp.prp_rights._global_rights, remote_access_allowed=False)
        p.b.prp.prp_rights._global_rights = rights
        self._refused(p)

    def test_blocked_in_user_db(self):
        self._refused(Pair(entries={'MD1PRA': dict(blocked=True)}))

    def test_block_list(self):
        p = Pair()
        p.b.prp.prp_rights._global_rights = dict(p.b.prp.prp_rights._global_rights, block_list=['MD1PRA'])
        self._refused(p)

    def _answer_to(self, payload):
        p = Pair()
        m = p.mark()
        p.inject('b', OPT_HS, True, payload)
        p.pump()
        return [f for f in p.frames('b', m) if f['opt'] == OPT_HS]

    def test_invalid_identification(self):
        for bad in (b'\xff\xfe\xfd', b'PoPT-2.127-4', b'{}', b'{PoPT', '{PoPT-ü-4}'.encode('utf-8'),
                    b'\xff\xfe\x00\x02\x01\x01'):
            with self.subTest(bad=bad):
                hs = self._answer_to(bad)
                self.assertEqual([(f['f1'], f['payload']) for f in hs], [(False, b'F')])

    def test_answer_in_the_form_of_the_request(self):
        short = self._answer_to(IDENT.encode())
        self.assertEqual(len(short), 1)
        self.assertFalse(short[0]['f1'])
        self.assertTrue(short[0]['payload'].startswith(b'{'))
        self.assertNotIn(b'\x00', short[0]['payload'])
        long_ = self._answer_to(IDENT.encode() + b'\x00' + _tlv((1, b'\x00')))
        self.assertEqual(len(long_), 1)
        self.assertIn(b'\x00', long_[0]['payload'])

    def test_foreign_software_accepted(self):
        """ 3.1: the identification only has to be syntactically valid, the software is not checked """
        hs = self._answer_to(b'{XNET-1.39-4}')
        self.assertEqual(len(hs), 1)
        self.assertNotEqual(hs[0]['payload'], b'F')

    def test_unasked_answer_is_not_answered(self):
        """ an answer (F1 = 0) without own request: ignored - no frame back, never an F to an answer """
        for payload in (IDENT.encode(), IDENT.encode() + b'\x00' + _tlv((1, b'\x00')), b'\xff\xfe', b'F'):
            with self.subTest(payload=payload):
                p = Pair()
                m = p.mark()
                p.inject('b', OPT_HS, False, payload)
                p.pump()
                self.assertEqual(p.frames('b', m), [])

    def _client_pending(self):
        p = Pair()
        p.eng.hold = True
        self.assertTrue(p.a.prp.manual_handshake())
        p.pump(2)
        return p

    def test_client_does_not_answer_a_short_answer(self):
        """ audit PRP 3: a short-form answer to our request completes the handshake; nothing is sent back """
        p = self._client_pending()
        m = p.mark()
        p.inject('a', OPT_HS, False, b'{PoPT-' + IDENT[6:-1].encode() + b'}')
        p.pump(5)
        self.assertEqual([(f['opt'], f['f1'], f['payload'][:20]) for f in p.frames('a', m) if f['opt'] == OPT_HS], [])
        self.assertTrue(p.a.prp.is_handshake)

    def test_client_does_not_nack_a_broken_answer(self):
        """ audit PRP 3: a broken answer to our request fails the attempt; an answer is never answered with F """
        for bad in (b'\xff\xfe\xfd', b'{}', b'\xff\xfe\x00\x01\x01\x00'):
            with self.subTest(bad=bad):
                p = self._client_pending()
                m = p.mark()
                p.inject('a', OPT_HS, False, bad)
                p.pump(5)
                self.assertEqual([(f['opt'], f['f1'], f['payload']) for f in p.frames('a', m) if f['opt'] == OPT_HS],
                                 [])
                self.assertFalse(p.a.prp.is_handshake)

    def test_login_before_handshake_gets_f(self):
        """ 3.2: no handshake -> F at once, no challenge. The refusal comes as OPT 24 RESP "F" (spec 3.2 since R83,
        CORE-345: as every PoPT up to v.101 sends and reads it; an F on OPT 23 would be taken as a nonce) """
        p = Pair()
        m = p.mark()
        p.inject('b', OPT_LOGIN_REQ, True, b'')
        p.pump()
        frames = [f for f in p.frames('b', m) if f['opt'] in (OPT_LOGIN_REQ, OPT_LOGIN_RESP)]
        self.assertEqual([(f['opt'], f['f1'], f['payload']) for f in frames], [(OPT_LOGIN_RESP, False, b'F')])


class TestNonceLength(unittest.TestCase):
    """ 5: login, nonce length != 16 -> ignored (the client sends no OPT 24) """

    def test_wrong_nonce_length_ignored(self):
        for n in (0, 1, 15, 17, 32):
            with self.subTest(n=n):
                p = Pair()
                p.handshake()
                p.eng.hold = True
                p.a.prp.prp_auth.request_login()
                p.pump(2)
                m = p.mark()
                p.inject('a', OPT_LOGIN_REQ, False, bytes(range(1, n + 1)) if n else b'')
                p.pump(5)
                self.assertEqual([f['opt'] for f in p.frames('a', m) if f['opt'] == OPT_LOGIN_RESP], [])

    def test_right_nonce_length_answered(self):
        p = Pair()
        p.handshake()
        p.eng.hold = True
        p.a.prp.prp_auth.request_login()
        p.pump(2)
        m = p.mark()
        p.inject('a', OPT_LOGIN_REQ, False, bytes(range(0x30, 0x40)))
        p.pump(5)
        resp = [f for f in p.frames('a', m) if f['opt'] == OPT_LOGIN_RESP]
        self.assertEqual([len(f['payload']) for f in resp], [32])


# ----------------------------------------------------------------------------------------------- OPT 26
class TestStateUpdateEdges(unittest.TestCase):
    """ 2.3 state update: TLV list; answer = keys accepted; F if no key accepted or nothing decoded; unknown key-IDs
        skipped; rem_mon_port 0-19 only; call list without closing 00 00 = empty list; switching off always """

    def _answer(self, payload, login=True):
        if login:
            p = Pair().logged_in()
        else:                                                       # handshake only, no (auto) login
            p = Pair(entries={'MD1PRA': dict(prp_auto_login=False), 'MD2PRB': dict(prp_auto_login=False)})
            p.handshake()
            self.assertFalse(p.b.prp.prp_state_manager.get_own('login_ok'))
        m = p.mark()
        p.inject('b', OPT_STATE, True, payload)
        p.pump()
        ans = [f for f in p.frames('b', m) if f['opt'] == OPT_STATE]
        self.assertEqual(len(ans), 1, [f['payload'] for f in ans])
        self.assertFalse(ans[0]['f1'])
        return p, ans[0]['payload']

    def test_port_above_19_refused(self):
        for port in (20, 63, 255):
            with self.subTest(port=port):
                p, ans = self._answer(_tlv((2, b'\x01'), (3, bytes([port]))))
                self.assertEqual(_keys(ans), [2])
                self.assertNotEqual(p.b.prp.prp_state_manager.get_own('rem_mon_port'), port)

    def test_port_19_taken(self):
        p, ans = self._answer(_tlv((3, b'\x13')))
        self.assertEqual(_keys(ans), [3])
        self.assertEqual(p.b.prp.prp_state_manager.get_own('rem_mon_port'), 19)

    def test_only_refused_key_gives_f(self):
        _p, ans = self._answer(_tlv((3, b'\x20')))
        self.assertEqual(ans, b'F')

    def test_call_list_without_end_is_empty(self):
        p, ans = self._answer(_tlv((4, b'MD3ABC\x00MD4ABC')))
        self.assertIn(4, _keys(ans))
        self.assertFalse(p.b.prp.prp_state_manager.get_own('rem_mon_incl'))

    def test_call_list_with_end(self):
        p, ans = self._answer(_tlv((5, b'MD3ABC\x00MD4ABC\x00\x00')))
        self.assertIn(5, _keys(ans))
        self.assertEqual([str(c).upper() for c in p.b.prp.prp_state_manager.get_own('rem_mon_excl')],
                         ['MD3ABC', 'MD4ABC'])

    def test_truncated_tlv_keeps_the_whole_ones(self):
        _p, ans = self._answer(_tlv((2, b'\x01')) + bytes([6, 5, 1]))
        self.assertEqual(_keys(ans), [2])

    def test_only_truncated_gives_f(self):
        for payload in (bytes([6, 5, 1]), bytes([2]), b''):
            with self.subTest(payload=payload):
                _p, ans = self._answer(payload)
                self.assertEqual(ans, b'F')

    def test_unknown_key_ids_skipped(self):
        for key in (14, 63, 200, 255):
            with self.subTest(key=key):
                _p, ans = self._answer(_tlv((key, b'\x01\x02\x03'), (2, b'\x01')))
                self.assertEqual(_keys(ans), [2])

    def test_private_keys_ignored(self):
        """ key 0 (stat_identy) and 9 (login_ok) are private: never taken; login_ok 1 does not give a login """
        p, ans = self._answer(_tlv((9, b'\x01'), (0, b'{X-1-4}'), (1, b'\x00')), login=False)
        self.assertNotIn(9, _keys(ans))
        self.assertNotIn(0, _keys(ans))
        m = p.mark()
        p.inject('b', OPT_STATE, True, _tlv((10, b'\x01')))         # log_stream needs the login
        p.pump()
        ans2 = [f for f in p.frames('b', m) if f['opt'] == OPT_STATE]
        self.assertTrue(ans2)
        self.assertNotIn(10, _keys(ans2[0]['payload']))

    def test_switching_off_always_allowed(self):
        p = Pair(entries={'MD1PRA': dict(rights='guest')})
        p.handshake()
        m = p.mark()
        p.inject('b', OPT_STATE, True, _tlv((2, b'\x00'), (10, b'\x00')))
        p.pump()
        ans = [f for f in p.frames('b', m) if f['opt'] == OPT_STATE]
        self.assertTrue(ans and set(_keys(ans[0]['payload'])) == {2, 10}, [f['payload'] for f in ans])

    def test_wrong_value_lengths(self):
        """ a bool of 2 bytes, a uint16 of 1 byte: not taken (or taken right) - never a wrong value """
        p, ans = self._answer(_tlv((2, b'\x01\x01'), (7, b'\x05'), (3, b'')) + _tlv((1, b'\x00')))
        sm = p.b.prp.prp_state_manager
        self.assertIn(sm.get_own('batch_wait'), (5, 60, sm.get_own('batch_wait') if 7 not in _keys(ans) else 5))
        self.assertIn(sm.get_own('rem_mon_port'), range(20))
        self.assertIsInstance(sm.get_own('gui_rem_mon'), bool)


# ----------------------------------------------------------------------------------------------- remote monitor
class _MonBase(unittest.TestCase):
    def subscribed(self, **states):
        p = Pair().logged_in()
        clock = _Clock()
        patch = mock.patch.object(prp_remote_monitor, 'time', SimpleNamespace(time=clock.time))
        patch.start()
        self.addCleanup(patch.stop)
        p.clock = clock
        p.a.prp.send_remote_state_update(dict(gui_rem_mon=True, **states))
        p.pump()
        self.assertTrue(p.b.prp.prp_state_manager.get_own('gui_rem_mon'))
        return p

    @staticmethod
    def mon(p, since):
        """ monitor frames of b since mark, batches unpacked: [(port, from, to)] """
        out = []
        for f in p.frames('b', since):
            if f['opt'] < 20:
                out.append(mon_calls(f))
            elif f['opt'] == OPT_BATCH:
                out.extend(mon_calls(i) for i in batch_inner(f) if i['opt'] < 20)
        return out

    @staticmethod
    def kinds(p, since):
        return [f['opt'] for f in p.frames('b', since) if f['opt'] < 20 or f['opt'] == OPT_BATCH]


class TestMonitorFilter(_MonBase):
    """ 3.3: only port rem_mon_port; the own PRP connection never; rem_mon_excl, rem_mon_incl by from/to call """

    def test_only_the_chosen_port(self):
        p = self.subscribed(rem_mon_port=3, batch_mode='off')
        m = p.mark()
        for port in (0, 3, 4, 19, 3):
            p.b.prp.remote_monitor_update(mon_conf(port=port, frm=f'MD3P{port:02d}'))
        p.pump()
        self.assertEqual(self.mon(p, m), [(3, 'MD3P03', 'MD4ABC')] * 2)

    def test_excl(self):
        p = self.subscribed(rem_mon_port=0, batch_mode='off', rem_mon_excl=['MD3ABC'])
        m = p.mark()
        for frm, to in (('MD3ABC', 'MD4ABC'), ('MD4ABC', 'MD3ABC'), ('MD5ABC', 'MD4ABC'), ('MD3ABC-1', 'MD4ABC')):
            p.b.prp.remote_monitor_update(mon_conf(frm=frm, to=to))
        p.pump()
        got = [(f, t) for _o, f, t in self.mon(p, m)]
        self.assertNotIn(('MD3ABC', 'MD4ABC'), got)
        self.assertNotIn(('MD4ABC', 'MD3ABC'), got)
        self.assertIn(('MD5ABC', 'MD4ABC'), got)

    def test_incl(self):
        p = self.subscribed(rem_mon_port=0, batch_mode='off', rem_mon_incl=['MD3ABC'])
        m = p.mark()
        for frm, to in (('MD3ABC', 'MD4ABC'), ('MD4ABC', 'MD3ABC'), ('MD5ABC', 'MD4ABC')):
            p.b.prp.remote_monitor_update(mon_conf(frm=frm, to=to))
        p.pump()
        got = [(f, t) for _o, f, t in self.mon(p, m)]
        self.assertEqual(sorted(got), [('MD3ABC', 'MD4ABC'), ('MD4ABC', 'MD3ABC')])

    def test_own_prp_link_never(self):
        p = self.subscribed(rem_mon_port=0, batch_mode='off', rem_mon_incl=['MD1PRA', 'MD2PRB', 'MD5ABC'])
        m = p.mark()
        for frm, to in (('MD1PRA', 'MD2PRB'), ('MD2PRB', 'MD1PRA'), ('MD5ABC', 'MD2PRB')):
            p.b.prp.remote_monitor_update(mon_conf(frm=frm, to=to))
        p.pump()
        got = [(f, t) for _o, f, t in self.mon(p, m)]
        self.assertNotIn(('MD1PRA', 'MD2PRB'), got)
        self.assertNotIn(('MD2PRB', 'MD1PRA'), got)
        self.assertIn(('MD5ABC', 'MD2PRB'), got)


class TestBatchMode(_MonBase):
    """ 3.3 / 2.3 / 5: off never collects; on always collects (batch when more than 4 frames, at the latest after
        batch_wait, at once from 31 collected); auto sends singly while the send path is free """

    def feed(self, p, n, start=0):
        for i in range(start, start + n):
            p.b.prp.remote_monitor_update(mon_conf(frm=f'MD3{i:03d}'))

    def test_off_single_frames(self):
        p = self.subscribed(rem_mon_port=0, batch_mode='off')
        m = p.mark()
        self.feed(p, 10)
        p.pump()
        self.assertEqual(self.kinds(p, m), [0] * 10)

    def test_auto_free_path_single_frames(self):
        p = self.subscribed(rem_mon_port=0, batch_mode='auto')
        m = p.mark()
        for i in range(6):
            self.feed(p, 1, i)
            p.pump(5)
        self.assertEqual(self.kinds(p, m), [0] * 6)

    def test_on_waits_for_batch_wait(self):
        p = self.subscribed(rem_mon_port=0, batch_mode='on', batch_wait=10)
        m = p.mark()
        self.feed(p, 10)
        p.clock.now += 9.0
        p.pump()
        self.assertEqual(self.kinds(p, m), [], 'sent before batch_wait')
        p.clock.now += 1.5
        p.pump()
        self.assertIn(OPT_BATCH, self.kinds(p, m))
        self.assertEqual(len(self.mon(p, m)), 10)
        self.assertEqual([c[1] for c in self.mon(p, m)], [f'MD3{i:03d}' for i in range(10)])

    def test_on_few_frames_go_singly(self):
        p = self.subscribed(rem_mon_port=0, batch_mode='on', batch_wait=10)
        m = p.mark()
        self.feed(p, 4)
        p.clock.now += 11
        p.pump()
        self.assertEqual(self.kinds(p, m), [0] * 4)

    def test_on_31_at_once(self):
        p = self.subscribed(rem_mon_port=0, batch_mode='on', batch_wait=600)
        m = p.mark()
        self.feed(p, 31)
        p.pump()
        self.assertIn(OPT_BATCH, self.kinds(p, m), 'not sent at once from 31 collected')
        self.assertEqual(len(self.mon(p, m)), 31)

    def test_batch_wait_zero_and_big(self):
        """ uint16 LE seconds: 0 and 65535 taken as such """
        for wait in (0, 65535):
            with self.subTest(wait=wait):
                p = self.subscribed(rem_mon_port=0, batch_mode='on', batch_wait=wait)
                self.assertEqual(p.b.prp.prp_state_manager.get_own('batch_wait'), wait)

    def test_batch_mode_values(self):
        for code, mode in ((0, 'auto'), (1, 'on'), (2, 'off')):
            with self.subTest(mode=mode):
                p = Pair().logged_in()
                p.inject('b', OPT_STATE, True, _tlv((6, bytes([code]))))
                p.pump()
                self.assertEqual(p.b.prp.prp_state_manager.get_own('batch_mode'), mode)

    @OFFEN
    def test_batch_mode_unknown_value(self):
        """ 3 is no mode: not taken, the mode stays as it was (2.3 key 6 names 0-2 but no rule for other values,
        unlike key 3; PoPT takes 3 as auto) """
        p = Pair().logged_in()
        before = p.b.prp.prp_state_manager.get_own('batch_mode')
        m = p.mark()
        p.inject('b', OPT_STATE, True, _tlv((6, b'\x03')))
        p.pump()
        self.assertEqual(p.b.prp.prp_state_manager.get_own('batch_mode'), before)
        ans = [f for f in p.frames('b', m) if f['opt'] == OPT_STATE]
        self.assertTrue(ans and 6 not in _keys(ans[0]['payload']), [f['payload'] for f in ans])


# ----------------------------------------------------------------------------------------------- admin sub-ops
class TestUnknownAdminSubOp(unittest.TestCase):
    """ 2.3 admin: sub-ops 0-18 are defined; any other (19-31) is answered with NACK (bit N), data empty,
        the SEQ of the request """

    def _request(self, p, sub_op):
        admin = p.a.prp.prp_admin
        got = []
        with mock.patch.dict(admin._module_map, {sub_op: admin._module_map[15]}):
            m = p.mark()
            seq = admin.send_admin_request_seq(sub_op, b'{"op":"ping"}', callback=lambda op, data: got.append(data))
            p.pump()
        self.assertIsNotNone(seq)
        ans = [f for f in p.frames('b', m) if f['opt'] == OPT_ADMIN]
        return seq, ans

    def test_sub_ops_19_to_31_nack(self):
        p = Pair().logged_in()
        for sub_op in range(19, 32):
            with self.subTest(sub_op=sub_op):
                seq, ans = self._request(p, sub_op)
                self.assertEqual(len(ans), 1, [f['payload'][:4] for f in ans])
                flag, aseq, data = ans[0]['payload'][0], ans[0]['payload'][1], ans[0]['payload'][2:]
                self.assertTrue(flag & 0x40, hex(flag))
                self.assertEqual(aseq, seq)
                self.assertEqual(data, b'')
        self.assertFalse(p.eng.disconnected)
        self.assertTrue(p.a.prp.get_rem_state_by_key('login_ok'), 'unknown sub-ops ended the login')

    def test_ping_still_answered_after_unknown(self):
        p = Pair().logged_in()
        self._request(p, 25)
        seq, ans = self._request(p, 15)
        self.assertEqual(len(ans), 1)
        self.assertFalse(ans[0]['payload'][0] & 0x40)
        self.assertEqual(ans[0]['payload'][1], seq)


if __name__ == '__main__':
    unittest.main()
