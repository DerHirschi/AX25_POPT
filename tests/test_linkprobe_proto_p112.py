"""PRIO 112 (doc/protokolle/linkprobe_lmin.md section 2): probe, ACK, request and ident flag lines."""
import unittest

from core import link_probe_proto as lp


class TestProbe(unittest.TestCase):
    def test_round_trip(self):
        nonce = lp.new_nonce()
        self.assertRegex(nonce, r'^[0-9a-f]{8}$')
        self.assertEqual(lp.parse_probe(lp.probe_line(nonce)), nonce)
        self.assertEqual(lp.probe_line('3fa9c1d2'), b'//POPT-LP 1 3fa9c1d2\r')

    def test_only_full_lines(self):
        for line in (b'//POPT-LP 1 3fa9c1d2 x\r', b' //POPT-LP 1 3fa9c1d2\r', b'//POPT-LP 2 3fa9c1d2\r',
                     b'//POPT-LP 1 3FA9C1D2\r', b'//popt-lp 1 3fa9c1d2\r', b'//POPT-LP 1 3fa9c1d\r',
                     b'//POPT-LP 1 3fa9c1d2\rtext\r', '//POPT-LP 1 3fa9c1d2ä'.encode('utf-8'), b''):
            with self.subTest(line=line):
                self.assertEqual(lp.parse_probe(line), '')

    def test_line_ends(self):
        for end in (b'', b'\r', b'\n', b'\r\n'):
            self.assertEqual(lp.parse_probe(b'//POPT-LP 1 3fa9c1d2' + end), '3fa9c1d2')


class TestAck(unittest.TestCase):
    STATUS = {'sw': 'PoPT/2.127.92', 'up': 17, 'ports': '2/3', 'lq': 40, 'rx': 412, 'rej': 3}

    def test_round_trip(self):
        line = lp.ack_line('3fa9c1d2', self.STATUS)
        self.assertEqual(line, b'//POPT-LP-ACK 1 3fa9c1d2 sw=PoPT/2.127.92 up=17 ports=2/3 lq=40 rx=412 rej=3\r')
        self.assertEqual(lp.parse_ack(line, '3fa9c1d2'),
                         {'sw': 'PoPT/2.127.92', 'up': 17, 'ports': (2, 3), 'lq': 40, 'rx': 412, 'rej': 3})

    def test_written_is_read(self):
        """ TW-P112-1: ack_line writes only what parse_ack takes; ports as a tuple, bad or unknown values left out """
        status = {'sw': 'PoPT/2.127.92', 'ports': (2, 3), 'up': 'x', 'lq': -1, 'rx': 10 ** 10, 'new': 5,
                  'rej': 3, 'Bad': 1, 'sp': 'a b'}
        line = lp.ack_line('3fa9c1d2', status)
        self.assertEqual(line, b'//POPT-LP-ACK 1 3fa9c1d2 sw=PoPT/2.127.92 ports=2/3 rej=3\r')
        self.assertEqual(lp.parse_ack(line, '3fa9c1d2'), {'sw': 'PoPT/2.127.92', 'ports': (2, 3), 'rej': 3})
        for key, value in self.STATUS.items():
            with self.subTest(key=key):
                read = lp.parse_ack(lp.ack_line('3fa9c1d2', {key: value}), '3fa9c1d2')
                self.assertEqual(list(read), [key])
                again = lp.parse_ack(lp.ack_line('3fa9c1d2', read), '3fa9c1d2')
                self.assertEqual(again, read)

    def test_without_status(self):
        self.assertEqual(lp.parse_ack(lp.ack_line('3fa9c1d2'), '3fa9c1d2'), {})

    def test_wrong_nonce_or_no_nonce(self):
        line = lp.ack_line('3fa9c1d2')
        self.assertIsNone(lp.parse_ack(line, '3fa9c1d3'))
        self.assertIsNone(lp.parse_ack(line, ''))

    def test_line_limit(self):
        status = {'sw': 'PoPT/2.127.92', 'up': 1, 'ports': '1/1', 'lq': 1, 'rx': 999999999, 'rej': 999999999,
                  'xa': 'y' * 20, 'xb': 'y' * 20, 'xc': 'y' * 20}
        line = lp.ack_line('3fa9c1d2', status)
        self.assertLessEqual(len(line), lp.LINE_MAX)
        self.assertIsNotNone(lp.parse_ack(line, '3fa9c1d2'))
        self.assertIsNone(lp.parse_ack(b'//POPT-LP-ACK 1 3fa9c1d2 ' + b'a=1 ' * 40 + b'\r', '3fa9c1d2'))

    def test_unknown_and_bad_fields_dropped(self):
        line = b'//POPT-LP-ACK 1 3fa9c1d2 new=5 up=x rx=1000000000 ports=1/333 sw=Foo/1 lq=7 up=3\r'
        self.assertEqual(lp.parse_ack(line, '3fa9c1d2'), {'lq': 7})

    def test_not_an_ack(self):
        for line in (b'//POPT-LP-ACK 1 3fa9c1d2  up=1\r', b'//POPT-LP-ACK 1 3fa9c1d2 up=\r',
                     b'//POPT-LP-ACK 1 3fa9c1d2 UP=1\r', b'//POPT-LP-ACK 2 3fa9c1d2\r', b'x//POPT-LP-ACK 1 3fa9c1d2\r'):
            with self.subTest(line=line):
                self.assertIsNone(lp.parse_ack(line, '3fa9c1d2'))


class TestRequest(unittest.TestCase):
    def test_round_trip(self):
        line = lp.req_line('MD1ABC', 'MD1ABC-15', 180)
        self.assertEqual(line, b'//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L- mess=180\r')
        self.assertEqual(lp.parse_req(line), ('MD1ABC', 'MD1ABC-15', 180))

    def test_full_match_only(self):
        good = '//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC-15 typ=L- mess=180'
        for line in (good + ' x', 'x' + good, good.replace('typ=L-', 'typ=L+'), good.replace('call=', 'Call='),
                     good.replace('mess=180', 'mess=59'), good.replace('mess=180', 'mess=3601'),
                     good.replace('MD1ABC-15', 'MD1ABC-16'), good.replace('MD1ABC-15', 'MD1ABC-05'),
                     good.replace('MD1ABC-15', 'MD1ABC-0'), good.replace('call=MD1ABC', 'call=md1abc'),
                     good.replace('call=MD1ABC', 'call=MD1ABC-1'), good.replace('call=MD1ABC', 'call=M'),
                     good + '\rmore', good.replace(' 1 ', ' 2 ')):
            with self.subTest(line=line):
                self.assertIsNone(lp.parse_req(line.encode('ascii')))

    def test_test_call_without_ssid(self):
        self.assertEqual(lp.parse_req(b'//POPT-LP-REQ 1 call=MD1ABC test=MD1ABC typ=L- mess=60\r'),
                         ('MD1ABC', 'MD1ABC', 60))

    def test_dash_without_ssid(self):
        """ TW-P112-2: 'CALL-' is no call """
        for call in ('MD1ABC-', 'MD1ABC--1', '-1', 'MD1ABC-01', 'MD1ABC-16'):
            with self.subTest(call=call):
                self.assertFalse(lp.call_ok(call))
        self.assertTrue(lp.call_ok('MD1ABC-1'))
        self.assertTrue(lp.call_ok('MD1ABC'))


class TestIdent(unittest.TestCase):
    def test_flag(self):
        self.assertTrue(lp.ident_knows_req(b'{PoPT-2.127.92-4DCL?}\rHello\r'))
        self.assertTrue(lp.ident_knows_req(b'Hello\r\n{PoPTNode-2.127.92-4L}\r\n'))
        for text in (b'{PoPT-2.127.92-4DC?}\r', b'{TNN-2.127-4L}\r', b'see {PoPT-2.127.92-4L}\r',
                     b'{PoPT-Conv-2.127.92-4L}\r', b'{PoPTMCast-2.127.92-4L}\r', b'', b'L\r'):
            with self.subTest(text=text):
                self.assertFalse(lp.ident_knows_req(text))


if __name__ == '__main__':
    unittest.main()
