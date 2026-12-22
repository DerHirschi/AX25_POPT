"""U2a: converse part of the TNB import (converse/tnb_conv.py), lines as TNN writes them (l7utils.c)."""
import unittest

from cfg.converse_cfg import getNew_converse_cfg
from converse import tnb_conv as T

TNB = """;
; Convers Interlinks
;
CONV HOSTNAME md2nod
CONV C md3cnv MD3CNV 5
CONV C md4cnv MD4CNV
CONV C md5cnv MD5CNV 0 MD6DIG MD7DIG-2
CONV C md8cnv conv.example.net 3600
;
; Parameters
;
PAR TestSSID 15
PAR ConvSSID 10
IPCONV 3600
LINKS + I 5 a:MD1AAA
"""


class TestIgnoredPort(unittest.TestCase):
    """ W17: None in the port map = TNN port not taken over """

    def test_link_on_ignored_port_is_manual(self):
        res = T.parse_converse(TNB, port_map={5: None, '0': 1}, node_call='MD2NOD')
        rows = {r['line']: r for r in res['rows']}
        names = [e['name'] for e in res['converse']['host_links']]
        self.assertNotIn('md3cnv', names)                     # TNN port 5 is not taken over
        self.assertEqual(rows[5]['status'], T.MANUAL_ROW)
        self.assertIn('TNN-Port 5', rows[5]['note'])
        self.assertEqual(rows[5]['where'], T.WHERE_PARTNER)
        self.assertIn('md5cnv', names)                        # port 0 still mapped
        self.assertIn('md4cnv', names)                        # L4 needs no port

    def test_import_line_with_none(self):
        state, rows = T.new_state(), []
        self.assertTrue(T.import_line(state, rows, 1, 'CONV C md3cnv MD3CNV 5', {5: None}))
        self.assertEqual(rows[0]['status'], T.MANUAL_ROW)
        self.assertEqual(state['converse']['host_links'], [])


class TestParse(unittest.TestCase):
    def setUp(self):
        self.res = T.parse_converse(TNB, port_map={5: 2, 0: 1}, node_call='MD2NOD')
        self.by_line = {r['line']: r for r in self.res['rows']}

    def test_hostname(self):
        self.assertEqual(self.res['converse']['hostname'], 'md2nod')
        self.assertEqual(self.by_line[4]['status'], T.TAKEN)

    def test_host_links(self):
        links = {e['name']: e for e in self.res['converse']['host_links']}
        self.assertEqual(sorted(links), ['md3cnv', 'md4cnv', 'md5cnv', 'md8cnv'])
        self.assertEqual((links['md3cnv']['mode'], links['md3cnv']['port_id'], links['md3cnv']['host']),
                         ('l2', 2, 'md3cnv'))
        self.assertEqual((links['md4cnv']['mode'], links['md4cnv']['port_id']), ('l4', -1))
        self.assertEqual((links['md5cnv']['port_id'], links['md5cnv']['via']), (1, ['MD6DIG', 'MD7DIG-2']))

    def test_master_switch_stays_off(self):
        self.assertFalse(self.res['converse']['host_enabled'])
        self.assertIn('bleiben aus', self.by_line[5]['note'])

    def test_tcp_link_is_taken_ipconv_is_manual(self):
        self.assertEqual(self.by_line[8]['status'], T.TAKEN)
        link = {e['name']: e for e in self.res['converse']['host_links']}['md8cnv']
        self.assertEqual((link['mode'], link['addr'], link['tcp_port'], link['call'], link['to_radio']),
                         ('tcp', 'conv.example.net', 3600, '', False))
        self.assertEqual(self.by_line[14]['status'], T.MANUAL_ROW)

    def test_tcp_link_without_port_and_bad_address(self):
        res = T.parse_converse('CONV C md9cnv 192.0.2.7\nCONV C mdacnv bad..name 3600\n')
        link = res['converse']['host_links'][0]
        self.assertEqual((link['addr'], link['tcp_port']), ('192.0.2.7', 3600))
        self.assertEqual(res['rows'][1]['status'], T.MANUAL_ROW)

    def test_conv_ssid_gives_the_station(self):
        self.assertEqual(self.res['converse']['station_call'], 'MD2NOD-10')
        self.assertEqual(self.res['converse']['host_ssid'], 10)
        self.assertEqual(self.res['station'], {'call': 'MD2NOD-10', 'stat_parm_cli': 'CONV'})
        self.assertEqual(self.by_line[13]['target'], 'converse.station_call')

    def test_other_lines_are_left_to_the_routing_import(self):
        self.assertNotIn(12, self.by_line)          # PAR TestSSID
        self.assertNotIn(15, self.by_line)          # LINKS
        self.assertEqual(len(self.res['rows']), 7)

    def test_what_is_left_has_a_place(self):
        """ every row with something left for the sysop names the place in PoPT (routing import hand list) """
        self.assertIn('Host-Links einschalten', self.by_line[5]['where'])
        self.assertEqual(self.by_line[5]['what'], ['md3cnv (MD3CNV, l2)'])
        self.assertIn('darf auf Funk', self.by_line[8]['where'])            # backbone hint (KOORDINATION)
        self.assertIn('Host-Links einschalten', self.by_line[8]['where'])
        self.assertIn('Backbone', self.by_line[8]['what'][0])
        self.assertEqual(self.by_line[8]['what'][1], 'md8cnv (conv.example.net, tcp)')
        self.assertIn('TCP', self.by_line[14]['where'])
        self.assertIn('Typ CONV MD2NOD-10', self.by_line[13]['where'])
        self.assertEqual(self.by_line[4]['where'], '')         # hostname: nothing left
        for row in self.res['rows']:
            self.assertIsInstance(row['what'], list)

    def test_unmapped_port_noted(self):
        res = T.parse_converse('CONV C md3cnv MD3CNV 4\n')
        self.assertEqual(res['converse']['host_links'][0]['port_id'], 4)
        self.assertIn('ohne Zuordnung', res['rows'][0]['note'])


class TestEdges(unittest.TestCase):
    def test_without_node_call_no_station(self):
        res = T.parse_converse('PAR ConvSSID 10\n')
        self.assertIsNone(res['station'])
        self.assertEqual(res['converse']['station_call'], '')
        self.assertIn('von Hand anlegen', res['rows'][0]['note'])

    def test_ssid_zero_is_the_node_call(self):
        res = T.parse_converse('PAR ConvSSID 0\n', node_call='MD2NOD')
        self.assertIsNone(res['station'])
        self.assertEqual(res['converse']['station_call'], '')

    def test_abbreviations_and_number(self):
        for line in ('PARMS ConvSSID 7', 'PA CONVS 7', 'PAR 11 7'):
            res = T.parse_converse(line, node_call='MD2NOD')
            self.assertEqual(res['converse']['station_call'], 'MD2NOD-7', line)
        self.assertEqual(T.parse_converse('P 11 7')['rows'], [])           # P = PORT in TNN
        self.assertEqual(T.parse_converse('CON C md3cnv MD3CNV 5')['rows'], [])   # CON = CONNECT

    def test_bad_lines_are_errors(self):
        res = T.parse_converse('CONV HOSTNAME ab\nCONV C md3cnv\nPAR ConvSSID 99\n')
        self.assertEqual([r['status'] for r in res['rows']], [T.ERROR] * 3)
        self.assertEqual(res['converse'], getNew_converse_cfg())

    def test_base_kept_and_not_changed(self):
        base = getNew_converse_cfg()
        base['host_enabled'] = True
        base['host_links'] = [dict(name='md9old', call='MD9OLD', mode='accept', port_id=-1)]
        res = T.parse_converse('CONV C md3cnv MD3CNV 5\n', base=base)
        self.assertEqual([e['name'] for e in res['converse']['host_links']], ['md9old', 'md3cnv'])
        self.assertEqual(len(base['host_links']), 1)
        self.assertNotIn('bleiben aus', res['rows'][0]['note'])

    def test_import_line_for_the_routing_import(self):
        state, rows = T.new_state(node_call='MD2NOD'), []
        self.assertFalse(T.import_line(state, rows, 1, 'LINKS + I 5 a:MD1AAA'))
        self.assertTrue(T.import_line(state, rows, 2, 'CONV HOSTNAME md2nod'))
        self.assertEqual(T.finish(state, rows)['counts'], {T.TAKEN: 1})


if __name__ == '__main__':
    unittest.main()
