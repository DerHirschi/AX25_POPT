"""Rights review L7: a forward partner only with the exact call (SSID) and over the configured way.
Invented calls, RFC 5737 addresses only."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cli  # noqa: F401  (import order)
from bbs import bbs_fwd_partner as fp

CFGS = {
    'MD7BOX': {'dest_call': 'MD7BOX-8', 'port_id': 1, 'axip_add': ('', 0)},
    'MD6BOX': {'dest_call': 'MD6BOX', 'port_id': 3, 'axip_add': ('192.0.2.7', 10093)},
    'MD5BOX': {'dest_call': 'MD5BOX', 'port_id': 0, 'axip_add': ('', 0), 'fwd_in_l4': True},
    'MD4BOX': {'dest_call': 'MD4BOX', 'port_id': 3, 'axip_add': ('', 0)},
    'MD3BOX': {'dest_call': 'MD3BOX', 'port_id': 3, 'axip_add': ('localhost', 10093)},
}


class NetRomL4Session:
    """ Same class name as ax25.ax25_netrom.l4_session: L4 also without a circuit (review R19). """
    def __init__(self, call, port_id=4):
        self.to_call_str, self.port_id, self.circuit = call, port_id, None
        self.own_port = SimpleNamespace(port_kind='', port_typ='')
        self.is_incoming_conn = True



def conn(call, port_id=1, kind='', typ='KISS', ip='', circuit=None, local=False):
    ret = SimpleNamespace(to_call_str=call, port_id=port_id, axip_add=(ip, 10093 if ip else 0),
                          own_port=SimpleNamespace(port_kind=kind, port_typ=typ), is_incoming_conn=True)
    if circuit is not None:
        ret.circuit = circuit
    if local:
        ret.is_local_link = lambda: True
    return ret


class TestPartnerRules(unittest.TestCase):
    def test_exact_call_and_port(self):
        self.assertTrue(fp.is_partner_conn(CFGS, conn('MD7BOX-8')))
        # user decision BBS-76: any SSID of the base call (digis and nodes change it)
        self.assertTrue(fp.is_partner_conn(CFGS, conn('MD7BOX')))
        self.assertTrue(fp.is_partner_conn(CFGS, conn('MD7BOX-9')))
        self.assertFalse(fp.is_partner_conn(CFGS, conn('MD7BOY-8')))         # other base call
        self.assertFalse(fp.is_partner_conn(CFGS, conn('MD7BOX-8', port_id=2)))   # other port
        self.assertTrue(fp.is_partner_conn(CFGS, conn('MD6BOX-0', port_id=3, typ='AXIP', ip='192.0.2.7')))
        self.assertFalse(fp.is_partner_conn(CFGS, conn('MD9XYZ')))

    def test_ways(self):
        self.assertFalse(fp.is_partner_conn(CFGS, conn('MD7BOX-8', kind='TELNET')))
        self.assertFalse(fp.is_partner_conn(CFGS, conn('MD7BOX-8', local=True)))
        self.assertFalse(fp.is_partner_conn(CFGS, conn('MD7BOX-8', circuit=object())))     # L4 off
        self.assertTrue(fp.is_partner_conn(CFGS, conn('MD5BOX', port_id=4, circuit=object())))
        self.assertFalse(fp.is_partner_conn(CFGS, conn('MD6BOX', port_id=3, typ='AXIP', ip='198.51.100.9')))
        self.assertIn('port', fp.why_not_partner(CFGS['MD7BOX'], conn('MD7BOX-8', port_id=2)))

    def test_failing_local_link_check_is_no_partner(self):
        """ B-0318: is_local_link raises -> taken as local link (no partner), one log line. """
        c = conn('MD7BOX-8')
        def broken():
            raise RuntimeError('wire gone')
        c.is_local_link = broken
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(fp.conn_way(c), fp.WAY_LOCAL)
            self.assertNotEqual(fp.why_not_partner(CFGS['MD7BOX'], c), '')

    def test_l4_without_circuit_and_axip_rules(self):
        self.assertFalse(fp.is_partner_conn(CFGS, NetRomL4Session('MD7BOX-8', port_id=1)))
        self.assertEqual(fp.conn_way(NetRomL4Session('MD7BOX-8')), fp.WAY_L4)
        self.assertTrue(fp.is_partner_conn(CFGS, NetRomL4Session('MD5BOX')))
        # N148 (user): no address entered -> accepted (logged); with axip_no_addr_strict only with a password
        self.assertEqual(fp.why_not_partner(CFGS['MD4BOX'], conn('MD4BOX', port_id=3, typ='AXIP', ip='192.0.2.9')), '')
        self.assertIn('without address', fp.why_not_partner(dict(CFGS['MD4BOX'], axip_no_addr_strict=True),
                                                            conn('MD4BOX', port_id=3, typ='AXIP', ip='192.0.2.9')))
        self.assertTrue(fp.is_partner_conn(CFGS, conn('MD3BOX', port_id=3, typ='AXIP', ip='127.0.0.1')))
        self.assertFalse(fp.is_partner_conn(CFGS, conn('MD3BOX', port_id=3, typ='AXIP', ip='192.0.2.9')))


class TestInitFwdConn(unittest.TestCase):
    def test_bbs_main_refuses_wrong_port(self):
        from bbs.bbs_main import BBS
        bbs = BBS.__new__(BBS)
        bbs._fwd_cfg = CFGS
        bbs._logTag = 'T: '
        bbs.is_fwd_stopping = lambda port_id=None: False
        with patch('bbs.bbs_main.BBSConnection') as bc, self.assertLogs('BBS', level='WARNING'):
            self.assertIsNone(bbs.init_fwd_conn(conn('MD7BOX-3', port_id=2)))
        bc.assert_not_called()


class TestBoxPartner(unittest.TestCase):
    def box(self, call, **kw):
        from cli_fake import make_cli
        c, sent = make_cli('BOX', call=call)
        c._connection = MagicMock(**{'to_call_str': call, 'port_id': kw.get('port_id', 1),
                                     'bbs_connection': None, 'own_port.port_kind': kw.get('kind', ''),
                                     'own_port.port_typ': 'KISS', 'axip_add': ('', 0), 'is_incoming_conn': True})
        c._connection.circuit = None
        c._connection.is_local_link = None
        c._bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'fwd_bbs_cfg': CFGS}
        return c

    def test_partner_any_ssid_right_way(self):
        self.assertTrue(self.box('MD7BOX-8')._is_fwd_partner())
        self.assertTrue(self.box('MD7BOX-2')._is_fwd_partner())             # user decision BBS-76
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(self.box('MD7BOX-2', port_id=2)._is_fwd_partner())
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(self.box('MD7BOX-8', kind='TELNET')._is_fwd_partner())

    def test_wrong_port_gets_no_forward_in_s1(self):
        c = self.box('MD7BOX-2', port_id=2)
        c._user_login_done = True
        c._connection.bbsFwd_start = MagicMock(return_value=True)
        c._raw_input = b'\r'
        with self.assertLogs('PoPT', level='WARNING'):
            c._s1()
        c._connection.bbsFwd_start.assert_not_called()


if __name__ == '__main__':
    unittest.main()
