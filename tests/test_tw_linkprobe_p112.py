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


@unittest.skipUnless(HAVE_CORE, 'core/link_probe not built yet (PRIO 112); entry points asked at DEV-Core')
class Grammar(unittest.TestCase):
    """ filled in when DEV-Core names the entry points (parse / build of probe, ack, req) """

    def test_entry_points_known(self):
        self.skipTest('entry points pending (TESTWACHE>CORE, PRIO 112)')


if __name__ == '__main__':
    unittest.main()
