"""
PRIO 91 UDS1 S3 (OPT 29): independent tests of DEV-Testwache, written from the specs only
(doc/protokolle/userdb_sync.md 2, 3.1, 3.1a, 3.2, 5; prp.md 2, 2.2, 2.3, 3.7a) and the test interface
tests/prp_uds1_link.py. The hub is driven the way the PRP tests of DEV-PRP drive it (SyncHub, SyncPartners,
SyncState). Byte budgets of the user (KOORDINATION, "extremely data saving"): UDS1 without frame - nothing new
<= 90 B, one field <= 115 B, 100 x 2 fields <= 1200 B, 500 x 2 fields <= 5000 B; on the wire with frames 100 / 130 / 1250 /
5300 B, PRP head 7 B, a frame never over 2048 B (KOORDINATION R64). Parts <= 2 KB. Parts not built yet skip. Calls invented (MD<n>xxx), no user data.
"""
import os
import re
import unittest

from cfg_tmpdir import TmpDataDirMixin


def _have():
    try:
        import tests.prp_uds1_link  # noqa: F401
        import tests.uds1_hub_link  # noqa: F401
        from UserDB.sync import keys, session, state  # noqa: F401
        from prp.prp_userdb_sync import PRPUserDBSync  # noqa: F401
        return True
    except ImportError:
        return False


HAVE = _have()
WHY = 'UDS1 S3 (OPT 29 and the sync hub) not built here'
FEND, FESC = 0x8D, 0x8F
FLAG = b'\x8d\x81'
OPT_UDS = 29
PART_MAX = 2048
T0 = 1798000000.0


def crc16_ccitt_false(data: bytes) -> int:
    """ prp.md 2: polynomial 0x1021, init 0xFFFF, no reflection, XorOut 0 - written here, not taken from the code """
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def unescape(payload: bytes) -> bytes:
    out, i = bytearray(), 0
    while i < len(payload):
        b = payload[i]
        if b == FESC:
            nxt = payload[i + 1]
            out.append({0x9B: FESC, 0x92: FEND}[nxt])
            i += 2
        else:
            out.append(b)
            i += 1
    return bytes(out)


def parse_frame(frame: bytes) -> dict:
    """ prp.md 2, read independently: flag, OPT (bit 0-5 id, 6 F1, 7 F2), LEN little endian (escaped length),
        payload, CRC low byte first over OPT + LEN + escaped payload """
    assert frame[:2] == FLAG, frame[:4]
    opt = frame[2]
    length = frame[3] | frame[4] << 8
    payload = frame[5:5 + length]
    crc = frame[5 + length] | frame[6 + length] << 8
    assert len(frame) == 7 + length, (len(frame), length)
    return {'opt': opt & 0x3F, 'f1': bool(opt & 0x40), 'f2': bool(opt & 0x80), 'len': length, 'raw': payload,
            'crc_ok': crc == crc16_ccitt_false(frame[2:5 + length]), 'msg': unescape(payload)}


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


@unittest.skipUnless(HAVE, WHY)
class Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from tests.uds1_hub_link import Station
        from tests.prp_uds1_link import PrpEnd, Link
        self.clock = Clock()
        tmp = os.getcwd()
        self.sa = Station(tmp, 'a', 'MD1AAA', self.clock)
        self.sb = Station(tmp, 'b', 'MD2BBB', self.clock)
        self.dbs = {'MD1AAA': self.sa.db, 'MD2BBB': self.sb.db}
        self.ha, self.hb = self.sa.hub, self.sb.hub
        self.sa.add_partner('MD2BBB')
        self.sb.add_partner('MD1AAA')
        self.a, self.b = PrpEnd('MD1AAA', self.ha), PrpEnd('MD2BBB', self.hb)
        self.link = Link(self.a, self.b)

    def put(self, who, **fields):
        self.dbs['MD2BBB'].update(who, fields, 'U', ts=int(self.clock()) - 100, create=True)

    def fill(self, n):
        for i in range(n):
            self.put('MD%d%s' % (3 + i % 6, ''.join(chr(65 + (i // 26 ** k) % 26) for k in range(3))),
                     name='Name%d' % i, qth='Ort%d' % i)

    def login(self):
        self.a.we_logged_in = True
        self.b.peer_logged_in = True
        self.link.task()

    def frames(self, call=None):
        return [(c, parse_frame(f)) for c, f in self.link.wire if call is None or c == call]

    def msgs(self, call=None):
        return [p['msg'] for _c, p in self.frames(call)]

    def fetch(self, full=True):
        self.ha.fetch('MD2BBB', full=full)
        self.link.pump()


# ===================================================================== prp.md 2: frame and escaping (OPT 29)
class FrameTest(Base):
    def test_every_frame_is_opt29_f1_no_lzhuf_crc_right(self):
        self.fill(40)
        self.login()
        self.fetch()
        self.assertGreaterEqual(len(self.link.wire), 2)
        for call, p in self.frames():
            with self.subTest(call=call):
                self.assertEqual((p['opt'], p['f1'], p['f2']), (OPT_UDS, True, False))
                self.assertTrue(p['crc_ok'])
                self.assertTrue(p['msg'].startswith(b'UDS1 '))
                self.assertLessEqual(len(p['msg']), 4096)              # 3.1a: at most 4 KB per message
                self.assertNotIn(FEND, p['raw'])                     # no raw 0x8D in the payload
                i = p['raw'].find(bytes([FESC]))
                while i >= 0:                                        # 0x8F only before 0x92 / 0x9B
                    self.assertIn(p['raw'][i + 1], (0x92, 0x9B))
                    i = p['raw'].find(bytes([FESC]), i + 2)

    def test_one_message_per_frame(self):
        self.fill(5)
        self.login()
        self.fetch()
        for msg in self.msgs():
            self.assertEqual(msg.count(b'UDS1 '), 1, msg[:60])

    def test_escaped_bytes_survive(self):
        """ a value with the bytes 0x8D / 0x8F (UTF-8 of I-acute C3 8D, I-diaeresis C3 8F) goes over the wire escaped and arrives
            unchanged (prp.md 2 escaping; userdb_sync.md 2.2 UTF-8) """
        self.put('MD5ESC', name='\u00cdigo\u00cf', qth='\u00cfle \u00cd')
        self.login()
        self.fetch()
        (rev,) = self.ha.reviews()
        self.assertEqual(self.ha.apply(rev['id'])[0], '')
        ent = self.dbs['MD1AAA'].get_entry('MD5ESC', add_new=False)
        self.assertEqual((ent.Name, ent.QTH), ('\u00cdigo\u00cf', '\u00cfle \u00cd'))
        msg = b''.join(self.msgs('MD2BBB'))
        raw = b''.join(p['raw'] for _c, p in self.frames('MD2BBB'))
        if FEND in msg or FESC in msg:                       # z=1 may hide them; then nothing to escape
            self.assertGreater(len(raw), len(msg))


# ===================================================================== 3.1a / 3.7a: who may
class GateTest(Base):
    def test_no_login_nothing_sent_nothing_taken(self):
        self.fill(3)
        self.link.task()                                     # no login in either direction
        self.ha.fetch('MD2BBB', full=True)
        self.link.pump()
        self.assertEqual(self.link.wire, [])
        self.assertEqual(self.ha.reviews(), [])

    def test_frame_without_login_goes_nowhere(self):
        """ 3.7a: without a login an OPT 29 frame is dropped, not even given to the hub """
        self.fill(3)
        self.login()
        self.fetch()
        data_frames = [f for c, f in self.link.wire if c == 'MD2BBB']
        self.a.we_logged_in = False
        self.b.peer_logged_in = False
        self.link.task()
        before = len(self.ha.reviews())
        for f in data_frames:
            self.a.rx(f)                                     # replayed DATA after the logout
        self.assertEqual(len(self.ha.reviews()), before)

    def test_req_without_right_refused(self):
        self.fill(3)
        self.b.right = False
        self.login()
        self.fetch()
        self.assertFalse(any(m.startswith(b'UDS1 DATA') for m in self.msgs('MD2BBB')))
        self.assertEqual(self.ha.reviews(), [])

    def test_req_right_check_error_counts_as_no(self):
        def broken(call, function):
            raise RuntimeError('rights')
        self.fill(3)
        self.b.prp_rights.is_function_allowed = broken
        self.login()
        self.fetch()
        self.assertFalse(any(m.startswith(b'UDS1 DATA') for m in self.msgs('MD2BBB')))

    def test_req_needs_the_peer_login_here(self):
        """ a REQ counts only if the peer logged in HERE: b logged in at a (not a at b) - a's REQ is refused """
        self.fill(3)
        self.b.we_logged_in = True
        self.a.peer_logged_in = True
        self.link.task()
        self.ha.fetch('MD2BBB', full=True)
        self.link.pump()
        self.assertFalse(any(m.startswith(b'UDS1 DATA') for m in self.msgs('MD2BBB')))

    def test_not_partner_nak(self):
        self.fill(3)
        self.hb.partners.remove('MD1AAA')
        self.login()
        self.fetch()
        out = self.msgs('MD2BBB')
        self.assertTrue(out and all(not m.startswith(b'UDS1 DATA') for m in out))
        self.assertTrue(any(m.startswith(b'UDS1 NAK') and b'why=not-partner' in m for m in out), out)
        for m in out:
            self.assertNotIn(b'Name', m)                     # a NAK never carries data

    def test_old_version_or_other_software_gets_nothing(self):
        from tests.prp_uds1_link import PrpEnd, Link
        for kw in ({'peer_version': '2.126.1'}, {'software': 'TNN'}):
            with self.subTest(**kw):
                a = PrpEnd('MD1AAA', self.ha, **kw)
                link = Link(a, self.b)
                a.we_logged_in = self.b.peer_logged_in = True
                link.task()
                self.ha.fetch('MD2BBB', full=True)
                link.pump()
                self.assertEqual(link.wire, [])


# ===================================================================== 3.1 / 3.2: preview first
class PreviewTest(Base):
    def test_fetch_applies_nothing_before_apply(self):
        self.put('MD5ABC', name='Erika', qth='Musterstadt')
        self.login()
        self.fetch()
        self.assertIsNone(self.dbs['MD1AAA'].get_entry('MD5ABC', add_new=False))      # only the preview
        (rev,) = self.ha.reviews()
        self.assertEqual(self.ha.apply(rev['id'])[0], '')
        self.assertEqual(self.dbs['MD1AAA'].get_entry('MD5ABC', add_new=False).Name, 'Erika')

    def test_offer_only_into_the_preview(self):
        self.dbs['MD1AAA'].update('MD5OFR', {'qth': 'Neustadt'}, 'U', ts=int(T0) - 100, create=True)
        self.login()
        self.ha.offer('MD2BBB')
        self.link.pump()
        self.assertIsNone(self.dbs['MD2BBB'].get_entry('MD5OFR', add_new=False))
        self.assertTrue(self.hb.reviews())

    def test_link_down_drops_nothing_applied(self):
        self.fill(3)
        self.login()
        self.fetch()
        self.ha.link_down('MD2BBB')
        self.assertIsNone(self.dbs['MD1AAA'].get_entry('MD3AAA', add_new=False))


# ===================================================================== 5.1 parts, user byte budgets
class BudgetTest(Base):
    def payload_bytes(self):
        return sum(len(m) for m in self.msgs())

    def wire_bytes(self):
        return sum(len(f) for _c, f in self.link.wire)

    def check_frames(self, wire_max):
        """ KOORDINATION R64: PRP head fixed 7 B (flag, OPT, LEN, CRC); a frame on the wire, head and escapes
            included, never over 2048 B; the whole exchange with frames within wire_max """
        for (_c, f), (_c2, p) in zip(self.link.wire, self.frames()):
            self.assertEqual(len(f) - len(p['raw']), 7)
            self.assertLessEqual(len(f), 2048)
        self.assertLessEqual(self.wire_bytes(), wire_max)

    def test_nothing_new_at_most_90(self):
        self.login()
        self.fetch(full=False)
        (data,) = [m for m in self.msgs('MD2BBB') if m.startswith(b'UDS1 DATA')]
        self.assertEqual(data.split(b'\n', 1)[1], b'')            # 3.1 S3: header only, no n=0 p=1/1
        self.assertNotIn(b' p=', data)
        self.assertLessEqual(self.payload_bytes(), 90, self.msgs())
        self.check_frames(100)

    def test_one_field_at_most_115(self):
        self.put('MD5ABC', qth='Neustadt')
        self.login()
        self.fetch()
        self.assertLessEqual(self.payload_bytes(), 115, self.msgs())
        self.check_frames(130)

    def test_100_x_2_at_most_1200(self):
        self.fill(100)
        self.login()
        self.fetch()
        self.assertLessEqual(self.payload_bytes(), 1200)
        self.check_frames(1250)

    def test_500_x_2_at_most_5000_and_frames_2kb(self):
        self.fill(500)
        self.login()
        self.fetch()
        self.assertLessEqual(self.payload_bytes(), 5000)          # each part decodable on its own
        for m in self.msgs('MD2BBB'):
            self.assertLessEqual(len(m), PART_MAX, m[:80])
        self.check_frames(5300)
        (rev,) = self.ha.reviews()
        self.assertEqual(rev['n'], 1000)                     # 500 entries x 2 fields, nothing lost in the parts

    def test_parts_numbered_and_complete(self):
        self.fill(500)
        self.login()
        self.fetch()
        heads = [m.split(b'\n', 1)[0].split(b' ') for m in self.msgs('MD2BBB')]
        parts = [next((x for x in h if x.startswith(b'p=')), None) for h in heads]
        total = len(parts)
        if total == 1:
            self.assertEqual(parts, [None])                      # 2.1 S3: p= left out for one part
        else:
            self.assertEqual(parts, [b'p=%d/%d' % (i + 1, total) for i in range(total)])
        self.assertTrue(all(h[1] == b'DATA' and h[2] == b'MD2BBB' for h in heads))
        self.assertTrue(all(re.fullmatch(rb'[0-9a-z]{1,8}', h[3]) for h in heads))     # base-ts base 36
        for h in heads:
            sig = [x for x in h if x.startswith(b's=')]
            if sig:
                self.assertEqual(h[-1], sig[0])                  # s= last
                self.assertRegex(sig[0].decode(), r'^s=[A-Za-z0-9_-]{11}$')


def _spec_has(word):
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'doc', 'protokolle',
                        'userdb_sync.md')
    try:
        return word in open(path, encoding='utf-8').read()
    except OSError:
        return False


# ===================================================================== 5.3/6 (KOORDINATION R64): stale and replay
@unittest.skipUnless(_spec_has('why=stale') and _spec_has('why=replay'),
                     'userdb_sync.md has no stale/replay rule yet (KOORDINATION: DEV-UserDB adds 5.3/6)')
class FreshTest(Base):
    """ REQ and offers: base-ts within +-86400 s of now, else NAK why=stale; the same signed message again within
        the window: NAK why=replay """
    KEY = '5eed1234' * 8                     # made up for the test

    def setUp(self):
        super().setUp()
        self.sa.add_partner('MD2BBB', key=self.KEY)
        self.sb.add_partner('MD1AAA', key=self.KEY)
        self.fill(3)
        self.login()

    def first_req(self):
        self.ha.fetch('MD2BBB', full=True)
        self.link.pump()
        req = [f for c, f in self.link.wire if c == 'MD1AAA'][0]
        self.assertTrue(parse_frame(req)['msg'].startswith(b'UDS1 REQ'))
        return req

    def answers_to(self, frame):
        n = len(self.link.wire)
        self.b.rx(frame)
        self.link.pump()
        return [parse_frame(f)['msg'] for c, f in self.link.wire[n:] if c == 'MD2BBB']

    def test_same_signed_req_again_is_replay(self):
        req = self.first_req()
        out = self.answers_to(req)
        self.assertTrue(out, 'no answer to the replay')
        self.assertTrue(all(not m.startswith(b'UDS1 DATA') for m in out), out)
        self.assertTrue(any(m.startswith(b'UDS1 NAK') and b'why=replay' in m for m in out), out)

    def test_req_older_than_a_day_is_stale(self):
        req = self.first_req()
        self.clock.t += 86401
        out = self.answers_to(req)
        self.assertTrue(any(m.startswith(b'UDS1 NAK') and b'why=stale' in m for m in out), out)
        self.assertTrue(all(not m.startswith(b'UDS1 DATA') for m in out))

    def raw_req(self, base_ts):
        """ a REQ of a made with its own base-ts, straight into b's hub (test interface: on_payload) """
        from UserDB.sync import uds1
        data = uds1.encode('REQ', 'MD1AAA', int(base_ts), {'c': '0'}, [], key=bytes.fromhex(self.KEY))
        n = len(self.link.wire)
        self.hb.on_payload('MD1AAA', data, True)
        self.link.pump()
        return [parse_frame(f)['msg'] for c, f in self.link.wire[n:] if c == 'MD2BBB']

    def test_counter_the_edge_itself_is_still_fresh(self):
        """ 5.3a: the edge of the window is still fresh; one second over it is stale """
        for delta, stale in ((-86400, False), (86400, False), (-86401, True), (86401, True)):
            with self.subTest(delta=delta):
                self.clock.t += 7200             # a new full sync each time, outside the hourly limit
                out = self.raw_req(self.clock.t + delta)
                self.assertEqual(any(b'why=stale' in m for m in out), stale, out)
                if not stale:
                    self.assertTrue(any(m.startswith(b'UDS1 DATA') for m in out), out)

    def test_req_from_more_than_a_day_ahead_is_stale(self):
        self.clock.t += 86401                # a's clock one day ahead when it asks ...
        req = self.first_req()
        self.clock.t -= 86401                # ... b checks against its now
        out = self.answers_to(req)
        self.assertTrue(any(m.startswith(b'UDS1 NAK') and b'why=stale' in m for m in out), out)

    def test_counter_a_new_req_within_the_window_is_answered(self):
        self.first_req()
        (rev,) = self.ha.reviews()
        self.assertEqual(self.ha.apply(rev['id'])[0], '')   # cursor > 0: the next one is a real delta
        self.put('MD5NEW', qth='Neustadt')
        self.clock.t += 600
        self.ha.fetch('MD2BBB', full=False)          # a delta: 5.1 allows one full sync per hour
        n = len(self.link.wire)
        self.link.pump()
        out = [parse_frame(f)['msg'] for c, f in self.link.wire[n:] if c == 'MD2BBB']
        self.assertTrue(any(m.startswith(b'UDS1 DATA') for m in out), out)

    def test_offer_replay_and_stale(self):
        self.dbs['MD1AAA'].update('MD5OFR', {'qth': 'Neustadt'}, 'U', ts=int(T0) - 100, create=True)
        self.ha.offer('MD2BBB')
        n = len(self.link.wire)
        self.link.pump()
        offer = [f for c, f in self.link.wire[n:] if c == 'MD1AAA'][0]
        reviews = len(self.hb.reviews())
        out = self.answers_to(offer)
        self.assertTrue(any(b'why=replay' in m for m in out), out)
        self.assertEqual(len(self.hb.reviews()), reviews)    # no second preview
        self.clock.t += 86401
        out = self.answers_to(offer)
        self.assertTrue(any(b'why=stale' in m or b'why=replay' in m for m in out), out)
        self.assertEqual(len(self.hb.reviews()), reviews)


if __name__ == '__main__':
    unittest.main()
