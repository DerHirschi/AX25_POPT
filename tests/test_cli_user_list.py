"""USER command formatter (cli/cli_user_list.py): golden lines on fixed rows, 79 chars, no IPs."""
import re
import unittest

from cli import cli_user_list as U

INFO = dict(call='MD1NOD', alias='POPTNO', version='2.127', uptime=3 * 86400 + 4 * 3600)
ROWS = [
    dict(kind='l2', port=0, up='MD1ABC', target='Node', st='IXF', rx=0, tx=1, re=0, rtt=1.2,
         rx_bytes=3277, tx_bytes=12288, time=45, dst='MD1NOD', own=True),
    dict(kind='l2', port=1, up='MD1DEF', target='Circuit(DBX:MD9XYZ)', st='REJ', rx=2, tx=0, re=1,
         rtt=4.0, rx_bytes=840, tx_bytes=1153434, time=93600, dst='MD1NOD'),
    dict(kind='l4', up='MD1GHI', via='TNN:MD8NOD', target='0 MD1JKL', state='setup', st='CON', win=4,
         rx=2, tx=0, rtt=2, time=720),
    dict(kind='local', port=2, up='MD1KLM', target='Local(BBS:MD2BOX)', target_sysop='Local(BBS:MD2BOX SAW:MD2SAW)',
         time=180),
    dict(kind='host', up='MD1MNO', via='Telnet', target='Conv 5', host='192.0.2.7:10093', time=3600),
    dict(kind='l2', port=3, up='MD2BOX', target='BBS fwd', state='out', sysop_only=True, dst='MD3BBS'),
    dict(kind='l2', port=0, up='MD5AAA', target='MD5BBB', digi=True, st='IXF', dst='MD5BBB'),
]


def check(testcase, lines):
    for line in lines:
        testcase.assertLessEqual(len(line), 79, line)
        testcase.assertTrue(line.isascii(), line)


class TestShortForm(unittest.TestCase):
    def test_golden_user(self):
        got = U.user_list(ROWS, (), INFO)
        self.assertEqual(got, [
            'MD1NOD POPTNO 2.127  up 3d04h  5 users',
            '> 0 MD1ABC              <--> Node',
            '  1 MD1DEF              <--> Circuit(DBX:MD9XYZ)',
            '    Circuit(TNN:MD8NOD MD1GHI) <..> 0 MD1JKL',
            '  2 MD1KLM              <--> Local(BBS:MD2BOX)',
            '    Telnet MD1MNO       <--> Conv 5',
        ])
        check(self, got)

    def test_sysop_sees_tasks_and_hidden(self):
        got = U.user_list(ROWS, (), INFO, sysop=True)
        self.assertIn('  3 MD2BOX              ==> BBS fwd', got)
        self.assertIn('  2 MD1KLM              <--> Local(BBS:MD2BOX SAW:MD2SAW)', got)
        self.assertEqual(got[0], 'MD1NOD POPTNO 2.127  up 3d04h  6 users')

    def test_filters(self):
        self.assertEqual(U.user_list(ROWS, ('1',), INFO)[1:], ['  1 MD1DEF              <--> Circuit(DBX:MD9XYZ)'])
        self.assertEqual(len(U.user_list(ROWS, ('MD1ABC',), INFO)), 2)
        self.assertEqual(len(U.user_list(ROWS, ('MD1ABC-3',), INFO)), 1)        # other SSID: none
        self.assertEqual(len(U.user_list(ROWS, ('MD1*',), INFO)), 6)
        self.assertEqual(len(U.user_list(ROWS, ('MD9XYZ',), INFO)), 2)           # target side
        self.assertEqual(len(U.user_list(ROWS, ('TNN',), INFO)), 2)              # node alias

    def test_more_and_long_lines(self):
        rows = [dict(up='MD1A%02d' % i, port=0, target='X' * 90) for i in range(25)]
        got = U.short_form(rows, INFO)
        self.assertEqual(got[-1], '+5 more (U +)')
        self.assertEqual(len(got), 22)
        check(self, got)
        self.assertTrue(got[1].endswith('...'))


class TestLongForm(unittest.TestCase):
    def test_golden_plus_user(self):
        got = U.user_list(ROWS, ('+',), INFO)
        self.assertEqual(got, [
            'MD1NOD POPTNO 2.127  up 3d04h  5 users',
            'L2 Po Src       Dst       St  Rx Tx Re   RTT   RxB   TxB  Time',
            '    0 MD1ABC    MD1NOD    IXF  0  1  0  1.2s  3.2k   12k  0:45',
            '    1 MD1DEF    MD1NOD    REJ  2  0  1  4.0s   840  1.1M 1d02h',
            '    0 MD5AAA    MD5BBB    IXF  -  -  -     -     -     -     -',
            'L4 Node          User      St  Win Rx Tx   RTT  Time',
            'TNN:MD8NOD       MD1GHI    CON   4  2  0  2.0s 12:00',
            'Local Chain                               Time',
            'MD1KLM > Local(BBS:MD2BOX)                3:00',
            'Host   Who       Where               Time',
            'Telnet MD1MNO    Conv 5             1h00m',
        ])

    def test_no_ip_for_users(self):
        for args in (('+',), ('H',), ()):
            text = '\n'.join(U.user_list(ROWS, args, INFO))
            self.assertIsNone(re.search(r'\d+\.\d+\.\d+\.\d+', text), args)

    def test_sysop_sees_address(self):
        got = U.user_list(ROWS, ('H',), INFO, sysop=True)
        self.assertTrue(any('192.0.2.7:10093' in line for line in got))
        check(self, got)

    def test_single_tables(self):
        self.assertTrue(U.user_list(ROWS, ('L',), INFO)[1].startswith('L2 Po'))
        self.assertEqual(len(U.user_list(ROWS, ('L',), INFO)), 5)
        self.assertTrue(U.user_list(ROWS, ('C',), INFO)[1].startswith('L4 Node'))
        self.assertEqual(len(U.user_list(ROWS, ('C',), INFO)), 3)

    def test_box_short_only(self):
        self.assertEqual(U.user_list(ROWS, ('+',), INFO, short_only=True), U.user_list(ROWS, (), INFO))

    def test_empty_sources(self):
        self.assertEqual(U.user_list([], (), INFO), ['MD1NOD POPTNO 2.127  up 3d04h  0 users'])
        self.assertEqual(U.user_list([], ('+',), {}), ['0 users'])


class TestTnnFilter(unittest.TestCase):
    """ TNN A U1/U2 """
    def test_ssid0(self):
        row = dict(up='MD2ABC', target='Node')
        self.assertTrue(U.match_call(row, 'md2abc-0'))
        self.assertTrue(U.match_call(row, 'MD2ABC'))
        self.assertFalse(U.match_call(dict(up='MD2ABC-3'), 'MD2ABC-0'))
        self.assertTrue(U.match_call(dict(up='MD2ABC-0'), 'MD2ABC'))

    def test_port_number_is_no_call(self):
        row = dict(up='MD2ABC', target='1:MD3XYZ (2)', via='0:MD4NOD')
        for pattern in ('1', '2', '0', '1*', '?'):
            self.assertFalse(U.match_call(row, pattern), pattern)
        self.assertTrue(U.match_call(row, 'MD3XYZ'))
        self.assertTrue(U.match_call(row, 'MD4*'))


class TestDbLines(unittest.TestCase):
    def test_two_lines_empty_fields_left_out(self):
        info = dict(call='MD1ABC', name='Max', qth='Musterstadt', loc='JO40AB', home_bbs='MD1BBS.#XX.DEU.EU',
                    typ='USER', software='PoPT-2.127')
        self.assertEqual(U.db_lines(info, '12km'), [
            'MD1ABC  Max  Musterstadt  JO40AB 12km  Home MD1BBS.#XX.DEU.EU',
            '        Typ USER  SW PoPT-2.127',
        ])
        self.assertEqual(U.db_lines(dict(call='MD1ABC')), ['MD1ABC'])
        self.assertEqual(U.db_lines(None), [])


if __name__ == '__main__':
    unittest.main()
