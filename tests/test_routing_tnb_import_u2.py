"""U2 (node replacement for a TNN 1.79 node): TNB import of ROUTES QUAL/CONSTATUS, AXIPR routes,
the TELNET line, the hand list (place in PoPT) and the hint for links without a fixed AXIP address;
ROUTES QUAL= is stored in the config (route_quality) like in the TNN start file.
Made-up start file: calls MD..., RFC 5737 addresses, ports 10093+."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest.mock import MagicMock

from core.routing import tnb_import as T
from core.routing.admin import RoutingAdmin
from core.routing.config import getNew_routing_cfg, normalize_route_quality, normalize_routing_cfg
from core.routing.constants import INP, NETROM, THENET
from core.routing.link_manager import LinkManager
from core.routing.routing_db import Peer
from tests.test_routing_sim import RoutingSimBase

TNB = """\
; ROUTES and AXIPR before the links: the TNB may write them in any order
R MD5NOD QUAL=60 CONSTATUS=0
R MD9XXX QUAL=40 CONSTATUS=1
AXIPR R + MD3NOD 192.0.2.13 U 10093
AXIPR ADD MD3BBS 192.0.2.14 UDP 10094
AXIPR R + MD6SYS 192.0.2.15 U 10095
AXIPR R + MD7IPP 192.0.2.16
AXIPR U 10093
AXIPR T 3600
PORT 0 NAME=CB24 MODE=1200d TXD=30 MAX=3a DAMA= 0 CTEXT=1 SYSOP=0 MH=1 PERS=64a IRTT=580a T2=260 RETRY=20 XY=5
PORT 0 PACLEN=120 T3=180 L4AUTO=0
PORT 5 NAME=AXIP MODE=1200 MAX=7 PACLEN=230 L4AUTO=4
LINKS + I 5 MD3AAA:MD3NOD
LINKS + I 5 MD4AAA:MD4NOD
LINKS + N- 0 MD5AAA:MD5NOD
LINKS + L 5 MD3BOX:MD3BBS
LINKS + I 5 MD7AAA:MD7IPP
LINKS + I 6 MD8AAA:MD8NOD
R MD3NOD Q 50
TELNET P 10096
TELNET L 0
IPCONV P 10097
SYSPASS secret-word-here
MAILBOX MD3BBS
"""


def _rows(res, prefix):
    return [r for r in res['rows'] if r['text'].startswith(prefix)]


class TestRoutes(unittest.TestCase):
    def setUp(self):
        self.res = T.parse_tnb(TNB, port_map={0: 1, 5: 2, 6: 3})
        self.links = {lk['call']: lk for lk in self.res['routing']['links']}

    def test_quality_and_constatus_of_a_link_listed_later(self):
        row = _rows(self.res, 'R MD5NOD')[0]
        self.assertEqual(row['status'], T.TAKEN)
        self.assertEqual(self.res['routing']['route_quality'], {'MD5NOD': 60, 'MD3NOD': 50})
        self.assertIs(self.links['MD5NOD']['constatus'], False)

    def test_target_without_link_has_no_effect(self):
        row = _rows(self.res, 'R MD9XXX')[0]
        self.assertEqual(row['status'], T.IGNORED)
        self.assertIn('nicht in der Linkliste', row['note'])
        self.assertNotIn('MD9XXX', self.res['routing']['route_quality'])

    def test_quality_on_other_link_type_is_noted(self):
        row = _rows(self.res, 'R MD3NOD')[0]
        self.assertEqual(row['status'], T.TAKEN)
        self.assertIn('N-', row['note'])

    def test_out_of_range_and_display_only(self):
        res = T.parse_tnb('LINKS + N- 0 MD5NOD\nR MD5NOD QUAL=5\nR\nR MD5NOD')
        self.assertEqual(res['routing']['route_quality'], {})
        self.assertIn('außerhalb', res['rows'][1]['note'])
        self.assertEqual([r['status'] for r in res['rows'][2:]], [T.IGNORED, T.IGNORED])


class TestAxipr(unittest.TestCase):
    def setUp(self):
        self.res = T.parse_tnb(TNB, port_map={0: 1, 5: 2, 6: 3})
        self.links = {lk['call']: lk for lk in self.res['routing']['links']}

    def test_route_goes_to_the_link_of_that_call(self):
        self.assertEqual((self.links['MD3NOD']['axip_ip'], self.links['MD3NOD']['axip_port']),
                         ('192.0.2.13', 10093))
        self.assertEqual((self.links['MD3BBS']['axip_ip'], self.links['MD3BBS']['axip_port']),
                         ('192.0.2.14', 10094))
        self.assertEqual(_rows(self.res, 'AXIPR R + MD3NOD')[0]['status'], T.TAKEN)

    def test_route_without_link_goes_to_the_user_db(self):
        row = _rows(self.res, 'AXIPR R + MD6SYS')[0]
        self.assertEqual(row['status'], T.MANUAL_ROW)
        self.assertIn('Benutzer-DB → Eintrag MD6SYS', row['where'])
        self.assertEqual(row['what'], ['192.0.2.15 UDP 10095'])

    def test_ip_mode_is_not_taken(self):
        row = _rows(self.res, 'AXIPR R + MD7IPP')[0]
        self.assertEqual(row['status'], T.MANUAL_ROW)
        self.assertIn('ohne UDP', row['where'])
        self.assertEqual(self.links['MD7IPP']['axip_ip'], '')

    def test_own_udp_port_and_timeout(self):
        self.assertEqual(_rows(self.res, 'AXIPR U')[0]['what'], ['eigener UDP-Port 10093'])
        self.assertEqual(_rows(self.res, 'AXIPR T')[0]['status'], T.IGNORED)


class TestLearnedRouteHint(unittest.TestCase):
    """U2 (b): INP neighbours without a fixed AXIP route (TNN learns them) get a clear hint."""
    def setUp(self):
        self.res = T.parse_tnb(TNB, port_map={0: 1, 5: 2, 6: 3})

    def test_hint_only_for_links_without_address_on_an_axip_port(self):
        calls = sorted(h['text'].split()[-1] for h in self.res['hints'])
        # MD4NOD: no AXIPR; MD7IPP: AXIPR without UDP (not taken). MD8NOD: port without any address
        self.assertEqual(calls, ['MD4NOD', 'MD7IPP'])
        hint = self.res['hints'][0]
        self.assertIn('Routing-Fenster → Links → MD4NOD', hint['where'])
        self.assertIn('fest eintragen', hint['what'][0])

    def test_no_hint_without_axip_routes(self):
        self.assertEqual(T.parse_tnb('LINKS + I 5 MD4NOD')['hints'], [])


class TestHandList(unittest.TestCase):
    def setUp(self):
        self.res = T.parse_tnb(TNB, port_map={0: 1, 5: 2, 6: 3})
        self.hand = dict(T.manual_list(self.res))

    def test_port_fields_with_place_and_units(self):
        items = [what for _line, what in self.hand['Einstellungen → Port → Port 1']]
        self.assertIn('KISS TX-Delay (parm_kiss_TXD) = 30 (10 ms wie TNN)', items)
        self.assertIn('T2 (parm_T2) = 2600 ms (TNN: 260 × 10 ms)', items)
        self.assertIn('N2 (parm_N2) = 20', items)
        self.assertIn('PacLen (parm_PacLen) = 120', items)
        self.assertIn('Baud (parm_baud) = 1200', items)
        self.assertIn('XY=5: ohne Gegenstück in PoPT', items)
        self.assertTrue(any(i.startswith('MaxFrame (parm_MaxFrame) = 3 (TNN führt') for i in items))
        self.assertFalse(any(i.startswith('DAMA') for i in items))      # DAMA off
        self.assertFalse(any('L4AUTO' in i or i.startswith('MH') for i in items))

    def test_l4auto_line_stays_taken_with_rest_by_hand(self):
        row = _rows(self.res, 'PORT 0 PACLEN')[0]
        self.assertEqual(row['status'], T.TAKEN)
        self.assertEqual(self.res['routing']['auto']['ports'], {2: 4})      # 0 = default, not stored

    def test_telnet_line(self):
        row = _rows(self.res, 'TELNET P')[0]
        self.assertEqual(row['status'], T.MANUAL_ROW)
        self.assertEqual(self.hand['Einstellungen → Port → neuer Port Typ TELNET'],
                         [(row['line'], 'TCP-Port 10096 (parm_PortParm)')])
        self.assertEqual(_rows(self.res, 'TELNET L')[0]['status'], T.IGNORED)
        self.assertEqual(_rows(self.res, 'IPCONV P')[0]['status'], T.MANUAL_ROW)

    def test_learned_route_hint_in_the_list(self):
        self.assertIn('Routing-Fenster → Links → MD4NOD bearbeiten → AXIP-IP / UDP-Port', self.hand)

    def test_password_never_shown(self):
        text = T.report_text(self.res)
        self.assertNotIn('secret-word-here', text)
        self.assertIn('Sysop-Passwort in PoPT neu vergeben', text)
        self.assertIn('Bitte von Hand übernehmen', text)


class TestRouteQualityConfig(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_route_quality({'md5nod-0': '60', 'MD6NOD': 5, '': 40, 'MD7NOD': 256}),
                         {'MD5NOD': 60})
        self.assertEqual(normalize_routing_cfg(getNew_routing_cfg())['route_quality'], {})

    def test_running_n_minus_link_takes_it_at_once(self):
        thenet = Peer(dict(call='MD5NOD', port_id=1, typ=THENET))
        thenet.quality = 40
        fresh = Peer(dict(call='MD6NOD', port_id=1, typ=THENET))
        inp = Peer(dict(call='MD3NOD', port_id=2, typ=INP))
        inp.quality = 7
        LinkManager.apply_route_quality([thenet, fresh, inp], {'MD5NOD': 60, 'MD6NOD': 70, 'MD3NOD': 50})
        self.assertEqual((thenet.quality, thenet.cfg_quality), (60, 60))
        self.assertEqual((fresh.quality, fresh.cfg_quality), (0, 70))    # first broadcast sets it
        self.assertEqual(inp.quality, 7)                                   # INP: measured, not set

    def test_admin_stores_quality(self):
        from tests.test_routing_cli import FakeCfg
        eng = MagicMock()
        eng.popt = None
        cfg = FakeCfg()
        admin = RoutingAdmin(eng)
        admin._cfg = lambda: cfg
        admin.link_add('N-', 0, '', 'MD5NOD', [])
        admin.peer_l4para('MD5NOD', 0, quality=60)
        self.assertEqual(cfg.routing['route_quality'], {'MD5NOD': 60})
        admin.peer_l4para('MD5NOD', 0, quality=5)                   # out of range: not stored
        self.assertEqual(cfg.routing['route_quality'], {'MD5NOD': 60})
        eng.post.assert_called_with('peer_quality', 'MD5NOD', 0, 5)


class TestBroadcastUsesStoredQuality(RoutingSimBase):
    """netrom_l3: an N- link gets ROUTES QUAL= of the config with its first broadcast, not Min-Quality."""
    typ_ab = THENET
    typ_ba = NETROM
    typ_bc = INP

    def test_first_broadcast(self):
        pa = self.a.db.find_peer('BBB')
        LinkManager.apply_route_quality(self.a.db.peers, {'BBB': 77})
        self.advance(25)
        self.advance_minutes(2)
        self.assertEqual(pa.quality, 77)
        self.assertNotEqual(self.a.params['min_quality'], 77)


class TestConverseHook(unittest.TestCase):
    """U2a: CONV/IPCONV/PAR ConvSSID lines go to converse/tnb_conv.py (DEV-Converse), their rows stay in
    the report and in the hand list."""
    TEXT = """\
LINKS + I 5 MD3AAA:MD3NOD
CONV HOSTNAME md1nod
CONV C md3cnv MD3NOD 5
PAR ConvSSID 10
IPCONV P 10097
PAR 17 60
"""

    def setUp(self):
        self.res = T.parse_tnb(self.TEXT, port_map={5: 2}, node_call='MD1NOD')

    def test_converse_lines_are_not_routing_lines(self):
        texts = {r['text']: r for r in self.res['rows']}
        self.assertEqual(len(self.res['rows']), 6)
        self.assertNotIn('kein Gegenstück', texts['PAR ConvSSID 10']['note'])
        self.assertEqual(texts['PAR 17 60']['target'], 'params.min_quality')
        self.assertEqual([r['line'] for r in self.res['rows']], [1, 2, 3, 4, 5, 6])

    def test_proposals(self):
        self.assertIsNotNone(self.res['converse'])
        self.assertEqual(self.res['station']['call'], 'MD1NOD-10')

    def test_converse_rows_in_the_hand_list(self):
        places = ' | '.join(where for where, _items in T.manual_list(self.res))
        self.assertIn('Station', places)
        self.assertIn('TCP', T.report_text(self.res))

    def test_node_call_from_the_routing_base(self):
        base = dict(T.getNew_routing_cfg(), node_call='MD2NOD')
        res = T.parse_tnb('PAR ConvSSID 10', base=base)
        self.assertEqual(res['station']['call'], 'MD2NOD-10')


class TestWizardHelpers(unittest.TestCase):
    """W17 (DEV-Plan-Wizard): port list, skipped ports, what would transmit"""
    TEXT = """\
PORT 0 NAME=CB24 MODE=1200 L4AUTO=2
PORT 0 PACLEN=120
PORT 5 NAME=AXIP L4AUTO=0
LINKS + I 5 MD3AAA:MD3NOD
LINKS + N P 7 MD4NOD
BEACON 0 20 3 STATUS
BEACON 9 = text
"""

    def test_tnn_ports(self):
        self.assertEqual(T.tnn_ports(self.TEXT), [(0, 'CB24'), (5, 'AXIP'), (7, ''), (9, '')])
        self.assertEqual(T.tnn_ports(''), [])

    def test_port_mapped_to_none_is_skipped(self):
        res = T.parse_tnb(self.TEXT, port_map={0: None, 5: 2, 7: 3, 9: None})
        by_line = {r['line']: r for r in res['rows']}
        for num in (1, 2, 6, 7):
            self.assertEqual(by_line[num]['status'], T.IGNORED, num)
            self.assertIn('nicht übernommen', by_line[num]['note'])
        self.assertEqual(res['routing']['beacon']['status_ports'], [])
        self.assertNotIn(0, res['routing']['auto']['ports'])
        self.assertEqual(sorted((lk['call'], lk['port_id']) for lk in res['routing']['links']),
                         [('MD3NOD', 2), ('MD4NOD', 3)])

    def test_skipped_port_line_stays_out_of_converse(self):
        res = T.parse_tnb('CONV C md3cnv MD3NOD 5', port_map={5: None})
        self.assertEqual(len(res['rows']), 1)

    def test_sending_changes(self):
        res = T.parse_tnb(self.TEXT, port_map={0: 1, 5: 2, 7: 3})
        paths = [p for p, _t in T.sending_changes(None, res['routing'])]
        self.assertEqual(paths, ['links', 'links', 'beacon.status_ports', 'auto.ports'])
        on = dict(res['routing'], enabled=True)
        self.assertEqual(T.sending_changes(None, on)[0][0], 'enabled')
        self.assertEqual(T.sending_changes(res['routing'], res['routing']), [])
        self.assertEqual(T.sending_changes(None, T.getNew_routing_cfg()), [])


if __name__ == '__main__':
    unittest.main()
