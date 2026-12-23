"""KOORDINATION>BBS-76 (field report, node and box in one PoPT): a partner entered as 'P' with fwd_in_l4 comes over
NET/ROM to the node, 'C <box>', and shows up as P-10 - nodes change the SSID of the uplink (-8 .. -12 by the way).
It was refused ('call P-10 is not P'). Now over the L4 way (directly, or as the origin of the local link) the base
call counts, with fwd_in_l4 and the switch l4_any_ssid (on by default). AXIP and radio keep the exact SSID.
Invented calls (MD<n>xxx), RFC 5737 addresses only."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_fwd_partner as fp
from cfg.default_config import getNew_BBS_FWD_cfg
from fnc.str_fnc import get_strTab
from tests import test_bbs_fwd_partner_local_link as ll

L4P = {'dest_call': 'MD5BOX', 'port_id': 4, 'axip_add': ('', 0), 'fwd_in_l4': True}


def why(cfg, conn):
    return fp.why_not_partner(cfg, conn)


class TestDirectL4(unittest.TestCase):
    def test_other_ssid_accepted(self):
        for call in ('MD5BOX-10', 'MD5BOX-8', 'MD5BOX-15'):
            conn = ll.NetRomL4Session(call)
            self.assertEqual(why(L4P, conn), '', call)
            self.assertTrue(fp.ssid_ignored(L4P, conn))

    def test_exact_ssid_no_note(self):
        conn = ll.NetRomL4Session('MD5BOX')
        self.assertEqual(why(L4P, conn), '')
        self.assertFalse(fp.ssid_ignored(L4P, conn))

    def test_switch_off(self):
        cfg = dict(L4P, l4_any_ssid=False)
        self.assertEqual(why(cfg, ll.NetRomL4Session('MD5BOX-10')), 'call MD5BOX-10 is not MD5BOX')

    def test_without_fwd_in_l4(self):
        cfg = dict(L4P, fwd_in_l4=False)
        self.assertEqual(why(cfg, ll.NetRomL4Session('MD5BOX-10')), 'call MD5BOX-10 is not MD5BOX')
        self.assertFalse(fp.ssid_ignored(cfg, ll.NetRomL4Session('MD5BOX-10')))

    def test_other_base_call(self):
        self.assertTrue(why(L4P, ll.NetRomL4Session('MD5BOY-10')).startswith('call '))

    def test_dest_with_ssid_other_ssid_too(self):
        cfg = dict(L4P, dest_call='MD5BOX-3')
        self.assertEqual(why(cfg, ll.NetRomL4Session('MD5BOX-12')), '')


class TestLocalLink(unittest.TestCase):
    def test_l4_origin_other_ssid(self):
        self.assertEqual(why(L4P, ll.wired(ll.NetRomL4Session('MD5BOX-10'))), '')

    def test_axip_origin_keeps_exact_ssid(self):
        cfg = dict(L4P, port_id=3, axip_add=('192.0.2.7', 10093))
        self.assertTrue(why(cfg, ll.wired(ll.origin('MD5BOX-10'))).startswith('call '))
        self.assertEqual(why(dict(cfg, dest_call='MD5BOX-10'), ll.wired(ll.origin('MD5BOX-10'))), '')

    def test_radio_origin_keeps_exact_ssid(self):
        cfg = dict(L4P, port_id=1)
        self.assertTrue(why(cfg, ll.wired(ll.origin('MD5BOX-10', port_id=1, typ='KISS', ip=''))).startswith('call '))

    def test_origin_error_fails_closed(self):
        target = ll.wired(ll.NetRomL4Session('MD5BOX-10'))
        with mock.patch.object(fp, 'local_origin', side_effect=RuntimeError('x')):
            self.assertTrue(why(L4P, target).startswith('call '))

    def test_other_call_at_the_node(self):
        # the origin at the node is MD5BOX-10, the box sees MD5BOX-11: no origin, so no L4 way and the exact
        # SSID counts - refused (R47 pair check stays exact)
        target = ll.wired(ll.NetRomL4Session('MD5BOX-10'), call='MD5BOX-11')
        self.assertEqual(why(L4P, target), 'call MD5BOX-11 is not MD5BOX')
        self.assertIn('other call at the node', why(dict(L4P, dest_call='MD5BOX-11'), target))


class TestDirectNotL4(unittest.TestCase):
    def test_telnet_direct_and_as_origin(self):
        # SECURITY>BBS-45 SOLL 2: every way but L4 keeps the exact SSID
        tel = ll.origin('MD5BOX-10', kind='TELNET', typ='', ip='')
        self.assertTrue(why(L4P, tel).startswith('call '))
        self.assertTrue(why(L4P, ll.wired(ll.origin('MD5BOX-10', kind='TELNET', typ='', ip=''))).startswith('call '))
        self.assertFalse(fp.ssid_ignored(L4P, tel))

    def test_axip_and_radio_exact(self):
        cfg = dict(L4P, port_id=3, axip_add=('192.0.2.7', 10093))
        self.assertTrue(why(cfg, ll.origin('MD5BOX-10')).startswith('call '))
        cfg = dict(L4P, port_id=1)
        self.assertTrue(why(cfg, ll.origin('MD5BOX-10', port_id=1, typ='KISS', ip='')).startswith('call '))

    def test_hint_names_the_switch(self):
        hint = fp.sysop_hint(L4P, ll.origin('MD5BOX-10'), 'call MD5BOX-10 is not MD5BOX')
        self.assertIn('l4_any_ssid', hint)


class TestOnePartnerPerBaseCall(unittest.TestCase):
    """ SECURITY>BBS-45 SOLL 1: the exact SSID must win over a base match, never the first of several partners.
        The partner list is keyed by the base call and a key must be the base of dest_call (check_partner), so
        there is at most ONE partner per base call: P and P-8 cannot be two entries. """
    def test_second_entry_with_ssid_refused(self):
        from bbs import bbs_cfg_check as chk
        cfg = dict(getNew_BBS_FWD_cfg(), dest_call='MD5BOX-8', port_id=4, fwd_in_l4=True)
        errors = chk.check_partner('MD5BOX-8', cfg, {4: 'KISSTCP'}, ('MD1BOX',))[0]
        self.assertIn('bbs_err_partner_key', [k for _f, k, _v in errors])

    def test_lookup_by_base_call(self):
        cfgs = {'MD5BOX': dict(L4P)}
        self.assertEqual(fp.partner_cfg(cfgs, 'MD5BOX-10')['dest_call'], 'MD5BOX')
        self.assertEqual(fp.partner_cfg(cfgs, 'md5box-0')['dest_call'], 'MD5BOX')
        self.assertTrue(fp.is_partner_conn(cfgs, ll.NetRomL4Session('MD5BOX-10')))

    def test_ssid_zero_is_no_ssid(self):
        # KANN: P == P-0 at one place (norm_call)
        self.assertFalse(fp.ssid_ignored(L4P, ll.NetRomL4Session('MD5BOX-0')))
        self.assertEqual(why(dict(L4P, l4_any_ssid=False), ll.NetRomL4Session('MD5BOX-0')), '')


class TestBBSLog(unittest.TestCase):
    def test_accept_names_the_ssid(self):
        from bbs import bbs_main
        b = object.__new__(bbs_main.BBS)
        b._logTag = 'T: '
        b._fwd_cfg = {'MD5BOX': dict(L4P)}
        b._fwd_connections = []
        b.is_fwd_stopping = lambda _p=None: False
        b._update_fwd_alarm = lambda: None
        conn = ll.NetRomL4Session('MD5BOX-10')
        conn.rx_buf_last_data = b''
        with mock.patch.object(bbs_main, 'BBSConnection', return_value=mock.Mock(e=False)), \
                self.assertLogs('BBS', 'INFO') as logs:
            self.assertIsNotNone(b.init_fwd_conn(conn))
        self.assertIn('MD5BOX-10 accepted as forward partner MD5BOX over NET/ROM L4, SSID not checked',
                      ''.join(logs.output))


class TestConfig(unittest.TestCase):
    def test_default_on(self):
        self.assertIs(getNew_BBS_FWD_cfg()['l4_any_ssid'], True)
        self.assertIs(getNew_BBS_FWD_cfg()['fwd_in_l4'], False)     # so nothing changes without fwd_in_l4

    def test_old_entry_without_key(self):
        cfg = {k: v for k, v in L4P.items()}
        self.assertNotIn('l4_any_ssid', cfg)
        self.assertTrue(fp.l4_any_ssid(cfg))

    def test_field_and_text(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        self.assertIn('l4_any_ssid', pm.BOOL_FIELDS)
        for lang in range(11):
            text = get_strTab('bbs_l4_any_ssid', lang)
            self.assertTrue(text and text != 'bbs_l4_any_ssid', lang)


if __name__ == '__main__':
    unittest.main()
