"""UDS1 over PRP OPT 29 (PRIO 91 S3e): real PRP frames between two real SyncHubs (tests/prp_uds1_link.py).
Login and right gates fail closed, old peers get nothing, a REQ needs the peer's login and right here, no ACK,
nothing in the background, and the byte budget including the PRP frame. Calls invented (MD<n>xxx), no user data.
"""
import os
import unittest

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB.sync import keys, session, state, uds1
from prp.prp_const import PRP_OPT_USERDB_SYNC, PRP_FNC_USERDB_SYNC, PRP_FNC_TAB, PRP_USERDB_SYNC_MAX, \
    PRP_USERDB_SYNC_WIRE_MAX, PRP_FESC, PRP_FEND
from prp.prp_userdb_sync import is_request, remote_supports_userdb_sync, PRPUserDBSync, prp_wire_len
from tests.log_assert import assert_no_logs
from tests.prp_uds1_link import PrpEnd, Link, frame_opt, PRP_FRAME_BYTES

KEY = 'c0ffee12' * 8           # made up for the test


class Clock:
    def __init__(self, t=1798000000.0):
        self.t = t

    def __call__(self):
        return self.t


class Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.clock = Clock()
        tmp = self.tmp_data_dir if hasattr(self, 'tmp_data_dir') else os.getcwd()
        self.hubs, self.dbs, self.states = {}, {}, {}
        for name, call in (('a', 'MD1AAA'), ('b', 'MD2BBB')):
            db = UserDB()
            partners = keys.SyncPartners(os.path.join(tmp, f'{name}_keys.json'))
            st = state.SyncState(os.path.join(tmp, f'{name}_sync.json'))
            self.hubs[call] = session.SyncHub(db, partners, st, own_calls=lambda c=call: [c], clock=self.clock,
                                              audit=lambda *a, **k: None)
            self.dbs[call], self.states[call] = db, st
        self.ha, self.hb = self.hubs['MD1AAA'], self.hubs['MD2BBB']
        self.ha.partners.set_partner('MD2BBB')
        self.hb.partners.set_partner('MD1AAA')
        self.a, self.b = PrpEnd('MD1AAA', self.ha), PrpEnd('MD2BBB', self.hb)
        self.link = Link(self.a, self.b)

    def put(self, call, who, **fields):
        self.dbs[call].update(who, fields, 'U', ts=int(self.clock()) - 100, create=True)

    def login_a_at_b(self):
        self.a.we_logged_in = True
        self.b.peer_logged_in = True
        self.link.task()

    def payloads(self, call=None):
        out = []
        for c, frame in self.link.wire:
            if call is None or c == call:
                self.assertEqual(frame_opt(frame), (PRP_OPT_USERDB_SYNC, True, False))
                out.append(frame[5:-2].replace(PRP_FESC + b'\x92', PRP_FEND).replace(PRP_FESC + b'\x9b', PRP_FESC))
        return out


class TestFetchOffer(Base):
    def test_fetch_over_prp_frames_one_frame_per_message_no_ack(self):
        self.put('MD2BBB', 'MD5ABC', name='Erika', qth='Musterstadt')
        self.login_a_at_b()
        self.assertTrue(self.ha.has_link('MD2BBB') and self.hb.has_link('MD1AAA'))
        self.assertEqual(self.link.wire, [])                    # linking sends nothing (no background sync)
        self.assertEqual(self.ha.fetch('MD2BBB', full=True), '')
        self.link.pump()
        req, data = self.payloads()
        self.assertTrue(req.startswith(b'UDS1 REQ MD1AAA '))
        self.assertTrue(data.startswith(b'UDS1 DATA MD2BBB '))
        self.assertEqual(self.link.frames_from('MD1AAA'), 1)    # one REQ, no ACK for the DATA
        self.assertEqual(self.link.frames_from('MD2BBB'), 1)
        self.assertIn(('MD1AAA', PRP_FNC_USERDB_SYNC), self.b.right_calls)
        (rev,) = self.ha.reviews()
        self.assertEqual((rev['partner'], rev['kind'], rev['n']), ('MD2BBB', 'fetch', 2))     # two fields
        self.assertEqual(self.ha.apply(rev['id'])[0], '')
        self.assertEqual(self.dbs['MD1AAA'].get_entry('MD5ABC', add_new=False).Name, 'Erika')

    def test_byte_budget_single_change(self):
        """ one QTH change: REQ + one DATA; the PRP frame adds 7 bytes per message (+ escaping) """
        self.put('MD2BBB', 'MD5ABC', qth='Neustadt')
        self.login_a_at_b()
        self.ha.fetch('MD2BBB', full=True)
        self.link.pump()
        msgs = self.payloads()
        self.assertEqual(len(msgs), 2)
        overhead = self.link.bytes_from() - sum(len(m) for m in msgs)
        escapes = sum(m.count(PRP_FESC) + m.count(PRP_FEND) for m in msgs)
        self.assertEqual(overhead, 2 * PRP_FRAME_BYTES + escapes)
        self.assertLessEqual(self.link.bytes_from(), 110)       # measured 92 on ba567bb86 (before 116)

    def fill(self, n):
        for i in range(n):
            self.put('MD2BBB', f'MD{i % 9 + 1}{chr(65 + i // 26 % 26)}{chr(65 + i % 26)}{chr(65 + i % 7)}',
                     name=f'Name{i}', qth=f'Ort{i * 7919}')

    def fetch_all(self, full=True):
        self.link.wire.clear()
        self.ha.fetch('MD2BBB', full=full)
        self.link.pump()
        return self.payloads()

    def assert_frames(self, msgs):
        """ every frame: head fixed at 7 bytes, prp_wire_len exact, never over 2048 bytes on the wire """
        for (_c, frame), msg in zip(self.link.wire, msgs):
            self.assertEqual(len(frame), prp_wire_len(msg))
            self.assertEqual(len(frame) - len(msg) - msg.count(PRP_FESC) - msg.count(PRP_FEND), PRP_FRAME_BYTES)
            self.assertLessEqual(len(frame), PRP_USERDB_SYNC_WIRE_MAX)

    def test_budget_nothing_new_100(self):
        """ KOORDINATION 25.12.: totals on the wire with frames - nothing new <= 100 B """
        self.put('MD2BBB', 'MD5ABC', qth='Neustadt')
        self.login_a_at_b()
        self.fetch_all()
        self.ha.apply(self.ha.reviews()[0]['id'])
        msgs = self.fetch_all(full=False)
        self.assertEqual([m.split(b' ')[1] for m in msgs], [b'REQ', b'DATA'])
        self.assert_frames(msgs)
        self.assertLessEqual(self.link.bytes_from(), 100)

    def test_budget_one_field_130(self):
        self.put('MD2BBB', 'MD5ABC', qth='Neustadt')
        self.login_a_at_b()
        msgs = self.fetch_all()
        self.assertEqual(len(msgs), 2)
        self.assert_frames(msgs)
        self.assertLessEqual(self.link.bytes_from(), 130)

    def test_budget_100_entries_2_fields_1250(self):
        self.fill(100)
        self.login_a_at_b()
        msgs = self.fetch_all()
        self.assert_frames(msgs)
        self.assertEqual(self.link.frames_from('MD1AAA'), 1)    # one REQ, no per-part answer
        self.assertLessEqual(self.link.bytes_from(), 1250)
        (rev,) = self.ha.reviews()
        self.assertEqual(rev['n'], 198)                         # MD1AAA = a itself, never from a partner (F3)

    def test_budget_counter_checks(self):
        """ Gegenprobe: the checks see escaping and the wire limit """
        self.assertEqual(prp_wire_len(b''), 7)
        self.assertEqual(prp_wire_len(b'UDS1'), 11)
        self.assertEqual(prp_wire_len(bytes([0x8D, 0x8F, 0x41])), 7 + 3 + 2)
        self.login_a_at_b()
        sync = self.a.prp_userdb_sync
        head = b'UDS1 DATA MD1AAA 1 r=1\n'
        fit = head + b'A' * (PRP_USERDB_SYNC_WIRE_MAX - 7 - len(head))
        self.assertEqual(prp_wire_len(fit), PRP_USERDB_SYNC_WIRE_MAX)
        self.assertTrue(sync.send(fit))
        self.assertEqual(len(self.a.out.pop()), PRP_USERDB_SYNC_WIRE_MAX)
        over = fit[:-1] + b'\x8d'                               # same length, one escape: 2049 on the wire
        with self.assertLogs(level='ERROR') as cm:
            self.assertFalse(sync.send(over))
        self.assertIn('2049 on the wire', ''.join(cm.output))
        self.assertEqual(self.a.out, [])

    def test_oversize_part_never_silent_hub_gets_the_error(self):
        """ TESTWACHE r64 (1c223df4d): a part over 2048 B on the wire went nowhere without a word. Now send()
        says False, the serving hub ends its answer with 'send', and an ERROR line is written """
        self.put('MD2BBB', 'MD5ABC', name='Erika')
        self.login_a_at_b()
        self.b.uid = f'MD2BBB:{self.id()}'                      # own throttle key for the ERROR line
        real = self.b.prp_userdb_sync.send
        self.b.prp_userdb_sync.send = lambda data: real(data + b'\x8d' * PRP_USERDB_SYNC_WIRE_MAX)  # too large
        self.hb.set_link('MD1AAA', self.b.prp_userdb_sync.send, 'MD2BBB')
        with self.assertLogs(level='ERROR') as cm:
            self.ha.fetch('MD2BBB', full=True)
            self.link.pump()
        self.assertIn('not sent', ''.join(cm.output))
        self.assertEqual(self.link.frames_from('MD2BBB'), 0)
        self.assertEqual(self.hb.link_state('MD1AAA')['error'], 'send')

    def test_oversize_counter_check_normal_part_no_error(self):
        self.put('MD2BBB', 'MD5ABC', name='Erika')
        self.login_a_at_b()
        with assert_no_logs(self, level='ERROR'):
            self.ha.fetch('MD2BBB', full=True)
            self.link.pump()
        self.assertEqual(self.link.frames_from('MD2BBB'), 1)
        self.assertEqual(self.hb.link_state('MD1AAA')['error'], '')

    def test_userdb_copy_of_prp_wire_len_is_equal(self):
        """ USERDB>PRP-8: UserDB/sync keeps its own copy (no import of prp/); both must count the same """
        import random
        rnd = random.Random(29)
        samples = [b'', b'UDS1', bytes([0x8D]) * 50, bytes([0x8F, 0x8D, 0x81]) * 30, bytes(range(256))]
        samples += [bytes(rnd.getrandbits(8) for _ in range(rnd.randrange(1, 2100))) for _ in range(50)]
        for data in samples:
            self.assertEqual(uds1.prp_wire_len(data), prp_wire_len(data))

    def test_large_delta_never_over_2048_on_the_wire(self):
        """ 400 entries: whatever the hub cuts, no frame over 2048 bytes leaves (DEV-UserDB cuts by prp_wire_len) """
        self.fill(400)
        self.login_a_at_b()
        self.fetch_all()
        for _c, frame in self.link.wire:
            self.assertLessEqual(len(frame), PRP_USERDB_SYNC_WIRE_MAX)

    def test_offer_from_logged_in_peer_goes_to_preview(self):
        self.put('MD1AAA', 'MD6XYZ', name='Otto')
        self.login_a_at_b()
        self.assertEqual(self.ha.offer('MD2BBB'), '')
        self.link.pump()
        (rev,) = self.hb.reviews()
        self.assertEqual(rev['kind'], 'offer')
        self.assertEqual(self.link.frames_from('MD2BBB'), 0)    # no answer to an offer

    def test_unasked_offer_without_key_needs_login_here(self):
        """ SECURITY>PRP-56 SOLL 1: b offers to a, only a logged in at b, no key: refused, no preview """
        self.put('MD2BBB', 'MD7QQQ', name='Paula')
        self.login_a_at_b()
        self.hb.offer('MD1AAA')
        self.link.pump()
        self.assertEqual(self.ha.reviews(), [])
        self.assertIn(b'NAK', [m.split(b' ')[1] for m in self.payloads('MD1AAA')])

    def test_unasked_offer_counter_checks(self):
        """ Gegenprobe: the same offer counts with a key on both sides, or with b logged in at a """
        self.put('MD2BBB', 'MD7QQQ', name='Paula')
        self.ha.partners.set_key('MD2BBB', KEY)
        self.hb.partners.set_key('MD1AAA', KEY)
        self.login_a_at_b()
        self.hb.offer('MD1AAA')
        self.link.pump()
        (rev,) = self.ha.reviews()
        self.assertEqual((rev['partner'], rev['kind']), ('MD2BBB', 'offer'))
        self.ha.discard(rev['id'])
        self.ha.partners.clear_key('MD2BBB')
        self.hb.partners.clear_key('MD1AAA')
        self.a.peer_logged_in = True                            # b proved its password at a, right ok
        self.hb.state.reset('MD1AAA')                           # offer the same again (only the delta goes, B3)
        self.hb.offer('MD1AAA')
        self.link.pump()
        self.assertEqual(len(self.ha.reviews()), 1)

    def test_offer_state_error_fails_closed(self):
        self.login_a_at_b()
        self.ha.link_state = lambda partner: 1 / 0
        with self.assertLogs(level='WARNING'):
            self.assertFalse(self.a.prp_userdb_sync.sysop_ok(b'UDS1 DATA MD2BBB 1 r=1-0 n=0 p=1/1'))
        self.assertFalse(self.a.prp_userdb_sync.sysop_ok(b'UDS1 NAK MD2BBB 1 why=x'))

    def test_remote_login_alone_never_counts(self):
        """ KOORDINATION 25.12.: idle hub, no key, only our login there: neither DATA nor NAK count """
        self.login_a_at_b()
        sync = self.a.prp_userdb_sync
        self.assertFalse(sync.sysop_ok(b'UDS1 DATA MD2BBB 1 r=1-0 n=0 p=1/1'))
        self.assertFalse(sync.sysop_ok(b'UDS1 NAK MD2BBB 1 why=x'))
        self.ha.fetch('MD2BBB')                                 # our own fetch runs: its answer counts
        self.assertTrue(sync.sysop_ok(b'UDS1 NAK MD2BBB 1 why=x'))


    def test_signed_fetch_over_prp(self):
        """ with a key on both sides the signature travels inside the frame unchanged """
        self.ha.partners.set_key('MD2BBB', KEY)
        self.hb.partners.set_key('MD1AAA', KEY)
        self.put('MD2BBB', 'MD5ABC', name='Erika')
        self.login_a_at_b()
        self.ha.fetch('MD2BBB', full=True)
        self.link.pump()
        (rev,) = self.ha.reviews()
        self.assertEqual(rev['n'], 1)
        self.assertIn(b' s=', self.payloads('MD2BBB')[0].split(b'\n')[0])


class TestGates(Base):
    def test_no_login_no_link_frames_dropped(self):
        self.link.task()
        self.assertFalse(self.ha.has_link('MD2BBB'))
        self.assertEqual(self.ha.fetch('MD2BBB'), self.ha.fetch('MD2BBB'))
        self.assertEqual(self.a.out, [])
        req = uds1.encode('REQ', 'MD1AAA', int(self.clock()), {'c': '0'})
        self.a.prp_tx(PRP_OPT_USERDB_SYNC, True, req, compress=False)
        with self.assertLogs(level='WARNING') as cm:
            self.link.pump()
        self.assertIn('without PRP login', ''.join(cm.output))
        self.assertEqual(self.b.out, [])
        self.assertEqual(self.b.right_calls, [])

    def test_old_or_foreign_peer_gets_nothing(self):
        for software, version in (('PoPT', '2.127.81'), ('TNN', '9.999.0'), ('PoPT', 'x.y')):
            self.assertFalse(remote_supports_userdb_sync(type('I', (), {'software': software,
                                                                          'version': version})()))
        self.assertFalse(remote_supports_userdb_sync(None))
        self.b.identy.version = '2.127.81'
        self.a.identy.version = '2.127.81'
        self.login_a_at_b()
        self.assertFalse(self.ha.has_link('MD2BBB'))
        self.ha.fetch('MD2BBB')
        self.assertEqual(self.a.out, [])

    def test_req_needs_peer_login_and_right_here(self):
        """ b logged in at a, but a's REQ reaches b where a never logged in: refused, no DATA """
        self.put('MD2BBB', 'MD5ABC', name='Erika')
        self.b.we_logged_in = True
        self.a.peer_logged_in = True
        self.link.task()
        self.ha.fetch('MD2BBB', full=True)
        self.link.pump()
        kinds = [m.split(b' ')[1] for m in self.payloads('MD2BBB')]
        self.assertNotIn(b'DATA', kinds)
        self.assertEqual(self.ha.reviews(), [])

    def test_req_without_right_refused(self):
        self.put('MD2BBB', 'MD5ABC', name='Erika')
        self.b.right = False
        self.login_a_at_b()
        self.ha.fetch('MD2BBB', full=True)
        self.link.pump()
        self.assertNotIn(b'DATA', [m.split(b' ')[1] for m in self.payloads('MD2BBB')])
        self.assertEqual(self.ha.reviews(), [])

    def test_right_check_error_fails_closed(self):
        def boom(call, fnc):
            raise RuntimeError('rights broken')
        self.b.prp_rights.is_function_allowed = boom
        self.b.peer_logged_in = True
        self.assertFalse(self.b.prp_userdb_sync.sysop_ok(b'UDS1 REQ MD1AAA 1 c=0'))

    def test_logout_link_down_and_send_refused(self):
        self.login_a_at_b()
        self.a.we_logged_in = False
        self.b.peer_logged_in = False
        self.link.task()
        self.assertFalse(self.ha.has_link('MD2BBB'))
        self.assertFalse(self.hb.has_link('MD1AAA'))
        self.assertFalse(self.a.prp_userdb_sync.send(b'UDS1 NAK MD1AAA 1 why=x'))

    def test_close_calls_link_down(self):
        self.login_a_at_b()
        self.a.prp_userdb_sync.close()
        self.assertFalse(self.ha.has_link('MD2BBB'))

    def test_size_and_response_flag_dropped(self):
        self.login_a_at_b()
        sync = self.b.prp_userdb_sync
        calls = []
        self.hb.on_payload = lambda *a: calls.append(a)
        with self.assertLogs(level='WARNING'):
            sync.handle_rx(True, b'U' * (PRP_USERDB_SYNC_MAX + 1))
        with assert_no_logs(self, level='WARNING'):
            sync.handle_rx(False, b'UDS1 NAK MD1AAA 1 why=x')
        self.assertEqual(calls, [])
        self.assertFalse(self.a.prp_userdb_sync.send(b'U' * (PRP_USERDB_SYNC_MAX + 1)))

    def test_is_request_fails_closed(self):
        self.assertTrue(is_request(b'UDS1 REQ MD1AAA 1 c=0'))
        self.assertFalse(is_request(b'UDS1 DATA MD1AAA 1 r=1-0 n=0 p=1/1'))
        self.assertFalse(is_request(b'UDS1 NAK MD1AAA 1 why=x'))
        for odd in (b'', b'UDS1', b'UDS2 DATA x', b'\x00\xff', b'UDS1 SUM x'):
            self.assertTrue(is_request(odd))

    def test_hub_missing_or_broken_never_raises(self):
        def no_hub():
            raise ImportError('no UserDB')
        sync = PRPUserDBSync(self.b, hub_fn=no_hub)
        self.b.peer_logged_in = True
        with self.assertLogs(level='WARNING'):
            sync.task()
            sync.handle_rx(True, b'UDS1 REQ MD1AAA 1 c=0')
        sync.close()


class TestLoginAck(unittest.TestCase):
    """ SECURITY>PRP-56 MUSS 1: an ACK without our own login response sets no remote login_ok """

    def _auth(self):
        from prp.prp_auth_handler import PRPAuthHandler
        auth = PRPAuthHandler.__new__(PRPAuthHandler)
        states, sent = {}, []
        auth._prp_root = type('R', (), {'uid': f'MD1AAA:MD2BBB:{self.id()}',          # own throttle key per test
                                        'prp_tx': lambda _s, **kw: sent.append(kw)})()
        auth._state_manager = type('S', (), {'set_remote': lambda _s, k, v: states.__setitem__(k, v),
                                             'del_pending': lambda _s, _opt: None})()
        auth.admin_sig = type('G', (), {'set_tx_key': lambda _s, k, **_kw: states.__setitem__('tx_key', k)})()
        auth._nonces = type('N', (), {'is_ours': lambda _s, nonce: False})()          # a foreign challenge
        auth._password_hash = auth._cli_nonce = auth._pending_key = None
        auth.sent = sent
        return auth, states

    def test_unasked_ack_and_nack_dropped(self):
        from prp.prp_const import PRP_ACK, PRP_NACK
        auth, states = self._auth()
        with self.assertLogs(level='WARNING') as cm:
            auth.handle_login_resp(False, PRP_ACK)
        self.assertIn('without our own login request', ''.join(cm.output))
        auth.handle_login_resp(False, PRP_NACK)                 # same throttled line, also dropped
        self.assertEqual(states, {})

    def test_challenge_without_password_then_ack_dropped(self):
        """ SECURITY>PRP-57/58: a foreign challenge through the real path (handle_login_req, no login of ours, so
        no response) plus ACK sets nothing """
        from prp.prp_const import PRP_ACK
        auth, states = self._auth()
        auth.handle_login_req(False, b'n' * 16)
        self.assertEqual(auth.sent, [])                         # no password: no response went out
        with self.assertLogs(level='WARNING'):
            auth.handle_login_resp(False, PRP_ACK)
        self.assertEqual(states, {})

    def test_counter_check_real_login_and_nack(self):
        """ Gegenprobe through the real path: our password, the challenge, our response, the ACK """
        import hashlib
        from prp.prp_admin.prpAdmin_sig import derive_key
        from prp.prp_const import PRP_ACK, PRP_NACK, PRP_OPT_LOGIN_RESP
        auth, states = self._auth()
        pw_hash = hashlib.sha256(b'test-passwort-123').digest()                    # made up for the test
        auth._password_hash = pw_hash
        auth.handle_login_req(False, b'n' * 16)
        (resp,) = auth.sent
        self.assertEqual((resp['opt_id'], resp['tx_flag']), (PRP_OPT_LOGIN_RESP, True))
        auth.handle_login_resp(False, PRP_ACK)
        self.assertIs(states['login_ok'], True)
        self.assertEqual(states['tx_key'], derive_key(pw_hash, b'n' * 16))     # PRP-Admin gets the real key
        auth.handle_login_req(False, b'm' * 16)                 # a new challenge waits: its NACK ends it
        auth.handle_login_resp(False, PRP_NACK)
        self.assertIs(states['login_ok'], False)

class TestWiring(unittest.TestCase):
    def test_opt_right_and_lock(self):
        from prp.prp_protocol_handler import PRPProtocolHandler
        from UserDB.rights_manager import REMOTE_LOCK_PRP_FUNCTIONS
        from core.rights_notes import NO_LOGIN_WARN_RIGHTS
        self.assertEqual(PRP_OPT_USERDB_SYNC, 29)
        self.assertIn(PRP_FNC_USERDB_SYNC, PRP_FNC_TAB)
        self.assertIn(PRP_FNC_USERDB_SYNC, REMOTE_LOCK_PRP_FUNCTIONS)
        self.assertIn(PRP_FNC_USERDB_SYNC, NO_LOGIN_WARN_RIGHTS)
        self.assertIn('_handle_userdb_sync', PRPProtocolHandler.__dict__)


if __name__ == '__main__':
    unittest.main()
