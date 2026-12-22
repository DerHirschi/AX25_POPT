"""PRIO 9 L2: TheNetNode start file (TNB) -> routing config proposal (core/routing/tnb_import.py).
The TNB below is made up (calls MD..., RFC 5737 addresses)."""
import unittest

from core.routing import tnb_import as T
from core.routing.config import getNew_routing_cfg

TNB = """\
; test node start file
PORT 0 NAME=Funk on MAXFRAME=4 L4AUTO=2
PORT 1 NAME=AXIP on
LINKS + I 1 inp1:MD1INP INFO=Testlink INP
LINKS + N+ 0 tnn2:MD2TNN-3 MD5DIG
li + n- 0 MD3THE
LINKS + F P 1 flx4:MD4FLX
LINKS + X 0 bad:MD9BAD
PAR 17 60
PAR L3-MaxL 20
PARMS Statusbake 900
PAR 3 5
L4P L4-Timeout 1200
BEACON 0 = Test node MD9NOD
BEACON 0 10 3 STATUS
BEACON 1 20 0 ID
IPA 192.0.2.10/24
IPR 198.51.100.0/24 + MD1INP
#I MD6BBS BBS
#R
SYSPASS secret-word-here
CONV C md7cnv MD7CNV
SUSPEND + MD8BAD 0
NODES
"""


class TestCommands(unittest.TestCase):
    def test_abbreviations_like_tnn(self):
        self.assertEqual(T.match_command('PAR'), 'PARMS')
        self.assertEqual(T.match_command('P'), 'PORT')
        self.assertEqual(T.match_command('L'), 'LINKS')
        self.assertEqual(T.match_command('L4'), 'L4PARMS')
        self.assertEqual(T.match_command('BE'), 'BEACON')
        self.assertEqual(T.match_command('B'), 'BYE')
        self.assertEqual(T.match_command('IPR'), 'IPROUTE')
        self.assertEqual(T.match_command('XYZ'), '')


class TestImport(unittest.TestCase):
    def setUp(self):
        self.res = T.parse_tnb(TNB, port_map={0: 3, 1: 7})
        self.r = self.res['routing']
        self.rows = {row['line']: row for row in self.res['rows']}

    def test_links(self):
        links = {(l['call'], l['port_id']): l for l in self.r['links']}
        self.assertEqual(sorted(links), [('MD1INP', 7), ('MD2TNN-3', 3), ('MD3THE', 3), ('MD4FLX', 7)])
        self.assertEqual((links[('MD1INP', 7)]['typ'], links[('MD1INP', 7)]['alias'],
                          links[('MD1INP', 7)]['info']), ('I', 'INP1', 'Testlink INP'))
        self.assertEqual(links[('MD2TNN-3', 3)]['digis'], ['MD5DIG'])
        self.assertEqual(links[('MD3THE', 3)]['typ'], 'N-')
        self.assertIn('Proxy', self.rows[7]['note'])
        self.assertEqual(self.rows[8]['status'], T.ERROR)                   # type X

    def test_metric_beacon(self):
        """PRIO 9 E4: metric 2 switches the METRIC beacon of the port on; the text goes on as before."""
        res = T.parse_tnb('BEACON 0 = Hallo\nBEACON 0 20 2 ID\nBEACON 1 20 1 ID\n', port_map={0: 3, 1: 7})
        self.assertEqual(res['routing']['beacon']['metric_ports'], [3])
        self.assertEqual(res['routing']['beacon']['status_ports'], [])
        row = {r['line']: r for r in res['rows']}[2]
        self.assertIn('METRIC', row['note'])
        res = T.parse_tnb('BEACON 0 20 2 ID\n')
        self.assertEqual(res['routing']['beacon']['metric_ports'], [0])
        self.assertEqual(getNew_routing_cfg()['beacon']['metric_ports'], [])

    def test_links_minus_removes(self):
        res = T.parse_tnb('LINKS + N 0 a:MD1AAA\nLINKS - N 0 MD1AAA\n')
        self.assertEqual(res['routing']['links'], [])

    def test_params(self):
        p = self.r['params']
        self.assertEqual((p['min_quality'], p['l3_max_lt'], p['l4_timeout']), (60, 20, 1200))
        self.assertEqual(self.r['beacon']['status_interval'], 900)
        self.assertEqual(self.rows[12]['status'], T.IGNORED)                # PARMS 3 has no PoPT counterpart

    def test_beacons(self):
        self.assertEqual(self.r['beacon']['status_ports'], [3])
        self.assertEqual((self.rows[14]['status'], self.rows[14]['target']), (T.TAKEN, 'beacon_tasks'))  # text
        self.assertEqual(self.rows[15]['status'], T.TAKEN)
        self.assertEqual((self.rows[16]['status'], self.rows[16]['target']), (T.TAKEN, 'beacon_tasks'))  # metric 0
        # DEV-Scheduler (schedule/tnb_beacons): port 0 has a text and 10 min -> TNN sends it besides the status
        # beacon -> proposal on; port 1 has no text -> no proposal
        self.assertEqual([(p['tnn_port'], p['beacon']['is_enabled']) for p in self.res['beacons']], [(0, True)])

    def test_port_l4auto_and_manual_ports(self):
        self.assertEqual(self.r['auto']['ports'], {3: 2})
        self.assertEqual(self.rows[2]['status'], T.TAKEN)
        self.assertEqual(self.rows[3]['status'], T.MANUAL_ROW)

    def test_ip_local_and_manual(self):
        self.assertEqual((self.r['ip']['my_ip'], self.r['ip']['my_bits']), ('192.0.2.10', 24))
        self.assertEqual(self.rows[18]['status'], T.MANUAL_ROW)             # IPR
        self.assertEqual([(e['call'], e['alias']) for e in self.r['local']], [('MD6BBS', 'BBS')])
        self.assertEqual(self.rows[20]['status'], T.IGNORED)                # #R

    def test_password_never_in_report(self):
        for row in self.res['rows']:
            self.assertNotIn('secret-word-here', row['text'] + row['note'])
        self.assertEqual(self.rows[21]['text'], 'SYSPASS ****')

    def test_comment_and_counts(self):
        self.assertNotIn(1, self.rows)
        self.assertEqual(self.rows[24]['status'], T.IGNORED)                # NODES
        self.assertEqual(sum(self.res['counts'].values()), len(self.res['rows']))

    def test_unmapped_port_noted(self):
        res = T.parse_tnb('LINKS + I 4 a:MD1AAA\n')
        self.assertEqual(res['routing']['links'][0]['port_id'], 4)
        self.assertIn('ohne Zuordnung', res['rows'][0]['note'])

    def test_base_kept_and_not_changed(self):
        base = getNew_routing_cfg()
        base['node_call'] = 'MD9NOD'
        base['links'] = [dict(call='MD1OLD', typ='N', port_id=3)]
        res = T.parse_tnb('LINKS + I 0 a:MD1AAA\n', base=base, port_map={0: 3})
        self.assertEqual(res['routing']['node_call'], 'MD9NOD')
        self.assertEqual(sorted(l['call'] for l in res['routing']['links']), ['MD1AAA', 'MD1OLD'])
        self.assertEqual(len(base['links']), 1)                             # input untouched


    def test_report_text(self):
        text = T.report_text(self.res)
        self.assertIn('SYSPASS ****', text)
        self.assertNotIn('secret-word-here', text)
        table = text.split('\n\nBitte von Hand')[0]       # row table, then the hand list (U2 c)
        self.assertEqual(len(table.splitlines()), len(self.res['rows']) + 2)
        self.assertNotIn('secret-word-here', text.split('Bitte von Hand')[-1])


if __name__ == '__main__':
    unittest.main()
