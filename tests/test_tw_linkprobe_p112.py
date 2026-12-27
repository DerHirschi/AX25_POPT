"""
Testwache PRIO 112 (KOORDINATION), blind tests for the link probe L- after doc/protokolle/linkprobe_lmin.md (856a7ed3d),
not from the code. Part 1: the line grammar as case tables (2.1-2.3, full match, limits) with an own reference
reading of the spec (checked here, always); the tests against core/link_probe run once the module and its entry
points are there (skipUnless). Calls MD<n>xxx only.
"""
import importlib.util
import re
import unittest

HAVE_CORE = importlib.util.find_spec('core.link_probe') is not None

# --- reference reading of the grammar (spec 2) ---------------------------------------------------------------
_CALL = r'(?:[A-Z]{1,2}[0-9][A-Z0-9]{0,1}[A-Z]{1,4}|[0-9][A-Z][0-9][A-Z]{1,4})'   # MD<n>xxx and usual calls
_CALLSSID = _CALL + r'(?:-(?:[1-9]|1[0-5]))?'
PROBE = re.compile(r'//POPT-LP 1 ([0-9a-f]{8})\r')
REQ = re.compile(r'//POPT-LP-REQ 1 call=(' + _CALL + r') test=(' + _CALLSSID + r') typ=L- mess=([0-9]{2,4})\r')
ACK_HEAD = re.compile(r'//POPT-LP-ACK 1 ([0-9a-f]{8})((?: \S+)*)\r')
ACK_MAX = 160

PROBES_OK = ['//POPT-LP 1 3fa9c1d2\r', '//POPT-LP 1 00000000\r', '//POPT-LP 1 ffffffff\r']
PROBES_BAD = [
    '//POPT-LP 1 3fa9c1d2',              # no CR
    '//POPT-LP 1 3FA9C1D2\r',            # upper case nonce
    '//POPT-LP 1 3fa9c1d\r',             # 7 hex
    '//POPT-LP 1 3fa9c1d2a\r',           # 9 hex
    '//POPT-LP 2 3fa9c1d2\r',            # other version
    '//POPT-LP  1 3fa9c1d2\r',           # double blank
    '//POPT-LP 1 3fa9c1d2 \r',           # trailing blank
    '//POPT-LP 1 3fa9c1d2 x=1\r',        # extra field
    ' //POPT-LP 1 3fa9c1d2\r',           # leading blank
    '//popt-lp 1 3fa9c1d2\r',            # lower keyword
    '//POPT-LP 1 3fa9c1d2\n',            # LF instead of CR
    '//POPT-LP 1 3fa9c1d2\r\n',          # CR LF
    '//POPT-LP 1 3fa9c1d2\rX',           # something after the CR
    'x//POPT-LP 1 3fa9c1d2\r',           # prefix
    '//POPT-LP 1 3fa9c1g2\r',            # not hex
]
REQS_OK = [
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L- mess=180\r', 'MD1ABC-15'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC typ=L- mess=60\r', 'MD1ABC'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-1 typ=L- mess=3600\r', 'MD1ABC-1'),
]
REQS_BAD = [   # (line, source address of the connection, why)
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L- mess=59\r', 'MD1ABC-15', 'mess < 60'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L- mess=3601\r', 'MD1ABC-15', 'mess > 3600'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L- mess=9\r', 'MD1ABC-15', 'mess 1 digit'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L- mess=18000\r', 'MD1ABC-15', 'mess 5 digits'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L+ mess=180\r', 'MD1ABC-15', 'typ L+'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-16 typ=L- mess=180\r', 'MD1ABC-16', 'SSID 16'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-0 typ=L- mess=180\r', 'MD1ABC', 'SSID 0 written'),
    ('//POPT-LP-REQ 1 call=md1abc test=MD1ABC-15 typ=L- mess=180\r', 'MD1ABC-15', 'lower case call'),
    ('//POPT-LP-REQ 1 call=MD1ABC-15 test=MD1ABC-15 typ=L- mess=180\r', 'MD1ABC-15', 'call with SSID'),
    ('//POPT-LP-REQ 1 test=MD1ABC-15 call=MD1ABC typ=L- mess=180\r', 'MD1ABC-15', 'order'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L- mess=180 x=1\r', 'MD1ABC-15', 'extra field'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L- mess=180', 'MD1ABC-15', 'no CR'),
    ('//POPT-LP-REQ 2 call=MD1ABC test=MD1ABC-15 typ=L- mess=180\r', 'MD1ABC-15', 'version 2'),
]
REQS_WRONG_SOURCE = [  # grammar ok, check 5.3 point 4 fails: dropped (not to the CLI), no entry
    ('//POPT-LP-REQ 1 call=MD2XYZ test=MD1ABC-15 typ=L- mess=180\r', 'MD1ABC-15', 'call= other base call'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-14 typ=L- mess=180\r', 'MD1ABC-15', 'test= other SSID'),
    ('//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC typ=L- mess=180\r', 'MD1ABC-15', 'test= without SSID'),
]
ACK_STATUS_OK = 'sw=PoPT/2.127.92 up=17 ports=2/3 lq=120 rx=412 rej=3'
ACK_FIELDS_BAD = ['up=100000', 'up=', 'ports=2', 'ports=123/3', 'lq=x', 'rx=1234567890', 'rej=-1',
                  'sw=TNN/1.79', 'sw=PoPT/2.127.92a', 'sw=PoPT/1234567890123']


def ref_req_ok(line, source):
    m = REQ.fullmatch(line)
    if not m or not 60 <= int(m.group(3)) <= 3600:
        return 'cli'
    return 'take' if m.group(1) == source.split('-')[0] and m.group(2) == source else 'drop'


class ReferenceReading(unittest.TestCase):
    """ the case tables against the own reading of the spec (keeps the tables honest; no code under test) """

    def test_probe_tables(self):
        for line in PROBES_OK:
            self.assertIsNotNone(PROBE.fullmatch(line), line)
        for line in PROBES_BAD:
            self.assertIsNone(PROBE.fullmatch(line), repr(line))

    def test_req_tables(self):
        for line, src in REQS_OK:
            self.assertEqual(ref_req_ok(line, src), 'take', line)
        for line, src, why in REQS_BAD:
            self.assertEqual(ref_req_ok(line, src), 'cli', why)
        for line, src, why in REQS_WRONG_SOURCE:
            self.assertEqual(ref_req_ok(line, src), 'drop', why)

    def test_ack_length_limit(self):
        head = '//POPT-LP-ACK 1 3fa9c1d2 '
        line = head + ACK_STATUS_OK + '\r'
        self.assertLessEqual(len(line), ACK_MAX)
        self.assertIsNotNone(ACK_HEAD.fullmatch(line))


def _b(x):
    return x.encode() if isinstance(x, str) else x


SKIP = unittest.skipUnless(HAVE_CORE, 'core/link_probe not built yet (PRIO 112)')


@SKIP
class Proto(unittest.TestCase):
    def setUp(self):
        from core import link_probe_proto as lp
        self.lp = lp

    def test_nonce(self):
        seen = {self.lp.new_nonce() for _ in range(50)}
        self.assertGreater(len(seen), 45)
        for n in seen:
            self.assertRegex(n, r'\A[0-9a-f]{8}\Z')

    def test_probe_roundtrip_and_tables(self):
        n = self.lp.new_nonce()
        self.assertEqual(self.lp.probe_line(n), f'//POPT-LP 1 {n}\r'.encode())
        self.assertEqual(self.lp.parse_probe(self.lp.probe_line(n)), n)
        for line in PROBES_OK:
            with self.subTest(line=line):
                self.assertEqual(self.lp.parse_probe(line), line[12:20])
                self.assertEqual(self.lp.parse_probe(_b(line)), line[12:20])
        # 10.1: data may end with CR, LF or CRLF (the line end is not part of the match); everything else stays bad
        allowed_end = {'//POPT-LP 1 3fa9c1d2', '//POPT-LP 1 3fa9c1d2\n', '//POPT-LP 1 3fa9c1d2\r\n'}
        for line in PROBES_BAD:
            if line in allowed_end:
                continue
            with self.subTest(line=line):
                self.assertEqual(self.lp.parse_probe(line), '', repr(line))

    def test_req_roundtrip_and_tables(self):
        self.assertEqual(self.lp.req_line('MD1ABC', 'MD1ABC-15', 180),
                         b'//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L- mess=180\r')
        for line, src in REQS_OK:
            with self.subTest(line=line):
                call, test, mess = self.lp.parse_req(line)
                self.assertEqual((call, test), (src.split('-')[0], src))
                self.assertEqual(int(mess), int(line.split('mess=')[1]))
        for line, _src, why in REQS_BAD:
            if why == 'no CR':
                continue
            with self.subTest(why=why):
                self.assertIsNone(self.lp.parse_req(line), why)

    def test_ack(self):
        n = '3fa9c1d2'
        status = {'sw': 'PoPT/2.127.92', 'up': 17, 'ports': '2/3', 'lq': 120, 'rx': 412, 'rej': 3}
        line = self.lp.ack_line(n, status)
        self.assertLessEqual(len(line), ACK_MAX)
        self.assertTrue(line.startswith(f'//POPT-LP-ACK 1 {n}'.encode()) and line.endswith(b'\r'))
        got = self.lp.parse_ack(line, n)
        self.assertEqual(got['ports'], (2, 3))
        self.assertEqual((got['up'], got['rx'], got['rej']), (17, 412, 3))
        self.assertIsNone(self.lp.parse_ack(line, 'deadbeef'))                 # wrong nonce
        self.assertEqual(self.lp.parse_ack(self.lp.ack_line(n), n), {})          # without status
        self.assertIsNone(self.lp.parse_ack(b'//POPT-LP-ACK 2 ' + n.encode() + b'\r', n))

    def test_ack_line_is_always_readable(self):
        """ FINDING TW-P112-1: the builder must never write a line its reader drops - a field of the wrong form
        or out of range is left out (2.2 / 10.1 'fields that fit'); ports as the reader gives it (a tuple) too """
        n = '3fa9c1d2'
        for status in ({'up': 17, 'ports': (2, 3)}, {'up': 17, 'ports': [2, 3]}, {'up': 100000, 'rx': 5},
                       {'rx': -1, 'up': 5}, {'sw': 'TNN/1.79', 'up': 5}):
            with self.subTest(status=status):
                got = self.lp.parse_ack(self.lp.ack_line(n, status), n)
                self.assertIsNotNone(got, self.lp.ack_line(n, status))
                for key, val in status.items():
                    if key in got:
                        self.assertEqual(str(got[key]) if key != 'ports' else tuple(got[key]),
                                         str(val) if key != 'ports' else tuple(val))
                written = self.lp.ack_line(n, status).decode()
                self.assertNotIn('up=100000', written)
                self.assertNotIn('rx=-1', written)
                self.assertNotIn('sw=TNN', written)

    def test_ack_bad_fields_dropped_unknown_ignored(self):
        n = '3fa9c1d2'
        for field in ACK_FIELDS_BAD:
            with self.subTest(field=field):
                got = self.lp.parse_ack(f'//POPT-LP-ACK 1 {n} {field} up=5\r', n)
                if got is None:                  # 2.2 allows dropping the whole line for a field off the grammar
                    continue
                self.assertEqual(got.get('up'), 5 if not field.startswith('up=') else got.get('up'))
                key = field.split('=')[0]
                if key != 'up':
                    self.assertNotIn(key, got)
        got = self.lp.parse_ack(f'//POPT-LP-ACK 1 {n} new=1 up=5\r', n)
        self.assertEqual(got.get('up'), 5)
        self.assertNotIn('new', got)

    def test_ack_too_long_dropped(self):
        n = '3fa9c1d2'
        line = f'//POPT-LP-ACK 1 {n} up=5' + ' x=' + 'a' * 140 + '\r'
        self.assertGreater(len(line), ACK_MAX)
        self.assertIsNone(self.lp.parse_ack(line, n))

    def test_ack_line_never_over_160(self):
        status = {'sw': 'PoPT/' + '9' * 12, 'up': 99999, 'ports': (99, 99), 'lq': 99999, 'rx': 999999999,
                  'rej': 999999999}
        self.assertLessEqual(len(self.lp.ack_line('3fa9c1d2', status)), ACK_MAX)

    def test_ident_flag(self):
        self.assertTrue(self.lp.ident_knows_req('hello\r{PoPT-2.127.92-4DCL?}\rmore'))
        self.assertTrue(self.lp.ident_knows_req('{PoPTNode-2.127.92-4L}'))
        for text in ('{PoPT-2.127.92-4DC?}', 'x {PoPT-2.127.92-4DCL?}', '{TNN-1.79-L}', '{PoPT-2.127.92-4DCL?} x',
                     'PoPT-2.127.92-4DCL?'):
            with self.subTest(text=text):
                self.assertFalse(self.lp.ident_knows_req(text))

    def test_call_ok(self):
        for c in ('MD1ABC', 'MD1ABC-1', 'MD1ABC-15'):
            self.assertTrue(self.lp.call_ok(c), c)
        for c in ('MD1ABC-0', 'MD1ABC-16', 'md1abc', 'MD1ABC-', '', 'MD1ABC-15\n'):   # 'MD1ABC-': FINDING TW-P112-2
            self.assertFalse(self.lp.call_ok(c), repr(c))


class Conn:
    def __init__(self, src='MD1ABC-15', port_id=1, incoming=True):
        self.to_call_str, self.port_id, self.uid = src, port_id, f'{src}:MD2XYZ'   # an AX.25 conn (not NR-/LL)
        self.is_incoming_conn, self.l3_link, self.pipe, self.app_bind = incoming, None, None, None
        self._port_cfg = {'parm_PortTyp': 'KISSSER'}
        self.via_calls = []
        self.sent = []
        self._popt_handler = None

    def send_data(self, data, gui_echo=True):
        self.sent.append(bytes(data))


@SKIP
class Receiver(unittest.TestCase):
    def setUp(self):
        from unittest import mock
        from core import link_probe as m
        self.m = m
        self.t = [1_800_000_000.0]
        self.lp = m.LinkProbe(path='', clock=lambda: self.t[0])
        p = mock.patch.object(m.LinkProbe, 'port_hold_s', staticmethod(lambda port_id: 6.0))
        p.start()
        self.addCleanup(p.stop)
        self.audit = []
        p = mock.patch.object(m, '_audit', lambda action, call, **d: self.audit.append((action, call)))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(m.LinkProbe, 'status_fields', lambda self_, conn: {'sw': 'PoPT/2.127.92', 'up': 1})
        p.start()
        self.addCleanup(p.stop)

    def probe(self, conn, nonce='3fa9c1d2'):
        return self.lp.first_line(conn, f'//POPT-LP 1 {nonce}\r'.encode())

    def req(self, conn, call='MD1ABC', test='MD1ABC-15', mess=180):
        return self.lp.first_line(conn, f'//POPT-LP-REQ 1 call={call} test={test} typ=L- mess={mess}\r'.encode())

    # hold: exact call+SSID and port, incoming
    def test_hold_only_for_known_exact(self):
        self.lp.known_add('MD1ABC-15', 1, 'sysop')
        self.assertGreater(self.lp.hold(Conn()), 0)
        self.assertEqual(self.lp.hold(Conn(src='MD1ABC-14')), 0)
        self.assertEqual(self.lp.hold(Conn(src='MD1ABC')), 0)
        self.assertEqual(self.lp.hold(Conn(port_id=2)), 0)
        self.assertEqual(self.lp.hold(Conn(incoming=False)), 0)

    def test_blocked_known_is_unknown(self):
        """ FINDING TW-P112-3 - 3.1 step 1: link_probe checks the exact block list once more and treats a blocked call as unknown """
        self.lp.known_add('MD1ABC-15', 1, 'sysop')
        self.lp.request_block('MD1ABC-15', 1, 'sysop')
        self.assertEqual(self.lp.hold(Conn()), 0)

    def test_status_never_to_unknown(self):
        c = Conn()                                    # not a known measurer
        self.probe(c)
        for line in c.sent:
            self.assertNotIn(b'sw=', line)
            self.assertNotIn(b'up=', line)

    def test_probe_ack_with_status_once_per_60s(self):
        self.lp.known_add('MD1ABC-15', 1, 'sysop')
        c = Conn()
        self.assertEqual(self.probe(c, 'aaaaaaaa'), 'probe')
        self.assertEqual(len(c.sent), 1)
        self.assertTrue(c.sent[0].startswith(b'//POPT-LP-ACK 1 aaaaaaaa '))
        self.assertIn(b'sw=PoPT/', c.sent[0])
        self.t[0] += 30
        c2 = Conn()
        self.assertEqual(self.probe(c2, 'bbbbbbbb'), 'probe')
        self.assertEqual(c2.sent, [b'//POPT-LP-ACK 1 bbbbbbbb\r'])              # no status within 60 s
        self.t[0] += 31
        c3 = Conn()
        self.probe(c3, 'cccccccc')
        self.assertIn(b'sw=', c3.sent[0])

    def test_status_switch_off(self):
        self.lp.known_add('MD1ABC-15', 1, 'sysop')
        self.lp.status_set(False, 'sysop')
        self.assertFalse(self.lp.status_on())
        c = Conn()
        self.probe(c)
        self.assertEqual(c.sent, [b'//POPT-LP-ACK 1 3fa9c1d2\r'])

    def test_more_than_10_probes_a_minute_no_ack(self):
        self.lp.known_add('MD1ABC-15', 1, 'sysop')
        res = []
        for i in range(12):
            c = Conn()
            res.append((self.probe(c, f'{i:08x}'), len(c.sent)))
            self.t[0] += 1
        self.assertEqual([n for _r, n in res[:10]], [1] * 10)
        self.assertEqual([n for _r, n in res[10:]], [0, 0])
        self.assertEqual([r for r, _n in res[10:]], ['', ''])                    # behaves like a normal connect

    def test_not_ours_goes_to_cli(self):
        self.lp.known_add('MD1ABC-15', 1, 'sysop')
        for line in (b'MH\r', b'//POPT-LP 1 3FA9C1D2\r', b'//POPT-LP 2 3fa9c1d2\r', b'//POPT-LP-ACK 1 3fa9c1d2\r'):
            with self.subTest(line=line):
                c = Conn()
                self.assertEqual(self.lp.first_line(c, line), '')
                self.assertEqual(c.sent, [])

    # requests (5.3, 5.4)
    def test_request_stored_and_accept(self):
        c = Conn()
        self.assertEqual(self.req(c), 'req')
        self.assertEqual(c.sent, [])                                             # nothing back
        reqs = self.lp.requests()
        self.assertEqual(len(reqs), 1)
        self.assertEqual(self.lp.hold(Conn()), 0)                                # not known before accept
        self.assertIsNotNone(self.lp.request_accept('MD1ABC-15', 1, 'sysop'))
        self.assertGreater(self.lp.hold(Conn()), 0)
        self.assertEqual(len(self.lp.requests()), 0)                            # the request left the list
        self.assertIn('linkprobe_request_accept', [a for a, _c in self.audit])

    def test_request_wrong_call_or_test_dropped(self):
        for line, src, why in REQS_WRONG_SOURCE:
            with self.subTest(why=why):
                c = Conn(src=src)
                self.assertEqual(self.lp.first_line(c, line.encode()), 'req')    # ours, not to the CLI
        self.assertEqual(len(self.lp.requests()), 0)

    def test_request_bad_grammar_to_cli(self):
        for line, src, why in REQS_BAD:
            if why == 'no CR':                            # 10.1: data may come without its line end
                continue
            with self.subTest(why=why):
                self.assertEqual(self.lp.first_line(Conn(src=src), line.encode()), '')
        self.assertEqual(len(self.lp.requests()), 0)

    def test_never_auto_accept_or_block(self):
        for i in range(30):
            self.req(Conn())
            self.t[0] += 1
        self.assertEqual(self.lp.hold(Conn()), 0)
        self.assertEqual(len(self.lp.blocked()), 0)

    def test_repeat_renews_one_entry(self):
        self.req(Conn())
        self.t[0] += 100
        self.req(Conn())
        self.assertEqual(len(self.lp.requests()), 1)

    def test_full_list_drops_new(self):
        n = self.m.REQ_MAX
        self.assertEqual(n, 20)
        for i in range(n):
            src = f'MD{i % 10}A{chr(65 + i // 10)}C-15'
            self.assertEqual(self.req(Conn(src=src), call=src.split('-')[0], test=src), 'req')
            self.t[0] += 3600 / self.m.REQ_PER_HOUR + 1                         # below the hourly limit
        first = sorted(str(r) for r in self.lp.requests())
        self.assertEqual(len(first), n)
        self.req(Conn(src='MD9NEW-15'), call='MD9NEW', test='MD9NEW-15')
        self.assertEqual(sorted(str(r) for r in self.lp.requests()), first)     # the new one dropped, old stay

    def test_per_hour_limit(self):
        self.assertEqual(self.m.REQ_PER_HOUR, 5)
        for i in range(7):
            src = f'MD{i}XYZ-15'
            self.req(Conn(src=src), call=src.split('-')[0], test=src)
        self.assertEqual(len(self.lp.requests()), 5)

    def test_reject_waits_24h(self):
        self.req(Conn())
        self.assertTrue(self.lp.request_reject('MD1ABC-15', 1, 'sysop'))
        self.assertEqual(len(self.lp.requests()), 0)
        self.t[0] += 24 * 3600 - 10
        self.req(Conn())
        self.assertEqual(len(self.lp.requests()), 0)
        self.t[0] += 20
        self.req(Conn())
        self.assertEqual(len(self.lp.requests()), 1)

    def test_block_90_days(self):
        self.req(Conn())
        self.assertTrue(self.lp.request_block('MD1ABC-15', 1, 'sysop'))
        self.assertEqual(len(self.lp.requests()), 0)
        self.t[0] += 89 * 86400
        self.req(Conn())
        self.assertEqual(len(self.lp.requests()), 0)
        self.t[0] += 2 * 86400
        self.req(Conn())
        self.assertEqual(len(self.lp.requests()), 1)

    def test_request_expires_after_7_days(self):
        self.req(Conn())
        self.t[0] += 7 * 86400 + 10
        self.assertEqual(len(self.lp.requests()), 0)

    def test_limits_constants(self):
        self.assertEqual((self.m.KNOWN_MAX, self.m.BLOCKED_MAX, self.m.STATUS_EVERY_S, self.m.PROBES_PER_MIN,
                          self.m.ACKS_PER_MIN_PORT, self.m.QUIET_MAX_S, self.m.FILE_MAX),
                         (100, 200, 60, 10, 30, 60, 256 * 1024))

    def test_store_bad_file_kept_as_bad(self):
        import os
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, d, True)
        path = os.path.join(d, 'link_probe.json')
        with open(path, 'w') as fh:
            fh.write('{')
        lp = self.m.LinkProbe(path=path, clock=lambda: self.t[0])
        self.assertEqual(len(lp.known()), 0)
        self.assertTrue(os.path.exists(path + '.bad') or any(f.endswith('.bad') for f in os.listdir(d)))


if __name__ == '__main__':
    unittest.main()
