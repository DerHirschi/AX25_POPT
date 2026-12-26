"""N148 (user decision, BBS-75 c / H48-GUI-2): a forward partner without an entered AXIP address.
- Incoming directly over AXIP (or as the origin at the own node): accepted by default; a set S&F password is
  checked by the forward session; without a password one WARNING per session ('call not checked').
- Switch axip_no_addr_strict per partner (default off): without an address only with an S&F password.
- fwd_via_node needs no address; incoming the rules of the origin way apply (L4 with fwd_in_l4, radio port).
H48-GUI-3: 0.0.0.0, :: and localhost.localdomain are this computer for the self loop warning.
Invented calls (MD<n>xxx), RFC 5737 addresses only."""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from bbs import bbs_cfg_check as chk
from bbs import bbs_fwd_partner as fp
from cfg.default_config import getNew_BBS_FWD_cfg
from fnc.str_fnc import get_strTab
from tests import test_bbs_fwd_partner_local_link as ll

CFG = dict(getNew_BBS_FWD_cfg(), dest_call='MD4BOX', port_id=3, axip_add=('', 0))


def axip(call='MD4BOX', ip='192.0.2.9'):
    return NS(to_call_str=call, port_id=3, axip_add=(ip, 10093), own_port=NS(port_kind='', port_typ='AXIP'),
              is_local_link=lambda: False, is_incoming_conn=True)


class TestIncoming(unittest.TestCase):
    def test_default_accepted(self):
        for conn in (axip(), axip(ip='198.51.100.3'), ll.wired(ll.origin('MD4BOX', ip='192.0.2.9'))):
            self.assertEqual(fp.why_not_partner(CFG, conn), '')
            self.assertTrue(fp.axip_without_address(CFG, conn))

    def test_strict_without_password_refused(self):
        cfg = dict(CFG, axip_no_addr_strict=True)
        for conn in (axip(), ll.wired(ll.origin('MD4BOX', ip='192.0.2.9'))):
            self.assertTrue(fp.why_not_partner(cfg, conn).endswith('AXIP partner without address and without password'))
            self.assertIn('without address only with password', fp.sysop_hint(cfg, conn, fp.why_not_partner(cfg, conn)))

    def test_strict_with_password_accepted(self):
        cfg = dict(CFG, axip_no_addr_strict=True, sf_pw_type='MD5')
        self.assertEqual(fp.why_not_partner(cfg, axip()), '')

    def test_address_set_still_exact(self):
        cfg = dict(CFG, axip_add=('192.0.2.7', 10093))
        self.assertTrue(fp.why_not_partner(cfg, axip(ip='192.0.2.9')))
        self.assertFalse(fp.axip_without_address(cfg, axip(ip='192.0.2.7')))

    def test_base_call_still_checked(self):
        self.assertEqual(fp.why_not_partner(CFG, axip('MD4BOX-3')), '')            # any SSID (BBS-76)
        self.assertTrue(fp.why_not_partner(CFG, axip('MD4BOY')).startswith('call '))

    def test_not_axip_no_note(self):
        self.assertFalse(fp.axip_without_address(dict(CFG, fwd_in_l4=True), ll.NetRomL4Session('MD4BOX')))
        radio = ll.wired(ll.origin('MD4BOX', port_id=1, typ='KISS', ip=''))
        self.assertFalse(fp.axip_without_address(dict(CFG, port_id=1), radio))

    def test_note_never_raises(self):
        with mock.patch.object(fp, 'conn_way', side_effect=RuntimeError('x')):
            self.assertFalse(fp.axip_without_address(CFG, axip()))


class TestViaNode(unittest.TestCase):
    """ H48-GUI-2: what check_partner lets through, the incoming check accepts """
    def test_check_and_incoming_agree(self):
        entry = dict(CFG, dest_call='MD2BBS', fwd_via_node=True)
        self.assertEqual(chk.check_partner('MD2BBS', entry, {0: 'KISSTCP', 3: 'AXIP'}, ('MD1BBS',))[0], [])
        self.assertEqual(fp.why_not_partner(entry, axip('MD2BBS')), '')

    def test_origin_rules(self):
        entry = dict(CFG, dest_call='MD2BBS', fwd_via_node=True, fwd_in_l4=True)
        self.assertEqual(fp.why_not_partner(entry, ll.wired(ll.NetRomL4Session('MD2BBS'))), '')
        self.assertTrue(fp.why_not_partner(dict(entry, fwd_in_l4=False), ll.wired(ll.NetRomL4Session('MD2BBS'))))
        radio = dict(entry, port_id=1)
        self.assertEqual(fp.why_not_partner(radio, ll.wired(ll.origin('MD2BBS', port_id=1, typ='KISS', ip=''))), '')


class TestSessionLog(unittest.TestCase):
    def _run(self, cfg, conn):
        from bbs import bbs_main
        b = object.__new__(bbs_main.BBS)
        b._logTag = 'T: '
        b._fwd_cfg = {'MD4BOX': cfg}
        b._fwd_connections = []
        b.is_fwd_stopping = lambda _p=None: False
        b._update_fwd_alarm = lambda: None
        conn.rx_buf_last_data = b''
        with mock.patch.object(bbs_main, 'BBSConnection', return_value=mock.Mock(e=False)), \
                self.assertLogs('BBS', 'INFO') as logs:
            self.assertIsNotNone(b.init_fwd_conn(conn))
        return logs.records

    def test_warning_without_password(self):
        recs = self._run(dict(CFG), axip())
        warn = [r.getMessage() for r in recs if r.levelname == 'WARNING']
        self.assertTrue(any('without address and without password, call not checked' in m for m in warn), warn)

    def test_warning_once_per_partner_and_config(self):
        """ KOORDINATION>BBS-148: the second session of the same partner gives no WARNING, a changed config or a
            new start (new BBS object) gives it again """
        from bbs import bbs_main
        b = object.__new__(bbs_main.BBS)
        b._logTag = 'T: '
        b._fwd_cfg = {'MD4BOX': dict(CFG)}
        b._fwd_connections = []
        b.is_fwd_stopping = lambda _p=None: False
        b._update_fwd_alarm = lambda: None

        def warnings():
            conn = axip()
            conn.rx_buf_last_data = b''
            with mock.patch.object(bbs_main, 'BBSConnection', return_value=mock.Mock(e=False)), \
                    self.assertLogs('BBS', 'DEBUG') as logs:
                self.assertIsNotNone(b.init_fwd_conn(conn))
            return [r for r in logs.records if r.levelname == 'WARNING' and 'call not checked' in r.getMessage()]

        self.assertEqual(len(warnings()), 1)
        self.assertEqual(warnings(), [])                    # was a WARNING at every session
        b._fwd_cfg = {'MD4BOX': dict(CFG, port_id=3, fwd_in_l4=True)}
        self.assertEqual(len(warnings()), 1)                # config changed: once again
        self.assertEqual(warnings(), [])
        del b._open_notes                                   # a new start
        self.assertEqual(len(warnings()), 1)

    def test_info_with_password(self):
        recs = self._run(dict(CFG, sf_pw_type='MD5'), axip())
        self.assertFalse([r for r in recs if r.levelname == 'WARNING'])
        self.assertTrue(any('the forward password is checked' in r.getMessage() for r in recs))


class TestSelfLoopHosts(unittest.TestCase):
    """ H48-GUI-3 """
    def test_unspecified_and_localdomain(self):
        for host in ('0.0.0.0', '::', '[::]', 'localhost.localdomain', 'LOCALHOST.LOCALDOMAIN'):
            self.assertTrue(chk.is_loopback(host), host)
            warns = chk.self_loop_warnings(dict(axip_add=(host, 10093)), ('MD1BBS',), {10093})
            self.assertEqual([w[1] for w in warns], ['bbs_warn_axip_self'], host)
        for host in ('192.0.2.7', '0.0.0.1', 'localhost.example', ''):
            self.assertFalse(chk.is_loopback(host), host)


class TestConfig(unittest.TestCase):
    def test_default_off_and_texts(self):
        self.assertIs(getNew_BBS_FWD_cfg()['axip_no_addr_strict'], False)
        from gui.bbs_gui.bbs_settings import partner_model as pm
        self.assertIn('axip_no_addr_strict', pm.BOOL_FIELDS)
        for key in ('bbs_axip_no_addr_strict', 'bbs_axip_no_addr_hint'):
            for lang in range(11):
                text = get_strTab(key, lang)
                self.assertTrue(text and text != key, (key, lang))


if __name__ == '__main__':
    unittest.main()
