"""User decision on KOORDINATION>BBS-76: a forward partner is matched by its base call on EVERY way (L4, local link,
AXIP, radio) - digis and nodes change the SSID. Only when several partner entries share the base call does the
exact SSID pick one; without an exact match -> refused with a clear reason, never the first of the list.
The local link stays exact in itself: it must come from the own node with our box as target; the origin (the
partner) is compared by its base call. The accept line names the SSID that came. The old key l4_any_ssid is
ignored. AXIP address and password rules (N148) are unchanged. Invented calls (MD<n>xxx), RFC 5737 addresses."""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from bbs import bbs_fwd_partner as fp
from cfg.default_config import getNew_BBS_FWD_cfg
from tests import test_bbs_fwd_partner_local_link as ll

AX = dict(dest_call='MD5BOX', port_id=3, axip_add=('192.0.2.7', 10093))


def why(cfg, conn):
    return fp.why_not_partner(cfg, conn)


def axip(call, ip='192.0.2.7'):
    return NS(to_call_str=call, port_id=3, axip_add=(ip, 10093), own_port=NS(port_kind='', port_typ='AXIP'),
              is_local_link=lambda: False, is_incoming_conn=True)


class TestEveryWay(unittest.TestCase):
    def test_axip(self):
        for call in ('MD5BOX', 'MD5BOX-10', 'MD5BOX-15', 'md5box-3'):
            self.assertEqual(why(AX, axip(call)), '', call)

    def test_radio(self):
        cfg = dict(AX, port_id=1, axip_add=('', 0))
        self.assertEqual(why(cfg, ll.origin('MD5BOX-7', port_id=1, typ='KISS', ip='')), '')

    def test_l4_with_and_without_old_key(self):
        cfg = dict(AX, port_id=4, fwd_in_l4=True)
        self.assertEqual(why(cfg, ll.NetRomL4Session('MD5BOX-10')), '')
        self.assertEqual(why(dict(cfg, l4_any_ssid=False), ll.NetRomL4Session('MD5BOX-10')), '')  # ignored
        self.assertEqual(why(dict(cfg, fwd_in_l4=False), ll.NetRomL4Session('MD5BOX-10')), 'way L4 not allowed')

    def test_partner_entered_with_ssid(self):
        self.assertEqual(why(dict(AX, dest_call='MD5BOX-3'), axip('MD5BOX-12')), '')
        self.assertEqual(why(dict(AX, dest_call='MD5BOX-3'), axip('MD5BOX')), '')

    def test_other_base_call_refused(self):
        self.assertEqual(why(AX, axip('MD5BOY-10')), 'call MD5BOY-10 is not MD5BOX')
        self.assertEqual(why(AX, axip('MD5BO')), 'call MD5BO is not MD5BOX')

    def test_rest_of_the_way_stays(self):
        self.assertEqual(why(AX, axip('MD5BOX-10', ip='198.51.100.3')), 'AXIP address')
        self.assertTrue(why(AX, ll.origin('MD5BOX-10', kind='TELNET', typ='', ip='')))


class TestLocalLink(unittest.TestCase):
    """ field case: a partner over the own node arrives as <call>-10 """
    def test_origin_over_node_with_ssid_10(self):
        cfg = dict(AX, axip_add=('192.0.2.9', 10093))
        target = ll.wired(ll.origin('MD5BOX-10', ip='192.0.2.9'))
        self.assertEqual(why(cfg, target), '')
        self.assertEqual(fp.partner_cfg({'MD5BOX': cfg}, 'MD5BOX-10')['dest_call'], 'MD5BOX')
        self.assertTrue(fp.is_partner_conn({'MD5BOX': cfg}, target))

    def test_l4_origin(self):
        cfg = dict(AX, port_id=4, fwd_in_l4=True)
        self.assertEqual(why(cfg, ll.wired(ll.NetRomL4Session('MD5BOX-10'))), '')

    def test_link_itself_stays_exact(self):
        # a chain that is no node -> box pair, an unproven call, origin and target differ at the node: refused
        self.assertIn('local chain', why(AX, ll.wired(ll.origin('MD5BOX-10'), chain=(ll.NODE,))))
        self.assertIn('call unproven', why(AX, ll.wired(ll.origin('MD5BOX-10'), unproven=True)))
        self.assertIn('other call at the node', why(AX, ll.wired(ll.origin('MD5BOX-10'), call='MD5BOX-11')))

    def test_origin_error_fails_closed(self):
        target = ll.wired(ll.origin('MD5BOX-10'))
        with mock.patch.object(fp, 'local_origin', side_effect=RuntimeError('x')), \
                mock.patch('cfg.log_helpers.log_throttled'):      # keeps the throttle free for other tests
            self.assertTrue(why(AX, target))


class TestSeveralEntries(unittest.TestCase):
    CFGS = {'MD5BOX': dict(AX), 'MD5BOX-8': dict(AX, dest_call='MD5BOX-8', axip_add=('192.0.2.8', 10093))}

    def test_exact_ssid_wins(self):
        self.assertEqual(fp.partner_cfg(self.CFGS, 'MD5BOX-8')['dest_call'], 'MD5BOX-8')
        self.assertEqual(fp.partner_cfg(self.CFGS, 'MD5BOX-0')['dest_call'], 'MD5BOX')
        self.assertTrue(fp.is_partner_conn(self.CFGS, axip('MD5BOX-8', ip='192.0.2.8')))
        self.assertTrue(fp.is_partner_conn(self.CFGS, axip('MD5BOX')))

    def test_no_exact_match_refused(self):
        cfg = fp.partner_cfg(self.CFGS, 'MD5BOX-10')
        reason = why(cfg, axip('MD5BOX-10'))
        self.assertEqual(reason, 'several partners for MD5BOX (MD5BOX, MD5BOX-8), SSID MD5BOX-10 not unique')
        self.assertIn('several forward partner entries', fp.sysop_hint(cfg, axip('MD5BOX-10'), reason))
        self.assertFalse(fp.is_partner_conn(self.CFGS, axip('MD5BOX-10')))

    def test_order_does_not_matter(self):
        rev = dict(reversed(list(self.CFGS.items())))
        self.assertFalse(fp.is_partner_conn(rev, axip('MD5BOX-10')))

    def test_one_entry_any_ssid(self):
        self.assertTrue(fp.is_partner_conn({'MD5BOX': dict(AX)}, axip('MD5BOX-10')))
        self.assertEqual(fp.partner_cfg({'MD5BOX': dict(AX)}, 'MD6BOX'), {})


class TestBBSLog(unittest.TestCase):
    def _run(self, conn):
        from bbs import bbs_main
        b = object.__new__(bbs_main.BBS)
        b._logTag = 'T: '
        b._fwd_cfg = {'MD5BOX': dict(AX)}
        b._fwd_connections = []
        b.is_fwd_stopping = lambda _p=None: False
        b._update_fwd_alarm = lambda: None
        conn.rx_buf_last_data = b''
        with mock.patch.object(bbs_main, 'BBSConnection', return_value=mock.Mock(e=False)), \
                self.assertLogs('BBS', 'INFO') as logs:
            self.assertIsNotNone(b.init_fwd_conn(conn))
        return ''.join(logs.output)

    def test_accept_names_the_ssid(self):
        self.assertIn('MD5BOX-10 accepted as forward partner MD5BOX (way AXIP), SSID not checked',
                      self._run(axip('MD5BOX-10')))

    def test_refused_when_ambiguous(self):
        from bbs import bbs_main
        b = object.__new__(bbs_main.BBS)
        b._logTag = 'T: '
        b._fwd_cfg = dict(TestSeveralEntries.CFGS)
        b.is_fwd_stopping = lambda _p=None: False
        with self.assertLogs('BBS', 'WARNING') as logs:
            self.assertIsNone(b.init_fwd_conn(axip('MD5BOX-10')))
        self.assertIn('not unique', ''.join(logs.output))


class TestConfig(unittest.TestCase):
    def test_key_gone(self):
        self.assertNotIn('l4_any_ssid', getNew_BBS_FWD_cfg())
        from gui.bbs_gui.bbs_settings import partner_model as pm
        self.assertNotIn('l4_any_ssid', pm.BOOL_FIELDS)


if __name__ == '__main__':
    unittest.main()
